"""A client retainer (advance) recorded by mistake can be undone through approval, like a receipt can.

Before, there was no way to undo one: a wrong amount or a retainer entered twice stayed in the bank and in the
client's unused retainers for good. Fictional data only."""
from pathlib import Path
import shutil
import subprocess

import pytest

from studioos.accounting_kernel import trial_balance
from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _propose(admin, kind, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})


def _approve(admin, r):
    assert r.status_code == 200, r.text
    ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert ok.status_code == 200, ok.text


def _undo(admin, advance_id, reason='Fictional retainer entered twice'):
    return _propose(admin, 'sales_reverse_advance', {'advance_id': advance_id, 'reason': reason})


@pytest.fixture
def retainer(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    b = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        adv = GLAccount(entity_id=entity_id, code='2210', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        db.add(adv)
        db.commit()
        bank = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first()
        b.update(entity_id=entity_id, project_id=proj_id, bank_id=bank.id, adv_acc_id=adv.id)
    _approve(admin, _propose(admin, 'sales_advance', {
        'entity_id': entity_id, 'client_id': b['client_id'], 'project_id': proj_id,
        'deposit_account_id': b['bank_id'], 'advance_account_id': b['adv_acc_id'], 'amount_paise': 50_000,
        'receipt_date': '2026-11-15', 'reference': 'RET-UNDO', 'idempotency_key': 'fict-ret-undo'}))
    b['advance_id'] = admin.get(f'/api/sales/clients/{b["client_id"]}/statement').json()['advances'][0]['id']
    return b


def _balanced(entity_id):
    with SessionLocal() as db:
        tb = trial_balance(db, entity_id)
    assert tb['total_debit_paise'] == tb['total_credit_paise']


def test_a_retainer_recorded_by_mistake_can_be_undone_through_approval(admin, retainer):
    r = _undo(admin, retainer['advance_id'])
    assert r.status_code == 200, r.text
    assert 'RET-UNDO' in r.json()['accounting_preview']['summary']
    _approve(admin, r)

    statement = admin.get(f'/api/sales/clients/{retainer["client_id"]}/statement').json()
    assert statement['advances'] == [] and statement['unallocated_advance_paise'] == 0
    _balanced(retainer['entity_id'])

    again = _undo(admin, retainer['advance_id'])
    assert again.status_code == 422 and again.json()['detail'] == 'This retainer has already been undone.'


def test_undoing_a_retainer_needs_a_reason(admin, retainer):
    r = _undo(admin, retainer['advance_id'], reason='no')
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'Give a short reason (at least 5 characters) for undoing the retainer.'


def test_a_retainer_already_applied_to_an_invoice_is_undone_from_the_invoice_first(admin, retainer):
    b = retainer
    _approve(admin, _propose(admin, 'sales_invoice', {
        'entity_id': b['entity_id'], 'client_id': b['client_id'], 'project_id': b['project_id'],
        'invoice_number': 'INV-RET-UNDO', 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
        'supply_type': 'intra', 'ar_account_id': b['ar_id'], 'cgst_account_id': b['cgst_id'], 'sgst_account_id': b['sgst_id'],
        'lines': [{'income_account_id': b['rev_id'], 'description': 'Design milestone',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}))
    inv_id = admin.get(f'/api/sales/invoices?entity_id={b["entity_id"]}').json()['invoices'][0]['id']
    _approve(admin, _propose(admin, 'sales_allocate_advance', {'advance_id': b['advance_id'], 'invoice_id': inv_id,
                                                               'amount_paise': 20_000, 'allocation_date': '2026-11-16',
                                                               'idempotency_key': 'fict-ret-undo-al'}))
    r = _undo(admin, b['advance_id'])
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == ('This retainer has been applied to invoice INV-RET-UNDO. Undo that first '
                                  "(Reverse button in the invoice's payment history), then undo the retainer.")

    history = admin.get(f'/api/sales/invoices/{inv_id}/payment-history').json()
    alloc_id = next(row['id'] for row in history['rows'] if row['kind'] == 'advance')
    _approve(admin, _propose(admin, 'sales_reverse_advance_allocation', {'allocation_id': alloc_id,
                                                                         'reason': 'Fictional applied by mistake'}))
    _approve(admin, _undo(admin, b['advance_id']))
    statement = admin.get(f'/api/sales/clients/{b["client_id"]}/statement').json()
    assert statement['advances'] == [] and statement['receivable_paise'] == 118_000
    _balanced(b['entity_id'])


@pytest.mark.skipif(shutil.which('node') is None, reason='Node is not installed')
def test_the_customer_statement_offers_undo_only_for_a_retainer_with_nothing_applied():
    static = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
    program = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ctx = vm.createContext({assert, URLSearchParams, esc: t => String(t ?? ''), pill: t => t, state: {}, render() {}, refresh() {}, switchView() {},
  document: {addEventListener() {}, querySelector() { return null; }}});
require(path.join(process.argv[2], '..', '..', 'tests', 'format_loader.cjs'))(ctx);
vm.runInContext(fs.readFileSync(path.join(process.argv[2], 'sales.js'), 'utf8'), ctx);
vm.runInContext(String.raw`
const book = {options: {clients: [{id: 4, name: 'Fictional Client'}]}, clientId: 4, companyId: 1, statement: {
  client: {id: 4}, invoices: [], credit_notes: [], receivable_paise: 0, unallocated_advance_paise: 70000,
  advances: [{id: 11, reference: 'RET-FRESH', receipt_date: '2026-11-15', amount_paise: 50000, remaining_paise: 50000},
             {id: 12, reference: 'RET-USED', receipt_date: '2026-11-16', amount_paise: 50000, remaining_paise: 20000}]}};
const html = salesStatement(book);
const fresh = html.split('RET-FRESH')[1].split('</tr>')[0];
const used = html.split('RET-USED')[1].split('</tr>')[0];
assert.match(fresh, /data-sales-action="undo-retainer"/);
assert.doesNotMatch(used, /undo-retainer/);
assert.equal(SALES_FORM_TITLES['undo-retainer'], 'Undo client retainer');
book.options.companies = [{id: 1, accounts: {}}];
book.options.projects = [];
book.form = {type: 'undo-retainer', id: 11};
FormData = class { constructor(form) { this.form = form; } get(name) { return this.form.values[name]; } };
const draft = salesDraft({elements: {}, values: {reason: ' Entered twice by mistake '}, dataset: {salesForm: 'undo-retainer', key: 'k1'}}, book);
assert.deepEqual(JSON.parse(JSON.stringify(draft)), ['/api/universal/proposals', {kind: 'sales_reverse_advance',
  data: {advance_id: 11, reason: 'Entered twice by mistake'}, evidence: 'Client retainer undone from the customer statement'}]);
`, ctx);
"""
    result = subprocess.run(['node', '-', str(static)], input=program, text=True, encoding='utf-8', capture_output=True)
    assert result.returncode == 0, result.stderr
