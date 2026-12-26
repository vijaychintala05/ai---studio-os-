"""Stored chat turns: the lifecycle that lets a phone lose its connection and come back (AI Chat V2, see CHAT_V2_PLAN.md).

A turn is one request the person sent. It is stored first, run by a worker that does not depend on the browser connection, and
reports ordered events that a client can replay from the last one it saw. The conversation itself (the messages, the drafts, the
tickets) is still written by the existing chat pipeline, so the hash-chained history stays the one record of what was said.

Rules kept here:
* A retried send (the same ``client_request_id`` and the same request) returns the same turn; a different request under the same
  id is refused.
* A turn is run at most once. A turn that was running when its worker disappeared becomes ``interrupted``; the person sends it
  again as a new request. (The older chat pipeline is not yet one transaction, so running it a second time could repeat a draft.)
* Events are a transport buffer. Replay re-checks the person's current access: protected events written under a different
  access scope are withheld and replaced by one notice.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import timedelta

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.orm import aliased
from sqlalchemy.exc import IntegrityError

from .ai_turn_models import AiTurn, AiTurnEvent
from .db import ChatSession, User, now

LEASE_SECONDS = 90
REQUEST_ID_RE = re.compile(r'^[A-Za-z0-9_-]{8,64}$')
PROTECTED_KINDS = ('text_delta', 'text_final', 'block', 'draft', 'question')
FINISHED = ('done', 'failed', 'cancelled', 'interrupted')
MAX_EVENT_PAGE = 500
ACCESS_CHANGED_TEXT = 'Your access changed while this was running, so the answer is not shown. Ask again.'


class TurnError(Exception):
    """A request the person can fix. ``status`` is the HTTP code the route answers with."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def current_scope(db, user) -> str:
    """The same access fingerprint the chat uses for its memory and its stored cards."""
    from .access import visible_project_ids
    from .chat_query import active_projects, scope_key
    return scope_key(user.role, active_projects(db, visible_project_ids(db, user)))


def _fingerprint(request: dict) -> str:
    return hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _clean_request(raw: dict) -> dict:
    """Only the fields the chat pipeline reads, in a fixed shape, so the same request always hashes the same."""
    attachments = raw.get('attachment_ids') or []
    mentions = [{'kind': str(m['kind']), 'id': int(m['id'])} for m in raw.get('mentions') or []]
    screen = {k: v for k, v in (raw.get('on_screen') or {}).items() if v is not None}
    return {**({'mentions': mentions} if mentions else {}),        # only when used, so older requests keep their fingerprint
            **({'on_screen': screen} if screen else {}),
            'message': str(raw.get('message') or '').strip(), 'session_id': raw.get('session_id') or '',
            'project_id': raw.get('project_id'), 'active_task_id': raw.get('active_task_id'),
            'attachment_ids': [int(a) for a in attachments], 'revision': raw.get('revision'),
            'revise_reply_id': raw.get('revise_reply_id'), 'card_protocol': raw.get('card_protocol') or 'studioos'}


def create_turn(db, user, raw_request: dict, client_request_id: str, *, origin: str = 'interactive'):
    """Store a turn and queue it. Returns (turn, created). The same request sent again returns the same turn."""
    if not REQUEST_ID_RE.match(client_request_id or ''):
        raise TurnError(422, 'The request id must be 8 to 64 letters, numbers, dashes or underscores.')
    request = _clean_request(raw_request)
    if not request['message']:
        raise TurnError(422, 'Write a message first.')
    fingerprint = _fingerprint(request)

    def existing():
        return db.scalar(select(AiTurn).where(AiTurn.user_id == user.id, AiTurn.client_request_id == client_request_id))

    found = existing()
    if found is not None:
        if found.request_hash != fingerprint:
            raise TurnError(409, 'That request id was already used for a different message. Send it again as a new request.')
        return found, False
    scope = current_scope(db, user)
    try:
        with db.begin_nested():            # a lost race leaves no stray conversation behind
            session_id = request['session_id']
            if session_id:
                session = db.get(ChatSession, session_id)
                if session is None or session.user_id != user.id:
                    raise TurnError(404, 'Conversation not found.')
            else:
                session = ChatSession(id=str(uuid.uuid4()), user_id=user.id, pending=None, memory_scope_hash=scope)
                db.add(session)
                db.flush()
                request['session_id'] = session.id
            turn = AiTurn(id=str(uuid.uuid4()), user_id=user.id, session_id=session.id, client_request_id=client_request_id,
                          request_hash=fingerprint, status='queued', origin=origin, request=request, access_scope=scope)
            db.add(turn)
            db.flush()
            emit(db, turn.id, 'status', {'state': 'queued'}, scope)
    except IntegrityError:
        found = existing()
        if found is None:
            raise
        if found.request_hash != fingerprint:
            raise TurnError(409, 'That request id was already used for a different message. Send it again as a new request.') from None
        return found, False
    return turn, True


