"""Ready-made boxes for a dashboard that read StudioOS's own screens: money, tasks, leave and check-ins.

A saved report reads records people make under Records and workflows. Invoices, bills, expenses, leave requests and
check-ins live in their own places, so each box here reads the same function that place uses, with the reader's own
access. Read-only: nothing here is stored, and nothing here can be edited.
"""
from __future__ import annotations

import re
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db as M
from .access import visible_project_ids
from .chart_of_accounts import local_today
from .money_format import inr
from .roles import BOOKS_ROLES, PEOPLE_INSIGHT_ROLES

NOTE = 'Read from StudioOS itself, up to date each time it is opened.'


def _day(value) -> str:
    from .approval_facts import day_words
    return day_words(value) if value else ''


def _listing(columns, rows) -> dict:
    return {'mode': 'list', 'column_labels': columns, 'matched': len(rows),
            'rows': [{'record_id': None, 'label': str(cells[0]), 'cells': [str(c) for c in cells]} for cells in rows]}


def _grouped(groups, measure, rows, money=True) -> dict:
    """rows: ((group words, …), number), biggest first."""
    rows = sorted(rows, key=lambda r: (-r[1], r[0]))
    return {'mode': 'grouped', 'group_labels': groups, 'measure_labels': [measure], 'matched': len(rows), 'groups': len(rows),
            'rows': [{'group': list(g), 'values': [inr(n) if money else str(n)], 'numbers': [str(n / 100) if money else str(n)], 'record_ids': []} for g, n in rows]}


def _companies(db):
    return list(db.scalars(select(M.AccountingEntity.id).order_by(M.AccountingEntity.id)))


def _dues(db, user):
    """Client invoices still owed, with what is due today; retention waits for its own day."""
    from .chat_actions import _owed_invoices
    allowed = visible_project_ids(db, user)
    today, out = local_today().isoformat(), []
    for inv, client, owed, at in _owed_invoices(db):
        if allowed is not None and inv.project_id not in allowed:
            continue
        due = at['due_paise']
        when = 'Held back until ' + _day(at['held_until']) if not due else (f'Late, was due {_day(at["due_date"])}' if at['due_date'] and at['due_date'] < today else f'Due {_day(at["due_date"])}')
        out.append((client, inv.invoice_number, when, inr(owed)))
    return _listing(['Client', 'Invoice', 'When', 'Still owed'], out)


def _payables(db, user):
    from .books_routes import ap_ageing
    totals = defaultdict(int)
    for ent in _companies(db):
        for r in ap_ageing(db, ent)['by_supplier']:
            totals[(r['supplier_name'],)] += r['total_paise']
    return _grouped(['Supplier'], 'We owe', [(k, v) for k, v in totals.items() if v > 0])


def _expenses(by):
    def run(db, user):
        from .expense_list import _live, pick
        month = local_today().isoformat()[:7]
        rows = db.scalars(select(M.FinanceExpense).where(M.FinanceExpense.date.like(month + '%'), _live(M.FinanceExpense.journal_id))).all()
        allowed = visible_project_ids(db, user)
        if allowed is not None:
            rows = [r for r in rows if r.project_id in allowed]
        names = pick(db, M.Project if by == 'project' else M.GLAccount, (r.project_id if by == 'project' else r.expense_account_id for r in rows))
        totals = defaultdict(int)
        for r in rows:
            row = names.get(r.project_id if by == 'project' else r.expense_account_id)
            totals[(row.name if row else 'Office / common costs',)] += r.amount_paise
        return _grouped(['Project' if by == 'project' else 'Spent on'], 'Expenses this month', list(totals.items()))
    return run


def _banks(db, user):
    from .books_routes import bank_balance_rows, cash_balance_rows
    rows = [(r[2], int(r.balance_paise)) for r in (*bank_balance_rows(db), *cash_balance_rows(db))]
    return _listing(['Account', 'Balance'], [(name, inr(balance)) for name, balance in rows])


def _late_tasks(db, user):
    """Overdue work per person: only tasks this reader may see."""
    from .access import task_visible
    from .approval_facts import person_name
    from .work_rules_core import CLOSED_TASK_STATUSES
    allowed = visible_project_ids(db, user)
    today, late = local_today().isoformat(), defaultdict(int)
    for t in db.scalars(select(M.Task).where(M.Task.deleted_at.is_(None), M.Task.due_date != '', M.Task.due_date < today,
                                             M.Task.status.not_in(CLOSED_TASK_STATUSES))):
        if task_visible(user, allowed, t):
            late[(person_name(db, t.assignee) if t.assignee else 'Nobody yet',)] += 1
    return _grouped(['Person'], 'Late tasks', list(late.items()), money=False)


def _leave_waiting(db, user):
    from .approval_facts import person_name
    from .people_leave import waiting
    rows = [i.after_data for i, _t in waiting(db)]
    return _listing(['Person', 'From', 'To', 'Leave type', 'Reason'], [
        (person_name(db, d.get('user_id')), _day(d.get('from_date')), _day(d.get('to_date')), d.get('leave_type') or '', d.get('reason') or '') for d in rows])


