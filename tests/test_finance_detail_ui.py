"""Money -> Stock and purchases and Home -> My claims (findetail.js), with fictional bills and orders."""
from tests.gk_harness import STATIC, assert_wired, needs_node, run

SETUP = r"""
replies['/api/books/home'] = {companies: [{entity_id: 2, name: 'Fictional Studio'}]};
replies['/api/finance-ledger/payables/2'] = {bills: [{bill_id: 9, po_id: 4, invoice_number: 'FICT-9', gross_paise: 5000, outstanding_paise: 2000, reversed: false, supplier_name: 'Fictional Vendor', po_number: 'FPO-4', bill_date: '2026-10-01', due_date: null}],
  direct_bills: [{bill_id: 9, po_id: 4, invoice_number: 'FICT-PART', gross_paise: 118000, outstanding_paise: 118000, reversed: false, supplier_name: 'Fictional Vendor', po_number: 'FPO-4'},
    {bill_id: 10, po_id: null, invoice_number: 'FICT-NO-ORDER', gross_paise: 100, outstanding_paise: 100, reversed: false}]};
replies['/api/finance-ledger/inventory/2'] = {stock_tracking: true, accounts: ['1400 Material Inventory', '2200 Goods Received Not Invoiced'],
  orders: [{id: 4, po_number: 'FPO-4', supplier_id: 6, supplier: 'Fictional Vendor', project: 'Fictional Villa', amount_paise: 100000, items: ['Fictional ply', 'Fictional hinges'], received: 'Part received'}],
  in_hand: [{item: 'Fictional ply', quantity: 8, value_paise: 4000, where: [{po_id: 4, po_number: 'FPO-4', project: 'Fictional Villa', quantity: 8}]}]};
replies['/api/finance-ledger/inventory/po/4'] = {po_id: 4, to_bill_paise: 5000, supplier_gstin: true, items: [
    {po_line_id: 41, item: 'Fictional ply', ordered_quantity: 20, ordered_rate_paise: 500, received_quantity: 10, issued_quantity: 2, available_quantity: 8, available_value_paise: 4000},
    {po_line_id: 42, item: 'Fictional hinges', ordered_quantity: 50, ordered_rate_paise: 900, received_quantity: 0, issued_quantity: 0, available_quantity: 0, available_value_paise: 0}],
  receipts: [{id: 71, quantity: 10, value_paise: 5000, item: 'Fictional ply', reference: 'DN-71', date: '2026-10-03', can_undo: false, reversed: false, journal_id: 21}],
  issues: [{id: 72, quantity: 2, value_paise: 1000, item: 'Fictional ply', reference: 'IS-72', date: '2026-10-04', can_undo: true, reversed: false, journal_id: 22}]};
replies['/api/finance-ledger/inventory/po/4/bill'] = {ticket_id: 82};
globalThis.defaultGstRateBps = () => 1800;
globalThis.gstRatesBps = () => [0, 1800];
replies['/api/projects'] = [{id: 7, name: 'Fictional Villa'}];
replies['/api/finance-ledger/project-costs/7'] = {posted_material_expense_net_paise: 5000, entries: [{journal_id: 31, account_code: '5000', account_name: 'Fictional materials', what: 'Material used on site', date: '2026-10-04', side: 'debit', amount_paise: 5000}], basis: 'Posted lines only', truncated: false};
replies['/api/finance-ledger/purchase-path/2'] = {path: null, how: 'nothing yet'};
replies['/api/finance-ledger/proposals'] = {ticket_id: 81};
replies['/api/reimbursements/mine'] = {claims: [{id: 1, date: '2026-10-02', amount_paise: 1500, note: 'Fictional tiles taxi'}], owed_paise: 1500};
state.view = 'findetail';
"""


