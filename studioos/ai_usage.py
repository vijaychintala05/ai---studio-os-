"""Separate, concurrency-safe AI spend authorization ledger.

This guard limits StudioOS outbound request spending under operator-configured,
model-specific standard-text token prices. The provider invoice is authoritative:
unmetered provider-side features, misconfigured rates and upstream billing cannot
be controlled by this application. Do not call it a provider billing ceiling.
"""
from __future__ import annotations
import os, sqlite3, math, json, threading, time, random, contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING


@dataclass(frozen=True)
class BillingContext:
    """Who a model call is for. ``user_id`` None means a system call (it counts against the studio limit only)."""
    user_id: int | None = None
    turn_id: str | None = None
    purpose: str = ''
    attempt: int = 0


_CONTEXT: contextvars.ContextVar = contextvars.ContextVar('studioos_ai_billing', default=None)


@contextmanager
def use_context(ctx):
    """Restore a stored billing context (a worker thread that picks up a stored turn does this: a context does not cross threads)."""
    if not isinstance(ctx, BillingContext):
        raise TypeError('A billing context is required')
    token = _CONTEXT.set(ctx)
    try:
        yield ctx
    finally:
        _CONTEXT.reset(token)


@contextmanager
def billing_context(user_id=None, turn_id=None, purpose='', attempt=0):
    """Name the person (and turn) every model call inside the block is for, so the per-person and per-turn limits can apply.

    Each model call, each lookup round and each retry is reserved on its own and carries this context. The turn id must be made
    by the server and be unique to one turn: a turn id that repeats stays limited for good."""
    if user_id is not None and (type(user_id) is not int or user_id <= 0):
        raise ValueError('A billing context needs a real user id or none')
    with use_context(BillingContext(user_id, str(turn_id)[:64] if turn_id else None, str(purpose)[:40], int(attempt))) as ctx:
        yield ctx


def require_context():
    """Chat entry points call this first: a chat turn that does not say who it is for never reaches a model."""
    if _CONTEXT.get() is None:
        raise RuntimeError('This chat request did not say who it is for; no model call was made.')


def current_context():
    return _CONTEXT.get()


def usage_path():
    return Path(os.environ.get('STUDIOOS_AI_USAGE_DB', './data/studioos_ai_usage.sqlite3')).resolve()


_INIT_LOCK=threading.Lock()
_READY=set()
_SCHEMA='''CREATE TABLE IF NOT EXISTS ai_calls (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        day TEXT NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        reserved_micro INTEGER NOT NULL,
        charged_micro INTEGER NOT NULL DEFAULT 0,
        input_tokens INTEGER,
        output_tokens INTEGER,
        status TEXT NOT NULL,
        raw_output TEXT,
        error TEXT,
        created_at TEXT NOT NULL,
        elapsed_ms INTEGER
    )'''


RAW_OUTPUT_DAYS = 30
_LAST_PURGE = {}      # ledger path -> when its old provider output was last dropped (once a day while the server runs)


def _raw_output_cutoff():
    from datetime import timedelta
    return (datetime.now(timezone.utc) - timedelta(days=RAW_OUTPUT_DAYS)).isoformat()


def _purge_old_output_if_due(db):
    """Drop provider output kept for the benchmark once it is older than RAW_OUTPUT_DAYS; at most once a day per ledger."""
    key = usage_path()
    now_ = time.monotonic()
    if now_ - _LAST_PURGE.get(key, -1e9) < 86400:
        return
    _LAST_PURGE[key] = now_
    db.execute("UPDATE ai_calls SET raw_output=NULL WHERE raw_output IS NOT NULL AND created_at<?", (_raw_output_cutoff(),))


def _initialise(p):
    """Set up the ledger once per file, using SQLite's write lock across processes."""
    with _INIT_LOCK:
        if p in _READY and p.exists():
            return
        db=sqlite3.connect(p,timeout=30,isolation_level=None)
        try:
            db.execute('BEGIN IMMEDIATE')
            db.execute(_SCHEMA)
            columns = {row[1] for row in db.execute('PRAGMA table_info(ai_calls)')}
            if 'elapsed_ms' not in columns:
                db.execute('ALTER TABLE ai_calls ADD COLUMN elapsed_ms INTEGER')
            for name, spec in (('user_id', 'INTEGER'), ('turn_id', 'TEXT'), ('purpose', 'TEXT'), ('attempt', 'INTEGER')):
                if name not in columns:
                    db.execute(f'ALTER TABLE ai_calls ADD COLUMN {name} {spec}')
            db.execute('CREATE INDEX IF NOT EXISTS ix_ai_calls_day_user ON ai_calls(day, user_id)')
            db.execute('CREATE INDEX IF NOT EXISTS ix_ai_calls_turn ON ai_calls(turn_id)')
            # Provider output kept for a benchmark is not kept for long (live calls store none).
            db.execute("UPDATE ai_calls SET raw_output=NULL WHERE raw_output IS NOT NULL AND raw_output<>'' AND created_at<?",
                       (_raw_output_cutoff(),))
            db.commit()
        finally:
            db.close()
        _READY.add(p)


