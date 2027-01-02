'use strict';
/* Money -> Expenses, All bills, Payments made and Contacts as full pages. One list for all four: search, dates, filters,
   sort by a column, choose columns, download what is shown. An expense opens beside the list with its receipt, GST,
   journal entry and history; a bill opens its Details sheet; a contact opens its page. Reading only: Change, Reverse and
   Copy draft an approval request, as before. Strict CSP: no inline styles or handlers. Loaded after gapkit.js, books.js
   and docpreview.js. */

Object.assign(state, {ml: {lists: {}}});

const mlRs = paiseText;
const mlDay = iso => (iso ? dayText(iso) : '');
const mlCanWrite = () => BK_WRITE_ROLES.includes(state.user?.role);
const ML_BILLING = {unbilled: 'To bill the client', invoiced: 'Billed to the client'};
const ML_PERIODS = [['', 'All dates'], ['month', 'This month'], ['last_month', 'Last month'], ['year', 'This financial year'], ['last_year', 'Last financial year'], ['custom', 'Choose dates']];

/* From and to (YYYY-MM-DD) for a named period; today and the April-to-March year follow the studio's clock. */
function mlPeriod(period, from, to) {
  const month = localTodayIso().slice(0, 7);
  const last = (y, m) => new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
  const span = (y, m) => [new Date(Date.UTC(y, m - 1, 1)).toISOString().slice(0, 10), last(y, m)];
  const [y, m] = month.split('-').map(Number);
  if (period === 'month') return span(y, m);
  if (period === 'last_month') return span(y, m - 1);
  const start = m >= 4 ? y : y - 1;
  if (period === 'year') return [`${start}-04-01`, `${start + 1}-03-31`];
  if (period === 'last_year') return [`${start - 1}-04-01`, `${start}-03-31`];
  return period === 'custom' ? [from || '', to || ''] : ['', ''];
}

/* A column: key, label, html(row), value(row) for sorting and the download. num: a rupee column in whole paise. off: hidden until chosen. */
const mlCol = (key, label, extra = {}) => ({key, label, value: x => x[key] ?? '', html: x => esc(x[key] || '—'), ...extra});
const mlDate = (key, label, extra) => mlCol(key, label, {wrap: false, html: x => esc(mlDay(x[key]) || '—'), ...extra});
const mlMoney = (key, label, extra) => mlCol(key, label, {num: true, value: x => Number(x[key] || 0), html: x => esc(mlRs(x[key])), ...extra});
const mlChoice = (key, label) => ({key, label, of: x => (x[key] ? [x[key]] : [])});

function mlExpenseState(x) {
  if (x.reversed) return pill('Reversed', '');
  return [x.billing ? pill(ML_BILLING[x.billing], x.billing === 'invoiced' ? 'good' : 'warn') : '', x.staff_claim ? pill('Staff claim', '') : '',
    x.matched ? pill('Matched to bank', 'good') : ''].filter(Boolean).join(' ') || '—';
}

const mlOpenButton = (kind, x, label) => `<button type="button" class="link-btn ml-open" data-gk-click="mlOpen" data-id="${Number(x.id)}">${esc(label)}</button>`;

/* A contact's statement, one link for each side it is on: what we owe a supplier, what a client owes us. */
function mlStatements(x) {
  const link = (url, text, about) => `<a class="btn btn-secondary btn-sm" href="${url}" target="_blank" rel="noopener" aria-label="${about} for ${esc(x.name)}">${text}</a>`;
  const supplier = () => link(`/api/books/parties/${Number(x.id)}/statement.pdf`, x.kind === 'both' ? 'Supplier PDF' : 'PDF', 'Supplier statement PDF');
  const client = () => link(`/api/sales/clients/${Number(x.id)}/statement.pdf`, x.kind === 'both' ? 'Client PDF' : 'PDF', 'Client statement PDF');
  return x.kind === 'vendor' ? supplier() : x.kind === 'both' ? `<div class="money-row-actions">${supplier()}${client()}</div>` : client();
}

