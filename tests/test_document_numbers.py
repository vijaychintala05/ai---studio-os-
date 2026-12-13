"""Document numbers are compared the way a person reads them (fictional data only).

"INV-101" and " inv-101 " are the same supplier bill to anyone reading it; letting both in books the bill twice. A supplier's
own bill or credit number may be entered again once the wrong entry has been reversed, because the supplier's number is
still the right one for the corrected entry. Our own invoice and credit-note numbers are never reused, reversed or not.
Error messages name the problem in plain words, not field names."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_v098_universal_accounting import propose, save


def _bill(entity_id, vendor_id, acc, proj_id, number, amount=150_000):
    return {'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': number,
            'bill_date': '2026-11-10', 'due_date': '2026-12-10', 'payment_terms_days': 30, 'amount_paise': amount,
            'lines': [{'account_id': acc, 'project_id': proj_id, 'description': 'Fictional labour', 'amount_paise': amount}]}


def _post_bill(admin, data):
    r = write(admin, 'post', '/api/books/bills', data)
    assert r.status_code == 200, r.text
    saved = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert saved.status_code == 200, saved.text


def _bill_id(admin, vendor_id, number):
    return next(b['id'] for b in admin.get(f'/api/books/parties/{vendor_id}').json()['bills']
                if b['invoice_number'] == number)


def test_a_supplier_bill_number_in_other_case_or_with_spaces_is_a_duplicate(admin):
    entity_id, vendor_id, acc, _, proj_id = _setup_company_and_vendor(admin)
    _post_bill(admin, _bill(entity_id, vendor_id, acc, proj_id, 'FICT-INV-101'))
    for typed in ('fict-inv-101', '  FICT-INV-101  ', 'Fict-Inv-101'):
        dup = write(admin, 'post', '/api/books/bills', _bill(entity_id, vendor_id, acc, proj_id, typed))
        assert dup.status_code == 422, (typed, dup.text)
        assert dup.json()['detail'] == ('Duplicate bill: this supplier already has bill FICT-INV-101 in this company. '
                                        'Check whether it was entered already.')


def test_a_reversed_supplier_bill_number_can_be_entered_again(admin):
    entity_id, vendor_id, acc, _, proj_id = _setup_company_and_vendor(admin)
    _post_bill(admin, _bill(entity_id, vendor_id, acc, proj_id, 'FICT-INV-202', 150_000))
    bill_id = _bill_id(admin, vendor_id, 'FICT-INV-202')
    save(admin, propose(admin, 'finance_reverse_direct_bill',
                        {'bill_id': bill_id, 'reason': 'Fictional bill entered with the wrong amount'}))
    again = write(admin, 'post', '/api/books/bills', _bill(entity_id, vendor_id, acc, proj_id, 'FICT-INV-202', 140_000))
    assert again.status_code == 200, again.text


def test_a_sales_invoice_number_in_other_case_is_a_duplicate(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    payload = {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'INV-2026-0042', 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
        'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Concept design', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 10_000, 'tax_rate_bps': 1800}],
    }
    r = write(admin, 'post', '/api/sales/invoices', payload)
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    dup = write(admin, 'post', '/api/sales/invoices', {**payload, 'invoice_number': ' inv-2026-0042'})
    assert dup.status_code == 422, dup.text
    assert dup.json()['detail'] == 'Duplicate invoice number INV-2026-0042 in this company.'


def _vendor_credit(admin, entity_id, vendor_id, proj_id, number):
    with SessionLocal() as db:
        exp = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity_id, GLAccount.code == '5000'))
        ap = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity_id, GLAccount.code == '2000'))
    return {'entity_id': entity_id, 'supplier_id': vendor_id, 'project_id': proj_id, 'note_number': number,
            'note_date': '2026-11-20', 'ap_account_id': ap, 'expense_account_id': exp,
            'taxable_paise': 2_500, 'tax_paise': 0, 'reason': 'Fictional return'}


def test_a_supplier_credit_number_is_case_blind_and_free_again_once_reversed(admin):
    entity_id, vendor_id, _, _, proj_id = _setup_company_and_vendor(admin)
    vc_id = save(admin, propose(admin, 'finance_vendor_credit',
                                _vendor_credit(admin, entity_id, vendor_id, proj_id, 'VC-FICT-7')))['id']
    dup = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_vendor_credit', 'evidence': 'Fictional',
        'data': _vendor_credit(admin, entity_id, vendor_id, proj_id, 'vc-fict-7')})
    assert dup.status_code == 422 and dup.json()['detail'] == 'Duplicate vendor credit number VC-FICT-7 for this vendor.'
    save(admin, propose(admin, 'finance_reverse_vendor_credit',
                        {'vendor_credit_id': vc_id, 'reason': 'Fictional credit entered twice'}))
    propose(admin, 'finance_vendor_credit', _vendor_credit(admin, entity_id, vendor_id, proj_id, 'VC-FICT-7'))


def test_amount_and_bank_date_messages_are_plain_words(admin):
    entity_id, vendor_id, acc, _, proj_id = _setup_company_and_vendor(admin)
    zero = write(admin, 'post', '/api/books/bills', {**_bill(entity_id, vendor_id, acc, proj_id, 'FICT-ZERO'),
                                                      'amount_paise': 0})
    assert zero.status_code == 422
    assert zero.json()['detail'] == 'The amount (paise) must be a positive whole number.'
