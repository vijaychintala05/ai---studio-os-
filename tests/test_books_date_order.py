"""Money cannot be recorded against a document before that document exists (fictional data only).

A client receipt, an applied client advance, a client credit note and an advance or supplier credit applied to a
supplier bill could all be dated before the invoice, bill or advance they settle. The books then showed a payment
for something not yet billed, and the ageing and statements for that earlier date were wrong."""
import pytest
from sqlalchemy import select

from studioos.db import GLAccount, RegisteredBank, SessionLocal
from tests.conftest import write
from tests.test_books_balance_consistency import _vendor_credit
from tests.test_integrity_direct_bills import _bill
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_v098_universal_accounting import propose, save
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

INVOICE_DATE = '2026-11-10'


def _propose(admin, kind, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})


def _approve(admin, r):
    assert r.status_code == 200, r.text
    ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert ok.status_code == 200, ok.text


@pytest.fixture
def sales(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    b = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        adv = GLAccount(entity_id=entity_id, code='2210', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        db.add(adv)
        db.commit()
        bank = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first()
        b.update(entity_id=entity_id, project_id=proj_id, bank_id=bank.id, adv_acc_id=adv.id)
    _approve(admin, _propose(admin, 'sales_invoice', {
        'entity_id': entity_id, 'client_id': b['client_id'], 'project_id': proj_id,
        'invoice_number': 'INV-ORDER-1', 'invoice_date': INVOICE_DATE, 'due_date': '2026-12-10',
        'supply_type': 'intra', 'ar_account_id': b['ar_id'], 'cgst_account_id': b['cgst_id'], 'sgst_account_id': b['sgst_id'],
        'lines': [{'income_account_id': b['rev_id'], 'description': 'Design milestone',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}))
    b['invoice_id'] = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    return b


def _receipt(s, day, key):
    return {'invoice_id': s['invoice_id'], 'deposit_account_id': s['bank_id'], 'amount_paise': 10_000,
            'receipt_date': day, 'reference': 'NEFT-ORDER', 'idempotency_key': key}


def test_a_receipt_cannot_be_dated_before_its_invoice(admin, sales):
    r = _propose(admin, 'sales_receipt', _receipt(sales, '2026-11-09', 'fict-rcpt-early'))
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == ("The receipt date cannot be earlier than invoice INV-ORDER-1's date (2026-11-10). "
                                  'If the client paid before the invoice, record it as a client advance and apply it to the invoice.')
    _approve(admin, _propose(admin, 'sales_receipt', _receipt(sales, INVOICE_DATE, 'fict-rcpt-same-day')))


def test_a_credit_note_on_an_invoice_cannot_be_dated_before_the_invoice(admin, sales):
    data = {'entity_id': sales['entity_id'], 'client_id': sales['client_id'], 'project_id': sales['project_id'],
            'invoice_id': sales['invoice_id'], 'note_number': 'CN-ORDER-1', 'note_date': '2026-11-01',
            'ar_account_id': sales['ar_id'], 'income_account_id': sales['rev_id'], 'tax_account_id': sales['cgst_id'],
            'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Fictional goodwill credit'}
    r = _propose(admin, 'sales_credit_note', data)
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == "The credit note date cannot be earlier than invoice INV-ORDER-1's date (2026-11-10)."
    data.pop('invoice_id')
    assert _propose(admin, 'sales_credit_note', data).status_code == 200      # a note not tied to an invoice can be any date


def test_a_client_advance_cannot_be_applied_before_the_invoice_or_before_it_was_received(admin, sales):
    _approve(admin, _propose(admin, 'sales_advance', {
        'entity_id': sales['entity_id'], 'client_id': sales['client_id'], 'project_id': sales['project_id'],
        'deposit_account_id': sales['bank_id'], 'advance_account_id': sales['adv_acc_id'], 'amount_paise': 50_000,
        'receipt_date': '2026-11-15', 'reference': 'RET-ORDER', 'idempotency_key': 'fict-adv-order'}))
    adv_id = admin.get(f'/api/sales/clients/{sales["client_id"]}/statement').json()['advances'][0]['id']

    def apply(day, key):
        return _propose(admin, 'sales_allocate_advance', {'advance_id': adv_id, 'invoice_id': sales['invoice_id'],
                                                          'amount_paise': 10_000, 'allocation_date': day, 'idempotency_key': key})
    r = apply('2026-11-12', 'fict-al-1')        # after the invoice, but before the advance arrived
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'The date applied cannot be earlier than the date the advance was received (2026-11-15).'
    _approve(admin, apply('2026-11-15', 'fict-al-2'))


def test_an_applied_client_advance_cannot_be_dated_before_the_invoice(admin, sales):
    _approve(admin, _propose(admin, 'sales_advance', {
        'entity_id': sales['entity_id'], 'client_id': sales['client_id'], 'project_id': sales['project_id'],
        'deposit_account_id': sales['bank_id'], 'advance_account_id': sales['adv_acc_id'], 'amount_paise': 50_000,
        'receipt_date': '2026-11-01', 'reference': 'RET-ORDER-2', 'idempotency_key': 'fict-adv-order-2'}))
    adv_id = admin.get(f'/api/sales/clients/{sales["client_id"]}/statement').json()['advances'][0]['id']
    r = _propose(admin, 'sales_allocate_advance', {'advance_id': adv_id, 'invoice_id': sales['invoice_id'],
                                                   'amount_paise': 10_000, 'allocation_date': '2026-11-05',
                                                   'idempotency_key': 'fict-al-3'})
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == "The date applied cannot be earlier than invoice INV-ORDER-1's date (2026-11-10)."


def _allocate(admin, bill, kind, source, day):
    return write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': kind, 'source_id': source, 'amount_paise': 100_000, 'allocation_date': day})


def test_an_advance_or_supplier_credit_cannot_be_applied_to_a_bill_before_the_bill_or_the_source(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    with SessionLocal() as db:
        bank = db.scalar(select(RegisteredBank.id).where(RegisteredBank.entity_id == entity))
    save(admin, propose(admin, 'finance_enable_advances', {'entity_id': entity, 'advance_code': 'FICT_ADV'}))
    advance = save(admin, propose(admin, 'finance_advance', {
        'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'bank_id': bank, 'amount_paise': 1_000_000,
        'payment_reference': 'FICT-ADV-ORDER', 'idempotency_key': 'fict-adv-order-b', 'payment_date': '2026-04-12'}))
    bill = _bill(admin, entity, vid, pid, cement)                         # dated 2026-04-10

    r = _allocate(admin, bill, 'advance', advance['id'], '2026-04-09')
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'The date applied cannot be earlier than bill INT-001\'s date (2026-04-10).'
    r = _allocate(admin, bill, 'advance', advance['id'], '2026-04-11')
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'The date applied cannot be earlier than the date the advance was paid (2026-04-12).'
    assert _allocate(admin, bill, 'advance', advance['id'], '2026-04-12').status_code == 200

    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-ORDER-1', 500_000).json())   # dated 2026-04-12
    from studioos.db import FinanceVendorCredit
    with SessionLocal() as db:
        credit = db.scalar(select(FinanceVendorCredit.id).where(FinanceVendorCredit.note_number == 'DN-ORDER-1'))
    r = _allocate(admin, bill, 'vendor_credit', credit, '2026-04-11')
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'The date applied cannot be earlier than the supplier credit date (2026-04-12).'
