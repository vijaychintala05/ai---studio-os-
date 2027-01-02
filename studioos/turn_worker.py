"""Runs stored chat turns (AI Chat V2). See ``ai_turns`` for the lifecycle and CHAT_V2_PLAN.md for the design.

``STUDIOOS_TURN_WORKER`` chooses how turns run:
* ``thread`` (default): a daemon thread inside the app claims and runs them, independent of any browser connection;
* ``inline``: the request that stored the turn runs it before answering (tests, and a simple local setup);
* ``off``: nothing runs them (another process, or a pause).

The same ``run_pending`` can be started by a separate process later with ``python -m studioos.turn_worker``.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid

from sqlalchemy import event, select
from sqlalchemy.sql import func

from . import ai_turns
from .ai_turn_models import AiTurn
from .db import ApprovalTicket, ApprovalTicketItem, SessionLocal, User

log = logging.getLogger('studioos.turns')
_THREAD: threading.Thread | None = None
_THREADS: list[threading.Thread] = []
_STOP = threading.Event()
_WAKE = threading.Event()
POLL_SECONDS = 2.0
HEARTBEAT_SECONDS = 25.0      # well inside the 90 s lease
PLAIN_FAILURE = 'This did not finish. Nothing was saved from it. Try again.'
DRAFTED_FAILURE = 'The answer did not finish, but change request #{} was made from it. Look at it in the Inbox before you ask again.'
SAVED_FAILURE = 'The reply was saved, but something went wrong afterwards. Check the conversation before asking again.'


class TurnStopped(Exception):
    """The turn was cancelled, or is no longer this worker's (it was interrupted). Raised just before a commit so nothing is saved."""


def worker_count() -> int:
    raw = os.environ.get('STUDIOOS_TURN_WORKERS', '').strip()
    return min(max(int(raw), 1), 16) if raw.isdigit() else 3


def max_seconds() -> float:
    """How long the heartbeat keeps renewing one turn's lease. After this it stops, and the reaper marks the turn interrupted
    once the lease runs out. So the real limit is about this value plus up to ``ai_turns.LEASE_SECONDS`` (90 s), not exactly it."""
    try:
        value = float(os.environ.get('STUDIOOS_TURN_MAX_SECONDS', '').strip() or 180)
    except ValueError:
        value = 180.0
    return value if value > 0 else 180.0


def mode() -> str:
    value = os.environ.get('STUDIOOS_TURN_WORKER', 'thread').strip().lower()
    return value if value in ('thread', 'inline', 'off') else 'thread'


def default_runner(db, user, turn):
    """Run the existing chat pipeline for this turn. Returns its reply (a dict). Imported late: ``main`` imports the routes."""
    from . import main
    request = dict(turn.request or {})
    return main._complete_chat_turn(main.ChatIn(**request), user, db)


def _reply_message_id(db, session_id: str, after_id: int, reply=None) -> int | None:
    """The message this turn's reply was saved as. The pipeline's own answer names it (``message_id``) and is trusted when it is
    an assistant message of this conversation newer than ``after_id`` (the newest message when the turn started). Without it
    (the pipeline failed after saving) the earliest assistant message after ``after_id`` is this turn's: one person has one
    running turn, and a turn stores one reply."""
    from .db import ChatMessage
    named = reply.get('message_id') if isinstance(reply, dict) else None
    if isinstance(named, int):
        found = db.scalar(select(ChatMessage.id).where(ChatMessage.id == named, ChatMessage.session_id == session_id,
                                                       ChatMessage.id > after_id, ChatMessage.speaker == 'assistant'))
        if found is not None:
            return found
    return db.scalar(select(ChatMessage.id).where(ChatMessage.session_id == session_id, ChatMessage.id > after_id,
                                                  ChatMessage.speaker == 'assistant').order_by(ChatMessage.id.asc()).limit(1))


def _user_message_id(db, session_id: str, after_id: int, reply=None) -> int | None:
    """The person's own message this turn answered. The pipeline names it in its reply (``user_message_id``); it is trusted only
    when it is a 'user' message of this conversation newer than ``after_id``. Without it, the message is used only when exactly
    one 'user' message of this conversation is newer than ``after_id`` (one running turn per conversation). Otherwise None:
    a wrong link is worse than none."""
    from .db import ChatMessage
    named = reply.get('user_message_id') if isinstance(reply, dict) else None
    if isinstance(named, int):
        found = db.scalar(select(ChatMessage.id).where(ChatMessage.id == named, ChatMessage.session_id == session_id,
                                                       ChatMessage.id > after_id, ChatMessage.speaker == 'user'))
        if found is not None:
            return found
    rows = db.scalars(select(ChatMessage.id).where(ChatMessage.session_id == session_id, ChatMessage.id > after_id,
                                                   ChatMessage.speaker == 'user').order_by(ChatMessage.id.asc()).limit(2)).all()
    return rows[0] if len(rows) == 1 else None


