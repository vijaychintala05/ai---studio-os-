"""Receivables ageing for a past date counts what was owed on that date, so it matches the balance sheet
for that date. Fictional data only."""
from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_pdf_templates import approve


def test_ar_ageing_for_a_past_date_still_counts_money_paid_after_that_date(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': 'INV-ASOF-1',
        'invoice_date': '2026-10-10', 'due_date': '2026-10-20', 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design fee', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    rec = write(admin, 'post', '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': 50_000, 'tds_paise': 0,
        'receipt_date': '2026-11-12', 'reference': 'NEFT-ASOF-A'})
    assert rec.status_code == 200, rec.text
    approve(admin, rec.json()['ticket_id'])

    # On 31 October nothing had been paid yet: the whole invoice was owed, 11 days past due.
    october = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity_id}&as_of=2026-10-31').json()
    assert october['total_receivable_paise'] == 118_000, october
    assert october['by_client'][0]['total_paise'] == 118_000
    assert october['ageing']['current'] == 118_000

    # By 30 November the receipt on 12 November had come in.
    november = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity_id}&as_of=2026-11-30').json()
    assert november['total_receivable_paise'] == 68_000, november

    # Before the invoice existed nothing was owed.
    september = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity_id}&as_of=2026-09-30').json()
    assert september['total_receivable_paise'] == 0


def test_ar_ageing_rejects_a_badly_written_date(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)
    r = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity_id}&as_of=31-10-2026')
    assert r.status_code in (404, 422)
    assert 'YYYY-MM-DD' in r.text
