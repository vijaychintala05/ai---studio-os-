"""People tab on the ticket path: a person's details, their dated job, the states the firm employs people in,
the yearly leave policy, and (phase 2 and 3, people_leave.py) leave requests, leave balance changes and attendance fixes. Every change is a
ticket item that a person approves; nothing here is written by a route.

validate(db, item) raises ValueError in plain English and writes nothing; apply(db, item, actor) re-validates, then writes.
The readers below are the one way any screen, the API or another module reads these facts (People owns them; Work and
Books only read them).
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from . import people_core as core
from . import time_rules_core as time_core
from .db import Config, TicketRecordEvent, User, add_audit, now
from .people_models import LeavePolicy, PeopleTeam, PeopleTeamMember, PersonJob, PersonProfile
from .roles import ADMIN_ONLY, PEOPLE_EDIT_ROLES

TEAM_TYPE = 'people_team_create'
PROFILE_TYPE = 'person_profile_set'
JOB_TYPE = 'person_job_change'
STATES_TYPE = 'people_states_set'
LEAVE_POLICY_TYPE = 'people_leave_policy_set'
LEAVE_REQUEST_TYPE = 'people_leave_request'     # phase 2: people_leave.py holds the rules
LEAVE_ADJUST_TYPE = 'people_leave_adjust'
ATTENDANCE_FIX_TYPE = 'people_attendance_fix'     # phase 3
PROFILE_KEYS = ('employee_code', 'employment_type', 'status', 'last_working_day', 'emergency_contact_name',
                'emergency_contact_phone')
USER_KEYS = ('display_name', 'email', 'phone', 'joining_date')   # kept on the login record, edited with the details
JOB_KEYS = ('designation', 'department', 'manager_id', 'work_state', 'work_location', 'daily_minutes', 'work_week')
PEOPLE_FIELDS = {
    TEAM_TYPE: {'name', 'lead_id', 'member_ids'},
    PROFILE_TYPE: {'user_id', *PROFILE_KEYS, *USER_KEYS},
    JOB_TYPE: {'user_id', 'effective_from', 'reason', *JOB_KEYS},
    STATES_TYPE: {'states'},
    LEAVE_POLICY_TYPE: {'year', 'types', 'monthly_limit', 'comp_off_expiry_days'},
    LEAVE_REQUEST_TYPE: {'user_id', 'leave_type', 'from_date', 'to_date', 'reason', 'half_day'},
    LEAVE_ADJUST_TYPE: {'user_id', 'year', 'leave_type', 'days', 'note'},
    ATTENDANCE_FIX_TYPE: {'user_id', 'date', 'status', 'note'},
}
PEOPLE_TYPES = frozenset(PEOPLE_FIELDS)
STATES_KEY = 'people_states'


# ------------------------------------------------------------------ readers

def _today():
    from .time_rules import studio_today
    return studio_today().isoformat()


def firm_states(db):
    """The states the firm employs people in (owner decision 5). Empty until the owner chooses."""
    row = db.get(Config, STATES_KEY)
    if not row or not row.value:
        return []
    return [c for c in row.value.split(',') if c in core.INDIA_STATES]


def leave_policy(db, year):
    """The leave types for a year (owner decision 7), or None while the owner has not set them."""
    row = db.scalars(select(LeavePolicy).where(LeavePolicy.year == year).order_by(LeavePolicy.id.desc())).first()
    return list(row.types) if row else None


def _opening_job(user):
    """A person with no dated job row keeps what was saved on their login when it was made: their opening job."""
    return {'effective_from': user.joining_date or '', 'designation': user.designation or '',
            'department': user.department or '', 'manager_id': None, 'work_state': None, 'work_location': '',
            'daily_minutes': None, 'work_week': None, 'reason': '', 'opening': True}


def _job_out(row):
    return {'id': row.id, 'effective_from': row.effective_from, 'designation': row.designation, 'department': row.department,
            'manager_id': row.manager_id, 'work_state': row.work_state, 'work_location': row.work_location,
            'daily_minutes': row.daily_minutes, 'work_week': row.work_week, 'reason': row.reason, 'opening': False}


def jobs_in_force(db, on=None):
    """{user_id: job dict} for every login, as of a day (default today)."""
    day = on or _today()
    latest = {}
    for row in db.scalars(select(PersonJob).where(PersonJob.effective_from <= day)
                          .order_by(PersonJob.effective_from, PersonJob.id)):
        latest[row.user_id] = row
    return {u.id: (_job_out(latest[u.id]) if u.id in latest else _opening_job(u)) for u in db.scalars(select(User))}


def current_job(db, user, on=None):
    day = on or _today()
    row = db.scalars(select(PersonJob).where(PersonJob.user_id == user.id, PersonJob.effective_from <= day)
                     .order_by(PersonJob.effective_from.desc(), PersonJob.id.desc())).first()
    return _job_out(row) if row else _opening_job(user)


def job_history(db, user):
    """Every dated job change, newest first, then the opening job saved on the login."""
    rows = [_job_out(r) for r in db.scalars(select(PersonJob).where(PersonJob.user_id == user.id)
                                            .order_by(PersonJob.effective_from.desc(), PersonJob.id.desc()))]
    return rows + [_opening_job(user)]


def work_state_of(db, user_id):
    user = db.get(User, user_id)
    return current_job(db, user)['work_state'] if user else None


def own_days(db, user_id):
    """works(day) for one person: True or False on their own working days, None when they follow the firm's week."""
    weeks = [(row.effective_from, core.work_week(row.work_week)['days'] if row.work_week else None) for row in db.scalars(
        select(PersonJob).where(PersonJob.user_id == user_id).order_by(PersonJob.effective_from, PersonJob.id))]

    def works(day):
        week = next((w for start, w in reversed(weeks) if start <= day.isoformat()), None)
        return None if week is None else day.weekday() in week
    return works