def _attendance(db, user):
    """Approved check-ins this month, by person. Shown as days, the way the Attendance page counts them."""
    from .approval_facts import person_name
    from .attendance import day_rows, state_of
    today = local_today()
    days: dict = defaultdict(lambda: [0, 0])
    for (who, _day_iso), found in day_rows(db, today.replace(day=1).isoformat(), today.isoformat()).items():
        state = state_of(found[1])
        if state != 'refused':
            days[who][0 if state == 'approved' else 1] += 1
    rows = sorted((person_name(db, who), str(a), str(b)) for who, (a, b) in days.items())
    return _listing(['Person', 'Days present', 'Waiting for approval'], rows)


MONEY, STAFF = tuple(BOOKS_ROLES), tuple(PEOPLE_INSIGHT_ROLES)
# key: (title, who may read it, how it is worked out, how it looks at first)
LIVE = {
    'live_client_dues': ('Client invoices still to be paid', MONEY, _dues, 'table'),
    'live_supplier_dues': ('What we owe suppliers', MONEY, _payables, 'table'),
    'live_expenses_by_project': ('Expenses this month by project', MONEY, _expenses('project'), 'bar'),
    'live_expenses_by_account': ('Expenses this month by what they were for', MONEY, _expenses('account'), 'bar'),
    'live_bank_balances': ('Bank and cash balances', MONEY, _banks, 'table'),
    'live_late_tasks': ('Late tasks by person', None, _late_tasks, 'bar'),
    # These two came with the People pack and read record types nobody fills in: the real requests and check-ins are elsewhere.
    'leave_waiting': ('Leave requests waiting for a decision', STAFF, _leave_waiting, 'table'),
    'attendance_this_month': ('Attendance this month', STAFF, _attendance, 'table'),
}
QUESTIONS = [
    (r'\bexpen[sc]\w*\b.*\b(by|per|for each)\s+project|project\s*wise\s+expen', 'live_expenses_by_project'),
    (r'\bexpen[sc]\w*\b.*\b(by|per)\s+(category|account|kind|head)', 'live_expenses_by_account'),
    (r'\b(late|overdue|delayed)\b.*\btasks?\b.*\b(by|per|for each)\s+(person|people|assignee|owner|staff)|\btasks?\b.*\b(late|overdue|delayed)\b.*\b(by|per|for each)\s+(person|people|assignee|owner|staff)', 'live_late_tasks'),
    (r'\b(unpaid|overdue|pending|due)\b.*\binvoices?\b|\binvoices?\b.*\b(unpaid|overdue|pending|due)\b|\bclients?\b.*\bowe', 'live_client_dues'),
    (r'\bowe\b.*\bsuppliers?\b|\bsuppliers?\b.*\b(dues?|owed)\b|\bunpaid\b.*\bbills?\b|\bbills?\b.*\b(unpaid|due)\b', 'live_supplier_dues'),
    (r'\b(bank|cash)\b.*\bbalances?\b', 'live_bank_balances'),
    (r'\bleave\b.*\b(waiting|pending|requests?)\b', 'leave_waiting'),
    (r'\battendance\b.*\bmonth\b', 'attendance_this_month'),
]


def may_read(user, key: str) -> bool:
    roles = LIVE[key][1]
    return roles is None or user.role in roles or user.role == 'admin'


def definition(key: str) -> dict:
    title, roles, _run, kind = LIVE[key]
    return {'key': key, 'title': title, 'base': 'studioos', 'live': True, 'display': {'kind': kind}, **({'visible_to': list(roles)} if roles else {})}


def listed(user=None) -> list[dict]:
    """The boxes this person may put on a dashboard, in the shape of a saved report."""
    return [{'key': k, 'title': LIVE[k][0], 'base': 'studioos', 'pack': None, 'ticket_id': None, 'live': True, 'definition': definition(k),
             'display': {'kind': LIVE[k][3]}} for k in LIVE if user is None or may_read(user, k)]


def run(db: Session, user, key: str) -> dict:
    if key not in LIVE or not may_read(user, key):
        raise ValueError('This box is not open to your role.')
    out = LIVE[key][2](db, user)
    return {'key': key, 'title': LIVE[key][0], 'base': 'studioos', 'scanned': out['matched'], 'as_of': local_today().isoformat(), 'live': True, **out}


def displays(key: str) -> list[dict]:
    """A list reads as a table; totals by person or project can be a chart too."""
    grouped = LIVE[key][3] == 'bar'
    return [{'kind': 'table'}, *([{'kind': 'bar'}] if grouped or key == 'live_supplier_dues' else []), {'kind': 'print'}]


def answer(user, question: str) -> str | None:
    """The box that answers a plain question, or None so the usual reader tries it."""
    text = str(question or '').casefold()
    return next((key for pattern, key in QUESTIONS if re.search(pattern, text) and may_read(user, key)), None)