def emit(db, turn_id: str, kind: str, payload: dict, scope: str = '') -> int:
    """Append one event. The number comes from one atomic update of the turn, so two writers never share a number."""
    seq = db.execute(update(AiTurn).where(AiTurn.id == turn_id).values(last_seq=AiTurn.last_seq + 1)
                     .returning(AiTurn.last_seq).execution_options(synchronize_session=False)).scalar_one()
    db.add(AiTurnEvent(turn_id=turn_id, seq=seq, kind=kind, payload=payload, scope=scope))
    db.flush()
    return seq


def _give_back_if_crowded(db, turn, owner: str) -> bool:
    """After a claim is committed: if this person has another running turn, put this one back to 'queued' (conditional update,
    only while it is still this worker's running turn) and return True."""
    running = db.scalar(select(func.count()).select_from(AiTurn).where(AiTurn.user_id == turn.user_id, AiTurn.status == 'running'))
    if running <= 1:
        return False
    db.execute(update(AiTurn).where(AiTurn.id == turn.id, AiTurn.status == 'running', AiTurn.lease_owner == owner)
               .values(status='queued', lease_owner=None, lease_expires_at=None, started_at=None, attempt=AiTurn.attempt - 1)
               .execution_options(synchronize_session=False))
    db.commit()
    return True


def claim_next(db, owner: str, only_turn_id: str | None = None):
    """Take the oldest queued turn, if its conversation and its person have nothing running. None when there is nothing to do.

    The claim is one conditional update, so two workers cannot take the same turn; the database also refuses a second running
    turn in one conversation.

    One person has one running turn. A unique index would need a schema change, so it is kept in two steps instead:
    1. the claiming UPDATE itself says "and this person has no running turn" (NOT EXISTS). On SQLite writes take turns, so that is
       enough. On PostgreSQL (read committed) two such updates for two conversations of one person can both pass, because
       neither sees the other's uncommitted claim.
    2. so, after the claim is committed, the worker looks again. If this person now has another running turn, the claim is given
       back (the turn goes back to 'queued', untouched, to be taken on a later poll). When both see each other, both give back;
       that is safe and rare, and one of them wins the next time. The worker never starts a turn before this check passes.

    ``only_turn_id`` makes the claim consider that one turn only (inline mode runs just the turn its own request stored)."""
    busy_sessions = select(AiTurn.session_id).where(AiTurn.status == 'running')
    busy_users = select(AiTurn.user_id).where(AiTurn.status == 'running')
    wanted = select(AiTurn).where(AiTurn.status == 'queued', AiTurn.session_id.not_in(busy_sessions),
                                  AiTurn.user_id.not_in(busy_users))
    if only_turn_id is not None:
        wanted = wanted.where(AiTurn.id == only_turn_id)
    queued = db.scalars(wanted.order_by(AiTurn.created_at, AiTurn.id).limit(10)).all()
    for turn in queued:
        started = now()
        other = aliased(AiTurn)
        try:
            claimed = db.execute(update(AiTurn).where(
                AiTurn.id == turn.id, AiTurn.status == 'queued',
                ~exists().where(other.user_id == AiTurn.user_id, other.status == 'running'))
                                 .values(status='running', lease_owner=owner, lease_expires_at=started + timedelta(seconds=LEASE_SECONDS),
                                         started_at=started, attempt=AiTurn.attempt + 1)
                                 .execution_options(synchronize_session=False)).rowcount
            if claimed != 1:
                db.rollback()
                continue
            db.commit()
        except IntegrityError:             # another worker started this conversation first
            db.rollback()
            continue
        if _give_back_if_crowded(db, turn, owner):     # step 2
            continue
        emit(db, turn.id, 'status', {'state': 'running'}, turn.access_scope)
        db.commit()
        db.refresh(turn)
        return turn
    return None


