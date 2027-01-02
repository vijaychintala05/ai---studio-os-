"""Notices a bookkeeping and work-management app is expected to send, all in one place.

Run by the scheduler (every pass for the quick ones, once the morning hour has come for the daily ones). Every notice:
- goes only to people allowed to see what it is about (roles from roles.py, tasks through access.py);
- has fixed lock-screen wording with no names and no amounts (the details are in the body, read inside the app);
- is sent once (the `kind` carries the record and day, and a repeat pass finds it and skips it).
Nothing here changes a record. Tasks due today or overdue are in task_notices.py.

Work:   a task is given to you; a snag is given to you, fixed or sent back; you are @mentioned in a task discussion; a task has been overdue for a day (the person's
        manager) or three days (the Admin), counted in working days.
Days off: a holiday is marked or cancelled (everyone who works there), and a reminder at 6 pm the evening before.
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

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import notifications
from .access import can_access_task
from .db import (AccountingEntity, ApprovalTicket, ApprovalTicketItem, ClosedAccountingPeriod,
                 FinanceBankStatementLine, FinanceReversal, JobRun, NotificationEvent, SalesReceipt, Task, TaskComment, User, now)
from .money_format import inr
from .validators import day_or_none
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


def _once(db: Session, user: User, kind: str, urgency: str, title: str, body: str, link: str = '/', phone: bool = False) -> bool:
    kind = kind[:40]
    if db.scalar(select(NotificationEvent.id).where(NotificationEvent.recipient_id == user.id,
                                                    NotificationEvent.kind == kind).limit(1)):
        return False
    notifications.send(db, [user.id], kind=kind, urgency=urgency, title=title, body=body, link=link, phone=phone)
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
            sent += _once(db, user, f'task_new:{task.id}:{user.id}', 'needs_action', 'A task was given to you', task.title, link=f'/#/task/{task.id}')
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
                              f'{comment.author_name or "Someone"} on "{task.title}"', link=f'/#/task/{task.id}')
    return sent


def snag_steps(db: Session, today: dt.date) -> int:
    """A snag given to you; one that is fixed, to whoever may check it; one sent back, to whoever fixed it and whoever has it."""
    from .access import can_access_project
    from .db import FlexibleRecord, UniversalRecordRevision
    from .roles import WORK_ROLES
    from .sitework_models import SiteSnag, SiteSnagEvent
    since, sent = now() - RECENT, 0
    steps = db.scalars(select(SiteSnagEvent).where(SiteSnagEvent.created_at >= since).order_by(SiteSnagEvent.id)).all()
    touched = set(db.scalars(select(UniversalRecordRevision.record_id).where(
        UniversalRecordRevision.created_at >= since, UniversalRecordRevision.record_id.in_(select(SiteSnag.record_id)))))
    snags = {r.id: r for r in db.scalars(select(FlexibleRecord).where(
        FlexibleRecord.id.in_(touched | {s.record_id for s in steps} or {-1}), FlexibleRecord.deleted_at.is_(None)))}
    if not snags:
        return 0
    people = {u.id: u for u in _people(db, WORK_ROLES)}

    def tell(ids, kind, urgency, title, snag, note=''):
        link, count = f'/#/sitework/{snag.project_id}', 0
        for uid in sorted({i for i in ids if i in people}):
            if can_access_project(db, people[uid], snag.project_id):
                count += _once(db, people[uid], f'{kind}:{uid}', urgency, title, str((snag.data or {}).get('title') or 'Snag') + (f': {note}' if note else ''), link)
        return count

    said = {}                                       # the newest comment on each snag
    for s in steps:
        if s.step == 'comment':
            said[s.record_id] = s
    latest = {s.record_id: s for s in steps if s.step not in ('comment', 'corrected')}        # only what the snag is now: one fixed and sent back again is not waiting for a check
    for snag in snags.values():
        data = snag.data or {}
        status, owner = str(data.get('issue_status') or 'Open'), data.get('owner')
        if status in ('Open', 'In progress') and owner != data.get('raised_by'):
            sent += tell([owner], f'snag_new:{snag.id}', 'needs_action', 'A snag was given to you', snag)
        word = said.get(snag.id)
        if word is not None and status != 'Closed':
            sent += tell({owner, data.get('raised_by')} - {word.user_id}, f'snag_comment:{word.id}', 'fyi', 'A comment on your snag', snag, word.note[:200])
        step = latest.get(snag.id)
        if step is None:
            continue
        if step.step == 'fixed' and status == 'Resolved':
            sent += tell([u.id for u in people.values() if u.role in APPROVER_ROLES and u.id != step.user_id], f'snag_fixed:{step.id}', 'needs_action',
                         'A snag is fixed and waits for your check', snag)
        elif step.step in ('sent_back', 'reopened') and status in ('Open', 'In progress'):
            fixed = db.scalar(select(SiteSnagEvent.user_id).where(SiteSnagEvent.record_id == snag.id, SiteSnagEvent.step == 'fixed')
                              .order_by(SiteSnagEvent.id.desc()).limit(1))
            sent += tell({owner, fixed} - {step.user_id}, f'snag_back:{step.id}', 'needs_action', 'A snag was sent back to you', snag, step.note)
    return sent


MANAGER_AFTER = 1    # working days after a task became overdue (owner decision, 4 Dec 2026)
OWNER_AFTER = 3


def overdue_escalation(db: Session, today: dt.date) -> int:
    """Each working morning: a person's manager hears of tasks overdue for a working day, the Admin of those overdue for
    three. One notice a day each, listing the tasks, until they are done. The person was told on the first day
    (task_notices). Sundays and holidays do not count, and nothing is sent on them."""
    from .db import Project
    from .people_rules import jobs_in_force, working_days
    if not working_days(db, today, today):
        return 0
    tasks = db.scalars(select(Task).outerjoin(Project, Project.id == Task.project_id).where(
        Task.deleted_at.is_(None), Project.deleted_at.is_(None), Task.project_id.is_not(None),
        Task.status.notin_(CLOSED_TASK_STATUSES), Task.due_date != '', Task.due_date < today.isoformat())
        .order_by(Task.due_date, Task.id)).all()
    if not tasks:
        return 0
    people = {u.id: u for u in db.scalars(select(User).where(User.active.is_(True)).order_by(User.id))}
    owner_of = {name: u.id for u in people.values() for name in _names(u)}
    jobs, days_late = jobs_in_force(db, today.isoformat()), {}
    team, late = {}, []
    for task in tasks:
        if task.due_date not in days_late:
            due = day_or_none(task.due_date)
            # The first working day after the due date is day 0, when the person themself is reminded.
            days_late[task.due_date] = int(working_days(db, due + dt.timedelta(days=1), today)) - 1 if due else 0
        days = days_late[task.due_date]
        if days < MANAGER_AFTER:
            continue
        who = owner_of.get((task.assignee or '').strip().lower())
        words = (task.title, days, (people[who].display_name or people[who].username) if who else 'nobody assigned')
        if days >= OWNER_AFTER:
            late.append(words)
        boss = jobs[who]['manager_id'] if who else None
        bosses = [people[boss]] if boss in people else [u for u in people.values() if u.role == 'manager' and u.id != who]
        for user in bosses:
            if can_access_task(db, user, task) and not (user.role == 'admin' and days >= OWNER_AFTER):
                team.setdefault(user.id, []).append(words)

    def body(rows):
        shown = '; '.join(f'{title} ({name}, {_plural(days, "day")} late)' for title, days, name in rows[:5])
        return shown + (f' and {len(rows) - 5} more' if len(rows) > 5 else '')

    sent = 0
    for user_id, rows in team.items():
        sent += _once(db, people[user_id], f'team_late:{today.isoformat()}', 'needs_action', 'Your team has overdue tasks', body(rows), '/#/tasks')
    if late:
        for user in _people(db, ('admin',)):
            sent += _once(db, user, f'owner_late:{today.isoformat()}', 'needs_action', 'Tasks are overdue by three days or more', body(late), '/#/tasks')
    return sent


# ---------------------------------------------------------------- days off

def _holiday_words(h) -> str:
    day = day_or_none(h.holiday_date)
    return f'{h.name}: {day:%A}, {day.day} {day:%B %Y}' + (' (half day)' if h.half_day else '')


def _holiday_people(db: Session, state) -> list[User]:
    from .people_rules import jobs_in_force
    users = list(db.scalars(select(User).where(User.active.is_(True)).order_by(User.id)))
    if not state:
        return users
    jobs = jobs_in_force(db)
    return [u for u in users if jobs[u.id]['work_state'] == state]


def _last_holiday_told(db: Session, user_id: int) -> int:
    kinds = db.scalars(select(NotificationEvent.kind).where(NotificationEvent.recipient_id == user_id, NotificationEvent.kind.like('holiday:%')))
    return max((int(k.split(':')[1]) for k in kinds), default=0)


def holidays_changed(db: Session, today: dt.date) -> int:
    """Everyone who gets the day off hears when it is marked. Several marked together arrive as one notice."""
    from .time_models import WorkHoliday
    since, sent = now() - RECENT, 0
    coming = db.scalars(select(WorkHoliday).where(WorkHoliday.holiday_date >= today.isoformat(), WorkHoliday.created_at >= since)
                        .order_by(WorkHoliday.holiday_date, WorkHoliday.id)).all()
    gone = db.scalars(select(WorkHoliday).where(WorkHoliday.holiday_date >= today.isoformat(), WorkHoliday.retired_at >= since)
                      .order_by(WorkHoliday.id)).all()
    if not coming and not gone:
        return 0
    allowed = {state: {u.id for u in _holiday_people(db, state)} for state in {h.state for h in [*coming, *gone]}}
    for user in _holiday_people(db, None):
        told = _last_holiday_told(db, user.id)
        fresh = [h for h in coming if h.id > told and h.retired_at is None and user.id in allowed[h.state]]
        for h in gone:
            if h.id <= told and user.id in allowed[h.state]:
                sent += _once(db, user, f'holiday_off:{h.id}', 'normal', 'A holiday was cancelled', _holiday_words(h) + ' is a working day again.', phone=True)
        if fresh:
            title = 'A holiday was marked' if len(fresh) == 1 else 'New holidays were marked'
            sent += _once(db, user, f'holiday:{max(h.id for h in fresh)}', 'normal', title, '; '.join(map(_holiday_words, fresh))[:4000], phone=True)
    return sent


def holiday_tomorrow(db: Session, today: dt.date) -> int:
    """At 6 pm the evening before a holiday, unless it was only marked today (they have just been told)."""
    from .time_models import WorkHoliday
    from .time_rules import studio_zone
    sent = 0
    for h in db.scalars(select(WorkHoliday).where(WorkHoliday.retired_at.is_(None),
                                                  WorkHoliday.holiday_date == (today + dt.timedelta(days=1)).isoformat())):
        made = h.created_at if h.created_at.tzinfo else h.created_at.replace(tzinfo=dt.timezone.utc)
        if made.astimezone(studio_zone()).date() >= today:
            continue
        for user in _holiday_people(db, h.state):
            sent += _once(db, user, f'holiday_eve:{h.id}', 'normal', 'Tomorrow is a holiday', _holiday_words(h), phone=True)
    return sent


# ---------------------------------------------------------------- clients

def client_said(db: Session, today: dt.date) -> int:
    """A client wrote, or answered a file, on the client portal: the people who talk to that client hear of it, unless they have
    already read it. Several messages on one project arrive as one notice an hour, so a chat never floods anyone."""
    from .access import can_access_project
    from .client_portal_models import PortalActivity
    from .client_portal_staff import seen_map
    from .db import Project
    from .roles import PORTAL_STAFF_ROLES
    rows = db.scalars(select(PortalActivity).where(PortalActivity.created_at >= now() - RECENT).order_by(PortalActivity.id)).all()
    if not rows:
        return 0
    projects = {p.id: p for p in db.scalars(select(Project).where(Project.id.in_({r.project_id for r in rows}), Project.deleted_at.is_(None)))}
    sent = 0
    for user in _people(db, PORTAL_STAFF_ROLES):
        seen = seen_map(db, user)
        for pid, project in projects.items():
            fresh = [r for r in rows if r.project_id == pid and r.id > seen.get(pid, 0)]
            if not fresh or not can_access_project(db, user, pid):
                continue
            for r in fresh:
                if r.kind == 'client_decision':
                    sent += _once(db, user, f'client_ans:{r.id}', 'needs_action', 'A client answered', f'{project.name}: {r.summary}', f'/#/portal/{pid}')
            said = [r for r in fresh if r.kind != 'client_decision']
            for hour in sorted({f'{r.created_at:%y%m%d%H}' for r in said}):
                mine = [r for r in said if f'{r.created_at:%y%m%d%H}' == hour]
                more = f' and {_plural(len(mine) - 1, "more message")}' if len(mine) > 1 else ''
                sent += _once(db, user, f'client_msg:{pid}:{hour}', 'needs_action', 'A client wrote to you', f'{project.name}: {mine[-1].summary}{more}',
                              f'/#/portal/{pid}')
    return sent


# ---------------------------------------------------------------- approvals

def approvals(db: Session, today: dt.date) -> int:
    sent = 0
    from .tickets import SUPERSEDED_REVIEW_NOTE, WITHDRAWN_NOTE, waiting_for
    for user in _people(db, APPROVER_ROLES):
        waiting = len(waiting_for(db, user))
        if waiting:
            sent += _once(db, user, f'approve_wait:{today.isoformat()}', 'needs_action', 'Requests are waiting for your approval',
                          f'{waiting} request{"s" if waiting != 1 else ""} waiting.', link='/#/approvals')
    since = now() - RECENT
    for ticket in db.scalars(select(ApprovalTicket).where(ApprovalTicket.status == 'committed', ApprovalTicket.committed_at >= since)):
        user = db.get(User, ticket.submitter_id)
        if user is not None and user.active and not _approved_it_themself(db, ticket):
            sent += _once(db, user, f'approved:{ticket.id}', 'normal', 'Your request was approved', _about(db, ticket), link=f'/#/tickets/{ticket.id}')
    for item in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.status.in_(('rejected', 'returned')), ApprovalTicketItem.decided_at >= since)
                           .order_by(ApprovalTicketItem.id)):
        ticket = db.get(ApprovalTicket, item.ticket_id)
        user = db.get(User, ticket.submitter_id) if ticket and ticket.submitter_id else None
        if user is None or not user.active or item.decided_by in (None, user.id) or item.review_note in (SUPERSEDED_REVIEW_NOTE, WITHDRAWN_NOTE):
            continue
        back = item.status == 'returned'
        sent += _once(db, user, f'{item.status}:{item.id}', 'needs_action' if back else 'normal',
                      'A request came back to you for a fix' if back else 'Your request was rejected',
                      _about(db, ticket) + (f'. {item.review_note.strip()}' if (item.review_note or '').strip() else ''), link=f'/#/tickets/{ticket.id}')
    return sent


def _approved_it_themself(db: Session, ticket) -> bool:
    """Nobody needs to be told of what they approved themselves a moment ago."""
    deciders = set(db.scalars(select(ApprovalTicketItem.decided_by).where(ApprovalTicketItem.ticket_id == ticket.id,
                                                                          ApprovalTicketItem.status == 'approved')))
    return deciders == {ticket.submitter_id}


def _about(db: Session, ticket) -> str:
    from .approval_facts import request_words
    items = db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == ticket.id).order_by(ApprovalTicketItem.id)).all()
    return request_words(db, ticket, items)['headline'][:300]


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
    return sum(_once(db, u, f'inv_late:{today.isoformat()}', 'needs_action', 'Invoices are past due', body, '/#/sales/invoices')
               for u in _people(db, AMOUNT_ROLES))


def invoices_due_soon(db: Session, today: dt.date) -> int:
    from .books_details import DUE_SOON_DAYS, invoices
    soon = invoices(db, today, today, late=False)
    if not soon:
        return 0
    body = f'{_plural(len(soon), "invoice")} due within {DUE_SOON_DAYS} days, {_total(soon)} to collect.'
    return sum(_once(db, u, f'inv_soon:{today.isoformat()}', 'needs_action', 'Invoices are due soon', body, '/#/sales/invoices')
               for u in _people(db, AMOUNT_ROLES))


def bills_due(db: Session, today: dt.date) -> int:
    from .books_details import bills
    late, soon = bills(db, today, today, late=True), bills(db, today, today, late=False)
    sent = 0
    if late:
        body = f'{_plural(len(late), "supplier bill")} past due, {_total(late)} owed.'
        sent += sum(_once(db, u, f'bill_late:{today.isoformat()}', 'urgent', 'Supplier bills are past due', body, '/#/billsdue')
                    for u in _people(db, AMOUNT_ROLES))
    if soon:
        body = f'{_plural(len(soon), "supplier bill")} due within {BILL_WARNING_DAYS} days, {_total(soon)}.'
        sent += sum(_once(db, u, f'bill_soon:{today.isoformat()}', 'needs_action', 'Supplier bills are due soon', body, '/#/billsdue')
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
    return sum(_once(db, u, f'bank_open:{today.isoformat()}', 'needs_action', 'Bank lines need matching', body, '/#/bankfeed')
               for u in _people(db, BOOKS_ROLES))


def budgets_passed(db: Session, today: dt.date) -> int:
    from .budget_models import BudgetBreach, WorkBudget
    from .db import Project
    sent = 0
    for breach in db.scalars(select(BudgetBreach).where(BudgetBreach.acknowledged_at.is_(None))):
        budget = db.get(WorkBudget, breach.budget_id)
        if budget is not None and budget.scope == 'project':   # the same rule as the Budget screen (budget_rules)
            project = db.get(Project, breach.project_id)
            name = project.name if project else 'A project'
            body = (f'{name}: known costs of {inr(breach.actual_paise)} (spent plus orders still to bill) are over the budget '
                    f'of {inr(breach.budget_paise)}.')
        else:
            body = f'Approved time of {inr(breach.actual_paise)} is over the {budget.scope if budget else ""} budget of {inr(breach.budget_paise)}.'.replace('the  budget', 'the budget')
        for u in _people(db, AMOUNT_ROLES):
            sent += _once(db, u, f'budget:{breach.id}', 'needs_action', 'A project budget has been passed', body,
                          f'/#/project/{breach.project_id}')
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
                          f'{entity.name}: {last} still needs its month-end check.', '/#/monthend')
    return sent


# ---------------------------------------------------------------- money (as it happens)

def payments_received(db: Session, today: dt.date) -> int:
    """A client payment was recorded against an invoice (posted to Books)."""
    since = now() - RECENT
    sent = 0
    for rec in db.scalars(select(SalesReceipt).where(SalesReceipt.journal_id.is_not(None), SalesReceipt.created_at >= since)):
        body = f'{inr(rec.amount_paise)} received.'
        for u in _people(db, AMOUNT_ROLES):
            sent += _once(db, u, f'receipt:{rec.id}', 'normal', 'A client payment was received', body, '/#/receipts')
    return sent


def books_reversals(db: Session, today: dt.date) -> int:
    """A posted Books entry was reversed. Books users are told, with the reason, so a wrong reversal is caught early."""
    since = now() - RECENT
    sent = 0
    for rev in db.scalars(select(FinanceReversal).where(FinanceReversal.created_at >= since)):
        body = f'Entry #{rev.original_journal_id} was reversed.'
        for u in _people(db, BOOKS_ROLES):
            sent += _once(db, u, f'reversal:{rev.id}', 'needs_action', 'A Books entry was reversed', body, '/#/ledger')
    return sent


# ---------------------------------------------------------------- system

def job_failures(db: Session, today: dt.date) -> int:
    since = now() - RECENT
    sent = 0
    for run in db.scalars(select(JobRun).where(JobRun.outcome == 'failed', JobRun.started_at >= since)):
        for u in _people(db, ('admin',)):
            sent += _once(db, u, f'job_fail:{run.id}', 'urgent', 'A scheduled job failed', f'{run.job}: {(run.detail or "")[:200]}', '/#/admintools')
    return sent


def weekly_snag_lists(db: Session, today: dt.date) -> int:
    """Monday morning, to the managers and the owner: each site's open snag list is ready to look at. It is never sent to a contractor."""
    if today.weekday() != 0:
        return 0
    from . import sitework_routes
    from .db import Project
    from .sitework_models import SiteSetting
    sent = 0
    for project in db.scalars(select(Project).outerjoin(SiteSetting, SiteSetting.project_id == Project.id).where(
            or_(SiteSetting.project_id.is_(None), SiteSetting.enabled.is_(True)), Project.deleted_at.is_(None))):
        snags = sitework_routes.site_snags(db, project.id)
        waiting, check = (sum(1 for s in snags if s['status'] in states) for states in (('Open', 'In progress'), ('Resolved',)))
        if not waiting and not check:
            continue
        late = sum(1 for s in snags if s['status'] in ('Open', 'In progress') and s['due_date'] and s['due_date'] < today.isoformat())
        body = f"{project.name}: {_plural(waiting, 'open snag')}, {late} overdue, {check} waiting for you to check. In Site work, Snags, open the snag list as a PDF."
        for user in _people(db, APPROVER_ROLES):
            sent += _once(db, user, f'snag-list:{project.id}:{today.isoformat()}', 'normal', 'The weekly snag list is ready', body, '/#/sitework')
    return sent


EVENING_HOUR = 18              # the reminder before a holiday
QUICK = (task_assigned, snag_steps, mentions, client_said, approvals, payments_received, books_reversals, job_failures, holidays_changed)
EVENING = (holiday_tomorrow,)
DAILY = (overdue_escalation, invoices_overdue, invoices_due_soon, bills_due, bank_lines_unmatched, budgets_passed, month_not_closed, weekly_snag_lists)


def send_all(db: Session, today: dt.date, local_hour: int) -> int:
    """One scheduler pass. Each check runs on its own, so one failure never stops the others. The caller commits."""
    import logging
    sent = 0
    for check in QUICK + (DAILY if local_hour >= DAILY_HOUR else ()) + (EVENING if local_hour >= EVENING_HOUR else ()):
        try:
            with db.begin_nested():
                sent += check(db, today)
        except Exception:
            logging.getLogger('studioos.scheduler').exception('StudioOS notice check failed: %s', check.__name__)
    return sent
