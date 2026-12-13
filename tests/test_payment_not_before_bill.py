"""A supplier payment can't be dated before its bill, as a client receipt can't be dated before its invoice.
Money paid before the bill is a supplier advance. Fictional data only."""
from .test_integrity_direct_bills import _bill
from .test_money_document_dates import bill_data, draft
from .test_v0913_finance_assurance import _start
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def test_direct_bill_payment_cannot_be_dated_before_the_bill(admin):
    entity, pid, vid = _setup_with_chart(admin)
    bill = _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='EARLY-PAY-1', date='2026-04-10')
    pay = {'bill_id': bill, 'paid_through_id': _acc_by_code(entity, '1000').id, 'amount_paise': 100_000,
           'payment_reference': 'UTR-EARLY-1', 'payment_date': '2026-04-09', 'idempotency_key': 'early-pay-1'}
    early = draft(admin, 'finance_direct_bill_payment', pay)
    assert early.status_code == 422 and "earlier than bill EARLY-PAY-1's date (2026-04-10)" in early.text
    assert 'supplier advance' in early.text
    save(admin, propose(admin, 'finance_direct_bill_payment', {**pay, 'payment_date': '2026-04-10'}))


def test_po_bill_payment_cannot_be_dated_before_the_bill(admin):
    _, _, _, po, bank, _ = _start(admin)
    bill = save(admin, draft(admin, 'finance_bill', bill_data(po)).json())          # bill dated 2026-08-31
    pay = {'bill_id': bill['id'], 'bank_id': bank, 'amount_paise': 1_000_000, 'payment_date': '2026-08-30',
           'payment_reference': 'FICT-EARLY-PO-PAY', 'idempotency_key': 'fictional-early-po-pay'}
    early = draft(admin, 'finance_payment', pay)
    assert early.status_code == 422 and "earlier than bill FICT-DATED-BILL's date (2026-08-31)" in early.text
    on_time = draft(admin, 'finance_payment', {**pay, 'payment_date': '2026-08-31'})
    assert on_time.status_code == 200, on_time.text