const ML_LISTS = {
  expenses: {
    main: 'vendor', title: 'Expenses', one: 'expense', many: 'expenses', sub: 'What was spent, on what, and how it was paid. Open one for its receipt, GST and history.',
    url: ([from, to]) => {
      const q = new URLSearchParams({include_reversed: 'true', limit: '2000'});
      if (from) q.set('date_from', from);
      if (to) q.set('date_to', to);
      if (state.scope?.project_id) q.set('project_id', String(Number(state.scope.project_id)));
      return '/api/books/expenses?' + q;
    },
    rows: d => d.expenses, more: d => d.truncated, date: 'date', amount: 'amount_paise', sort: ['date', -1],
    search: x => [x.vendor, x.note, x.project, x.category, x.expense_account, x.reference_number, x.company, x.paid_through, x.customer, x.submitted_by, `#${x.id}`],
    views: [['', 'All', x => !x.reversed], ['unbilled', 'To bill the client', x => !x.reversed && x.billing === 'unbilled'],
      ['invoiced', 'Billed', x => !x.reversed && x.billing === 'invoiced'], ['claims', 'Staff claims', x => !x.reversed && x.staff_claim],
      ['noreceipt', 'No receipt', x => !x.reversed && !x.has_receipt && !x.typed], ['reversed', 'Reversed', x => x.reversed]],
    filters: [mlChoice('project', 'Project'), mlChoice('vendor', 'Paid to'), mlChoice('expense_account', 'Expense account'),
      mlChoice('paid_through', 'Paid through'), mlChoice('submitted_by', 'Added by'), mlChoice('company', 'Company')],
    columns: [mlDate('date', 'Date'),
      mlCol('vendor', 'Paid to', {html: x => mlOpenButton('expense', x, x.vendor || x.note || 'Expense') + (x.note && x.vendor ? `<div class="muted">${esc(x.note)}</div>` : '')}),
      mlCol('expense_account', 'Expense account'), mlCol('project', 'Project'), mlCol('paid_through', 'Paid through'),
      mlCol('has_receipt', 'Receipt', {named: true, value: x => (x.has_receipt ? 'Yes' : 'No'), html: x => (x.has_receipt ? pill('Yes', 'good') : '<span class="muted">No</span>')}),
      mlCol('billing', 'Status', {value: x => (x.reversed ? 'Reversed' : ML_BILLING[x.billing] || (x.staff_claim ? 'Staff claim' : '')), html: mlExpenseState}),
      mlMoney('tax_paise', 'GST inside', {off: true}), mlCol('reference_number', 'Invoice#', {off: true}), mlCol('customer', 'Client', {off: true}),
      mlCol('submitted_by', 'Added by', {off: true}), mlCol('company', 'Company', {off: true}), mlMoney('amount_paise', 'Amount')],
    actions: () => (mlCanWrite() ? `<button type="button" class="btn btn-primary" data-action="coa-new-entry">+ New expense</button>` +
      gkButton('mlTools', state.ml.tools ? 'Close expense tools' : 'Split, add several or import', `aria-pressed="${Boolean(state.ml.tools)}"`) : ''),
    empty: 'No expenses recorded yet.', pane: true,
  },
  bills: {
    main: 'supplier_name', title: 'All bills', one: 'bill', many: 'bills', sub: 'Every supplier bill, paid or not. Open one for its lines, GST and payments.',
    url: () => '/api/books/bills-list', rows: d => d.bills, more: d => Number(d.total) > d.bills.length, date: 'bill_date', amount: 'amount_paise', sort: ['bill_date', -1],
    search: x => [x.supplier_name, x.invoice_number, x.project, x.company],
    views: [['', 'All', () => true], ...['Overdue', 'Open', 'Partly paid', 'Paid', 'Reversed'].map(s => [s, s, x => x.status === s])],
    filters: [mlChoice('supplier_name', 'Supplier'), {key: 'project', label: 'Project', of: x => String(x.project || '').split(', ').filter(Boolean)}, mlChoice('company', 'Company')],
    scoped: true,
    columns: [mlDate('bill_date', 'Bill date'),
      mlCol('invoice_number', 'Bill', {wrap: false, html: x => (x.kind === 'direct_bill'
        ? `<button type="button" class="link-btn ml-open" data-dp-open data-dp-kind="bill" data-dp-id="${Number(x.id)}" data-dp-title="${esc(x.invoice_number)}">${esc(x.invoice_number)}</button>`
        : `${esc(x.invoice_number)}<div class="muted">From a purchase order</div>`)}),
      mlCol('supplier_name', 'Supplier', {html: x => `<button type="button" class="link-btn" data-sense-open-party="${Number(x.supplier_id)}">${esc(x.supplier_name || 'Supplier')}</button>`}),
      mlCol('project', 'Project'),
      mlDate('due_date', 'Due', {named: true, html: x => esc(mlDay(x.due_date) || 'No due date') + (x.status === 'Overdue' ? `<div class="muted">${Number(x.days_overdue)} day${x.days_overdue === 1 ? '' : 's'} late</div>` : '')}),
      mlCol('status', 'Status', {html: x => pill(x.status, BK_BILL_STATUS_TONE[x.status] || '')}), mlCol('company', 'Company', {off: true}),
      mlMoney('amount_paise', 'Amount'), mlMoney('owed_paise', 'Still owed')],
    actions: () => (mlCanWrite() ? '<button type="button" class="btn btn-primary" data-sense-new="bill">+ New bill</button><button type="button" class="btn btn-secondary" data-sense-new="due">Bills due &amp; Pay</button>' : ''),
    empty: 'No supplier bills posted yet.',
  },
  orders: {
    main: 'supplier_name', title: 'Purchase orders', one: 'order', many: 'orders', sub: 'Every approved order, with what is billed and what is still to bill.',
    url: () => '/api/books/orders-list', rows: d => d.orders, more: d => Number(d.total) > d.orders.length, date: 'order_date', amount: 'amount_paise', sort: ['id', -1],
    search: x => [x.supplier_name, x.po_number, x.project, x.company, x.items, x.delivery_place, x.note],
    views: [['', 'All', () => true], ...['Not billed', 'Partly billed', 'Billed', 'Closed', 'Cancelled'].map(s => [s, s, x => x.status === s])],
    filters: [mlChoice('supplier_name', 'Supplier'), mlChoice('project', 'Project'), mlChoice('company', 'Company')],
    scoped: true,
    columns: [mlDate('order_date', 'Order date'),
      mlCol('po_number', 'Order', {wrap: false, html: x => `<a class="link-btn ml-open" href="/api/books/purchase-orders/${Number(x.id)}/pdf" target="_blank" rel="noopener">${esc(x.po_number)}</a>`}),
      mlCol('supplier_name', 'Supplier', {html: x => `<button type="button" class="link-btn" data-sense-open-party="${Number(x.supplier_id)}">${esc(x.supplier_name || 'Supplier')}</button>`}),
      mlCol('project', 'Project'), mlCol('items', 'Items'), mlDate('delivery_date', 'Deliver by'), mlCol('delivery_place', 'Deliver to', {off: true}),
      mlCol('status', 'Status', {html: x => pill(x.status, {Billed: 'good', 'Partly billed': 'warn'}[x.status] || '') + (x.why_ended ? `<div class="muted">${esc(x.why_ended)}</div>` : '')}),
      mlCol('received', 'Goods', {html: x => (x.received ? pill(x.received, x.received === 'All received' ? 'good' : 'warn') : '<span class="muted">Not recorded</span>')}), mlCol('company', 'Company', {off: true}),
      mlMoney('amount_paise', 'Amount'), mlMoney('left_paise', 'Still to bill'),
      mlCol('can_close', 'Change', {html: x => (!isAdmin() || !x.can_close ? '' : `<div class="row-actions">${x.can_change ? `<button type="button" class="btn btn-secondary btn-sm" data-po-change="${Number(x.id)}">Change</button>` : ''}<button type="button" class="btn btn-secondary btn-sm" data-po-end="${Number(x.id)}">${x.can_change ? 'Cancel order' : 'Close order'}</button></div>`)})],
    actions: () => (isAdmin() ? '<button type="button" class="btn btn-primary" data-sense-new="order-new">+ New purchase order</button>' : ''),
    empty: 'No purchase orders approved yet.',
  },
  paid: {
    main: 'supplier_name', title: 'Payments made', one: 'payment made', many: 'payments made', sub: 'Every payment to a supplier. A reversed payment leaves this list and its bill is owed again.',
    url: () => '/api/books/payments-made', rows: d => d.payments, date: 'payment_date', amount: 'amount_paise', sort: ['payment_date', -1],
    search: x => [x.supplier_name, x.bill_number, x.reference, x.project, x.company],
    views: [['', 'All', () => true], ['bank', 'From a bank', x => x.paid_through === 'Bank'], ['cash', 'Cash', x => x.paid_through === 'Cash'],
      ['unmatched', 'Bank, not matched yet', x => x.paid_through === 'Bank' && !x.matched]],
    filters: [mlChoice('supplier_name', 'Supplier'), {key: 'project', label: 'Project', of: x => String(x.project || '').split(', ').filter(Boolean)}, mlChoice('company', 'Company')],
    scoped: true,
    columns: [mlDate('payment_date', 'Date'),
      mlCol('supplier_name', 'Paid to', {html: x => (x.supplier_id ? `<button type="button" class="link-btn" data-sense-open-party="${Number(x.supplier_id)}">${esc(x.supplier_name || 'Supplier')}</button>` : esc(x.supplier_name || 'Supplier'))}),
      mlCol('bill_number', 'For bill', {wrap: false, html: x => (x.direct && x.bill_id
        ? `<button type="button" class="link-btn" data-dp-open data-dp-kind="bill" data-dp-id="${Number(x.bill_id)}" data-dp-title="${esc(x.bill_number)}">${esc(x.bill_number)}</button>` : esc(x.bill_number || '—'))}),
      mlCol('reference', 'Reference'), mlCol('project', 'Project', {off: true}),
      mlCol('paid_through', 'Paid through', {html: x => esc(x.paid_through) + (x.matched ? ` ${pill('Matched to bank', 'good')}` : '')}),
      mlCol('company', 'Company', {off: true}), mlMoney('amount_paise', 'Amount'),
      mlCol('actions', 'Actions', {plain: true, html: x => `<details class="money-more"><summary class="btn btn-secondary btn-sm">Actions</summary><div class="money-more-menu money-more-right">${bkPaymentActions(x, state.user?.role)}</div></details>`})],
    actions: () => (mlCanWrite() ? '<button type="button" class="btn btn-primary" data-sense-new="due">Pay bills</button>' : ''),
    empty: 'No payments to suppliers posted yet.',
  },
  contacts: {
    main: 'name', title: 'Contacts', one: 'contact', many: 'contacts', sub: 'Suppliers and clients, with what is owed. Open one for its bills, payments and statement.',
    url: () => '/api/books/contacts', rows: d => d.contacts, sort: ['name', 1],
    search: x => [x.name, x.gstin, x.phone, x.email, x.trade],
    views: [['', 'All', () => true], ['vendor', 'Suppliers', x => x.kind === 'vendor' || x.kind === 'both'], ['client', 'Clients', x => x.kind !== 'vendor'],
      ['weowe', 'We owe', x => x.we_owe_paise > 0], ['owesus', 'Owes us', x => x.owes_us_paise > 0]],
    filters: [],
    columns: [mlCol('name', 'Name', {html: x => `<button type="button" class="link-btn ml-open" data-sense-open-party="${Number(x.id)}">${esc(x.name)}</button>` + (x.trade ? `<div class="muted">${esc(x.trade)}</div>` : '')}),
      mlCol('kind', 'Type', {value: x => mlKind(x), html: x => pill(mlKind(x), '')}), mlCol('phone', 'Phone'), mlCol('email', 'Email', {off: true}),
      mlCol('gstin', 'GSTIN', {html: x => `<span class="code-mono">${esc(x.gstin || '—')}</span>`}),
      mlMoney('we_owe_paise', 'We owe'), mlMoney('owes_us_paise', 'Owes us'),
      mlCol('statement', 'Statement', {plain: true, html: x => mlStatements(x)})],
    actions: () => (mlCanWrite() ? '<button type="button" class="btn btn-primary" data-sense-new="vendor">+ New supplier</button><button type="button" class="btn btn-secondary" data-sense-new="client">+ New client</button>' : ''),
    empty: 'No suppliers or clients yet.',
  },
};
const mlKind = x => ({vendor: 'Supplier', both: 'Supplier and client'}[x.kind] || 'Client');

