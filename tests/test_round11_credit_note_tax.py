"""A credit note against an invoice can take back at most the GST that invoice charged (fictional data only).

Before, a credit note for ₹100 taxable could carry ₹10,000 of GST against an invoice that charged ₹1,800, which
cut the output GST in the returns by tax that was never charged. Zoho works the credit note's tax out of the
invoice's own rates, so it can never go past it."""
from __future__ import annotations

from .conftest import write
from .test_books_ageing_due_date import _day, _invoice
from .test_v098_universal_accounting import save
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def _draft(entity, cid, pid, number, taxable, tax, invoice_id):
    return {'entity_id': entity, 'client_id': cid, 'project_id': pid, 'note_number': number,
            'note_date': _day(0), 'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id,
            'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id,
            'taxable_paise': taxable, 'tax_paise': tax, 'reason': 'Fictional credit', 'invoice_id': invoice_id}


def _propose(admin, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_credit_note', 'data': data,
                                                              'evidence': 'Fictional credit note tax check'})


def test_credit_note_cannot_take_back_more_gst_than_the_invoice_charged(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    _invoice(admin, entity, cid, pid, 'CN-TAX-INV', invoice_days_ago=0, due_in=30)   # ₹10,000 + ₹1,800 GST
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]['id']

    too_much = _propose(admin, _draft(entity, cid, pid, 'CN-TAX-1', 10_000, 200_000, inv_id))
    assert too_much.status_code == 422 and 'GST left on invoice CN-TAX-INV' in too_much.text, too_much.text

    first = _propose(admin, _draft(entity, cid, pid, 'CN-TAX-2', 500_000, 90_000, inv_id))
    assert first.status_code == 200, first.text
    save(admin, first.json())
    second = _propose(admin, _draft(entity, cid, pid, 'CN-TAX-3', 100_000, 90_001, inv_id))
    assert second.status_code == 422 and '₹900.00' in second.text, second.text
    exact = _propose(admin, _draft(entity, cid, pid, 'CN-TAX-4', 100_000, 90_000, inv_id))
    assert exact.status_code == 200, exact.text


def test_supplier_credit_cannot_take_back_more_gst_than_the_bill_charged(admin):
    from .test_integrity_direct_bills import _bill
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement, number='VC-TAX-BILL')   # ₹20,000 + ₹3,600 GST

    def credit(number, taxable, tax):
        return write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_vendor_credit', 'evidence': 'Fictional', 'data': {
            'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'note_number': number, 'note_date': '2026-04-12',
            'ap_account_id': ap.id, 'expense_account_id': cement.id, 'tax_account_id': _acc_by_code(entity, 'INPUT_CGST').id,
            'sgst_account_id': _acc_by_code(entity, 'INPUT_SGST').id,
            'taxable_paise': taxable, 'tax_paise': tax, 'reason': 'Fictional return', 'bill_id': bill}})

    too_much = credit('VC-TAX-1', 10_000, 400_000)
    assert too_much.status_code == 422 and 'GST left on bill VC-TAX-BILL' in too_much.text, too_much.text
    assert credit('VC-TAX-2', 100_000, 360_000).status_code == 200