def _drafted_request(db, session_id, before):
    """The request this turn had already put in the Inbox before it failed, or None."""
    return db.scalar(select(ApprovalTicketItem.ticket_id).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
        ApprovalTicket.session_id == session_id, ApprovalTicketItem.source_message_id > (before or 0)).order_by(ApprovalTicketItem.id.desc()).limit(1))


def _plain_failure(error) -> str:
    """What the person is told. Only known plain-words causes (allowances, a refused request) are shown; the rest stays in the owner-only detail."""
    detail = getattr(error, 'detail', None)
    if getattr(error, 'status_code', None) and isinstance(detail, str):
        return detail[:300]
    from .tickets import CHAT_USED
    if str(error) == CHAT_USED:            # it says what to do next
        return CHAT_USED
    low = str(error).casefold()
    if isinstance(error, RuntimeError) and any(k in low for k in ('daily ai allowance', 'spending limit', 'did not say who')):
        from .providers import friendly_ai_error
        return friendly_ai_error(error)[:300]
    return PLAIN_FAILURE


def _keep_alive(turn_id: str, owner: str):
    """Extend the lease while the pipeline runs, so a slow answer is not mistaken for a dead worker. Returns a stop function.

    The beat stops by itself after ``max_seconds()``: a hung provider call cannot hold the lease forever; the reaper then
    marks the turn interrupted, and when the stuck call finally returns, its commit is refused (``_commit_guard``)."""
    done = threading.Event()
    deadline = time.monotonic() + max_seconds()

    def beat():
        while not done.wait(HEARTBEAT_SECONDS):
            if time.monotonic() >= deadline:
                log.warning('Chat turn %s ran past its time limit; its lease is no longer renewed', turn_id)
                return
            try:
                with SessionLocal() as db:
                    if not ai_turns.heartbeat(db, turn_id, owner):
                        return
            except Exception:
                log.exception('Turn heartbeat failed')

    threading.Thread(target=beat, name='turn-heartbeat', daemon=True).start()
    return done.set


def _end(turn_id: str, owner: str, **kw) -> bool:
    """Close a turn in a fresh session (the chat pipeline leaves its own session marked as an AI session, which may not write turn rows)."""
    with SessionLocal() as db:
        return ai_turns.finish(db, turn_id, owner, **kw)


def _commit_guard(turn_id: str, owner: str):
    """A ``before_commit`` check for the pipeline's session (the old stream.check()). Under a row lock on the turn it
    confirms the turn is still running, still this worker's, not cancelled and its lease has not run out. Otherwise it raises, which rolls the
    commit back, so a stopped turn leaves no reply and no draft behind. The lock is held until the commit finishes, so a
    Stop arriving at that moment waits and cannot slip in half way.

    Only the real commit is checked. SQLAlchemy also calls this when a savepoint closes; that keeps nothing by itself, and a
    lock taken there would stay for the whole AI call, blocking the live text, the heartbeat and Stop on PostgreSQL."""
    def check(session):
        if session.in_nested_transaction():
            return
        row = session.execute(select(AiTurn.status, AiTurn.lease_owner, AiTurn.cancel_requested,
                                     (AiTurn.lease_expires_at < func.now()).label('expired'))
                              .where(AiTurn.id == turn_id).with_for_update()).first()
        if row is None or row.status != 'running' or row.lease_owner != owner or row.cancel_requested or row.expired:
            raise TurnStopped('The turn was stopped before this could be saved')
    return check


def _finish_saved(turn_id: str, owner: str, scope: str, reply_id: int, error, before: int = 0) -> str:
    """The reply is already stored, but something failed afterwards. The turn is done (not failed) and points at the reply."""
    with SessionLocal() as db:
        if not ai_turns.heartbeat(db, turn_id, owner):
            return 'skipped'
        session_id = db.get(AiTurn, turn_id).session_id
        user_id = _user_message_id(db, session_id, before)
        ai_turns.emit(db, turn_id, 'text_final', {'reply': {'session_id': session_id, 'message_id': reply_id,
                                                          'reply': SAVED_FAILURE}}, scope)
        db.commit()
    return 'done' if _end(turn_id, owner, reply_message_id=reply_id, user_message_id=user_id, error_code=type(error).__name__[:40],
                          error_detail=str(error)) else 'skipped'