def daily_minutes_of(db, job):
    from .time_rules import setting
    return job.get('daily_minutes') or setting(db, 'work_daily_capacity_minutes')


def profile_of(db, user_id):
    row = db.get(PersonProfile, user_id)
    if row is None:
        return {'employee_code': None, 'employment_type': None, 'status': 'active', 'last_working_day': None,
                'emergency_contact_name': '', 'emergency_contact_phone': ''}
    return {k: getattr(row, k) for k in PROFILE_KEYS}


def profiles(db):
    return {r.user_id: {k: getattr(r, k) for k in PROFILE_KEYS} for r in db.scalars(select(PersonProfile))}


def holidays_for(db, start, end, state=None):
    """The live holidays from start to end (ISO dates) at one place of work: the firm-wide ones and those of the state."""
    from .time_models import WorkHoliday
    return [h for h in db.scalars(select(WorkHoliday).where(WorkHoliday.retired_at.is_(None), WorkHoliday.holiday_date >= start,
                                                            WorkHoliday.holiday_date <= end)
                                  .order_by(WorkHoliday.holiday_date, WorkHoliday.id))
            if h.state is None or h.state == state]


def working_days(db, start, end, state=None):
    """Working days from start to end (dates) on the work calendar of one place of work."""
    from .time_rules import week_off
    listed = holidays_for(db, start.isoformat(), end.isoformat(), state)
    full = {h.holiday_date for h in listed if not h.half_day}
    half = {h.holiday_date for h in listed if h.half_day} - full
    return core.working_days_between(start, end, off_weekdays=week_off(db), full_holidays=full, half_holidays=half)


def calendar_for(db, year, state=None):
    """The work calendar for a year at one place of work: weekly offs, holidays and working days."""
    from .time_rules import week_off
    return {'off_weekdays': sorted(week_off(db)),
            'holidays': holidays_for(db, f'{year:04d}-01-01', f'{year:04d}-12-31', state),
            'working_days': working_days(db, dt.date(year, 1, 1), dt.date(year, 12, 31), state)}


