"""When a task reminder is for. Pure: no database, no web.

A reminder is kept as short text, either counted from the task's due date ("1 day before, 09:00", "On the due date, 18:00")
or on a fixed day ("2030-06-01 08:00"). A reminder without a time is for 9 in the morning, studio time.
"""
from __future__ import annotations

import datetime as dt
import re

DEFAULT_TIME = dt.time(9, 0)
_TIME = r'(?:[\s,T]+(?:at\s+)?(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<half>am|pm)?)?'
_FIXED = re.compile(r'(?P<day>\d{4}-\d{2}-\d{2})' + _TIME, re.IGNORECASE)
_BEFORE = re.compile(r'(?P<count>\d{1,3})\s+(?P<unit>day|week)s?\s+before(?:\s+(?:it is due|due|the due date))?' + _TIME, re.IGNORECASE)
_ON_DAY = re.compile(r'on\s+the\s+(?:due\s+)?(?:day|date)' + _TIME, re.IGNORECASE)


def _time(match):
    if match['hour'] is None:
        return DEFAULT_TIME
    hour, half = int(match['hour']), (match['half'] or '').lower()
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == 'pm' else 0)
    try:
        return dt.time(hour, int(match['minute'] or 0))
    except ValueError:
        return None


def parse(when):
    """{'day': date or None, 'days_before': n or None, 'time': time}, or None when the text is not a day anyone can read."""
    text = str(when or '').strip()
    fixed, before, on_day = _FIXED.fullmatch(text), _BEFORE.fullmatch(text), _ON_DAY.fullmatch(text)
    match = fixed or before or on_day
    clock = _time(match) if match else None
    if clock is None:
        return None
    if fixed:
        try:
            return {'day': dt.date.fromisoformat(fixed['day']), 'days_before': None, 'time': clock}
        except ValueError:
            return None
    days = int(before['count']) * (7 if before['unit'].lower() == 'week' else 1) if before else 0
    return {'day': None, 'days_before': days, 'time': clock}


def fire_at(when, due_date):
    """The studio's local date and time a reminder goes out, or None when it has none (unreadable, or no due date to count from)."""
    rule = parse(when)
    if rule is None:
        return None
    day = rule['day']
    if day is None:
        try:
            day = dt.date.fromisoformat(str(due_date or '')[:10]) - dt.timedelta(days=rule['days_before'])
        except (ValueError, OverflowError):
            return None
    return dt.datetime.combine(day, rule['time'])


def problem(when, due_date):
    """Why this reminder could never be sent, in plain words, or '' when it is fine."""
    rule = parse(when)
    if rule is None:
        return f'StudioOS cannot read the reminder "{when}". Use "1 day before, 09:00", "On the due date, 09:00" or a day like "2030-06-01 09:00".'
    if rule['day'] is None and not due_date:
        return 'Add a due date first, or choose a fixed day for the reminder: this one counts back from the due date.'
    return ''


def moved(reminders, days):
    """The reminders of the next copy of a repeating task: a fixed day moves on with it, the others already follow the due date."""
    out = []
    for item in reminders or []:
        item = dict(item) if isinstance(item, dict) else {'when': str(item), 'note': ''}
        rule = parse(item.get('when'))
        if rule and rule['day']:
            day = rule['day'] + dt.timedelta(days=days)
            item['when'] = f"{day.isoformat()} {rule['time'].strftime('%H:%M')}"
        out.append(item)
    return out
