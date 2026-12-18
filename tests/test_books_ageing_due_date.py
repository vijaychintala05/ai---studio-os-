"""Ageing counts from the due date, like Zoho Books (fictional data only).

A bill or invoice that is not due yet, or is due today, sits in its own "not due" column; once late it moves through
1-30, 31-60, 61-90 and over-90 days late. The Books home, the supplier page, the payables ageing report
and the receivables ageing report all bucket the same way, and the Books home also shows what clients owe."""
from __future__ import annotations

from tests.format_js import FORMAT_JS

from datetime import timedelta

from studioos.chart_of_accounts import local_today

from .conftest import write
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _approve_ticket, _client, _setup_with_chart

EMPTY = {'not_due': 0, 'current': 0, 'days_31_60': 0, 'days_61_90': 0, 'over_90': 0}


def _day(offset):
    return (local_today() + timedelta(days=offset)).isoformat()


def _bill(admin, entity, vid, pid, cement, number, bill_days_ago, terms, taxable=1_000_000):
    """A direct bill with no TDS: owed = taxable + 18% GST."""
    r = write(admin, 'post', '/api/books/bills', {
        'entity_id': entity, 'supplier_id': vid, 'invoice_number': number,
        'bill_date': _day(-bill_days_ago), 'due_date': _day(terms - bill_days_ago), 'payment_terms_days': terms,
        'supply_type': 'intra', 'tds_section': '', 'tds_paise': 0, 'amount_paise': taxable * 118 // 100,
        'lines': [{'account_id': cement.id, 'project_id': pid, 'description': 'Fictional cement',
                   'amount_paise': taxable, 'tax_rate_bps': 1800}],
    })
    assert r.status_code == 200, r.text
    _approve_ticket(admin, r.json()['ticket_id'])
    return taxable * 118 // 100


def _invoice(admin, entity, cid, pid, number, invoice_days_ago, due_in, rate=1_000_000):
    """A client invoice: owed = rate + 18% GST."""
    save(admin, propose(admin, 'sales_invoice', {
        'entity_id': entity, 'client_id': cid, 'project_id': pid,
        'invoice_number': number, 'invoice_date': _day(-invoice_days_ago), 'due_date': _day(due_in),
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id,
        'cgst_account_id': _acc_by_code(entity, 'OUTPUT_CGST').id,
        'sgst_account_id': _acc_by_code(entity, 'OUTPUT_SGST').id,
        'rounding_account_id': _acc_by_code(entity, 'MISC_EXPENSES').id,
        'lines': [{'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id, 'description': 'Fictional design fee',
                   'quantity': 1, 'rate_paise': rate, 'tax_rate_bps': 1800}],
    }))
    return rate * 118 // 100


def _company(admin, entity):
    return next(c for c in admin.get('/api/books/home').json()['companies'] if c['entity_id'] == entity)


def test_supplier_balances_are_aged_from_their_due_date(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    not_due = _bill(admin, entity, vid, pid, cement, 'AGE-NOT-DUE', bill_days_ago=0, terms=30)
    late_20 = _bill(admin, entity, vid, pid, cement, 'AGE-LATE-20', bill_days_ago=20, terms=0, taxable=2_000_000)
    late_45 = _bill(admin, entity, vid, pid, cement, 'AGE-LATE-45', bill_days_ago=50, terms=5, taxable=3_000_000)
    expected = {**EMPTY, 'not_due': not_due, 'current': late_20, 'days_31_60': late_45}

    company = _company(admin, entity)
    assert company['ageing'] == expected
    assert 'due date' in admin.get('/api/books/home').json()['note']
    party = admin.get(f'/api/books/parties/{vid}').json()
    assert party['ageing'] == expected
    days = {b['invoice_number']: b['days_overdue'] for b in party['bills']}
    assert days == {'AGE-NOT-DUE': -30, 'AGE-LATE-20': 20, 'AGE-LATE-45': 45}

    report = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}')
    assert report.status_code == 200, report.text
    body = report.json()
    assert body['ageing'] == expected and body['total_payable_paise'] == company['payable_paise']
    supplier = next(row for row in body['by_supplier'] if row['supplier_id'] == vid)
    assert {k: supplier[k] for k in EMPTY} == expected and supplier['total_paise'] == sum(expected.values())

    csv = admin.get(f'/api/books/reports/export.csv?entity_id={entity}&kind=ap-ageing')
    assert csv.status_code == 200, csv.text
    assert 'Not due' in csv.text.splitlines()[0]


