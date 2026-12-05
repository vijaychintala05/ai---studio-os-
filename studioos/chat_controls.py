"""Feedback and next questions for a person's own chat."""
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .chat_actions import secret_reply
from .db import ApprovalTicket, ChatFeedback, ChatMessage, ChatRevision, ChatSession, NewTypeInbox, User
from .db import lock_history_chain, now
from .deps import get_db
from .security import current_user, FINANCE_READ

router = APIRouter()


class FeedbackIn(BaseModel):
    message_id: int = Field(gt=0)
    rating: Literal['up', 'down']
    reason: str = Field(default='', max_length=300)


class ForgetIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=70)


@router.post('/api/chat/forget')
def forget_chat(value: ForgetIn, user: User = Depends(current_user), db=Depends(get_db)):
    session = db.scalar(select(ChatSession).where(ChatSession.id == value.session_id, ChatSession.user_id == user.id))
    if session is None:
        raise HTTPException(404, 'Conversation not found')
    session.memory_forgotten = True
    db.commit()
    return {'memory_forgotten': True}


@router.post('/api/chat/feedback')
def save_feedback(value: FeedbackIn, user: User = Depends(current_user), db=Depends(get_db)):
    message_id = db.scalar(select(ChatMessage.id).join(ChatSession, ChatSession.id == ChatMessage.session_id)
                           .where(ChatMessage.id == value.message_id, ChatMessage.speaker == 'assistant',
                                  ChatMessage.user_id == user.id, ChatSession.user_id == user.id))
    if message_id is None:
        raise HTTPException(404, 'Chat reply not found')
    reason = value.reason.strip()
    if secret_reply(user, reason):
        raise HTTPException(422, 'Please leave passwords, keys and sign-in codes out of feedback.')
    insert = postgres_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
    values = {'rating': value.rating, 'reason': reason, 'created_at': now()}
    stmt = insert(ChatFeedback).values(message_id=message_id, user_id=user.id, **values)
    db.execute(stmt.on_conflict_do_update(index_elements=['message_id', 'user_id'], set_=values))
    db.commit()
    return {'rating': value.rating, 'reason': reason}


# Phrases StudioOS is known to answer. Money ones only for people who may read money.
NEXT_TASKS, NEXT_PROJECTS = 'Show my open tasks', 'Show my projects'
NEXT_APPROVALS, NEXT_PAYMENTS, NEXT_BILLS = 'Show pending approvals', 'Show recent payments', 'Show bills due'
NEXT_BY_TOPIC = (
    (r'bill|invoice|payment|expense|spend|budget|paid|supplier', (NEXT_PAYMENTS, NEXT_BILLS, NEXT_PROJECTS)),
    (r'approv|change request', (NEXT_APPROVALS, NEXT_TASKS, NEXT_PROJECTS)),
    (r'project|site|client', (NEXT_TASKS, NEXT_PROJECTS, NEXT_APPROVALS)),
    (r'task|to.?do|due', (NEXT_PROJECTS, NEXT_TASKS, NEXT_APPROVALS)),
)


def next_questions(user, reply, asked=''):
    if not reply.get('message_id') or any(reply.get(key) for key in ('preview', 'ask', 'holding_item', 'build_request')):
        return []
    if not reply.get('reply') or reply['reply'].startswith('AI provider error:'):
        return []
    said = ' '.join(re.findall(r'[a-z0-9]+', (asked or '').lower()))
    if re.match(r'what (?:can|do) (?:you|i)\b', said):
        return ['Show all actions']
    questions = next((q for words, q in NEXT_BY_TOPIC if re.search(words, said)),
                     (NEXT_TASKS, NEXT_PROJECTS, NEXT_APPROVALS))
    allowed = {NEXT_TASKS, NEXT_PROJECTS}
    if user.role in ('admin', 'manager'):
        allowed.add(NEXT_APPROVALS)
    if user.role in FINANCE_READ:
        allowed.update({NEXT_PAYMENTS, NEXT_BILLS})
    return [q for q in questions if q in allowed and q.lower() != said]


def superseded_ids(db, session_id):
    rows = db.execute(select(ChatRevision.old_user_id, ChatRevision.old_reply_id)
                      .where(ChatRevision.session_id == session_id))
    return {message_id for row in rows for message_id in row}


def revision_target(db, session, reply_id):
    """Claim the latest exchange until the new user message has been appended."""
    lock_history_chain(db)
    if db.get_bind().dialect.name == 'sqlite':
        # SQLite has no FOR UPDATE. A no-op row update serializes the check and input append.
        db.execute(update(ChatSession).where(ChatSession.id == session.id).values(id=session.id))
    else:
        db.refresh(session, with_for_update=True)
    if db.scalar(select(ApprovalTicket.id).where(ApprovalTicket.session_id == session.id)):
        raise HTTPException(409, 'Use the draft card to make changes in this conversation.')
    if db.scalar(select(NewTypeInbox.id).where(NewTypeInbox.session_id == session.id).limit(1)):
        raise HTTPException(409, 'Use the waiting area to review this message.')
    rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id,
                     ChatMessage.user_id == session.user_id).order_by(ChatMessage.id.desc()).limit(2)).all()
    if (len(rows) != 2 or rows[0].id != reply_id or rows[0].speaker != 'assistant'
            or rows[1].speaker != 'user'):
        raise HTTPException(409, 'Only the last exchange can be changed.')
    return rows[1], rows[0]
