"""An advance applied to a supplier bill by mistake can be undone through approval: the bill is owed again and the
money goes back to the supplier's unused advance. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import FinanceDirectBillAllocation, FinanceVendorCredit, RegisteredBank, SessionLocal
from studioos.direct_bills import direct_bill_outstanding

from .conftest import write
from .test_books_balance_consistency import BILL_PAYABLE, _vendor_credit
from .test_integrity_direct_bills import _assert_clean, _bill
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def _undo(admin, allocation_id, reason='Fictional advance applied to the wrong bill'):
    return write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_direct_bill_allocation', 'evidence': 'Reverse applied advance from bill details',
        'data': {'allocation_id': allocation_id, 'reason': reason}})


def _advance_on_bill(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    with SessionLocal() as db:
        bank = db.scalar(select(RegisteredBank.id).where(RegisteredBank.entity_id == entity))
    save(admin, propose(admin, 'finance_enable_advances', {'entity_id': entity, 'advance_code': 'FICT_ADV'}))
    advance = save(admin, propose(admin, 'finance_advance', {
        'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'bank_id': bank, 'amount_paise': 1_000_000,
        'payment_reference': 'FICT-ADV-UNDO-1', 'idempotency_key': 'fict-adv-undo-1'}))
    bill = _bill(admin, entity, vid, pid, cement)
    r = write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': 'advance', 'source_id': advance['id'],
        'amount_paise': 600_000, 'allocation_date': '2026-04-14'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    with SessionLocal() as db:
        alloc = db.scalar(select(FinanceDirectBillAllocation.id).where(FinanceDirectBillAllocation.bill_id == bill))
    return entity, pid, vid, bill, alloc


def test_an_advance_applied_to_a_supplier_bill_can_be_undone_through_approval(admin):
    entity, _, vid, bill, alloc = _advance_on_bill(admin)
    assert admin.get(f'/api/books/parties/{vid}').json()['unallocated_advance_paise'] == 400_000

    r = _undo(admin, alloc)
    assert r.status_code == 200, r.text
    save(admin, r.json())

    with SessionLocal() as db:
        assert direct_bill_outstanding(db, bill) == BILL_PAYABLE
    party = admin.get(f'/api/books/parties/{vid}').json()
    assert party['unallocated_advance_paise'] == 1_000_000
    assert party['owed_paise'] == BILL_PAYABLE
    history = admin.get(f'/api/books/bills/{bill}/payment-history').json()
    row = next(x for x in history['rows'] if x['kind'] == 'advance')
    assert row['reversed'] is True and row['source_kind'] == 'advance'
    _assert_clean(admin, entity, BILL_PAYABLE)

    again = _undo(admin, alloc)
    assert again.status_code == 422 and 'already been undone' in again.text


def test_undoing_an_applied_advance_needs_a_reason(admin):
    _, _, _, _, alloc = _advance_on_bill(admin)
    r = _undo(admin, alloc, reason='no')
    assert r.status_code == 422, r.text


def test_a_supplier_credit_applied_to_a_bill_can_be_undone_through_approval(admin):
    # v87: before, this was refused ("no undo yet"); now it is undone by a record of the undo, since it has no journal.
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-UNDO-1', 500_000).json())
    with SessionLocal() as db:
        credit = db.scalar(select(FinanceVendorCredit.id).where(FinanceVendorCredit.note_number == 'DN-UNDO-1'))
    r = write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': 'vendor_credit', 'source_id': credit,
        'amount_paise': 500_000, 'allocation_date': '2026-04-14'})
    save(admin, r.json())
    with SessionLocal() as db:
        alloc = db.scalar(select(FinanceDirectBillAllocation.id).where(FinanceDirectBillAllocation.bill_id == bill))
    undo = _undo(admin, alloc)
    assert undo.status_code == 200, undo.text
    assert 'supplier credit' in undo.json()['accounting_preview']['summary'].lower()


def test_once_its_applied_advance_is_undone_the_bill_itself_can_be_reversed(admin):
    entity, _, vid, bill, alloc = _advance_on_bill(admin)
    blocked = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_direct_bill', 'evidence': 'Fictional', 'data': {'bill_id': bill, 'reason': 'Fictional wrong bill'}})
    assert blocked.status_code == 422 and 'applied advance' in blocked.text
    save(admin, _undo(admin, alloc).json())
    ok = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_direct_bill', 'evidence': 'Fictional', 'data': {'bill_id': bill, 'reason': 'Fictional wrong bill'}})
    assert ok.status_code == 200, ok.text
    save(admin, ok.json())
    assert admin.get(f'/api/books/parties/{vid}').json()['unallocated_advance_paise'] == 1_000_000
    _assert_clean(admin, entity, 0)
