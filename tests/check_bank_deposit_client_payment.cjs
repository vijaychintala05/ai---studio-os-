// Record a client payment from a bank deposit (Zoho's bank feed "categorise as customer payment"): the payment form
// opens on Receipts with the deposit's date, amount, reference and bank already filled in. Fictional data only.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

const calls = [];
const state = {view: 'bankfeed', sales: null};
const context = vm.createContext({
  state,
  render() { calls.push('render'); },
  refresh() {},
  switchView(view) { calls.push('switch:' + view); state.view = view; if (state.sales) state.sales.form = null; },
  hasFinance: () => true,
  formRequestKey: () => 'key-1',
  document: {addEventListener() {}, querySelector() { return null; }},
  esc: String,
  pill: label => '<span>' + label + '</span>',
});
require('./format_loader.cjs')(context);
vm.runInContext(fs.readFileSync(require.resolve('../studioos/static/sales.js'), 'utf8'), context);
vm.runInContext("render = () => {}", context);

test('a bank deposit opens the client payment form on Receipts for that company, with the deposit filled in', () => {
  state.sales = {tab: 'invoices', companyId: 1, clientId: 9, form: null};
  context.salesStartReceiptFromBank({companyId: 2, depositAccountId: 701, date: '2026-11-04',
    amount: '900.00', reference: 'FICTIONAL-UTR-002'});
  const book = state.sales;
  assert.ok(calls.includes('switch:receipts'));
  assert.equal(book.companyId, 2);
  assert.equal(book.clientId, null);            // the client chosen before belonged to another company
  assert.equal(book.form.type, 'receipt');
  assert.deepEqual({...book.form.prefill}, {depositAccountId: 701, date: '2026-11-04', amount: '900.00',
    reference: 'FICTIONAL-UTR-002'});
});

test('the payment form shows the deposit amount, date, reference and bank', () => {
  const book = {companyId: 2, clientId: null,
    form: {type: 'receipt', id: null, invoiceId: null, key: 'k',
      prefill: {depositAccountId: 701, date: '2026-11-04', amount: '900.00', reference: 'FICTIONAL-UTR-002'}},
    options: {today: '2026-12-01', clients: [{id: 7, name: 'Fictional Client'}], projects: [],
      companies: [{id: 2, deposit_accounts: [{id: 700, name: 'Cash'}, {id: 701, name: 'Fictional Bank'}]}]},
    statement: null};
  const html = context.salesForm(book);
  assert.match(html, /name="amount"[^>]*value="900\.00"/);
  assert.match(html, /name="date"[^>]*value="2026-11-04"/);
  assert.match(html, /name="reference"[^>]*value="FICTIONAL-UTR-002"/);
  assert.match(html, /<option value="701" selected>Fictional Bank/);
  assert.doesNotMatch(html, /<option value="700" selected>/);
});
