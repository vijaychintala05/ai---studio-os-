"""The studio's UPI ID and pay link, as printed on invoices. StudioOS takes no payments itself: the client pays in their own
UPI app or at the payment company's page, and the receipt is recorded in Books as usual."""
from __future__ import annotations

import re
from urllib.parse import quote

UPI_ID = re.compile(r'[A-Za-z0-9._-]{2,60}@[A-Za-z][A-Za-z0-9.-]{1,40}')
PAY_LINK = re.compile(r'https://[A-Za-z0-9.-]+(?::\d{1,5})?(?:/[A-Za-z0-9._~/?#=&%+-]*)?')


def upi_link(upi_id: str, payee: str, amount_paise: int, invoice_number: str) -> str:
    """The standard upi://pay address a UPI app opens, with the amount filled in."""
    rupees, paise = divmod(int(amount_paise), 100)
    return (f'upi://pay?pa={upi_id}&pn={quote(payee[:50])}&am={rupees}.{paise:02d}&cu=INR'
            f'&tn={quote(f"Invoice {invoice_number}"[:60])}')


def pay_lines(brand: dict) -> list[str]:
    """Plain lines for an email: how to pay online. Empty when the studio saved neither."""
    out = []
    if brand.get('upi_id'):
        out.append(f'Pay by UPI: {brand["upi_id"]}')
    if brand.get('pay_link'):
        out.append(f'Pay online: {brand["pay_link"]}')
    return out
