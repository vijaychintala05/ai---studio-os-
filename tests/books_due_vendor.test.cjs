const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '../studioos/static/books.js'), 'utf8');

function setup() {
  const handlers = {};
  const ctx = {
    state: {}, document: { addEventListener(type, handler) { handlers[type] = handler; } },
    render() {}, switchView() {}, esc: String, inr: String,
    approvalFiles: () => '', formRequestKey: () => 'fictional',
  };
  vm.createContext(ctx); require('./format_loader.cjs')(ctx); vm.runInContext(source, ctx);
  const name = 'Fictional Tiles';
  const bill = (id, supplier, amount) => ({
    bill_id: id, supplier_id: supplier, supplier_name: name, kind: 'direct',
    invoice_number: 'FICT-' + id, entity_id: 1, owed_paise: amount,
  });
  const book = ctx.state.bk;
  book.dueFilterVendor = { id: 7, name };
  book.dueData = { overdue: [bill(11, '7', 100000)], due_this_week: [bill(12, 8, 80000)] };
  return { book, html: ctx.bkBillsDueHtml, clear() {
    handlers.click({ target: { closest: selector => selector === '[data-bk="due-clear-vendor"]' } });
  } };
}

test('vendor focus and Show all suppliers preserve bill identity and due groups', () => {
  const { html, clear } = setup();
  const focused = html();
  assert.match(focused, /Showing bills for <strong>Fictional Tiles/);
  assert.match(focused, /Select all \(1\)/);
  assert.match(focused, /Overdue[\s\S]*FICT-11/);
  assert.doesNotMatch(focused, /FICT-12|Due this week/);
  clear();
  const all = html();
  assert.match(all, /Select all \(2\)/);
  assert.match(all, /Overdue[\s\S]*FICT-11[\s\S]*Due this week[\s\S]*FICT-12/);
  assert.doesNotMatch(all, /Showing bills for/);
});

test('unmatched, invalid and empty vendor focus retain a way back to all bills', () => {
  const { book, html, clear } = setup();
  for (const id of [9, 0, null, undefined]) {
    book.dueFilterVendor.id = id;
    const empty = html();
    assert.match(empty, /No unpaid bills match this filter/);
    assert.match(empty, /Show all suppliers/);
    assert.doesNotMatch(empty, /due_pick|Select all/);
  }
  book.dueData = {};
  assert.match(html(), /Show all suppliers/);
  clear();
  assert.match(html(), /No unpaid bills right now/);
});
