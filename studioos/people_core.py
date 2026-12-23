"""People tab rules, pure logic (no database, no web). Plain-English refusals as ValueError.

The one list of Indian states and union territories, employment types and statuses lives here; the screens, the
API and the ticket rules all read it. Nothing here holds a firm's own values: which states the firm employs people
in and its leave policy are the owner's to give (owner decisions 5 and 7), so both start empty.
"""
from __future__ import annotations

import datetime as dt
import re

from . import time_rules_core as time_core

# States and union territories of India by their two-letter vehicle-registration code (the common short form).
INDIA_STATES = {
    'AN': 'Andaman and Nicobar Islands', 'AP': 'Andhra Pradesh', 'AR': 'Arunachal Pradesh', 'AS': 'Assam', 'BR': 'Bihar',
    'CH': 'Chandigarh', 'CG': 'Chhattisgarh', 'DD': 'Dadra and Nagar Haveli and Daman and Diu', 'DL': 'Delhi', 'GA': 'Goa',
    'GJ': 'Gujarat', 'HR': 'Haryana', 'HP': 'Himachal Pradesh', 'JK': 'Jammu and Kashmir', 'JH': 'Jharkhand',
    'KA': 'Karnataka', 'KL': 'Kerala', 'LA': 'Ladakh', 'LD': 'Lakshadweep', 'MP': 'Madhya Pradesh', 'MH': 'Maharashtra',
    'MN': 'Manipur', 'ML': 'Meghalaya', 'MZ': 'Mizoram', 'NL': 'Nagaland', 'OD': 'Odisha', 'PY': 'Puducherry',
    'PB': 'Punjab', 'RJ': 'Rajasthan', 'SK': 'Sikkim', 'TN': 'Tamil Nadu', 'TS': 'Telangana', 'TR': 'Tripura',
    'UP': 'Uttar Pradesh', 'UK': 'Uttarakhand', 'WB': 'West Bengal',
}
EMPLOYMENT_TYPES = {'permanent': 'Permanent', 'probation': 'On probation', 'fixed_term': 'Fixed term', 'intern': 'Intern',
                    'consultant': 'Consultant'}
STATUSES = {'active': 'Working', 'on_notice': 'On notice', 'exited': 'Left the firm'}
MAX_LEAVE_TYPES = 12


def check_text(value, what, low, high):
    """A trimmed text of low..high characters, or ValueError."""
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        raise ValueError(f'{what} must be {low} to {high} characters' if low else f'{what} is at most {high} characters')
    return value.strip()


def check_states(codes):
    """The firm's states: a list of known codes, each once. Empty is allowed (nothing chosen yet)."""
    if not isinstance(codes, list) or any(not isinstance(c, str) or c not in INDIA_STATES for c in codes):
        raise ValueError('Choose states from the list of Indian states and union territories')
    if len(set(codes)) != len(codes):
        raise ValueError('Each state is listed once')
    return sorted(codes)


def check_leave_types(types):
    """A year's leave types: [{'name', 'yearly_days', 'carry_forward_max'}]. Days are whole days; no carry-forward limit
    is written as None. Returns the cleaned list."""
    if not isinstance(types, list) or not 1 <= len(types) <= MAX_LEAVE_TYPES:
        raise ValueError(f'A leave policy has 1 to {MAX_LEAVE_TYPES} leave types')
    out, seen = [], set()
    for t in types:
        if not isinstance(t, dict) or set(t) - {'name', 'yearly_days', 'carry_forward_max'}:
            raise ValueError('Each leave type has a name, days a year and a carry-forward limit')
        name = check_text(t.get('name'), 'A leave type name', 2, 40)
        if name.casefold() in seen:
            raise ValueError(f'{name} is listed twice')
        seen.add(name.casefold())
        days = t.get('yearly_days')
        if type(days) is not int or not 0 <= days <= 365:
            raise ValueError(f'Days a year for {name} must be a whole number from 0 to 365')
        carry = t.get('carry_forward_max')
        if carry is not None and (type(carry) is not int or not 0 <= carry <= 365):
            raise ValueError(f'The carry-forward limit for {name} must be a whole number from 0 to 365, or left empty')
        out.append({'name': name, 'yearly_days': days, 'carry_forward_max': carry})
    return out


