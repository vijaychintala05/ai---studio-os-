"""People tab: the directory, one person's record, the work calendar, and (phases 2 and 3) leave, attendance and requests. Reads follow the design doc:
only managers and admins see the directory; a person's job history, workload and leave are for managers and the person;
what someone costs is for the roles that see rates; a salary and its history are the owner's alone. Every change is a
draft ticket for a person to approve (POST /propose)."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .access import assigned_to, sees_all_projects, visible_project_ids   # the one "whose task is it" rule
from . import people_core as core
from . import people_leave as leave
from . import people_rules as rules
from .db import Project, ProjectMember, Task, User
from .deps import get_db
from .roles import (ADMIN_ONLY, MANAGE_ROLES, PEOPLE_DIRECTORY_ROLES, PEOPLE_EDIT_ROLES, PEOPLE_INSIGHT_ROLES, RATE_ROLES,
                    STAFF_WRITE_ROLES)
from .security import current_user, permit
from .time_models import StaffSalary, TimeEntry
from .time_rules import leave_dates, salary_of, setting, studio_today
from .time_rules_core import COUNTED_STATUSES
from .work_rules_core import CLOSED_TASK_STATUSES

router = APIRouter(prefix='/api/people', tags=['People'])


class Proposal(BaseModel):
    kind: str
    data: dict


def _name(u):
    return u.display_name or u.username


def _row(u, job, profile, names, viewer):
    out = {'id': u.id, 'name': _name(u), 'display_name': u.display_name or '', 'username': u.username, 'role': u.role, 'active': u.active,
           'email': u.email or '', 'phone': u.phone or '', 'joining_date': u.joining_date or '',
           'last_working_day': profile.get('last_working_day') or '' if viewer.role in PEOPLE_INSIGHT_ROLES else '',
           'designation': job['designation'], 'department': job['department'], 'manager_id': job['manager_id'],
           'manager_name': names.get(job['manager_id'], ''), 'work_state': job['work_state'],
           'work_state_name': core.INDIA_STATES.get(job['work_state'] or '', ''), 'work_location': job['work_location'],
           'status': profile['status'], 'status_label': core.STATUSES[profile['status']],
           'employee_code': profile['employee_code'] or '', 'employment_type': profile['employment_type'] or '',
           'employment_type_label': core.EMPLOYMENT_TYPES.get(profile['employment_type'] or '', '')}
    if viewer.role not in PEOPLE_DIRECTORY_ROLES:
        out.update(manager_id=None, manager_name='')
    if viewer.role in ADMIN_ONLY:
        # Owner decision: leaving the firm does not switch off a login in phase 1, so the owner is told.
        out['login_still_on'] = profile['status'] == 'exited' and bool(u.active)
    return out


def _directory(db, viewer, include_work=False):
    jobs, profs = rules.jobs_in_force(db), rules.profiles(db)
    users = list(db.scalars(select(User).order_by(User.display_name, User.username)))
    names = {u.id: _name(u) for u in users}
    rows = []
    for person in users:
        job = jobs[person.id]
        profile = profs.get(person.id) or {'status': 'active', 'employee_code': None, 'employment_type': None}
        row = _row(person, job, profile, names, viewer)
        if include_work and viewer.role in PEOPLE_INSIGHT_ROLES and row['status'] != 'exited':
            row['work'] = _month_figures(db, person, job, viewer)
        if row['status'] == 'exited' and viewer.role in PEOPLE_INSIGHT_ROLES:
            row['open_tasks_left'] = open_tasks_of(db, person)        # work nobody is doing any more
        rows.append(row)
    return rows


@router.get('')
def directory(user: User = Depends(current_user), db: Session = Depends(get_db), include_work: bool = False):
    if user.role not in PEOPLE_DIRECTORY_ROLES:
        own = _row(user, rules.current_job(db, user), rules.profile_of(db, user.id), {}, user)
        return {'people': [own], 'teams': [], 'can_edit': False, 'is_owner': False}
    rows = _directory(db, user, include_work)
    return {'people': rows, 'teams': rules.teams(db), 'can_edit': user.role in PEOPLE_EDIT_ROLES,
            'is_owner': user.role in ADMIN_ONLY}


def open_tasks_of(db, person) -> int:
    return int(db.scalar(select(func.count()).select_from(Task).where(
        assigned_to(person), Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES))) or 0)


def _month_figures(db, person, job, viewer):
    """Open tasks, hours logged this month against the hours they can work this month, and leave days this year."""
    today = studio_today()
    first = today.replace(day=1)
    last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    on_leave = leave_dates(db, person.id)
    month_leave = {d for d in on_leave if first.isoformat() <= d <= last.isoformat()}
    days = sum(leave.day_weights(db, first, last, job['work_state'], person.id).values()) / 2
    works = rules.own_days(db, person.id)
    from .time_rules import week_off
    off = week_off(db)
    def expected(day):
        return day.weekday() not in off if works(day) is None else works(day)
    leave_work_days = sum(1 for d in month_leave if expected(dt.date.fromisoformat(d)))
    capacity = round(max(0.0, days - leave_work_days) * rules.daily_minutes_of(db, job))
    time_query = select(func.coalesce(func.sum(TimeEntry.minutes), 0)).where(
        TimeEntry.user_id == person.id, TimeEntry.work_date >= first.isoformat(), TimeEntry.work_date <= last.isoformat(),
        TimeEntry.status.in_(COUNTED_STATUSES))
    tasks = select(func.count()).select_from(Task).where(
        assigned_to(person), Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES))
    allowed = visible_project_ids(db, viewer)
    if allowed is not None:
        scope = Task.project_id.is_(None) | Task.project_id.in_(allowed)
        tasks = tasks.where(scope)
        time_query = time_query.where(TimeEntry.task_id.is_(None) | TimeEntry.task_id.in_(select(Task.id).where(scope)))
    logged = int(db.scalar(time_query) or 0)
    open_tasks = int(db.scalar(tasks) or 0)
    return {'month': first.isoformat()[:7], 'open_tasks': open_tasks, 'logged_minutes': logged, 'capacity_minutes': capacity,
            'use_percent': round(logged * 100 / capacity) if capacity else None,
            'leave_days_this_year': leave.days_taken(db, person.id, today.year)}


@router.get('/calendar')
def calendar(year: int | None = None, state: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The work calendar for a year: weekly offs, firm-wide and state holidays, and working days per place of work."""
    try:
        year = rules.year_of(year)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not 2000 <= year <= 2100:
        raise HTTPException(400, 'A year is a number like 2027')
    states = rules.firm_states(db)
    if state and state not in states:
        raise HTTPException(400, 'That state is not one you employ people in')
    cal = rules.calendar_for(db, year, state or None)
    from .time_models import WorkHoliday
    every = list(db.scalars(select(WorkHoliday).where(WorkHoliday.retired_at.is_(None),
                                                      WorkHoliday.holiday_date >= f'{year:04d}-01-01',
                                                      WorkHoliday.holiday_date <= f'{year:04d}-12-31')
                            .order_by(WorkHoliday.holiday_date, WorkHoliday.id)))
    return {
        'year': year, 'today': studio_today().isoformat(), 'off_weekdays': cal['off_weekdays'],
        'holidays': [{'id': h.id, 'date': h.holiday_date, 'name': h.name, 'state': h.state,
                      'state_name': core.INDIA_STATES.get(h.state or '', ''), 'half_day': bool(h.half_day)} for h in every],
        'working_days': {'firm': rules.calendar_for(db, year, None)['working_days'],
                         **{s: rules.calendar_for(db, year, s)['working_days'] for s in states}},
        'firm_states': [{'code': s, 'name': core.INDIA_STATES[s]} for s in states],
        'all_states': [{'code': c, 'name': n} for c, n in sorted(core.INDIA_STATES.items(), key=lambda kv: kv[1])],
        'leave_policy': rules.leave_policy(db, year),
        'monthly_limit': leave.monthly_limit(db, year),
        'comp_off_expiry_days': leave.comp_off_expiry_days(db, year),
        'daily_minutes': setting(db, 'work_daily_capacity_minutes'), 'monthly_hours': setting(db, 'work_monthly_hours'),
        'can_edit_holidays': user.role in MANAGE_ROLES, 'is_owner': user.role in ADMIN_ONLY,
    }


