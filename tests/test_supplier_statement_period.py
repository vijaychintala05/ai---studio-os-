"""A supplier's page and statement PDF give the account for a period: the opening balance, each bill, payment and
credit with the balance after it, and the closing balance, like Zoho's statement of account (fictional data only).

Before this, the supplier page and its statement PDF only showed what was owed today. There was no way to see or send
what was owed at the start of a month, what happened in it and what was owed at its end."""
from __future__ import annotations

import pathlib

from tests.test_integrity_direct_bills import _bill
from tests.test_v098_universal_accounting import propose, save
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _setup(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)                     # 2026-04-10, 23,400 owed after TDS
    save(admin, propose(admin, 'finance_vendor_credit', {
        'entity_id': entity, 'supplier_id': vid, 'bill_id': bill, 'project_id': pid, 'note_number': 'DN-AC-1', 'note_date': '2026-04-12',
        'ap_account_id': ap.id, 'expense_account_id': cement.id, 'taxable_paise': 500_000, 'tax_paise': 0, 'reason': 'Fictional return'}))
    save(admin, propose(admin, 'finance_vendor_credit', {
        'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'note_number': 'DN-AC-2', 'note_date': '2026-04-13',
        'ap_account_id': ap.id, 'expense_account_id': cement.id, 'taxable_paise': 300_000, 'tax_paise': 0, 'reason': 'Fictional goodwill credit'}))
    save(admin, propose(admin, 'finance_direct_bill_payment', {
        'bill_id': bill, 'paid_through_id': _acc_by_code(entity, '1000').id, 'amount_paise': 1_000_000,
        'payment_reference': 'UTR-AC-1', 'payment_date': '2026-04-15', 'idempotency_key': 'ac-pay-1'}))
    return vid


def test_the_supplier_account_runs_from_opening_to_closing_balance(admin):
    vid = _setup(admin)
    page = admin.get(f'/api/books/parties/{vid}').json()
    acc = page['account']
    assert acc['opening_balance_paise'] == 0
    assert [(r['kind'], r['reference'], r['balance_paise']) for r in acc['activity']] == [
        ('bill', 'INT-001', 2_340_000), ('supplier_credit', 'DN-AC-1', 1_840_000),
        ('supplier_credit', 'DN-AC-2', 1_540_000), ('payment', 'UTR-AC-1', 540_000)]
    assert acc['closing_balance_paise'] == 540_000 == page['owed_paise'] - 300_000   # owed on bills, less the unused credit

    period = admin.get(f'/api/books/parties/{vid}?date_from=2026-04-13&date_to=2026-04-14').json()['account']
    assert period['opening_balance_paise'] == 1_840_000
    assert [(r['reference'], r['balance_paise']) for r in period['activity']] == [('DN-AC-2', 1_540_000)]
    assert period['closing_balance_paise'] == 1_540_000


def test_bad_dates_are_refused_and_the_pdf_follows_the_period(admin, monkeypatch):
    vid = _setup(admin)
    bad = admin.get(f'/api/books/parties/{vid}?date_to=2026-02-30')
    assert bad.status_code == 422 and 'To date must be a real day' in bad.json()['detail']
    assert admin.get(f'/api/books/parties/{vid}?date_from=2026-05-01&date_to=2026-04-01').status_code == 422
    import studioos.pdf_designs as designs
    seen, real = {}, designs._vs_account

    def spy(d, look):
        seen['account'] = d.get('account')
        return real(d, look)
    monkeypatch.setattr(designs, '_vs_account', spy)
    pdf = admin.get(f'/api/books/parties/{vid}/statement.pdf?date_from=2026-04-13')
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'
    assert seen['account']['opening_balance_paise'] == 1_840_000 and seen['account']['closing_balance_paise'] == 540_000


def test_the_supplier_page_has_the_period_and_running_balance():
    js = (STATIC / 'books.js').read_text()
    assert 'id="bkPartyFrom"' in js and 'id="bkPartyTo"' in js and "bkPartyUrl(p.id, '/statement.pdf')" in js
    assert 'Opening balance' in js and 'Closing balance' in js and 'bkSupplierAccount(d.account)' in js


def test_a_purchase_order_bill_and_its_payment_are_on_the_account(admin):
    from tests.test_books_party import books
    _, supplier, _ = books(admin)
    page = admin.get(f'/api/books/parties/{supplier}').json()
    acc = page['account']
    assert [(r['kind'], r['reference']) for r in acc['activity']] == [('bill', 'FICT-BOOKS-BILL'), ('payment', 'FICT-BOOKS-PAY')]
    assert acc['activity'][-1]['balance_paise'] == acc['closing_balance_paise'] == page['owed_paise'] == 3_000_000
