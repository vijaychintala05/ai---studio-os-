"""AI Chat V2 turn API: send a message once, then read what happened as often as needed (a dropped phone connection loses nothing).

See CHAT_V2_PLAN.md."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ai_turns, turn_worker
from .ai_turn_models import AiTurn
from .chat_models import ChatIn
from .db import SessionLocal, User
from .deps import get_db as _db
from .security import current_user

router = APIRouter(tags=['AI chat turns'])
SSE_POLL_SECONDS = 0.2      # how often a live connection looks for new events (one small read of the turn's row)
SSE_RECHECK_SECONDS = 1.0   # how often it checks the person and their access again even when nothing new arrived
SSE_SECONDS = 25            # one connection lasts this long; the browser reconnects with Last-Event-ID


@router.get('/api/ai/config')
def chat_config(user: User = Depends(current_user), discover: bool = False):
    """With discover=true, the actions and screens this person may search. ``v2`` stays for pages left open across an upgrade."""
    if not discover:
        return {'v2': True}
    from .chat_actions import actions_for, legacy_for, screens_for
    from .chat_capabilities import CAPABILITIES
    actions = [{'key': action['key'], 'label': action['label'], 'kind': action['kind'],
                'about': action['about'], 'prompt': action['example'] or action['label']}
               for action in actions_for(user)]
    allowed = {action['key'] for action in actions}
    reports = [{'label': data['phrase'], 'kind': 'read', 'prompt': data['examples'][0],
                **({'view': data['view']} if data['status'] == 'page' else {})}
               for (key, _), data in CAPABILITIES.items()
               if key in allowed and user.role in data['roles'] and data['status'] in ('chat', 'page')]
    return {'v2': True, 'actions': actions + reports, 'screens': screens_for(user),
            'legacy': legacy_for(user)}


class TurnIn(ChatIn):
    """Exactly what the older chat accepts (same types and limits, so a bad message is refused here, not later as a failed
    turn), plus the one id the browser makes for each send."""
    client_request_id: str = Field(..., min_length=1, max_length=64)


def _summary(turn) -> dict:
    return {'turn_id': turn.id, 'session_id': turn.session_id, 'status': turn.status, 'last_seq': turn.last_seq,
            'reply_message_id': turn.reply_message_id, 'error_code': turn.error_code}


def _wrap(call):
    try:
        return call()
    except ai_turns.TurnError as error:
        raise HTTPException(error.status, error.message) from None


@router.post('/api/ai/turns', status_code=202)
def send_turn(v: TurnIn, user: User = Depends(current_user), db: Session = Depends(_db)):
    raw = v.model_dump()
    client_id = raw.pop('client_request_id')
    turn, created = _wrap(lambda: ai_turns.create_turn(db, user, raw, client_id))
    db.commit()
    db.refresh(turn)
    body = {**_summary(turn), 'created': created}
    if created and turn_worker.mode() == 'inline':
        turn_worker.run_pending(only_turn_id=turn.id)
        db.expire_all()
        body = {**_summary(ai_turns.get_turn(db, user, turn.id)), 'created': True}
    elif created:
        turn_worker.nudge()
    return JSONResponse(body, status_code=202)


@router.get('/api/ai/turns/{turn_id}')
def read_turn(turn_id: str, user: User = Depends(current_user), db: Session = Depends(_db)):
    return _summary(_wrap(lambda: ai_turns.get_turn(db, user, turn_id)))


@router.post('/api/ai/turns/{turn_id}/cancel')
def cancel_turn(turn_id: str, user: User = Depends(current_user), db: Session = Depends(_db)):
    return _summary(_wrap(lambda: ai_turns.cancel(db, user, turn_id)))


@router.get('/api/ai/turns/{turn_id}/events')
async def read_events(turn_id: str, request: Request, after_seq: int = Query(0, ge=0),
                      last_event_id: str | None = Header(None), user: User = Depends(current_user)):
    """Events after ``after_seq`` (or the ``Last-Event-ID`` the browser sends on reconnect).

    ``Accept: text/event-stream`` keeps the connection for a while and sends new events as they arrive; otherwise one JSON page."""
    if last_event_id and last_event_id.isdigit():
        after_seq = max(after_seq, int(last_event_id))

    def page(after: int):
        """One page, under the person as they are right now (their account is read again each time, so a role change
        applies at once). None when they were deactivated."""
        with SessionLocal() as db:
            me = db.get(User, user.id)
            if me is None or not me.active:
                return None
            turn = _wrap(lambda: ai_turns.get_turn(db, me, turn_id))
            return turn.status, ai_turns.events_after(db, me, turn, after)

    if 'text/event-stream' not in request.headers.get('accept', ''):
        found = await asyncio.to_thread(page, after_seq)
        if found is None:
            raise HTTPException(404, 'Not found.')
        status, events = found
        return {'status': status, 'events': events, 'last_seq': events[-1]['seq'] if events else after_seq}
    if await asyncio.to_thread(page, after_seq) is None:    # 404 before the stream starts
        raise HTTPException(404, 'Not found.')

    def _error_event(message: str) -> str:
        return f"event: error\ndata: {json.dumps({'code': 'no_access', 'message': message})}\n\n"

    def nothing_new(after: int) -> bool:
        with SessionLocal() as db:
            row = db.execute(select(AiTurn.status, AiTurn.last_seq).where(AiTurn.id == turn_id)).first()
        return row is not None and row.last_seq <= after and row.status not in ai_turns.FINISHED

    async def stream():
        after, waited, checked = after_seq, 0.0, -SSE_RECHECK_SECONDS
        while waited < SSE_SECONDS and not await request.is_disconnected():
            if waited - checked < SSE_RECHECK_SECONDS and await asyncio.to_thread(nothing_new, after):
                await asyncio.sleep(SSE_POLL_SECONDS)
                waited += SSE_POLL_SECONDS
                continue
            checked = waited
            try:
                found = await asyncio.to_thread(page, after)
            except HTTPException:                   # the turn is no longer readable: end with a plain event, never raise here
                yield _error_event('This reply is no longer available.')
                return
            if found is None:
                yield _error_event('You can no longer use this.')
                return
            status, events = found
            for event in events:
                after = event['seq']
                yield f"id: {event['seq']}\nevent: {event['kind']}\ndata: {json.dumps(event['payload'])}\n\n"
            if status in ai_turns.FINISHED and not events:
                return
            await asyncio.sleep(SSE_POLL_SECONDS)
            waited += SSE_POLL_SECONDS
        yield ': reconnect\n\n'

    return StreamingResponse(stream(), media_type='text/event-stream', headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})   # a proxy must not hold the words back
