"""Retention is owed but not asked for before its own day: on the invoice PDF, the client statement, Sensy's reminder and
overdue answer, the month-end list, the invoice details and the client portal. Fictional data only."""
import datetime as dt

import pytest


from studioos import chart_of_accounts, chat_actions, month_end, retention, sales_receipts, sales_routes
from studioos.db import SalesInvoice, SessionLocal, User
from tests.test_pdf_templates import _readable_pdfs, text_of  # noqa: F401 (the fixture keeps PDF text readable)
from tests.test_quote_invoiced_once import _accepted_quote
from tests.test_retention import _post

TERM = (5_000, '2027-06-30')


text = text_of


@pytest.fixture
def held(admin, monkeypatch):
    entity_id, invoice = _accepted_quote(admin)                              # 500 rupees, due 15 Dec 2026
    _post(admin, '/api/sales/invoices', {**invoice('FICT-HELD-1'), 'retention_paise': 5_000, 'retention_due_date': '2027-06-30'})

    def on(day):
        for module in (chart_of_accounts, chat_actions):
            monkeypatch.setattr(module, 'local_today', lambda: dt.date.fromisoformat(day))
        monkeypatch.setattr(sales_routes, '_today', lambda: dt.date.fromisoformat(day))
    return admin, entity_id, on


def test_position_splits_what_is_due_from_what_waits():
    assert retention.position(50_000, TERM, '2026-12-15', '2027-01-05') == {
        'due_paise': 45_000, 'held_paise': 5_000, 'held_until': '2027-06-30', 'due_date': '2026-12-15'}
    only = retention.position(5_000, TERM, '2026-12-15', '2027-01-05')
    assert (only['due_paise'], only['held_paise'], only['due_date']) == (0, 5_000, '2027-06-30')
    later = retention.position(5_000, TERM, '2026-12-15', '2027-07-02')
    assert (later['due_paise'], later['held_paise'], later['due_date']) == (5_000, 0, '2027-06-30')
    assert retention.position(0, TERM, '2026-12-15', '2027-07-02')['due_paise'] == 0


def test_the_invoice_pdf_asks_only_for_what_is_due(held):
    admin, _, on = held
    on('2027-01-05')
    row = admin.get('/api/sales/invoices').json()['invoices'][0]
    page = text(admin.get(f"/api/sales/invoices/{row['id']}/pdf").content)
    assert 'Rs. 450.00' in page and 'Rs. 50.00 held back until 30 Jun 2027' in page and '2027-06-30' not in page and '■' not in page
    details = admin.get(f"/api/sales/invoices/{row['id']}/payment-history").json()
    assert (details['due_now_paise'], details['held_paise'], details['held_until']) == (45_000, 5_000, '2027-06-30')
    assert 'Rs. 450.00 is still open' in details['share']['message'] and 'A further Rs. 50.00 is held back' in details['share']['message']


def test_nothing_says_overdue_when_only_the_retention_is_left(held):
    admin, entity_id, on = held
    on('2027-01-05')
    row = admin.get('/api/sales/invoices').json()['invoices'][0]
    account = admin.get(f"/api/sales/invoices/{row['id']}/payment-history").json()['accounts'][0]['id']
    _post(admin, '/api/sales/receipts', {'invoice_id': row['id'], 'deposit_account_id': account, 'amount_paise': 45_000, 'tds_paise': 0,
                                         'receipt_date': '2026-12-20', 'reference': 'FICT-UTR-1'})
    with SessionLocal() as db:
        boss = db.query(User).filter(User.role == 'admin').first()
        inv = db.get(SalesInvoice, row['id'])
        assert 'No client invoice is overdue' in str(chat_actions._overdue(db, boss))
        said = str(chat_actions._unpaid(db, boss))
        assert 'held back until' in said and 'late' not in said
        late = next(i for i in month_end.month_checklist(db, entity_id, '2027-01', '2027-01-05')['items'] if i['key'] == 'overdue_invoices')
        assert late['detail'] == 'None overdue.'
        [line] = sales_receipts.customer_statement(db, inv.client_id)['invoices']
        assert (line['owed_paise'], line['due_now_paise'], line['pay_by']) == (5_000, 0, '2027-06-30')
        client = inv.client_id
    page = text(admin.get(f'/api/sales/clients/{client}/statement.pdf').content)
    assert 'PAST DUE' not in page and 'Retention, due 30 Jun 2027' in page
    message = admin.get(f"/api/sales/invoices/{row['id']}/payment-history").json()['share']['message']
    assert 'Nothing is due' in message and 'overdue' not in message
    on('2027-07-02')
    with SessionLocal() as db:
        assert '2 days late' in str(chat_actions._overdue(db, db.query(User).filter(User.role == 'admin').first()))