def _db():
    p=usage_path();p.parent.mkdir(parents=True,exist_ok=True)
    _initialise(p)
    db=sqlite3.connect(p,timeout=30,isolation_level=None)
    db.execute('PRAGMA busy_timeout=30000')
    return db


def _with_retry(work):
    """Bounded retries on a busy ledger. If it stays busy, refuse: the model call is
    then never made (fail closed), and the person sees a plain message."""
    delay=0.05
    for attempt in range(8):
        try:
            return work()
        except sqlite3.OperationalError as err:
            if 'locked' not in str(err) and 'busy' not in str(err):raise
            if attempt==7:
                raise RuntimeError('AI spending ledger is busy; no model call was made. Please try again.') from err
            time.sleep(delay+random.random()*delay);delay=min(delay*2,1.0)


def _positive_decimal(name):
    try:
        x=Decimal(os.environ[name])
        if not x.is_finite() or x<=0:raise ValueError()
        return x
    except (KeyError,ValueError,InvalidOperation):
        raise RuntimeError(f'{name} must be configured as a positive finite number')


def _micro(amount_usd):
    return int((amount_usd*1_000_000).to_integral_value(rounding=ROUND_CEILING))


def _price(value):
    try:
        result = Decimal(str(value))
        if result.is_finite() and result > 0:
            return result
    except InvalidOperation:
        pass
    raise RuntimeError('AI price must be a positive finite number')


def price_lines():
    """Additional, independently priced provider/model pairs."""
    try:
        prices = json.loads(os.getenv('STUDIOOS_MODEL_RATES', '{}'))
    except ValueError:
        raise RuntimeError('The additional AI price list is invalid') from None
    if not isinstance(prices, dict):
        raise RuntimeError('The additional AI price list is invalid')
    return prices


def model_prices(provider, model):
    extra = price_lines().get(f'{provider}:{model}')
    if extra is not None:
        if not isinstance(extra, dict) or not {'input', 'output'} <= extra.keys():
            raise RuntimeError('AI pricing must include input and output rates for the selected model')
        return {key: _price(value) for key, value in extra.items() if key in ('input', 'output', 'cache_read', 'cache_write')}
    priced=os.environ.get('STUDIOOS_RATE_MODEL','').strip()
    if priced!=model:
        raise RuntimeError('AI pricing must be explicitly configured for the exact selected model; refused to call')
    return {'input': _positive_decimal('STUDIOOS_INPUT_USD_PER_1M'),
            'output': _positive_decimal('STUDIOOS_OUTPUT_USD_PER_1M')}


def model_rates(model):
    prices = model_prices('', model)
    return prices['input'], prices['output']


def daily_cap():
    """The daily AI spending limit in US dollars. The server's STUDIOOS_DAILY_USD_CAP must be set (no limit, no AI);
    Settings > All settings may lower it, never raise it."""
    cap = _positive_decimal('STUDIOOS_DAILY_USD_CAP')
    from .settings_catalog import saved_value
    lower = saved_value('ai_daily_cap_usd')
    return lower if lower is not None and 0 < lower < cap else cap


def _optional_cap(env_name):
    """A limit that is off unless the server file sets it: a positive number of US dollars, or None."""
    raw = os.environ.get(env_name, '').strip()
    if not raw:
        return None
    try:
        value = Decimal(raw)
        if value.is_finite() and value > 0:
            return value
    except InvalidOperation:
        pass
    raise RuntimeError(f'{env_name} must be a positive finite number of US dollars, or left empty for no limit')


def user_daily_cap():
    """The most one person's AI calls may reserve in a studio day (STUDIOOS_USER_DAILY_USD_CAP), or None for no per-person limit."""
    return _optional_cap('STUDIOOS_USER_DAILY_USD_CAP')