@needs_node
def test_shows_bill_detail_stock_costs_and_path_without_typing_ids():
    got = run(['home.js', 'findetail.js'], SETUP + r"""
(async () => {
  await settle(fdView);
  GK_SCREENS.findetail.click.bill({dataset: {id: 'o9'}});
  console.log(JSON.stringify(await settle(fdView)));
})();
""")
    for text in ('FICT-9', 'FICT-PART', 'Invoice FICT-9 from Fictional Vendor', 'Not recorded', 'FPO-4', 'Received', 'Fictional Villa', 'Not chosen yet',
                 'Draft goods receipt', 'Stock tracking is on', '1400 Material Inventory',
                 'DN-71', '2026-10-03', 'IS-72', 'Which item came', 'Fictional hinges (50 left)', 'Stock in hand', 'Fictional materials', 'Material used on site'):
        assert text in got, text
    for text in ('journal 31', 'FICT-NO-ORDER', 'turn stock tracking on', 'Supplier bill #', '5000</td>'):   # no record numbers, no switch once it is on
        assert text not in got, text
    assert got.count('data-gk-click="undo-stock"') == 1 and 'data-key="issue_id" data-id="72"' in got


@needs_node
def test_switch_shows_only_while_stock_tracking_is_off():
    got = run(['home.js', 'findetail.js'], SETUP + r"""
replies['/api/finance-ledger/inventory/2'] = {...replies['/api/finance-ledger/inventory/2'], stock_tracking: false, accounts: []};
(async () => {
  const owner = await settle(fdStock);
  state.user.role = 'accounts';
  console.log(JSON.stringify([owner, await settle(fdStock)]));
})();
""")
    owner, accounts = got
    assert 'switched off' in owner and 'turn stock tracking on' in owner and 'Draft goods receipt' not in owner
    assert 'Ask the owner' in accounts and 'turn stock tracking on' not in accounts


@needs_node
def test_due_date_and_payment_days_fill_each_other():
    got = run(['home.js', 'findetail.js'], SETUP + r"""
const base = {bill_date: '2026-12-10', due_date: '', terms: ''};
console.log(JSON.stringify([
  fdTermsFill('due_date', {...base, due_date: '2026-12-25'}), fdTermsFill('terms', {...base, terms: '14'}),
  fdTermsFill('bill_date', {bill_date: '2026-12-12', due_date: '2026-12-25', terms: '15'}), fdTermsFill('bill_date', {...base, due_date: '2026-12-20'}),
  fdTermsFill('due_date', {...base, due_date: '2026-12-01', terms: '5'}), fdTermsFill('terms', {...base, terms: '1x'})]));
""")
    assert [(v['due_date'], v['terms']) for v in got] == [('2026-12-25', '15'), ('2026-12-24', '14'), ('2026-12-27', '15'), ('2026-12-20', '10'),
                                                          ('2026-12-01', '5'), ('', '1x')]


