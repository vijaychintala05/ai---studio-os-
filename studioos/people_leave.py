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
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from . import people_core as core
from . import people_rules as rules
from . import time_rules_core as time_core
from .db import ApprovalTicket, ApprovalTicketItem, User
from .people_models import LeaveAdjustment, LeavePolicy
from .roles import ADMIN_ONLY, PEOPLE_EDIT_ROLES, PEOPLE_INSIGHT_ROLES

REQUEST_TYPE = rules.LEAVE_REQUEST_TYPE
ADJUST_TYPE = rules.LEAVE_ADJUST_TYPE
COMP_OFF = 'Comp-off'
LOSS_OF_PAY = 'Loss of pay'
BUILT_IN = (COMP_OFF, LOSS_OF_PAY)
APPROVER_ROLES = PEOPLE_INSIGHT_ROLES          # the owner and managers decide leave
_OPEN_TICKET = ('committed', 'reversed', 'rejected')
_MAX_YEARS_BACK = 10


def in_monthly_limit(name):
    """Sick leave stays outside the monthly limit (owner's rule); every other policy type counts."""
    return not str(name or '').casefold().startswith('sick')


def days(half):
    return half / 2


def month_name(ym):
    return dt.date.fromisoformat(ym + '-01').strftime('%B %Y')


# ------------------------------------------------------------------ the calendar a person works on

def day_weights(db, start, end, state):
    """{ISO date: half days of work} from start to end (dates): 2 on a working day, 1 on a half holiday, 0 when off."""
    from .time_rules import week_off
    off = week_off(db)
    listed = rules.holidays_for(db, start.isoformat(), end.isoformat(), state)
    full = {h.holiday_date for h in listed if not h.half_day}
    half = {h.holiday_date for h in listed if h.half_day}
    out = {}
    for d in time_core.date_range(start, end):
        iso = d.isoformat()
        out[iso] = 0 if d.weekday() in off or iso in full else 1 if iso in half else 2
    return out


def _state(db, user_id):
    return rules.work_state_of(db, user_id)


# ------------------------------------------------------------------ what a person has used and asked for

def policy_row(db, year):
    return db.scalars(select(LeavePolicy).where(LeavePolicy.year == year).order_by(LeavePolicy.id.desc())).first()


def monthly_limit(db, year):
    row = policy_row(db, year)
    return row.monthly_limit if row else None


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
    """Every leave of the person touching the year: (from, to, type, 'approved' | 'waiting')."""
    out = [(r.from_date, r.to_date, r.leave_type, 'approved') for r in _approved(db, user_id, year)]
    for item, _t in waiting(db, user_id, exclude_item_id):
        d = item.after_data
        if str(d.get('from_date', '')) <= f'{year:04d}-12-31' and str(d.get('to_date', '')) >= f'{year:04d}-01-01':
            out.append((d['from_date'], d['to_date'], d.get('leave_type'), 'waiting'))
    return out


