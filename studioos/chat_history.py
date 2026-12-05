"""Past conversations: search and filters (plan section G).

Each chat has a stored summary, written in the same transaction as the message or draft
change it describes. It can always be rebuilt from those rows. Only the person's own chats are read.
Projects the person cannot see hide the whole chat. Amounts stay integer paise.
"""
from __future__ import annotations

import json
import re
from datetime import timedelta

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from .access import visible_project_ids
from .chart_of_accounts import local_today
from .db import ApprovalTicket, ApprovalTicketItem, ChatMessage, ChatSession, ChatSessionPreference, ChatSessionSummary
from .db import ChatSummaryProject, Project, now
from .roles import MONEY_READ_ROLES

PAGE = 30
KIND_RULES = [
    ('Task', ('task',)),
    ('Expense or bill', ('expense', 'bill')),
    ('Payment', ('payment',)),
    ('Site update or issue', ('site', 'issue', 'snag', 'progress')),
    ('Project', ('project',)),
    ('Vendor or client', ('vendor', 'client', 'party')),
    ('Time', ('time', 'leave', 'attendance')),
]
KIND_WORDS = {'task': 'Task', 'tasks': 'Task', 'expense': 'Expense or bill', 'expenses': 'Expense or bill',
              'bill': 'Expense or bill', 'bills': 'Expense or bill', 'payment': 'Payment', 'payments': 'Payment'}
PARTY_KEYS = ('vendor', 'client', 'party', 'vendor_name', 'client_name', 'party_name')
STATUSES = ('Open draft', 'Waiting approval', 'Saved', 'Undone', 'Discarded', 'Rejected', 'Question only')
WHEN_PHRASES = [('last week', 'last7'), ('last 7 days', 'last7'), ('this month', 'this_month'),
                ('last month', 'last_month'), ('yesterday', 'yesterday'), ('today', 'today')]


def kind_of(item_type: str) -> str:
    text = item_type or ''
    for label, keys in KIND_RULES:
        if any(key in text for key in keys):
            return label
    return 'Other'


def status_of(ticket, items) -> str:
    if ticket is None:
        return 'Question only'
    if ticket.status == 'committed':
        return 'Saved'
    if ticket.status == 'reversed':
        return 'Undone'
    if ticket.status == 'rejected' or (items and all(i.status == 'rejected' for i in items)):
        discarded = items and all((i.review_note or '') == 'Discarded from the chat' for i in items)
        return 'Discarded' if discarded else 'Rejected'
    if ticket.status == 'in_review':
        return 'Waiting approval'
    return 'Open draft'


def _when_range(phrase: str):
    today = local_today()
    if phrase == 'today':
        return today, today
    if phrase == 'yesterday':
        day = today - timedelta(days=1)
        return day, day
    if phrase == 'last7':
        return today - timedelta(days=6), today
    if phrase == 'this_month':
        return today.replace(day=1), today
    if phrase == 'last_month':
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        return last_prev.replace(day=1), last_prev
    return None, None