@needs_node
def test_stock_drafts_use_the_ledger_field_names():
    got = run(['home.js', 'findetail.js'], SETUP + r"""
(async () => {
  await settle(fdView);
  const s = GK_SCREENS.findetail.submit;
  const scope = fdInvoiceScope(state.gk.ui);
  await s.grn({values: {quantity: '5', unit: '350.50', reference: 'DN-1', po_line_id: '42'}});
  const sentSoFar = () => calls.filter(c => c[1] === 'POST').length;
  const beforeIncomplete = sentSoFar();
  await s.invbill({values: {invoice: 'INV-1', amount: '1752.50', bill_date: '', due_date: '', terms: ''}});
  const incomplete = state.gk.ui.fdInvoiceErrors[scope];
  const afterIncomplete = sentSoFar();
  const retainedIncomplete = state.gk.ui.fdInvoiceDrafts[scope];
  await s.invbill({values: {invoice: 'INV-MISSING-DUE', amount: '1752.50', bill_date: '2026-12-10', due_date: '', terms: '15'}});
  const missingDue = state.gk.ui.fdInvoiceErrors[scope];
  const retainedMissingDue = state.gk.ui.fdInvoiceDrafts[scope];
  const afterMissingDue = sentSoFar();
  await s.invbill({values: {invoice: 'INV-15', amount: '1752.50', bill_date: '2026-12-10', due_date: '2026-12-25', terms: '14'}});
  const mismatchCalls = sentSoFar();
  const mismatch = state.gk.ui.fdInvoiceErrors[scope];
  const retainedMismatch = state.gk.ui.fdInvoiceDrafts[scope];
  await s.invbill({values: {invoice: 'INV-15', amount: '1752.50', gst: '1800', bill_date: '2026-12-10', due_date: '2026-12-25', terms: '15'}});
  await s.invbill({values: {invoice: 'INV-0', amount: '1752.50', bill_date: '2026-12-10', due_date: '2026-12-10', terms: '0'}});
  let fractional = '';
  await s.invbill({values: {invoice: 'INV-BAD2', amount: '1752.50', bill_date: '2026-12-10', due_date: '2026-12-25', terms: '15.5'}});
  fractional = state.gk.ui.fdInvoiceErrors[scope];
  let negative = '';
  await s.invbill({values: {invoice: 'INV-BAD3', amount: '1752.50', bill_date: '2026-12-10', due_date: '2026-12-25', terms: '-1'}});
  negative = state.gk.ui.fdInvoiceErrors[scope];
  await s.issue({values: {quantity: '2', reference: 'IS-1'}});
  const keptAfterSending = fdKept(state.gk.ui, 'issue').reference;
  await s.enable({values: {inventory_code: '1400', grni_code: '2200'}});
  let bad = '';
  try { await s.grn({values: {quantity: '1.5555', unit: '10', reference: 'x'}}); } catch (e) { bad = e.message; }
  const keptAfterRefusal = fdKept(state.gk.ui, 'grn');
  const html = await settle(fdView);
  console.log(JSON.stringify({bad, keptAfterSending, keptAfterRefusal, incomplete, beforeIncomplete, afterIncomplete, retainedIncomplete, missingDue, retainedMissingDue, afterMissingDue, mismatch, mismatchCalls, retainedMismatch, fractional, negative, html,
    sent: calls.filter(c => c[0] === '/api/finance-ledger/proposals').map(c => c[2]), bills: calls.filter(c => c[0].endsWith('/po/4/bill')).map(c => c[2])}));
})();
""")
    kinds = [d['kind'] for d in got['sent']]
    assert kinds == ['finance_goods_receipt', 'finance_material_issue', 'finance_enable_inventory']
    bill_15, bill_0 = got['bills']
    grn, issue, enable = (d['data'] for d in got['sent'])
    assert set(grn) == {'po_id', 'quantity', 'unit_cost_paise', 'receipt_reference', 'idempotency_key', 'po_line_id'} and grn['unit_cost_paise'] == 35050 and grn['po_line_id'] == 42
    assert bill_15.pop('request_key') != bill_0.pop('request_key')
    assert bill_15 == {'invoice_number': 'INV-15', 'amount_paise': 175250, 'gst_rate_bps': 1800, 'bill_date': '2026-12-10', 'due_date': '2026-12-25', 'payment_terms_days': 15}
    assert bill_0 == {'invoice_number': 'INV-0', 'amount_paise': 175250, 'gst_rate_bps': 0, 'bill_date': '2026-12-10', 'due_date': '2026-12-10', 'payment_terms_days': 0}
    assert set(issue) == {'po_id', 'quantity', 'issue_reference', 'idempotency_key'}
    assert set(enable) == {'entity_id', 'inventory_code', 'grni_code'}
    assert 'at most three decimals' in got['bad']
    assert got['keptAfterRefusal'] == {'quantity': '1.5555', 'unit': '10', 'reference': 'x'} and got.get('keptAfterSending') is None
    assert 'value="1.5555"' in got['html'] and 'value="10"' in got['html']
    assert 'both dates' in got['incomplete'] and got['beforeIncomplete'] == got['afterIncomplete'] == 1
    assert got['retainedIncomplete'] == {'invoice': 'INV-1', 'amount': '1752.50', 'bill_date': '', 'due_date': '', 'terms': ''}
    assert 'both dates' in got['missingDue'] and got['afterMissingDue'] == 1
    assert got['retainedMissingDue'] == {'invoice': 'INV-MISSING-DUE', 'amount': '1752.50', 'bill_date': '2026-12-10', 'due_date': '', 'terms': '15'}
    assert 'must equal' in got['mismatch'] and 'whole number' in got['fractional'] and 'whole number' in got['negative']
    assert got['mismatchCalls'] == 1
    assert got['retainedMismatch'] == {'invoice': 'INV-15', 'amount': '1752.50', 'bill_date': '2026-12-10', 'due_date': '2026-12-25', 'terms': '14'}
    assert 'Fill in every box' in got['html'] and 'use 0' in got['html'].lower()
    assert 'name="bill_date"' in got['html'] and 'type="date"' in got['html']
    assert 'name="due_date"' in got['html'] and 'type="date"' in got['html']
    assert 'name="terms"' in got['html']
    assert got['html'].count(' required') >= 8


