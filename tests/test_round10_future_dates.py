"""A quote acceptance and an applied advance record something that has happened, so neither can be dated in the
future, the same rule client receipts already follow. Fictional data only."""
from datetime import timedelta

from studioos.chart_of_accounts import local_today
from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_quote_accept_checks import _approve, _two_versions



def _tomorrow():
    # Worked out when the request is sent, not when the file is imported: a run that crosses midnight in India
    # would otherwise send today's date as "tomorrow".
    return (local_today() + timedelta(days=1)).isoformat()


def test_quote_acceptance_cannot_be_in_the_future(admin):
    _entity_id, _base, v1 = _two_versions(admin)
    r = write(admin, 'post', f'/api/sales/quotes/{v1}/accept', {'accepted_date': _tomorrow()})
    assert r.status_code == 422 and 'future' in r.text, r.text


def test_advance_cannot_be_applied_in_the_future(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        cli_adv = GLAccount(entity_id=entity_id, code='2210', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        db.add(cli_adv)
        db.commit()
        adv_acc_id = cli_adv.id
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    assert _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'FICT-FUT-1', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
        'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design milestone',
                   'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}],
    })).status_code == 200
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    assert _approve(admin, write(admin, 'post', '/api/sales/advances', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'deposit_account_id': bank_id, 'advance_account_id': adv_acc_id,
        'amount_paise': 50_000, 'receipt_date': '2026-11-05', 'reference': 'FICT-RET-1',
    })).status_code == 200
    adv_id = admin.get(f'/api/sales/clients/{sa["client_id"]}/statement').json()['advances'][0]['id']
    r = write(admin, 'post', '/api/sales/advances/allocate', {
        'advance_id': adv_id, 'invoice_id': inv_id, 'amount_paise': 40_000, 'allocation_date': _tomorrow()})
    assert r.status_code == 422 and 'future' in r.text, r.text
