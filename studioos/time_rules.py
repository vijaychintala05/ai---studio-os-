"""v0.18 time and workload on the ticket path. Every change is a ticket item that a person approves; nothing here is
written by a route directly. The person making the change is the one who proposed it (a site engineer proposes their
own time, a manager proposes an approval); the owner approves the ticket.

validate(db, item) raises ValueError in plain English and writes nothing; apply(db, item, actor) re-validates, then writes.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select, true

from . import time_rules_core as core
from .access import can_access_project, can_access_task
from .db import ApprovalTicket, ApprovalTicketItem, Config, Task, TicketRecordEvent, User, add_audit, now
from .form_fields import SALARY_TYPE
from .time_models import CostRate, StaffSalary, TaskEstimate, TimeEntry, TimeEntryLog, WorkHoliday, WorkLeave
from .work_mgmt_models import LeaveRequest

TIME_TYPES = {'time_log', 'time_edit', 'time_submit', 'time_approve', 'time_reject', 'time_send_back', 'leave_record',
              'leave_cancel', 'holiday_add', 'holiday_remove', 'rate_set', 'task_estimate', 'time_setting', SALARY_TYPE}

TIME_FIELDS = {
    'time_log': {'task_id', 'activity', 'work_date', 'minutes', 'note', 'source'},
    'time_edit': {'entry_id', 'minutes', 'note', 'work_date', 'task_id', 'activity'},
    'time_submit': {'entry_id'}, 'time_approve': {'entry_id'},
    'time_reject': {'entry_id', 'reason'}, 'time_send_back': {'entry_id', 'reason'},
    'leave_record': {'user_id', 'start_date', 'end_date', 'kind', 'note'}, 'leave_cancel': {'leave_id', 'source'},
    'holiday_add': {'date', 'name', 'state', 'half_day'}, 'holiday_remove': {'holiday_id'},
    'rate_set': {'user_id', 'rate_paise_per_hour', 'effective_from'},
    'task_estimate': {'task_id', 'minutes'},
    'time_setting': {'key', 'value'},
    SALARY_TYPE: {'user_id', 'monthly_salary_paise', 'effective_from', 'reason'},
}

SETTINGS = {   # key: (default, low, high)
    'time_daily_limit_minutes': (core.DEFAULT_DAILY_LIMIT_MINUTES, 60, 1440),
    'time_weekly_limit_minutes': (core.DEFAULT_WEEKLY_LIMIT_MINUTES, 60, 10080),
    'work_daily_capacity_minutes': (core.DEFAULT_DAILY_CAPACITY_MINUTES, 60, 1440),
    'work_monthly_hours': (core.DEFAULT_MONTHLY_HOURS, 1, 744),    # hours a person works in a month, for salary costs
}
SETTING_LABELS = {   # what the Working time screen calls each setting, so an error names it the same way
    'time_daily_limit_minutes': 'The most time a day',
    'time_weekly_limit_minutes': 'The most time a week',
    'work_daily_capacity_minutes': 'The working time a day',
    'work_monthly_hours': 'The hours worked in a month',
}
from .roles import RATE_ROLES       # everyone else never sees a rate or a cost
from .roles import MANAGE_ROLES, TIME_LOG_ROLES


def studio_zone():
    """The firm's time zone: the one Studio time zone setting (STUDIOOS_TIMEZONE, default India), the same zone the
    Books day uses (chart_of_accounts.local_today). Before this, the time screens used a fixed +5:30 of their own."""
    import os
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(os.getenv('STUDIOOS_TIMEZONE', 'Asia/Kolkata'))
    except Exception:
        return ZoneInfo('Asia/Kolkata')


def studio_now():
    """Now in the firm's time zone, from the one clock (runtime_clock.utc_now)."""
    from .runtime_clock import utc_now
    return utc_now().astimezone(studio_zone())


def studio_today():
    return studio_now().date()


def setting(db, key):
    default = SETTINGS[key][0]
    row = db.get(Config, key)
    try:
        return int(row.value) if row else default
    except (TypeError, ValueError):
        return default