def productive_figures(db, user, year=None):
    """Owner decision 2: the hourly cost stays salary / hours in a month (208 by default), and beside it the cost of a
    productive hour, from the work calendar of the person's state less the paid leave in the year's leave policy.
    None when the person has no salary. Seen only by roles that see what a person costs."""
    from .time_rules import salary_of, setting
    salary = salary_of(db, user.id)
    if salary is None:
        return None
    year = year or int(_today()[:4])
    job = current_job(db, user)
    cal = calendar_for(db, year, job['work_state'])
    policy = leave_policy(db, year)
    leave_days = sum(t['yearly_days'] for t in policy) if policy else 0
    daily = daily_minutes_of(db, job)
    minutes = core.productive_month_minutes(working_days=cal['working_days'], leave_days=leave_days, daily_minutes=daily)
    # The hours shown are the ones the hourly cost was worked out from (kept on the salary row when it was set), so
    # the screen never shows 208 beside a cost divided by another figure after the firm setting changed.
    return {'year': year, 'monthly_hours': salary['monthly_hours'] or setting(db, 'work_monthly_hours'),
            'hourly_cost_paise': salary['hourly_cost_paise'],
            'working_days': cal['working_days'], 'paid_leave_days': leave_days, 'leave_policy_set': policy is not None,
            'state_set': job['work_state'] is not None, 'daily_minutes': daily,
            'productive_hours_a_month': round(minutes / 60, 1),
            'cost_per_productive_hour_paise': core.cost_per_productive_hour(salary['monthly_salary_paise'], minutes)}


# ------------------------------------------------------------------ validate

def _actor(db, item):
    from .time_rules import _actor as actor
    return actor(db, item)


def _need(user, roles):
    if user.role not in roles:
        raise ValueError('Your role may not make this change')


def _person(db, d):
    ident = d.get('user_id')
    user = db.get(User, ident) if type(ident) is int and ident > 0 else None
    if user is None:
        raise ValueError('That person does not exist')
    return user


def validate(db, item):
    kind, d = item.item_type, item.after_data
    if kind not in PEOPLE_TYPES:
        raise ValueError('Unsupported item type')
    if not isinstance(d, dict) or set(d) - PEOPLE_FIELDS[kind]:
        raise ValueError('Unrecognized ticket data')
    return _VALIDATORS[kind](db, item, d)


def _clean_user_details(d, user):
    """The name, email, phone and joining date the New person form asked for, as changed from the Details form.
    The username (how they sign in) is never changed here."""
    from .form_fields import PERSON_FIELDS, details
    out = {}
    if 'display_name' in d:
        out['display_name'] = core.check_text(d['display_name'] or '', 'A display name', 0, 150)
    asked = {k: PERSON_FIELDS[k] for k in ('email', 'phone', 'joining_date') if k in d}
    if asked:
        clean = details({k: d[k] for k in asked}, asked)
        out.update({k: clean.get(k) for k in asked})   # an empty box clears the value
    return out


def _clean_profile(db, d, user, actor=None):
    out = _clean_user_details(d, user)
    if out and user.role == 'admin' and actor is not None and actor.role != 'admin':
        raise ValueError("Only the owner may change the owner's name, email, phone or joining date")
    if 'employee_code' in d:
        code = d['employee_code']
        code = core.check_text(code, 'An employee code', 1, 30) if code not in (None, '') else None
        if code and db.scalar(select(func.count()).select_from(PersonProfile).where(
                PersonProfile.employee_code == code, PersonProfile.user_id != user.id)):
            raise ValueError(f'Employee code {code} already belongs to someone else')
        out['employee_code'] = code
    if 'employment_type' in d:
        if d['employment_type'] not in (None, '', *core.EMPLOYMENT_TYPES):
            raise ValueError('Employment type must be one of: ' + ', '.join(core.EMPLOYMENT_TYPES.values()))
        out['employment_type'] = d['employment_type'] or None
    if 'status' in d:
        if d['status'] not in core.STATUSES:
            raise ValueError('Status must be one of: ' + ', '.join(core.STATUSES.values()))
        out['status'] = d['status']
    if 'last_working_day' in d:
        out['last_working_day'] = (time_core.parse_date(d['last_working_day'], 'Last working day').isoformat()
                                   if d['last_working_day'] not in (None, '') else None)
    if 'emergency_contact_name' in d:
        out['emergency_contact_name'] = core.check_text(d['emergency_contact_name'] or '', 'An emergency contact name', 0, 150)
    if 'emergency_contact_phone' in d:
        phone = core.check_text(d['emergency_contact_phone'] or '', 'An emergency contact phone', 0, 20)
        if phone and not all(c.isdigit() or c in '+- ' for c in phone):
            raise ValueError('An emergency contact phone has digits, spaces, + and - only')
        out['emergency_contact_phone'] = phone
    if not out:
        raise ValueError('Nothing to change')
    merged = {**profile_of(db, user.id), **{k: v for k, v in out.items() if k in PROFILE_KEYS}}
    if merged['status'] in ('on_notice', 'exited') and not merged['last_working_day']:
        raise ValueError('Give the last working day for someone on notice or leaving')
    return out


