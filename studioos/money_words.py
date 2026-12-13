"""An amount in words the Indian way (lakh, crore), as printed under the total on Indian tax invoices."""
from __future__ import annotations

_ONES = ('', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve',
         'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen')
_TENS = ('', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety')


def _below_hundred(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return (_TENS[n // 10] + (' ' + _ONES[n % 10] if n % 10 else '')).strip()


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [f'{_ONES[hundreds]} Hundred'] if hundreds else []
    if rest:
        parts.append(_below_hundred(rest))
    return ' '.join(parts)


def number_in_words(n: int) -> str:
    """Whole number in Indian words: 1,18,000 -> One Lakh Eighteen Thousand."""
    if n == 0:
        return 'Zero'
    parts = []
    crore, n = divmod(n, 10_000_000)
    if crore:
        parts.append(f'{number_in_words(crore)} Crore')
    lakh, n = divmod(n, 100_000)
    if lakh:
        parts.append(f'{_below_hundred(lakh)} Lakh')
    thousand, n = divmod(n, 1000)
    if thousand:
        parts.append(f'{_below_hundred(thousand)} Thousand')
    if n:
        parts.append(_below_thousand(n))
    return ' '.join(parts)


def rupees_in_words(paise: int) -> str:
    """₹1,18,000.50 -> Indian Rupees One Lakh Eighteen Thousand and Fifty Paise Only."""
    paise = int(paise)
    sign = 'Minus ' if paise < 0 else ''
    rupees, rest = divmod(abs(paise), 100)
    text = f'Indian Rupees {sign}{number_in_words(rupees)}'
    if rest:
        text += f' and {_below_hundred(rest)} Paise'
    return text + ' Only'
