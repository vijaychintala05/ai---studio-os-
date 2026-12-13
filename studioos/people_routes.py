"""People tab, phase 1: the directory, one person's record, and the work calendar. Reads follow the design doc:
everyone but a viewer sees the directory; a person's job history, workload and leave are for managers and the person;
what someone costs is for the roles that see rates; a salary and its history are the owner's alone. Every change is a
draft ticket for a person to approve (POST /propose)."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import people_core as core
from . import people_rules as rules
from .db import Task, User
from .deps import get_db
from .roles import ADMIN_ONLY, MANAGE_ROLES, PEOPLE_DIRECTORY_ROLES, PEOPLE_EDIT_ROLES, PEOPLE_INSIGHT_ROLES, RATE_ROLES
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
    out = {'id': u.id, 'name': _name(u), 'username': u.username, 'role': u.role, 'active': u.active,
           'email': u.email or '', 'phone': u.phone or '', 'joining_date': u.joining_date or '',
           'designation': job['designation'], 'department': job['department'], 'manager_id': job['manager_id'],
           'manager_name': names.get(job['manager_id'], ''), 'work_state': job['work_state'],
           'work_state_name': core.INDIA_STATES.get(job['work_state'] or '', ''), 'work_location': job['work_location'],
           'status': profile['status'], 'status_label': core.STATUSES[profile['status']],
           'employee_code': profile['employee_code'] or '', 'employment_type': profile['employment_type'] or '',
           'employment_type_label': core.EMPLOYMENT_TYPES.get(profile['employment_type'] or '', '')}
    if viewer.role in ADMIN_ONLY:
        # Owner decision: leaving the firm does not switch off a login in phase 1, so the owner is told.
        out['login_still_on'] = profile['status'] == 'exited' and bool(u.active)
    return out


def _directory(db, viewer):
    jobs, profs = rules.jobs_in_force(db), rules.profiles(db)
    users = list(db.scalars(select(User).order_by(User.display_name, User.username)))
    names = {u.id: _name(u) for u in users}
    return [_row(u, jobs[u.id], profs.get(u.id) or rules.profile_of(db, u.id), names, viewer) for u in users]


@router.get('')
def directory(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Everyone in the firm, with the job in force today. A viewer sees only themself."""
    rows = _directory(db, user)
    if user.role not in PEOPLE_DIRECTORY_ROLES:
        rows = [r for r in rows if r['id'] == user.id]
    return {'people': rows, 'can_edit': user.role in PEOPLE_EDIT_ROLES, 'is_owner': user.role in ADMIN_ONLY}


def _month_figures(db, person, job):
    """Open tasks, hours logged this month against the hours they can work this month, and leave days this year."""
    today = studio_today()
    first = today.replace(day=1)
    last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    leave = leave_dates(db, person.id)
    month_leave = {d for d in leave if first.isoformat() <= d <= last.isoformat()}
    days = rules.working_days(db, first, last, job['work_state'])
    from .time_rules import week_off
    off = week_off(db)
    leave_work_days = sum(1 for d in month_leave if dt.date.fromisoformat(d).weekday() not in off)
    capacity = round(max(0.0, days - leave_work_days) * rules.daily_minutes_of(db, job))
    logged = int(db.scalar(select(func.coalesce(func.sum(TimeEntry.minutes), 0)).where(
        TimeEntry.user_id == person.id, TimeEntry.work_date >= first.isoformat(), TimeEntry.work_date <= last.isoformat(),
        TimeEntry.status.in_(COUNTED_STATUSES))) or 0)
    open_tasks = int(db.scalar(select(func.count()).select_from(Task).where(
        Task.assignee.in_({person.username, _name(person)}), Task.deleted_at.is_(None),
        Task.status.notin_(CLOSED_TASK_STATUSES))) or 0)
    year = str(today.year)
    return {'month': first.isoformat()[:7], 'open_tasks': open_tasks, 'logged_minutes': logged, 'capacity_minutes': capacity,
            'use_percent': round(logged * 100 / capacity) if capacity else None,
            'leave_days_this_year': sum(1 for d in leave if d.startswith(year))}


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


@router.get('/{person_id}')
def person(person_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One person's record. What each part shows depends on who is looking (see the module note)."""
    who = db.get(User, person_id)
    self_view = who is not None and who.id == user.id
    if who is None or (user.role not in PEOPLE_DIRECTORY_ROLES and not self_view):
        raise HTTPException(404, 'Person not found')
    names = {u.id: _name(u) for u in db.scalars(select(User))}
    job = rules.current_job(db, who)
    profile = rules.profile_of(db, who.id)
    out = {'person': _row(who, job, profile, names, user), 'self': self_view,
           'can_edit': user.role in PEOPLE_EDIT_ROLES, 'is_owner': user.role in ADMIN_ONLY,
           'reports': sorted([{'id': uid, 'name': names[uid]} for uid, j in rules.jobs_in_force(db).items()
                              if j['manager_id'] == who.id], key=lambda r: r['name'].casefold())}
    if self_view or user.role in MANAGE_ROLES:
        out['emergency_contact'] = {'name': profile['emergency_contact_name'] or '',
                                    'phone': profile['emergency_contact_phone'] or ''}
        out['person']['last_working_day'] = profile['last_working_day'] or ''
        out['daily_minutes'] = job['daily_minutes']
    if self_view or user.role in PEOPLE_INSIGHT_ROLES:
        out['jobs'] = [{**j, 'manager_name': names.get(j['manager_id'], ''),
                        'work_state_name': core.INDIA_STATES.get(j['work_state'] or '', '')} for j in rules.job_history(db, who)]
        out['work'] = _month_figures(db, who, job)
    if user.role in RATE_ROLES:
        out['cost'] = rules.productive_figures(db, who)
    if user.role in ADMIN_ONLY:
        out['salary'] = salary_of(db, who.id)
        out['pay_history'] = [{'id': r.id, 'effective_from': r.effective_from, 'monthly_salary_paise': r.monthly_salary_paise,
                               'monthly_hours': r.monthly_hours, 'reason': r.reason or '', 'created_by': r.created_by}
                              for r in db.scalars(select(StaffSalary).where(StaffSalary.user_id == who.id)
                                                  .order_by(StaffSalary.effective_from.desc(), StaffSalary.id.desc()))]
    return out
