"""Books lists every supplier bill, paid or not, with a plain status, like Zoho's Bills list (fictional data only).

Before this, Books only listed bills that were still owed (Bills due & Pay). Once a bill was paid or reversed it could
only be found again by opening the supplier's page and knowing who the supplier was."""
from __future__ import annotations

import pathlib

from .conftest import write
from .test_integrity_direct_bills import _bill
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _bills(client):
    r = client.get('/api/books/bills-list')
    assert r.status_code == 200, r.text
    return r.json()


def _pay(admin, entity, bill, amount, key):
    save(admin, propose(admin, 'finance_direct_bill_payment', {
        'bill_id': bill, 'paid_through_id': _acc_by_code(entity, '1000').id, 'amount_paise': amount,
        'payment_reference': f'UTR-{key}', 'payment_date': '2026-04-15', 'idempotency_key': key}))


def test_paid_part_paid_unpaid_and_reversed_bills_all_show_with_their_status(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    unpaid = _bill(admin, entity, vid, pid, cement, number='ALL-UNPAID')
    part = _bill(admin, entity, vid, pid, cement, number='ALL-PART')
    paid = _bill(admin, entity, vid, pid, cement, number='ALL-PAID')
    gone = _bill(admin, entity, vid, pid, cement, number='ALL-GONE')
    _pay(admin, entity, part, 1_000_000, 'all-part')
    _pay(admin, entity, paid, 2_340_000, 'all-paid')
    r = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_direct_bill', 'data': {'bill_id': gone, 'reason': 'Fictional duplicate bill'},
        'evidence': 'Fictional reversal'})
    assert r.status_code == 200, r.text
    save(admin, r.json())

    d = _bills(admin)
    rows = {b['invoice_number']: b for b in d['bills']}
    assert {'ALL-UNPAID', 'ALL-PART', 'ALL-PAID', 'ALL-GONE'} <= set(rows)
    late = rows['ALL-UNPAID']['days_overdue'] > 0      # due 10 May 2026: late or not depends on today's date
    assert rows['ALL-UNPAID']['status'] == ('Overdue' if late else 'Open')
    assert rows['ALL-PART']['owed_paise'] == 1_340_000
    assert rows['ALL-PART']['status'] == ('Overdue' if late else 'Partly paid')
    assert rows['ALL-PAID']['status'] == 'Paid' and rows['ALL-PAID']['owed_paise'] == 0
    assert rows['ALL-GONE']['status'] == 'Reversed' and rows['ALL-GONE']['owed_paise'] == 0
    assert all(rows[n]['supplier_id'] == vid and rows[n]['supplier_name'] for n in rows)
    assert all(rows[n]['kind'] == 'direct_bill' for n in rows)
    assert sum(d['counts'].values()) == d['total'] == len(d['bills'])
    assert unpaid != paid


def test_books_has_an_all_bills_drawer_with_status_filters_and_search():
    books = (STATIC / 'books.js').read_text()
    ux = (STATIC / 'sense_ux.js').read_text()
    assert 'data-sense-new="bills"' in books and 'function bkAllBillsHtml' in books
    assert 'data-bk-bills-filter' in books and 'data-bk-bills-search' in books
    # All bills is now a full page (moneylists.js); the menu item and the old button both open it.
    assert "['expenses', 'bills', 'paid', 'contacts'].includes(actionId)" in ux
    assert "url: () => '/api/books/bills-list'" in (STATIC / 'moneylists.js').read_text()