def _validate_person_profile_set(db, item, d):
    actor = _actor(db, item)
    _need(actor, PEOPLE_EDIT_ROLES)
    _clean_profile(db, d, _person(db, d), actor)


def _merged_job(db, user, d):
    """The job the change gives: what is in force on its date, with the changed fields applied and checked."""
    day = time_core.parse_date(d.get('effective_from'), 'The date the change applies from').isoformat()
    if db.scalar(select(func.count()).select_from(PersonJob).where(PersonJob.user_id == user.id, PersonJob.effective_from == day)):
        raise ValueError('A job change on that date already exists for this person; use another date')
    base = current_job(db, user, day)
    job = {k: base[k] for k in JOB_KEYS}
    if 'designation' in d:
        job['designation'] = core.check_text(d['designation'] or '', 'A designation', 0, 100)
    if 'department' in d:
        job['department'] = core.check_text(d['department'] or '', 'A department', 0, 100)
    if 'work_location' in d:
        job['work_location'] = core.check_text(d['work_location'] or '', 'A place of work', 0, 120)
    if 'work_state' in d:
        state = d['work_state'] or None
        if state is not None and state not in firm_states(db):
            raise ValueError('Choose one of the states you employ people in. Add the state under People, Work calendar first')
        job['work_state'] = state
    if 'daily_minutes' in d:
        minutes = d['daily_minutes']
        if minutes is not None and (type(minutes) is not int or not 60 <= minutes <= 1440):
            raise ValueError('Working time a day is a whole number of minutes from 60 to 1440, or left empty for the firm setting')
        job['daily_minutes'] = minutes
    if 'work_week' in d:
        job['work_week'] = core.work_week_text(core.work_week(d['work_week'])) if d['work_week'] else None
    if 'manager_id' in d:
        manager_id = d['manager_id']
        if manager_id is not None:
            manager = db.get(User, manager_id) if type(manager_id) is int else None
            if manager is None or not manager.active:
                raise ValueError('The manager must be someone with an active login')
            if manager_id == user.id:
                raise ValueError('A person cannot be their own manager')
            for when in sorted({day, _today()}):
                managers = {uid: j['manager_id'] for uid, j in jobs_in_force(db, when).items()}
                managers[user.id] = manager_id
                if core.manager_chain_has(managers, manager_id, user.id):
                    raise ValueError(f'{manager.display_name or manager.username} already reports to this person, '
                                     'so this would make a loop')
        job['manager_id'] = manager_id
    if all(job[k] == base[k] for k in JOB_KEYS):
        raise ValueError('Nothing changes from the job in force on that date')
    if d.get('reason') is not None:
        core.check_text(d['reason'], 'The reason for the change', 0, 300)
    return day, job


def _validate_person_job_change(db, item, d):
    _need(_actor(db, item), PEOPLE_EDIT_ROLES)
    _merged_job(db, _person(db, d), d)


def _validate_people_states_set(db, item, d):
    from .time_models import WorkHoliday
    _need(_actor(db, item), ADMIN_ONLY)
    states = core.check_states(d.get('states'))
    dropped = set(firm_states(db)) - set(states)
    if dropped:
        in_use = {j['work_state'] for j in jobs_in_force(db).values()} & dropped
        in_use |= set(db.scalars(select(WorkHoliday.state).where(WorkHoliday.retired_at.is_(None),
                                                                 WorkHoliday.state.in_(dropped))))
        if in_use:
            names = ', '.join(core.INDIA_STATES[c] for c in sorted(in_use))
            raise ValueError(f'{names} is still used by someone\'s job or a holiday; change those first')
    return states


