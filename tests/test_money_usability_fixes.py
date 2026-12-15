"""Regression tests for the Zoho-parity Money/Books usability audit fixes (fictional data only)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from .conftest import approved_form, write
from .test_finance_expense import expense_data
from .test_money_document_dates import draft
from .test_v018_time_app import staff
from .test_v025_site_expense_flow import site
from .test_v098_universal_accounting import finance_setup, save

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / 'studioos' / 'static'


def _node(script: str) -> str:
    proc = subprocess.run(['node', '-e', script], capture_output=True, text=True, cwd=str(ROOT))
    assert proc.returncode == 0, f'node failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}'
    return proc.stdout.strip()


def test_sales_get_routes_allow_finance_read_and_expose_tax_fields(admin: TestClient):
    company = finance_setup(admin)
    client_res = write(admin, 'post', '/api/books/clients', {'name': 'Fictional Lotus Estates', 'gstin': '27ABCDE1234F1Z5'})
    assert client_res.status_code == 200, client_res.text
    save(admin, client_res.json())

    opts = admin.get('/api/sales/options').json()
    lotus = next(c for c in opts['clients'] if c['name'] == 'Fictional Lotus Estates')
    assert lotus['state_code'] == '27'

    co = next(c for c in opts['companies'] if c['id'] == company)
    assert 'gstin' in co and 'tds_deductor_active' in co

    mgr, _ = staff(admin, 'fictional-sales-mgr', 'manager')
    assert mgr.get(f'/api/sales/quotes?entity_id={company}').status_code == 200
    assert mgr.get(f'/api/sales/invoices?entity_id={company}').status_code == 200

    # Phase 2: sales summary returns auto-numbering, credit_notes, and pending_drafts when include_details=true
    summary = admin.get(f'/api/sales/summary?entity_id={company}&include_details=true').json()
    assert summary['next_numbers']['quote'].startswith('QT/')
    assert summary['next_numbers']['invoice'].startswith('INV/')
    assert summary['next_numbers']['credit_note'].startswith('CN/')
    assert isinstance(summary['credit_notes'], list)
    assert isinstance(summary['pending_drafts'], list)

    # Phase 3: entry-form includes customers for Billable expenses
    ef = admin.get(f'/api/finance-ledger/entry-form/{company}').json()
    exp_recipe = next(r for r in ef['recipes'] if r['key'] == 'expense')
    assert any(c['name'] == 'Fictional Lotus Estates' for c in exp_recipe['customers'])


def test_site_expense_options_returns_petty_cash_balance(admin: TestClient):
    company = finance_setup(admin)
    proj = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Cedar Residence', 'budget': '10000000', 'company_id': company,
    }).json()['id']
    eng, eng_id = staff(admin, 'fictional-site-eng-bal', 'site_engineer')
    assert write(admin, 'put', f'/api/projects/{proj}/members', {'user_ids': [eng_id]}).status_code == 200
    opts = eng.get(f'/api/site-expenses/options?project_id={proj}')
    assert opts.status_code == 200, opts.text
    body = opts.json()
    assert body['project_id'] == proj
    assert 'petty_cash_balance_paise' in body
    if body['paid_through'] is not None:
        assert isinstance(body['petty_cash_balance_paise'], int)


def test_reimbursements_mine_include_history_returns_pending_rejected_and_paid(admin: TestClient):
    company = finance_setup(admin)
    manager, _ = staff(admin, 'fictional-claim-history-mgr', 'manager')
    data = expense_data(admin, company, personal_payment=True, paid_through_id=None, amount_paise=12_500, note='Fictional site hardware')

    # Default response preserves exact legacy keys
    base = manager.get('/api/reimbursements/mine').json()
    assert set(base.keys()) == {'claims', 'owed_paise'}

    # Draft a personal-payment expense (pending)
    proposal = draft(manager, 'finance_expense', data)
    assert proposal.status_code == 200, proposal.text
    ticket_id = proposal.json()['ticket_id']

    hist = manager.get('/api/reimbursements/mine?include_history=true').json()
    assert {'claims', 'owed_paise', 'pending', 'rejected', 'paid'} <= set(hist.keys())
    assert any(p['ticket_id'] == ticket_id and p['amount_paise'] == 12_500 for p in hist['pending'])


def test_js_money_usability_helpers_and_guards():
    """Verify key client-side calculations, defaults, and guards in Node."""
    out = _node(f"""
