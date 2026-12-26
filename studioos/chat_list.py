"""The list of a person's own conversations: a short title for each, renaming, pinning, and finding words inside them."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .chat_actions import secret_reply
from .db import ChatMessage, ChatSession, User, now
from .deps import get_db
from .security import current_user

router = APIRouter(tags=['AI chat'])
TITLE_CHARS = 48
MAX_TITLE = 80
MAX_FOUND = 40

_POLITE = re.compile(r"^(?:(?:hi|hello|hey|namaste|ok|okay|please|sensy|good\s+(?:morning|afternoon|evening))\b[\s,!.]*|"
                     r"(?:can|could|would|will)\s+you\s+(?:please\s+)?|(?:i\s+(?:want|need|would\s+like)\s+(?:you\s+)?to|help\s+me(?:\s+to)?|"
                     r"i(?:'|’)d\s+like\s+to|let\s+me\s+know|tell\s+me)\s+)+", re.I)


def auto_title(first_message: str) -> str:
    """A short name from the first message: its greeting and "can you please" are dropped and it ends at a whole word."""
    whole = ' '.join((first_message or '').split())
    words = _POLITE.sub('', whole).strip(' .,:;!-') or whole
    if not words:
        return 'Conversation'
    if len(words) > TITLE_CHARS:
        words = words[:TITLE_CHARS + 1].rsplit(' ', 1)[0].rstrip(' .,:;-')[:TITLE_CHARS] + '…'
    return words[:1].upper() + words[1:]


class SessionIn(BaseModel):
    title: str | None = Field(default=None, max_length=MAX_TITLE)      # empty text gives the automatic title back
    pinned: bool | None = None


@router.patch('/api/chat/sessions/{session_id}')
def change_session(session_id: str, value: SessionIn, user: User = Depends(current_user), db=Depends(get_db)):
    """Rename or pin one of your own conversations. The messages themselves never change."""
    session = db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user.id))
    if session is None:
        raise HTTPException(404, 'Conversation not found')
    if value.title is not None:
        title = ' '.join(value.title.split())
        if secret_reply(user, title):
            raise HTTPException(422, 'Please leave passwords, keys and sign-in codes out of the name.')
        session.title = title or None
    if value.pinned is not None:
        session.pinned_at = (session.pinned_at or now()) if value.pinned else None
    db.commit()
    return {'id': session.id, 'title': session.title, 'pinned': session.pinned_at is not None}


def _snippet(text: str, wanted: str) -> str:
    flat = ' '.join(text.split())
    at = flat.casefold().find(wanted.casefold())
    if at < 0:
        return ''
    start = max(0, at - 40)
    piece = flat[start:at + len(wanted) + 60]
    return ('…' if start else '') + piece + ('…' if start + len(piece) < len(flat) else '')


def found_in_messages(db, user, wanted: str) -> dict[str, str]:
    """``{conversation id: the words around the match}``. A reply this person may no longer read is never matched, so the
    search cannot reveal what the conversation itself would hide."""
    from . import chat_query, chat_sources
    from .context_manager import ACTION_SCOPE_MARK, LINKS_MARK
    from .search_routes import _like
    rows = db.execute(select(ChatMessage.id, ChatMessage.session_id, ChatMessage.speaker, ChatMessage.content)
                      .join(ChatSession, ChatSession.id == ChatMessage.session_id)
                      .where(ChatSession.user_id == user.id, ChatMessage.speaker.in_(('user', 'assistant')),
                             ChatMessage.content.ilike(_like(wanted), escape='\\'))
                      .order_by(ChatMessage.id.desc()).limit(300)).all()
    scopes = None
    hidden: dict[str, set] = {}
    out: dict[str, str] = {}
    for ident, session_id, speaker, content in rows:
        if session_id in out:
            continue
        if speaker == 'assistant':
            if chat_query.SCOPE_MARKER in content:         # figures looked up fresh each time the conversation opens
                continue
            if ACTION_SCOPE_MARK in content:
                scopes = scopes or chat_sources.covered_scopes(db, user)
                content, _, saved = content.partition(LINKS_MARK)[0].partition(ACTION_SCOPE_MARK)
                if saved.partition('\n')[0] not in scopes:
                    continue
            if session_id not in hidden:
                hidden[session_id] = chat_sources.hidden_message_ids(db, user, session_id)
            if ident in hidden[session_id]:
                continue
            content = content.partition(LINKS_MARK)[0].partition('\nPROPOSED ACTION: ')[0]
        piece = _snippet(content, wanted)
        if piece:
            out[session_id] = piece
        if len(out) >= MAX_FOUND:
            break
    return out
