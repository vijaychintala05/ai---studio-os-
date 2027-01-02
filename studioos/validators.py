"""The one place that decides what a valid date, phone number, email address or short text is.

Pure functions with no database and no web imports, so any module (rules, routes, forms) can use them.
Owner decisions (REFACTOR_PLAN.md section 6):
- a date is written YYYY-MM-DD and nothing else (no 20260430, no week dates, no 2026-4-30);
- a phone number is an Indian mobile: 10 digits starting 6-9, with an optional +91 and spaces or dashes; it is stored as the 10 digits.
Amounts are parsed by `amount_text.py`, not here.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata

_DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
_PHONE_CHARS = re.compile(r'[^\d\s\-()+]')   # anything but digits, spaces, dashes, brackets and +
_EMAIL = re.compile(r'[^\s@]+@[^\s@]+\.[^\s@]+')

DAY_FORMAT_HELP = 'YYYY-MM-DD'
PHONE_HELP = 'Enter a valid phone number: 10 digits, with or without +91.'
EMAIL_HELP = 'Enter a valid email address.'


def day_or_none(value) -> dt.date | None:
    """The calendar day for text written exactly YYYY-MM-DD, else None. Surrounding spaces are ignored."""
    if isinstance(value, dt.datetime):
        return None
    if isinstance(value, dt.date):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _DAY.fullmatch(text):
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def typed_day(value) -> dt.date | None:
    """A day as people in India write it, day first (02/01/2027, 2-1-27, 2 Jan 2027), or as YYYY-MM-DD. None when it is no real day."""
    day = day_or_none(value)
    if day or not isinstance(value, str):
        return day
    text = ' '.join(value.replace('.', '/').replace('-', '/').replace(',', ' ').split())
    for form in ('%d/%m/%Y', '%d/%m/%y', '%d %b %Y', '%d %B %Y', '%d/%b/%Y', '%d/%b/%y', '%d/%B/%Y', '%d %b %y', '%Y/%m/%d'):
        try:
            return dt.datetime.strptime(text, form).date()
        except ValueError:
            continue
    return None


def iso_day(value, label: str = 'Date', *, required: bool = True) -> dt.date | None:
    """A real calendar day written YYYY-MM-DD. Blank gives None when not required."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValueError(f'{label} is required.')
        return None
    day = day_or_none(value)
    if day is None:
        raise ValueError(f'{label} must be a real day written as {DAY_FORMAT_HELP}.')
    return day



def phone_digits(value) -> str | None:
    """The 10-digit Indian mobile number inside the text, or None when it is not one.

    Spaces, dashes and brackets are ignored; a leading +91 (or 91 or 0 before ten digits) is dropped."""
    if not isinstance(value, str):
        return None
    # Numbers pasted from a contact card or a website carry marks nobody can see, and long dashes.
    text = re.sub(r'[\u2010-\u2015\u2212]', '-', ''.join(c for c in value if unicodedata.category(c) != 'Cf')).strip()
    if not text or _PHONE_CHARS.search(text):
        return None
    compact = re.sub(r'[\s\-()]', '', text)
    if compact.startswith('+91'):
        compact = compact[3:]
    elif compact.startswith('91') and len(compact) == 12:
        compact = compact[2:]
    elif compact.startswith('0') and len(compact) == 11:
        compact = compact[1:]
    return compact if re.fullmatch(r'[6-9]\d{9}', compact) else None


def phone(value, label: str = 'Phone') -> str:
    digits = phone_digits(value)
    if digits is None:
        raise ValueError(PHONE_HELP)
    return digits


def is_email(value) -> bool:
    return isinstance(value, str) and bool(_EMAIL.fullmatch(value.strip()))


def email(value, label: str = 'Email') -> str:
    if not is_email(value):
        raise ValueError(EMAIL_HELP)
    return value.strip()
