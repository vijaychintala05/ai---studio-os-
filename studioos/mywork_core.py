"""My work pure core (no database, no FastAPI, no AI).

Normalizes work items from StudioOS records into a single 18-field structure
(+ overdue flag), classifies them into overlapping sections, filters by time
window, computes Needs Attention and deterministic Plan My Day groups, and
builds the daily greeting & brief (plus strict fact verification for optional
AI rewording).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from typing import Any

from .money_format import inr
from .work_rules_core import CLOSED_TASK_STATUSES

PRIORITY_RANK = {'critical': 0, 'high': 1, 'medium': 2, 'low': 3}
SECTIONS = ('today', 'assigned', 'waiting_blocked', 'approvals', 'upcoming', 'done_recently')
PERIODS = ('today', 'week', 'overdue', 'all')
APPROVAL_WORK_TYPES = frozenset({'approval', 'money_approval', 'timesheet_approval'})
ASSIGNED_WORK_TYPES = frozenset({'task', 'review', 'snag', 'drawing_revision', 'site_report'})

WEEK_DAYS = 6           # today through today + 6 days (7-day window)
UPCOMING_DAYS = 30      # tomorrow through today + 30 days
DONE_RECENT_DAYS = 14   # completed in the last 14 days

ROLE_LABELS = {
    'admin': 'Owner',
    'manager': 'Project manager',
    'architect': 'Architect / Designer',
    'site_engineer': 'Site engineer',
    'accounts': 'Accounts',
}


def parse_date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return dt.date.fromisoformat(raw[:10])
    except ValueError:
        return None


def parse_datetime(value: Any) -> dt.datetime | None:
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith('Z'):
        raw = raw[:-1] + '+00:00'
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def format_inr_paise(paise: int) -> str:
    """Format integer paise using StudioOS's single rupee formatter."""
    amount = int(paise or 0)
    rupees, rem = divmod(abs(amount), 100)
    if rem == 0:
        return ('-' if amount < 0 else '') + inr(rupees * 100).removesuffix('.00')
    return inr(amount)


def normalize_priority(raw: Any) -> str:
    val = str(raw or '').strip().casefold()
    if val in ('critical', 'urgent', 'p0', 'blocker'):
        return 'critical'
    if val in ('high', 'p1'):
        return 'high'
    if val in ('low', 'p3'):
        return 'low'
    return 'medium'


def normalize_status(raw: Any) -> str:
    val = str(raw or '').strip().casefold()
    if val in CLOSED_TASK_STATUSES or val in ('resolved', 'verified', 'fixed', 'committed', 'approved'):
        return 'done'
    if val in ('in_progress', 'in progress', 'working', 'started', 'active'):
        return 'in_progress'
    if val in ('in_review', 'in review', 'review', 'pending_review', 'submitted'):
        return 'in_review'
    if val in ('blocked', 'on_hold', 'on hold'):
        return 'blocked'
    if val in ('waiting', 'pending', 'awaiting'):
        return 'waiting'
    return 'open'


def is_overdue(due_date: str, status: str, today: dt.date) -> bool:
    if status == 'done':
        return False
    due = parse_date(due_date)
    return due is not None and due < today


