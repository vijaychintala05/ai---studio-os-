"""The one strict reader for a plain rupee amount written as digits: 1250, 1,250.5, 1250.50. Returns whole paise.

Owner decision 4 (REFACTOR_PLAN.md): more than two decimals is refused, never rounded. No exponents, no NaN, no floats
read through binary arithmetic. Statement files keep their own wrappers for their extras (Cr/Dr marks, brackets, words
such as lakh); those wrappers hand the bare number to `paise_from_digits`.
Pure: no database and no web imports.
"""
from __future__ import annotations

import re
from decimal import Decimal

_PLAIN = re.compile(r'([+-]?)(\d+)(?:\.(\d*))?')
MAX_PAISE = 10 ** 15


class AmountError(ValueError):
    """`reason` is 'format', 'decimals', 'negative' or 'size', so a caller can word it for its own screen."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def paise_from_digits(value, label: str = 'Amount', *, allow_negative: bool = False) -> int:
    """'1,250.5' -> 125050. Accepts text, int, Decimal or float (a float is read through its shortest text, not its bits)."""
    if isinstance(value, bool) or value is None:
        raise AmountError('format', f'{label} must be an amount.')
    if isinstance(value, float):
        text = repr(value)
    elif isinstance(value, Decimal):
        text = format(value, 'f')
    else:
        text = str(value)
    text = text.replace(',', '').strip()
    match = _PLAIN.fullmatch(text)
    if not match or match.group(3) == '' and '.' in text:
        raise AmountError('format', f'"{value}" is not an amount.')
    sign, whole, fraction = match.group(1), match.group(2), match.group(3) or ''
    if len(fraction) > 2:
        raise AmountError('decimals', f'"{value}" has more than two decimals.')
    paise = int(whole) * 100 + int(fraction.ljust(2, '0'))
    if sign == '-' and paise:
        if not allow_negative:
            raise AmountError('negative', f'{label} cannot be negative.')
        paise = -paise
    if abs(paise) >= MAX_PAISE:
        raise AmountError('size', f'{label} is too large.')
    return paise
