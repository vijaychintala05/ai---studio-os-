const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

const context = vm.createContext({
  render() {}, refresh() {}, switchView() {},
  document: {addEventListener() {}},
  esc: String,
  pill: label => '<span>' + label + '</span>',
});
require('./format_loader.cjs')(context);
vm.runInContext(fs.readFileSync(require.resolve('../studioos/static/sales.js'), 'utf8'), context);

function note(id, reversed, invoice_number = '') {
  return {id, note_number: 'CN-' + id, client_name: 'Fictional Studio', invoice_number, note_date: '2026-03-01',
    total_paise: 5000, reversed};
}
const book = {
  tab: 'credits', options: {today: '2026-03-01', projects: []}, quotes: [], invoices: [],
  summary: {collected_paise: 0, unallocated_advance_paise: 0, credit_notes: [note(1, false), note(2, true), note(3, false, 'INV-9')]},
};

test('every posted credit note, with or without an invoice, can be reversed from the tab', () => {
  const html = context.salesRegisterTableHtml({...book, statusFilter: 'all', q: ''});
  const reversible = Array.from(html.matchAll(/data-sales-reverse-credit="(\d+)" data-ref="([^"]+)"/g), m => [m[1], m[2]]);
  assert.deepEqual(reversible, [['1', 'CN-1'], ['3', 'CN-3']]);
  assert.match(html, /credit-notes\/2\/pdf/);
});