@router.get('/choices')
def choices(user: User = Depends(permit(*PEOPLE_EDIT_ROLES)), db: Session = Depends(get_db)):
    """The lists the edit forms pick from."""
    return {'employment_types': [{'code': k, 'name': v} for k, v in core.EMPLOYMENT_TYPES.items()],
            'statuses': [{'code': k, 'name': v} for k, v in core.STATUSES.items()],
            'firm_states': [{'code': s, 'name': core.INDIA_STATES[s]} for s in rules.firm_states(db)],
            'managers': [{'id': u.id, 'name': _name(u)} for u in db.scalars(
                select(User).where(User.active.is_(True)).order_by(User.display_name, User.username))]}


@router.post('/propose')
def propose(v: Proposal, user: User = Depends(permit(*PEOPLE_EDIT_ROLES)), db: Session = Depends(get_db)):
    """Draft a ticket for one People change. A person approves it in the Inbox before anything is written."""
    if v.kind not in rules.PEOPLE_TYPES:
        raise HTTPException(400, 'Unknown kind of People change')
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, v.kind, v.data)
    except ValueError as e:
        raise HTTPException(400, str(e))


class LeaveAsk(BaseModel):
    leave_type: str
    from_date: str
    to_date: str
    reason: str = ''
    user_id: int | None = None
    half_day: str | None = None


