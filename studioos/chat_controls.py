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
from .security import current_user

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


MAX_SUGGESTIONS = 3


def _one_project(db, user, message_id):
    """The one project a reply was about, or ''. Read from its recorded sources, which are checked against access."""
    from .chat_sources import visible_sources
    names = {source['label'].partition(': ')[2] for source in visible_sources(db, user, message_id)
             if source['kind'] == 'project' and source['id'] > 0}
    return names.pop() if len(names) == 1 else ''


def next_questions(user, reply, message='', db=None):
    """Up to three things to ask next, about what was just discussed. Fixed wording, no AI call, and only questions this
    person's role can have answered."""
    if not reply.get('message_id') or any(reply.get(key) for key in ('preview', 'ask', 'holding_item', 'build_request', 'questions')):
        return []
    if not reply.get('reply') or reply['reply'].startswith('AI provider error:'):
        return []
    from .roles import APPROVER_ROLES, BOOKS_ROLES
    from .chat_prompt_scope import about_money
    project = _one_project(db, user, reply['message_id']) if db is not None else ''
    asked = (message or '').casefold()
    questions = []
    if project:
        questions += [f'What is overdue on {project}?', f'What is due in the next 7 days on {project}?', f'Why is {project} delayed?']
    if about_money(message) and user.role in BOOKS_ROLES:
        questions = ['Which invoices are overdue?', 'Which bills are due this week?', *questions]
    elif re.search(r'\b(?:overdue|late|delayed|behind)\b', asked):
        questions = ['What is due in the next 7 days?', 'Who has the most overdue tasks?', *questions[1:]]
    questions += ['Show my open tasks', 'Show my projects']
    if user.role in APPROVER_ROLES:
        questions.append('Show pending approvals')
    said = asked.strip(' ?.!')
    return [q for q in dict.fromkeys(questions) if q.casefold().strip(' ?.!') != said][:MAX_SUGGESTIONS]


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
