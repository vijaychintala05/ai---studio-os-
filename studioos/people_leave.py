"""People tab, phase 2: leave on the year's leave policy, comp-off and the daily attendance status.

A leave request is a ticket item (REQUEST_TYPE) that a manager or the owner approves; saving it writes one approved
leave_requests row naming the policy's leave type. A balance is never stored. It is worked out each time from:
  the year's days in the policy
  + the days carried in from last year (each type's carry-forward limit; 0 means nothing carries)
  + what the owner typed in on purpose (people_leave_adjustments: an opening balance or a correction)
  + for comp-off, a day earned for each weekly off or holiday with approved time (half a day for half the hours)
  - the days taken by approved leave, and the days asked for in requests still waiting for a decision.
Loss of pay has no balance. The policy's monthly limit counts every paid type in the policy, approved and waiting, except
sick leave (owner's rule, 13 Dec 2026: nobody can plan being ill), comp-off and loss of pay.

Days are counted in half days inside this module so sums never drift; readers get days (half days / 2).

Phase 3 (schema v92):
- Half-day leave: a one-day request may be for the first or second half of a working day. It counts half a day, and
  time can still be logged that day for the other half.
- Pro-rating: a person who joined during the year (users.joining_date) gets the year's days for the months they work,
  counting the joining month when they joined by the 15th, rounded down to half a day. Carry-forward and later years
  are unchanged.
- Comp-off expiry: when the year's policy sets comp_off_expiry_days, a comp-off day must be used on or after the day it
  was earned and within that many days, or it lapses. The oldest comp-off is used first. Days the owner typed in do
  not lapse.
- Attendance fixes (FIX_TYPE): when the time log does not tell the truth about a working day (forgot to log a site
  day, or was absent without leave), the person or a manager asks for a fix, and a manager or the owner approves it
  (never their own). The latest fix for a day shows in attendance.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from . import people_core as core
from . import people_rules as rules
from . import time_rules_core as time_core
from .db import ApprovalTicket, ApprovalTicketItem, User
from .people_models import AttendanceCorrection, LeaveAdjustment, LeavePolicy
from .roles import ADMIN_ONLY, PEOPLE_EDIT_ROLES, PEOPLE_INSIGHT_ROLES

REQUEST_TYPE = rules.LEAVE_REQUEST_TYPE
ADJUST_TYPE = rules.LEAVE_ADJUST_TYPE
COMP_OFF = 'Comp-off'
LOSS_OF_PAY = 'Loss of pay'
BUILT_IN = (COMP_OFF, LOSS_OF_PAY)
APPROVER_ROLES = PEOPLE_INSIGHT_ROLES          # the owner and managers decide leave
_OPEN_TICKET = ('committed', 'reversed', 'rejected')
_MAX_YEARS_BACK = 10
HALVES = {'first': 'first half', 'second': 'second half'}
FIX_TYPE = rules.ATTENDANCE_FIX_TYPE
FIX_STATUSES = {'present': 'Present', 'half_day': 'Present half the day', 'absent': 'Absent'}
FIX_DAYS_BACK = 62                             # a fix is for a day in about the last two months, before payroll moves on


def in_monthly_limit(name):
    """Sick leave stays outside the monthly limit (owner's rule); every other policy type counts."""
    return not str(name or '').casefold().startswith('sick')


def days(half):
    return half / 2


def month_name(ym):
    return dt.date.fromisoformat(ym + '-01').strftime('%B %Y')


# ------------------------------------------------------------------ the calendar a person works on

def day_weights(db, start, end, state, user_id=None):
    """{ISO date: half days of work} from start to end (dates): 2 on a working day, 1 on a half holiday, 0 when off.
    With user_id, a person with their own working days (part-time) is off on their other days."""
    from .time_rules import week_off
    off = week_off(db)
    listed = rules.holidays_for(db, start.isoformat(), end.isoformat(), state)
    full = {h.holiday_date for h in listed if not h.half_day}
    half = {h.holiday_date for h in listed if h.half_day}
    works = rules.own_days(db, user_id) if user_id is not None else lambda d: None
    out = {}
    for d in time_core.date_range(start, end):
        iso, mine = d.isoformat(), works(d)
        out[iso] = 0 if (d.weekday() in off if mine is None else not mine) or iso in full else 1 if iso in half else 2
    return out


def _state(db, user_id):
    return rules.work_state_of(db, user_id)


# ------------------------------------------------------------------ what a person has used and asked for

def policy_row(db, year):
    return db.scalars(select(LeavePolicy).where(LeavePolicy.year == year).order_by(LeavePolicy.id.desc())).first()


def monthly_limit(db, year):
    row = policy_row(db, year)
    return row.monthly_limit if row else None


def comp_off_expiry_days(db, year):
    row = policy_row(db, year)
    return row.comp_off_expiry_days if row else None


def joined_on(db, user_id):
    """The day a person joined, from their login's joining date, or None when it is empty or not a date."""
    user = db.get(User, user_id)
    try:
        return dt.date.fromisoformat(str(user.joining_date or '')[:10]) if user else None
    except ValueError:
        return None


def yearly_half(db, user_id, year, yearly_days):
    """Half days of a policy type for the year, pro-rated for a person who joined during it (owner's rule: months
    worked, the joining month counting when they joined by the 15th, rounded down to half a day)."""
    full = yearly_days * 2
    joined = joined_on(db, user_id)
    if joined is None or joined.year < year:
        return full
    if joined.year > year:
        return 0
    months = 12 - joined.month + (1 if joined.day <= 15 else 0)
    return (full * months) // 12


def _approved(db, user_id, year):
    from .work_mgmt_models import LeaveRequest
    first, last = f'{year:04d}-01-01', f'{year:04d}-12-31'
    return list(db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == user_id, LeaveRequest.status == 'approved',
                                                      LeaveRequest.to_date >= first, LeaveRequest.from_date <= last)
                           .order_by(LeaveRequest.from_date, LeaveRequest.id)))


