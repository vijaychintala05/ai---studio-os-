"""The one rupee formatter. Amounts are whole paise (integers); this only turns them into text with lakh/crore grouping."""
import re
from functools import partial


def inr(paise, *, always_decimals=False) -> str:
    """12,50,000 paise -> '₹12,500'. With always_decimals the paise are always shown ('₹12,500.00')."""
    if not isinstance(paise, int) or isinstance(paise, bool):
        return '—'
    rupees, rem = divmod(abs(paise), 100)
    digits = str(rupees)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        head = re.sub(r'(\d)(?=(\d\d)+$)', r'\1,', head)
        digits = head + ',' + tail
    out = '₹' + digits + (f'.{rem:02d}' if rem or always_decimals else '')
    return '-' + out if paise < 0 else out


inr_with_paise = partial(inr, always_decimals=True)


def inr_from_rupees(amount) -> str:
    """For older code that holds rupees as a number. Always shows the paise, e.g. 25,00,000.00."""
    from decimal import ROUND_HALF_UP, Decimal

    paise = int((Decimal(str(float(amount or 0))) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return inr(paise, always_decimals=True)


def inr_decimal(amount) -> str:
    """For records that hold rupees as a Decimal: Indian grouping with the paise, e.g. ₹12,50,000.00."""
    from decimal import ROUND_HALF_UP, Decimal

    paise = int((Decimal(str(amount)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
    return inr(paise, always_decimals=True)


def account_label(account) -> str:
    """An account as people know it: its name, after its number when the studio gave it one. A code the program made
    (CASH, STAFF_OWED_8) is never shown."""
    code = str(account.code or '').strip()
    return f'{code} {account.name}' if re.fullmatch(r'\d[\d./-]*', code) else account.name
