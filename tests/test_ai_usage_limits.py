"""Per-person and per-turn AI spending limits, the billing context and the ledger's privacy rules (fictional data only)."""
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest

from studioos import ai_usage

# One reservation here costs 2,124 micro-dollars: (100-byte request + 1,024 framing + 1,000 output tokens) at $1 per million tokens.
REQUEST = 'x' * 100
ONE_CALL_MICRO = 2124


@pytest.fixture
def ledger(client, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(tmp_path / 'usage.sqlite3'))
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '10')
    monkeypatch.setenv('STUDIOOS_MAX_PROMPT_BYTES', '30000')
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', '{"claude:fictional-review":{"input":1,"output":1}}')
    monkeypatch.delenv('STUDIOOS_USER_DAILY_USD_CAP', raising=False)
    monkeypatch.delenv('STUDIOOS_TURN_USD_CAP', raising=False)
    monkeypatch.delenv('STUDIOOS_REQUIRE_BILLING_CONTEXT', raising=False)
    monkeypatch.delenv('STUDIOOS_LIVE_TEST_ONLY', raising=False)
    return tmp_path / 'usage.sqlite3'


def reserve():
    return ai_usage.reserve('claude', 'fictional-review', REQUEST, 1000)


def rows(path, where='1=1'):
    try:
        with sqlite3.connect(path) as db:
            return db.execute(f'SELECT user_id, turn_id, purpose, attempt, status, reserved_micro, error FROM ai_calls WHERE {where} ORDER BY id').fetchall()
    except sqlite3.OperationalError:
        return []      # refused before the ledger was even opened: nothing was written


def test_one_call_costs_what_these_tests_assume(ledger):
    reserve()
    assert rows(ledger)[0][5] == ONE_CALL_MICRO


