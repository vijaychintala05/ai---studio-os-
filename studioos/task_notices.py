"""Task due-date notices: each morning, tell each person which of their own tasks are due today or overdue.

One notice per person per kind per day (so a person with five tasks gets one alert, not five). The lock-screen title is
fixed wording with no task names or numbers; the task names are in the body, which is read only inside the app after sign-in.
Due today is "needs action"; overdue is "urgent". Only tasks the person is assigned and may see are listed (rhythm.person_todos).
Nothing here changes a task.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import notifications, rhythm, rhythm_core
from .db import NotificationEvent, User

KINDS = {
    'overdue': ('urgent', 'You have overdue tasks', 'task_late'),
    'due_today': ('needs_action', 'You have tasks due today', 'task_today'),
}
SHOW = 5


def _body(items) -> str:
    names = [i['title'] for i in items[:SHOW]]
    more = len(items) - len(names)
    return '; '.join(names) + (f' and {more} more' if more > 0 else '')


def send_due_notices(db: Session, today: dt.date, local_hour: int) -> int:
    """Queue today's notices for everyone who needs one. Safe to call every scheduler pass. The caller commits and then
    calls web_push.deliver_due. Returns how many notices were queued."""
    if local_hour < rhythm_core.MORNING_HOUR:
        return 0
    queued = 0
    for user in db.scalars(select(User).where(User.active.is_(True)).order_by(User.id)):
        todos = rhythm.person_todos(db, user, today)
        for reason, (urgency, title, prefix) in KINDS.items():
            items = [t for t in todos if t['reason'] == reason]
            if not items:
                continue
            kind = f'{prefix}:{today.isoformat()}'
            if db.scalar(select(NotificationEvent.id).where(NotificationEvent.recipient_id == user.id,
                                                            NotificationEvent.kind == kind).limit(1)):
                continue
            notifications.send(db, [user.id], kind=kind, urgency=urgency, title=title, body=_body(items), link='/')
            queued += 1
    return queued