const mlColsKey = kind => `studioos-columns:${state.user?.username || ''}:${kind}`;
function mlState(kind) {
  if (state.ml.lists[kind]) return state.ml.lists[kind];
  const def = ML_LISTS[kind];
  let cols = null;
  try { cols = JSON.parse(localStorage.getItem(mlColsKey(kind)) || 'null'); } catch (e) { /* use the usual columns */ }
  if (!Array.isArray(cols) || !cols.some(k => def.columns.some(c => c.key === k))) cols = def.columns.filter(c => !c.off).map(c => c.key);
  return (state.ml.lists[kind] = {q: '', view: '', period: '', from: '', to: '', pick: {}, sort: [...def.sort], cols, open: null, editing: false});
}

/* 1,250.50 and 1250.5 both find Rs 1,250.50. */
const mlDigits = text => String(text).replace(/[₹,\s]/g, '');
function mlMatchesWords(def, x, q) {
  const words = String(q || '').trim().toLowerCase();
  if (!words) return true;
  if (def.search(x).filter(Boolean).join(' ').toLowerCase().includes(words)) return true;
  const amount = mlDigits(words);
  return Boolean(def.amount && /^\d+(\.\d{0,2})?$/.test(amount) && (Number(x[def.amount]) / 100).toFixed(2).startsWith(amount));
}

function mlBase(kind, all) {
  const def = ML_LISTS[kind], st = mlState(kind);
  const [from, to] = mlPeriod(st.period, st.from, st.to);
  const scope = Number(state.scope?.project_id) || 0;
  return all.filter(x => (!def.date || ((!from || String(x[def.date] || '') >= from) && (!to || (x[def.date] && x[def.date] <= to)))) &&
    (!def.scoped || !scope || (x.project_ids || []).some(id => Number(id) === scope)) &&
    def.filters.every(f => !st.pick[f.key] || f.of(x).includes(st.pick[f.key])) && mlMatchesWords(def, x, st.q));
}

