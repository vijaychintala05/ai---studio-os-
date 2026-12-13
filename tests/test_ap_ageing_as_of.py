"""Payables ageing for a past date counts what was owed to suppliers on that date, the twin of receivables ageing,
so it matches the balance sheet for that date. The report screen and its spreadsheet both take the date.
Fictional data only."""
import csv
import io

from .conftest import write
from .test_integrity_direct_bills import _bill
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

OWED = 2_340_000      # 20,000 + 18% GST - 200 TDS, in paise


def _ageing(admin, entity, as_of=None):
    q = f'/api/books/reports/ap-ageing?entity_id={entity}' + (f'&as_of={as_of}' if as_of else '')
    r = admin.get(q)
    assert r.status_code == 200, r.text
    return r.json()


def test_ap_ageing_for_a_past_date_still_counts_bills_paid_after_that_date(admin):
    entity, pid, vid = _setup_with_chart(admin)
    bill = _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='ASOF-AP-1', date='2026-04-10')
    save(admin, propose(admin, 'finance_direct_bill_payment', {
        'bill_id': bill, 'paid_through_id': _acc_by_code(entity, '1000').id, 'amount_paise': 1_000_000,
        'payment_reference': 'UTR-ASOF-1', 'payment_date': '2026-05-20', 'idempotency_key': 'asof-ap-pay-1'}))

    april = _ageing(admin, entity, '2026-04-30')        # nothing paid yet; not due until 10 May
    assert april['as_of'] == '2026-04-30'
    assert april['total_payable_paise'] == OWED and april['ageing']['not_due'] == OWED
    assert april['by_supplier'][0]['total_paise'] == OWED

    may = _ageing(admin, entity, '2026-05-31')          # paid 20 May; the rest is 21 days past due
    assert may['total_payable_paise'] == OWED - 1_000_000
    assert may['ageing']['current'] == OWED - 1_000_000 and may['ageing']['not_due'] == 0

    march = _ageing(admin, entity, '2026-03-31')        # before the bill existed
    assert march['total_payable_paise'] == 0 and march['by_supplier'] == []


def test_ap_ageing_rejects_a_badly_written_date(admin):
    entity, _, _ = _setup_with_chart(admin)
    r = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}&as_of=31-04-2026')
    assert r.status_code in (404, 422) and 'YYYY-MM-DD' in r.text


def test_the_ap_ageing_spreadsheet_uses_the_as_of_date(admin):
    entity, pid, vid = _setup_with_chart(admin)
    _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='ASOF-AP-CSV', date='2026-04-10')
    r = admin.get(f'/api/books/reports/export.csv?kind=ap-ageing&entity_id={entity}&as_of=2026-03-31')
    assert r.status_code == 200, r.text
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[-1][0] == 'Total' and rows[-1][-1] == '0.00', rows      # the bill came after 31 March
    later = admin.get(f'/api/books/reports/export.csv?kind=ap-ageing&entity_id={entity}&as_of=2026-04-30')
    assert list(csv.reader(io.StringIO(later.text)))[-1][-1] == '23400.00', later.text


def test_the_payables_ageing_screen_asks_for_an_as_of_date_and_sends_it():
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    reports = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'reports.js'
    source = """
let render = () => {};
const state = {};
const document = {addEventListener() {}};
const localTodayIso = () => '2026-06-15';
const localMonthIso = () => '2026-06';
const esc = value => String(value);
const bkRs = paise => (Number(paise || 0) / 100).toFixed(2);
const pill = value => value;
const head = () => '';
""" + reports.read_text(encoding='utf-8') + """
state.rp.entityId = 4; state.rp.dateFrom = '2026-04-01'; state.rp.dateTo = '2026-09-30';
state.rp.opts = {companies: [{id: 4, name: 'Fictional Co'}], projects: []};
const out = {};
out.ap = rpReportFilters('ap').toString();
out.ar = rpReportFilters('ar').toString();
out.csv = rpExportUrl('ap');
state.rp.tab = 'ap';
state.user = {role: RP_ROLES[0]};
out.html = rpReportsView();
console.log(JSON.stringify(out));
"""
    result = subprocess.run(['node', '-'], input=source, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out['ap'] == out['ar'] == 'entity_id=4&as_of=2026-09-30'
    assert 'kind=ap-ageing' in out['csv'] and 'as_of=2026-09-30' in out['csv']
    assert 'As of date' in out['html'] and 'id="rpTo"' in out['html'] and 'id="rpFrom"' not in out['html']
