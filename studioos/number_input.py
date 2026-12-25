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


def gst_amounts(taxable_paise: int, rate_bps: int, *, inter: bool = False) -> tuple[int, int, int]:
    """(CGST, SGST, IGST) on one line. CGST and SGST are each half the rate worked out on its own, so the two are always
    equal on a tax invoice; splitting a rounded total could leave them one paisa apart."""
    if inter:
        return 0, 0, (taxable_paise * rate_bps + 5000) // 10000
    half = (taxable_paise * rate_bps + 10000) // 20000
    return half, half, 0