def turn_cap():
    """The most one chat turn (all its lookup rounds and retries) may reserve (STUDIOOS_TURN_USD_CAP), or None."""
    return _optional_cap('STUDIOOS_TURN_USD_CAP')


def _context_required():
    return os.environ.get('STUDIOOS_REQUIRE_BILLING_CONTEXT', '').strip().lower() == 'true'


def _day():
    """The day the AI daily cap counts in: the studio's day (Studio time zone), the same day the screens show."""
    from .chart_of_accounts import local_today
    return local_today().isoformat()


def max_prompt_bytes():
    """The one size limit for a model request: the saved setting, else STUDIOOS_MAX_PROMPT_BYTES, else 30000."""
    from .settings_catalog import saved_value
    max_bytes=saved_value('ai_max_prompt_bytes')
    return int(os.environ.get('STUDIOOS_MAX_PROMPT_BYTES','30000')) if max_bytes is None else int(max_bytes)


def reserve(provider,model,request_text,max_output_tokens, *, cache_allowed=False, image_tokens=0):
    """Reserve a deliberately pessimistic model-call cost BEFORE sending any request.

    Byte count is a conservative surrogate for text tokens plus a protocol buffer;
    request is restricted to text, including responses from approved read-only tools.
    A request that carries photos (a bill photo read in the chat) passes its text without the picture data and
    image_tokens, a fixed upper bound per photo (bill_photo.IMAGE_TOKENS), which is reserved on top of the text.
    """
    if type(image_tokens) is not int or image_tokens<0:raise RuntimeError('Photo token allowance is malformed')
    rates = model_prices(provider, model)
    max_bytes=max_prompt_bytes()
    request_bytes=len(request_text.encode('utf-8'))
    if request_bytes>max_bytes:raise RuntimeError('AI request exceeds configured text-only byte limit')
    from .providers import max_output_tokens as _allowed_output
    if max_output_tokens>_allowed_output():
        raise RuntimeError('AI output limit exceeds authorized limit')
    # Every token consumes at least one byte when encoded for plain text, plus
    # protocol framing. Cache reads cannot reduce the reservation.
    worst_input=request_bytes+1024+image_tokens
    high_input = max(rates['input'], rates.get('cache_read', rates['input']),
                     rates.get('cache_write', rates['input']) if cache_allowed else rates['input'])
    reserve_micro=_micro((Decimal(worst_input)*high_input+Decimal(max_output_tokens)*rates['output'])/1_000_000)
    return _reserve(provider, model, reserve_micro)


def _reserve(provider, model, reserve_micro):
    """Check the three limits and record the reservation in one write lock: the studio's day, one person's day, one turn."""
    ctx = current_context()
    if ctx is None and _context_required():
        raise RuntimeError('This AI call did not say who it is for; no model call was made.')
    cap_micro = _micro(daily_cap())
    user_cap = user_daily_cap() if ctx is not None and ctx.user_id is not None else None
    per_turn = turn_cap() if ctx is not None and ctx.turn_id else None
    limits = (cap_micro, _micro(user_cap) if user_cap is not None else None, _micro(per_turn) if per_turn is not None else None)
    return _with_retry(lambda: _reserve_row(provider, model, reserve_micro, limits, ctx))


_BLOCKED_MESSAGES = {
    'studio': 'Daily AI budget exhausted; outbound model call blocked',
    'user': 'Your daily AI allowance is used up; no model call was made. Try again tomorrow or ask the Admin.',
    'turn': 'This request reached its AI spending limit; no further model call was made.',
}


