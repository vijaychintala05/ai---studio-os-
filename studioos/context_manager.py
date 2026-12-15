"""Lossless conversation journal plus bounded, deterministic context summaries.

No LLM is needed for compaction; snapshots only quote original messages.
Full ChatMessage rows stay intact for recovery, auditing and model swaps.
"""
from __future__ import annotations
from datetime import timedelta, timezone

from sqlalchemy import select

from .chat_query import SCOPE_MARKER, active_projects, scope_key
from .db import ChatMessage, ChatRevision, ContextSummary, now
from .hooks import log_compaction
from .privacy_mask import Masker, PH

COMPACT_EVERY=12
RECENT_WINDOW=6
MEMORY_AGE = timedelta(hours=24)
ACTION_SCOPE_MARK = '\nCHAT-ACTION-SCOPE: '
MEMORY_REDACTIONS = {'CLIENT': '[client name]', 'EMAIL': '[email address]',
                     'PHONE': '[phone number]', 'AMOUNT': '[amount]'}


def redact_words(message, projects, parties, contacts):
    from .project_links import CLIENT_KINDS

    names = [project['client'] for project in projects]
    names.extend(party['name'] for party in parties if party['kind'] in CLIENT_KINDS)
    names.extend(party.name for link, party in contacts if link.role == 'co-client')
    return PH.sub(lambda match: MEMORY_REDACTIONS[match[1]], Masker(names).mask(message))


def pin_scope(db, session, user, allowed, *, new):
    # Role or project changes invalidate earlier conversation memory.
    scope = scope_key(user.role, active_projects(db, allowed))
    if new:
        session.memory_scope_hash = scope
    elif session.memory_scope_hash != scope:
        # Do not carry a more permissive exchange forward if the old scope ever returns.
        session.memory_scope_hash = None
    return scope

def visible_message_query(session_id):
    superseded = select(ChatRevision.old_user_id).where(ChatRevision.session_id == session_id).union_all(
        select(ChatRevision.old_reply_id).where(ChatRevision.session_id == session_id))
    return select(ChatMessage).where(ChatMessage.session_id == session_id, ChatMessage.id.not_in(superseded))

def maybe_compact(db,session):
    if session.memory_forgotten:
        return None
    session_id = session.id
    latest=db.scalar(select(ContextSummary).where(ContextSummary.session_id==session_id).order_by(ContextSummary.id.desc()).limit(1))
    after=latest.through_message_id if latest else 0
    messages=db.scalars(visible_message_query(session_id)
                        .where(ChatMessage.id>after, ChatMessage.user_id==session.user_id,
                               ChatMessage.speaker.in_(('user', 'assistant'))).order_by(ChatMessage.id)).all()
    if len(messages)<COMPACT_EVERY:
        return None
    # A carefully bounded synopsis of actual utterances, no invented claims.
    statements=[]
    for m in messages[:-RECENT_WINDOW]:
        if m.speaker == 'assistant' and (SCOPE_MARKER in m.content or ACTION_SCOPE_MARK in m.content):
            continue
        content=' '.join(m.content.split())[:180]
        if content:statements.append(f'[{m.speaker} #{m.id}] {content}')
    if not statements:return None
    text='Older conversation excerpts (verify against originals, not financial truth):\n'+'\n'.join(statements)
    if latest:
        # prior summaries retained independently; reference prior interval without duplicating it
        text=f'Previous summary #{latest.id} covers messages through #{latest.through_message_id}.\n'+text
    summary=ContextSummary(session_id=session_id,through_message_id=messages[-RECENT_WINDOW-1].id,summary=text[:6000])
    db.add(summary); db.flush()
    log_compaction(session_id,len(statements),summary.through_message_id)
    return summary

def context_for_model(db, session, user_id, scope, *, exclude=()):
    db.refresh(session)
    if session.user_id != user_id or session.memory_forgotten:
        return None
    created = session.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    use_replies = session.memory_scope_hash == scope and now() - created < MEMORY_AGE
    latest = None
    q=visible_message_query(session.id).where(ChatMessage.user_id==user_id)
    if use_replies:
        latest=db.scalar(select(ContextSummary).where(ContextSummary.session_id==session.id)
                         .order_by(ContextSummary.id.desc()).limit(1))
        q=q.where((ChatMessage.speaker == 'user') |
                  ((ChatMessage.speaker == 'assistant') & ~ChatMessage.content.contains(SCOPE_MARKER)
                   & ~ChatMessage.content.contains(ACTION_SCOPE_MARK)))
    else:
        q=q.where(ChatMessage.speaker=='user', ChatMessage.memory_words.is_not(None))
    if exclude:q=q.where(ChatMessage.id.not_in(exclude))
    if latest:q=q.where(ChatMessage.id>latest.through_message_id)
    items=db.scalars(q.order_by(ChatMessage.id.desc()).limit(RECENT_WINDOW)).all()
    summary=latest.summary if latest else ''
    from . import ai_turns
    if use_replies and ai_turns.enabled():
        # A reply that used a record the person can no longer see is not fed back to the model (chat_sources).
        from . import chat_sources
        from .db import User
        person=db.get(User,user_id)
        hidden=chat_sources.hidden_message_ids(db,person,session.id) if person is not None else set()
        if hidden:
            items=[m for m in items if m.id not in hidden]
            if latest and any(i<=latest.through_message_id for i in hidden):
                summary=''      # the summary may have been written from a hidden reply
    if not items and not summary and latest is None:
        return None
    return {'summary':summary,
            'recent_messages':[{'id':m.id,'speaker':m.speaker,
                                'content':m.content if use_replies else m.memory_words} for m in reversed(items)],
            'full_history_preserved':True}