def waiting(db, user_id=None, exclude_item_id=None):
    """Leave requests not yet decided: (item, ticket) for items in tickets that are not saved, undone or rejected."""
    q = (select(ApprovalTicketItem, ApprovalTicket).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id)
         .where(ApprovalTicketItem.item_type == REQUEST_TYPE, ApprovalTicketItem.status.in_(('pending', 'approved', 'returned')),
                ApprovalTicket.status.notin_(_OPEN_TICKET)).order_by(ApprovalTicketItem.id))
    out = []
    for item, ticket in db.execute(q).all():
        d = item.after_data if isinstance(item.after_data, dict) else {}
        if exclude_item_id is not None and item.id == exclude_item_id:
            continue
        if user_id is not None and d.get('user_id') != user_id:
            continue
        out.append((item, ticket))
    return out


def _spans(db, user_id, year, exclude_item_id=None):
    """Every leave of the person touching the year: (from, to, type, 'approved' | 'waiting', half day or None)."""
    out = [(r.from_date, r.to_date, r.leave_type, 'approved', r.half_day) for r in _approved(db, user_id, year)]
    for item, _t in waiting(db, user_id, exclude_item_id):
        d = item.after_data
        if str(d.get('from_date', '')) <= f'{year:04d}-12-31' and str(d.get('to_date', '')) >= f'{year:04d}-01-01':
            out.append((d['from_date'], d['to_date'], d.get('leave_type'), 'waiting', d.get('half_day')))
    return out


def _span_days(db, user_id, spans, year):
    """[(ISO date, half days, type, how)] for every leave day in the year, half-day leave counting at most 1."""
    state = _state(db, user_id)
    lo, hi = dt.date(year, 1, 1), dt.date(year, 12, 31)
    out = []
    for a, b, kind, how, half in spans:
        try:
            start, end = max(dt.date.fromisoformat(a), lo), min(dt.date.fromisoformat(b), hi)
        except (TypeError, ValueError):
            continue
        if end < start:
            continue
        for iso, w in day_weights(db, start, end, state, user_id).items():
            if w:
                out.append((iso, min(w, 1) if half else w, kind, how))
    return out


def first_half_off(db, user_id, day):
    """True when approved leave covers the first half of that day, so nobody is expected at the start."""
    return any(r.half_day == 'first' and r.from_date == day.isoformat() for r in _approved(db, user_id, day.year))


def days_taken(db, user_id, year):
    """Approved leave days in the year, counted as the leave balance counts them: working days only (no weekly off or
    holiday), a half holiday or half-day leave as half a day. The People page shows this, so both say the same."""
    spans = [(r.from_date, r.to_date, r.leave_type, 'approved', r.half_day) for r in _approved(db, user_id, year)]
    return days(sum(w for _iso, w, _kind, _how in _span_days(db, user_id, spans, year)))


def _weighted(db, user_id, spans, year):
    """{(type, how): half days in the year}, and {(YYYY-MM, type): half days} per month."""
    by_type, by_month_type = {}, {}
    for iso, w, kind, how in _span_days(db, user_id, spans, year):
        by_type[(kind, how)] = by_type.get((kind, how), 0) + w
        by_month_type[(iso[:7], kind)] = by_month_type.get((iso[:7], kind), 0) + w
    return by_type, by_month_type


