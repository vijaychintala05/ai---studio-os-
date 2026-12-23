"""Notices a bookkeeping and work-management app is expected to send, all in one place.

Run by the scheduler (every pass for the quick ones, once the morning hour has come for the daily ones). Every notice:
- goes only to people allowed to see what it is about (roles from roles.py, tasks through access.py);
- has fixed lock-screen wording with no names and no amounts (the details are in the body, read inside the app);
- is sent once (the `kind` carries the record and day, and a repeat pass finds it and skips it).
Nothing here changes a record. Tasks due today or overdue are in task_notices.py.

Work:   a task is given to you; you are @mentioned in a task discussion.
Money:  invoices past due or due in 3 days; supplier bills due in 3 days or past due; a client payment was received;
        a Books entry was reversed; unmatched bank lines; a budget is passed; last month is not closed yet.
        Money notices go only to roles that may see amounts (never site engineers or viewers); their emails list each
        invoice, bill, payment or reversal with its facts (books_details.py).
Approvals: drafts waiting for an approver; your submitted draft was approved.
System: a scheduled job failed (Admin only).
"""
from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import notifications
from .access import can_access_task
from .db import (AccountingEntity, ApprovalTicket, ApprovalTicketItem, ClosedAccountingPeriod,
                 FinanceBankStatementLine, FinanceReversal, JobRun, NotificationEvent, SalesReceipt, Task, TaskComment, User, now)
from .money_format import inr
from .work_rules_core import CLOSED_TASK_STATUSES
from .roles import AMOUNT_ROLES, APPROVER_ROLES, BOOKS_ROLES

DAILY_HOUR = 8                 # daily money and approval reminders start at 8 am (firm time)
RECENT = dt.timedelta(days=2)  # quick notices look back this far, so a pass that was missed still catches up
from .books_details import DUE_SOON_DAYS as BILL_WARNING_DAYS   # one due-soon window, the one bills() counts with
BANK_LINE_AGE_DAYS = 7


def _people(db: Session, roles) -> list[User]:
    return list(db.scalars(select(User).where(User.active.is_(True), User.role.in_(roles)).order_by(User.id)))


def plain_summary(text: str | None, limit: int = 120) -> str:
    """A ticket summary for a notice: the first line only, with no raw field dump (JSON) after it."""
    line = (text or '').strip().splitlines()[0] if (text or '').strip() else ''
    line = re.split(r'\s*(?:[\[{]|"\w+"\s*:)', line, maxsplit=1)[0].rstrip(' :,-')
    return line if len(line) <= limit else line[:limit - 1].rstrip() + '\u2026'


def _once(db: Session, user: User, kind: str, urgency: str, title: str, body: str, link: str = '/') -> bool:
    kind = kind[:40]
    if db.scalar(select(NotificationEvent.id).where(NotificationEvent.recipient_id == user.id,
                                                    NotificationEvent.kind == kind).limit(1)):
        return False
    notifications.send(db, [user.id], kind=kind, urgency=urgency, title=title, body=body, link=link)
    return True


def _names(user: User) -> set[str]:
    from .access import person_keys
    return person_keys(user)


# ---------------------------------------------------------------- work

def task_assigned(db: Session, today: dt.date) -> int:
    since = now() - RECENT
    sent = 0
    users = [u for u in db.scalars(select(User).where(User.active.is_(True)).order_by(User.id))]
    tasks = db.scalars(select(Task).where(Task.deleted_at.is_(None), Task.assignee != '',
                                          func.coalesce(Task.updated_at, Task.created_at) >= since)).all()
    for task in tasks:
        if task.status in CLOSED_TASK_STATUSES:
            continue
        for user in users:
            if (task.assignee or "").strip().lower() not in _names(user) or task.created_by_id == user.id:
                continue
            if not can_access_task(db, user, task):
                continue
            sent += _once(db, user, f'task_new:{task.id}:{user.id}', 'needs_action', 'A task was given to you', task.title)
    return sent


def mentions(db: Session, today: dt.date) -> int:
    since = now() - RECENT
    sent = 0
    for comment in db.scalars(select(TaskComment).where(TaskComment.created_at >= since, TaskComment.mentions.is_not(None))):
        wanted = {str(m).casefold() for m in (comment.mentions or [])}
        task = db.get(Task, comment.task_id)
        if not wanted or task is None:
            continue
        for user in _people(db, ('admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer')):
            if user.id == comment.author_id or not (wanted & {user.username.casefold(), (user.display_name or '').casefold()}):
                continue
            if can_access_task(db, user, task):
                sent += _once(db, user, f'mention:{comment.id}:{user.id}', 'needs_action', 'You were mentioned in a task',
                              f'{comment.author_name or "Someone"} on "{task.title}"')
    return sent


