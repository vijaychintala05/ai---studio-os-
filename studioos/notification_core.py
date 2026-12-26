"""v0.31 notification core (R1): pure rules for when an alert is shown, which channel it uses and what a lock-screen title may say.

No database here. Quiet hours are read in the studio's time zone (the Studio time zone setting, default India),
the same zone the books and screens use. Everything is stored in UTC.
Fictional data only in tests. Rules in this file come from the reminders plan (4 Dec 2026).
"""
from __future__ import annotations

import datetime as dt
import re

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

URGENCIES = ('normal', 'needs_action', 'urgent')
CHANNELS = ('inbox', 'push')

DEFAULT_QUIET_START = 21   # 9 pm IST
DEFAULT_QUIET_END = 7      # 7 am IST

TITLE_MAX = 60

# Anything that looks like money or a long number. Titles show on a phone's lock screen before sign-in.
# Four or more digits in a row are treated as an amount too, so "Project 4" passes but "24000" does not.
_MONEY_PATTERN = re.compile(r'₹|\bRs\b\.?|\bINR\b|\d{1,3}(?:,\d{2,3})+|\d{4,}', re.IGNORECASE)


def _ist(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        raise ValueError('Times must include a timezone')
    from .time_rules import studio_zone
    return value.astimezone(studio_zone())


def check_quiet_hours(start, end) -> None:
    """Quiet hours are whole hours from 0 to 23. The same start and end means no quiet hours (the bell says so)."""
    for name, hour in (('start', start), ('end', end)):
        if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
            raise ValueError(f'Quiet hours {name} must be a whole hour from 0 to 23')


def is_quiet(when: dt.datetime, start: int, end: int) -> bool:
    """True when the studio-time hour of `when` is inside the quiet window. A window may cross midnight (21 to 7)."""
    hour = _ist(when).hour
    if start == end:
        return False
    if start > end:                      # crosses midnight, e.g. 21 to 7
        return hour >= start or hour < end
    return start <= hour < end           # same day, e.g. 13 to 15


def plan_delivery(urgency: str, now: dt.datetime, quiet_start: int, quiet_end: int) -> tuple[dt.datetime, bool]:
    """Return (deliver_at in UTC, held). Only Urgent breaks quiet hours; Normal and Needs-action wait until quiet_end."""
    if urgency not in URGENCIES:
        raise ValueError(f'urgency must be one of {", ".join(URGENCIES)}')
    if urgency == 'urgent' or not is_quiet(now, quiet_start, quiet_end):
        return now, False
    local = _ist(now)
    wake = local.replace(hour=quiet_end, minute=0, second=0, microsecond=0)
    if wake <= local:
        wake += dt.timedelta(days=1)
    return wake.astimezone(dt.timezone.utc), True


def channel_for(urgency: str, push_ready: bool) -> str:
    """One event, one channel. Push is used only for Needs-action and Urgent, and only once push is built and working."""
    if urgency not in URGENCIES:
        raise ValueError(f'urgency must be one of {", ".join(URGENCIES)}')
    if push_ready and urgency in ('needs_action', 'urgent'):
        return 'push'
    return 'inbox'


def has_amount(text: str) -> bool:
    """True when the text looks like it holds money or a long number (the test the lock-screen title rule uses)."""
    return bool(_MONEY_PATTERN.search(text or ''))


# A year (2027) and a number that is part of a code (T00043, PO-1204) are not amounts.
_SPOKEN_MONEY = re.compile(r'₹|\bRs\b\.?|\bINR\b|\brupees?\b|\b(?:lakhs?|crores?)\b|\d{1,3}(?:,\d{2,3})+|'
                           r'(?<![A-Za-z0-9])(?<![A-Za-z][-/#])(?!(?:19|20)\d\d(?!\d|\s*/-))\d{4,}', re.IGNORECASE)


def names_amount(text: str) -> bool:
    """True when an email or calendar line names money. Used for people who may not see amounts, whose own tasks may still carry
    a year or a code in their name; the lock-screen title rule above stays stricter."""
    return bool(_SPOKEN_MONEY.search(text or ''))


def lock_screen_title_problems(title: str) -> list[str]:
    """Plain-English reasons a title cannot be used on a lock screen. An empty list means the title is fine."""
    text = (title or '').strip()
    if not text:
        return ['Give the title a few words.']
    problems = []
    if len(text) > TITLE_MAX:
        problems.append(f'Keep the title under {TITLE_MAX} characters.')
    if _MONEY_PATTERN.search(text):
        problems.append('Keep amounts and numbers out of the title: it shows on the lock screen before sign-in.')
    return problems