def heartbeat(db, turn_id: str, owner: str) -> bool:
    """Extend the lease of a turn this worker is running. False when the turn is no longer this worker's (it was reaped)."""
    changed = db.execute(update(AiTurn).where(AiTurn.id == turn_id, AiTurn.lease_owner == owner, AiTurn.status == 'running')
                         .values(lease_expires_at=now() + timedelta(seconds=LEASE_SECONDS))
                         .execution_options(synchronize_session=False)).rowcount
    db.commit()
    return changed == 1


def _clear_preview(db, turn_id: str) -> None:
    """Empty the words shown while the answer was being written. The saved answer replaces them; a stopped one is not kept.
    The events stay, so the numbering a phone follows has no gap."""
    db.execute(update(AiTurnEvent).where(AiTurnEvent.turn_id == turn_id, AiTurnEvent.kind == 'text_delta')
               .values(payload={}).execution_options(synchronize_session=False))


def finish(db, turn_id: str, owner: str, *, status: str = 'done', reply_message_id: int | None = None,
           user_message_id: int | None = None,
           error_code: str | None = None, error_detail: str | None = None, message: str = '') -> bool:
    """End a turn this worker owns. Cancelling during a run still ends as ``cancelled`` (what the run already wrote stays),
    except that a finished turn with a saved reply stays ``done``: a Stop that arrives after the reply was saved must not hide it.

    Returns False when the turn was already ended by someone else (the reaper), so the late result is dropped."""
    turn = db.scalar(select(AiTurn).where(AiTurn.id == turn_id).with_for_update())
    if turn is None or turn.status != 'running' or turn.lease_owner != owner:
        db.rollback()
        return False
    if status == 'done' and turn.cancel_requested and reply_message_id is None:
        status = 'cancelled'
    turn.status, turn.finished_at, turn.lease_owner, turn.lease_expires_at = status, now(), None, None
    turn.error_code, turn.error_detail = error_code, (error_detail or None) and error_detail[:1000]
    if reply_message_id is not None:
        turn.reply_message_id = reply_message_id
    if user_message_id is not None:
        turn.user_message_id = user_message_id
    if status == 'failed':
        emit(db, turn.id, 'error', {'code': error_code or 'failed', 'message': message or 'This did not finish. Try again.'}, '')
    if status == 'cancelled':
        emit(db, turn.id, 'status', {'state': 'cancelled'}, '')
    _clear_preview(db, turn.id)
    emit(db, turn.id, 'done', {'status': status, 'reply_message_id': turn.reply_message_id}, '')
    db.commit()
    return True


def reap_expired(db) -> int:
    """A turn whose worker stopped renewing its lease is interrupted, never run again by itself.

    Each turn is ended by its own conditional update (still running, lease still expired), so two reapers, or a reaper and
    ``finish``, never both act on one turn; events are written only for the turns this call really changed."""
    expired = db.scalars(select(AiTurn.id).where(AiTurn.status == 'running', AiTurn.lease_expires_at < now())).all()
    changed = 0
    for turn_id in expired:
        moment = now()
        did = db.execute(update(AiTurn).where(AiTurn.id == turn_id, AiTurn.status == 'running', AiTurn.lease_expires_at < moment)
                         .values(status='interrupted', finished_at=moment, lease_owner=None, lease_expires_at=None,
                                 error_code='worker_lost').execution_options(synchronize_session=False)).rowcount
        if did != 1:
            db.rollback()
            continue
        reply = db.scalar(select(AiTurn.reply_message_id).where(AiTurn.id == turn_id))
        emit(db, turn_id, 'error', {'code': 'worker_lost', 'message': 'This was interrupted. Send it again.'}, '')
        _clear_preview(db, turn_id)
        emit(db, turn_id, 'done', {'status': 'interrupted', 'reply_message_id': reply}, '')
        db.commit()
        changed += 1
    return changed


