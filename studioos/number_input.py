"""Whole numbers typed in a form or sent by the chat: quantities, paise and tax rates.

3, 3.0 and "3" are the same number. 2.5 is refused, never cut to 2, because a quantity or an
amount that silently loses its fraction puts the wrong figure on an invoice or in the books.
"""
import re

LIMIT = 10**14          # the ceiling on any amount in the books; accounting_kernel.MAX_AMOUNT is this
_DIGITS = re.compile(r'\s*-?\d+\s*')


def whole_number(value, label: str, *, default: int = 0) -> int:
    """value as an int, or a plain-English ValueError naming label. Empty means default."""
    if value is None or value == '':
        return default
    if isinstance(value, bool):
        raise ValueError(f'{label} must be a whole number.')
    if isinstance(value, int):
        n = value
    elif isinstance(value, float) and value.is_integer():
        n = int(value)
    elif isinstance(value, str) and _DIGITS.fullmatch(value):
        n = int(value)
    else:
        raise ValueError(f'{label} must be a whole number.')
    if abs(n) >= LIMIT:
        raise ValueError(f'{label} is too large.')
    return n
