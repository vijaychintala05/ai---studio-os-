"""Supplier credits are listed on the supplier's contact page (fictional data only).

Before this, a supplier credit that was not tied to a bill could not be seen or reversed anywhere: only credits on a
bill showed, inside that bill's details. The supplier page now lists every posted credit, what is still unused, which
bill it was used against, and whether it can still be reversed."""
from __future__ import annotations

import pathlib

from sqlalchemy import select

from studioos.db import FinanceVendorCredit, SessionLocal

from .conftest import write
from .test_books_balance_consistency import BILL_PAYABLE, _vendor_credit
from .test_integrity_direct_bills import _bill
from .test_v098_universal_accounting import save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def _credit_id(number):
    with SessionLocal() as db:
        return db.scalar(select(FinanceVendorCredit.id).where(FinanceVendorCredit.note_number == number))


def _credits(admin, vid):
    return {c['note_number']: c for c in admin.get(f'/api/books/parties/{vid}').json()['credits']}


def test_a_credit_not_tied_to_a_bill_is_listed_and_can_be_reversed(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-LIST-1', 300_000).json())
    row = _credits(admin, vid)['DN-LIST-1']
    assert row['total_paise'] == 300_000 and row['unused_paise'] == 300_000
    assert row['can_reverse'] is True and row['reversed'] is False and row['bill_number'] is None

    r = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_vendor_credit',
        'data': {'vendor_credit_id': row['id'], 'reason': 'Fictional duplicate'}, 'evidence': 'Fictional reversal'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    row = _credits(admin, vid)['DN-LIST-1']
    assert row['reversed'] is True and row['can_reverse'] is False and row['unused_paise'] == 0


def test_a_credit_used_against_a_bill_says_why_it_cannot_be_reversed(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-LIST-2', 200_000).json())
    credit = _credit_id('DN-LIST-2')
    r = write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': 'vendor_credit', 'source_id': credit,
        'amount_paise': 200_000, 'allocation_date': '2026-04-14'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    row = _credits(admin, vid)['DN-LIST-2']
    assert row['applied_to'] and row['unused_paise'] == 0
    assert row['can_reverse'] is False and 'Undo that on the bill first' in row['blocked_reason']

    # A credit written against a bill shows that bill's number.
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-LIST-3', 100_000, bill=bill).json())
    assert _credits(admin, vid)['DN-LIST-3']['bill_number']
    assert BILL_PAYABLE > 300_000


def test_the_supplier_page_has_a_credits_table_with_a_reverse_button():
    js = (pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js').read_text()
    assert 'function bkSupplierCredits' in js
    assert 'data-bk-reverse-credit' in js
    assert "kind: 'finance_reverse_vendor_credit'" in js
