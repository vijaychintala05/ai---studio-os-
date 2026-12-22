"""Books lists every payment made to suppliers in one place, like Zoho's Payments Made list (fictional data only).

Before this, a supplier payment could only be found on that supplier's own page, so finding "what did we pay last
week" meant opening each supplier in turn. Payments received (money in) already had a company-wide list."""
from __future__ import annotations

import pathlib

from .test_all_bills_list import _pay
from .test_integrity_direct_bills import _bill
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def test_payments_to_suppliers_show_in_one_list_with_bill_supplier_and_pdf_kind(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    first = _bill(admin, entity, vid, pid, cement, number='PM-ONE')
    second = _bill(admin, entity, vid, pid, cement, number='PM-TWO')
    _pay(admin, entity, first, 1_000_000, 'pm-one')
    _pay(admin, entity, second, 2_340_000, 'pm-two')

    r = admin.get('/api/books/payments-made')
    assert r.status_code == 200, r.text
    d = r.json()
    rows = {p['bill_number']: p for p in d['payments']}
    assert {'PM-ONE', 'PM-TWO'} <= set(rows)
    assert rows['PM-ONE']['amount_paise'] == 1_000_000 and rows['PM-TWO']['amount_paise'] == 2_340_000
    assert rows['PM-ONE']['supplier_id'] == vid and rows['PM-ONE']['supplier_name']
    assert rows['PM-ONE']['pdf_kind'] == 'direct' and rows['PM-ONE']['reference'] == 'UTR-pm-one'
    assert rows['PM-ONE']['payment_date'] == '2026-04-15' and rows['PM-ONE']['company']
    assert d['total_paise'] == sum(p['amount_paise'] for p in d['payments'])


def test_books_has_a_payments_made_drawer_with_search():
    books = (STATIC / 'books.js').read_text()
    ux = (STATIC / 'sense_ux.js').read_text()
    assert 'data-sense-new="paid"' in books and 'function bkPaymentsMadeHtml' in books
    assert 'data-bk-paid-search' in books
    # Payments made is now a full page (moneylists.js); the menu item and the old button both open it.
    assert "['expenses', 'bills', 'paid', 'contacts'].includes(actionId)" in ux
    assert "url: () => '/api/books/payments-made'" in (STATIC / 'moneylists.js').read_text()
