"""Round 12: the approval line for a client receipt or retainer names the invoice and retainer the way people do
(fictional data only). Before, it said "against invoice #1" and "from advance #1", which are database ids."""
from studioos.db import GLAccount, SessionLocal, User
from studioos.sales_receipts import preview
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts

OK = {'confirmed': [], 'note': 'ok'}


def _approve(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", OK).status_code == 200


def _admin(db):
    return db.query(User).filter_by(role='admin').first() or db.query(User).first()


def test_receipt_and_retainer_previews_use_numbers_people_know(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        adv_acc = GLAccount(entity_id=entity_id, code='2211', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        db.add(adv_acc)
        db.commit()
        adv_acc_id = adv_acc.id
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'INV-WORDS-7', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
        'supply_type': 'intra', 'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Design milestone', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}))
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    receipt = {'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': 50_000,
               'receipt_date': '2026-11-12', 'reference': 'NEFT-W-1', 'idempotency_key': 'words-1'}
    with SessionLocal() as db:
        first = preview(db, 'sales_receipt', receipt, _admin(db))['summary']
    assert first == 'Client receipt ₹500.00 against invoice INV-WORDS-7'
    _approve(admin, write(admin, 'post', '/api/sales/advances', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'deposit_account_id': bank_id, 'advance_account_id': adv_acc_id,
        'amount_paise': 20_000, 'receipt_date': '2026-11-05', 'reference': 'RET-W-1'}))
    adv_id = admin.get(f"/api/sales/clients/{sa['client_id']}/statement").json()['advances'][0]['id']
    with SessionLocal() as db:
        applied = preview(db, 'sales_allocate_advance', {'advance_id': adv_id, 'invoice_id': inv_id, 'amount_paise': 10_000,
                                                         'allocation_date': '2026-11-11', 'idempotency_key': 'words-2'},
                          _admin(db))['summary']
    assert applied == 'Apply ₹100.00 from retainer RET-W-1 to invoice INV-WORDS-7'
