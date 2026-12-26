"""Lossless conversation journal plus bounded, deterministic context summaries.

No LLM is needed for compaction; snapshots only quote original messages.
Full ChatMessage rows stay intact for recovery, auditing and model swaps.
"""
from __future__ import annotations
from datetime import timedelta, timezone

from sqlalchemy import select

from .chat_query import SCOPE_MARKER, active_projects, scope_key, scopes_still_covered
from .db import ChatMessage, ChatRevision, ContextSummary, now
from .hooks import log_compaction
from .privacy_mask import Masker, PH

COMPACT_EVERY=12
RECENT_WINDOW=6
CHAT_WINDOW = 30         # how many recent messages the chat agent may be given; its own size budget then decides how many fit
MEMORY_AGE = timedelta(hours=24)
ACTION_SCOPE_MARK = '\nCHAT-ACTION-SCOPE: '
LINKS_MARK = '\nCHAT-LINKS: '         # the buttons stored with a reply
MEMORY_REDACTIONS = {'CLIENT': '[client name]', 'EMAIL': '[email address]',
                     'PHONE': '[phone number]', 'AMOUNT': '[amount]'}


def redact_words(message, projects, parties, contacts):
    from .project_links import CLIENT_KINDS

    names = [project['client'] for project in projects]
    names.extend(party['name'] for party in parties if party['kind'] in CLIENT_KINDS)
    names.extend(party.name for link, party in contacts if link.role == 'co-client')
    return PH.sub(lambda match: MEMORY_REDACTIONS[match[1]], Masker(names).mask(message))


def pin_scope(db, session, user, allowed, *, new):
    # A changed role or a lost project invalidates earlier conversation memory. An added project does not.
    projects = active_projects(db, allowed)
    scope = scope_key(user.role, projects)
    if new or session.memory_scope_hash in scopes_still_covered(user.role, projects):
        session.memory_scope_hash = scope
    else:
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

MAX_TABLE_ROWS = 25        # of a shown table, in the conversation the model is given


def _table_text(title, columns, rows, more=False):
    lines = [str(title), ' | '.join(str(c) for c in columns)]
    lines += [' | '.join(str(v) for v in row) for row in rows[:MAX_TABLE_ROWS]]
    if more or len(rows) > MAX_TABLE_ROWS:
        lines.append('(more rows were shown)')
    return '\n'.join(lines)


def _shown_words(db, person, message, scopes):
    """What an earlier reply showed the person, as text for the model: its words, its record cards and its tables.

    Record cards are looked up again as this person today, so a record they may no longer see is not repeated and a
    changed one is given as it is now. Anything written with access the person no longer has is left out ('')."""
    from . import chat_query
    from .db import ChatBlockSnapshot

    text = message.content.partition(LINKS_MARK)[0].partition('\nPROPOSED ACTION: ')[0]
    text, marked, saved = text.partition(ACTION_SCOPE_MARK)
    if marked and saved not in scopes:
        return ''
    text, marked, snapshot = text.partition(SCOPE_MARKER)
    if marked:
        import json
        try:
            stored = json.loads(snapshot)
            result, _ = chat_query.replay(db, person, stored, scopes, allow_without_cards=True)
        except (ValueError, KeyError, TypeError):
            return ''
        text = chat_query.reply(result)
        if result.get('mode') == 'list' and result.get('rows'):
            text += '\n' + _table_text('Shown as cards:', result.get('column_labels') or [],
                                       [row.get('cells') or [] for row in result['rows']],
                                       result.get('matched', 0) > len(result['rows']))
    shown = db.get(ChatBlockSnapshot, message.id)
    if shown is not None and shown.scope in scopes:
        for block in shown.payload or []:
            if block.get('kind') == 'table':
                text += '\n' + _table_text(f"Shown as a table: {block.get('title')}", block.get('columns') or [],
                                           block.get('rows') or [], bool(block.get('truncated')))
            elif block.get('kind') == 'bar':
                text += '\n' + _table_text(f"Shown as a chart: {block.get('title')}", ('Item', 'Value'),
                                           [(b.get('label'), b.get('text', b.get('value'))) for b in block.get('bars') or []])
    return text.strip()


def context_for_model(db, session, user_id, scope, *, exclude=(), window=RECENT_WINDOW):
    """The conversation so far, for the model. ``window`` above the default (the chat agent) gives the last messages
    in full, tables and record cards included, and uses the stored summary only for what came before them."""
    db.refresh(session)
    if session.user_id != user_id or session.memory_forgotten:
        return None
    created = session.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    use_replies = session.memory_scope_hash == scope and now() - created < MEMORY_AGE
    wide = window > RECENT_WINDOW
    latest = None
    q=visible_message_query(session.id).where(ChatMessage.user_id==user_id)
    if use_replies:
        latest=db.scalar(select(ContextSummary).where(ContextSummary.session_id==session.id)
                         .order_by(ContextSummary.id.desc()).limit(1))
        said = ChatMessage.speaker == 'assistant'
        if not wide:
            said = said & ~ChatMessage.content.contains(SCOPE_MARKER) & ~ChatMessage.content.contains(ACTION_SCOPE_MARK)
        q=q.where((ChatMessage.speaker == 'user') | said)
    else:
        q=q.where(ChatMessage.speaker=='user', ChatMessage.memory_words.is_not(None))
    if exclude:q=q.where(ChatMessage.id.not_in(exclude))
    if latest and not wide:q=q.where(ChatMessage.id>latest.through_message_id)
    items=db.scalars(q.order_by(ChatMessage.id.desc()).limit(window)).all()
    summary=latest.summary if latest else ''
    person=None
    if use_replies:
        # A reply that used a record the person can no longer see is not fed back to the model (chat_sources).
        from . import chat_sources
        from .db import User
        person=db.get(User,user_id)
        hidden=chat_sources.hidden_message_ids(db,person,session.id) if person is not None else set()
        scopes=chat_sources.covered_scopes(db,person) if person is not None else frozenset()
        if hidden:
            items=[m for m in items if m.id not in hidden]
            if latest and any(i<=latest.through_message_id for i in hidden):
                summary=''      # the summary may have been written from a hidden reply
    if wide and items and len(items) < window:
        summary=''              # everything the summary covers is already here in full
    if not items and not summary and latest is None:
        return None

    def words(m):
        if not use_replies:
            return m.memory_words
        if wide and m.speaker == 'assistant':
            return _shown_words(db, person, m, scopes)
        return m.content

    recent=[{'id':m.id,'speaker':m.speaker,'content':words(m)} for m in reversed(items)]
    if wide:
        recent=[m for m in recent if m['content']]
    return {'summary':summary,'recent_messages':recent,'full_history_preserved':True}
