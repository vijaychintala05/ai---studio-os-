"""Email from StudioOS to a client: an invoice or quote as a PDF, and payment reminders.

Rules:
- Nothing is sent unless the Admin switched on "Email invoices and quotes to clients". Reminders need their own switch too.
- It goes only to the email saved on that client's record, from the firm's own mail server (STUDIOOS_SMTP_*).
- A person presses the button for each document. Reminders go by themselves only on the days in REMINDER_DAYS,
  once per invoice and day, and stop as soon as nothing is owed or the invoice is reversed.
- Every email sent is written to the activity log.
"""
from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import email_notices
from .db import AccountingEntity, Audit, FinanceReversal, Party, SalesInvoice, add_audit
from .settings_catalog import value as setting

log = logging.getLogger('studioos.email')

REMINDER_DAYS = (-3, 1, 7, 15, 30)   # days after the due date; negative is before it


class NotReady(Exception):
    """Sending is switched off, or the mail server is not set up."""


def ready(db: Session) -> bool:
    return bool(setting('client_email', db)) and email_notices.configured()


def can_send(db: Session, client: Party | None) -> bool:
    return ready(db) and client is not None and email_notices.address_ok(client.email)


def send_document(db: Session, client: Party | None, subject: str, body: str, filename: str, pdf: bytes) -> str:
    """Send one PDF to the client's saved address. Returns the address."""
    if not setting('client_email', db):
        raise NotReady('Emailing clients is switched off. The Admin can turn it on in All settings, under Email and notices.')
    mail = email_notices.sender()
    if not mail.configured():
        raise NotReady('The mail server is not set up yet.')
    if client is None or not email_notices.address_ok(client.email):
        raise ValueError('Add an email address to this client first.')
    to = client.email.strip()
    mail.send(to, subject, body, attachments=[(filename, pdf)])
    return to


def invoice_email(db: Session, inv: SalesInvoice, owed_paise: int, total_paise: int, today: dt.date) -> tuple[Party | None, str, str]:
    from .bookkeeping_share import compose_message
    from .retention import invoice_position
    from .pdf_branding import load_brand
    from .upi import pay_lines
    client, company = db.get(Party, inv.client_id), db.get(AccountingEntity, inv.entity_id)
    now = invoice_position(db, inv, owed_paise, today.isoformat())   # retention is not asked for before its own day
    subject, body = compose_message('invoice', party=client.name if client else '', company=company.name if company else '',
                                    number=inv.invoice_number, total=total_paise, owed=now['due_paise'], due_date=now['due_date'],
                                    today=today.isoformat(), held=now['held_paise'], held_until=now['held_until'])
    how = pay_lines(load_brand(db)) if now['due_paise'] > 0 else []
    if how:
        body = body.replace('\n\nRegards,', '\n\n' + '\n'.join(how) + '\n\nRegards,')
    return client, subject, body


def send_reminders(db: Session, today: dt.date) -> int:
    """Called by the daily jobs. Returns how many reminders went out. Commits after each one, so none is sent twice."""
    if not (setting('client_reminders', db) and ready(db)):
        return 0
    from .approval_facts import day_words
    from .pdf_branding import invoice_payment_history
    from .retention import held, terms
    from .sales_routes import invoice_pdf
    days = {(today - dt.timedelta(days=d)).isoformat(): d for d in REMINDER_DAYS}
    invoices = db.scalars(select(SalesInvoice).where(
        SalesInvoice.due_date.in_(days), SalesInvoice.journal_id.is_not(None),
        SalesInvoice.journal_id.not_in(select(FinanceReversal.original_journal_id))).order_by(SalesInvoice.id)).all()
    sent = 0
    for inv in invoices:
        marker = f'Payment reminder for invoice {inv.invoice_number}, day {days[inv.due_date]:+d}'
        if db.scalar(select(Audit.id).where(Audit.action == 'client_reminder', Audit.entity_type == 'sales_invoice',
                                            Audit.entity_id == inv.id, Audit.description == marker).limit(1)):
            continue
        history = invoice_payment_history(db, inv.id)
        due = history['owed_paise'] - held(history['owed_paise'], terms(db, 'sales_invoice', [inv]).get(inv.id), today.isoformat())
        if due <= 0:      # paid, or only the retention is left and it is not due yet
            continue
        client, subject, body = invoice_email(db, inv, history['owed_paise'], history['total_paise'], today)
        if not can_send(db, client):
            continue
        if days[inv.due_date] < 0:
            subject = f'Reminder: invoice {inv.invoice_number} is due on {day_words(inv.due_date)}'
        try:
            send_document(db, client, subject, body, *invoice_pdf(db, inv))
        except Exception:   # one bad address or a mail server hiccup must not stop the others
            log.warning('StudioOS could not send a payment reminder for invoice %s', inv.id)
            continue
        add_audit(db, 'client_reminder', 'sales_invoice', inv.id, marker)
        db.commit()
        sent += 1
    return sent