function mlSort(def, rows, [key, dir]) {
  const col = def.columns.find(c => c.key === key) || def.columns[0];
  return rows.map((x, i) => [x, i]).sort(([a, i], [b, j]) => {
    const u = col.value(a), v = col.value(b);
    const order = typeof u === 'number' && typeof v === 'number' ? u - v : String(u).localeCompare(String(v), 'en', {numeric: true, sensitivity: 'base'});
    return order ? order * dir : i - j;
  }).map(([x]) => x);
}

function mlShown(kind, all) {
  const def = ML_LISTS[kind], st = mlState(kind);
  const view = def.views.find(v => v[0] === st.view) || def.views[0];
  return mlSort(def, mlBase(kind, all).filter(view[2]), st.sort);
}

const mlFiltered = kind => { const st = mlState(kind); return Boolean(st.q || st.view || st.period || st.from || st.to || Object.values(st.pick).some(Boolean)); };
const mlCount = (def, n) => `${n} ${n === 1 ? def.one : def.many}`;

function mlTable(kind, all) {
  const def = ML_LISTS[kind], st = mlState(kind), base = mlBase(kind, all), rows = mlShown(kind, all);
  const pills = `<div class="sbar ml-sub"><div class="sb-seg sb-seg-scroll" role="group" aria-label="Show">` + def.views.map(([key, label, test]) => {
    const n = base.filter(test).length;
    return key && !n && st.view !== key ? '' : `<button type="button" data-gk-click="mlView" data-id="${esc(key)}" aria-pressed="${st.view === key}">${esc(label)} (${n})</button>`;
  }).join('') + '</div>';
  const total = def.amount ? ` · Total ${mlRs(rows.reduce((sum, x) => sum + (x.status === 'Cancelled' ? 0 : Number(x[def.amount] || 0)), 0))}` : '';
  const summary = `<p class="ml-summary" aria-live="polite">${esc(mlCount(def, rows.length) + total)}</p></div>`;
  const narrowed = (def.scoped || kind === 'expenses') && state.scope?.project_id;
  if (!rows.length) return pills + summary + `<div class="ml-none"><p>${esc(narrowed && !mlFiltered(kind) ? `No ${def.many} for ${state.scope.name}.` : all.length ? `No ${def.many} match these filters.` : def.empty)}</p>` +
    `${mlFiltered(kind) ? gkButton('mlClear', 'Clear filters') : ''}${narrowed ? ' <button type="button" class="btn btn-secondary btn-sm" data-ov="widen">Show every project</button>' : ''}</div>`;
  const cols = def.columns.filter(c => (st.open && def.pane ? ['date', 'vendor', 'amount_paise'].includes(c.key) : st.cols.includes(c.key)));
  const headCell = c => {
    if (c.plain) return `<th scope="col">${esc(c.label)}</th>`;
    const on = st.sort[0] === c.key, up = st.sort[1] > 0;
    return `<th scope="col"${c.num ? ' class="num"' : ''} aria-sort="${on ? (up ? 'ascending' : 'descending') : 'none'}"><button type="button" class="ml-sort" data-gk-click="mlSort" data-id="${esc(c.key)}">${esc(c.label)}<span aria-hidden="true">${on ? (up ? ' ▲' : ' ▼') : ''}</span></button></th>`;
  };
  const main = cols.find(c => c.key === def.main)?.key || cols[0].key, amount = def.amount || '';
  const body = rows.map(x => `<tr data-ml-row="${Number(x.id)}" class="${[x.reversed ? 'ml-reversed' : '', st.open === x.id ? 'ml-current' : ''].filter(Boolean).join(' ')}">` +
    cols.map(c => { const html = c.html(x);   // on a phone a row is a card: the name and the amount first, then the rest in small print, empty parts left out
      const cls = [c.num ? 'num' : '', c.key === main ? 'ml-main' : c.key === amount ? 'ml-amt' : c.num || c.named ? 'ml-named' : '', html === '—' || html === esc(mlRs(0)) ? 'ml-blank' : '', c.wrap === false ? 'ml-one' : ''].filter(Boolean).join(' ');
      return `<td data-label="${esc(c.label)}"${cls ? ` class="${cls}"` : ''}><div>${html}</div></td>`; }).join('') + '</tr>').join('');
  return pills + summary + `<div class="w-table-wrap"><table class="w-table ml-table"><thead><tr>${cols.map(headCell).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
}

function mlControls(kind, all) {
  const def = ML_LISTS[kind], st = mlState(kind);
  const choices = def.filters.map(f => {
    const values = [...new Set(all.flatMap(f.of))].sort((a, b) => a.localeCompare(b, 'en', {numeric: true}));
    if (values.length < 2 && !st.pick[f.key]) return '';
    if (st.pick[f.key] && !values.includes(st.pick[f.key])) values.unshift(st.pick[f.key]);
    return gkSelect(f.label, f.key, [['', 'Any'], ...values.map(v => [v, v])], st.pick[f.key] || '', 'data-gk-change="mlPick"');
  }).join('');
  const dates = !def.date ? '' : gkSelect('Dates', 'period', ML_PERIODS, st.period, 'data-gk-change="mlPeriod"') + (st.period === 'custom'
    ? gkInput('From', 'from', 'data-gk-change="mlDates"', 'date', st.from) + gkInput('To', 'to', 'data-gk-change="mlDates"', 'date', st.to) : '');
  const chips = [
    ...(st.period ? [{label: 'Dates', value: st.period === 'custom' ? [st.from && dayText(st.from), st.to && dayText(st.to)].filter(Boolean).join(' to ') || 'Own dates' : (ML_PERIODS.find(([k]) => k === st.period) || [])[1] || st.period, attrs: 'data-gk-click="mlDrop" data-id="period"'}] : []),
    ...def.filters.filter(f => st.pick[f.key]).map(f => ({label: f.label, value: st.pick[f.key], attrs: `data-gk-click="mlDrop" data-id="${esc(f.key)}"`})),
  ];
  const cols = def.columns.map(c => `<label class="checkbox-row"><input type="checkbox" data-gk-change="mlCol" data-id="${esc(c.key)}"${st.cols.includes(c.key) ? ' checked' : ''}> <span>${esc(c.label)}</span></label>`).join('');
  return `<div class="sbar"><label class="sb-search">${icon('search', 14)}<input type="search" data-ml-search aria-label="Search ${esc(def.many)}" placeholder="${esc(def.amount ? 'Search by name, words or amount' : 'Search by name, phone or GSTIN')}" value="${esc(st.q)}" autocomplete="off"></label>` +
    (choices || dates ? uiFilterMenu(`ml-${kind}`, chips.length, `<div class="sb-fields">${dates}${choices}</div>`) : '') +
    `<div class="sb-end"><details class="money-more ml-cols" data-ml-details="colsOpen"${st.colsOpen ? ' open' : ''}><summary class="btn btn-secondary btn-sm">Columns</summary><div class="money-more-menu money-more-right">${cols}</div></details>` +
    gkButton('mlExport', 'Download as CSV') + '</div></div>' + uiFilterChips(chips, 'data-gk-click="mlClear"');
}

/* A cell that begins with = + - @ would run as a formula when the file is opened in a spreadsheet, so it is kept as words. */
function mlCsv(def, st, rows) {
  const cols = def.columns.filter(c => !c.plain && st.cols.includes(c.key));
  const cell = v => { const s = typeof v === 'number' ? v.toFixed(2) : String(v ?? ''); return `"${(typeof v !== 'number' && /^[=+\-@\t\r]/.test(s) ? "'" + s : s).replace(/"/g, '""')}"`; };
  return [cols.map(c => cell(c.num ? `${c.label} (Rs)` : c.label)), ...rows.map(x => cols.map(c => cell(c.num ? Number(c.value(x)) / 100 : c.value(x))))].map(r => r.join(',')).join('\r\n');
}