def cancel(db, user, turn_id: str) -> AiTurn:
    """Stop a waiting turn now; ask a running one to end as cancelled. Only the person who sent it."""
    turn = db.scalar(select(AiTurn).where(AiTurn.id == turn_id, AiTurn.user_id == user.id).with_for_update())
    if turn is None:
        raise TurnError(404, 'Not found.')
    if turn.status == 'queued':
        # One conditional update: it only cancels a turn that is still queued at this very moment. If a worker claimed it
        # first, nothing is cancelled here and the person's Stop is recorded on the running turn instead.
        cancelled = db.execute(update(AiTurn).where(AiTurn.id == turn_id, AiTurn.status == 'queued')
                               .values(status='cancelled', finished_at=now(), cancel_requested=True)
                               .execution_options(synchronize_session=False)).rowcount
        if cancelled == 1:
            emit(db, turn_id, 'status', {'state': 'cancelled'}, '')
            emit(db, turn_id, 'done', {'status': 'cancelled', 'reply_message_id': None}, '')
        else:
            db.execute(update(AiTurn).where(AiTurn.id == turn_id, AiTurn.status == 'running')
                       .values(cancel_requested=True).execution_options(synchronize_session=False))
    elif turn.status == 'running':
        turn.cancel_requested = True
    db.commit()
    db.refresh(turn)
    return turn


def get_turn(db, user, turn_id: str) -> AiTurn:
    """The person's own turn only. Anyone else's looks like a turn that does not exist."""
    turn = db.scalar(select(AiTurn).where(AiTurn.id == turn_id, AiTurn.user_id == user.id))
    if turn is None or not db.scalar(select(User.active).where(User.id == user.id)):
        raise TurnError(404, 'Not found.')
    return turn


def events_after(db, user, turn: AiTurn, after_seq: int = 0, limit: int = MAX_EVENT_PAGE) -> list[dict]:
    """Events after ``after_seq``, in order, under the person's access right now.

    A protected event is withheld if the person has since lost a project or changed role. One ``access_changed`` notice stands in for a run of
    them, so the numbering the client follows never has a gap it would wait on."""
    rows = db.scalars(select(AiTurnEvent).where(AiTurnEvent.turn_id == turn.id, AiTurnEvent.seq > max(0, after_seq))
                      .order_by(AiTurnEvent.seq).limit(max(1, min(limit, MAX_EVENT_PAGE)))).all()
    from .chat_sources import covered_scopes, hidden_message_ids
    scopes = covered_scopes(db, user)
    hidden = hidden_message_ids(db, user, turn.session_id) if turn.session_id else set()
    out: list[dict] = []
    for row in rows:
        reply = (row.payload or {}).get('reply')
        reply_id = reply.get('message_id') if isinstance(reply, dict) else None
        withheld = row.kind in PROTECTED_KINDS and (
            (row.scope and row.scope not in scopes) or turn.reply_message_id in hidden or reply_id in hidden
        )
        if withheld:
            if out and out[-1]['kind'] == 'access_changed':
                out[-1]['seq'] = row.seq
                continue
            out.append({'seq': row.seq, 'kind': 'access_changed', 'payload': {'message': ACCESS_CHANGED_TEXT}})
        else:
            out.append({'seq': row.seq, 'kind': row.kind, 'payload': row.payload})
    return out


def purge_finished_events(db, days: int) -> int:
    """Delete the events (not the turns, not the conversation) of turns that finished more than ``days`` days ago."""
    if days < 1:
        raise ValueError('Keep events for at least one day.')
    old = select(AiTurn.id).where(AiTurn.status.in_(FINISHED), AiTurn.finished_at < now() - timedelta(days=days))
    deleted = db.execute(delete(AiTurnEvent).where(AiTurnEvent.turn_id.in_(old))
                         .execution_options(synchronize_session=False)).rowcount
    db.commit()
    return deleted