def test_a_person_stops_at_their_own_daily_limit_but_others_do_not(ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_USER_DAILY_USD_CAP', '0.005')            # room for two calls (4,248), not three
    with ai_usage.billing_context(user_id=7, purpose='chat'):
        reserve()
        reserve()
        with pytest.raises(RuntimeError, match='daily AI allowance'):
            reserve()
    with ai_usage.billing_context(user_id=8, purpose='chat'):
        reserve()                                                          # another person is unaffected
    assert [r[4] for r in rows(ledger, 'user_id=7')] == ['reserved', 'reserved', 'blocked']


def test_a_refused_call_is_recorded_reserves_nothing_and_is_not_counted_as_a_call(ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_USER_DAILY_USD_CAP', '0.002')            # less than one call
    with ai_usage.billing_context(user_id=7, purpose='chat', turn_id='turn-a'):
        with pytest.raises(RuntimeError):
            reserve()
    blocked = rows(ledger)[0]
    assert blocked[4] == 'blocked' and blocked[5] == 0 and blocked[6] == 'user_limit'
    assert (blocked[0], blocked[1], blocked[2]) == (7, 'turn-a', 'chat')
    assert ai_usage.usage_totals()['calls'] == 0
    assert ai_usage.usage_report('0000-00-00') == []
    mine = ai_usage.usage_by_user()
    assert mine == [{'user_id': 7, 'calls': 0, 'charged_micro': 0, 'reserved_micro': 0, 'input_tokens': 0, 'output_tokens': 0, 'blocked': 1}]


def test_one_turn_cannot_spend_past_its_own_limit_across_rounds_and_retries(ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TURN_USD_CAP', '0.005')
    with ai_usage.billing_context(user_id=7, turn_id='turn-a', purpose='chat', attempt=0):
        reserve()
        reserve()                                                          # a second lookup round
    with ai_usage.billing_context(user_id=7, turn_id='turn-a', purpose='chat', attempt=1):
        with pytest.raises(RuntimeError, match='reached its AI spending limit'):
            reserve()                                                      # the retry shares the turn's limit
    with ai_usage.billing_context(user_id=7, turn_id='turn-b', purpose='chat'):
        reserve()                                                          # the next turn starts fresh
    assert rows(ledger, "error='turn_limit'")[0][3] == 1                   # the attempt number is kept for the report


def test_the_studio_limit_still_applies_first(ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '0.003')
    monkeypatch.setenv('STUDIOOS_USER_DAILY_USD_CAP', '5')
    with ai_usage.billing_context(user_id=7):
        reserve()
        with pytest.raises(RuntimeError, match='Daily AI budget exhausted'):
            reserve()
    assert rows(ledger, "status='blocked'") == []       # a studio-wide refusal leaves no row (unchanged behaviour)
    assert len(rows(ledger)) == 1


def test_calls_without_a_context_count_for_the_studio_only(ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_USER_DAILY_USD_CAP', '0.002')            # would block any named person
    reserve()
    reserve()
    assert [r[0] for r in rows(ledger)] == [None, None]


def test_with_the_requirement_on_a_call_must_say_who_it_is_for(ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_REQUIRE_BILLING_CONTEXT', 'true')
    with pytest.raises(RuntimeError, match='did not say who it is for'):
        reserve()
    assert rows(ledger) == []                                               # no reservation, no model call
    with ai_usage.billing_context(user_id=None, purpose='system'):         # a system job says so, and counts for the studio only
        reserve()
    assert len(rows(ledger)) == 1


def test_the_context_is_scoped_and_validated():
    assert ai_usage.current_context() is None
    with ai_usage.billing_context(user_id=3, purpose='a'):
        with ai_usage.billing_context(user_id=4, purpose='b'):
            assert ai_usage.current_context().user_id == 4
        assert ai_usage.current_context().user_id == 3
    assert ai_usage.current_context() is None
    for bad in (0, -1, True, '3', 1.5):
        with pytest.raises(ValueError):
            with ai_usage.billing_context(user_id=bad):
                pass


@pytest.mark.parametrize('value', ['0', '-1', 'abc', 'nan', 'inf'])
def test_a_bad_limit_in_the_server_file_refuses_the_call(ledger, monkeypatch, value):
    monkeypatch.setenv('STUDIOOS_USER_DAILY_USD_CAP', value)
    with ai_usage.billing_context(user_id=7):
        with pytest.raises(RuntimeError, match='STUDIOOS_USER_DAILY_USD_CAP'):
            reserve()
    assert rows(ledger) == []


def test_settling_a_call_keeps_who_it_was_for(ledger):
    with ai_usage.billing_context(user_id=7, turn_id='turn-a', purpose='chat'):
        call = reserve()
    ai_usage.settle(call, 100, 20, '')
    assert rows(ledger) == [(7, 'turn-a', 'chat', 0, 'settled', ONE_CALL_MICRO, None)]
    row = ai_usage.usage_by_user()[0]
    assert (row['user_id'], row['calls'], row['input_tokens'], row['output_tokens']) == (7, 1, 100, 20)
    assert row['charged_micro'] == 120      # 100 input + 20 output tokens at $1 per million


def test_voice_reservations_obey_the_person_limit_too(ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_WHISPER_USD_PER_HOUR', '0.04')
    monkeypatch.setenv('STUDIOOS_USER_DAILY_USD_CAP', '0.0001')            # 10 s of audio costs about $0.00011
    with ai_usage.billing_context(user_id=7, purpose='voice'):
        with pytest.raises(RuntimeError, match='daily AI allowance'):
            ai_usage.reserve_audio('groq', 'whisper-fictional', 5)


def test_at_the_same_moment_the_limit_still_holds(ledger, monkeypatch):
    """Ten requests from one person at once: only the two the limit allows get a reservation."""
    monkeypatch.setenv('STUDIOOS_USER_DAILY_USD_CAP', '0.005')
    outcomes = []
    gate = threading.Barrier(10)

    def worker():
        with ai_usage.billing_context(user_id=7, purpose='chat'):
            gate.wait()
            try:
                reserve()
                outcomes.append('ok')
            except RuntimeError:
                outcomes.append('blocked')

    threads = [threading.Thread(target=worker) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert outcomes.count('ok') == 2 and outcomes.count('blocked') == 8
    assert len(rows(ledger, "status='reserved'")) == 2


def test_an_older_ledger_file_is_upgraded_in_place_and_keeps_its_rows(tmp_path, monkeypatch, client):
    path = tmp_path / 'old.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE ai_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, provider TEXT NOT NULL,
            model TEXT NOT NULL, reserved_micro INTEGER NOT NULL, charged_micro INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER,
            output_tokens INTEGER, status TEXT NOT NULL, raw_output TEXT, error TEXT, created_at TEXT NOT NULL)''')
        db.execute("INSERT INTO ai_calls (day,provider,model,reserved_micro,status,created_at) VALUES ('2026-01-01','claude','m',500,'settled','2026-01-01T00:00:00+00:00')")
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(path))
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '10')
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', '{"claude:fictional-review":{"input":1,"output":1}}')
    with ai_usage.billing_context(user_id=7):
        reserve()
    with sqlite3.connect(path) as db:
        names = {r[1] for r in db.execute('PRAGMA table_info(ai_calls)')}
        assert {'elapsed_ms', 'user_id', 'turn_id', 'purpose', 'attempt'} <= names
        assert db.execute('SELECT COUNT(*), SUM(user_id IS NULL) FROM ai_calls').fetchone() == (2, 1)    # the old row is untouched


def test_stored_provider_output_is_dropped_after_thirty_days_and_hidden_outside_the_benchmark(tmp_path, monkeypatch, client):
    path = tmp_path / 'raw.sqlite3'
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    new = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    ai_usage._READY.discard(path.resolve())
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE ai_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, provider TEXT NOT NULL,
            model TEXT NOT NULL, reserved_micro INTEGER NOT NULL, charged_micro INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER,
            output_tokens INTEGER, status TEXT NOT NULL, raw_output TEXT, error TEXT, created_at TEXT NOT NULL, elapsed_ms INTEGER)''')
        for stamp, text in ((old, 'fictional old output'), (new, 'fictional recent output')):
            db.execute("INSERT INTO ai_calls (day,provider,model,reserved_micro,status,raw_output,created_at) VALUES ('2026-01-01','claude','m',1,'settled',?,?)", (text, stamp))
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(path))
    monkeypatch.delenv('STUDIOOS_LIVE_TEST_ONLY', raising=False)
    assert ai_usage.last_call()['raw_output'] is None                  # hidden in live use whatever is stored
    with sqlite3.connect(path) as db:
        stored = [r[0] for r in db.execute('SELECT raw_output FROM ai_calls ORDER BY id')]
    assert stored == [None, 'fictional recent output']                  # the 31-day-old output was dropped on start
    monkeypatch.setenv('STUDIOOS_LIVE_TEST_ONLY', 'true')
    assert ai_usage.last_call()['raw_output'] == 'fictional recent output'


def _spy_that_reserves(monkeypatch, seen):
    """Stand in for the chat turn and make a real reservation from inside it, as a model call would."""
    from studioos import main

    def spy(v, user, db):
        seen.append(ai_usage.current_context())
        reserve()
        return {'reply': 'fictional', 'session_id': 's'}

    monkeypatch.setattr(main, '_complete_chat_turn', spy)


def test_chat_endpoint_attributes_every_reservation_to_the_person_and_a_fresh_turn(admin, ledger, monkeypatch):
    from tests.conftest import write
    seen = []
    _spy_that_reserves(monkeypatch, seen)
    me = admin.get('/api/auth/me').json()['user']['id']
    write(admin, 'post', '/api/chat', {'message': 'hello'})
    write(admin, 'post', '/api/chat', {'message': 'hello again'})
    first, second = rows(ledger)
    assert first[0] == second[0] == me and first[2] == second[2] == 'chat'
    assert len(first[1]) == 32 and first[1] != second[1]                 # a server-made id, new for every turn
    assert ai_usage.current_context() is None


def test_the_turn_limit_applies_to_a_real_chat_turn(admin, ledger, monkeypatch):
    """The turn limit is live in chat: one turn's lookup rounds stop at the limit, the next turn starts fresh."""
    from studioos import main
    from tests.conftest import write
    monkeypatch.setenv('STUDIOOS_TURN_USD_CAP', '0.005')
    outcomes = []

    def three_rounds(v, user, db):
        for _ in range(3):
            try:
                reserve()
                outcomes.append('ok')
            except RuntimeError:
                outcomes.append('blocked')
        return {'reply': 'fictional', 'session_id': 's'}

    monkeypatch.setattr(main, '_complete_chat_turn', three_rounds)
    write(admin, 'post', '/api/chat', {'message': 'one'})
    write(admin, 'post', '/api/chat', {'message': 'two'})
    assert outcomes == ['ok', 'ok', 'blocked', 'ok', 'ok', 'blocked']


def test_a_stored_chat_turn_names_the_person_on_the_worker(admin, ledger, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    seen = []
    _spy_that_reserves(monkeypatch, seen)
    me = admin.get('/api/auth/me').json()['user']['id']
    admin.post('/api/ai/turns', json={'message': 'hello', 'client_request_id': 'fictional-turn-1'},
               headers={'X-CSRF-Token': admin.cookies.get('studioos_csrf', '')})
    got = rows(ledger)
    assert got and got[0][0] == me and got[0][2] == 'chat' and len(got[0][1]) == 36      # the stored turn's own id


def test_a_chat_turn_that_does_not_say_who_it_is_for_never_starts():
    from studioos import main
    from types import SimpleNamespace
    with pytest.raises(RuntimeError, match='did not say who it is for'):
        main._chat_turn(SimpleNamespace(message='hi', attachment_ids=[], session_id=''), SimpleNamespace(id=1, role='admin'), None)


def test_the_connector_chat_names_the_person(admin, ledger, monkeypatch):
    from studioos import main
    from tests.test_v093_mcp_app import call, key, on
    on(monkeypatch)
    me = admin.get('/api/auth/me').json()['user']['id']

    def spy(v, user, db):
        reserve()
        return {'reply': 'fictional', 'session_id': v.session_id}

    monkeypatch.setattr(main, '_chat_turn', spy)
    token = key(admin, scope='read_draft').json()['token']
    call(admin, token, 'create_draft', {'message': 'Log expense 100 for fictional supplier'})
    got = rows(ledger)
    assert got and got[0][0] == me and got[0][2] == 'mcp' and len(got[0][1]) == 32


def test_a_restored_context_works_on_another_thread():
    """A worker that picks up a stored turn restores its context itself: contexts do not cross threads on their own."""
    ctx = ai_usage.BillingContext(user_id=9, turn_id='stored-turn', purpose='chat', attempt=1)
    seen = {}

    def worker():
        seen['before'] = ai_usage.current_context()
        with ai_usage.use_context(ctx):
            seen['inside'] = ai_usage.current_context()
        seen['after'] = ai_usage.current_context()

    with ai_usage.billing_context(user_id=1):
        t = threading.Thread(target=worker)
        t.start()
        t.join()
    assert seen['before'] is None and seen['inside'] == ctx and seen['after'] is None


def test_a_live_call_stores_no_provider_output(ledger, monkeypatch):
    from studioos import providers
    monkeypatch.setenv('STUDIOOS_ALLOW_LIVE_AI', 'true')
    monkeypatch.setenv('STUDIOOS_ENV', 'test')
    body = {'max_tokens': 1000, 'messages': [{'role': 'user', 'content': 'fictional question'}]}
    with ai_usage.billing_context(user_id=7, purpose='chat'):
        got = providers._metered_live_request('claude', 'fictional-review', body, lambda: ('fictional answer text', (100, 20)))
    assert got == 'fictional answer text'
    with sqlite3.connect(ledger) as db:
        assert db.execute('SELECT raw_output, status FROM ai_calls').fetchall() == [('', 'settled')]


def test_old_provider_output_is_dropped_daily_while_the_server_runs(ledger):
    with ai_usage.billing_context(user_id=7):
        reserve()                                                          # the first reservation does the day's clean-up
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    with sqlite3.connect(ledger) as db:
        db.execute("INSERT INTO ai_calls (day,provider,model,reserved_micro,status,raw_output,created_at) VALUES ('2026-01-01','claude','m',1,'settled','fictional old output',?)", (old,))
    with ai_usage.billing_context(user_id=7):
        reserve()                                                          # the same day: no second clean-up
    with sqlite3.connect(ledger) as db:
        assert db.execute("SELECT raw_output FROM ai_calls WHERE day='2026-01-01'").fetchone()[0] == 'fictional old output'
    ai_usage._LAST_PURGE.clear()                                            # a day later
    with ai_usage.billing_context(user_id=7):
        reserve()
    with sqlite3.connect(ledger) as db:
        assert db.execute("SELECT raw_output FROM ai_calls WHERE day='2026-01-01'").fetchone()[0] is None


@pytest.mark.parametrize('message, expected', [
    ('Your daily AI allowance is used up; no model call was made. Try again tomorrow or ask the Admin.', 'daily AI allowance is used up'),
    ('This request reached its AI spending limit; no further model call was made.', 'used up its AI spending limit'),
    ('STUDIOOS_USER_DAILY_USD_CAP must be a positive finite number of US dollars, or left empty for no limit', 'not set up correctly'),
    ('This AI call did not say who it is for; no model call was made.', 'not set up correctly'),
])
def test_people_see_plain_words_for_the_new_limits(message, expected):
    from studioos.providers import friendly_ai_error
    said = friendly_ai_error(RuntimeError(message))
    assert expected in said and 'STUDIOOS_' not in said
