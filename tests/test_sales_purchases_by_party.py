"""Sales by client and purchases by supplier, like Zoho Books' "Sales by Customer" and "Purchases by Vendor"
(fictional data only). Each row totals one client's invoices (or one supplier's bills) dated in the chosen range,
less credit notes in the range, with what is still owed on those documents."""
from __future__ import annotations

from .conftest import write
from .test_books_ageing_due_date import _bill, _day, _invoice
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def _invoice_id(number):
    from sqlalchemy import select

    from studioos.db import SalesInvoice, SessionLocal
    with SessionLocal() as db:
        return db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == number))


def test_sales_by_client_counts_invoices_in_the_range_less_credit_notes(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    _invoice(admin, entity, cid, pid, 'SBC-A', invoice_days_ago=5, due_in=25)                  # 10,000 + 1,800 GST
    _invoice(admin, entity, cid, pid, 'SBC-B', invoice_days_ago=2, due_in=28, rate=500_000)    # 5,000 + 900 GST
    _invoice(admin, entity, cid, pid, 'SBC-OLD', invoice_days_ago=60, due_in=-30)              # outside the range
    save(admin, propose(admin, 'sales_credit_note', {
        'entity_id': entity, 'client_id': cid, 'project_id': pid, 'note_number': 'SBC-CN', 'note_date': _day(-3),
        'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id, 'invoice_id': _invoice_id('SBC-A'),
        'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id, 'tax_account_id': _acc_by_code(entity, 'OUTPUT_CGST').id,
        'taxable_paise': 100_000, 'tax_paise': 18_000, 'reason': 'Fictional discount'}))

    r = admin.get(f'/api/books/reports/sales-by-client?entity_id={entity}&date_from={_day(-10)}&date_to={_day(0)}')
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body['rows']) == 1
    row = body['rows'][0]
    assert row['client_id'] == cid and row['invoice_count'] == 2
    assert row['before_tax_paise'] == 1_500_000 and row['tax_paise'] == 270_000 and row['total_paise'] == 1_770_000
    assert row['credit_notes_paise'] == 118_000 and row['net_paise'] == 1_652_000
    assert row['owed_paise'] == 1_652_000
    assert body['totals']['net_paise'] == 1_652_000 and body['totals']['invoice_count'] == 2

    everything = admin.get(f'/api/books/reports/sales-by-client?entity_id={entity}').json()
    assert everything['rows'][0]['invoice_count'] == 3

    csv = admin.get(f'/api/books/reports/export.csv?entity_id={entity}&kind=sales-by-client&date_from={_day(-10)}&date_to={_day(0)}')
    assert csv.status_code == 200 and 'Client,Invoices,Before tax (INR),Tax (INR)' in csv.text and '16520.00' in csv.text

    bad = admin.get(f'/api/books/reports/sales-by-client?entity_id={entity}&date_from=12-12-2026')
    assert bad.status_code == 422


def test_purchases_by_supplier_counts_bills_in_the_range_less_supplier_credits(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    _bill(admin, entity, vid, pid, cement, 'PBS-A', bill_days_ago=5, terms=30)                        # 11,800
    _bill(admin, entity, vid, pid, cement, 'PBS-B', bill_days_ago=2, terms=30, taxable=2_000_000)     # 23,600
    _bill(admin, entity, vid, pid, cement, 'PBS-OLD', bill_days_ago=60, terms=30)                     # outside the range
    credit = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_vendor_credit', 'evidence': 'Fictional return', 'data': {
        'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'note_number': 'PBS-DN', 'note_date': _day(-1),
        'ap_account_id': ap.id, 'expense_account_id': cement.id, 'taxable_paise': 300_000, 'tax_paise': 0,
        'reason': 'Fictional return'}})
    save(admin, credit.json())

    r = admin.get(f'/api/books/reports/purchases-by-supplier?entity_id={entity}&date_from={_day(-10)}&date_to={_day(0)}')
    assert r.status_code == 200, r.text
    body = r.json()
    row = next(x for x in body['rows'] if x['supplier_id'] == vid)
    assert row['bill_count'] == 2 and row['billed_paise'] == 3_540_000
    assert row['supplier_credits_paise'] == 300_000 and row['net_paise'] == 3_240_000
    assert row['owed_paise'] == 3_540_000                          # the credit is not tied to these bills
    assert body['totals']['billed_paise'] == 3_540_000

    csv = admin.get(f'/api/books/reports/export.csv?entity_id={entity}&kind=purchases-by-supplier&date_from={_day(-10)}&date_to={_day(0)}')
    assert csv.status_code == 200 and 'Supplier,Bills,Billed (INR),Supplier credits (INR)' in csv.text and '32400.00' in csv.text


def test_reports_screen_shows_both_tabs_with_totals():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    reports = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'reports.js'
    sales = {'date_from': '2026-04-01', 'date_to': '2026-12-12', 'rows': [
        {'client_id': 3, 'client_name': 'Fictional Client', 'invoice_count': 2, 'before_tax_paise': 1000, 'tax_paise': 180,
         'total_paise': 1180, 'credit_notes_paise': 118, 'net_paise': 1062, 'owed_paise': 500}],
        'totals': {'invoice_count': 2, 'before_tax_paise': 1000, 'tax_paise': 180, 'total_paise': 1180,
                   'credit_notes_paise': 118, 'net_paise': 1062, 'owed_paise': 500}}
    buys = {'date_from': None, 'date_to': None, 'rows': [
        {'supplier_id': 7, 'supplier_name': 'Fictional Supplier', 'bill_count': 1, 'billed_paise': 2360,
         'supplier_credits_paise': 300, 'net_paise': 2060, 'owed_paise': 2360}],
        'totals': {'bill_count': 1, 'billed_paise': 2360, 'supplier_credits_paise': 300, 'net_paise': 2060, 'owed_paise': 2360}}
    source = """
let render = () => {};
const state = {};
const document = {addEventListener() {}};
const localTodayIso = () => '2026-06-15';
const localMonthIso = () => '2026-06';
const esc = value => String(value);
const bkRs = paise => (Number(paise || 0) / 100).toFixed(2);
const pill = value => value;
""" + reports.read_text(encoding='utf-8') + f"""
const out = [];
state.rp.tab = 'sbc'; state.rp.data = {json.dumps(sales)}; out.push(rpBodyHtml());
state.rp.tab = 'pbs'; state.rp.data = {json.dumps(buys)}; out.push(rpBodyHtml());
console.log(JSON.stringify(out));
"""
    result = subprocess.run(['node', '-'], input=source, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    sales_html, buys_html = json.loads(result.stdout)
    assert 'Net sales' in sales_html and '10.62' in sales_html and 'data-rp-client="3"' in sales_html
    assert 'from 2026-04-01 to 2026-12-12' in sales_html and '<tfoot>' in sales_html
    assert 'Net purchases' in buys_html and '20.60' in buys_html and 'data-bk="party" data-id="7"' in buys_html
    assert 'for all dates' in buys_html
    js = reports.read_text(encoding='utf-8')
    assert "['sbc', 'Sales by client']" in js and "['pbs', 'Purchases by supplier']" in js