def comp_off_earned(db, user_id, year):
    """Half days of comp-off earned: approved time on a weekly off or full holiday at the person's place of work.
    A full working day of time earns a day; half of it earns half a day."""
    from .time_models import TimeEntry
    from .time_rules import week_off
    user = db.get(User, user_id)
    if user is None:
        return 0, []
    job = rules.current_job(db, user)
    daily = rules.daily_minutes_of(db, job)
    off = week_off(db)
    full = {h.holiday_date for h in rules.holidays_for(db, f'{year:04d}-01-01', f'{year:04d}-12-31', job['work_state'])
            if not h.half_day}
    rows = db.execute(select(TimeEntry.work_date, func.sum(TimeEntry.minutes)).where(
        TimeEntry.user_id == user_id, TimeEntry.status == 'approved', TimeEntry.work_date >= f'{year:04d}-01-01',
        TimeEntry.work_date <= f'{year:04d}-12-31').group_by(TimeEntry.work_date)).all()
    total, earned_on = 0, []
    for day, minutes in rows:
        try:
            weekday = dt.date.fromisoformat(day).weekday()
        except (TypeError, ValueError):
            continue
        if weekday not in off and day not in full:
            continue
        got = 2 if minutes >= daily else 1 if minutes * 2 >= daily else 0
        if got:
            total += got
            earned_on.append({'date': day, 'minutes': int(minutes), 'days': days(got)})
    return total, earned_on


def comp_off_ledger(db, user_id, year, spans, today=None):
    """How the comp-off earned in a year is used, oldest first, under the year's expiry rule.
    Returns {'expiry_days', 'expired', 'uncovered', 'expiring'} in half days; 'expiring' lists unused comp-off that
    lapses within 14 days. With no expiry rule nothing lapses and any earned day covers any comp-off leave."""
    from .time_rules import studio_today
    today = (today or studio_today()).isoformat()
    expiry = comp_off_expiry_days(db, year)
    _total, earned_on = comp_off_earned(db, user_id, year)
    units = []
    for e in sorted(earned_on, key=lambda e: e['date']):
        lapses = (dt.date.fromisoformat(e['date']) + dt.timedelta(days=expiry)).isoformat() if expiry else None
        units.append([e['date'], int(e['days'] * 2), lapses])
    pool = max(0, adjustments(db, user_id, year).get(COMP_OFF, 0))
    uncovered = 0
    for iso, w, kind, _how in sorted(d for d in _span_days(db, user_id, spans, year) if d[2] == COMP_OFF):
        need = w
        for u in units:
            if not need:
                break
            if u[1] and (expiry is None or u[0] <= iso <= u[2]):
                take = min(u[1], need)
                u[1] -= take
                need -= take
        take = min(pool, need)
        pool -= take
        uncovered += need - take
    expired = sum(u[1] for u in units if u[2] is not None and u[2] < today)
    soon = (dt.date.fromisoformat(today) + dt.timedelta(days=14)).isoformat()
    expiring = [{'earned_on': u[0], 'lapses_on': u[2], 'days': days(u[1])} for u in units
                if u[1] and u[2] is not None and today <= u[2] <= soon]
    return {'expiry_days': expiry, 'expired': expired, 'uncovered': uncovered, 'expiring': expiring}


def adjustments(db, user_id, year):
    """{leave type: half days} the owner typed in for the year."""
    out = {}
    for row in db.scalars(select(LeaveAdjustment).where(LeaveAdjustment.user_id == user_id, LeaveAdjustment.year == year)):
        out[row.leave_type] = out.get(row.leave_type, 0) + row.half_days
    return out


def _closing(db, user_id, year, name, depth=0):
    """Half days left of one policy type at the end of a year (approved leave only), never below nothing."""
    policy = rules.leave_policy(db, year)
    kind = next((t for t in policy or [] if t['name'] == name), None)
    if kind is None:
        return 0
    taken, _m = _weighted(db, user_id, [s for s in _spans(db, user_id, year) if s[3] == 'approved' and s[2] == name], year)
    used = sum(taken.values())
    return max(0, yearly_half(db, user_id, year, kind['yearly_days']) + _carried_in(db, user_id, year, name, depth + 1)
               + adjustments(db, user_id, year).get(name, 0) - used)