def manager_chain_has(managers, start, target):
    """True when target appears walking up from start. managers: {person_id: manager_id or None}. Stops on a loop."""
    seen, current = set(), start
    while current is not None and current not in seen:
        if current == target:
            return True
        seen.add(current)
        current = managers.get(current)
    return False


def working_days_between(start, end, *, off_weekdays, full_holidays, half_holidays):
    """Working days from start to end, both included: weekly offs and full holidays take a day, a half holiday half a
    day. A holiday that falls on a weekly off takes nothing more. Returns a float."""
    total = 0.0
    for d in time_core.date_range(start, end):
        if d.weekday() in off_weekdays:
            continue
        iso = d.isoformat()
        if iso in full_holidays:
            continue
        total += 0.5 if iso in half_holidays else 1.0
    return total


def calendar_days(year, *, off_weekdays, full_holidays, half_holidays):
    """Working days in a year by the work calendar."""
    return working_days_between(dt.date(year, 1, 1), dt.date(year, 12, 31), off_weekdays=off_weekdays,
                                full_holidays=full_holidays, half_holidays=half_holidays)


def productive_month_minutes(*, working_days, leave_days, daily_minutes):
    """Minutes a person is really available in an average month: (working days - paid leave days) x minutes a day / 12."""
    days = max(0.0, working_days - leave_days)
    return round(days * daily_minutes / 12)


def cost_per_productive_hour(monthly_salary_paise, productive_minutes):
    """Whole paise per productive hour, rounded half up. None when there are no productive minutes."""
    if not productive_minutes or productive_minutes <= 0:
        return None
    return (monthly_salary_paise * 60 * 2 + productive_minutes) // (productive_minutes * 2)


# ------------------------------------------------------------------ a person's own working days (part-time staff)

WEEKDAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
_CLOCK = re.compile(r'([01]\d|2[0-3]):[0-5]\d')
_WEEK_DAY = re.compile(r'(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d\d:\d\d)-(\d\d:\d\d)')
_WEEK_LATE = re.compile(r'late after (\d{1,3}) min')


def clock_time(value, what):
    """A time of day written 24-hour, like 09:30, or ValueError."""
    if not isinstance(value, str) or not _CLOCK.fullmatch(value.strip()):
        raise ValueError(f'{what} is a time like 09:30')
    return value.strip()


def work_week(text):
    """Read "Mon 10:00-14:00, Wed 10:00-14:00, late after 30 min" as {'days': {0: ('10:00', '14:00'), ...}, 'late_after': 30}.
    It is kept as this one readable line, so an approver sees exactly what they approve."""
    parts = [p.strip() for p in str(text or '').split(',') if p.strip()]
    days, late = {}, None
    for part in parts:
        day, minutes = _WEEK_DAY.fullmatch(part), _WEEK_LATE.fullmatch(part)
        if minutes and late is None:
            late = int(minutes.group(1))
        elif day and WEEKDAYS.index(day.group(1)) not in days:
            start, end = clock_time(day.group(2), 'The start time'), clock_time(day.group(3), 'The end time')
            if end <= start:
                raise ValueError(f'On {day.group(1)} the day must end after it starts')
            days[WEEKDAYS.index(day.group(1))] = (start, end)
        else:
            raise ValueError('Working days are written like "Mon 10:00-14:00, Wed 10:00-14:00, late after 30 min"')
    if not days:
        raise ValueError('Choose at least one working day')
    late = 30 if late is None else late
    if late > 240:
        raise ValueError('Late starts at most 240 minutes after the start')
    return {'days': dict(sorted(days.items())), 'late_after': late}


def work_week_text(week):
    return ', '.join(f'{WEEKDAYS[d]} {a}-{b}' for d, (a, b) in week['days'].items()) + f', late after {week["late_after"]} min'
