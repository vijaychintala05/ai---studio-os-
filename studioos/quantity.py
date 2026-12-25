"""v88: Quantities on quotes and invoices may have up to three decimals, so 2.5 sqft or 12.75 running feet is billed
as typed. A quantity is kept as a whole number of thousandths (quantity_milli): 2.5 is 2500. Money stays whole paise:
a line's amount is quantity times rate, rounded to the nearest paisa (half a paisa rounds up).

Lines made before v88 have no quantity_milli; their whole-number quantity is read as that many thousands.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

MILLI = 1000
LIMIT = 10**12          # a million million thousandths: no real quantity comes near it


def parse_quantity(value, label: str) -> int:
    """value (3, 2.5, "12.75") as thousandths, or a plain-English ValueError naming label."""
    if value is None or value == '' or isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise ValueError(f'{label} must be a number, such as 3 or 2.5.')
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f'{label} must be a number, such as 3 or 2.5.') from None
    if not dec.is_finite():
        raise ValueError(f'{label} must be a number, such as 3 or 2.5.')
    milli = dec * MILLI
    if milli != milli.to_integral_value():
        raise ValueError(f'{label} can have at most three digits after the decimal point.')
    milli = int(milli)
    if milli <= 0:
        raise ValueError(f'{label} must be more than zero.')
    if milli >= LIMIT:
        raise ValueError(f'{label} is too large.')
    return milli


def whole_part(milli: int) -> int:
    """The number kept in the older whole-number quantity column: the quantity rounded, and at least 1."""
    return max(1, (milli + MILLI // 2) // MILLI)


def line_amount(milli: int, rate_paise: int) -> int:
    """Quantity times rate, in whole paise, half a paisa rounding up."""
    return (milli * rate_paise + MILLI // 2) // MILLI


def line_value(milli: int, rate_paise: int, discount_bps=None, list_rate_paise=None) -> int:
    """What a sales line comes to before GST. With a discount it is taken off the whole line, not off each unit: 350 units
    at 145.50 less 5% is 48,378.75, where a rate rounded to 138.23 first would make it 48,380.50."""
    if discount_bps and list_rate_paise:
        whole = MILLI * 10000
        return (milli * list_rate_paise * (10000 - discount_bps) + whole // 2) // whole
    return line_amount(milli, rate_paise)


def quote_line_value(line) -> int:
    """The value before GST that a saved quote line was totalled with (a row or a dict). Quotes saved before discounts were
    taken off the whole line keep the value they were approved with; their line total shows which one it was."""
    from .number_input import gst_amounts
    get = line.get if isinstance(line, dict) else (lambda key: getattr(line, key, None))
    milli, total, bps = line_milli(line), get('line_total_paise'), int(get('tax_rate_bps') or 0)
    exact = line_value(milli, get('rate_paise'), get('discount_bps'), get('list_rate_paise'))
    older = line_amount(milli, get('rate_paise'))
    if exact != older and total is not None:
        if exact + sum(gst_amounts(exact, bps)) != total and older + (older * bps + 5000) // 10000 == total:
            return older
    return exact


def line_milli(line) -> int:
    """The quantity of a stored line (a row or a dict) in thousandths, for lines made before and after v88."""
    get = line.get if isinstance(line, dict) else (lambda key: getattr(line, key, None))
    milli = get('quantity_milli')
    if milli:
        return int(milli)
    return int(get('quantity') or 0) * MILLI


def qty_number(milli: int) -> int | float:
    """The quantity for an API reply: 3 stays 3, 2500 thousandths is 2.5."""
    return milli // MILLI if milli % MILLI == 0 else float(Decimal(milli) / MILLI)


def qty_text(milli: int) -> str:
    """The quantity as printed: 3, 2.5, 12.75 (no trailing zeros)."""
    if milli % MILLI == 0:
        return str(milli // MILLI)
    return f'{Decimal(milli) / MILLI:f}'.rstrip('0').rstrip('.')
