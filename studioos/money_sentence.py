"""Amounts and dates as people say them in a money sentence: "1.5 lakh", "50k", "fifty thousand", "on 5 December".

`amounts_in_digits` rewrites every spoken amount as "₹150000", so the one sentence reader (finance_text.read_entry)
only ever meets digits. `spoken_day` finds a day written in words or as 05/12/2026. Pure: standard library only.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

_UNITS = {'hundred': 100, 'k': 1_000, 'thousand': 1_000, 'hazar': 1_000, 'lakh': 100_000, 'lac': 100_000, 'crore': 10_000_000, 'cr': 10_000_000}
_SMALL = {w: n for n, w in enumerate(('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve',
                                      'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen'), 1)}
_TENS = {w: n * 10 for n, w in enumerate(('twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'), 2)}
_WORD = rf'(?:(?:{"|".join(_TENS)})(?:[\s-]+(?:{"|".join(list(_SMALL)[:9])}))?|{"|".join(sorted(_SMALL, key=len, reverse=True))})'
_NUMBER = r'\d[\d,]*(?:\.\d+)?'
_PART = rf'(?:{_NUMBER}\s*(?:crores?|cr|lakhs?|lacs?|thousand|hazar|hundred|k)|{_WORD}[\s-]+(?:crores?|lakhs?|lacs?|thousand|hazar|hundred))\b'
SPOKEN = re.compile(rf'(?<![\w.,/-])(?:(?:₹|rs\.?|inr)\s*)?({_PART}(?:\s+(?:and\s+)?{_PART})*)', re.I)
_ONE_PART = re.compile(rf'({_NUMBER}|{_WORD})[\s-]*(crore|cr|lakh|lac|thousand|hazar|hundred|k)s?\b', re.I)
_BOUGHT = re.compile(r'\b(?:bought|purchased|procured|ordered|supplied|kharida|kharide)\s+$', re.I)
_OTHER_AMOUNT = re.compile(rf'(?<![\w.,/-])(?:{_NUMBER}|{_WORD}\s+(?:hundred|thousand|lakh|crore))', re.I)

_MONTH = (r'(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)')
_DAY = r'(?:0?[1-9]|[12]\d|3[01])'
DAY_WORDS = re.compile(
    rf'\b(?:(?:on|dated)\s+)?((?<![\d,.]){_DAY}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b(?:,?\s+20\d\d\b)?'
    rf'|{_MONTH}\s+{_DAY}(?:st|nd|rd|th)?\b(?![,.]?\d)(?:,?\s+20\d\d\b)?'
    rf'|(?<![\d/.-]){_DAY}[/.-](?:0?[1-9]|1[0-2])[/.-](?:20)?\d\d(?![\d/.-]))', re.I)


def _number(words: str) -> Decimal:
    if words[0].isdigit():
        return Decimal(words.replace(',', ''))
    return Decimal(sum(_TENS.get(w) or _SMALL[w] for w in re.split(r'[\s-]+', words.casefold())))


def _rupees(phrase: str) -> Decimal | None:
    """'1 lakh 50 thousand' -> 150000. None when the parts are not in falling order, or there is less than a paisa."""
    total, last = Decimal(0), None
    for number, unit in _ONE_PART.findall(phrase):
        size = _UNITS[unit.casefold()]
        if last is not None and size >= last:
            return None
        total, last = total + _number(number) * size, size
    return total if total > 0 and total * 100 == int(total * 100) else None


def amounts_in_digits(text: str) -> tuple[str, dict[str, str]]:
    """The text with every spoken amount written as ₹ and digits, and {what was written: what the person said}."""
    said: dict[str, str] = {}

    def swap(m):
        rupees = _rupees(m.group(1))
        if rupees is None:
            return m.group(0)
        if _BOUGHT.search(text[:m.start()]) and _OTHER_AMOUNT.search(text[m.end():]):
            return 'some'          # "bought 2k bricks for 9000": the first number counts bricks
        whole = f'{rupees:.2f}'.removesuffix('.00')
        said[f'₹{whole}'] = m.group(0).strip()
        return f'₹{whole}'

    return SPOKEN.sub(swap, text), said


def spoken_day(text: str, today: dt.date) -> tuple[str, str] | None:
    """(ISO date, the exact words to remove), or None. A day with no year is the latest one that is not after today,
    unless that is more than half a year back: money is written down after it moves."""
    m = DAY_WORDS.search(text)
    if not m:
        return None
    from .chat_forms import parse_date
    from .validators import iso_day
    words = m.group(1)
    found = parse_date(words, today)
    if not found:
        return None
    if not re.search(r'20\d\d|[/.-]\d\d$', words):
        day = iso_day(found)
        try:
            earlier = day.replace(year=day.year - 1)
        except ValueError:                           # 29 February
            earlier = day
        if day > today and (today - earlier).days <= 183:
            found = earlier.isoformat()
    return found, m.group(0)