def _carried_in(db, user_id, year, name, depth=0):
    """Half days of a type carried into a year: what was left last year, up to last year's carry-forward limit."""
    if depth > _MAX_YEARS_BACK:
        return 0
    before = rules.leave_policy(db, year - 1)
    kind = next((t for t in before or [] if t['name'] == name), None)
    if kind is None or kind['carry_forward_max'] == 0:
        return 0
    left = _closing(db, user_id, year - 1, name, depth)
    return left if kind['carry_forward_max'] is None else min(left, kind['carry_forward_max'] * 2)


def balances(db, user_id, year, exclude_item_id=None):
    """One person's leave for a year: a row per policy type, comp-off, loss of pay and leave saved without a type."""
    policy = rules.leave_policy(db, year)
    spans = _spans(db, user_id, year, exclude_item_id)
    used, _m = _weighted(db, user_id, spans, year)
    extra = adjustments(db, user_id, year)
    rows = []
    joined = joined_on(db, user_id)
    for t in policy or []:
        name = t['name']
        carried = _carried_in(db, user_id, year, name)
        yearly = yearly_half(db, user_id, year, t['yearly_days'])
        allowed = yearly + carried + extra.get(name, 0)
        taken, asked = used.get((name, 'approved'), 0), used.get((name, 'waiting'), 0)
        rows.append({'type': name, 'yearly_days': t['yearly_days'], 'this_year_days': days(yearly),
                     'prorated_from': joined.isoformat() if joined and joined.year == year and yearly != t['yearly_days'] * 2 else None,
                     'carried_in': days(carried),
                     'adjusted': days(extra.get(name, 0)), 'allowed': days(allowed), 'taken': days(taken),
                     'waiting': days(asked), 'left': days(allowed - taken - asked), 'has_balance': True,
                     'carry_forward_max': t['carry_forward_max']})
    earned, earned_on = comp_off_earned(db, user_id, year)
    c_taken, c_asked = used.get((COMP_OFF, 'approved'), 0), used.get((COMP_OFF, 'waiting'), 0)
    ledger = comp_off_ledger(db, user_id, year, spans)
    c_allowed = earned + extra.get(COMP_OFF, 0)
    rows.append({'type': COMP_OFF, 'yearly_days': None, 'carried_in': 0, 'adjusted': days(extra.get(COMP_OFF, 0)),
                 'earned': days(earned), 'earned_on': earned_on, 'allowed': days(c_allowed), 'taken': days(c_taken),
                 'waiting': days(c_asked), 'expired': days(ledger['expired']), 'expiring': ledger['expiring'],
                 'expiry_days': ledger['expiry_days'],
                 'left': days(c_allowed - c_taken - c_asked - ledger['expired']), 'has_balance': True,
                 'carry_forward_max': 0})
    rows.append({'type': LOSS_OF_PAY, 'yearly_days': None, 'taken': days(used.get((LOSS_OF_PAY, 'approved'), 0)),
                 'waiting': days(used.get((LOSS_OF_PAY, 'waiting'), 0)), 'has_balance': False})
    other = sum(v for (kind, how), v in used.items() if kind is None and how == 'approved')
    return {'year': year, 'policy_set': policy is not None, 'monthly_limit': monthly_limit(db, year), 'types': rows,
            'other_leave_days': days(other), 'comp_off_expiry_days': comp_off_expiry_days(db, year)}


# ------------------------------------------------------------------ validate and apply

def _actor(db, item):
    return rules._actor(db, item)


def _person(db, d):
    user = rules._person(db, d)
    if not user.active:
        raise ValueError('That person no longer has an active login')
    return user


def day_words(value) -> str:
    from .approval_facts import day_words as words
    return words(value)


def span_words(a, b) -> str:
    return day_words(a) if str(a) == str(b) else f'{day_words(a)} to {day_words(b)}'


def _dates(d):
    a = time_core.parse_date(d.get('from_date'), 'The first day of leave')
    b = time_core.parse_date(d.get('to_date'), 'The last day of leave')
    if b < a:
        raise ValueError('Leave must end on or after the day it starts')
    if a.year != b.year:
        raise ValueError('Ask for leave within one calendar year; split leave over the new year into two requests')
    return a, b


