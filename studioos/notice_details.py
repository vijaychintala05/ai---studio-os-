"""The facts behind a notice, in a fixed shape, so a person or an AI assistant reading their email or calendar can tell
exactly what is happening: which task, on which project, due when, in what state, and what StudioOS expects next.

Used by email_notices (plain text, card, JSON-LD and mail headers) and calendar_feed (each event's description).
Only facts the person may already see in StudioOS go in: their own tasks on projects they may see, and never an amount for
a role that may not see amounts (roles.AMOUNT_ROLES). A task whose name holds an amount is counted, not described.
"""
from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import notification_core as core
from .db import NotificationEvent, Project, Task, User
from .roles import AMOUNT_ROLES

MAX_ITEMS = 10

# notice kind prefix -> (plain name of the notice type, what StudioOS expects the person to do)
KINDS = {
    'task_late': ('overdue tasks', 'Finish these tasks, or agree new due dates and change them in StudioOS.'),
    'task_today': ('tasks due today', 'Finish these tasks today, or change their due dates in StudioOS.'),
    'task_new': ('new task given to you', 'Look at the task in StudioOS and start it.'),
    'snag_new': ('new snag given to you', 'Open Site work, Snags, fix it and add a photo of the finished fix.'),
    'snag_fixed': ('snag fixed and waiting for a check', 'Open Site work, Snags, and mark it checked or send it back.'),
    'snag_back': ('snag sent back', 'Open Site work, Snags, read the reason and fix it again.'),
    'team_late': ('overdue tasks in your team', 'Ask what is holding these tasks up, and agree new due dates where needed.'),
    'owner_late': ('tasks overdue by three days or more', 'Decide with the manager how each of these tasks gets finished.'),
    'att_in': ('time to check in', 'Open StudioOS on your phone and tap Check in.'),
    'att_late': ('people late or not checked in', 'Ask the people who are missing. Leave and days off are already left out.'),
    'att_wait': ('check-ins waiting for approval', 'Open People, Attendance in StudioOS and approve or refuse them.'),
    'checkin_no': ('check-in not accepted', 'Read the reason and check in again, or ask for an attendance fix under Leave.'),
    'announce': ('message from the studio', 'Read the message. If it asks for it, open StudioOS and tap Got it.'),
    'announce_again': ('reminder of a message from the studio', 'Open StudioOS, read the message and tap Got it if it asks for it.'),
    'holiday': ('holiday marked', 'Nothing to do.'),
    'holiday_eve': ('holiday tomorrow', 'Nothing to do.'),
    'holiday_off': ('holiday cancelled', 'Plan to work that day.'),
    'inv_late': ('client invoices past due',
                 'Follow up with each client for payment, then record what comes in under Books.'),
    'inv_soon': ('client invoices due soon', 'Remind these clients before the due date if needed.'),
    'bill_late': ('supplier bills past due',
                  'Pay these bills or agree new dates with the suppliers, then record the payments in Books.'),
    'bill_soon': ('supplier bills due soon', 'Plan these payments before their due dates.'),
    'receipt': ('payment received', 'Nothing to do. Check it is matched to its bank line in Books.'),
    'reversal': ('Books entry reversed', 'Check the reason, and that any corrected entry is right in Books.'),
    'approve_wait': ('drafts waiting for approval', 'Open the drafts in StudioOS and approve them or send them back.'),
    'approved': ('your draft was approved', 'Nothing to do.'),
    'bank_open': ('bank lines to match', 'Match these bank lines to their records in Books.'),
    'client_msg': ('message from a client', 'Read it on the project, under Files & Portal, and reply there.'),
    'client_ans': ('answer from a client', 'Open the project, Files & Portal, to see what the client said.'),
    'budget': ('project budget passed', 'Check the project costs and the budget in StudioOS.'),
    'month': ('month not closed', 'Run the month-end check in Books and close the month.'),
}
BOOKS = ('inv_late', 'inv_soon', 'bill_late', 'bill_soon', 'receipt', 'reversal', 'approve_wait')
REASONS = {'task_late': 'overdue', 'task_today': 'due_today'}


def kind_of(event: NotificationEvent) -> str:
    """The notice type without its date or ids, for example task_late. Only letters, digits and _ are kept."""
    head = (event.kind or '').split(':', 1)[0]
    return re.sub(r'[^a-z0-9_]', '', head.lower())[:40] or 'notice'


def kind_name(event: NotificationEvent) -> str:
    return KINDS.get(kind_of(event), ('notice', ''))[0]