def make_work_item(
    *,
    item_id: str,
    title: str,
    work_type: str,
    expected_outcome: str,
    project_id: int | None,
    project_name: str,
    responsible_person: str,
    assigned_by: str,
    priority: Any,
    due_date: str,
    status: Any,
    next_action: str,
    today: dt.date,
    blocked_by: list[int] | None = None,
    blocking: list[int] | None = None,
    waiting_on: str = '',
    source: dict[str, Any] | None = None,
    impact: str = '',
    attachments_count: int = 0,
    updated_at: str = '',
    can_decide: bool = False,
    ready_to_start: bool = False,
    is_own_waiting: bool = False,
    is_fix_and_resubmit: bool = False,
    completed_at: str = '',
    amount_paise: int = 0,
    blocked_by_labels: list[str] | None = None,
    blocking_labels: list[str] | None = None,
) -> dict[str, Any]:
    """Build a normalized 18-field work item (+ overdue flag + UI/classification metadata)."""
    norm_status = normalize_status(status)
    norm_priority = normalize_priority(priority)
    due_str = parse_date(due_date).isoformat() if parse_date(due_date) else ''
    overdue = is_overdue(due_str, norm_status, today)
    dep = {
        'blocked_by': list(blocked_by or []),
        'blocking': list(blocking or []),
    }
    item = {
        'id': str(item_id),
        'title': str(title or '').strip(),
        'work_type': str(work_type),
        'expected_outcome': str(expected_outcome or '').strip(),
        'project_id': project_id,
        'project_name': str(project_name or ('Personal' if project_id is None else '')),
        'responsible_person': str(responsible_person or ''),
        'assigned_by': str(assigned_by or ''),
        'priority': norm_priority,
        'due_date': due_str,
        'status': norm_status,
        'overdue': overdue,
        'next_action': str(next_action or '').strip(),
        'dependency': dep,
        'waiting_on': str(waiting_on or ''),
        'source': dict(source or {}),
        'impact': str(impact or '').strip(),
        'attachments_count': max(0, int(attachments_count or 0)),
        'updated_at': str(updated_at or ''),
        # Action & classification flags
        'can_decide': bool(can_decide),
        'ready_to_start': bool(ready_to_start),
        'is_own_waiting': bool(is_own_waiting),
        'is_fix_and_resubmit': bool(is_fix_and_resubmit),
        'completed_at': str(completed_at or ''),
        'amount_paise': int(amount_paise or 0),
        'blocked_by_labels': list(blocked_by_labels or []),
        'blocking_labels': list(blocking_labels or []),
    }
    item['sections'] = classify_sections(item, today)
    return item


def classify_sections(item: dict[str, Any], today: dt.date) -> list[str]:
    """Assign an item to one or more overlapping sections."""
    status = item['status']
    if status == 'done':
        if item['work_type'] in APPROVAL_WORK_TYPES and item.get('next_action') == 'Saved':
            return []       # a request that was saved is not finished work: the task or leave it was for has its own place
        done_dt = parse_date(item.get('completed_at') or item.get('updated_at'))
        if done_dt is not None and (today - dt.timedelta(days=DONE_RECENT_DAYS)) <= done_dt <= today:
            return ['done_recently']
        return []

    out: list[str] = []
    due = parse_date(item.get('due_date'))
    wtype = item['work_type']
    can_decide = bool(item.get('can_decide'))
    blocked_by = item['dependency']['blocked_by']

    # Today
    if (
        item['overdue']
        or (due is not None and due == today)
        or bool(item.get('ready_to_start'))
        or (wtype in APPROVAL_WORK_TYPES and can_decide)
        or wtype == 'site_report'
    ):
        out.append('today')

    # Assigned to me
    if wtype in ASSIGNED_WORK_TYPES or bool(item.get('is_fix_and_resubmit')):
        out.append('assigned')

    # Waiting & blocked
    if (
        bool(blocked_by)
        or status in ('blocked', 'waiting')
        or bool(item.get('is_own_waiting'))
        or (wtype == 'money_approval' and not can_decide)
    ):
        out.append('waiting_blocked')

    # Reviews & approvals
    if wtype in APPROVAL_WORK_TYPES and can_decide:
        out.append('approvals')

    # Upcoming: tomorrow through today + 30 days
    if due is not None and today < due <= (today + dt.timedelta(days=UPCOMING_DAYS)):
        out.append('upcoming')

    return out


def matches_period(item: dict[str, Any], period: str, today: dt.date) -> bool:
    """Apply time filter inside a section. Items with no due date appear only under 'all'."""
    p = (period or 'all').strip().casefold()
    if p == 'all':
        return True
    due = parse_date(item.get('due_date'))
    if due is None:
        return False
    if p == 'overdue':
        return bool(item['overdue'])
    if p == 'today':
        return due <= today
    if p == 'week':
        return due <= (today + dt.timedelta(days=WEEK_DAYS))
    return True