def _reserve_row(provider, model, reserve_micro, limits, ctx=None):
    cap_micro, user_cap_micro, turn_cap_micro = limits
    ctx = ctx or BillingContext()
    day = _day()
    db = _db()
    try:
        db.execute('BEGIN IMMEDIATE')
        blocked = None
        spent = db.execute("SELECT COALESCE(SUM(reserved_micro),0) FROM ai_calls WHERE day=?", (day,)).fetchone()[0]
        if spent + reserve_micro > cap_micro:
            blocked = 'studio'
        if blocked is None and user_cap_micro is not None:
            mine = db.execute("SELECT COALESCE(SUM(reserved_micro),0) FROM ai_calls WHERE day=? AND user_id=?",
                              (day, ctx.user_id)).fetchone()[0]
            if mine + reserve_micro > user_cap_micro:
                blocked = 'user'
        if blocked is None and turn_cap_micro is not None:
            this_turn = db.execute("SELECT COALESCE(SUM(reserved_micro),0) FROM ai_calls WHERE turn_id=?", (ctx.turn_id,)).fetchone()[0]
            if this_turn + reserve_micro > turn_cap_micro:
                blocked = 'turn'
        created = datetime.now(timezone.utc).isoformat()
        if blocked == 'studio':
            db.rollback()                 # unchanged from before: a studio-wide refusal leaves no row
            raise RuntimeError(_BLOCKED_MESSAGES['studio'])
        if blocked is not None:
            # A person's or a turn's limit being hit is recorded (nothing reserved) so it can be seen and audited.
            db.execute('INSERT INTO ai_calls (day,provider,model,reserved_micro,status,error,created_at,user_id,turn_id,purpose,attempt) '
                       "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (day, provider, model, 0, 'blocked', f'{blocked}_limit', created, ctx.user_id, ctx.turn_id, ctx.purpose, ctx.attempt))
            db.commit()
            raise RuntimeError(_BLOCKED_MESSAGES[blocked])
        cursor = db.execute('INSERT INTO ai_calls (day,provider,model,reserved_micro,status,created_at,user_id,turn_id,purpose,attempt) '
                            'VALUES (?,?,?,?,?,?,?,?,?,?)',
                            (day, provider, model, reserve_micro, 'reserved', created, ctx.user_id, ctx.turn_id, ctx.purpose, ctx.attempt))
        callid = cursor.lastrowid
        _purge_old_output_if_due(db)
        db.commit()
        return callid
    except BaseException:
        if db.in_transaction:
            db.rollback()
        raise
    finally:
        db.close()


def _audio_cost(seconds):
    # Groq bills at least 10 seconds and the plan reserves whole seconds.
    rounded = max(10, math.ceil(seconds))
    return _micro(Decimal(rounded) * _positive_decimal('STUDIOOS_WHISPER_USD_PER_HOUR') / 3600)


def reserve_audio(provider, model, seconds):
    return _reserve(provider, model, _audio_cost(seconds))


def settle_audio(callid, seconds):
    return _with_retry(lambda: _settle_cost(callid, None, None, '', audio_seconds=seconds))


def settle(callid,input_tokens,output_tokens,raw_output, *, cache_read=0, cache_write=0):
    return _with_retry(lambda: _settle_cost(callid, input_tokens, output_tokens, raw_output,
                                          cache_read=cache_read, cache_write=cache_write))


def _elapsed(created):
    return max(0, round((datetime.now(timezone.utc) - datetime.fromisoformat(created)).total_seconds() * 1000))


def _settle_cost(callid, input_tokens, output_tokens, raw_output, *, audio_seconds=None, cache_read=0, cache_write=0):
    db=_db()
    try:
        db.execute('BEGIN IMMEDIATE')
        old=db.execute('SELECT provider,model,reserved_micro,created_at FROM ai_calls WHERE id=?',(callid,)).fetchone()
        if old is None:raise RuntimeError('Missing usage reservation')
        provider, model, reserved, created = old
        if audio_seconds is None:
            rates = model_prices(provider, model)
            if cache_write and 'cache_write' not in rates:
                raise RuntimeError('AI cache write usage was not priced; retained the full reservation')
            regular = input_tokens - cache_read - cache_write
            cost = (Decimal(regular) * rates['input']
                    + Decimal(cache_read) * rates.get('cache_read', rates['input'])
                    + Decimal(cache_write) * rates.get('cache_write', rates['input'])
                    + Decimal(output_tokens) * rates['output'])
            actual = _micro(cost / 1_000_000)
        else:
            actual = _audio_cost(audio_seconds)
        # Retain the larger authorization if usage unexpectedly exceeds reserve;
        # flag this clearly for operator inspection.
        db.execute('UPDATE ai_calls SET charged_micro=?, reserved_micro=?, input_tokens=?, output_tokens=?, status=?,raw_output=?,elapsed_ms=? WHERE id=?',
           (actual,max(reserved,actual),input_tokens,output_tokens,'over_reservation' if actual>reserved else 'settled',
            raw_output[:25000],_elapsed(created),callid))
        db.commit()
        if actual>reserved:raise RuntimeError('Provider reported usage above preauthorized cost; investigate price/configuration')
    except Exception:
        db.rollback();raise
    finally:db.close()


def fail_closed(callid,error):
    """Keep reserved funds deducted: a timeout can still have incurred a charge."""
    return _with_retry(lambda:_fail_closed(callid,error))


def _fail_closed(callid,error):
    db=_db()
    try:
        db.execute('BEGIN IMMEDIATE')
        created=db.execute('SELECT created_at FROM ai_calls WHERE id=? AND status=?',(callid,'reserved')).fetchone()
        if created:
            db.execute('UPDATE ai_calls SET status=?,error=?,elapsed_ms=? WHERE id=? AND status=?',
                       ('unknown_billing',str(error)[:300],_elapsed(created[0]),callid,'reserved'))
        db.commit()
    finally:db.close()


def last_call():
    db=_db()
    try:
        row=db.execute("SELECT id,provider,model,status,input_tokens,output_tokens,charged_micro,reserved_micro,raw_output,error FROM ai_calls WHERE status<>'blocked' ORDER BY id DESC LIMIT 1").fetchone()
        if row is None:return None
        keys=('id','provider','model','status','input_tokens','output_tokens','charged_micro','reserved_micro','raw_output','error')
        call=dict(zip(keys,row))
        if os.environ.get('STUDIOOS_LIVE_TEST_ONLY','').lower()!='true':
            call['raw_output']=None      # provider output is only ever kept for the fictional benchmark
        return call
    finally:db.close()


def usage_totals():
    db=_db()
    try:
        values=db.execute("SELECT COUNT(*),COALESCE(SUM(charged_micro),0),COALESCE(SUM(reserved_micro),0),COALESCE(SUM(input_tokens),0),COALESCE(SUM(output_tokens),0) FROM ai_calls WHERE day=? AND status<>'blocked'",(_day(),)).fetchone()
        return {'calls':values[0],'reported_cost_usd':values[1]/1e6,'reserved_usd':values[2]/1e6,'input_tokens':values[3],'output_tokens':values[4]}
    finally:db.close()


def usage_report(since):
    """Aggregate spend and latency without returning requests, outputs or errors."""
    db = _db()
    try:
        rows = db.execute('''SELECT provider,model,COUNT(*),SUM(charged_micro),SUM(reserved_micro),
                                    SUM(CASE WHEN elapsed_ms >= 5000 THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN status IN ('unknown_billing','over_reservation') THEN 1 ELSE 0 END)
                             FROM ai_calls WHERE day >= ? AND status <> 'blocked'
                             GROUP BY provider,model ORDER BY SUM(charged_micro) DESC, provider, model''', (since,))
        keys = ('provider','model','calls','charged_micro','reserved_micro','slow','needs_review')
        return [dict(zip(keys, row)) for row in rows]
    finally:
        db.close()


def usage_by_user(day=None):
    """Spend per person for one studio day: calls, tokens and money, plus how many calls a limit refused. No text is returned."""
    db = _db()
    try:
        rows = db.execute("""SELECT user_id, SUM(CASE WHEN status<>'blocked' THEN 1 ELSE 0 END), COALESCE(SUM(charged_micro),0),
                                    COALESCE(SUM(reserved_micro),0), COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0),
                                    SUM(CASE WHEN status='blocked' THEN 1 ELSE 0 END)
                             FROM ai_calls WHERE day=? GROUP BY user_id ORDER BY SUM(reserved_micro) DESC, user_id""",
                          (day or _day(),))
        keys = ('user_id', 'calls', 'charged_micro', 'reserved_micro', 'input_tokens', 'output_tokens', 'blocked')
        return [dict(zip(keys, row)) for row in rows]
    finally:
        db.close()


def usage_by_turn(since):
    """Report settled and reserved amounts per linked turn, with blocked calls shown separately."""
    db = _db()
    try:
        rows = db.execute("""SELECT turn_id, COUNT(*), COALESCE(SUM(charged_micro),0),
                                    COALESCE(SUM(reserved_micro),0),
                                    SUM(CASE WHEN status = 'blocked' THEN 1 ELSE 0 END),
                                    SUM(CASE WHEN status IN ('reserved','unknown_billing','over_reservation') THEN 1 ELSE 0 END)
                             FROM ai_calls WHERE day >= ? AND turn_id IS NOT NULL AND turn_id <> ''
                             GROUP BY turn_id""", (since,))
        keys = ('turn_id', 'calls', 'charged_micro', 'reserved_micro', 'blocked', 'unresolved')
        return [dict(zip(keys, row)) for row in rows]
    finally:
        db.close()
