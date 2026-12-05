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

from .db import ApprovalTicket, ApprovalTicketItem, ChatMessage, ChatSession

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


# Words that name a field of a draft: a message built on one of these is an edit of the open draft, not a report question.
EDIT_WORDS = frozenset(('date manager status stage client customer location address budget amount vendor supplier paid account '
                        'project phone mobile priority due assign assigned owner invoice reference billable markup notes note '
                        'description code type start end category through name title it this that').split())
QUESTION_OPENING = re.compile(r'^(?:what|how|which|who|when|where|why|show|list|give|tell|can|could|is|are|do|does)\b', re.I)


def kind_of_message(db, user, message: str) -> dict:
    """'question', 'entry' or 'unsure', exactly as the report screen sorts a message."""
    from . import chat_query, graph_query as gq, views_core
    from .chat_actions import is_action_message

    if chat_query.enabled() or is_action_message(message):
        return {'kind': 'entry'}          # a bookkeeping chat action: it goes to chat, which checks the person's role
    words = [w for rt in gq.universal_types(db).values() for w in [rt.title] + list((rt.design or {}).get('aliases') or [])]
    return views_core.classify(message, words)


def _edits_open_draft(db, session, text: str) -> bool:
    open_item = db.scalar(select(ApprovalTicketItem.id).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id)
                          .where(ApprovalTicket.session_id == session.id, ApprovalTicketItem.status == 'pending',
                                 ApprovalTicket.status.not_in(['committed', 'reversed', 'rejected'])).limit(1))
    if not open_item or QUESTION_OPENING.match(text.strip()):
        return False
    return bool(EDIT_WORDS & set(re.findall(r'[a-z]+', text.lower())))


def report_for(db, user, session, text: str) -> dict | None:
    """The report that answers this chat message, or None when the message belongs to the ordinary chat."""
    from . import views_wiring

    if kind_of_message(db, user, text)['kind'] != 'question' or _edits_open_draft(db, session, text):
        return None
    try:
        out = views_wiring.ask(db, user, text)
    except (ValueError, HTTPException):
        return None   # older questions (projects, budgets) still go to the chat
    return out if out.get('status') == 'ok' else None