def week_off(db):
    row = db.get(Config, 'work_week_off')
    if not row:
        return set(core.DEFAULT_WEEKLY_OFF)
    try:
        days = {int(x) for x in row.value.split(',') if x.strip() != ''}
    except ValueError:
        return set(core.DEFAULT_WEEKLY_OFF)
    return days if all(0 <= d <= 6 for d in days) else set(core.DEFAULT_WEEKLY_OFF)


def holiday_dates(db, user_id=None):
    """Full days off on the work calendar. With a person: the firm-wide holidays and those of the state they work in
    (people_rules.current_job). Without one: the firm-wide holidays only. A half day is a working day here."""
    q = select(WorkHoliday.holiday_date, WorkHoliday.state).where(WorkHoliday.retired_at.is_(None),
                                                                 WorkHoliday.half_day.isnot(True))
    state = None
    if user_id is not None:
        from .people_rules import work_state_of
        state = work_state_of(db, user_id)
    return {day for day, where in db.execute(q) if where is None or where == state}


def leave_dates(db, user_id):
    out = set()
    for row in db.scalars(select(WorkLeave).where(WorkLeave.user_id == user_id, WorkLeave.retired_at.is_(None))):
        try:
            a, b = core.parse_date(row.start_date), core.parse_date(row.end_date)
        except ValueError:
            continue
        out.update(d.isoformat() for d in core.date_range(a, b))
    # Owner decision D2: leave_requests is the place of record. Older work_leave rows keep counting until they are retired.
    # v92: half-day leave is left out, so the other half of that day can still be logged.
    for row in db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == user_id, LeaveRequest.status == 'approved',
                                                     LeaveRequest.half_day.is_(None))):
        try:
            a, b = core.parse_date(row.from_date), core.parse_date(row.to_date)
        except ValueError:
            continue
        out.update(d.isoformat() for d in core.date_range(a, b))
    return out


def rates_of(db, user_id):
    return [(r.effective_from, r.rate_paise_per_hour) for r in db.scalars(select(CostRate).where(CostRate.user_id == user_id))]


def _minutes(db, user_id, start, end, exclude_id=None):
    q = select(func.coalesce(func.sum(TimeEntry.minutes), 0)).where(
        TimeEntry.user_id == user_id, TimeEntry.work_date >= start, TimeEntry.work_date <= end,
        TimeEntry.status.in_(core.COUNTED_STATUSES))
    if exclude_id:
        q = q.where(TimeEntry.id != exclude_id)
    return int(db.scalar(q) or 0)


def _actor(db, item):
    ticket = db.get(ApprovalTicket, item.ticket_id) if item is not None and item.ticket_id else None
    user = db.get(User, ticket.submitter_id) if ticket and ticket.submitter_id else None
    if not user:
        raise ValueError('The person making this change is not known')
    return user


def _need_roles(user, roles):
    if user.role not in roles:
        raise ValueError('Your role may not make this change')


def _int(d, key):
    if type(d.get(key)) is not int or d[key] <= 0:
        raise ValueError(f'{key} must be a record number')
    return d[key]


def _entry(db, d):
    e = db.get(TimeEntry, _int(d, 'entry_id'))
    if not e:
        raise ValueError('That time entry does not exist')
    return e


def _check_log(db, user, *, task_id, activity, work_date, minutes, exclude_id=None):
    if task_id is not None:
        t = db.get(Task, task_id) if type(task_id) is int else None
        if not t or t.deleted_at or not can_access_task(db, user, t):
            raise ValueError('That task does not exist')
    d = core.parse_date(work_date, 'Work date')
    monday, sunday = core.week_bounds(d)
    core.check_new_entry(
        work_date=work_date, minutes=minutes, today=studio_today(), has_task=task_id is not None, activity=activity,
        off_weekdays=week_off(db), holidays=holiday_dates(db, user.id), leave_days=leave_dates(db, user.id),
        minutes_that_day=_minutes(db, user.id, work_date, work_date, exclude_id),
        minutes_that_week=_minutes(db, user.id, monday.isoformat(), sunday.isoformat(), exclude_id),
        daily_limit=setting(db, 'time_daily_limit_minutes'), weekly_limit=setting(db, 'time_weekly_limit_minutes'))