def _finish_with_reply(turn_id: str, owner: str, scope: str, session_id: str, before: int, reply) -> str:
    """Send the saved reply to the person and end the turn as done (even if a Stop arrived after the reply was saved)."""
    with SessionLocal() as db:
        reply_id = _reply_message_id(db, session_id, before, reply)
        user_id = _user_message_id(db, session_id, before, reply)
        if not ai_turns.heartbeat(db, turn_id, owner):
            return 'skipped'
        ai_turns.emit(db, turn_id, 'text_final', {'reply': reply}, scope)
        db.commit()
    return 'done' if _end(turn_id, owner, reply_message_id=reply_id, user_message_id=user_id) else 'skipped'


def run_turn(turn_id: str, owner: str, runner=None) -> str:
    """Run one claimed turn to its end and return its final status. Never raises."""
    from . import ai_usage, chat_sources, live_reply
    from .db import ChatMessage
    runner = runner or default_runner
    with SessionLocal() as db:
        turn = db.get(AiTurn, turn_id)
        user = db.get(User, turn.user_id) if turn else None
        if turn is None or turn.status != 'running' or turn.lease_owner != owner:
            return 'skipped'
        scope, session_id, attempt = turn.access_scope, turn.session_id, turn.attempt or 1
        cancelled = turn.cancel_requested
        active = bool(user and user.active)
        changed = active and scope not in chat_sources.covered_scopes(db, user)
        before = db.scalar(select(ChatMessage.id).where(ChatMessage.session_id == session_id)
                           .order_by(ChatMessage.id.desc()).limit(1)) or 0
    if not active:
        _end(turn_id, owner, status='failed', error_code='no_access', message='You can no longer use this.')
        return 'failed'
    if cancelled:
        _end(turn_id, owner, status='cancelled')
        return 'cancelled'
    if changed:       # access changed between sending and starting
        with SessionLocal() as db:
            ai_turns.emit(db, turn_id, 'access_changed', {'message': ai_turns.ACCESS_CHANGED_TEXT}, '')
            db.commit()
        _end(turn_id, owner, status='failed', error_code='access_changed',
             message='Your access changed before this started. Ask again.')
        return 'failed'
    context = ai_usage.BillingContext(user.id, turn_id, 'chat', max(0, attempt - 1))
    stop_beat = _keep_alive(turn_id, owner)
    reply = None
    try:
        with SessionLocal() as db:           # the pipeline's own session: it commits its own work
            work_user = db.get(User, user.id)
            db.info['write_source'] = 'api:POST /api/ai/turns'
            event.listen(db, 'before_commit', _commit_guard(turn_id, owner))
            if live_reply.enabled():
                db.info['live_reply'] = live_reply.LiveReply(turn_id, owner, scope)
            with ai_usage.use_context(context):
                reply = runner(db, work_user, db.get(AiTurn, turn_id))
            db.commit()
    except TurnStopped:       # stopped or interrupted: the commit was refused, so nothing was saved
        stop_beat()
        if reply is not None:
            # The pipeline had already finished and saved its reply; only the closing commit was refused (a Stop landed in
            # between). The reply exists, so the turn ends as done with it, never as a bare "cancelled".
            return _finish_with_reply(turn_id, owner, scope, session_id, before, reply)
        with SessionLocal() as db:
            cancelled_now = bool(db.scalar(select(AiTurn.cancel_requested).where(AiTurn.id == turn_id)))
        if cancelled_now:
            _end(turn_id, owner, status='cancelled')
            return 'cancelled'
        return 'skipped'
    except Exception as error:      # the person sees plain words; the cause goes to the owner-only detail
        stop_beat()
        log.warning('Chat turn %s failed: %s', turn_id, type(error).__name__)
        with SessionLocal() as db:
            saved = _reply_message_id(db, session_id, before)
        if saved is not None:       # the pipeline had already committed its reply: do not say nothing was saved
            return _finish_saved(turn_id, owner, scope, saved, error, before)
        with SessionLocal() as db:
            drafted = _drafted_request(db, session_id, before)
        _end(turn_id, owner, status='failed', error_code=type(error).__name__[:40],
             error_detail=str(error), message=DRAFTED_FAILURE.format(drafted) if drafted else _plain_failure(error))
        return 'failed'
    stop_beat()
    return _finish_with_reply(turn_id, owner, scope, session_id, before, reply)


def run_pending(owner: str | None = None, runner=None, limit: int = 20, only_turn_id: str | None = None) -> int:
    """Claim and run queued turns until none can start. Returns how many ran. With ``only_turn_id`` only that turn is
    considered (inline mode: a request runs the turn it just stored, never other people's)."""
    owner = owner or f'{os.getpid()}-{uuid.uuid4().hex[:6]}'
    ran = 0
    while ran < limit:
        with SessionLocal() as db:
            ai_turns.reap_expired(db)
            turn = ai_turns.claim_next(db, owner, only_turn_id)
            turn_id = turn.id if turn else None
        if turn_id is None:
            break
        run_turn(turn_id, owner, runner)
        ran += 1
        if only_turn_id is not None:
            break
    return ran