def check_request(db, item, d):
    """Everything a leave request must meet. Returns (person, from, to, half days asked)."""
    from .time_models import TimeEntry
    from .time_rules import leave_dates
    actor = _actor(db, item)
    who = _person(db, d)
    if who.id != actor.id and actor.role not in PEOPLE_EDIT_ROLES:
        raise ValueError('You may ask for leave only for yourself')
    a, b = _dates(d)
    year = a.year
    kind = d.get('leave_type')
    policy = rules.leave_policy(db, year)
    names = [t['name'] for t in policy or []]
    if kind not in (*names, *BUILT_IN):
        if policy is None:
            raise ValueError(f'The owner has not set the leave policy for {year} yet, so only Comp-off or Loss of pay '
                             'can be asked for')
        raise ValueError('Choose one of the leave types: ' + ', '.join((*names, *BUILT_IN)))
    if d.get('reason') is not None:
        core.check_text(d['reason'], 'The reason', 0, 300)
    half = d.get('half_day')
    if half is not None:
        if half not in HALVES:
            raise ValueError('Half-day leave is for the first half or the second half of the day')
        if a != b:
            raise ValueError('Half-day leave is for one day; ask for the other days as full days in a separate request')
    weights = day_weights(db, a, b, _state(db, who.id), who.id)
    if half is not None:
        if weights.get(a.isoformat()) != 2:
            raise ValueError(f'{day_words(a)} is not a full working day, so there is no half day of leave to ask for')
        weights = {a.isoformat(): 1}
    asked = sum(weights.values())
    if not asked:
        raise ValueError('Those days are all weekly offs or holidays, so there is no leave to ask for')
    exclude = getattr(item, 'id', None)
    taken = leave_dates(db, who.id)
    for r in _approved(db, who.id, year):
        if r.half_day is not None and r.from_date <= b.isoformat() and r.to_date >= a.isoformat():
            if half is None or r.half_day == half:
                raise ValueError(f'{who.display_name or who.username} already has half-day leave on {day_words(r.from_date)}')
    for iso, _w in weights.items():
        if iso in taken:
            raise ValueError(f'{who.display_name or who.username} is already on leave on {day_words(iso)}')
    for other, _t in waiting(db, who.id, exclude):
        o = other.after_data
        if half is not None and o.get('half_day') not in (None, half):
            continue                                    # the other half of the same day
        if str(o.get('from_date', '')) <= b.isoformat() and str(o.get('to_date', '')) >= a.isoformat():
            raise ValueError(f'A leave request for {span_words(o["from_date"], o["to_date"])} is already waiting for a decision')
    booked = half is None and db.scalar(select(func.count()).select_from(TimeEntry).where(
        TimeEntry.user_id == who.id, TimeEntry.work_date >= a.isoformat(), TimeEntry.work_date <= b.isoformat(),
        TimeEntry.status.in_(time_core.COUNTED_STATUSES)))
    if booked:
        raise ValueError('Time is already logged on some of those days; send it back or reject it first')
    if kind != LOSS_OF_PAY:
        row = next(r for r in balances(db, who.id, year, exclude)['types'] if r['type'] == kind)
        if row['left'] * 2 < asked:
            raise ValueError(f'Only {row["left"]:g} days of {kind} are left for {year}, and this asks for {days(asked):g}. '
                             'Ask for the rest as Loss of pay')
    if kind == COMP_OFF and comp_off_expiry_days(db, year):
        spans = _spans(db, who.id, year, exclude)
        before = comp_off_ledger(db, who.id, year, spans)['uncovered']
        mine = (a.isoformat(), b.isoformat(), kind, 'waiting', half)
        if comp_off_ledger(db, who.id, year, [*spans, mine])['uncovered'] > before:
            raise ValueError(f'Comp-off is used within {comp_off_expiry_days(db, year)} days of the day it was earned, and '
                             'no comp-off earned before these days is still open for them. Ask for another type or Loss of pay')
    limit = monthly_limit(db, year)
    capped = [n for n in names if in_monthly_limit(n)]
    if limit is not None and kind in capped:
        _u, months = _weighted(db, who.id, _spans(db, who.id, year, exclude), year)
        mine = {}
        for iso, w in weights.items():
            mine[iso[:7]] = mine.get(iso[:7], 0) + w
        for ym, w in sorted(mine.items()):
            already = sum(v for (m, k), v in months.items() if m == ym and k in capped)
            if already + w > limit * 2:
                raise ValueError(f'Paid leave is up to {limit:g} days a month. This would make {days(already + w):g} days '
                                 f'in {month_name(ym)}. Ask for the days over the limit as Loss of pay '
                                 '(sick leave is outside the limit)')
    return who, a, b, asked