def check_quick_time(db, item, minutes):
    """The + 30 min and + 2 hrs buttons keep the same daily and weekly limits as Add time. Quick time still waiting for
    approval counts too, or pressing the button often enough would pass the limit one request at a time."""
    from .db import ApprovalTicketItem
    user = _actor(db, item)
    day = studio_today()
    monday, sunday = core.week_bounds(day)
    waiting = sum(int((row.after_data or {}).get('add_time_minutes') or 0) for row in db.scalars(
        select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
            ApprovalTicketItem.item_type == 'update_task', ApprovalTicketItem.status == 'pending', ApprovalTicketItem.id < item.id,
            ApprovalTicket.submitter_id == user.id, ApprovalTicket.status.not_in(['committed', 'reversed', 'rejected']))))
    core.check_new_entry(
        work_date=day.isoformat(), minutes=minutes, today=day, has_task=True, activity=None,
        off_weekdays=(), holidays=(), leave_days=(),     # the button logs on the day itself; only the limits apply
        minutes_that_day=_minutes(db, user.id, day.isoformat(), day.isoformat()) + waiting,
        minutes_that_week=_minutes(db, user.id, monday.isoformat(), sunday.isoformat()) + waiting,
        daily_limit=setting(db, 'time_daily_limit_minutes'), weekly_limit=setting(db, 'time_weekly_limit_minutes'))


def validate(db, item):
    kind, d = item.item_type, item.after_data
    if kind not in TIME_TYPES:
        raise ValueError('Unsupported item type')
    if not isinstance(d, dict) or set(d) - TIME_FIELDS[kind]:
        raise ValueError('Unrecognized ticket data')
    return globals()['_validate_' + kind](db, item, d)


def _validate_time_log(db, item, d):
    user = _actor(db, item)
    _need_roles(user, TIME_LOG_ROLES)
    if d.get('source', 'manual') not in ('manual', 'timer'):
        raise ValueError('source must be manual or timer')
    activity = d.get('activity') or None
    _check_log(db, user, task_id=d.get('task_id'), activity=activity, work_date=d.get('work_date'), minutes=d.get('minutes'))
    if 'note' in d and (not isinstance(d['note'], str) or len(d['note']) > 1000):
        raise ValueError('A note is at most 1000 characters')


def _edit_target(e, d):
    """What an edited entry is logged against: the task or general activity the edit names (one of the two, as when it
    was logged), else the entry's own."""
    if 'task_id' in d or 'activity' in d:
        return d.get('task_id') or None, (d.get('activity') or None)
    return e.task_id, e.activity or None


def _validate_time_edit(db, item, d):
    user, e = _actor(db, item), _entry(db, d)
    if e.user_id != user.id:
        raise ValueError('Only the person who logged the time can edit it')
    core.check_editable(e.status)
    task_id, activity = _edit_target(e, d)
    if 'activity' in d and d['activity'] is not None and not isinstance(d['activity'], str):
        raise ValueError('A general activity needs a name of 2 to 80 characters')
    _check_log(db, user, task_id=task_id, activity=activity, work_date=d.get('work_date', e.work_date),
               minutes=d.get('minutes', e.minutes), exclude_id=e.id)
    if 'note' in d and (not isinstance(d['note'], str) or len(d['note']) > 1000):   # the same limit as when it was logged
        raise ValueError('A note is at most 1000 characters')


def _review(db, item, d, action):
    user, e = _actor(db, item), _entry(db, d)
    return e, core.check_review(entry_status=e.status, entry_user_id=e.user_id, reviewer_id=user.id, reviewer_role=user.role,
                                action=action, reason=d.get('reason', ''))


def _validate_time_submit(db, item, d):
    entry, _ = _review(db, item, d, 'submit')
    last_change = db.scalar(select(TimeEntryLog.created_at).where(
        TimeEntryLog.entry_id == entry.id, TimeEntryLog.action.in_(('edited', 'sent_back')),
    ).order_by(TimeEntryLog.id.desc()).limit(1))
    if last_change and item.created_at:
        changed = last_change.replace(tzinfo=last_change.tzinfo or dt.timezone.utc)
        drafted = item.created_at.replace(tzinfo=item.created_at.tzinfo or dt.timezone.utc)
        if drafted <= changed:
            raise ValueError('This time entry changed after it was submitted. Ask the person to submit it again.')