def test_client_balances_have_a_not_due_column_and_show_on_books_home(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    not_due = _invoice(admin, entity, cid, pid, 'AGE-INV-1', invoice_days_ago=0, due_in=30)
    late_35 = _invoice(admin, entity, cid, pid, 'AGE-INV-2', invoice_days_ago=40, due_in=-35, rate=2_000_000)

    report = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity}').json()
    assert report['ageing'] == {**EMPTY, 'not_due': not_due, 'days_31_60': late_35}
    client = next(row for row in report['by_client'] if row['client_id'] == cid)
    assert client['not_due'] == not_due and client['days_31_60'] == late_35

    company = _company(admin, entity)
    assert company['receivable_paise'] == report['total_receivable_paise'] == not_due + late_35
    assert company['open_invoices'] == 2

    csv = admin.get(f'/api/books/reports/export.csv?entity_id={entity}&kind=ar-ageing')
    assert csv.status_code == 200 and 'Not due' in csv.text.splitlines()[0]


def test_books_home_and_supplier_page_show_due_dates_in_words():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    books = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js'
    script = """
const state = {user: {role: 'admin'}};
const document = {addEventListener() {}};
let render = () => {};
let switchView = () => {};
const esc = value => String(value ?? '');
const head = title => `<h1>${title}</h1>`;
const empty = () => '';
const inr = value => `Rs ${value}`;
const pill = text => `<span>${text}</span>`;
""" + FORMAT_JS + "\n" + books.read_text(encoding='utf-8') + """
const ageing = {not_due: 500, current: 300, days_31_60: 0, days_61_90: 0, over_90: 0};
state.bk.home = {companies: [{name: 'Fictional Company', open_bills: 2, posted_expense_paise: 0, payable_paise: 800,
  receivable_paise: 2360, open_invoices: 2, ageing, banks: [], closed_months: [], unmatched_payments: {count: 0, paise: 0},
  owed_by_supplier: []}]};
const home = bkHomeView();
console.log(JSON.stringify([home, [-12, 0, 9].map(days_overdue => bkDueText({owed_paise: 1, days_overdue})), bkDueText({owed_paise: 0})]));
"""
    result = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    home, due, paid = json.loads(result.stdout)
    assert 'Clients owe you' in home and 'Rs 23.6' in home and '2 unpaid invoices' in home
    assert 'Not due yet' in home and '1 to 30 days late' in home
    assert due == ['Due in 12 d', 'Due today', '9 d late'] and paid == 'Paid'


def test_both_ageing_reports_render_a_not_due_column():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    static = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
    scripts = '\n'.join((static / name).read_text(encoding='utf-8') for name in ('books.js', 'reports.js'))
    row = {'not_due': 100, 'current': 200, 'days_31_60': 0, 'days_61_90': 0, 'over_90': 50, 'total_paise': 350}
    ar = {'ageing': row, 'total_receivable_paise': 350, 'as_of': '2026-12-12',
          'by_client': [{'client_id': 3, 'client_name': 'Fictional Client', **row}]}
    ap = {'ageing': row, 'total_payable_paise': 350, 'available_supplier_credit_paise': 75, 'as_of': '2026-12-12',
          'by_supplier': [{'supplier_id': 7, 'supplier_name': 'Fictional Supplier', **row}]}
    source = """
let render = () => {};
let switchView = () => {};
const state = {};
const document = {addEventListener() {}};
const localTodayIso = () => '2026-06-15';
const localMonthIso = () => '2026-06';
const esc = value => String(value);
const inr = rupees => Number(rupees).toFixed(2);
const pill = value => value;
""" + FORMAT_JS + "\n" + scripts + f"""
const out = [];
state.rp.tab = 'ar'; state.rp.data = {json.dumps(ar)}; out.push(rpBodyHtml());
state.rp.tab = 'ap'; state.rp.data = {json.dumps(ap)}; out.push(rpBodyHtml());
console.log(JSON.stringify(out));
"""
    result = subprocess.run(['node', '-'], input=source, text=True, encoding='utf-8', capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    ar_html, ap_html = json.loads(result.stdout)
    for html in (ar_html, ap_html):
        assert 'Not due yet' in html and '90+ days late' in html and '<tfoot>' in html
        assert 'Overdue' in html and '2.50' in html          # 200 + 50 paise overdue
    assert 'Clients owe you' in ar_html and 'data-rp-client="3"' in ar_html
    assert 'Open supplier bills' in ap_html and 'data-bk="party" data-id="7"' in ap_html
    assert 'Available supplier credit: 0.75' in ap_html
    assert 'Net after supplier credits: 2.75' in ap_html
    assert 'Available supplier credit' not in ar_html


def test_books_monthly_costs_include_empty_months_and_exclude_tax(admin):
    entity, pid, vendor = _setup_with_chart(admin)
    _bill(admin, entity, vendor, pid, _acc_by_code(entity, 'CEMENT'), 'WIDGET-01', 0, 30)
    company = admin.get('/api/books/home').json()['companies'][0]
    months = company['monthly_costs']
    assert len(months) == 12
    assert months[-1] == {'month': _day(0)[:7], 'paise': 1_000_000}
    assert sum(row['paise'] for row in months) == company['posted_expense_paise']
    assert all(row['paise'] == 0 for row in months[:-1])