def check_adjust(db, item, d):
    actor = _actor(db, item)
    if actor.role not in ADMIN_ONLY:
        raise ValueError('Only the owner may change a leave balance')
    who = rules._person(db, d)
    year = d.get('year')
    if type(year) is not int or not 2000 <= year <= 2100:
        raise ValueError('A balance change is for a year, like 2027')
    names = [t['name'] for t in rules.leave_policy(db, year) or []]
    if d.get('leave_type') not in (*names, COMP_OFF):
        raise ValueError('Choose one of the leave types with a balance: ' + ', '.join((*names, COMP_OFF)))
    value = d.get('days')
    if type(value) not in (int, float) or value != value or value * 2 != int(value * 2) or not value or abs(value) > 365:
        raise ValueError('Days to add or take away are in half days, like 1.5 or -2, and not 0')
    core.check_text(d.get('note') or '', 'A note saying why', 3, 300)
    return who, int(value * 2)


def apply_request(db, item, d, actor):
    from .work_mgmt_models import LeaveRequest
    who, a, b, asked = check_request(db, item, d)
    decider = db.get(User, item.decided_by) if getattr(item, 'decided_by', None) else None
    row = LeaveRequest(user_id=who.id, kind='sick' if d['leave_type'].casefold() == 'sick' else 'leave',
                       from_date=a.isoformat(), to_date=b.isoformat(), reason=(d.get('reason') or '').strip(),
                       status='approved', leave_type=d['leave_type'], reviewed_by=decider.id if decider else None,
                       half_day=d.get('half_day'))
    db.add(row)
    db.flush()
    when = f'on {a}, {HALVES[row.half_day]}' if row.half_day else f'from {a} to {b}'
    return ('leave_requests', row.id, 'create',
            f'{who.display_name or who.username}: {d["leave_type"]} {when} ({days(asked):g} days)')


def apply_adjust(db, item, d, actor):
    who, half = check_adjust(db, item, d)
    row = LeaveAdjustment(user_id=who.id, year=d['year'], leave_type=d['leave_type'], half_days=half,
                          note=d['note'].strip(), created_by=actor)
    db.add(row)
    db.flush()
    return ('leave_adjustment', row.id, 'create',
            f'{who.display_name or who.username}: {d["leave_type"]} {d["year"]} {days(half):+g} days ({row.note})')


def may_approve(db, role, item, user_id):
    """A manager may approve someone else's leave request or attendance fix; the owner may approve any (tickets.can_review)."""
    if role not in APPROVER_ROLES or item is None:
        return False
    data = item.get('after') if isinstance(item, dict) else getattr(item, 'after_data', None)
    return isinstance(data, dict) and data.get('user_id') != user_id


# ------------------------------------------------------------------ attendance fixes

def waiting_fixes(db, user_id=None, exclude_item_id=None):
    """Attendance fixes not yet decided: (item, ticket)."""
    q = (select(ApprovalTicketItem, ApprovalTicket).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id)
         .where(ApprovalTicketItem.item_type == FIX_TYPE, ApprovalTicketItem.status.in_(('pending', 'approved', 'returned')),
                ApprovalTicket.status.notin_(_OPEN_TICKET)).order_by(ApprovalTicketItem.id))
    out = []
    for item, ticket in db.execute(q).all():
        d = item.after_data if isinstance(item.after_data, dict) else {}
        if (exclude_item_id is not None and item.id == exclude_item_id) or (user_id is not None and d.get('user_id') != user_id):
            continue
        out.append((item, ticket))
    return out


def fixes_for(db, user_id, first, last):
    """{ISO date: the latest approved fix} for a person between two ISO dates."""
    out = {}
    for row in db.scalars(select(AttendanceCorrection).where(
            AttendanceCorrection.user_id == user_id, AttendanceCorrection.work_date >= first,
            AttendanceCorrection.work_date <= last).order_by(AttendanceCorrection.id)):
        out[row.work_date] = row
    return out


def check_fix(db, item, d):
    """An attendance fix: the person or a manager asks; it is for a past working day that has no leave on it."""
    from .time_rules import leave_dates, studio_today
    actor = _actor(db, item)
    who = _person(db, d)
    if who.id != actor.id and actor.role not in APPROVER_ROLES:
        raise ValueError('You may ask to fix only your own attendance')
    day = time_core.parse_date(d.get('date'), 'The day to fix')
    today = studio_today()
    if day > today:
        raise ValueError('Attendance can be fixed only for today or a day before it')
    if (today - day).days > FIX_DAYS_BACK:
        raise ValueError(f'Attendance can be fixed for the last {FIX_DAYS_BACK} days only')
    typed = str(d.get('status') or '').strip().casefold()
    d['status'] = next((key for key, words in FIX_STATUSES.items() if typed in (key, words.casefold())), typed)   # the words work as well as the choice
    if d['status'] not in FIX_STATUSES:
        raise ValueError('Mark the day as Present, Present half the day, or Absent')
    core.check_text(d.get('note') or '', 'A note saying what happened', 3, 300)
    iso = day.isoformat()
    if not day_weights(db, day, day, _state(db, who.id), who.id).get(iso):
        raise ValueError(f'{iso} is a weekly off or holiday. Log the time worked instead; it earns comp-off')
    if iso in leave_dates(db, who.id) or any(r.half_day and r.from_date == iso for r in _approved(db, who.id, day.year)):
        raise ValueError(f'{iso} has approved leave. Cancel the leave first if the person was at work')
    for other, _t in waiting_fixes(db, who.id, getattr(item, 'id', None)):
        if other.after_data.get('date') == iso:
            raise ValueError(f'A fix for {iso} is already waiting for a decision')
    return who, iso