const mlKindNow = () => (ML_LISTS[state.view] ? state.view : 'contacts');
function mlData(kind) {
  const def = ML_LISTS[kind], st = mlState(kind), url = def.url(mlPeriod(st.period, st.from, st.to));
  return gkGet('ml:' + url, () => api(url));
}

/* ------------------------------------------------------------------ one expense */
const mlFact = (label, html) => (html ? `<div><dt>${esc(label)}</dt><dd>${html}</dd></div>` : '');
const ML_PANE_VIEWS = [['details', 'Details'], ['receipt', 'Receipt'], ['journal', 'Journal entry']];

/* The expense as a one-page voucher, to print, save as PDF or have signed. */
function mlVoucher(d) {
  const x = d.expense, v = d.voucher || {};
  const approver = d.history.find(h => h.text === 'Approved and saved')?.by || '';
  const line = text => (text ? `<div class="muted">${esc(text)}</div>` : '');
  const several = d.lines.length > 1 ? gkTable(['For', 'Before GST', 'GST'], d.lines.map(l => [esc(l.description || l.account), esc(mlRs(l.net_paise)), l.tax_paise ? esc(mlRs(l.tax_paise)) : '—']), '') : '';
  const sign = (label, name) => `<div class="ml-sign"><span>${esc(name)}</span><small>${esc(label)}</small></div>`;
  return `<div class="money-row-actions">${gkButton('mlPrint', 'Print or save as PDF')}</div><article class="ml-voucher" aria-label="Expense voucher">` +
    `<header>${v.logo ? `<img src="data:image/png;base64,${esc(v.logo)}" alt="">` : ''}<div><strong>${esc(v.company || x.company)}</strong>${line(v.address)}${line(v.contact)}${line(v.gstin ? 'GSTIN ' + v.gstin : '')}</div></header>` +
    `<div class="ml-voucher-title"><h3>Expense voucher</h3><div>No. EXP-${x.typed ? `E${Number(x.text_entry_id)}` : Number(x.id)}<div class="muted">${esc(mlDay(x.date))}</div></div></div>` +
    (x.reversed ? '<p class="ml-voucher-void">Reversed. This expense is no longer counted.</p>' : '') +
    `<dl class="ml-facts">${mlFact('Paid to', esc(x.vendor || 'Not recorded') + line(v.supplier_gstin ? 'GSTIN ' + v.supplier_gstin : ''))}${mlFact('For', esc([x.expense_account, x.note].filter(Boolean).join(': ')))}` +
    `${mlFact('Paid through', esc(x.paid_through))}${mlFact('Project', esc(x.project || 'Office / common costs'))}${mlFact('Client', esc(x.customer))}${mlFact('Invoice#', esc(x.reference_number))}</dl>${several}` +
    `<div class="ml-voucher-total"><span>Amount${x.tax_paise ? ` (includes GST ${esc(mlRs(x.tax_paise))})` : ''}</span><strong>${esc(mlRs(x.amount_paise))}</strong></div>` +
    `<p class="ml-voucher-words">${esc(v.amount_words || '')}</p><div class="ml-signs">${sign('Prepared by', x.submitted_by)}${sign('Approved by', approver)}${sign('Received by', '')}</div></article>`;
}

function mlJournalView(d) {
  const total = side => d.journal.filter(j => j.side === side).reduce((sum, j) => sum + Number(j.amount_paise), 0);
  const rows = d.journal.map(j => [`#${Number(j.journal_id)}`, esc(j.account), j.side === 'debit' ? esc(mlRs(j.amount_paise)) : '', j.side === 'credit' ? esc(mlRs(j.amount_paise)) : '']);
  if (rows.length) rows.push(['', '<strong>Total</strong>', `<strong>${esc(mlRs(total('debit')))}</strong>`, `<strong>${esc(mlRs(total('credit')))}</strong>`]);
  return gkTable(['Entry', 'Account', 'Debit', 'Credit'], rows, 'No journal entry.');
}

