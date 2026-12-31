"""Send each person's open StudioOS tasks to their own Todoist.

How it works, in plain words:
  1. A signed-in person pastes their own Todoist API token once (the bell, "Email, calendar and quiet hours").
  2. Every few minutes the scheduler adds new tasks to their Todoist, updates changed ones, ticks off finished ones and
     removes ones that are deleted or no longer theirs. One-way: StudioOS is the record, and a change made in Todoist
     does not come back.

Rules this keeps:
- Only the person's own tasks, on projects they may see (the same reader as the calendar link, calendar_feed.py).
- Only the task title, project name, due date and a link go to Todoist. Titles that name money are hidden from everyone's
  Todoist, and phone numbers are blanked, because Todoist is an outside service.
- The token is stored encrypted with the key file (secret_box.py) and is never shown again or logged. No key file: off.
- `synced` remembers which Todoist task belongs to which StudioOS task, so a task is never added twice.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import calendar_feed, secret_box
from .db import Task, TodoistConnection, User, add_audit, now
from .email_notices import app_url
from .privacy_mask import PHONE
from .work_rules_core import CLOSED_TASK_STATUSES

log = logging.getLogger('studioos.todoist')

API = 'https://api.todoist.com/api/v1'
PER_PASS = 100   # changes sent for one person in one pass; the rest follow on the next pass


class TodoistError(RuntimeError):
    """Todoist refused or could not be reached. The message never holds a token."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def configured() -> bool:
    return secret_box.configured()


def _http(method: str, url: str, token: str, **kwargs) -> dict:
    """The one place that talks to Todoist (tests replace it)."""
    try:
        r = httpx.request(method, url, headers={'Authorization': f'Bearer {token}'}, timeout=15, **kwargs)
    except httpx.HTTPError:
        raise TodoistError('Todoist could not be reached.') from None
    if r.status_code >= 400:
        raise TodoistError('Todoist refused the request.', r.status_code)
    try:
        body = r.json() if r.content else {}
    except ValueError:
        body = {}
    return body if isinstance(body, dict) else {}


def status_for(db: Session, user: User) -> dict:
    row = db.get(TodoistConnection, user.id)
    return {'available': configured(), 'connected': bool(row and row.token_enc), 'problem': row.problem if row else ''}


def connect(db: Session, user: User, token: str) -> None:
    token = (token or '').strip()
    if not configured():
        raise ValueError('Todoist is not set up on this StudioOS.')
    if not 20 <= len(token) <= 200 or not token.isascii() or not token.isalnum():
        raise ValueError('That does not look like a Todoist API token. Copy it again from Todoist.')
    try:
        _http('GET', f'{API}/projects', token, params={'limit': 1})
    except TodoistError as e:
        if e.status in (401, 403):
            raise ValueError('Todoist did not accept that token. Copy it again from Todoist.') from None
        raise ValueError('Todoist could not be reached. Try again in a few minutes.') from None
    row = db.get(TodoistConnection, user.id)
    if row is None:
        row = TodoistConnection(user_id=user.id, synced={}, created_at=now())
        db.add(row)
    row.token_enc, row.problem = secret_box.seal(token), ''
    add_audit(db, 'todoist_connected', 'user', user.id, f'{user.username} connected Todoist', actor=user.username)


def disconnect(db: Session, user: User) -> None:
    """Forget the token. Tasks already in Todoist stay there. The list of what was sent is kept, so connecting again
    does not add everything a second time."""
    row = db.get(TodoistConnection, user.id)
    if row is None or not row.token_enc:
        return
    row.token_enc, row.problem = '', ''
    add_audit(db, 'todoist_disconnected', 'user', user.id, f'{user.username} disconnected Todoist', actor=user.username)


def _payload(item: dict) -> dict:
    link = f'\nOpen StudioOS: {app_url()}/#/task/{item["id"]}' if app_url() else ''
    out = {'content': PHONE.sub('[phone]', item['title'])[:400],
           'description': f'{item["ref"]} in StudioOS\nProject: {PHONE.sub("[phone]", item["project"])}{link}'}
    if item['due']:
        out['due_date'] = item['due'].isoformat()
    return out


def _mark(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def sync_person(db: Session, user: User, row: TodoistConnection, today: dt.date) -> int:
    """Make this person's Todoist match their tasks. Only differences are sent. Saves after each one, so a failure part
    way through never adds a task twice. Returns how many."""
    wanted = {str(i['id']): _payload(i) for i in calendar_feed.person_tasks(db, user, today, everything=True)}
    have = dict(row.synced or {})
    token = secret_box.open_sealed(row.token_enc)
    changed = 0

    def saved() -> None:
        nonlocal changed
        changed += 1
        row.synced = dict(have)
        db.commit()

    def send(method: str, path: str, **kwargs) -> dict | None:
        """None when Todoist no longer has that task (the person deleted it there)."""
        try:
            return _http(method, API + path, token, **kwargs)
        except TodoistError as e:
            if e.status == 404:
                return None
            raise

    def one(key: str, payload: dict) -> None:
        entry, mark = have.get(key), _mark(payload)
        if entry and entry['mark'] == mark and not entry.get('done'):
            return
        if entry:
            if entry.get('done'):
                send('POST', f'/tasks/{entry["id"]}/reopen')
            body = payload if 'due_date' in payload else {**payload, 'due_string': 'no date'}
            if send('POST', f'/tasks/{entry["id"]}', json=body) is not None:
                have[key] = {'id': entry['id'], 'mark': mark}
                return saved()
        have[key] = {'id': str(_http('POST', f'{API}/tasks', token, json=payload)['id']), 'mark': mark}
        saved()

    def gone(key: str) -> None:
        entry = have[key]
        task = db.get(Task, int(key))
        if task is not None and task.deleted_at is None and task.status in CLOSED_TASK_STATUSES:
            if entry.get('done'):
                return
            if send('POST', f'/tasks/{entry["id"]}/close') is None:
                del have[key]
            else:
                have[key] = {**entry, 'done': True}
        else:
            send('DELETE', f'/tasks/{entry["id"]}')
            del have[key]
        saved()

    steps = [(one, k, (p,)) for k, p in wanted.items()] + [(gone, k, ()) for k in list(have) if k not in wanted]
    for step, key, args in steps:
        if changed >= PER_PASS:
            break
        try:
            step(key, *args)
        except TodoistError as e:
            if e.status != 400:   # a bad single task is skipped; anything else waits for the next pass
                raise
            log.warning('Todoist would not take task %s of user %s', key, user.id)
    return changed


def sync_due(db: Session, today: dt.date | None = None) -> int:
    """Called by the scheduler every pass. One person's trouble never stops the others."""
    if not configured():
        return 0
    if today is None:
        from .time_rules import studio_zone
        today = now().astimezone(studio_zone()).date()
    total = 0
    for user_id in db.scalars(select(TodoistConnection.user_id).where(TodoistConnection.token_enc != '',
                                                                      TodoistConnection.problem == '')).all():
        row, user = db.get(TodoistConnection, user_id), db.get(User, user_id)
        if user is None or not user.active:
            continue
        try:
            total += sync_person(db, user, row, today)
        except TodoistError as e:
            if e.status in (401, 403):
                row.problem = 'Todoist stopped accepting your token. Connect Todoist again.'
            log.warning('StudioOS could not update the Todoist of user %s (%s)', user_id, e.status)
        except Exception:
            db.rollback()
            log.warning('StudioOS could not update the Todoist of user %s', user_id, exc_info=True)
        db.commit()
    return total
