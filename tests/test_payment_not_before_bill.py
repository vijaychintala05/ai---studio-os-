"""A supplier payment or a supplier credit cannot be dated before the bill it settles (fictional data only).

Client receipts and credit notes already could not be dated before their invoice, and an advance or credit applied to a
bill could not be dated before the bill. A payment against a bill, and a supplier credit raised on a bill, could: the
books then showed money paid for a bill that did not exist yet, and the payables for that earlier date were wrong.
"""
from tests.conftest import write
from tests.test_books_balance_consistency import _vendor_credit
from tests.test_integrity_direct_bills import _bill
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def _pay(admin, entity, bill, day, key):
    due = admin.get('/api/books/bills-due').json()
    bank = due['paying_accounts'][str(entity)][0]['id']
    return write(admin, 'post', '/api/books/pay-selected', {
        'entity_id': entity, 'paid_through_id': bank, 'payment_date': day, 'payment_reference': f'UTR-{key}',
        'items': [{'kind': 'direct_bill', 'bill_id': bill, 'amount_paise': 10_000}], 'request_key': key})


def test_a_bill_payment_cannot_be_dated_before_the_bill(admin):
    entity, pid, vid = _setup_with_chart(admin)
    bill = _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'))         # dated 2026-04-10
    early = _pay(admin, entity, bill, '2026-04-09', 'fict-pay-early')
    assert early.status_code == 422, early.text
    assert early.json()['detail'].startswith("The payment date cannot be earlier than bill INT-001's date (2026-04-10).")
    assert 'supplier advance' in early.json()['detail']
    assert _pay(admin, entity, bill, '2026-04-10', 'fict-pay-same-day').status_code == 200


def test_a_supplier_credit_on_a_bill_cannot_be_dated_before_the_bill(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)                                   # dated 2026-04-10
    data = {'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'note_number': 'DN-EARLY-1',
            'note_date': '2026-04-09', 'ap_account_id': ap.id, 'expense_account_id': cement.id,
            'taxable_paise': 10_000, 'tax_paise': 0, 'reason': 'Fictional return', 'bill_id': bill}
    early = write(admin, 'post', '/api/universal/proposals',
                  {'kind': 'finance_vendor_credit', 'data': data, 'evidence': 'Fictional supplier credit'})
    assert early.status_code == 422, early.text
    assert early.json()['detail'] == "The supplier credit date cannot be earlier than bill INT-001's date (2026-04-10)."
    assert _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-LATER-1', 10_000, bill=bill).status_code == 200