function mlExpensePane(id) {
  const st = mlState('expenses'), d = gkGet(`ml:expense:${id}`, () => api(`/api/books/expenses/${Number(id)}/details`));
  const back = gkButton('mlClose', 'Close', 'aria-label="Close this expense"');
  if (!d || d.gkError) return `<section class="panel ml-pane" aria-label="Expense"><div class="panel-head"><div class="panel-title">Expense</div>${back}</div><div class="panel-body">${gkWait(d)}</div></section>`;
  const x = d.expense, ref = `${x.vendor || x.note || 'expense'} on ${mlDay(x.date)}`;
  if (state.bk) state.bk.expenses = {expenses: [x]};     // the Change form reads the expense from here
  if (state.bk?.expenseEditId === x.id && x.can_reverse && mlCanWrite()) return `<div class="ml-pane" data-bk-exp-list>${bkExpenseEditHtml(x)}</div>`;
  const act = (name, label) => `<button type="button" class="btn btn-secondary btn-sm" data-bk-expense-action="${name}" data-id="${Number(x.id)}" data-paise="${Number(x.amount_paise)}" data-ref="${esc(ref)}">${label}</button>`;
  const canAttach = typeof navCanOpen === 'function' && navCanOpen('moneyfiles');
  const number = x.typed ? `E${Number(x.text_entry_id)}` : Number(x.id);
  const actions = !mlCanWrite() ? '' : x.typed ? (x.can_undo ? `<div class="money-row-actions">${gkButton('mlUndoTyped', 'Undo this expense', `data-id="${Number(x.text_entry_id)}" data-ref="${esc(ref)}"`)}</div>` : '') +
    (x.reversed ? '' : `<p class="muted">${esc(x.blocked_reason)}</p>`) : `<div class="money-row-actions">` + (x.can_reverse ? act('edit', 'Change') : '') +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-copy-expense" data-id="${Number(x.id)}">Copy to a new date</button>` +
    (canAttach && !x.reversed ? gkButton('mlAttach', 'Add a receipt', `data-id="${Number(x.id)}" data-entity="${Number(x.entity_id)}"`) : '') + (x.can_reverse ? act('reverse', 'Reverse') : '') + '</div>' +
    (x.can_reverse || x.reversed ? '' : `<p class="muted">It can't be changed or reversed yet. ${esc(x.blocked_reason)}</p>`);
  const docs = (d.documents || []).map(a => `<li><a class="cx-link" href="/api/documents/${Number(a.document_id)}/file" target="_blank" rel="noopener">${esc(a.document_name || 'Document #' + a.document_id)}</a>${a.note ? ` <span class="muted">${esc(a.note)}</span>` : ''}</li>`).join('');
  const proof = approvalFiles({attachments: d.receipts}) + (docs ? `<ul>${docs}</ul>` : '') || '<p class="muted">No receipt kept with this expense.</p>';
  const lines = d.lines.length > 1 || d.lines.some(l => l.tax_paise) ? '<h3 class="w-sub">Lines and GST</h3>' + gkTable(['Account', 'Before GST', 'GST'], d.lines.map(l => [
    esc(l.account) + (l.description ? `<div class="muted">${esc(l.description)}</div>` : ''), esc(mlRs(l.net_paise)), l.tax_paise ? `${esc(mlRs(l.tax_paise))} <span class="muted">${Number(l.tax_bps) / 100}%</span>` : '—']), '') : '';
  const history = d.history.map(h => `<li><strong>${esc(h.text)}</strong><div class="muted">${[h.by, h.at ? time(h.at) : '', h.ticket_id ? `Request #${Number(h.ticket_id)}` : ''].filter(Boolean).map(esc).join(' · ')}</div></li>`).join('');
  const mode = ML_PANE_VIEWS.some(([key]) => key === st.mode) ? st.mode : 'details';
  const switcher = `<div class="sense-filter-bar ml-pane-views" role="group" aria-label="How to see this expense">` + ML_PANE_VIEWS.map(([key, label]) =>
    `<button type="button" class="sense-filter-pill${mode === key ? ' active' : ''}" data-gk-click="mlPaneView" data-id="${key}" aria-pressed="${mode === key}">${label}</button>`).join('') + '</div>';
  const details = () => `<dl class="ml-facts">${mlFact('Expense account', esc(x.expense_account))}${mlFact('Paid through', esc(x.paid_through))}${mlFact('Project', esc(x.project || 'Office / common costs'))}` +
    `${mlFact('Invoice#', esc(x.reference_number))}${mlFact('GST inside the amount', x.tax_paise ? esc(mlRs(x.tax_paise)) : '')}${mlFact('Client', esc(x.customer))}${mlFact('Company', esc(x.company))}${mlFact('Added by', esc(x.submitted_by))}` +
    `${mlFact('Notes', x.vendor ? esc(x.note) : '')}</dl><h3 class="w-sub">Attached bill or proof</h3>${proof}${lines}<h3 class="w-sub">History</h3><ul class="ml-history">${history || '<li class="muted">No history kept.</li>'}</ul>`;
  return `<section class="panel ml-pane" aria-label="Expense details"><div class="panel-head"><div><h2 class="panel-title" tabindex="-1" data-ml-pane-title>${esc(x.vendor || x.note || 'Expense')}</h2>` +
    `<div class="panel-sub">${x.typed ? 'Typed entry' : 'Expense'} #${number} · ${esc(mlDay(x.date))}</div></div>${back}</div><div class="panel-body"><p class="ml-amount">${esc(mlRs(x.amount_paise))}</p><p>${mlExpenseState(x) === '—' ? '' : mlExpenseState(x)}</p>${actions}${switcher}` +
    `${mode === 'receipt' ? mlVoucher(d) : mode === 'journal' ? mlJournalView(d) : details()}</div></section>`;
}

function mlTools() {
  if (!state.ml.tools) return '';
  const companies = state.rp.opts?.companies || [];
  const picker = companies.length > 1 ? `<div class="g-form">${gkSelect('Company', 'tools_company', companies.map(c => [c.id, c.name]), state.rp.entityId, 'data-gk-change="mlToolsCompany"')}</div>` : '';
  return picker + bmExpensePanel();
}

function mlView(kind) {
  const def = ML_LISTS[kind], st = mlState(kind), data = mlData(kind);
  const top = head(def.title, def.sub) + `<div class="money-toolbar"><div class="money-toolbar-group">${def.actions()}</div></div>` + (kind === 'expenses' ? mlTools() : '');
  const rows = data && !data.gkError ? def.rows(data) || [] : null;
  if (!rows) return top + `<section class="panel section-gap"><div class="panel-body">${gkWait(data)}${data ? gkButton('mlRetry', 'Try again') : ''}</div></section>`;
  const scope = (def.scoped || kind === 'expenses') && state.scope?.project_id ? '<p class="muted">Showing only the project chosen at the top of the screen.</p>' : '';
  const more = def.more?.(data) ? `<p class="muted">The newest ${rows.length} are shown.${kind === 'expenses' ? ' Choose dates to find older ones.' : ''}</p>` : '';
  const waiting = data.waiting || [];
  const wait = waiting.length ? `<div class="notice section-gap" role="status"><span><strong>${waiting.length === 1 ? '1 bill is' : `${waiting.length} bills are`} waiting for approval</strong> and not in this list yet:</span> ${waiting.slice(0, 6).map(x =>
    `<button type="button" class="link-btn" data-action="open-ticket" data-open-inbox data-id="${Number(x.ticket_id)}">${esc([x.invoice_number, x.supplier_name].filter(Boolean).join(', ') || 'Open')}</button>`).join(' ')}${waiting.length > 6 ? ` and ${waiting.length - 6} more in Inbox` : ''}</div>` : '';
  const list = `<section class="panel ml-list"><div class="panel-body">${mlControls(kind, rows)}${scope}<div data-ml-table>${mlTable(kind, rows)}</div>${more}</div></section>`;
  return top + wait + `<div class="ml-layout${st.open && def.pane ? ' ml-split' : ''}">${list}${st.open && def.pane ? mlExpensePane(st.open) : ''}</div>`;
}

/* Only the table is drawn again while typing, so the search box keeps its focus. */
function mlRedrawTable() {
  const kind = mlKindNow(), data = mlData(kind), box = document.querySelector('[data-ml-table]');
  if (box && data && !data.gkError) box.innerHTML = mlTable(kind, ML_LISTS[kind].rows(data) || []);
}

function mlDownload() {
  const kind = mlKindNow(), def = ML_LISTS[kind], data = mlData(kind);
  if (!data || data.gkError) return;
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob(['\ufeff' + mlCsv(def, mlState(kind), mlShown(kind, def.rows(data) || []))], {type: 'text/csv;charset=utf-8'}));
  link.download = `${kind === 'paid' ? 'payments-made' : kind}-${localTodayIso()}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/* Opens one expense from anywhere: the list, a report, a shared address. */
function mlOpenExpense(id) {
  const st = mlState('expenses');
  const changed = st.open !== (Number(id) || null);
  st.open = Number(id) || null;
  if (state.bk) state.bk.expenseEditId = null;
  if (state.view !== 'expenses') switchView('expenses');
  else if (changed && typeof flowNote === 'function') flowNote();
}
function mlFocusPane() { setTimeout(() => { const t = document.querySelector('[data-ml-pane-title]'); t?.focus({preventScroll: true}); const narrow = globalThis.matchMedia?.('(max-width:1099px)').matches; document.querySelector('.ml-pane')?.scrollIntoView?.({block: narrow ? 'start' : 'nearest'}); }, 0); }
const mlLeaveEdit = () => !document.querySelector('#bkExpenseEditForm[data-edited]') || confirm('Discard what you typed?');

const ML_CLICKS = {
  mlOpen: el => { if (mlLeaveEdit()) { mlOpenExpense(el.dataset.id); mlFocusPane(); } },
  mlUndoTyped: async el => {
    const reason = await askReason(`Why undo ${el.dataset.ref}? The books keep both entries.`, 'Send for approval');
    if (!reason) return;
    const sent = await api('/api/finance-ledger/proposals', {method: 'POST', body: JSON.stringify({kind: 'finance_reverse_text_entry',
      data: {entry_id: Number(el.dataset.id), reason}, evidence: 'Undo a typed expense from the Expenses page'})});
    gkForget('ml:');
    notify(`Sent for approval (request #${sent.ticket_id}).`);
    await senseOfferImmediateReview(sent.ticket_id, 'Undo ready');
  },
  mlClose: () => { const id = mlState('expenses').open; mlOpenExpense(null); setTimeout(() => document.querySelector(`[data-ml-row="${id}"] .ml-open`)?.focus(), 0); },
  mlView: el => { mlState(mlKindNow()).view = el.dataset.id; },
  mlSort: el => { const st = mlState(mlKindNow()), key = el.dataset.id; st.sort = [key, st.sort[0] === key ? -st.sort[1] : ML_LISTS[mlKindNow()].columns.find(c => c.key === key).num || key.includes('date') ? -1 : 1];
    setTimeout(() => document.querySelector(`.ml-sort[data-id="${key}"]`)?.focus(), 0); },
  mlDrop: el => { const st = mlState(mlKindNow()); if (el.dataset.id === 'period') Object.assign(st, {period: '', from: '', to: ''}); else st.pick[el.dataset.id] = ''; },
  mlClear: () => { Object.assign(mlState(mlKindNow()), {q: '', view: '', period: '', from: '', to: '', pick: {}}); },
  mlRetry: () => gkForget('ml:'), mlExport: mlDownload,
  mlPaneView: el => { mlState('expenses').mode = el.dataset.id; setTimeout(() => document.querySelector(`.ml-pane-views [data-id="${el.dataset.id}"]`)?.focus(), 0); },
  mlPrint: () => { document.body.classList.add('print-voucher'); window.print(); },
  mlAttach: el => { state.gk.ui.atEntity = Number(el.dataset.entity); state.gk.ui.atPick = {kind: 'expense', id: Number(el.dataset.id)}; switchView('moneyfiles'); },
  mlTools: async () => {
    state.ml.tools = !state.ml.tools;
    if (!state.ml.tools) return;
    state.bm.exp = null; render();
    if (!state.rp.opts) await rpInit();
    await bmLoad('expenses');
  },
};
const ML_CHANGES = {
  mlPick: el => { mlState(mlKindNow()).pick[el.name] = el.value; },
  mlPeriod: el => { mlState(mlKindNow()).period = el.value; },
  mlDates: el => { mlState(mlKindNow())[el.name] = el.value; },
  mlToolsCompany: async el => { state.rp.entityId = Number(el.value); state.bm.exp = null; await bmLoad('expenses'); },
  mlCol: el => {
    const kind = mlKindNow(), st = mlState(kind), key = el.dataset.id;
    const next = el.checked ? [...st.cols, key] : st.cols.filter(k => k !== key);
    if (!next.length) { notify('Keep at least one column.', true); return; }
    st.cols = next;
    try { localStorage.setItem(mlColsKey(kind), JSON.stringify(next)); } catch (e) { /* not remembered */ }
  },
};
for (const [kind, def] of Object.entries(ML_LISTS)) {
  gkScreen(kind, {title: def.title, roles: BK_WRITE_ROLES, view: () => mlView(kind), click: ML_CLICKS, change: ML_CHANGES});
}