@needs_node
def test_my_claims():
    got = run(['home.js', 'findetail.js'], SETUP + r"""
state.view = 'myclaims';
(async () => { console.log(JSON.stringify(await settle(claimsView))); })();
""")
    assert 'Owed to you' in got and 'Rs 15' in got and 'Fictional tiles taxi' in got


@needs_node
def test_my_claims_distinguishes_unavailable_from_empty_and_can_retry():
    got = run(['home.js', 'findetail.js'], SETUP + r"""
state.view = 'myclaims';
(async () => {
  const history = '/api/reimbursements/mine?include_history=true';
  const basicApi = api;
  let fail;
  let callsToHistory = 0;
  api = (url, opts) => {
    if (url !== history) return basicApi(url, opts);
    if (++callsToHistory === 1) return new Promise((_, reject) => { fail = reject; });
    return basicApi(url, opts);
  };
  claimsView();
  await new Promise(r => setTimeout(r, 0));
  const loading = claimsView();
  await new Promise(r => setTimeout(r, 0));
  fail(new Error('Fictional backend detail'));
  const failed = await settle(claimsView);
  replies[history] = {pending: [], rejected: [], paid: [
    {date: '2026-10-02', amount_paise: 12345, note: 'Fictional paid taxi'}
  ]};
  GK_SCREENS.myclaims.click['retry-history']();
  const recovered = await settle(claimsView);
  replies[history] = {pending: [], rejected: [], paid: []};
  GK_SCREENS.myclaims.click['retry-history']();
  const empty = await settle(claimsView);
  console.log(JSON.stringify({loading, failed, recovered, empty, callsToHistory,
    basicReads: calls.filter(c => c[0] === '/api/reimbursements/mine').length}));
})();
""")
    assert 'Loading payment history' in got['loading']
    for state in ('loading', 'failed', 'recovered', 'empty'):
        assert 'Fictional tiles taxi' in got[state]
    assert 'Unavailable' in got['failed'] and 'Try again' in got['failed']
    assert 'Fictional backend detail' not in got['failed']
    assert 'No reimbursements paid yet' not in got['failed']
    assert 'Fictional paid taxi' in got['recovered'] and 'Rs 123.45' in got['recovered']
    assert 'No reimbursements paid yet' in got['empty']
    assert got['callsToHistory'] == 3 and got['basicReads'] == 1


def test_stock_buttons_no_longer_ask_for_typed_ids():
    js = (STATIC / 'universal.js').read_text(encoding='utf-8')
    for word in ('finance_goods_receipt', 'finance_material_issue', 'finance_inventory_bill', 'finance_enable_inventory'):
        assert word not in js
    assert "switchView('findetail')" in js


def test_wired():
    assert_wired('findetail.js', 'findetail')
    assert_wired('findetail.js', 'myclaims')
