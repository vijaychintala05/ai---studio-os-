"""Report questions asked from the Ask panel are kept in the conversation, so they survive a reload.

Section A of CHAT_FIX_AND_HISTORY_PLAN.md (defect 34 and the server-routing correction). The answer is written through the
same finish_chat path as every other chat reply, so the hash chain and the audit trail stay whole. The question is kept in a
hidden marker so a later follow-up can tell the last answer was a report. Nothing is changed by a question.
"""
from __future__ import annotations

import json
import re
import uuid

from fastapi import HTTPException

from sqlalchemy import select

from .db import ChatMessage, ChatSession

VIEW_MARK = '\nCHAT-VIEW-QUESTION: '
FOLLOW_UP = re.compile(r'^\s*(?:and\s+)?(?:for|what about|how about)\s+(?P<place>.+?)(?:\s+only)?\s*[?.!]?\s*$', re.I)
PLACE_PHRASE = re.compile(r'\s+(?:at|for|in)\s+[^?]+?\s*$', re.I)


def answer_text(out: dict, question: str) -> str:
    """The saved, plain-words answer. It names the count; the rows are shown again from the report when asked."""
    total = int(out.get('total_rows') or 0)
    noun = 'result' if total == 1 else 'results'
    return f'{total} {noun} for this question.'


def save_answer(db, user, session_id: str | None, question: str, out: dict) -> str:
    """Save the question and its answer in the conversation. Returns the conversation id."""
    from .main import finish_chat

    sid = session_id or str(uuid.uuid4())
    session = db.get(ChatSession, sid)
    if session is None:
        session = ChatSession(id=sid, user_id=user.id, pending=None)
        db.add(session)
        db.flush()
    elif session.user_id != user.id:
        raise HTTPException(404, 'Conversation not found')
    db.add(ChatMessage(session_id=sid, user_id=user.id, speaker='user', content=question))
    db.flush()
    text = answer_text(out, question) + VIEW_MARK + json.dumps({'question': question}, ensure_ascii=False)
    finish_chat(db, session, {'reply': text})
    db.commit()
    return sid


def follow_up_question(db, session, text: str) -> str | None:
    """'and for Villa B only' after a saved report answer: the same question, with its place changed.

    Only when the latest reply in the conversation is a saved report answer. Anything else is not a follow-up.
    """
    match = FOLLOW_UP.match(text or '')
    if not match:
        return None
    last = db.scalar(select(ChatMessage.content).where(ChatMessage.session_id == session.id,
                                                     ChatMessage.speaker == 'assistant')
                     .order_by(ChatMessage.id.desc()).limit(1))
    if not last or VIEW_MARK not in last:
        return None
    try:
        question = json.loads(last.partition(VIEW_MARK)[2])['question']
    except (ValueError, KeyError, TypeError):
        return None
    base = question.rstrip(' ?.!')
    kept = PLACE_PHRASE.sub('', base)
    if kept == base:
        return None   # the question names no place to change
    return f"{kept} at {match.group('place').strip()}"


def strip_marker(content: str) -> str:
    """The text a person sees: the hidden question marker is removed."""
    return content.partition(VIEW_MARK)[0]