def apply_fix(db, item, d, actor):
    who, iso = check_fix(db, item, d)
    row = AttendanceCorrection(user_id=who.id, work_date=iso, status=d['status'], note=d['note'].strip(), created_by=actor)
    db.add(row)
    db.flush()
    return ('attendance_correction', row.id, 'create',
            f'{who.display_name or who.username}: {iso} marked {FIX_STATUSES[row.status].lower()} ({row.note})')


# ------------------------------------------------------------------ attendance

def attendance(db, user, month):
    """The daily status for one month, worked out from the work calendar, approved leave and logged time."""
    from .time_models import TimeEntry
    from .time_rules import studio_today, week_off
    first = dt.date.fromisoformat(month + '-01')
    last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    job = rules.current_job(db, user)
    listed = {h.holiday_date: h for h in rules.holidays_for(db, first.isoformat(), last.isoformat(), job['work_state'])}
    off = week_off(db)
    leave, half_leave = {}, {}
    for r in _approved(db, user.id, first.year):
        name = r.leave_type or ('Sick' if r.kind == 'sick' else 'Leave')
        if r.half_day:
            half_leave[r.from_date] = f'{name}, {HALVES.get(r.half_day, "half day")}'
            continue
        for d in time_core.date_range(dt.date.fromisoformat(r.from_date), dt.date.fromisoformat(r.to_date)):
            leave[d.isoformat()] = name
    from .time_rules import leave_dates
    for iso in leave_dates(db, user.id):
        leave.setdefault(iso, 'Leave')
    minutes = dict(db.execute(select(TimeEntry.work_date, func.sum(TimeEntry.minutes)).where(
        TimeEntry.user_id == user.id, TimeEntry.work_date >= first.isoformat(), TimeEntry.work_date <= last.isoformat(),
        TimeEntry.status.in_(time_core.COUNTED_STATUSES)).group_by(TimeEntry.work_date)).all())
    today = studio_today().isoformat()
    fixes = fixes_for(db, user.id, first.isoformat(), last.isoformat())
    from .attendance import day_rows, one
    works = rules.own_days(db, user.id)
    checkins = {iso: one(*found) for (_uid, iso), found in day_rows(db, first.isoformat(), last.isoformat(), user.id).items()}
    rows, counts = [], {}
    for d in time_core.date_range(first, last):
        iso = d.isoformat()
        h = listed.get(iso)
        logged = int(minutes.get(iso) or 0)
        fix = fixes.get(iso)
        came = checkins.get(iso)
        resting = d.weekday() in off if works(d) is None else not works(d)
        worked = logged or (came is not None and came['state'] == 'approved')
        if iso in leave:
            status, label = 'leave', leave[iso]
        elif iso in half_leave:
            status, label = 'half_leave', 'Half-day leave: ' + half_leave[iso]
        elif fix is not None and not resting and not (h is not None and not h.half_day):
            status, label = fix.status, FIX_STATUSES.get(fix.status, fix.status) + ' (fixed: ' + fix.note + ')'
        elif came is not None and came['state'] == 'waiting':
            status, label = 'waiting', f"Checked in {came['at']}, waiting for approval"
        elif resting:
            status, label = ('off_worked', 'Worked on a weekly off') if worked else ('off', 'Weekly off')
        elif h is not None and not h.half_day:
            status, label = ('off_worked', f'Worked on {h.name}') if worked else ('holiday', h.name)
        elif iso > today:
            status, label = 'future', ''
        elif came is not None and came['state'] == 'approved':
            status, label = 'present', f"Checked in {came['at']}" + (' (late)' if came['late'] else '')
        elif logged:
            status, label = 'present', 'Half day: ' + h.name if h is not None else 'Time logged'
        else:
            status, label = 'no_time', f"Check-in not accepted: {came['reason']}" if came else 'No time logged'
        counts[status] = counts.get(status, 0) + 1
        rows.append({'date': iso, 'weekday': d.strftime('%a'), 'status': status, 'label': label, 'minutes': logged,
                     'can_fix': status in ('present', 'no_time', 'half_day', 'absent') and iso <= today})
    return {'month': month, 'days': rows, 'counts': counts}


