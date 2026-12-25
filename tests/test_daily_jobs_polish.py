"""Daily jobs read in plain words (fictional data only).

A walk-through of the everyday Books jobs (quote, invoice, payment, supplier bill and payment) found screens that
showed the app's own internal words: "undefined Cash in Hand" in the Pay from list, "finance direct bill payment
bill 1 paid through 3" in the review panel, "CARPENTRY_LABOUR · Carpentry Labour" in account lists, and a raw
"sha256:..." line in Home's recent activity. These tests keep each of those in plain words."""
from __future__ import annotations

import pathlib
import re

from .test_integrity_direct_bills import _bill
from .test_v098_universal_accounting import project, propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def js(name):
    return (STATIC / name).read_text(encoding='utf-8')


# ---------------------------------------------------------------- the Pay from list and account names

def test_pay_from_label_never_prints_a_missing_account_code(admin):
    entity, pid, vid = _setup_with_chart(admin)
    _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='POLISH-1')
    paying = admin.get('/api/books/bills-due').json()['paying_accounts'][str(entity)]
    assert paying and all('code' not in a for a in paying)        # these rows carry no code, so the label must not use one
    books = js('books.js')
    label = books[books.index('function bkBankBalanceLabel'):]
    label = label[:label.index('\n}\n')]
    assert 'acc.code' not in label
    assert 'accountName(acc)' in label


def test_account_lists_show_the_account_name_not_its_code():
    app = js('app.js')
    assert 'function accountName(' in app
    joined = re.compile(r"""\.code\s*\+\s*['"]\s*(?:·\s*)?['"]\s*\+\s*\w+\.name""")
    for name in ('books.js', 'sense_ux.js'):
        assert not joined.search(js(name)), f'{name} still shows "CODE · Name" in an account list'
    assert "x.code ? x.code + ' ' : ''" not in js('reports.js')      # Profit & Loss rows read "Design Fees", not "DESIGN_FEES Design Fees"


# ---------------------------------------------------------------- the review panel after saving

def test_review_panel_names_the_bill_and_the_bank_for_a_bill_payment(admin):
    entity, pid, vid = _setup_with_chart(admin)
    bill = _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='POLISH-PAY')
    bank = _acc_by_code(entity, '1000')
    ticket = propose(admin, 'finance_direct_bill_payment', {
        'bill_id': bill, 'paid_through_id': bank.id, 'amount_paise': 1_000_000, 'payment_reference': 'UTR-POLISH',
        'payment_date': '2026-04-15', 'idempotency_key': 'polish-pay'})['ticket_id']
    item = admin.get(f'/api/tickets/{ticket}').json()['items'][0]
    assert item['title'] == 'Bill payment'
    assert item['display_values']['paid_through_id'] == bank.name
    assert item['display_values']['bill_id'] == 'POLISH-PAY'


def test_company_setup_has_a_plain_title(admin):
    ticket = propose(admin, 'finance_setup', {
        'state_code': '29', 'entity_name': 'Fictional Polish Interiors Pvt Ltd', 'expense_code': '5000', 'ap_code': '2100',
        'bank_code': '1000', 'bank_name': 'Fictional Current Account', 'bank_masked': '****4321'})['ticket_id']
    assert admin.get(f'/api/tickets/{ticket}').json()['items'][0]['title'] == 'Company and bank setup'


def test_review_panel_uses_the_plain_title_and_hides_raw_ids():
    ux = js('sense_ux.js')
    rows = ux[ux.index('function senseReviewRows'):ux.index('async function senseOfferImmediateReview')]
    assert 'it.title' in rows                         # "Bill payment", not "finance direct bill payment"
    assert "/(?:^|_)id$/" in rows                      # an id the server could not name is left out, not shown as "bill 1"


def test_saving_from_the_review_panel_says_so_in_plain_words():
    ux = js('sense_ux.js')
    assert 'approved and posted.`' not in ux
    assert "notify('Approved and saved.', false, null, savedNext(saved))" in ux


# ---------------------------------------------------------------- forms in the side panel

def test_side_panel_forms_show_one_title_and_one_close():
    css = (STATIC / 'money.css').read_text(encoding='utf-8')
    assert '#senseDrawerBody > .money-inline-panel > .panel-head' in css


def test_suppliers_are_called_suppliers():
    assert 'Send vendor for approval' not in js('books.js')
    assert "vendor: 'supplier'" in js('quickadd.js')


# ---------------------------------------------------------------- receipts

def test_receipt_starts_in_the_only_bank_account(admin):
    entity, _pid, _vid = _setup_with_chart(admin)
    company = next(c for c in admin.get('/api/sales/options').json()['companies'] if c['id'] == entity)
    assert company['accounts']['deposit'] == _acc_by_code(entity, '1000').id
    sales = js('sales.js')
    assert 'company.accounts?.deposit' in sales


# ---------------------------------------------------------------- Home's recent activity

def test_home_activity_shows_what_happened_not_bookkeeping_lines(admin):
    project(admin)
    rows = admin.get('/api/activity').json()
    plain = {r['description']: r.get('plain') for r in rows}
    commit = next(d for d in plain if re.match(r'Ticket #\d+, item #\d+: create_project$', d))
    assert re.fullmatch(r'Saved: New project, Fictional \w.*', plain[commit])     # which project, too
    app = js('app.js')
    assert "'ticket_content_fingerprint'" in app and "'commit_ticket'" in app
    assert 'ACTIVITY_BOOKKEEPING.has(a.action)' in js('home.js')   # Home's activity list (homeFeed) leaves the bookkeeping lines out


def test_picking_a_cash_account_fills_the_reference_with_cash():
    books = js('books.js')
    assert "['paid_through_id', 'deposit_account_id'].includes(sel.name)" in books
    assert "ref.value = 'Cash'" in books
    assert 'Show all suppliers' in books and 'Show all vendors' not in books


def test_home_activity_names_an_owner_approved_bill_in_plain_words(admin):
    entity, pid, vid = _setup_with_chart(admin)
    _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='POLISH-SELF')
    rows = admin.get('/api/activity').json()
    own = [r['plain'] for r in rows if r['action'] == 'owner_self_approval']
    assert own and own[0] == 'Owner approved their own entry: Supplier bill'