def _summary(db, session_id: str):
    """One chat's facts, read from its messages and change request. None for a chat with no messages."""
    session = db.get(ChatSession, session_id)
    ms = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id)).all()
    if session is None or not ms:
        return None
    user_msgs = [m for m in ms if m.speaker == 'user']
    files = [m.content[len('Attached '):].strip() for m in user_msgs if m.content.startswith('Attached ')]
    first_text = next((m.content.strip() for m in user_msgs if not m.content.startswith('Attached ')), '')
    ticket = db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id == session_id))
    items = db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == ticket.id)
                       .order_by(ApprovalTicketItem.id)).all() if ticket else []
    after = [i.after_data if isinstance(i.after_data, dict) else {} for i in items]
    title = (first_text.splitlines()[0][:80] if first_text else (f'File: {files[0]}'[:80] if files else 'Conversation'))
    raw = '\n'.join(m.content for m in ms) + '\n' + json.dumps(after, ensure_ascii=False, default=str)
    return {
        'row': {
            'session_id': session_id, 'user_id': session.user_id, 'title': title or 'Conversation',
            'kinds': sorted({kind_of(i.item_type) for i in items}) or ['Question only'],
            'parties': sorted({str(a[k]) for a in after for k in PARTY_KEYS if a.get(k)}),
            'amount_paise': int(sum(a['amount_paise'] for a in after if isinstance(a.get('amount_paise'), int))),
            'status': status_of(ticket, items), 'ticket_id': ticket.id if ticket else None,
            'ticket_status': ticket.status if ticket else None, 'has_file': bool(files), 'messages': len(ms),
            'started_at': ms[0].created_at.replace(tzinfo=None).isoformat(),
            'updated_at': ms[-1].created_at.replace(tzinfo=None).isoformat(), 'search_text': raw,
        },
        'projects': sorted({a['project_id'] for a in after if isinstance(a.get('project_id'), int)}),
    }


def rebuild(db, session_ids) -> None:
    """Write the summary of each chat again. ORM writes only, so the chat write guards still apply."""
    for sid in sorted(set(session_ids)):
        made = _summary(db, sid)
        if made is None:
            continue
        stored = db.get(ChatSessionSummary, sid)
        if stored is None:
            db.add(ChatSessionSummary(**made['row']))
        else:
            for key, value in made['row'].items():
                if getattr(stored, key) != value:
                    setattr(stored, key, value)
        links = {row.project_id: row for row in db.scalars(select(ChatSummaryProject).where(ChatSummaryProject.session_id == sid))}
        for pid in made['projects']:
            if pid not in links:
                db.add(ChatSummaryProject(session_id=sid, project_id=pid))
        for pid, row in links.items():
            if pid not in made['projects']:
                db.delete(row)
    db.flush()


def snapshot(db, session_id: str) -> dict:
    """The stored summary as plain data (used to check it against a rebuild)."""
    row = db.get(ChatSessionSummary, session_id)
    columns = {c.name: getattr(row, c.name) for c in ChatSessionSummary.__table__.columns} if row else {}
    pids = db.scalars(select(ChatSummaryProject.project_id).where(ChatSummaryProject.session_id == session_id)
                      .order_by(ChatSummaryProject.project_id)).all()
    return columns | {'projects': list(pids)}


@event.listens_for(Session, 'after_flush')
def _note_changed_chats(session, flush_context):
    changed = session.info.setdefault('chat_summary_dirty', set())
    for obj in (*session.new, *session.dirty):
        if isinstance(obj, (ChatMessage, ApprovalTicket)) and obj.session_id:
            changed.add(obj.session_id)
        elif isinstance(obj, ApprovalTicketItem):
            session.info.setdefault('chat_summary_tickets', set()).add(obj.ticket_id)


@event.listens_for(Session, 'before_commit')
def _write_summaries(session):
    """The summary is written in the same transaction as the change it describes."""
    session.flush()
    changed = session.info.pop('chat_summary_dirty', set())
    tickets = session.info.pop('chat_summary_tickets', set())
    if tickets:
        changed |= set(session.scalars(select(ApprovalTicket.session_id).where(ApprovalTicket.id.in_(tickets))))
    changed.discard(None)
    if changed:
        rebuild(session, changed)


@event.listens_for(Session, 'after_rollback')
def _forget_changed_chats(session):
    session.info.pop('chat_summary_dirty', None)
    session.info.pop('chat_summary_tickets', None)