def _closed_month_check(db, e):
    """Approved staff time is a project cost in Books reports by its work date (operating_totals.staff_time_totals), so
    approving it into a closed month, or taking approved time out of one, would change a month the books have closed."""
    from .db import Project
    from .sales_invoices import assert_period_open
    task = db.get(Task, e.task_id) if e.task_id else None
    project = db.get(Project, task.project_id) if task is not None and task.project_id else None
    if project is not None and project.company_id:
        try:
            assert_period_open(db, project.company_id, e.work_date[:7])
        except ValueError:
            raise ValueError(f'{e.work_date[:7]} is closed in the books for this project\'s company, so time on '
                             f'{e.work_date} cannot change there. Reopen the month first.') from None


def _validate_time_approve(db, item, d):
    e, _ = _review(db, item, d, 'approve')
    _closed_month_check(db, e)
    rate = core.rate_in_force(rates_of(db, e.user_id), e.work_date)
    from .budget_rules import check_time_approval
    check_time_approval(db, e, core.cost_paise(e.minutes, rate))   # v0.21: only when the owner chose to block breaches


def _validate_time_reject(db, item, d):
    _review(db, item, d, 'reject')


def _validate_time_send_back(db, item, d):
    e, _ = _review(db, item, d, 'send_back')
    if e.status == 'approved':
        _closed_month_check(db, e)


def _validate_leave_record(db, item, d):
    user = _actor(db, item)
    who = _int(d, 'user_id')
    if who != user.id:
        _need_roles(user, MANAGE_ROLES)
    if not db.get(User, who):
        raise ValueError('That person does not exist')
    a, b = core.parse_date(d.get('start_date'), 'Start date'), core.parse_date(d.get('end_date'), 'End date')
    if b < a or (b - a).days > 365:
        raise ValueError('Leave must end on or after it starts, and last at most a year')
    if d.get('kind', 'leave') not in core.LEAVE_KINDS:
        raise ValueError('Leave kind must be one of: ' + ', '.join(core.LEAVE_KINDS))
    # Once the owner sets a leave policy for the year, leave goes through People > Leave, the one path that checks the
    # balance, the monthly cap and half days. Leave saved here has no leave type, so it would never come off a balance.
    from .people_rules import leave_policy
    if leave_policy(db, a.year) is not None:
        raise ValueError(f'The leave policy for {a.year} is set, so ask for this leave on People > Leave, where it is '
                         'checked against the balance')
    booked = db.scalar(select(func.count()).select_from(TimeEntry).where(
        TimeEntry.user_id == who, TimeEntry.work_date >= d['start_date'], TimeEntry.work_date <= d['end_date'],
        TimeEntry.status.in_(core.COUNTED_STATUSES)))
    if booked:
        raise ValueError('Time is already logged on some of those days; send it back or reject it first')


def _leave_row(db, d):
    """The leave a cancel names: a leave_requests row (the record now) or an older work_leave row."""
    model = LeaveRequest if d.get('source') == 'leave_requests' else WorkLeave
    return db.get(model, _int(d, 'leave_id'))


def _validate_leave_cancel(db, item, d):
    user = _actor(db, item)
    row = _leave_row(db, d)
    if row is None or getattr(row, 'retired_at', None) or getattr(row, 'status', 'approved') not in ('approved', 'pending'):
        raise ValueError('That leave does not exist or was already cancelled')
    own_id = getattr(item, 'id', None)
    for other in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.item_type == 'leave_cancel',
                                                             ApprovalTicketItem.status == 'pending')):
        data = other.after_data or {}
        if other.id != own_id and data.get('leave_id') == d.get('leave_id') \
                and (data.get('source') or '') == (d.get('source') or ''):
            raise ValueError('A cancellation for this leave is already waiting for a decision')
    if row.user_id != user.id:
        _need_roles(user, MANAGE_ROLES)