const fs = require('fs');
const vm = require('vm');

const fmtSrc = fs.readFileSync({json.dumps(str(STATIC / 'format.js'))}, 'utf8');   // the page's shared helpers
// 1. Period Close readiness & date fields
const periodSrc = fs.readFileSync({json.dumps(str(STATIC / 'period.js'))}, 'utf8');
const ctx = {{
  state: {{ gk: {{ ui: {{}} }}, user: {{ role: 'admin' }}, workQueue: {{ waiting_tickets: 2 }} }},
  gkScreen: () => {{}}, gkGet: () => null, gkWait: () => '', gkPanel: () => '', gkTable: () => '',
  gkSelect: () => '', gkInput: () => '', gkForm: () => '', gkButton: () => '', gkValues: () => ({{}}),
  gkDraft: () => {{}}, gkForget: () => {{}}, head: () => '', pill: (t) => t, esc: (s) => String(s ?? ''),
  api: () => Promise.resolve({{}}),
  document: {{ addEventListener: () => {{}}, querySelectorAll: () => [] }},
}};
vm.runInNewContext(fmtSrc + ';' + periodSrc + `;
  if (!PC_DATE_FIELDS.includes('entry_date') || !PC_DATE_FIELDS.includes('expense_date')) throw new Error('missing PC_DATE_FIELDS');
  if (!PC_MONEY_VIEWS.includes('chart')) throw new Error('missing chart in PC_MONEY_VIEWS');
  if (!/^[0-9]{{4}}-[0-9]{{2}}$/.test(pcDefaultMonth())) throw new Error('bad pcDefaultMonth: ' + pcDefaultMonth());
`, ctx);

// 2. Tax rules value formatting
const trSrc = fs.readFileSync({json.dumps(str(STATIC / 'taxrules.js'))}, 'utf8');
vm.runInNewContext(fmtSrc + ';' + trSrc + `;
  const fmt = trValueText({{ rate_bps: 1800, threshold_paise: 3000000 }});
  if (!fmt.includes('18%') || !fmt.includes('30,000.00')) throw new Error('bad trValueText: ' + fmt);
`, ctx);

// 3. Reports date range presets
const rpSrc = fs.readFileSync({json.dumps(str(STATIC / 'reports.js'))}, 'utf8');
const rpCtx = {{
  state: {{}},
  document: {{ addEventListener: () => {{}} }},
  render: () => {{}},
  localTodayIso: () => '2026-06-15', localMonthIso: () => '2026-06',
  esc: (s) => String(s ?? ''),
}};
vm.runInNewContext(fmtSrc + ';' + rpSrc + `;
  const [fyStart, fyEnd] = rpDateRangePreset('this_fy', '2026-06-15');
  if (fyStart !== '2026-04-01' || fyEnd !== '2026-06-15') throw new Error('bad this_fy: ' + fyStart + '..' + fyEnd);
  const [lfyStart, lfyEnd] = rpDateRangePreset('last_fy', '2026-06-15');
  if (lfyStart !== '2025-04-01' || lfyEnd !== '2026-03-31') throw new Error('bad last_fy: ' + lfyStart + '..' + lfyEnd);
`, rpCtx);

// 4. sense_ux.js sub-account payload uses parent_id, not parent_account_id
const suxSrc = fs.readFileSync({json.dumps(str(STATIC / 'sense_ux.js'))}, 'utf8');
if (suxSrc.includes('parent_account_id')) throw new Error('parent_account_id still present in sense_ux.js');
if (!suxSrc.includes('masked_identifier')) throw new Error('masked_identifier missing in sense_ux.js');

console.log('OK');
""")
    assert out == 'OK'
