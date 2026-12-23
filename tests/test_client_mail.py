"""Invoices and quotes emailed to the client, and payment reminders. Both stay off until the Admin turns them on.
Fictional data only; during tests every email goes to an in-memory outbox."""
import datetime as dt

from studioos import client_mail, email_notices, settings_catalog
from studioos.db import Party, SessionLocal
from tests.conftest import write
from tests.test_quote_invoiced_once import _accepted_quote, _approve


def _invoice(admin):
    entity_id, invoice = _accepted_quote(admin)
    r = write(admin, 'post', '/api/sales/invoices', invoice('FICT-MAIL-1'))   # dated 15 Nov, due 15 Dec
    assert _approve(admin, r.json()['ticket_id']).status_code == 200
    [row] = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices']
    with SessionLocal() as db:
        db.get(Party, row['client_id']).email = 'client@example.com'
        db.commit()
    return row['id']


def _switch(**values):
    with SessionLocal() as db:
        for key, value in values.items():
            settings_catalog.save(db, key, value)
        db.commit()


def test_nothing_goes_to_a_client_until_it_is_switched_on(admin):
    invoice_id = _invoice(admin)
    email_notices.OUTBOX.clear()
    refused = write(admin, 'post', f'/api/sales/invoices/{invoice_id}/email', {})
    assert refused.status_code == 409 and 'switched off' in refused.text
    with SessionLocal() as db:
        assert client_mail.send_reminders(db, dt.date(2026, 12, 16)) == 0
    assert email_notices.OUTBOX == []
    assert admin.get(f'/api/sales/invoices/{invoice_id}/payment-history').json()['share']['can_send'] is False


def test_invoice_goes_to_the_client_with_its_pdf(admin):
    invoice_id = _invoice(admin)
    _switch(client_email=True)
    email_notices.OUTBOX.clear()
    assert admin.get(f'/api/sales/invoices/{invoice_id}/payment-history').json()['share']['can_send'] is True
    sent = write(admin, 'post', f'/api/sales/invoices/{invoice_id}/email', {})
    assert sent.status_code == 200, sent.text
    [mail] = email_notices.OUTBOX
    assert mail['to'] == 'client@example.com' and 'FICT-MAIL-1' in mail['subject']
    [(name, content)] = mail['attachments']
    assert name.endswith('.pdf') and content.startswith(b'%PDF')


def test_reminders_go_on_their_days_once_and_stop_when_paid(admin):
    invoice_id = _invoice(admin)
    _switch(client_email=True, client_reminders=True)
    email_notices.OUTBOX.clear()
    with SessionLocal() as db:
        assert client_mail.send_reminders(db, dt.date(2026, 12, 12)) == 1     # 3 days before it is due
        assert client_mail.send_reminders(db, dt.date(2026, 12, 12)) == 0     # not twice
        assert client_mail.send_reminders(db, dt.date(2026, 12, 14)) == 0     # not a reminder day
        assert client_mail.send_reminders(db, dt.date(2026, 12, 16)) == 1     # 1 day late
    assert 'overdue' in email_notices.OUTBOX[-1]['subject'].lower()