# ---------------------------------------------------------------- approvals

def approvals(db: Session, today: dt.date) -> int:
    sent = 0
    waiting = db.scalar(select(func.count(ApprovalTicketItem.id)).where(ApprovalTicketItem.status == 'pending')) or 0
    if waiting:
        for user in _people(db, APPROVER_ROLES):
            sent += _once(db, user, f'approve_wait:{today.isoformat()}', 'needs_action', 'Drafts are waiting for your approval',
                          f'{waiting} draft item{"s" if waiting != 1 else ""} waiting.')
    since = now() - RECENT
    for ticket in db.scalars(select(ApprovalTicket).where(ApprovalTicket.status == 'committed', ApprovalTicket.committed_at >= since)):
        user = db.get(User, ticket.submitter_id)
        if user is not None and user.active:
            sent += _once(db, user, f'approved:{ticket.id}', 'normal', 'Your draft was approved', plain_summary(ticket.summary))
    return sent


# ---------------------------------------------------------------- money (daily)

def _plural(n: int, word: str) -> str:
    return f'{n} {word}{"s" if n != 1 else ""}'


def _total(rows: list[dict]) -> str:
    return inr(sum(r['amount_paise'] for r in rows))


def invoices_overdue(db: Session, today: dt.date) -> int:
    from .books_details import invoices
    late = invoices(db, today, today, late=True)
    if not late:
        return 0
    body = f'{_plural(len(late), "invoice")} past the due date, {_total(late)} still to collect.'
    return sum(_once(db, u, f'inv_late:{today.isoformat()}', 'needs_action', 'Invoices are past due', body, '/')
               for u in _people(db, AMOUNT_ROLES))


def invoices_due_soon(db: Session, today: dt.date) -> int:
    from .books_details import DUE_SOON_DAYS, invoices
    soon = invoices(db, today, today, late=False)
    if not soon:
        return 0
    body = f'{_plural(len(soon), "invoice")} due within {DUE_SOON_DAYS} days, {_total(soon)} to collect.'
    return sum(_once(db, u, f'inv_soon:{today.isoformat()}', 'needs_action', 'Invoices are due soon', body, '/')
               for u in _people(db, AMOUNT_ROLES))


def bills_due(db: Session, today: dt.date) -> int:
    from .books_details import bills
    late, soon = bills(db, today, today, late=True), bills(db, today, today, late=False)
    sent = 0
    if late:
        body = f'{_plural(len(late), "supplier bill")} past due, {_total(late)} owed.'
        sent += sum(_once(db, u, f'bill_late:{today.isoformat()}', 'urgent', 'Supplier bills are past due', body)
                    for u in _people(db, AMOUNT_ROLES))
    if soon:
        body = f'{_plural(len(soon), "supplier bill")} due within {BILL_WARNING_DAYS} days, {_total(soon)}.'
        sent += sum(_once(db, u, f'bill_soon:{today.isoformat()}', 'needs_action', 'Supplier bills are due soon', body)
                    for u in _people(db, AMOUNT_ROLES))
    return sent


def bank_lines_unmatched(db: Session, today: dt.date) -> int:
    cutoff = (today - dt.timedelta(days=BANK_LINE_AGE_DAYS)).isoformat()
    from .bank_matching import settled_line_ids as matched_line_ids
    count = db.scalar(select(func.count(FinanceBankStatementLine.id)).where(
        FinanceBankStatementLine.booking_date <= cutoff,
        FinanceBankStatementLine.id.notin_(matched_line_ids(db) or {-1}))) or 0
    if not count:
        return 0
    body = f'{count} bank line{"s" if count != 1 else ""} older than {BANK_LINE_AGE_DAYS} days still not matched to a record.'
    return sum(_once(db, u, f'bank_open:{today.isoformat()}', 'needs_action', 'Bank lines need matching', body)
               for u in _people(db, BOOKS_ROLES))


def budgets_passed(db: Session, today: dt.date) -> int:
    from .budget_models import BudgetBreach, WorkBudget
    sent = 0
    for breach in db.scalars(select(BudgetBreach).where(BudgetBreach.acknowledged_at.is_(None))):
        budget = db.get(WorkBudget, breach.budget_id)
        if budget is not None and budget.scope == 'project':   # the same rule as the Budget screen (budget_rules)
            body = (f'Known costs of {inr(breach.actual_paise)} (spent plus orders still to bill) are over the budget '
                    f'of {inr(breach.budget_paise)}.')
        else:
            body = f'Approved time of {inr(breach.actual_paise)} is over the {budget.scope if budget else ""} budget of {inr(breach.budget_paise)}.'.replace('the  budget', 'the budget')
        for u in _people(db, AMOUNT_ROLES):
            sent += _once(db, u, f'budget:{breach.id}', 'needs_action', 'A project budget has been passed', body)
    return sent


