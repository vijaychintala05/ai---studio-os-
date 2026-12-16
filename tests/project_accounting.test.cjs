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
  vm.createContext(ctx); require('./format_loader.cjs')(ctx); vm.runInContext(source, ctx);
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
  checkCard(accounting, 'Net profit in Books (invoiced less costs)', '₹-300', 'Gross ₹200', ' sense-neg');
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
  checkCard(accounting, 'Net profit in Books (invoiced less costs)', '₹0', 'Gross ₹0', ' sense-pos');
  assert.doesNotMatch(accounting, /PO PDF/);
  assert.match(overview, /Invoiced to client<\/dt><dd>₹0<\/dd><dt>Collected<\/dt><dd>₹0/);
});

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

const flush = () => new Promise(resolve => setImmediate(resolve));
const page = (id, name) => ({ project: { id, name }, health: { status: 'on_track' },
  sections: ['money'], data: { money: {} } });
const cedar = { ...empty, invoiced_paise: 150000, collected_paise: 100000 };
const willow = { ...empty, invoiced_paise: 230000, collected_paise: 120000 };
const rupees = n => '₹' + n.toLocaleString('en-IN');

function projectScreen(api) {
  const elements = { mainContent: {}, breadcrumb: {} };
  const handlers = [];
  const notices = [];
  const ctx = {
    state: { user: { role: 'admin' } }, api, $: id => elements[id], esc: String, inr: rupees,
    plStageLine: () => '', pill: () => '', updateIdentity() {},
    head: name => name, notify: message => notices.push(message),
    render() { elements.mainContent.innerHTML = 'Project list'; },
    switchView(view) { ctx.state.view = view; ctx.render(); },
    document: {
      body: { classList: { remove() {} } }, querySelectorAll: () => [], querySelector: () => null,
      addEventListener(event, fn) { if (event === 'click') handlers.push(fn); },
    },
  };
  vm.createContext(ctx); require('./format_loader.cjs')(ctx); vm.runInContext(source, ctx);
  function click(selector, dataset) {
    const target = { closest: query => query === selector ? { dataset } : null };
    handlers.forEach(fn => fn({ target }));
  }
  return {
    ctx, notices,
    open: id => click('[data-project-open]', { projectOpen: id }),
    all: () => click('[data-pp]', { pp: 'all' }),
    tab: tab => click('[data-pp]', { pp: 'tab', tab }),
    html: () => elements.mainContent.innerHTML,
  };
}

function checkWillowOverview(html) {
  assert.match(html, /<h1>Willow<\/h1>/);
  assert.match(html, /Invoiced to client<\/dt><dd>₹2,300<\/dd><dt>Collected<\/dt><dd>₹1,200<\/dd>/);
}

test('late Cedar accounting cannot replace Willow totals after using All projects', async () => {
  const late = deferred();
  const cedarAccountingStarted = deferred();
  const screen = projectScreen(url => {
    if (url.endsWith('/1/page')) return page(1, 'Cedar');
    if (url.endsWith('/2/page')) return page(2, 'Willow');
    if (url.endsWith('/1/accounting')) {
      cedarAccountingStarted.resolve();
      return late.promise;
    }
    if (url.endsWith('/2/accounting')) return willow;
    if (url.endsWith('/chat')) return { messages: [] };
    assert.fail(url);
  });

  screen.open(1);
  await cedarAccountingStarted.promise;
  screen.ctx.render(); // An app-wide render can happen while Accounting is pending.
  assert.match(screen.html(), /<h1>Cedar<\/h1>/);
  assert.match(screen.html(), /All projects/);
  screen.all();
  assert.equal(screen.html(), 'Project list');
  screen.open(2);
  await flush();
  checkWillowOverview(screen.html());

  late.resolve(cedar);
  await flush();
  checkWillowOverview(screen.html());
  screen.tab('money');
  checkCard(screen.html(), 'Client Invoiced', '₹2,300', 'Collected ₹1,200');
  screen.tab('overview');
  checkWillowOverview(screen.html());
});

test('reopening the same project supersedes its earlier optional responses', async () => {
  const firstChat = deferred();
  const chatStarted = deferred();
  let reads = 0;
  const screen = projectScreen(url => {
    if (url.endsWith('/page')) return page(2, 'Willow');
    if (url.endsWith('/accounting')) return willow;
    if (url.endsWith('/chat') && ++reads === 1) {
      chatStarted.resolve();
      return firstChat.promise;
    }
    throw new Error('Optional chat unavailable');
  });

  screen.open(2);
  await chatStarted.promise;
  screen.open(2);
  await flush();
  checkWillowOverview(screen.html());
  firstChat.resolve({ messages: [] });
  await flush();
  assert.doesNotMatch(screen.html(), /Team chat/);
  assert.equal(reads, 2);
});

test('a late page failure cannot send the viewer away from the selected project', async () => {
  const latePage = deferred();
  const screen = projectScreen(url => {
    if (url.endsWith('/1/page')) return latePage.promise;
    if (url.endsWith('/2/page')) return page(2, 'Willow');
    if (url.endsWith('/accounting')) return willow;
    return { messages: [] };
  });

  screen.open(1);
  screen.open(2);
  await flush();
  latePage.reject(new Error('Cedar page unavailable'));
  await flush();
  checkWillowOverview(screen.html());
  assert.deepEqual(screen.notices, []);
});

test('a same-project refresh clears optional data when the reads fail', async () => {
  let failOptional = false;
  const screen = projectScreen(url => {
    if (url.endsWith('/page')) return page(2, 'Willow');
    if (failOptional) throw new Error('Optional read unavailable');
    if (url.endsWith('/accounting')) return willow;
    return { messages: [] };
  });

  screen.open(2);
  await flush();
  checkWillowOverview(screen.html());
  assert.match(screen.html(), /Team chat/);
  failOptional = true;
  await screen.ctx.ppLoad(2);
  screen.ctx.render();
  assert.match(screen.html(), /<h1>Willow<\/h1>/);
  assert.doesNotMatch(screen.html(), /Invoiced to client|Team chat/);
  screen.tab('money');
  assert.match(screen.html(), /Actual costs incurred/);
  assert.doesNotMatch(screen.html(), /Client Invoiced/);
});
