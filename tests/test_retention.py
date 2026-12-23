"""Retention money: part of an invoice (held by the client) or of a contractor's bill (held by the studio) is not due until
a later day. The full amount stays owed; only "overdue" and reminders wait. Fictional data only."""
import datetime as dt

from studioos import books_details, settings_catalog
from studioos.books_routes import bill_rows
from studioos.db import SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_quote_invoiced_once import _accepted_quote, _approve


def _post(admin, url, body):
    r = write(admin, 'post', url, body)
    assert r.status_code == 200, r.text
    assert _approve(admin, r.json()['ticket_id']).status_code == 200


def test_retention_on_a_client_invoice_waits_for_its_own_date(admin):
    entity_id, invoice = _accepted_quote(admin)                              # invoice due 15 Dec 2026
    body = {**invoice('FICT-RET-1'), 'retention_paise': 5_000, 'retention_due_date': '2027-06-30'}
    wrong = write(admin, 'post', '/api/sales/invoices', {**body, 'retention_paise': 50_000})
    assert wrong.status_code == 422 and 'less than' in wrong.text
    early = write(admin, 'post', '/api/sales/invoices', {**body, 'retention_due_date': '2026-11-20'})
    assert early.status_code == 422 and 'due date' in early.text
    _post(admin, '/api/sales/invoices', body)
    [row] = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices']
    assert (row['owed_paise'], row['retention_paise'], row['retention_due_date']) == (50_000, 5_000, '2027-06-30')
    with SessionLocal() as db:
        [late] = books_details.invoices(db, dt.date(2027, 1, 5), dt.date(2027, 1, 5), late=True)
        assert late['amount_paise'] == 45_000                                # the retention is not late yet
        [all_late] = books_details.invoices(db, dt.date(2027, 7, 5), dt.date(2027, 7, 5), late=True)
        assert all_late['amount_paise'] == 50_000


def test_retention_held_from_a_contractor_bill(admin):
    entity_id, vendor_id, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    _post(admin, '/api/books/bills', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-CON-1', 'bill_date': '2026-09-05',
        'due_date': '2026-09-15', 'payment_terms_days': 10, 'amount_paise': 30_000, 'retention_paise': 3_000,
        'retention_due_date': '2027-03-31',
        'lines': [{'account_id': exp_id, 'project_id': proj_id, 'description': 'Carpentry', 'amount_paise': 30_000}]})
    with SessionLocal() as db:
        [row] = bill_rows(db, dt.date(2026, 10, 1), entity_id=entity_id)
        assert (row['owed_paise'], row['retention_held_paise']) == (30_000, 3_000) and row['days_overdue'] > 0
        [late] = books_details.bills(db, dt.date(2026, 10, 1), dt.date(2026, 10, 1), late=True)
        assert late['amount_paise'] == 27_000