def month_not_closed(db: Session, today: dt.date) -> int:
    if today.day > 7:
        return 0
    last = (today.replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m')
    sent = 0
    for entity in db.scalars(select(AccountingEntity)):
        if db.scalar(select(ClosedAccountingPeriod.id).where(ClosedAccountingPeriod.entity_id == entity.id,
                                                             ClosedAccountingPeriod.year_month == last)):
            continue
        for u in _people(db, BOOKS_ROLES):
            sent += _once(db, u, f'month:{entity.id}:{last}', 'needs_action', 'Last month is not closed yet',
                          f'{entity.name}: {last} still needs its month-end check.')
    return sent


# ---------------------------------------------------------------- money (as it happens)

def payments_received(db: Session, today: dt.date) -> int:
    """A client payment was recorded against an invoice (posted to Books)."""
    since = now() - RECENT
    sent = 0
    for rec in db.scalars(select(SalesReceipt).where(SalesReceipt.journal_id.is_not(None), SalesReceipt.created_at >= since)):
        body = f'{inr(rec.amount_paise)} received.'
        for u in _people(db, AMOUNT_ROLES):
            sent += _once(db, u, f'receipt:{rec.id}', 'normal', 'A client payment was received', body)
    return sent


def books_reversals(db: Session, today: dt.date) -> int:
    """A posted Books entry was reversed. Books users are told, with the reason, so a wrong reversal is caught early."""
    since = now() - RECENT
    sent = 0
    for rev in db.scalars(select(FinanceReversal).where(FinanceReversal.created_at >= since)):
        body = f'Entry #{rev.original_journal_id} was reversed.'
        for u in _people(db, BOOKS_ROLES):
            sent += _once(db, u, f'reversal:{rev.id}', 'needs_action', 'A Books entry was reversed', body)
    return sent


# ---------------------------------------------------------------- system

def job_failures(db: Session, today: dt.date) -> int:
    since = now() - RECENT
    sent = 0
    for run in db.scalars(select(JobRun).where(JobRun.outcome == 'failed', JobRun.started_at >= since)):
        for u in _people(db, ('admin',)):
            sent += _once(db, u, f'job_fail:{run.id}', 'urgent', 'A scheduled job failed', f'{run.job}: {(run.detail or "")[:200]}')
    return sent


def weekly_snag_lists(db: Session, today: dt.date) -> int:
    """Monday morning, to the managers and the owner: each site's open snag list is ready to look at. It is never sent to a contractor."""
    if today.weekday() != 0:
        return 0
    from . import sitework_routes
    from .db import Project
    from .sitework_models import SiteSetting
    sent = 0
    for project in db.scalars(select(Project).join(SiteSetting, SiteSetting.project_id == Project.id).where(SiteSetting.enabled.is_(True), Project.deleted_at.is_(None))):
        snags = sitework_routes.site_snags(db, project.id)
        waiting, check = (sum(1 for s in snags if s['status'] in states) for states in (('Open', 'In progress'), ('Resolved',)))
        if not waiting and not check:
            continue
        late = sum(1 for s in snags if s['status'] in ('Open', 'In progress') and s['due_date'] and s['due_date'] < today.isoformat())
        body = f"{project.name}: {_plural(waiting, 'open snag')}, {late} overdue, {check} waiting for you to check. Open the PDF to look at it or pass it on."
        for user in _people(db, APPROVER_ROLES):
            sent += _once(db, user, f'snag-list:{project.id}:{today.isoformat()}', 'normal', 'The weekly snag list is ready', body, f'/api/site/snags.pdf?project_id={project.id}&photos=true')
    return sent


QUICK = (task_assigned, mentions, approvals, payments_received, books_reversals, job_failures)
DAILY = (invoices_overdue, invoices_due_soon, bills_due, bank_lines_unmatched, budgets_passed, month_not_closed, weekly_snag_lists)


def send_all(db: Session, today: dt.date, local_hour: int) -> int:
    """One scheduler pass. Each check runs on its own, so one failure never stops the others. The caller commits."""
    import logging
    sent = 0
    for check in QUICK + (DAILY if local_hour >= DAILY_HOUR else ()):
        try:
            with db.begin_nested():
                sent += check(db, today)
        except Exception:
            logging.getLogger('studioos.scheduler').exception('StudioOS notice check failed: %s', check.__name__)
    return sent