def _weighted(db, user_id, spans, year):
    """{(type, how): half days in the year}, and {(YYYY-MM): half days of policy types} per month."""
    state = _state(db, user_id)
    lo, hi = dt.date(year, 1, 1), dt.date(year, 12, 31)
    by_type, by_month_type = {}, {}
    for a, b, kind, how in spans:
        try:
            start, end = max(dt.date.fromisoformat(a), lo), min(dt.date.fromisoformat(b), hi)
        except (TypeError, ValueError):
            continue
        if end < start:
            continue
        for iso, w in day_weights(db, start, end, state).items():
            if w:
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
    return max(0, kind['yearly_days'] * 2 + _carried_in(db, user_id, year, name, depth + 1)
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
    for t in policy or []:
        name = t['name']
        carried = _carried_in(db, user_id, year, name)
        allowed = t['yearly_days'] * 2 + carried + extra.get(name, 0)
        taken, asked = used.get((name, 'approved'), 0), used.get((name, 'waiting'), 0)
        rows.append({'type': name, 'yearly_days': t['yearly_days'], 'carried_in': days(carried),
                     'adjusted': days(extra.get(name, 0)), 'allowed': days(allowed), 'taken': days(taken),
                     'waiting': days(asked), 'left': days(allowed - taken - asked), 'has_balance': True,
                     'carry_forward_max': t['carry_forward_max']})
    earned, earned_on = comp_off_earned(db, user_id, year)
    c_taken, c_asked = used.get((COMP_OFF, 'approved'), 0), used.get((COMP_OFF, 'waiting'), 0)
    c_allowed = earned + extra.get(COMP_OFF, 0)
    rows.append({'type': COMP_OFF, 'yearly_days': None, 'carried_in': 0, 'adjusted': days(extra.get(COMP_OFF, 0)),
                 'earned': days(earned), 'earned_on': earned_on, 'allowed': days(c_allowed), 'taken': days(c_taken),
                 'waiting': days(c_asked), 'left': days(c_allowed - c_taken - c_asked), 'has_balance': True,
                 'carry_forward_max': 0})
    rows.append({'type': LOSS_OF_PAY, 'yearly_days': None, 'taken': days(used.get((LOSS_OF_PAY, 'approved'), 0)),
                 'waiting': days(used.get((LOSS_OF_PAY, 'waiting'), 0)), 'has_balance': False})
    other = sum(v for (kind, how), v in used.items() if kind is None and how == 'approved')
    return {'year': year, 'policy_set': policy is not None, 'monthly_limit': monthly_limit(db, year), 'types': rows,
            'other_leave_days': days(other)}


# ------------------------------------------------------------------ validate and apply

def _actor(db, item):
    return rules._actor(db, item)


def _person(db, d):
    user = rules._person(db, d)
    if not user.active:
        raise ValueError('That person no longer has an active login')
    return user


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
    weights = day_weights(db, a, b, _state(db, who.id))
    asked = sum(weights.values())
    if not asked:
        raise ValueError('Those days are all weekly offs or holidays, so there is no leave to ask for')
    exclude = getattr(item, 'id', None)
    taken = leave_dates(db, who.id)
    for iso, _w in weights.items():
        if iso in taken:
            raise ValueError(f'{who.display_name or who.username} is already on leave on {iso}')
    for other, _t in waiting(db, who.id, exclude):
        o = other.after_data
        if str(o.get('from_date', '')) <= b.isoformat() and str(o.get('to_date', '')) >= a.isoformat():
            raise ValueError(f'A leave request for {o["from_date"]} to {o["to_date"]} is already waiting for a decision')
    booked = db.scalar(select(func.count()).select_from(TimeEntry).where(
        TimeEntry.user_id == who.id, TimeEntry.work_date >= a.isoformat(), TimeEntry.work_date <= b.isoformat(),
        TimeEntry.status.in_(time_core.COUNTED_STATUSES)))
    if booked:
        raise ValueError('Time is already logged on some of those days; send it back or reject it first')
    if kind != LOSS_OF_PAY:
        row = next(r for r in balances(db, who.id, year, exclude)['types'] if r['type'] == kind)
        if row['left'] * 2 < asked:
            raise ValueError(f'Only {row["left"]:g} days of {kind} are left for {year}, and this asks for {days(asked):g}. '
                             'Ask for the rest as Loss of pay')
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
                       status='approved', leave_type=d['leave_type'], reviewed_by=decider.id if decider else None)
    db.add(row)
    db.flush()
    return ('leave_requests', row.id, 'create',
            f'{who.display_name or who.username}: {d["leave_type"]} from {a} to {b} ({days(asked):g} days)')


def apply_adjust(db, item, d, actor):
    who, half = check_adjust(db, item, d)
    row = LeaveAdjustment(user_id=who.id, year=d['year'], leave_type=d['leave_type'], half_days=half,
                          note=d['note'].strip(), created_by=actor)
    db.add(row)
    db.flush()
    return ('leave_adjustment', row.id, 'create',
            f'{who.display_name or who.username}: {d["leave_type"]} {d["year"]} {days(half):+g} days ({row.note})')


