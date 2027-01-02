"""Plan step 25: the more-Books-tools panels render, escape what they show, and open tickets through the right routes. Fictional data."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')

HARNESS = r'''
const fs = require('fs');
global.window = global;
global.document = {addEventListener(){}, getElementById(){return null;}, querySelector(){return null;}};
global.window.addEventListener = () => {};
global.state = {rp: {opts: {}, entityId: 7}};
global.esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
global.inr = v => '₹' + v;
global.notify = () => {};
global.render = () => {};
global.fileChosenHtml = () => '';
global.accountLabel = a => [a.code, a.name].filter(Boolean).join(' ');
global.dayText = d => String(d || '');
global.homeDate = d => String(d || '');
global.api = async () => ({});
global.rpReportsView = () => '<div>reports</div>';
global.RP_VIEWS = {reports: ['Financial Reports', global.rpReportsView]};
require('node:vm').runInThisContext(fs.readFileSync(process.argv[1].replace('books_more.js', 'format.js'), 'utf8'));
eval(fs.readFileSync(process.argv[1], 'utf8') + '\nglobal.__bm = {bmPaise, bmTables};');
const out = {};
out.none = rpReportsView();
state.bm.tool = 'assets'; out.noAssets = rpReportsView();
state.bm.assets = {assets: [{id: 6, name: 'Scooter <s>', method: 'slm', cost_paise: 9000000, depreciation_paise: 0, book_value_paise: 9000000}]};
for (const tool of ['reports', 'bank', 'tags', 'assets', 'gstr']) { state.bm.tool = tool; out[tool] = rpReportsView(); }
state.bm.tool = 'reports';
state.bm.result = {report: {title: 'Day <b>book'}, journals: [{journal_id: 1, date: '2026-01-01', total_paise: 500}]};
state.bm.saved = [{id: 3, name: 'Mine <i>'}];
out.result = rpReportsView();
state.bm.tool = 'bank'; state.bm.banks = [{id: 1, display_name: 'Fictional <Bank>'}]; state.bm.bankId = 1;
state.bm.dash = {lines_open: 2, lines_total: 5, lines_set_aside: 1, book_balance_paise: 100, statement_balance_paise: 100, last_reconciled: {id: 9, date_to: '2026-01-31'}};
out.bank2 = rpReportsView();
state.bm.people = [{id: 4, name: 'Pat <x>', role: 'accounts'}];
state.bm.feed = {uncategorised: [{id: 11, booking_date: '2026-01-02', statement_reference: 'REF <1>', signed_amount_paise: -500}]};
state.bm.setAside = {lines: [{exclusion_id: 2, booking_date: '2026-01-03', statement_reference: 'Dup', signed_amount_paise: 100, reason: 'dup'}]};
state.bm.pending = {receipts: [{journal_id: 8, date: '2026-01-04', source: 'RECEIPT', amount_paise: 900}]};
state.bm.cat = 11; state.bm.accounts = [{id: 3, code: '5000', name: 'Rent'}];
out.bank3 = rpReportsView();
state.bm.tool = 'reports'; state.bm.saved = [{id: 3, name: 'Mine'}]; out.sched = rpReportsView();
state.bm.tool = 'expenses'; out.expLoading = rpReportsView();
state.bm.exp = {paid_through: [{id: 1, name: 'Cash <c>'}], items: [{id: 2, name: 'Rent'}], parties: [{id: 3, name: 'ABC'}]};
state.bm.expList = [{id: 5, date: '2026-01-01', vendor: 'ABC', note: 'n', amount_paise: 100}];
state.bm.found = [{date: '2026-01-01', vendor: 'V', note: 'n <b>', submitted_by: 'Pat', billing: '', amount_paise: 100}];
state.bm.inbox = [{date: '2026-01-01', amount_paise: 100, note: 'x', candidates: [{filename: 'bill.pdf', source: 'email'}]}];
state.bm.impPrev = {rows: [{date: '2026-01-02', amount_paise: 50, note: 'tea'}], total_paise: 50};
state.rp.opts.projects = [{id: 1, name: 'Proj <p>', company_id: 7}];
out.exp = rpReportsView();
state.bm.tool = 'gstr'; state.bm.gstr = {totals: {matched: 1, mismatch: 1, in_books_only: 0, in_2b_only: 0, tax_at_risk_paise: 600}, mismatch: [{gstin: 'X', invoice_number: 'A', gstr2b: {igst_paise: 0, cgst_paise: 0, sgst_paise: 0}, books: {igst_paise: 600, cgst_paise: 0, sgst_paise: 0}, difference: {igst_paise: -600, cgst_paise: 0, sgst_paise: 0}}], in_books_only: [], in_2b_only: []};
out.gstr2 = rpReportsView();
const p = __bm.bmPaise;
console.log(JSON.stringify({out, money: [p('12500.50'), p('₹1,000'), p('-5'), p('abc'), p('1.5'), p('12')]}));
'''


@needs_node
def test_panels_render_escape_and_read_money_exactly():
    r = subprocess.run(['node', '-e', HARNESS, str(ROOT / 'studioos/static/books_more.js')], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    out = d['out']
    assert out['none'].count('More Books tools') == 1 and 'bmReportForm' in out['reports'] and 'bmTagForm' in out['tags']
    assert 'bmAssetForm' in out['noAssets'] and 'bmDepForm' not in out['noAssets']     # nothing to depreciate until something is registered
    assert 'Scooter &lt;s&gt;' in out['assets'] and 'bmAssetForm' in out['assets'] and 'bmDepForm' in out['assets'] and 'bmGstrFile' in out['gstr'] and 'bmBank' in out['bank']
    assert 'Day &lt;b&gt;book' in out['result'] and 'Day <b>book' not in out['result'] and 'Mine &lt;i&gt;' in out['result'] and 'bmSaveForm' in out['result']
    assert 'Fictional &lt;Bank&gt;' in out['bank2'] and 'bmPeriodForm' in out['bank2'] and 'Undo the last reconciliation' in out['bank2']
    assert 'bmLinesForm' in out['bank3'] and 'REF &lt;1&gt;' in out['bank3'] and 'bmBackForm' in out['bank3'] and 'bmDepositForm' in out['bank3']
    assert 'bmAccessForm' in out['bank3'] and 'Pat &lt;x&gt;' in out['bank3'] and 'bmCatForm' in out['bank3'] and 'data-action="bm-approve-all"' in out['bank3']
    assert 'bmScheduleForm' in out['sched'] and 'bmSplitForm' in out['exp'] and 'bmBulkForm' in out['exp'] and 'Cash &lt;c&gt;' in out['exp'] and 'Proj &lt;p&gt;' in out['exp']
    assert 'bmFindForm' in out['exp'] and 'bmImportForm' in out['exp'] and 'bmImportFile' in out['exp'] and 'n &lt;b&gt;' in out['exp'] and 'bill.pdf (email)' in out['exp'] and 'Receipts waiting' in out['exp']
    assert 'Loading' in out['expLoading'] and 'bm-copy-expense' in out['exp']
    assert 'Tax at risk' in out['gstr2'] and 'Different' in out['gstr2']
    assert 'onclick' not in ''.join(out.values()) and 'style=' not in ''.join(out.values())
    assert d['money'] == [1250050, 100000, -500, None, 150, 1200]