def sort_key(item: dict[str, Any]) -> tuple:
    """Fixed deterministic order: overdue oldest first, then blocking others, then priority, then due date, then id."""
    overdue = bool(item['overdue'])
    blocking = bool(item['dependency']['blocking'])
    prio = PRIORITY_RANK.get(item['priority'], 2)
    due = item['due_date'] or '9999-99-99'
    return (
        0 if overdue else 1,
        due if overdue else '',
        0 if blocking else 1,
        prio,
        due,
        str(item['id']),
    )


def section_counts(items: list[dict[str, Any]]) -> dict[str, int]:
    counts = {s: 0 for s in SECTIONS}
    for item in items:
        for sec in item.get('sections', ()):
            if sec in counts:
                counts[sec] += 1
    return counts


def build_needs_attention(items: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    """Up to 5 items: first tasks of the user's that block others, then the user's blocked tasks."""
    open_items = [i for i in items if i['status'] != 'done']
    blocking_others = sorted(
        [i for i in open_items if i['dependency']['blocking']],
        key=sort_key,
    )
    blocked = sorted(
        [i for i in open_items if i['dependency']['blocked_by'] or i['status'] == 'blocked'],
        key=sort_key,
    )

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in blocking_others:
        if len(out) >= limit:
            break
        seen.add(item['id'])
        labels = item.get('blocking_labels') or []
        n = len(item['dependency']['blocking'])
        detail = (
            f"Waiting on you: {', '.join(labels[:2])}"
            if labels
            else f"Blocking {n} downstream task{'s' if n != 1 else ''}"
        )
        out.append({
            'item_id': item['id'],
            'kind': 'blocking_others',
            'title': item['title'],
            'project_name': item['project_name'],
            'detail': detail,
            'priority': item['priority'],
        })

    for item in blocked:
        if len(out) >= limit:
            break
        if item['id'] in seen:
            continue
        labels = item.get('blocked_by_labels') or []
        n = len(item['dependency']['blocked_by'])
        detail = (
            f"Blocked by {', '.join(labels[:2])}"
            if labels
            else 'Marked as blocked' if not n
            else f"Blocked by {n} predecessor task{'s' if n != 1 else ''}"
        )
        out.append({
            'item_id': item['id'],
            'kind': 'blocked',
            'title': item['title'],
            'project_name': item['project_name'],
            'detail': detail,
            'priority': item['priority'],
        })
    return out


def build_day_plan(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic Plan My Day in four groups: Do first, Quick decisions, Blocked: chase, Later."""
    open_items = sorted([i for i in items if i['status'] != 'done'], key=sort_key)
    do_first: list[dict[str, Any]] = []
    quick_decisions: list[dict[str, Any]] = []
    blocked_chase: list[dict[str, Any]] = []
    later: list[dict[str, Any]] = []

    for item in open_items:
        is_blocked = bool(item['dependency']['blocked_by']) or item['status'] in ('blocked', 'waiting')
        is_approval = item['work_type'] in APPROVAL_WORK_TYPES and bool(item.get('can_decide'))
        if (item['overdue'] or bool(item['dependency']['blocking'])) and not is_blocked:
            do_first.append(item)
        elif is_approval:
            quick_decisions.append(item)
        elif is_blocked:
            blocked_chase.append(item)
        elif 'today' in item['sections']:
            do_first.append(item)
        else:
            later.append(item)

    return [
        {'key': 'do_first', 'title': 'Do first', 'subtitle': 'Overdue, due today, or holding up other people.', 'items': do_first},
        {'key': 'quick_decisions', 'title': 'Quick decisions', 'subtitle': 'Approvals and reviews waiting for your decision.', 'items': quick_decisions},
        {'key': 'blocked_chase', 'title': 'Blocked: chase', 'subtitle': 'Waiting on another person, task, or approver.', 'items': blocked_chase},
        {'key': 'later', 'title': 'Later', 'subtitle': 'Scheduled or ready when your priority list is clear.', 'items': later},
    ]


def pick_next(plan: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one thing to do now: the first item of the day plan that is not blocked or already waiting for approval."""
    for group in plan:
        if group['key'] == 'blocked_chase':
            continue
        for item in group['items']:
            if not item.get('pending_done'):
                return item
    return None


def _first_name(person_name: str) -> str:
    raw = str(person_name or '').strip()
    if not raw:
        return ''
    return raw.split()[0]


def greeting_for_hour(person_name: str, hour: int) -> str:
    if hour < 12:
        salutation = 'Good morning'
    elif hour < 17:
        salutation = 'Good afternoon'
    else:
        salutation = 'Good evening'
    first = _first_name(person_name)
    return f'{salutation}, {first}.' if first else f'{salutation}.'


def daily_brief(
    person_name: str,
    items: list[dict[str, Any]],
    today: dt.date,
    hour: int,
    role: str,
    *,
    projects_at_risk: list[str] | None = None,
    closed_yesterday: int = 0,
    site_report_missing: bool = False,
) -> dict[str, Any]:
    """Build the personal daily greeting and fact-grounded brief (shared by My Work, Chat, and Rhythm)."""
    greeting = greeting_for_hour(person_name, hour)
    today_items = sorted([i for i in items if 'today' in i.get('sections', ())], key=sort_key)
    upcoming_items = sorted([i for i in items if 'upcoming' in i.get('sections', ())], key=sort_key)
    approvals = [i for i in items if 'approvals' in i.get('sections', ())]
    blocked = [i for i in items if i['status'] != 'done' and i['dependency']['blocked_by']]
    drawings = [i for i in items if i['status'] != 'done' and i['work_type'] == 'drawing_revision']

    overdue_n = sum(1 for i in today_items if i['overdue'])
    due_today_n = sum(1 for i in today_items if not i['overdue'] and i['due_date'] == today.isoformat())
    total_today = len(today_items)

    lines: list[dict[str, Any]] = []

    if total_today == 0:
        if upcoming_items:
            nxt = upcoming_items[0]
            headline = f"Nothing is due today. Next up: {nxt['title']} on {nxt['due_date']}."
        else:
            headline = 'Your list is clear.'
    else:
        word = 'thing' if total_today == 1 else 'things'
        qualifier = 'left today' if hour >= 12 else 'today'
        parts = []
        if overdue_n:
            parts.append(f'{overdue_n} overdue')
        if due_today_n:
            parts.append(f'{due_today_n} due')
        detail = f": {' and '.join(parts)}" if parts else ''
        headline = f'You have {total_today} {word} {qualifier}{detail}.'

        # 1. Start with
        top = today_items[0]
        where = f", {top['project_name']}" if top['project_name'] else ''
        start_text = f"Start with {top['title']}{where}."
        if top['dependency']['blocking']:
            b_labels = top.get('blocking_labels') or []
            n_b = len(top['dependency']['blocking'])
            if b_labels:
                start_text += f" Waiting on it: {', '.join(b_labels[:2])}."
            else:
                start_text += f" {n_b} task{'s are' if n_b != 1 else ' is'} waiting on it."
        lines.append({'text': start_text, 'item_id': top['id']})

    # 2. Waiting on you (approvals)
    if approvals and len(lines) < 4:
        sheets = sum(1 for i in approvals if i['work_type'] == 'timesheet_approval')     # counted apart: Home and Approvals list requests only
        n_app = len(approvals) - sheets
        amounts = [int(i.get('amount_paise') or 0) for i in approvals if i['work_type'] == 'money_approval']
        money_paise = sum(amounts)
        base = f"{n_app} approval{'s' if n_app != 1 else ''} waiting for your decision"
        if role in ('accounts', 'admin') and money_paise > 0:
            scope = "with an amount shown" if any(not amount for amount in amounts) else "total"
            base += f" ({format_inr_paise(money_paise)} {scope})"
        also = f"{sheets} timesheet{'s' if sheets != 1 else ''} to check"
        lines.append({'text': (f'{base}, and {also}.' if sheets else f'{base}.') if n_app else f'{also}.', 'item_id': approvals[0]['id']})

    # 3. Blocked
    if blocked and len(lines) < 4:
        first_b = blocked[0]
        b_labels = first_b.get('blocked_by_labels') or []
        n_blk = len(blocked)
        if b_labels:
            blk_text = f"{n_blk} task{'s are' if n_blk != 1 else ' is'} waiting for {b_labels[0]}."
        else:
            blk_text = f"{n_blk} task{'s are' if n_blk != 1 else ' is'} blocked."
        lines.append({'text': blk_text, 'item_id': first_b['id']})

    # 4. By role
    if len(lines) < 4:
        if role == 'site_engineer' and site_report_missing:
            lines.append({'text': "Today's site report is not in yet.", 'item_id': 'site_report:today'})
        elif role == 'architect' and drawings:
            n_d = len(drawings)
            lines.append({
                'text': f"{n_d} drawing{'s were' if n_d != 1 else ' was'} sent back to you for revision.",
                'item_id': drawings[0]['id'],
            })
        elif role in ('admin', 'manager') and projects_at_risk:
            shown = ', '.join(projects_at_risk[:3])
            lines.append({'text': f'Projects at risk: {shown}.'})

    # 5. Yesterday
    if closed_yesterday > 0 and len(lines) < 4:
        lines.append({'text': f"You closed {closed_yesterday} task{'s' if closed_yesterday != 1 else ''} yesterday."})

    facts = {
        'greeting': greeting,
        'headline': headline,
        'lines': [l['text'] for l in lines],
        'date': today.isoformat(),
        'role': role,
    }
    facts_hash = hashlib.sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16]
    text_parts = [greeting, headline] + [l['text'] for l in lines]
    return {
        'greeting': greeting,
        'headline': headline,
        'lines': lines,
        'written_by': 'auto',
        'date': today.isoformat(),
        'hour': int(hour),
        'facts_hash': facts_hash,
        'text': '\n'.join(text_parts),
    }


def _extract_numbers(text: str) -> set[str]:
    return {m.replace(',', '') for m in re.findall(r'\d[\d,]*(?:\.\d+)?', text or '')}


def _extract_rupee_amounts(text: str) -> set[str]:
    return {m.replace(',', '') for m in re.findall(r'₹\s*\d[\d,]*(?:\.\d+)?', text or '')}


def _extract_dates(text: str) -> set[str]:
    return set(re.findall(r'\b\d{4}-\d{2}-\d{2}\b', text or ''))


def _extract_proper_tokens(text: str) -> set[str]:
    """Capitalized words appearing mid-sentence (not sentence-initial) to catch invented names."""
    tokens: set[str] = set()
    for sentence in re.split(r'[.!?\n]+', text or ''):
        words = re.findall(r"[A-Za-z][A-Za-z0-9'_-]*", sentence.strip())
        for word in words[1:]:
            if word[0].isupper() and word not in {'I', 'Today', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'}:
                tokens.add(word.casefold())
    return tokens


def verify_ai_brief(candidate: str, facts_text: str) -> bool:
    """Verify an AI-reworded brief contains no invented numbers, ₹ amounts, dates, or names and is < 400 chars."""
    if not isinstance(candidate, str):
        return False
    cleaned = candidate.strip()
    if not cleaned or len(cleaned) >= 400:
        return False
    if not (_extract_numbers(cleaned) <= _extract_numbers(facts_text)):
        return False
    if not (_extract_rupee_amounts(cleaned) <= _extract_rupee_amounts(facts_text)):
        return False
    if not (_extract_dates(cleaned) <= _extract_dates(facts_text)):
        return False
    facts_words = {w.casefold() for w in re.findall(r"[A-Za-z][A-Za-z0-9'_-]*", facts_text or '')}
    if not (_extract_proper_tokens(cleaned) <= facts_words):
        return False
    return True