EXPIRE_EVERY_SECONDS = 60.0
_LAST_EXPIRE = 0.0


def expire_if_due(clock=time.monotonic) -> int | None:
    """About once a minute, mark open drafts past their expiry as 'expired' (it only marks, never deletes). Returns how many
    were marked, or None when it was not due yet. A failure is logged and never stops the worker."""
    global _LAST_EXPIRE
    moment = clock()
    if _LAST_EXPIRE and moment - _LAST_EXPIRE < EXPIRE_EVERY_SECONDS:
        return None
    _LAST_EXPIRE = moment
    try:
        from .ai_drafts_store import expire_old_drafts
        with SessionLocal() as db:
            return expire_old_drafts(db)
    except Exception:
        log.exception('Draft expiry tick failed')
        return 0


def nudge() -> None:
    """Tell the worker thread there is something to do now."""
    _WAKE.set()


def _purge_days() -> int | None:
    """Events are only deleted when the owner has chosen how long to keep them (STUDIOOS_TURN_EVENT_DAYS). Off by default."""
    raw = os.environ.get('STUDIOOS_TURN_EVENT_DAYS', '').strip()
    return int(raw) if raw.isdigit() and int(raw) >= 1 else None


_GENERATION = 0


def _running() -> bool:
    return not _STOP.is_set() and any(t.is_alive() for t in _THREADS)


def start():
    """Start the worker threads (the app calls this at start-up). Returns the first thread, or None.

    ``STUDIOOS_TURN_WORKERS`` (default 3) turns can run at once, each person and each conversation still one at a time.
    One more small thread only reaps turns whose lease ran out, so a hung call can never keep its turn forever even
    when every worker is busy.

    Every start has its own generation number. A thread of an older start (one that did not end in time after ``stop()``)
    sees that the number moved on and leaves, so it can neither block a new start nor run alongside it."""
    global _THREAD, _THREADS, _GENERATION
    if mode() != 'thread' or _running():
        return None
    _GENERATION += 1
    generation = _GENERATION
    _THREADS = [t for t in _THREADS if t.is_alive()]          # drop the ones that are gone
    _STOP.clear()
    base = f'{os.getpid()}-{uuid.uuid4().hex[:6]}'

    def current() -> bool:
        return generation == _GENERATION and not _STOP.is_set()

    def loop(owner: str, first: bool):
        ticks = 0
        while current():
            try:
                run_pending(owner)
                ticks += 1
                if first:
                    expire_if_due()
                days = _purge_days()
                if first and days and ticks % 1800 == 0:
                    with SessionLocal() as db:
                        ai_turns.purge_finished_events(db, days)
            except Exception:           # never let the thread die
                log.exception('Turn worker tick failed')
            _WAKE.wait(POLL_SECONDS)
            _WAKE.clear()

    def reaper():
        while current():
            _STOP.wait(POLL_SECONDS)
            if not current():
                return
            try:
                with SessionLocal() as db:
                    ai_turns.reap_expired(db)
            except Exception:
                log.exception('Turn reaper tick failed')

    fresh = [threading.Thread(target=loop, args=(f'{base}-{n}', n == 0), name=f'studioos-turn-worker-{n}', daemon=True)
             for n in range(worker_count())]
    fresh.append(threading.Thread(target=reaper, name='studioos-turn-reaper', daemon=True))
    _THREADS = fresh
    for thread in fresh:
        thread.start()
    _THREAD = fresh[0]
    return _THREAD


def stop(timeout: float = 2.0) -> None:
    """Ask the worker threads to end and wait a short while for them (``timeout`` seconds in all). A thread busy with a long
    answer may still be alive afterwards; it leaves by itself once that answer is done, and ``start()`` does not wait for it."""
    global _THREAD, _THREADS
    _STOP.set()
    _WAKE.set()
    deadline = time.monotonic() + max(timeout, 0.0)
    for thread in list(_THREADS):
        if thread is not threading.current_thread():
            thread.join(max(deadline - time.monotonic(), 0.0))
    _THREADS = [t for t in _THREADS if t.is_alive()]
    if _THREAD is not None and not _THREAD.is_alive():
        _THREAD = None


if __name__ == '__main__':      # a separate worker process: python -m studioos.turn_worker
    import time
    from .db import init_db
    init_db()
    me = f'{os.getpid()}-{uuid.uuid4().hex[:6]}'
    while True:
        run_pending(me)
        time.sleep(POLL_SECONDS)
