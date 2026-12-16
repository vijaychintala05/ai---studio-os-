const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

const context = vm.createContext({
  render() {},
  refresh() {},
  switchView() {},
  document: {addEventListener() {}},
  esc: String,
  pill: label => '<span>' + label + '</span>',
});
require('./format_loader.cjs')(context);
vm.runInContext(fs.readFileSync(require.resolve('../studioos/static/sales.js'), 'utf8'), context);

function invoice(id, due_date, owed_paise, reversed = false) {
  return {id, invoice_number: 'INV-' + id, client_name: 'Fictional Studio',
    invoice_date: '2026-01-01', total_paise: 100000, due_date, owed_paise, reversed};
}
const past = '2026-02-01';
const future = '2026-04-01';
const book = {
  tab: 'invoices', options: {today: '2026-03-01', projects: []}, quotes: [],
  summary: {collected_paise: 0, unallocated_advance_paise: 0},
  invoices: [invoice(1, future, 100000), invoice(2, past, 100000),
    invoice(3, past, 70000), invoice(4, future, 80000),
    invoice(5, past, 0), invoice(6, past, 100000, true)],
};

function rows(statusFilter, q = '') {
  const html = context.salesRegisterTableHtml({...book, statusFilter, q});
  return Array.from(html.matchAll(/<th scope="row">(INV-\d+)<\/th>[\s\S]*?<span>([^<]+)<\/span>/g),
    match => [match[1], match[2]]);
}

test('unpaid includes all outstanding rows with their individual badges', () => {
  assert.deepEqual(rows('unpaid'), [
    ['INV-1', 'Unpaid'], ['INV-2', 'Overdue'], ['INV-3', 'Overdue'], ['INV-4', 'Part-paid'],
  ]);
});
test('summary counts the same four invoices and their remaining balances', () => {
  assert.match(context.salesRegister(book), /₹3,500\.00<\/div>\s*<div class="v-tile-label">Unpaid invoices · 4</);
});
test('specific filters retain their existing badge groups', () => {
  assert.deepEqual(rows('overdue'), [['INV-2', 'Overdue'], ['INV-3', 'Overdue']]);
  assert.deepEqual(rows('part_paid'), [['INV-4', 'Part-paid']]);
  assert.deepEqual(rows('paid'), [['INV-5', 'Paid']]);
  assert.deepEqual(rows('reversed'), [['INV-6', 'Reversed']]);
});
test('search intersects the unpaid filter', () => {
  assert.deepEqual(rows('unpaid', ' inv-3 '), [['INV-3', 'Overdue']]);
  assert.deepEqual(rows('unpaid', 'inv-5'), []);
});
