"""A supplier credit raised against a bill can't be dated before that bill, the same rule a client credit note
already follows for its invoice. Fictional data only."""
from tests.conftest import write
from tests.test_integrity_direct_bills import _bill
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def _credit(admin, entity, vid, pid, ap, cement, number, note_date, bill=None):
    data = {'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'note_number': number,
            'note_date': note_date, 'ap_account_id': ap.id, 'expense_account_id': cement.id,
            'taxable_paise': 100_000, 'tax_paise': 0, 'reason': 'Fictional return'}
    if bill is not None:
        data['bill_id'] = bill
    return write(admin, 'post', '/api/universal/proposals',
                 {'kind': 'finance_vendor_credit', 'data': data, 'evidence': 'Fictional supplier credit'})


def test_supplier_credit_on_a_bill_cannot_be_dated_before_the_bill(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement, number='VC-DATE-1')            # dated 2026-04-10
    r = _credit(admin, entity, vid, pid, ap, cement, 'DN-DATE-1', '2026-04-09', bill=bill)
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == "The supplier credit date cannot be earlier than bill VC-DATE-1's date (2026-04-10)."
    assert _credit(admin, entity, vid, pid, ap, cement, 'DN-DATE-2', '2026-04-10', bill=bill).status_code == 200
    # A credit not tied to a bill has no bill date to respect.
    assert _credit(admin, entity, vid, pid, ap, cement, 'DN-DATE-3', '2026-04-09').status_code == 200