def _validate_holiday_add(db, item, d):
    _need_roles(_actor(db, item), MANAGE_ROLES)
    core.parse_date(d.get('date'), 'Holiday date')
    if not isinstance(d.get('name'), str) or not 2 <= len(d['name'].strip()) <= 120:
        raise ValueError('A holiday needs a name')
    state = d.get('state') or None
    if state is not None:
        from .people_rules import firm_states
        if state not in firm_states(db):
            raise ValueError("A state holiday is for one of the states you employ people in. Add the state under People, Work calendar first")
    if 'half_day' in d and type(d['half_day']) is not bool:
        raise ValueError('half_day is yes or no')
    taken = db.scalar(select(func.count()).select_from(WorkHoliday).where(
        WorkHoliday.retired_at.is_(None), WorkHoliday.holiday_date == d['date'],
        (WorkHoliday.state.is_(None) | (WorkHoliday.state == state)) if state else true()))
    if taken:
        raise ValueError('That date is already a holiday')


def _validate_holiday_remove(db, item, d):
    _need_roles(_actor(db, item), MANAGE_ROLES)
    row = db.get(WorkHoliday, _int(d, 'holiday_id'))
    if not row or row.retired_at:
        raise ValueError('That holiday does not exist')


def _validate_rate_set(db, item, d):
    _need_roles(_actor(db, item), MANAGE_ROLES)
    if not db.get(User, _int(d, 'user_id')):
        raise ValueError('That person does not exist')
    if db.scalar(select(func.count()).select_from(StaffSalary).where(StaffSalary.user_id == d['user_id'])):
        # One source: once a person has a pay history, their hourly cost comes only from it.
        raise ValueError("This person's hourly cost comes from their salary. Ask the owner to add a new salary instead")
    core.validate_rate(d.get('rate_paise_per_hour'), d.get('effective_from'))
    if db.scalar(select(func.count()).select_from(CostRate).where(CostRate.user_id == d['user_id'],
                                                                  CostRate.effective_from == d['effective_from'])):
        raise ValueError('A rate with that effective date already exists; use a later date')


def _salary_rate(db, d):
    """The hourly cost a salary gives, at today's hours-in-a-month setting."""
    hours = setting(db, 'work_monthly_hours')
    return core.hourly_cost_from_salary(d.get('monthly_salary_paise'), hours), hours


def _validate_staff_salary_set(db, item, d):
    _need_roles(_actor(db, item), ('admin',))      # owner decision: only the owner sets or sees a salary
    if not db.get(User, _int(d, 'user_id')):
        raise ValueError('That person does not exist')
    rate, _ = _salary_rate(db, d)
    core.validate_rate(rate, d.get('effective_from'))
    if db.scalar(select(func.count()).select_from(CostRate).where(CostRate.user_id == d['user_id'],
                                                                  CostRate.effective_from == d['effective_from'])):
        raise ValueError('A rate with that effective date already exists; use a later date')
    if d.get('reason') is not None and (not isinstance(d['reason'], str) or len(d['reason']) > 300):
        raise ValueError('The reason for a pay change is at most 300 characters')


def salary_of(db, user_id, on=None):
    """The salary in force for a person (owner only): the latest one on or before the date, else None."""
    day = on or studio_today().isoformat()
    row = db.scalars(select(StaffSalary).where(StaffSalary.user_id == user_id, StaffSalary.effective_from <= day)
                     .order_by(StaffSalary.effective_from.desc(), StaffSalary.id.desc())).first()
    if row is None:
        return None
    return {'monthly_salary_paise': row.monthly_salary_paise, 'monthly_hours': row.monthly_hours,
            'hourly_cost_paise': core.hourly_cost_from_salary(row.monthly_salary_paise, row.monthly_hours),
            'effective_from': row.effective_from}


def _validate_task_estimate(db, item, d):
    actor = _actor(db, item)
    _need_roles(actor, ('admin', 'manager', 'architect'))
    t = db.get(Task, _int(d, 'task_id'))
    if not t or t.deleted_at or not can_access_task(db, actor, t):
        raise ValueError('That task does not exist')
    if type(d.get('minutes')) is not int or not 0 < d['minutes'] <= 100_000:
        raise ValueError('An estimate is a whole number of minutes above zero')


