"""The invoice details sheet reverses a receipt by the id its history row carries. Fictional data only."""
from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_pdf_templates import approve


def test_reversing_a_receipt_by_its_history_row_marks_it_and_restores_what_is_owed(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': 'INV-UNDO-1',
        'invoice_date': '2026-11-10', 'due_date': '2026-11-20', 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design fee', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    rec = write(admin, 'post', '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': 50_000, 'tds_paise': 0,
        'receipt_date': '2026-11-12', 'reference': 'NEFT-UNDO-A'})
    assert rec.status_code == 200, rec.text
    approve(admin, rec.json()['ticket_id'])

    before = admin.get(f'/api/sales/invoices/{inv_id}/payment-history').json()
    row = next(x for x in before['rows'] if x['kind'] == 'payment')
    assert before['owed_paise'] == 68_000 and not row['reversed']

    # What docpreview.js sends when "Reverse" is pressed on that row.
    rev = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'sales_reverse_receipt', 'evidence': 'Reverse receipt from invoice details',
        'data': {'receipt_id': row['id'], 'reason': 'Fictional receipt entered twice'}})
    assert rev.status_code == 200, rev.text
    approve(admin, rev.json()['ticket_id'])

    after = admin.get(f'/api/sales/invoices/{inv_id}/payment-history').json()
    assert next(x for x in after['rows'] if x['id'] == row['id'] and x['kind'] == 'payment')['reversed'] is True
    assert after['owed_paise'] == 118_000 and after['settled_paise'] == 0
