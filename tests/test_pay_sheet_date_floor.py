"""The Record a payment form on a bill or invoice sheet can't pick a date before the document,
which the server refuses anyway. Fictional data only."""
from pathlib import Path

from .conftest import write
from .test_integrity_direct_bills import _bill
from .test_m2_bill_form import _setup_company_and_vendor
from .test_m3_invoices import _setup_sales_accounts
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def test_bill_history_gives_the_bill_date(admin):
    entity, pid, vid = _setup_with_chart(admin)
    bill = _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='FLOOR-1', date='2026-04-10')
    hist = admin.get(f'/api/books/bills/{bill}/payment-history')
    assert hist.status_code == 200, hist.text
    assert hist.json()['doc_date'] == '2026-04-10'


def test_invoice_history_gives_the_invoice_date(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'FICT-FLOOR-INV', 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'rounding_account_id': sa['rnd_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design fee',
                   'quantity': 1, 'rate_paise': 10_000, 'tax_rate_bps': 0}]})
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'}).status_code == 200
    inv = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    assert admin.get(f'/api/sales/invoices/{inv}/payment-history').json()['doc_date'] == '2026-11-15'


def test_pay_form_date_cannot_go_before_the_document():
    js = Path('studioos/static/docpreview.js').read_text()
    assert 'name="date" value="${esc(h.today || \'\')}" min="${esc(h.doc_date || \'\')}" required' in js