def _validate_time_setting(db, item, d):
    _need_roles(_actor(db, item), ('admin',))
    key, value = d.get('key'), d.get('value')
    if key in SETTINGS:
        _, low, high = SETTINGS[key]
        if type(value) is not int or not low <= value <= high:
            if key.endswith('_minutes'):   # kept in minutes, asked for in hours on the Working time screen
                raise ValueError(f'{SETTING_LABELS.get(key, key)} must be from {low / 60:g} to {high / 60:g} hours.')
            raise ValueError(f'{SETTING_LABELS.get(key, key)} must be a whole number from {low} to {high}.')
    elif key == 'work_week_off':
        if not isinstance(value, list) or any(type(x) is not int or not 0 <= x <= 6 for x in value) or len(set(value)) != len(value) or len(value) > 3:
            raise ValueError('Choose up to three different weekly days off.')
    else:
        raise ValueError('Unknown time setting')


# ------------------------------------------------------------------ apply

def apply(db, item, actor):
    validate(db, item)
    entity, entity_id, op = globals()['_apply_' + item.item_type](db, item, item.after_data, actor)
    db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type=entity, entity_id=entity_id, operation=op))
    add_audit(db, 'ticket_commit', entity, entity_id, f'Ticket #{item.ticket_id}, item #{item.id}: {item.item_type}', actor=actor)
    db.flush()
    return {'type': entity, 'id': entity_id, 'item_id': item.id}


def _log(db, item, entry, action, actor, reason=''):
    db.add(TimeEntryLog(entry_id=entry.id, action=action, actor=actor, reason=reason, ticket_id=item.ticket_id))


def stop_timers_on(db, task, item, actor):
    """A finished task takes no more time: a timer still running on it stops, and what it measured goes to that person's
    My time as a draft. Time over the daily limit is not guessed at; the timer only stops."""
    from .time_models import TimerRun
    for run in db.scalars(select(TimerRun).where(TimerRun.task_id == task.id, TimerRun.stopped_at.is_(None), TimerRun.discarded.is_(False))):
        run.stopped_at = now()
        started = run.started_at if run.started_at.tzinfo else run.started_at.replace(tzinfo=dt.timezone.utc)
        minutes = max(1, round((run.stopped_at - started).total_seconds() / 60))
        day = started.astimezone(studio_zone()).date().isoformat()
        if _minutes(db, run.user_id, day, day) + minutes > setting(db, 'time_daily_limit_minutes'):
            continue
        entry = TimeEntry(user_id=run.user_id, task_id=task.id, activity='', work_date=day, minutes=minutes,
                          note='Timer stopped when the task was finished', source='timer')
        db.add(entry)
        db.flush()
        _log(db, item, entry, 'logged', actor)


def _apply_time_log(db, item, d, actor):
    user = _actor(db, item)
    e = TimeEntry(user_id=user.id, task_id=d.get('task_id'), activity=(d.get('activity') or '').strip(), work_date=d['work_date'],
                  minutes=d['minutes'], note=d.get('note', ''), source=d.get('source', 'manual'))
    db.add(e)
    db.flush()
    _log(db, item, e, 'logged', actor)
    return 'time_entry', e.id, 'create'


def _apply_time_edit(db, item, d, actor):
    e = _entry(db, d)
    for k in ('minutes', 'note', 'work_date'):
        if k in d:
            setattr(e, k, d[k])
    if 'task_id' in d or 'activity' in d:
        task_id, activity = _edit_target(e, d)
        e.task_id, e.activity = task_id, activity or ''
    e.status = 'draft'
    _log(db, item, e, 'edited', actor)
    return 'time_entry', e.id, 'update'


def _apply_time_submit(db, item, d, actor):
    e = _entry(db, d)
    e.status, e.submitted_at = 'submitted', now()
    _log(db, item, e, 'submitted', actor)
    return 'time_entry', e.id, 'update'


def _apply_time_approve(db, item, d, actor):
    e, user = _entry(db, d), _actor(db, item)
    e.status, e.decided_by, e.decided_at, e.decision_reason = 'approved', user.id, now(), ''
    e.rate_paise_per_hour = core.rate_in_force(rates_of(db, e.user_id), e.work_date)
    e.cost_paise = core.cost_paise(e.minutes, e.rate_paise_per_hour)
    _log(db, item, e, 'approved', actor)
    if e.task_id:
        from .budget_rules import log_breaches
        db.flush()
        log_breaches(db, db.get(Task, e.task_id).project_id)   # v0.21: a breach is logged and waits for an acknowledgement
    return 'time_entry', e.id, 'update'