def _build(db, user) -> list[dict]:
    mine = db.scalars(select(ChatSession.id).where(ChatSession.user_id == user.id)).all()
    if not mine:
        return []
    have = set(db.scalars(select(ChatSessionSummary.session_id).where(ChatSessionSummary.user_id == user.id)))
    missing = [sid for sid in mine if sid not in have]
    if missing:   # one-time backfill of chats written before summaries existed
        rebuild(db, missing)
        db.commit()
    stored = db.scalars(select(ChatSessionSummary).where(ChatSessionSummary.user_id == user.id)).all()
    prefs = {p.session_id: p for p in db.scalars(select(ChatSessionPreference).where(ChatSessionPreference.session_id.in_(mine)))}
    links: dict[str, set] = {}
    for link in db.scalars(select(ChatSummaryProject).where(ChatSummaryProject.session_id.in_(mine))):
        links.setdefault(link.session_id, set()).add(link.project_id)
    project_names = dict(db.execute(select(Project.id, Project.name)).all())
    visible = visible_project_ids(db, user)
    money = user.role in MONEY_READ_ROLES

    rows = []
    for s in stored:
        pids = links.get(s.session_id, set())
        pref = prefs.get(s.session_id)
        if pref is not None and pref.hidden_at is not None:
            continue
        if visible is not None and any(p not in visible for p in pids):
            continue   # a chat about a project this person cannot see does not appear at all
        rows.append({
            'id': s.session_id,
            'title': (pref.custom_title if pref and pref.custom_title else s.title),
            'started_at': s.started_at, 'updated_at': s.updated_at, 'kinds': s.kinds,
            'projects': sorted(project_names[p] for p in pids if p in project_names),
            'project_ids': sorted(pids), 'parties': s.parties,
            'amount_paise': s.amount_paise if money else None,
            'status': s.status, 'ticket_status': s.ticket_status, 'ticket_id': s.ticket_id,
            'has_file': s.has_file, 'messages': s.messages,
            '_raw': s.search_text,
        })
    return rows


def set_preferences(db, user, session_id: str, title: str | None, hidden: bool | None) -> bool:
    session = db.get(ChatSession, session_id)
    if session is None or session.user_id != user.id:
        return False
    pref = db.get(ChatSessionPreference, session_id)
    if pref is None:
        pref = ChatSessionPreference(session_id=session_id)
        db.add(pref)
    if title is not None:
        pref.custom_title = title.strip() or None
    if hidden is not None:
        pref.hidden_at = now() if hidden else None
    db.commit()
    return True


def _parse_q(q: str, projects: list[dict]):
    """Plain words become filters: project names, date phrases and kind words. The rest is text search."""
    low = q.lower()
    chips = {'project_ids': [], 'when': None, 'kinds': []}
    for p in projects:
        if p['name'] and p['name'].lower() in low:
            chips['project_ids'].append(p['id'])
            low = low.replace(p['name'].lower(), ' ')
    for phrase, key in WHEN_PHRASES:
        if phrase in low:
            chips['when'] = key
            low = low.replace(phrase, ' ')
            break
    words = []
    for word in re.findall(r"[a-z0-9]+", low):
        if word in KIND_WORDS:
            chips['kinds'].append(KIND_WORDS[word])
        else:
            words.append(word)
    return chips, words


