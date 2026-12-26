"""Task due-date notices: each morning, tell each person which of their own tasks are due today or overdue. The reminders
people set on a task go out here too, each at its own time.

One notice per person per kind per day (so a person with five tasks gets one alert, not five). The lock-screen title is
fixed wording with no task names or numbers; the task names are in the body, which is read only inside the app after sign-in.
Due today is "needs action"; overdue is "urgent". Only tasks the person is assigned and may see are listed (rhythm.person_todos).
Nothing here changes a task.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import notifications, reminder_core, rhythm, rhythm_core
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
    queued = workflow_notices(db,today)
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
            notifications.send(db, [user.id], kind=kind, urgency=urgency, title=title, body=_body(items), link='/#/tasks')
            queued += 1
    return queued


REMINDER_CATCH_UP = dt.timedelta(days=2)      # a reminder missed while StudioOS was off is still sent; an older one is not


def send_task_reminders(db: Session, local_now: dt.datetime) -> int:
    """Queue the reminders people set on their tasks, each once, at its own time in studio time. It goes to the person doing
    the task, or to the person who made it while nobody is assigned. Finished and deleted tasks stay quiet. The caller commits."""
    from sqlalchemy import String, cast
    from .access import task_visible, visible_project_ids, person_keys
    from .db import Project, Task

    clock = local_now.replace(tzinfo=None)
    due = []
    for task in db.scalars(select(Task).outerjoin(Project, Project.id == Task.project_id).where(
            Task.deleted_at.is_(None), Project.deleted_at.is_(None), Task.status.notin_(rhythm_core.CLOSED),
            Task.reminders.is_not(None), cast(Task.reminders, String).notin_(('[]', 'null'))).order_by(Task.id)):
        for item in task.reminders or []:
            entry = item if isinstance(item, dict) else {'when': item}
            at = reminder_core.fire_at(entry.get('when'), task.due_date)
            if at and at <= clock < at + REMINDER_CATCH_UP:
                due.append((task, at, str(entry.get('note') or '').strip()))
    if not due:
        return 0
    people = db.scalars(select(User).where(User.active.is_(True)).order_by(User.id)).all()
    allowed = {u.id: visible_project_ids(db, u) for u in people}
    queued = 0
    for task, at, note in due:
        owner = (task.assignee or '').strip().lower()
        for user in people:
            theirs = owner in person_keys(user) if owner else user.id == task.created_by_id
            if not theirs or not task_visible(user, allowed[user.id], task):
                continue
            kind = f'task_reminder:{task.id}:{at:%y%m%d%H%M}'
            if db.scalar(select(NotificationEvent.id).where(NotificationEvent.recipient_id == user.id,
                                                            NotificationEvent.kind == kind).limit(1)):
                continue
            day = f' It is due on {rhythm_core.day_text(task.due_date)}.' if task.due_date else ''
            queued += len(notifications.send(db, [user.id], kind=kind, urgency='needs_action', title='You have a task reminder',
                                             body=f'{task.title}.{day}' + (f' Note: {note}' if note else ''), link=f'/#/task/{task.id}'))
    return queued


def workflow_notices(db,today):
    """An internal alert once per task, step entry and recipient at each threshold."""
    from .access import assigned_to,visible_project_ids
    from .db import Project,Task
    from .project_rules import clock_for
    from .work_models import WorkTransitionLog
    from .roles import APPROVER_ROLES,WORK_ROLES
    from sqlalchemy import func
    tasks=db.scalars(select(Task).join(Project,Project.id==Task.project_id).where(
        Project.deleted_at.is_(None),Task.workflow_id.is_not(None),Task.deleted_at.is_(None),
        Task.status.notin_(rhythm_core.CLOSED),Task.task_type.notin_(['warranty','service_case']))).all()
    if not tasks:
        return 0
    age=clock_for(db,tasks,today)
    ids={t.id for t in tasks}
    latest=select(func.max(WorkTransitionLog.id)).where(WorkTransitionLog.target=='task',
             WorkTransitionLog.target_id.in_(ids)).group_by(WorkTransitionLog.target_id)
    entered={v.target_id:v for v in db.scalars(select(WorkTransitionLog).where(WorkTransitionLog.id.in_(latest)))}
    queued=0
    for user in db.scalars(select(User).where(User.active.is_(True),User.role.in_(WORK_ROLES))):
        allowed=visible_project_ids(db,user)
        mine=set(db.scalars(select(Task.id).where(assigned_to(user),Task.id.in_(ids))))
        for task in tasks:
            if allowed is not None and task.project_id not in allowed:
                continue
            step=entered.get(task.id)
            days=age(step.created_at if step else task.created_at)
            if days>=5 and user.role in APPROVER_ROLES:
                threshold,title=5,'Workflow needs manager review'
            elif days>=2 and task.id in mine:
                threshold,title=2,'Workflow step awaiting action'
            else:
                continue
            kind=f'flow:{task.id}:{step.id if step else 0}:{threshold}'
            if db.scalar(select(NotificationEvent.id).where(NotificationEvent.recipient_id==user.id,
                                                            NotificationEvent.kind==kind).limit(1)):
                continue
            queued+=len(notifications.send(db,[user.id],kind=kind,urgency='normal',title=title,
                body=f'Check task #{task.id} in Projects. It has been at this step for {days:g} working days.',
                link=f'/#/task/{task.id}',push_ready=False))
    return queued
