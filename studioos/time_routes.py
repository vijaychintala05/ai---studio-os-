"""v0.18 time, calendar, rates, timer and workload APIs. Reads follow the plan: a site engineer sees only their own time
and never a rate or a cost. Every change is a draft ticket for a person to approve; the workload check only warns."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import time_rules_core as core
from .access import can_access_project, can_access_task, task_visible, visible_project_ids
from .db import ApprovalTicket, Task, User
from .deps import get_db
from .person_names import person_names
from .roles import TIME_LOG_ROLES
from .security import current_user, permit
from .time_models import CostRate, TaskEstimate, TimeEntry, TimeEntryLog, TimerRun, WorkHoliday, WorkLeave
from .work_mgmt_models import LeaveRequest
from .time_rules import (MANAGE_ROLES, RATE_ROLES, SETTINGS, TIME_TYPES, studio_zone, holiday_dates, leave_dates,
                         setting, studio_now, studio_today, week_off)
from .work_models import TaskStructure
from .work_rules_core import CLOSED_TASK_STATUSES

router = APIRouter(prefix='/api/time', tags=['Time and workload'])


class Proposal(BaseModel):
    kind: str
    data: dict
    request_key: str | None = Field(default=None, max_length=120)


def _entry_out(e, show_money):
    out = {'id': e.id, 'user_id': e.user_id, 'task_id': e.task_id, 'activity': e.activity, 'work_date': e.work_date,
           'minutes': e.minutes, 'note': e.note, 'source': e.source, 'status': e.status, 'decision_reason': e.decision_reason}
    if show_money:
        out['rate_paise_per_hour'], out['cost_paise'] = e.rate_paise_per_hour, e.cost_paise
    return out


@router.get('/entries')
def entries(status: str | None = None, user_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(TimeEntry).order_by(TimeEntry.work_date.desc(), TimeEntry.id.desc()).limit(500)
    if user.role not in MANAGE_ROLES:
        q = q.where(TimeEntry.user_id == user.id)
    elif user_id:
        q = q.where(TimeEntry.user_id == user_id)
    if status:
        q = q.where(TimeEntry.status == status)
    names = person_names(db)
    # M21: a reviewer needs to know whose time it is; only staff who see other people's entries see more than their own name.
    return [{**_entry_out(e, user.role in RATE_ROLES), 'person_name': names.get(e.user_id, '')} for e in db.scalars(q)]


@router.get('/settings')
def settings(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {**{k: setting(db, k) for k in SETTINGS}, 'work_week_off': sorted(week_off(db)), 'today': studio_today().isoformat(),
            'can_log_time': user.role in TIME_LOG_ROLES}


@router.get('/calendar')
def calendar(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(WorkLeave).where(WorkLeave.retired_at.is_(None)).order_by(WorkLeave.start_date)
    if user.role not in MANAGE_ROLES:
        q = q.where(WorkLeave.user_id == user.id)
    holidays = db.scalars(select(WorkHoliday).where(WorkHoliday.retired_at.is_(None)).order_by(WorkHoliday.holiday_date))
    requests = select(LeaveRequest).where(LeaveRequest.status == 'approved').order_by(LeaveRequest.from_date)
    if user.role not in MANAGE_ROLES:
        requests = requests.where(LeaveRequest.user_id == user.id)
    leave = [{'id': l.id, 'user_id': l.user_id, 'start_date': l.start_date, 'end_date': l.end_date, 'kind': l.kind,
              'source': 'work_leave'} for l in db.scalars(q)]
    leave += [{'id': l.id, 'user_id': l.user_id, 'start_date': l.from_date, 'end_date': l.to_date, 'kind': l.kind,
               'source': 'leave_requests', 'half_day': l.half_day} for l in db.scalars(requests)]
    return {'holidays': [{'id': h.id, 'date': h.holiday_date, 'name': h.name} for h in holidays],
            'leave': sorted(leave, key=lambda l: (l['start_date'], l['id']))}


@router.get('/rates')
def rates(user: User = Depends(permit(*RATE_ROLES)), db: Session = Depends(get_db)):
    return [{'id': r.id, 'user_id': r.user_id, 'rate_paise_per_hour': r.rate_paise_per_hour, 'effective_from': r.effective_from}
            for r in db.scalars(select(CostRate).order_by(CostRate.user_id, CostRate.effective_from))]


@router.get('/workload')
def workload(assignee: str, due_date: str, start_date: str = '', estimate_minutes: int = 0, task_id: int = 0,
             user: User = Depends(permit('admin', 'manager', 'architect')), db: Session = Depends(get_db)):
    """Shown before an assignment is saved. It warns about load and leave; it never blocks."""
    person = db.scalar(select(User).where((User.display_name == assignee) | (User.username == assignee)))
    allowed = visible_project_ids(db, user)
    if task_id:
        task = db.get(Task, task_id)
        if not task or task.deleted_at or not can_access_task(db, user, task):
            raise HTTPException(404, 'Task not found')
    query = (select(Task, TaskEstimate.minutes, TaskStructure.start_date)
                      .outerjoin(TaskEstimate, TaskEstimate.task_id == Task.id)
                      .outerjoin(TaskStructure, TaskStructure.task_id == Task.id)
                      .where(Task.assignee == assignee, Task.deleted_at.is_(None),
                             Task.status.notin_(CLOSED_TASK_STATUSES)))
    rows = [r for r in db.execute(query).all() if task_visible(user, allowed, r[0])]
    can_see_leave = person and (person.id == user.id or user.role in MANAGE_ROLES)
    # The task's own start date and estimate come first, the same figures the task panel shows; the older copies only fill
    # in for rows saved before the two were kept in step.
    tasks = [{'id': t.id, 'minutes': t.estimated_minutes or m or 0, 'start': t.start_date or s or '', 'due': t.due_date} for t, m, s in rows]
    if person is not None:   # the person's own working day from People, the same one their productive hours use
        from .people_rules import current_job, daily_minutes_of
        capacity = daily_minutes_of(db, current_job(db, person))
    else:
        capacity = setting(db, 'work_daily_capacity_minutes')
    try:
        result = core.workload_check(
            tasks=tasks, new_task={'id': task_id or None, 'minutes': estimate_minutes, 'start': start_date, 'due': due_date},
            capacity=capacity, off_weekdays=week_off(db), holidays=holiday_dates(db, person.id if person else None),
            leave_days=leave_dates(db, person.id) if can_see_leave else set(), today=studio_today())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {**result, 'person_known': bool(person)}


@router.post('/propose')
def propose(v: Proposal, user: User = Depends(permit('admin', 'manager', 'architect', 'site_engineer', 'accounts')),
            db: Session = Depends(get_db)):
    """Draft a ticket for one time or calendar change. A person approves it before anything is written."""
    if v.kind not in TIME_TYPES:
        raise HTTPException(400, 'Unknown kind of time change')
    from .main import _manual_draft, _maybe_direct_save
    from .tickets import TIME_DECISION_TYPES, TIME_OWN_TYPES
    request_key = v.request_key if v.kind == 'time_log' else None
    if v.kind == 'time_submit' and type(v.data.get('entry_id')) is int:
        entry_id = v.data['entry_id']
        revision = db.scalar(select(TimeEntryLog.id).where(
            TimeEntryLog.entry_id == entry_id,
            TimeEntryLog.action.in_(('edited', 'sent_back')),
        ).order_by(TimeEntryLog.id.desc()).limit(1))
        request_key = f'{entry_id}:{revision or 0}'
    try:
        drafted = _manual_draft(db, user, v.kind, v.data, request_key=request_key)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # F15: your own time, and a manager's decision on it, save in one step; the time rules still decide who may.
    direct = v.kind in TIME_OWN_TYPES or v.kind in TIME_DECISION_TYPES
    result = _maybe_direct_save(db, user, v.kind, drafted, direct_save=direct, note='Saved in one step')
    if request_key and not result.get('direct_saved'):
        ticket = db.get(ApprovalTicket, drafted['ticket_id'], populate_existing=True)
        if ticket and ticket.status == 'committed':
            return {**result, 'state': 'committed', 'direct_saved': True}
    return result


class SettingChange(BaseModel):
    key: str
    value: int | list[int]


class SettingsProposal(BaseModel):
    changes: list[SettingChange]


@router.post('/propose-settings')
def propose_settings(v: SettingsProposal, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    """Draft one change request for several working-time settings, so a whole form needs one approval, not one each.
    Every change is checked by the same rule as a single one (time_setting); nothing is written until a person approves."""
    import json
    import uuid
    from .db import ChatMessage, ChatSession
    from .tickets import add_proposal, validate_item
    changes = [c for c in v.changes]
    if not 1 <= len(changes) <= 10 or len({c.key for c in changes}) != len(changes):
        raise HTTPException(400, 'Give each setting to change once.')
    session = ChatSession(id=str(uuid.uuid4()), user_id=user.id, pending=None)
    db.add(session); db.flush()
    source = ChatMessage(session_id=session.id, user_id=user.id, speaker='user',
                         content='Working time settings form\n' + json.dumps([c.model_dump() for c in changes], sort_keys=True))
    db.add(source); db.flush()
    try:
        ticket = None
        for c in changes:
            ticket, item = add_proposal(db, session, 'time_setting', {'key': c.key, 'value': c.value}, source.id, provider='form')
            validate_item(db, item)
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    return {'ticket_id': ticket.id, 'state': 'pending', 'changed': False, 'items': len(changes)}


class TimerStart(BaseModel):
    task_id: int | None = None
    activity: str = ''


def _running(db, user):
    return db.scalar(select(TimerRun).where(TimerRun.user_id == user.id, TimerRun.stopped_at.is_(None), TimerRun.discarded.is_(False)))


def _naive_utc(value):
    return value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value


@router.get('/timer')
def timer(user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = _running(db, user)
    if not t:
        return {'running': False}
    return {'running': True, 'task_id': t.task_id, 'activity': t.activity, 'started_at': t.started_at.isoformat()}


@router.post('/timer/start')
def timer_start(v: TimerStart, user: User = Depends(permit(*TIME_LOG_ROLES)),
                db: Session = Depends(get_db)):
    if _running(db, user):
        raise HTTPException(400, 'A timer is already running; stop or discard it first')
    if bool(v.task_id) == bool(v.activity.strip()):
        raise HTTPException(400, 'Start the timer on one task or one named general activity')
    if v.task_id:
        t = db.get(Task, v.task_id)
        if not t or t.deleted_at or not can_access_task(db, user, t):
            raise HTTPException(404, 'Task not found')
    db.add(TimerRun(user_id=user.id, task_id=v.task_id, activity=v.activity.strip()))
    db.commit()
    return {'running': True}


@router.post('/timer/discard')
def timer_discard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = _running(db, user)
    if not t:
        raise HTTPException(400, 'No timer is running')
    t.discarded = True
    db.commit()
    return {'running': False}


@router.post('/timer/stop')
def timer_stop(user: User = Depends(permit('admin', 'manager', 'architect', 'site_engineer')), db: Session = Depends(get_db)):
    """Stopping adds the measured time to the person's own My time, exactly as Add time does: they send it with the rest of
    the day and a manager approves it there. It used to make a separate change request that only the owner could approve."""
    t = _running(db, user)
    if not t:
        raise HTTPException(400, 'No timer is running')
    started_utc = _naive_utc(t.started_at)
    minutes = max(1, round((dt.datetime.utcnow() - started_utc).total_seconds() / 60))
    work_date = started_utc.replace(tzinfo=dt.timezone.utc).astimezone(studio_zone()).date().isoformat()
    data = {'work_date': work_date, 'minutes': minutes, 'source': 'timer'}
    data.update({'task_id': t.task_id} if t.task_id else {'activity': t.activity})
    from .main import _manual_draft, _maybe_direct_save
    try:
        draft = _maybe_direct_save(db, user, 'time_log', _manual_draft(db, user, 'time_log', data), direct_save=True, note='Saved in one step')
    except ValueError as e:
        # The timer keeps running, so say how to get out: a timer left on overnight can never be saved as it is.
        raise HTTPException(400, f'{str(e).rstrip(".")}. Discard the timer under My time, then add the time by hand.')
    t = _running(db, user)
    t.stopped_at = dt.datetime.now(dt.timezone.utc)
    db.commit()
    return {**draft, 'minutes': minutes}