def _monthly_limit(d):
    limit = d.get('monthly_limit')
    if limit is not None and (type(limit) is not int or not 1 <= limit <= 31):
        raise ValueError('The most leave days in a month is a whole number from 1 to 31, or left empty for no limit')
    return limit


def _comp_off_expiry(d):
    value = d.get('comp_off_expiry_days')
    if value is not None and (type(value) is not int or not 1 <= value <= 365):
        raise ValueError('Comp-off lapses after a whole number of days from 1 to 365, or leave it empty so it does not lapse')
    return value


def _validate_people_leave_policy_set(db, item, d):
    _need(_actor(db, item), ADMIN_ONLY)
    if type(d.get('year')) is not int or not 2000 <= d['year'] <= 2100:
        raise ValueError('A leave policy is for a year, like 2027')
    _monthly_limit(d)
    _comp_off_expiry(d)
    return core.check_leave_types(d.get('types'))


def _validate_leave_request(db, item, d):
    from .people_leave import check_request
    check_request(db, item, d)


def _validate_leave_adjust(db, item, d):
    from .people_leave import check_adjust
    check_adjust(db, item, d)


def _validate_attendance_fix(db, item, d):
    from .people_leave import check_fix
    check_fix(db, item, d)


def teams(db):
    members = {}
    for row in db.scalars(select(PeopleTeamMember).order_by(PeopleTeamMember.user_id)):
        members.setdefault(row.team_id, []).append(row.user_id)
    return [{'id': team.id, 'name': team.name, 'lead_id': team.lead_id, 'member_ids': members.get(team.id, [])}
            for team in db.scalars(select(PeopleTeam).order_by(PeopleTeam.name_key))]


def _validate_team(db, item, d):
    _need(_actor(db, item), ADMIN_ONLY)
    name = ' '.join(core.check_text(d.get('name'), 'Team name', 1, 80).split())
    key = name.casefold()
    if db.scalar(select(PeopleTeam.id).where(PeopleTeam.name_key == key)) or any(
            ' '.join(job['department'].split()).casefold() == key for job in jobs_in_force(db).values()):
        raise ValueError('A team or department already has that name')
    members = d.get('member_ids', [])
    lead = d.get('lead_id')
    if not isinstance(members, list) or any(type(uid) is not int or not 0 < uid <= 2147483647 for uid in [lead, *members]):
        raise ValueError('Choose a team lead and current staff members')
    ids = {lead, *members}
    available = set(db.scalars(select(User.id).outerjoin(PersonProfile, PersonProfile.user_id == User.id).where(
        User.active.is_(True), func.coalesce(PersonProfile.status, 'active') != 'exited')))
    if not ids <= available:
        raise ValueError('Choose people who still work here and have active logins')
    return name, ids


def _apply_team(db, item, d, actor):
    name, ids = _validate_team(db, item, d)
    team = PeopleTeam(name=name, name_key=name.casefold(), lead_id=d['lead_id'])
    db.add(team)
    db.flush()
    db.add_all(PeopleTeamMember(team_id=team.id, user_id=uid) for uid in sorted(ids))
    return 'people_team', team.id, 'create', f'Created team {name} with {len(ids)} members'


_VALIDATORS = {TEAM_TYPE: _validate_team,
               PROFILE_TYPE: _validate_person_profile_set, JOB_TYPE: _validate_person_job_change,
               STATES_TYPE: _validate_people_states_set, LEAVE_POLICY_TYPE: _validate_people_leave_policy_set,
               LEAVE_REQUEST_TYPE: _validate_leave_request, LEAVE_ADJUST_TYPE: _validate_leave_adjust,
               ATTENDANCE_FIX_TYPE: _validate_attendance_fix}


# ------------------------------------------------------------------ apply

def apply(db, item, actor):
    validate(db, item)
    entity, entity_id, op, words = _APPLY[item.item_type](db, item, item.after_data, actor)
    db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type=entity, entity_id=entity_id, operation=op))
    add_audit(db, 'ticket_commit', entity, entity_id, f'Ticket #{item.ticket_id}, item #{item.id}: {words}', actor=actor)
    db.flush()
    return {'type': entity, 'id': entity_id, 'item_id': item.id}