function bkDuePage() {
  if (!state.bk.dueData && !state.bk.dueError) bkLoadDue();
  return head('Bills due & Pay', 'Tick unpaid bills to pay together in one approval.') +
    (state.bk.dueError ? `<p class="notice fail" role="alert">${esc(state.bk.dueError)}</p>` : `<div class="bk-due-page">${bkBillsDueHtml()}</div>`);
}
gkScreen('billsdue', {title: 'Bills due & Pay', roles: BK_WRITE_ROLES, view: bkDuePage});

document.addEventListener('input', e => {
  if (e.target.matches?.('[data-ml-search]')) { mlState(mlKindNow()).q = e.target.value; mlRedrawTable(); return; }
  const form = e.target.closest?.('#bkExpenseEditForm');
  if (form) form.dataset.edited = 'true';
});
document.addEventListener('toggle', e => {
  const name = e.target.dataset?.mlDetails;
  if (name && ML_LISTS[state.view]) mlState(state.view)[name] = e.target.open;
}, true);
/* A click anywhere on a row opens it; its own buttons and links keep their own meaning. */
document.addEventListener('click', e => {
  const row = e.target.closest?.('[data-ml-row]');
  if (!row || e.target.closest('button, a, summary, details, input, label') || String(globalThis.getSelection?.() || '')) return;
  row.querySelector('.ml-open')?.click();
});