def may_approve(db, role, item, user_id):
    """A manager may approve someone else's leave request; the owner may approve any (tickets.can_review)."""
    if role not in APPROVER_ROLES or item is None:
        return False
    data = item.get('after') if isinstance(item, dict) else getattr(item, 'after_data', None)
    return isinstance(data, dict) and data.get('user_id') != user_id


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
    leave = {}
    for r in _approved(db, user.id, first.year):
        for d in time_core.date_range(dt.date.fromisoformat(r.from_date), dt.date.fromisoformat(r.to_date)):
            leave[d.isoformat()] = r.leave_type or ('Sick' if r.kind == 'sick' else 'Leave')
    from .time_rules import leave_dates
    for iso in leave_dates(db, user.id):
        leave.setdefault(iso, 'Leave')
    minutes = dict(db.execute(select(TimeEntry.work_date, func.sum(TimeEntry.minutes)).where(
        TimeEntry.user_id == user.id, TimeEntry.work_date >= first.isoformat(), TimeEntry.work_date <= last.isoformat(),
        TimeEntry.status.in_(time_core.COUNTED_STATUSES)).group_by(TimeEntry.work_date)).all())
    today = studio_today().isoformat()
    rows, counts = [], {}
    for d in time_core.date_range(first, last):
        iso = d.isoformat()
        h = listed.get(iso)
        logged = int(minutes.get(iso) or 0)
        if iso in leave:
            status, label = 'leave', leave[iso]
        elif d.weekday() in off:
            status, label = ('off_worked', 'Worked on a weekly off') if logged else ('off', 'Weekly off')
        elif h is not None and not h.half_day:
            status, label = ('off_worked', f'Worked on {h.name}') if logged else ('holiday', h.name)
        elif iso > today:
            status, label = 'future', ''
        elif logged:
            status, label = 'present', 'Half day: ' + h.name if h is not None else 'Time logged'
        else:
            status, label = 'no_time', 'No time logged'
        counts[status] = counts.get(status, 0) + 1
        rows.append({'date': iso, 'weekday': d.strftime('%a'), 'status': status, 'label': label, 'minutes': logged})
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
                    'state': 'approved', 'leave_type': (r.leave_type or 'Leave') if mine or sees_all else 'On leave'})
    for item, ticket in waiting(db):
        d = item.after_data
        if str(d.get('to_date', '')) < first.isoformat() or str(d.get('from_date', '')) > last.isoformat():
            continue
        mine = d.get('user_id') == viewer.id
        if not (mine or sees_all):
            continue
        out.append({'user_id': d.get('user_id'), 'name': names.get(d.get('user_id'), ''), 'from_date': d['from_date'],
                    'to_date': d['to_date'], 'state': 'waiting', 'leave_type': d.get('leave_type'), 'ticket_id': ticket.id})
    out.sort(key=lambda r: (r['from_date'], r['name'].casefold()))
    return out


def requests_for(db, viewer):
    """The request inbox: leave waiting for this person's decision, and their own leave requests and staff claims."""
    from .staff_reimbursements import my_claims_history
    names = {u.id: (u.display_name or u.username) for u in db.scalars(select(User))}
    to_decide, mine = [], []
    for item, ticket in waiting(db):
        d = item.after_data
        row = {'ticket_id': ticket.id, 'item_id': item.id, 'user_id': d.get('user_id'), 'name': names.get(d.get('user_id'), ''),
               'leave_type': d.get('leave_type'), 'from_date': d.get('from_date'), 'to_date': d.get('to_date'),
               'reason': d.get('reason') or '', 'status': 'waiting'}
        if d.get('user_id') == viewer.id or ticket.submitter_id == viewer.id:
            mine.append(row)
        elif viewer.role in ADMIN_ONLY or may_approve(db, viewer.role, item, viewer.id):
            to_decide.append(row)
    from .work_mgmt_models import LeaveRequest
    for r in db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == viewer.id).order_by(LeaveRequest.from_date.desc(),
                                                                                              LeaveRequest.id.desc()).limit(30)):
        mine.append({'leave_id': r.id, 'leave_type': r.leave_type or ('Sick' if r.kind == 'sick' else 'Leave'),
                     'from_date': r.from_date, 'to_date': r.to_date, 'reason': r.reason or '', 'status': r.status})
    return {'to_decide': to_decide, 'mine': mine, 'claims': my_claims_history(db, viewer.id)}
