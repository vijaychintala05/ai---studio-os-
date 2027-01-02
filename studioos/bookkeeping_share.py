"""Small helpers for the bill / invoice details sheet: a ready-to-send message and the accounts a payment can use.

Nothing here sends anything. The sheet turns the message into a WhatsApp or email link that the person clicks
themselves, so no message leaves StudioOS unless a person presses the button. Money is whole paise.
"""
from __future__ import annotations

from urllib.parse import quote

from .db import Party


def _rs(paise: int) -> str:
    from .money_format import inr   # Indian grouping (Rs. 1,25,000.00), the same figure the invoice PDF prints
    return 'Rs. ' + inr(abs(int(paise or 0)), always_decimals=True).lstrip('₹')


def compose_message(kind: str, *, party: str, company: str, number: str, total: int, owed: int, due_date: str,
                    today: str = '', held: int = 0, held_until: str = '') -> tuple[str, str]:
    """(subject, body) in plain words. kind: 'invoice' (to a client) or 'bill' (payment note to a vendor).

    ``owed`` is what is due now. Retention the client keeps until a later day comes in ``held`` and is never asked for here."""
    from .approval_facts import day_words
    company = company or 'our studio'
    kept = f' A further {_rs(held)} is held back as agreed and is due on {day_words(held_until)}.' if held else ''
    if kind == 'invoice':
        subject = f'Invoice {number} from {company}'
        if owed <= 0 and held:
            body = (f'Hello {party},\n\nThank you. Nothing is due on invoice {number} ({_rs(total)}) today. '
                    f'{_rs(held)} is held back as agreed and is due on {day_words(held_until)}.\n\nRegards,\n{company}')
        elif owed <= 0:
            body = f'Hello {party},\n\nThank you. Invoice {number} for {_rs(total)} is fully paid.\n\nRegards,\n{company}'
        elif due_date and today and due_date < today:
            from datetime import date
            late = (date.fromisoformat(today) - date.fromisoformat(due_date)).days
            subject = f'Reminder: invoice {number} is {late} day{"" if late == 1 else "s"} overdue'
            body = (f'Hello {party},\n\nA gentle reminder that invoice {number} ({_rs(total)}) was due on {day_words(due_date)}. '
                    f'The balance of {_rs(owed)} is still open.{kept} If you have already paid, please share the payment reference '
                    f'so we can match it.\n\nRegards,\n{company}')
        else:
            body = (f'Hello {party},\n\nInvoice {number} for {_rs(total)} is attached. '
                    f'The balance of {_rs(owed)} is due on {day_words(due_date) if due_date else "the due date"}.{kept}\n\nRegards,\n{company}')
        return subject, body
    subject = f'Payment update for your invoice {number}'
    paid = max(0, total - owed)
    body = (f'Hello {party},\n\nWe have paid {_rs(paid)} so far against your invoice {number} ({_rs(total)}). '
            + (f'The balance is {_rs(owed)}.' if owed > 0 else 'It is now fully paid.') + f'\n\nRegards,\n{company}')
    return subject, body


def share_block(party: Party | None, subject: str, body: str) -> dict:
    """Links the person can click: WhatsApp (needs a 10-digit number) and email (needs an address)."""
    from .validators import phone_digits
    phone = phone_digits(party.phone) or '' if party else ''
    email = (party.email if party else '') or ''
    return {
        'subject': subject, 'message': body, 'party_name': party.name if party else '',
        'whatsapp_url': f'https://wa.me/91{phone}?text={quote(body)}' if len(phone) == 10 else '',
        'email_url': f'mailto:{quote(email)}?subject={quote(subject)}&body={quote(body)}' if email else '',
    }