def _apply_profile(db, item, d, actor):
    user = _person(db, d)
    changes = _clean_profile(db, d, user)
    row = db.get(PersonProfile, user.id)
    before = {**profile_of(db, user.id), **{k: getattr(user, k) for k in USER_KEYS}}
    op = 'update' if row else 'create'
    for k in USER_KEYS:
        if k in changes:
            setattr(user, k, changes[k] if k == 'display_name' else changes[k] or None)
    if any(k in PROFILE_KEYS for k in changes):
        if row is None:
            row = PersonProfile(user_id=user.id)
            db.add(row)
        for k, v in changes.items():
            if k in PROFILE_KEYS:
                setattr(row, k, v)
        row.updated_by, row.updated_at = actor, now()
    said = '; '.join(f'{k}: {before.get(k)!r} to {v!r}' for k, v in changes.items() if before.get(k) != v)
    return 'person_profile', user.id, op, f'{user.display_name or user.username} details changed ({said or "no change"})'


def carry_forward(db, user, day, job):
    """A change dated before later job changes carries into them. Each changed field moves into the later changes that
    still held the old value, up to the first later change that set that field itself. Returns those later dates."""
    base = current_job(db, user, day)
    carrying = {k for k in JOB_KEYS if job[k] != base[k]}
    touched = []
    for later in db.scalars(select(PersonJob).where(PersonJob.user_id == user.id, PersonJob.effective_from > day)
                            .order_by(PersonJob.effective_from, PersonJob.id)):
        moved = False
        for k in sorted(carrying):
            if getattr(later, k) == base[k]:
                setattr(later, k, job[k])
                moved = True
            else:
                carrying.discard(k)
        if moved:
            touched.append(later.effective_from)
        if not carrying:
            break
    return touched


def _apply_job(db, item, d, actor):
    user = _person(db, d)
    day, job = _merged_job(db, user, d)
    carried = carry_forward(db, user, day, job)
    row = PersonJob(user_id=user.id, effective_from=day, reason=(d.get('reason') or '').strip(), created_by=actor, **job)
    db.add(row)
    db.flush()
    words = f'{user.display_name or user.username} job from {day}'
    if carried:
        words += '; carried into the later change' + ('s' if len(carried) > 1 else '') + ' from ' + ', '.join(carried)
    return 'person_job', row.id, 'create', words


def _apply_states(db, item, d, actor):
    states = _validate_people_states_set(db, item, d)
    row = db.get(Config, STATES_KEY)
    value = ','.join(states)
    if row:
        row.value = value
    else:
        db.add(Config(key=STATES_KEY, value=value))
    return 'setting', 0, 'update', 'States the firm employs people in: ' + (', '.join(states) or 'none')


def _apply_leave_policy(db, item, d, actor):
    types = core.check_leave_types(d['types'])
    row = LeavePolicy(year=d['year'], types=types, monthly_limit=_monthly_limit(d),
                      comp_off_expiry_days=_comp_off_expiry(d), created_by=actor)
    db.add(row)
    db.flush()
    return 'leave_policy', row.id, 'create', f'Leave policy for {d["year"]}'


def _apply_leave_request(db, item, d, actor):
    from .people_leave import apply_request
    return apply_request(db, item, d, actor)


def _apply_attendance_fix(db, item, d, actor):
    from .people_leave import apply_fix
    return apply_fix(db, item, d, actor)


def _apply_leave_adjust(db, item, d, actor):
    from .people_leave import apply_adjust
    return apply_adjust(db, item, d, actor)


_APPLY = {TEAM_TYPE: _apply_team,
          PROFILE_TYPE: _apply_profile, JOB_TYPE: _apply_job, STATES_TYPE: _apply_states, LEAVE_POLICY_TYPE: _apply_leave_policy,
          LEAVE_REQUEST_TYPE: _apply_leave_request, LEAVE_ADJUST_TYPE: _apply_leave_adjust,
          ATTENDANCE_FIX_TYPE: _apply_attendance_fix}


def year_of(value):
    try:
        return int(value) if value else dt.date.fromisoformat(_today()).year
    except (TypeError, ValueError):
        raise ValueError('A year is a number like 2027') from None