def _apply_time_reject(db, item, d, actor):
    e, user = _entry(db, d), _actor(db, item)
    e.status, e.decided_by, e.decided_at, e.decision_reason = 'rejected', user.id, now(), d['reason'].strip()
    _log(db, item, e, 'rejected', actor, d['reason'].strip())
    return 'time_entry', e.id, 'update'


def _apply_time_send_back(db, item, d, actor):
    e, user = _entry(db, d), _actor(db, item)
    e.status, e.decided_by, e.decided_at, e.decision_reason = 'draft', user.id, now(), d['reason'].strip()
    e.rate_paise_per_hour = e.cost_paise = None
    _log(db, item, e, 'sent_back', actor, d['reason'].strip())
    return 'time_entry', e.id, 'update'


def _apply_leave_record(db, item, d, actor):
    # D2: new leave goes to leave_requests. The approved ticket is the approval, so it is saved as approved.
    row = LeaveRequest(user_id=d['user_id'], kind=d.get('kind', 'leave'), from_date=d['start_date'], to_date=d['end_date'],
                       reason=d.get('note', ''), status='approved')
    db.add(row)
    db.flush()
    return 'leave_requests', row.id, 'create'


def _apply_leave_cancel(db, item, d, actor):
    row = _leave_row(db, d)
    if isinstance(row, LeaveRequest):
        row.status = 'cancelled'
        return 'leave_requests', row.id, 'update'
    row.retired_at = now()
    return 'work_leave', row.id, 'update'


def _apply_holiday_add(db, item, d, actor):
    row = WorkHoliday(holiday_date=d['date'], name=d['name'].strip(), created_by=actor, state=d.get('state') or None,
                      half_day=bool(d.get('half_day')))
    db.add(row)
    db.flush()
    return 'work_holiday', row.id, 'create'


def _apply_holiday_remove(db, item, d, actor):
    row = db.get(WorkHoliday, d['holiday_id'])
    row.retired_at = now()
    return 'work_holiday', row.id, 'update'


def _apply_rate_set(db, item, d, actor):
    row = CostRate(user_id=d['user_id'], rate_paise_per_hour=d['rate_paise_per_hour'], effective_from=d['effective_from'], created_by=actor)
    db.add(row)
    db.flush()
    return 'cost_rate', row.id, 'create'


def _apply_staff_salary_set(db, item, d, actor):
    rate, hours = _salary_rate(db, d)
    cost = CostRate(user_id=d['user_id'], rate_paise_per_hour=rate, effective_from=d['effective_from'], created_by=actor)
    db.add(cost)
    db.flush()
    row = StaffSalary(user_id=d['user_id'], monthly_salary_paise=d['monthly_salary_paise'], monthly_hours=hours,
                      effective_from=d['effective_from'], cost_rate_id=cost.id, created_by=actor,
                      reason=(d.get('reason') or '').strip() or None)
    db.add(row)
    db.flush()
    return 'staff_salary', row.id, 'create'


def _apply_task_estimate(db, item, d, actor):
    row = db.get(TaskEstimate, d['task_id'])
    if row:
        row.minutes, row.updated_by, row.updated_at = d['minutes'], actor, now()
    else:
        row = TaskEstimate(task_id=d['task_id'], minutes=d['minutes'], updated_by=actor)
        db.add(row)
    task = db.get(Task, d['task_id'])
    if task is not None:
        task.estimated_minutes = d['minutes']   # one estimate: the task panel shows and compares against this one
    return 'task', d['task_id'], 'update'


def _apply_time_setting(db, item, d, actor):
    value = ','.join(str(x) for x in sorted(d['value'])) if d['key'] == 'work_week_off' else str(d['value'])
    row = db.get(Config, d['key'])
    if row:
        row.value = value
    else:
        db.add(Config(key=d['key'], value=value))
    return 'setting', 0, 'update'
