// Record payment from an unpaid invoice row (Zoho's "Record Payment" on an invoice): the button shows only on rows that
// still owe money, and the payment form it opens has that invoice chosen with its balance filled in.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

const listeners = {};
const calls = [];
const state = {view: 'sales', sales: null};
const context = vm.createContext({
  state,
  render() { calls.push('render'); },
  refresh() {},
  switchView(view) { calls.push('switch:' + view); state.view = view; },
  hasFinance: () => true,
  formRequestKey: () => 'key-1',
  document: {addEventListener(type, fn) { listeners[type] = fn; }, querySelector() { return null; }},
  esc: String,
  pill: label => '<span>' + label + '</span>',
});
require('./format_loader.cjs')(context);
vm.runInContext(fs.readFileSync(require.resolve('../studioos/static/sales.js'), 'utf8'), context);
vm.runInContext("render = () => {}", context);   // sales.js wraps render with DOM work this test does not need

function invoice(id, owed_paise, reversed = false) {
  return {id, client_id: 7, invoice_number: 'INV-' + id, client_name: 'Fictional Studio',
    invoice_date: '2026-01-01', total_paise: 100000, due_date: '2026-04-01', owed_paise, reversed};
}

test('only invoices that still owe money get a Record payment button', () => {
  const html = context.salesRegisterTableHtml({tab: 'invoices', options: {today: '2026-03-01', projects: []},
    quotes: [], summary: {}, statusFilter: 'all', q: '',
    invoices: [invoice(1, 100000), invoice(2, 0), invoice(3, 50000, true)]});
  const buttons = Array.from(html.matchAll(/data-sales-action="pay-invoice" data-id="(\d+)"/g), m => m[1]);
  assert.deepEqual(buttons, ['1']);
});

test('the button opens the payment form on Receipts with that client and invoice chosen', () => {
  const book = {tab: 'invoices', clientId: null, form: null, invoices: [invoice(1, 100000)]};
  state.sales = book;
  state.view = 'sales';
  const button = {dataset: {salesAction: 'pay-invoice', id: '1'}, closest: () => null};
  listeners.click({target: {closest: sel => (sel === '[data-sales-action]' ? button : null)}});
  assert.ok(calls.includes('switch:receipts'));
  assert.equal(book.clientId, 7);
  assert.deepEqual({...book.form}, {type: 'receipt', id: null, invoiceId: 1, key: 'key-1'});
});

test('the payment form preselects the invoice and fills in what is still owed', () => {
  const book = {companyId: 1, clientId: 7, form: {type: 'receipt', id: null, invoiceId: 2, key: 'k'},
    options: {today: '2026-03-01', clients: [{id: 7, name: 'Fictional Studio'}], projects: [],
      companies: [{id: 1, deposit_accounts: []}]},
    statement: {invoices: [{id: 1, invoice_number: 'INV-1', owed_paise: 10000},
      {id: 2, invoice_number: 'INV-2', owed_paise: 1234567}]}};
  const html = context.salesForm(book);
  assert.match(html, /<option value="2" selected>INV-2/);
  assert.doesNotMatch(html, /<option value="1" selected>/);
  assert.match(html, /name="amount"[^>]*value="12345\.67"/);
});

test('a payment form opened from an invoice says what is due and what will remain', () => {
  const book = {companyId: 1, clientId: 7, form: {type: 'receipt', id: null, invoiceId: 1, key: 'k'},
    options: {today: '2026-03-01', clients: [{id: 7, name: 'Fictional Studio'}], projects: [],
      companies: [{id: 1, deposit_accounts: []}]},
    statement: {invoices: [{id: 1, invoice_number: 'INV-1', owed_paise: 10000}]}};
  assert.match(context.salesForm(book), /data-sales-total>Due now [^<]*100[^<]*Remaining after this payment [^<]*0/);
});