globalThis.addEventListener?.('afterprint', () => document.body.classList.remove('print-voucher'));

/* A background refresh must not empty a Change form somebody is filling in. */
const _mlRender = render;
render = function () {
  const old = state.view === 'expenses' && document.querySelector('#bkExpenseEditForm[data-edited]');
  const typed = old ? [...old.elements].filter(el => el.name).map(el => [el.name, el.type === 'checkbox' ? el.checked : el.value]) : null;
  const active = typed && old.contains(document.activeElement) ? document.activeElement.name : '';
  _mlRender();
  const form = typed && document.querySelector('#bkExpenseEditForm');
  if (!form || form.dataset.id !== old.dataset.id) return;
  for (const [name, value] of typed) { const el = form.elements[name]; if (el) { if (el.type === 'checkbox') el.checked = value; else el.value = value; } }
  form.dataset.edited = 'true';
  if (active) form.elements[active]?.focus();
};

// A row's menu is laid over the list, beside its button, so opening it moves nothing. It closes when the page moves or something else is pressed.
document.addEventListener('toggle', e => {
  const box = e.target;
  if (!box.matches?.('.money-row-more, .ml-table .money-more')) return;
  const menu = box.querySelector('.money-more-menu');
  box.classList.remove('is-placed');
  if (!box.open || !menu || !window.matchMedia('(min-width: 741px)').matches) return;
  document.querySelectorAll('.money-more.is-placed[open]').forEach(other => { other.open = false; });
  box.classList.add('is-placed');
  const at = box.querySelector('summary').getBoundingClientRect(), size = menu.getBoundingClientRect();
  const below = at.bottom + 4 + size.height <= window.innerHeight - 8;
  menu.style.setProperty('--menu-top', Math.max(8, below ? at.bottom + 4 : at.top - 4 - size.height) + 'px');
  menu.style.setProperty('--menu-left', Math.max(8, Math.min(at.right - size.width, window.innerWidth - size.width - 8)) + 'px');
}, true);
const mlMenusShut = e => {
  const keep = e.type === 'keydown' ? null : e.target.closest?.('.money-more.is-placed');
  if (e.type === 'keydown' && e.key !== 'Escape') return;
  document.querySelectorAll('.money-more.is-placed[open]').forEach(box => {
    if (box === keep) return;
    box.open = false;
    if (e.type === 'keydown') box.querySelector('summary').focus();
  });
};
document.addEventListener('click', mlMenusShut);
document.addEventListener('keydown', mlMenusShut);
document.addEventListener('scroll', e => { if (!e.target.closest?.('.money-more-menu')) mlMenusShut(e); }, {capture: true, passive: true});

/* An approved order is changed by a new one that takes its place, or ended. Both go for approval. */
document.addEventListener('click', async e => {
  const b = e.target.closest?.('[data-po-change],[data-po-end]');
  if (!b) return;
  const order = (mlData('orders')?.orders || []).find(x => Number(x.id) === Number(b.dataset.poChange || b.dataset.poEnd));
  if (!order) return;
  if (b.dataset.poChange) {
    openPurchaseOrder({...order, project_id: order.project_ids[0], replaces: order.id, was: order.po_number,
      lines: order.lines.map(x => ({item: x.item, qty: String(x.qty), unit: x.unit, rate: (x.unit_rate_paise / 100).toFixed(2)}))});
    return;
  }
  const reason = await askReason(order.can_change ? `Cancel order ${order.po_number}? No bill or goods can be entered on it after this.`
    : `Close order ${order.po_number}? ${mlRs(order.not_come_paise)} of it will not be expected any more. What is already entered stays, and goods that came can still be billed.`, 'Send for approval');
  if (!reason) return;
  b.disabled = true;
  try {
    const sent = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: 'finance_close_po', data: {po_id: Number(order.id), reason}, evidence: 'Ended from the list of purchase orders'})});
    await refresh();
    await senseOfferImmediateReview(sent.ticket_id, `${order.can_change ? 'Cancelling' : 'Closing'} order ${order.po_number} sent for approval`);
  } catch (err) {
    notify(err.message, true);
    if (b.isConnected) b.disabled = false;
  }
});
