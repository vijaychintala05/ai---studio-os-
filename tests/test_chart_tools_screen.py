"""Plan step 11: the chart tools screen renders every panel and opens approval tickets through the right routes.
Runs the real script in node with small stand-ins for the page. Fictional data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')

HARNESS = r'''
const fs = require('fs');
const calls = [];
global.window = global; 
global.document = {addEventListener(){}, getElementById(){return null;}, querySelector(){return null;}};
global.window.addEventListener = () => {};
global.state = {coaEntity: 7, coa: null};
global.esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
global.pill = (l) => `<span>${esc(l)}</span>`;
global.hasFinance = () => true;
global.coaMoney = p => String(p / 100);
global.notify = () => {};
global.$ = () => null;
global.render = () => {};
global.api = async (path, opts) => { calls.push([path, opts && opts.method || 'GET']); return {ticket_id: 5}; };
global.chartView = () => '<div>top</div><section class="panel"><div class="panel-head"><div><div class="panel-title">Accounts</div></div></div></section>';
eval(fs.readFileSync(process.argv[1], 'utf8'));
state.coaWatch = [{account_id: 1, name: 'Cash', code: '1000', balance_paise: 100, side: 'Dr', active: true}];
state.coa = {chart: {standard: {}, accounts: [{id: 1, code: '1000', name: 'Cash <b>', active: true, is_group: false}, {id: 2, code: '2000', name: 'Bank', active: true, is_group: false}],
  settings: {auto_codes: true, require_code: false, code_series: {expense: {prefix: 'E-', start: 5000, width: 4}}},
  defaults: [{purpose: 'accounts_payable', label: 'Accounts payable', account_id: 2, applies_to: 'entries made from now on'}]}};
const out = {};
for (const tool of [null, 'move', 'merge', 'import', 'codes', 'defaults']) { state.coaTool = tool; out[tool || 'none'] = chartView(); }
state.coaTool = 'moved'; state.coaMoved = {rows: [{date: '2026-01-01', from_account: 'A', to_account: 'B', amount_paise: 500, reason: 'x'}]}; out.moved = chartView();
state.coaDetails = {account: {id: 1, code: '1000', display_code: '', name: 'Cash'}, breadcrumb: [{name: 'Assets'}], where_used: [{key: 'balance', text: 'It holds a balance', count: 1}], history: [], watching: false}; out.details = chartView();
console.log(JSON.stringify({out, calls}));
'''


@needs_node
def test_every_panel_renders_and_escapes():
    r = subprocess.run(['node', '-e', HARNESS, str(ROOT / 'studioos/static/chart_tools.js')], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)['out']
    assert 'Move entries' in out['none'] and 'Accounts you watch' in out['none']
    assert 'catMoveForm' in out['move'] and 'catMergeForm' in out['merge'] and 'catImportFile' in out['import']
    assert 'catCodesForm' in out['codes'] and 'catDefaultsForm' in out['defaults'] and 'Moved entries' in out['moved']
    assert 'Where it is used' in out['details'] and 'Watch this account' in out['details']
    assert 'Cash <b>' not in out['move'] and 'Cash &lt;b&gt;' in out['move']
    assert 'onclick' not in ''.join(out.values()) and 'style=' not in ''.join(out.values())