def action_for(event: NotificationEvent) -> str:
    return KINDS.get(kind_of(event), ('', 'Open StudioOS to see it.'))[1]


def _date(text: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat((text or '').strip()[:10])
    except ValueError:
        return None


def describe(task: Task, project: str, today: dt.date) -> dict:
    """One task's facts. due_note says how late or near it is, in plain words."""
    due = _date(task.due_date)
    note = ''
    if due:
        days = (today - due).days
        note = (f'{days} day{"s" if days != 1 else ""} late' if days > 0 else 'due today' if days == 0
                else f'due in {-days} day{"s" if days != -1 else ""}')
    return {'type': 'task', 'ref': f'Task #{task.id}', 'id': task.id, 'title': (task.title or '').strip() or 'Task',
            'project': project or 'Personal', 'project_id': task.project_id, 'due': due.isoformat() if due else '',
            'due_note': note, 'status': (task.status or 'open').replace('_', ' '),
            'priority': (task.priority or '').strip(), 'assignee': (task.assignee or '').strip()}


def _may_read(user: User, item: dict) -> bool:
    if user.role in AMOUNT_ROLES:
        return True
    return not any(core.names_amount(item[k]) for k in ('title', 'project'))


def _task_ids(db: Session, event: NotificationEvent, user: User) -> list[int]:
    kind = kind_of(event)
    parts = (event.kind or '').split(':')
    if kind == 'task_new' and len(parts) >= 2 and parts[1].isdigit():
        return [int(parts[1])]
    if kind in REASONS and len(parts) >= 2:
        day = _date(parts[1])
        if day is None:
            return []
        from . import rhythm
        return [t['task_id'] for t in rhythm.person_todos(db, user, day)
                if t.get('reason') == REASONS[kind] and t.get('task_id')]
    return []


def task_items(db: Session, event: NotificationEvent, user: User, today: dt.date) -> tuple[list[dict], int]:
    """(tasks this person may read, how many more there are: hidden for an amount or past MAX_ITEMS).
    Empty when the notice is not about tasks, or its tasks were closed or removed since."""
    ids = _task_ids(db, event, user)
    if not ids:
        return [], 0
    rows = db.execute(select(Task, Project.name).outerjoin(Project, Project.id == Task.project_id)
                      .where(Task.id.in_(ids), Task.deleted_at.is_(None))).all()
    by_id = {t.id: describe(t, p, today) for t, p in rows}
    items = [by_id[i] for i in ids if i in by_id]
    shown = [i for i in items if _may_read(user, i)]
    return shown[:MAX_ITEMS], len(items) - len(shown[:MAX_ITEMS])


def notice_items(db: Session, event: NotificationEvent, user: User, today: dt.date) -> tuple[list[dict], int]:
    """(records this person may read, how many more there are). Tasks for task notices, Books records (invoices, bills,
    payments, reversals, drafts) for Books notices, and nothing for any other notice."""
    kind = kind_of(event)
    if kind in BOOKS:
        from . import books_details
        found = books_details.records(db, kind, (event.kind or '').split(':'), user, today)
        return found[:MAX_ITEMS], max(0, len(found) - MAX_ITEMS)
    return task_items(db, event, user, today)


def meta_line(item: dict) -> str:
    """Short line under a task's name: project, due, status, reference."""
    if item.get('type') not in (None, 'task'):
        from . import books_details
        return books_details.meta_line(item)
    bits = [item['project']]
    if item['due']:
        bits.append(f'Due {item["due"]}' + (f' ({item["due_note"]})' if item['due_note'] else ''))
    bits.append(item['status'].capitalize())
    if item['priority']:
        bits.append(f'{item["priority"].capitalize()} priority')
    bits.append(item['ref'])
    return ' · '.join(bits)


def text_lines(item: dict) -> list[str]:
    """The same facts as fixed 'Name: value' lines, easy for a person or a program to read."""
    if item.get('type') not in (None, 'task'):
        from . import books_details
        return books_details.text_lines(item)
    lines = [f'{item["ref"]}: {item["title"]}', f'  Project: {item["project"]}']
    if item['due']:
        lines.append(f'  Due: {item["due"]}' + (f' ({item["due_note"]})' if item['due_note'] else ''))
    lines.append(f'  Status: {item["status"]}')
    if item['priority']:
        lines.append(f'  Priority: {item["priority"]}')
    if item['assignee']:
        lines.append(f'  Assigned to: {item["assignee"]}')
    return lines
