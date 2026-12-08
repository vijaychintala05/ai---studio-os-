const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '../studioos/static/projectpage.js'), 'utf8');

// Fields consumed from project_accounting_summary, in integer paise.
const empty = {
  po_committed_paise: 0, po_remaining_paise: 0, purchase_orders: [],
  bills_total_paise: 0, bills_owed_paise: 0, invoiced_paise: 0, collected_paise: 0,
  pnl: { net_profit_paise: 0, gross_profit_paise: 0 },
};
const populated = {
  po_committed_paise: 500000, po_remaining_paise: 300000,
  purchase_orders: [{ id: 1, po_number: 'DEMO-PO', amount_paise: 500000, remaining_paise: 300000 }],
  bills_total_paise: 200000, bills_owed_paise: 150000, invoiced_paise: 170000, collected_paise: 90000,
  pnl: { net_profit_paise: -30000, gross_profit_paise: 20000 },
};

function renderSummary(summary) {
  const ctx = { state: {}, esc: String, inr: n => '₹' + n, render() {}, document: { addEventListener() {} } };
  vm.runInNewContext(source, ctx);
  ctx.state.pp.accounting = summary;
  return {
    accounting: ctx.ppSection('money', {}),
    overview: ctx.ppOverviewPanel({ data: { money: {} } }, ''),
  };
}

function checkCard(html, label, value, sub, tone = '') {
  assert.ok(html.includes(label + '</div><div class="sense-kpi-val' + tone + '">' +
    value + '</div><div class="sense-kpi-sub">' + sub + '</div>'), label);
}

test('Accounting displays the totals, loss and purchase order from the response', () => {
  const { accounting } = renderSummary(populated);
  checkCard(accounting, 'PO Committed', '₹5000', 'Remaining ₹3000');
  checkCard(accounting, 'Supplier Bills', '₹2000', 'Owed ₹1500');
  checkCard(accounting, 'Client Invoiced', '₹1700', 'Collected ₹900');
  checkCard(accounting, 'Net Project Profit', '₹-300', 'Gross ₹200', ' sense-neg');
  assert.match(accounting, /DEMO-PO/);
});

test('Overview displays invoiced and collected separately', () => {
  const { overview } = renderSummary(populated);
  assert.match(overview, /Invoiced to client<\/dt><dd>₹1700<\/dd>/);
  assert.match(overview, /Collected<\/dt><dd>₹900<\/dd>/);
});

test('Empty project shows zero totals and has no purchase order rows', () => {
  const { accounting, overview } = renderSummary(empty);
  checkCard(accounting, 'PO Committed', '₹0', 'Remaining ₹0');
  checkCard(accounting, 'Supplier Bills', '₹0', 'Owed ₹0');
  checkCard(accounting, 'Client Invoiced', '₹0', 'Collected ₹0');
  checkCard(accounting, 'Net Project Profit', '₹0', 'Gross ₹0', ' sense-pos');
  assert.doesNotMatch(accounting, /PO PDF/);
  assert.match(overview, /Invoiced to client<\/dt><dd>₹0<\/dd><dt>Collected<\/dt><dd>₹0/);
});