def search(db, user, params: dict) -> dict:
    rows = _build(db, user)
    projects = [{'id': p.id, 'name': p.name} for p in db.scalars(select(Project)).all()]
    visible = visible_project_ids(db, user)
    if visible is not None:
        projects = [p for p in projects if p['id'] in visible]
    q = (params.get('q') or '').strip()
    chips, terms = _parse_q(q, projects) if q else ({'project_ids': [], 'when': None, 'kinds': []}, [])

    when = params.get('when') or chips['when'] or ''
    start, end = _when_range(when)
    if params.get('from'):
        start = _date(params['from'])
    if params.get('to'):
        end = _date(params['to'])
    kind = params.get('kind') or (chips['kinds'][0] if chips['kinds'] else '')
    project_ids = [int(params['project'])] if params.get('project', '').isdigit() else chips['project_ids']
    party = (params.get('party') or '').strip().lower()
    status = params.get('status') or ''
    has = params.get('has') or ''
    min_p = _int(params.get('min_paise'))
    max_p = _int(params.get('max_paise'))
    if user.role not in MONEY_READ_ROLES:   # no probing: amount filters and sorting do nothing without money access
        min_p = max_p = None
        has = '' if has == 'amount' else has

    def base_ok(r):
        day = _date(r['updated_at'][:10])
        if start and day < start:
            return False
        if end and day > end:
            return False
        if project_ids and not set(project_ids) & set(r['project_ids']):
            return False
        if party and not any(party in p.lower() for p in r['parties']):
            return False
        if min_p is not None and r['amount_paise'] < min_p:
            return False
        if max_p is not None and r['amount_paise'] > max_p:
            return False
        if terms and not all(t in r['_raw'].lower() for t in terms):
            return False
        return True

    base = [r for r in rows if base_ok(r)]
    facets = {
        'kind': {label: sum(1 for r in base if label in r['kinds']) for label, _ in KIND_RULES},
        'status': {label: sum(1 for r in base if r['status'] == label) for label in STATUSES},
    }
    selected = base
    if kind:
        selected = [r for r in selected if kind in r['kinds']]
    if status:
        selected = [r for r in selected if r['status'].lower() == status.lower()]
    if has == 'photo_or_file':
        selected = [r for r in selected if r['has_file']]
    if has == 'amount':
        selected = [r for r in selected if r['amount_paise'] > 0]

    sort = params.get('sort') or 'newest'
    if sort == 'largest' and user.role not in MONEY_READ_ROLES:
        sort = 'newest'
    if sort == 'oldest':
        selected.sort(key=lambda r: r['updated_at'])
    elif sort == 'largest':
        selected.sort(key=lambda r: (-r['amount_paise'], r['id']))
    else:
        selected.sort(key=lambda r: r['updated_at'], reverse=True)

    offset = int(params['cursor']) if (params.get('cursor') or '').isdigit() else 0
    page = selected[offset:offset + PAGE]
    items = []
    for r in page:
        snippet = ''
        if terms:
            i = r['_raw'].lower().find(terms[0])
            snippet = r['_raw'][max(0, i - 40):i + 60].replace('\n', ' ') if i >= 0 else ''
        items.append({k: v for k, v in r.items() if not k.startswith('_')} | {'snippet': snippet})
    next_cursor = str(offset + PAGE) if offset + PAGE < len(selected) else None
    return {'items': items, 'total': len(selected), 'next_cursor': next_cursor, 'facets': facets,
            'reads': _reads(when, start, end, kind, status, project_ids, projects, party, terms, has, q)}


def _reads(when, start, end, kind, status, project_ids, projects, party, terms, has, q) -> str:
    parts = []
    if kind:
        parts.append(f'about {kind.lower()}')
    if project_ids:
        names = [p['name'] for p in projects if p['id'] in project_ids]
        if names:
            parts.append('about ' + ', '.join(names))
    if party:
        parts.append(f'with {party}')
    if when == 'today':
        parts.append('from today')
    elif when == 'yesterday':
        parts.append('from yesterday')
    elif when == 'last7':
        parts.append('from the last 7 days')
    elif when == 'this_month':
        parts.append('from this month')
    elif when == 'last_month':
        parts.append('from last month')
    elif start or end:
        parts.append(f'from {start or "the start"} to {end or "today"}')
    if status:
        parts.append(f'with status {status.lower()}')
    if has == 'photo_or_file':
        parts.append('with a photo or file')
    if has == 'amount':
        parts.append('with an amount')
    if terms:
        parts.append('that mention ' + ' '.join(terms))
    if not parts:
        return 'Showing all your chats.' if not q else f'Showing chats that match "{q}".'
    return 'Showing chats ' + ', '.join(parts) + '.'


def _date(text: str):
    from datetime import date
    try:
        return date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        return None


def _int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None
