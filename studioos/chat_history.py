"""Past conversations: search and filters (plan section G).

Each chat is summarised from its chat rows and its change request on every read.
The plan's stored summary table is not built yet, so a chat is never out of date,
but search cost grows with the number of chats. Only the person's own chats are read.
Projects the person cannot see hide the whole chat. Amounts stay integer paise.
"""
from __future__ import annotations

import json
import re
from datetime import timedelta

from sqlalchemy import select

from .access import visible_project_ids
from .chart_of_accounts import local_today
from .db import ApprovalTicket, ApprovalTicketItem, ChatMessage, ChatSession, Project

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


def _build(db, user) -> list[dict]:
    sessions = db.scalars(select(ChatSession).where(ChatSession.user_id == user.id)).all()
    if not sessions:
        return []
    ids = [s.id for s in sessions]
    messages = db.scalars(select(ChatMessage).where(ChatMessage.session_id.in_(ids)).order_by(ChatMessage.id)).all()
    by_session: dict[str, list] = {}
    for m in messages:
        by_session.setdefault(m.session_id, []).append(m)
    tickets = db.scalars(select(ApprovalTicket).where(ApprovalTicket.session_id.in_(ids))).all()
    ticket_by_session = {t.session_id: t for t in tickets}
    items_by_ticket: dict[int, list] = {}
    if tickets:
        for it in db.scalars(select(ApprovalTicketItem).where(
                ApprovalTicketItem.ticket_id.in_([t.id for t in tickets])).order_by(ApprovalTicketItem.id)).all():
            items_by_ticket.setdefault(it.ticket_id, []).append(it)
    project_names = {p.id: p.name for p in db.scalars(select(Project)).all()}
    visible = visible_project_ids(db, user)

    rows = []
    for s in sessions:
        ms = by_session.get(s.id, [])
        if not ms:
            continue
        user_msgs = [m for m in ms if m.speaker == 'user']
        files = [m.content[len('Attached '):].strip() for m in user_msgs if m.content.startswith('Attached ')]
        first_text = next((m.content.strip() for m in user_msgs if not m.content.startswith('Attached ')), '')
        ticket = ticket_by_session.get(s.id)
        items = items_by_ticket.get(ticket.id, []) if ticket else []
        after = [i.after_data if isinstance(i.after_data, dict) else {} for i in items]
        pids = {a.get('project_id') for a in after if isinstance(a.get('project_id'), int)}
        if visible is not None and any(p not in visible for p in pids):
            continue   # a chat about a project this person cannot see does not appear at all
        parties = sorted({str(a[k]) for a in after for k in PARTY_KEYS if a.get(k)})
        amount = sum(a['amount_paise'] for a in after if isinstance(a.get('amount_paise'), int))
        title = first_text[:80] if first_text else (f'File: {files[0]}' if files else 'Conversation')
        raw = '\n'.join(m.content for m in ms) + '\n' + json.dumps(after, ensure_ascii=False, default=str)
        rows.append({
            'id': s.id,
            'title': title.splitlines()[0] if title else 'Conversation',
            'started_at': ms[0].created_at.isoformat(),
            'updated_at': ms[-1].created_at.isoformat(),
            'kinds': sorted({kind_of(i.item_type) for i in items}) or ['Question only'],
            'projects': sorted(project_names[p] for p in pids if p in project_names),
            'project_ids': sorted(p for p in pids if isinstance(p, int)),
            'parties': parties,
            'amount_paise': int(amount),
            'status': status_of(ticket, items),
            'ticket_status': ticket.status if ticket else None,
            'ticket_id': ticket.id if ticket else None,
            'has_file': bool(files),
            'messages': len(ms),
            '_raw': raw,
        })
    return rows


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