def team_calendar(db, viewer, month):
    """Everyone's approved and waiting leave in a month. The type and reason are for the person and managers only."""
    first = dt.date.fromisoformat(month + '-01')
    last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    from .work_mgmt_models import LeaveRequest
    names = {u.id: (u.display_name or u.username) for u in db.scalars(select(User))}
    sees_all = viewer.role in PEOPLE_INSIGHT_ROLES
    out = []
    for r in db.scalars(select(LeaveRequest).where(LeaveRequest.status == 'approved', LeaveRequest.to_date >= first.isoformat(),
                                                   LeaveRequest.from_date <= last.isoformat())
                        .order_by(LeaveRequest.from_date, LeaveRequest.id)):
        mine = r.user_id == viewer.id
        out.append({'user_id': r.user_id, 'name': names.get(r.user_id, ''), 'from_date': r.from_date, 'to_date': r.to_date,
                    'state': 'approved', 'half_day': r.half_day, 'leave_type': (r.leave_type or 'Leave') if mine or sees_all else 'On leave'})
    for item, ticket in waiting(db):
        d = item.after_data
        if str(d.get('to_date', '')) < first.isoformat() or str(d.get('from_date', '')) > last.isoformat():
            continue
        mine = d.get('user_id') == viewer.id
        if not (mine or sees_all):
            continue
        out.append({'user_id': d.get('user_id'), 'name': names.get(d.get('user_id'), ''), 'from_date': d['from_date'],
                    'to_date': d['to_date'], 'state': 'waiting', 'half_day': d.get('half_day'), 'leave_type': d.get('leave_type'), 'ticket_id': ticket.id})
    out.sort(key=lambda r: (r['from_date'], r['name'].casefold()))
    return out


def requests_for(db, viewer):
    """The request inbox: leave waiting for this person's decision, and their own leave requests and staff claims."""
    from .staff_reimbursements import my_claims_history
    names = {u.id: (u.display_name or u.username) for u in db.scalars(select(User))}
    to_decide, mine = [], []
    for item, ticket in waiting(db):
        d = item.after_data
        back = item.status == 'returned'         # sent back: it waits for the person who asked, not for a decision
        row = {'kind': 'leave', 'ticket_id': ticket.id, 'item_id': item.id, 'user_id': d.get('user_id'),
               'name': names.get(d.get('user_id'), ''), 'leave_type': d.get('leave_type'), 'from_date': d.get('from_date'),
               'to_date': d.get('to_date'), 'half_day': d.get('half_day'), 'reason': d.get('reason') or '', 'status': 'returned' if back else 'waiting',
               'note': item.review_note or '' if back else ''}
        if d.get('user_id') == viewer.id or ticket.submitter_id == viewer.id:
            mine.append(row)
        elif not back and (viewer.role in ADMIN_ONLY or may_approve(db, viewer.role, item, viewer.id)):
            to_decide.append(row)
    for item, ticket in waiting_fixes(db):
        d = item.after_data
        back = item.status == 'returned'
        row = {'kind': 'attendance', 'ticket_id': ticket.id, 'item_id': item.id, 'user_id': d.get('user_id'),
               'name': names.get(d.get('user_id'), ''), 'date': d.get('date'), 'fix': FIX_STATUSES.get(d.get('status'), ''),
               'reason': d.get('note') or '', 'status': 'returned' if back else 'waiting', 'note': item.review_note or '' if back else ''}
        if d.get('user_id') == viewer.id or ticket.submitter_id == viewer.id:
            mine.append(row)
        elif not back and (viewer.role in ADMIN_ONLY or may_approve(db, viewer.role, item, viewer.id)):
            to_decide.append(row)
    from .work_mgmt_models import LeaveRequest
    for r in db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == viewer.id).order_by(LeaveRequest.from_date.desc(),
                                                                                              LeaveRequest.id.desc()).limit(30)):
        mine.append({'kind': 'leave', 'leave_id': r.id, 'leave_type': r.leave_type or ('Sick' if r.kind == 'sick' else 'Leave'),
                     'from_date': r.from_date, 'to_date': r.to_date, 'half_day': r.half_day, 'reason': r.reason or '',
                     'status': r.status})
    return {'to_decide': to_decide, 'mine': mine, 'claims': my_claims_history(db, viewer.id)}
