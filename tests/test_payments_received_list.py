"""Payments received: every client payment and retainer for a company in one list, so a payment can be
found without first picking the client (Zoho's Payments Received). Fictional data only."""
from pathlib import Path

from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_v018_time_app import staff


def _ok(admin, url, payload):
    r = write(admin, 'post', url, payload)
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'}).status_code == 200


def test_payments_received_lists_payments_and_retainers_for_the_company(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        tds = GLAccount(entity_id=entity_id, code='1210', name='TDS Receivable', kind='asset', active=True, posting_allowed=True)
        adv = GLAccount(entity_id=entity_id, code='2210', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        bank = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first()
        db.add_all([tds, adv])
        db.commit()
        tds_id, adv_id, bank_id = tds.id, adv.id, bank.id

    assert admin.get(f'/api/sales/payments-received?entity_id={entity_id}').json() == {
        'payments': [], 'total': 0, 'received_paise': 0, 'tds_paise': 0}

    _ok(admin, '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'FICT-PR-001', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
        'supply_type': 'intra', 'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design milestone',
                   'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    _ok(admin, '/api/sales/advances', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'deposit_account_id': bank_id, 'advance_account_id': adv_id,
        'amount_paise': 50_000, 'receipt_date': '2026-11-05', 'reference': 'FICT-RET-1'})
    _ok(admin, '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id, 'tds_account_id': tds_id,
        'amount_paise': 40_000, 'tds_paise': 5_000, 'receipt_date': '2026-11-12', 'reference': 'FICT-NEFT-1'})
    _ok(admin, '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id,
        'amount_paise': 10_000, 'receipt_date': '2026-11-13', 'reference': 'FICT-NEFT-DUP'})
    listed = admin.get(f'/api/sales/payments-received?entity_id={entity_id}').json()
    dup = next(p for p in listed['payments'] if p['reference'] == 'FICT-NEFT-DUP')
    _ok(admin, '/api/universal/proposals', {'kind': 'sales_reverse_receipt', 'evidence': 'Fictional duplicate receipt',
                                            'data': {'receipt_id': dup['id'], 'reason': 'Fictional receipt entered twice'}})

    r = admin.get(f'/api/sales/payments-received?entity_id={entity_id}')
    assert r.status_code == 200, r.text
    data = r.json()
    assert [(p['kind'], p['reference'], p['reversed']) for p in data['payments']] == [
        ('payment', 'FICT-NEFT-DUP', True), ('payment', 'FICT-NEFT-1', False), ('retainer', 'FICT-RET-1', False)]
    first = data['payments'][1]
    assert first['client_name'] == 'Fictional Residency Client' and first['invoice_number'] == 'FICT-PR-001'
    assert first['amount_paise'] == 40_000 and first['tds_paise'] == 5_000 and first['date'] == '2026-11-12'
    assert data['payments'][2]['invoice_number'] == '' and data['payments'][2]['tds_paise'] == 0
    # The reversed duplicate is listed but not counted.
    assert data['total'] == 3 and data['received_paise'] == 90_000 and data['tds_paise'] == 5_000
    # Another company's payments never show.
    assert admin.get(f'/api/sales/payments-received?entity_id={entity_id + 999}').status_code == 404


def test_payments_received_is_for_money_roles_only(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)
    site, _ = staff(admin, 'fictional-site-payments', 'site_engineer')
    try:
        assert site.get(f'/api/sales/payments-received?entity_id={entity_id}').status_code == 403
    finally:
        site.close()


def test_receipts_screen_shows_payments_received_until_a_client_is_picked():
    js = Path('studioos/static/sales.js').read_text()
    assert "api('/api/sales/payments-received' + entity)" in js
    assert "return salesPanel('Customer statement', clientPicker) + salesReceivedList(book);" in js
    assert "salesPanel('Payments received'" in js
    assert 'href="/api/sales/receipts/${Number(row.id)}/pdf"' in js
    assert 'data-sales-action="statement-for"' in js and "action === 'statement-for'" in js
    assert "event.target.name === 'sales_received_search'" in js