class AttendanceFix(BaseModel):
    date: str
    status: str
    note: str = ''
    user_id: int | None = None


def _draft(db, user, kind, data):
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, kind, data)
    except ValueError as e:
        raise HTTPException(400, str(e))


def _month_of(month):
    if month is None:
        return studio_today().isoformat()[:7]
    try:
        dt.date.fromisoformat(month + '-01')
    except (TypeError, ValueError):
        raise HTTPException(400, 'A month is written like 2027-03') from None
    return month


@router.get('/leave')
def team_leave(month: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Who is on leave in a month. Everyone in the directory sees who is away; the leave type and requests still
    waiting are for the person and managers. Other staff see only their own leave."""
    month = _month_of(month)
    rows = leave.team_calendar(db, user, month)
    if user.role not in PEOPLE_DIRECTORY_ROLES:
        rows = [r for r in rows if r['user_id'] == user.id]
    return {'month': month, 'leave': rows, 'can_decide': user.role in leave.APPROVER_ROLES}


@router.get('/requests')
def requests(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The request inbox: leave waiting for your decision, and your own leave requests and staff expense claims."""
    return {**leave.requests_for(db, user), 'can_decide': user.role in leave.APPROVER_ROLES}


@router.post('/leave/ask')
def ask_leave(v: LeaveAsk, user: User = Depends(permit(*STAFF_WRITE_ROLES)), db: Session = Depends(get_db)):
    """Ask for leave. It is a draft until a manager or the owner approves it."""
    data = {'user_id': v.user_id or user.id, 'leave_type': v.leave_type, 'from_date': v.from_date, 'to_date': v.to_date,
            'reason': v.reason}
    if v.half_day:
        data['half_day'] = v.half_day
    return _draft(db, user, rules.LEAVE_REQUEST_TYPE, data)


@router.post('/attendance/fix')
def fix_attendance(v: AttendanceFix, user: User = Depends(permit(*STAFF_WRITE_ROLES)), db: Session = Depends(get_db)):
    """Ask to fix one day's attendance (present, present half the day, absent). A manager or the owner approves it."""
    data = {'user_id': v.user_id or user.id, 'date': v.date, 'status': v.status, 'note': v.note}
    return _draft(db, user, rules.ATTENDANCE_FIX_TYPE, data)


@router.post('/leave/{leave_id}/cancel')
def cancel_leave(leave_id: int, user: User = Depends(permit(*STAFF_WRITE_ROLES)), db: Session = Depends(get_db)):
    """Ask to cancel approved leave. The cancel is a draft that a person approves, like the leave was."""
    return _draft(db, user, 'leave_cancel', {'leave_id': leave_id, 'source': 'leave_requests'})


@router.get('/{person_id}/leave')
def person_leave(person_id: int, year: int | None = None, month: str | None = None, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """One person's leave balances for a year and their daily attendance for a month: the person and managers only."""
    who = db.get(User, person_id)
    if who is None or (who.id != user.id and user.role not in PEOPLE_INSIGHT_ROLES):
        raise HTTPException(404, 'Person not found')
    try:
        year = rules.year_of(year)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not 2000 <= year <= 2100:
        raise HTTPException(400, 'A year is a number like 2027')
    month = _month_of(month)
    policy = rules.leave_policy(db, year)
    return {'person': {'id': who.id, 'name': _name(who)}, 'self': who.id == user.id,
            'balances': leave.balances(db, who.id, year), 'attendance': leave.attendance(db, who, month),
            'leave_types': [t['name'] for t in policy or []] + list(leave.BUILT_IN),
            'is_owner': user.role in ADMIN_ONLY, 'can_decide': user.role in leave.APPROVER_ROLES,
            'fix_statuses': leave.FIX_STATUSES}


@router.get('/{person_id}')
def person(person_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One person's record. What each part shows depends on who is looking (see the module note)."""
    who = db.get(User, person_id)
    self_view = who is not None and who.id == user.id
    if who is None or (user.role not in PEOPLE_DIRECTORY_ROLES and not self_view):
        raise HTTPException(404, 'Person not found')
    directory_access = user.role in PEOPLE_DIRECTORY_ROLES
    names = {u.id: _name(u) for u in db.scalars(select(User))} if directory_access else {}
    job = rules.current_job(db, who)
    profile = rules.profile_of(db, who.id)
    out = {'person': _row(who, job, profile, names, user), 'self': self_view,
           'can_edit': user.role in PEOPLE_EDIT_ROLES, 'is_owner': user.role in ADMIN_ONLY,
           'reports': sorted([{'id': uid, 'name': names[uid]} for uid, j in rules.jobs_in_force(db).items()
                              if j['manager_id'] == who.id], key=lambda r: r['name'].casefold()) if directory_access else []}
    if self_view or user.role in MANAGE_ROLES:
        out['emergency_contact'] = {'name': profile['emergency_contact_name'] or '',
                                    'phone': profile['emergency_contact_phone'] or ''}
        out['person']['last_working_day'] = profile['last_working_day'] or ''
        out['daily_minutes'] = job['daily_minutes']
        out['work_week'] = job['work_week']
    if self_view or user.role in PEOPLE_INSIGHT_ROLES:
        out['jobs'] = [{**j, 'manager_name': names.get(j['manager_id'], ''),
                        'work_state_name': core.INDIA_STATES.get(j['work_state'] or '', '')} for j in rules.job_history(db, who)]
        if not directory_access:
            for entry in out['jobs']:
                entry['manager_id'] = None
        if profile['status'] == 'exited':
            out['open_tasks_left'] = open_tasks_of(db, who)
        else:
            out['work'] = _month_figures(db, who, job, user)
    if user.role in MANAGE_ROLES:
        # Who works on what: owner and managers only, the same people who can read a project's own list.
        out['projects'] = {'all': sees_all_projects(who), 'list': [] if sees_all_projects(who) else [
            {'id': pid, 'name': name} for pid, name in db.execute(
                select(Project.id, Project.name).join(ProjectMember, ProjectMember.project_id == Project.id)
                .where(ProjectMember.user_id == who.id, Project.deleted_at.is_(None)).order_by(Project.name))]}
    if user.role in RATE_ROLES:
        out['cost'] = rules.productive_figures(db, who)
    if user.role in ADMIN_ONLY:
        out['salary'] = salary_of(db, who.id)
        out['pay_history'] = [{'id': r.id, 'effective_from': r.effective_from, 'monthly_salary_paise': r.monthly_salary_paise,
                               'monthly_hours': r.monthly_hours, 'reason': r.reason or '', 'created_by': r.created_by}
                              for r in db.scalars(select(StaffSalary).where(StaffSalary.user_id == who.id)
                                                  .order_by(StaffSalary.effective_from.desc(), StaffSalary.id.desc()))]
    return out
