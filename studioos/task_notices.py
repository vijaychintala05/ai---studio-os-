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
            notifications.send(db, [user.id], kind=kind, urgency=urgency, title=title, body=_body(items), link='/')
            queued += 1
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
                link='/',push_ready=False))
    return queued
