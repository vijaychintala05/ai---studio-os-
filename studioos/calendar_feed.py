"""A private calendar link for each person: their open StudioOS tasks with due dates, in Google Calendar (or Apple or Outlook).

How it works, in plain words: a person asks StudioOS for their calendar link and pastes it once into Google Calendar
("Other calendars", then "From URL"). Google then reads the link by itself every few hours and shows each open task that
has a due date as an all-day event on that day. It is one-way: StudioOS is the record, and a change made in Google Calendar
does not come back. No Google account setup, no keys and no paid service are needed.

Rules the link keeps:
- It shows only the person's own open tasks (an overdue one shows on today), on projects they may see (the same reader as the morning list, rhythm.py).
- Titles with amounts are hidden from people who may not see amounts (AMOUNT_ROLES in roles.py), like email notices.
- Each event carries only the task title and project name. No descriptions, no comments, no money.
- The link holds a long random secret. Only its fingerprint is stored, so the database cannot give the link back.
  Anyone who has the link can see those task titles, so a person can make a new link (the old one stops working at once)
  or switch it off. An inactive person's link stops working.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .access import assigned_to   # the one "whose task is it" rule
from . import notification_core as core
from .access import visible_project_ids
from .db import CalendarFeed, Project, Task, User, now
from .roles import AMOUNT_ROLES
from .work_rules_core import CLOSED_TASK_STATUSES

PATH = '/cal/'
PAST_DAYS = 60          # overdue tasks still show for two months
MAX_EVENTS = 500
_TOKEN = re.compile(r'[A-Za-z0-9_-]{30,80}')
_DATE = re.compile(r'(\d{4})-(\d{2})-(\d{2})')


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def status_for(db: Session, user: User) -> dict:
    row = db.get(CalendarFeed, user.id)
    return {'on': row is not None, 'made_at': row.created_at.isoformat() if row is not None else None}


def make_link(db: Session, user: User, base_url: str) -> dict:
    """Make a new private link for this person, replacing any old one. The full link is returned only now."""
    token = secrets.token_urlsafe(32)
    row = db.get(CalendarFeed, user.id)
    if row is None:
        db.add(CalendarFeed(user_id=user.id, token_hash=_hash(token), created_at=now()))
    else:
        row.token_hash, row.created_at, row.last_read_at = _hash(token), now(), None
    db.flush()
    return {'on': True, 'url': f'{base_url.rstrip("/")}{PATH}{token}.ics'}


def switch_off(db: Session, user: User) -> dict:
    row = db.get(CalendarFeed, user.id)
    if row is not None:
        db.delete(row)
        db.flush()
    return {'on': False, 'made_at': None}


def user_for_token(db: Session, token: str) -> User | None:
    if not _TOKEN.fullmatch(token or ''):
        return None
    row = db.scalar(select(CalendarFeed).where(CalendarFeed.token_hash == _hash(token)))
    if row is None:
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.active:
        return None
    row.last_read_at = now()
    return user


def _due(text: str | None) -> dt.date | None:
    m = _DATE.match((text or '').strip())
    if not m:
        return None
    try:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def person_tasks(db: Session, user: User, today: dt.date, everything: bool = False) -> list[dict]:
    """The person's own open tasks that have a due date, on projects they may see. Same assignment rule as the morning list.
    `everything` (todoist_sync.py) also gives undated and long-overdue tasks, with no limit, and hides money from every role."""
    allowed = visible_project_ids(db, user)
    query = (select(Task, Project.name).outerjoin(Project, Project.id == Task.project_id)
             .where(assigned_to(user), Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES),
                    or_(Task.project_id.is_(None), Project.deleted_at.is_(None)))
             .order_by(Task.id))
    out = []
    for task, project in db.execute(query).all():
        if task.project_id is not None and allowed is not None and task.project_id not in allowed:
            continue
        due = _due(task.due_date)
        if not everything and (due is None or due < today - dt.timedelta(days=PAST_DAYS)):
            continue
        from . import notice_details
        item = notice_details.describe(task, project, today)
        hide = everything or user.role not in AMOUNT_ROLES
        if hide and core.names_amount(item['title']):
            item['title'] = 'StudioOS task (open StudioOS for the name)'
        if hide and core.names_amount(item['project']):
            item['project'] = 'A project (open StudioOS for the name)'
        out.append({**item, 'due': due})
        if not everything and len(out) >= MAX_EVENTS:
            break
    return out


def _escape(text: str) -> str:
    return (text.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
            .replace('\r\n', '\\n').replace('\n', '\\n').replace('\r', '\\n'))


def _fold(line: str) -> str:
    """Lines longer than 75 bytes are folded, as the calendar format asks."""
    data = line.encode()
    if len(data) <= 75:
        return line
    parts, current = [], b''
    for ch in line:
        b = ch.encode()
        if len(current) + len(b) > (75 if not parts else 74):
            parts.append(current.decode())
            current = b''
        current += b
    parts.append(current.decode())
    return '\r\n '.join(parts)


def describe_event(item: dict, overdue: bool, base_url: str = '') -> str:
    """The event's notes: the same fixed 'Name: value' lines as the emails, so a person or an AI assistant reading the
    calendar can tell which task it is, where it stands and what to do."""
    lines = [f'{item["ref"]} in StudioOS', f'Project: {item["project"]}', f'Due: {item["due"].isoformat()}'
             + (f' ({item["due_note"]})' if item.get('due_note') else ''), f'Status: {item["status"]}']
    if item.get('priority'):
        lines.append(f'Priority: {item["priority"]}')
    if item.get('assignee'):
        lines.append(f'Assigned to: {item["assignee"]}')
    lines.append('What to do: ' + ('Finish it, or agree a new due date and change it in StudioOS.' if overdue
                                   else 'Finish it by the due date, or change the date in StudioOS.'))
    if base_url:
        lines.append(f'Open StudioOS: {base_url}/')
    return '\n'.join(lines)


def feed_text(db: Session, user: User, today: dt.date, at: dt.datetime | None = None, base_url: str = '') -> str:
    stamp = (at or now()).astimezone(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    from .time_rules import studio_zone   # the Studio time zone setting, not a fixed India zone
    zone = getattr(studio_zone(), 'key', 'Asia/Kolkata')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//StudioOS//Tasks//EN', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
             'X-WR-CALNAME:StudioOS tasks', f'X-WR-TIMEZONE:{zone}', 'REFRESH-INTERVAL;VALUE=DURATION:PT1H',
             'X-PUBLISHED-TTL:PT1H']
    for item in person_tasks(db, user, today):
        overdue = item['due'] < today
        day = today if overdue else item['due']   # an overdue task shows on today, so it is not lost in the past
        summary = ('Overdue: ' if overdue else '') + item['title']
        lines += ['BEGIN:VEVENT', f'UID:studioos-task-{item["id"]}@studioos', f'DTSTAMP:{stamp}',
                  f'DTSTART;VALUE=DATE:{day.strftime("%Y%m%d")}',
                  f'DTEND;VALUE=DATE:{(day + dt.timedelta(days=1)).strftime("%Y%m%d")}',
                  f'SUMMARY:{_escape(summary)}', f'DESCRIPTION:{_escape(describe_event(item, overdue, base_url))}',
                  'CATEGORIES:StudioOS,Task' + (',Overdue' if overdue else '')]
        if base_url:
            lines.append(f'URL:{base_url}/')
        lines += ['TRANSP:TRANSPARENT', 'END:VEVENT']
    lines.append('END:VCALENDAR')
    return '\r\n'.join(_fold(line) for line in lines) + '\r\n'
