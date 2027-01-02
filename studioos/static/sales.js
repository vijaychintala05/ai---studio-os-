'use strict';
const salesDay = typeof dayText === 'function' ? dayText : day => String(day ?? '');   // dates as people read them (app.js)

const SALES_VIEWS = {sales: 'Sales', receipts: 'Receipts and retainers'};
const SALES_STATES = {
  '01': 'Jammu and Kashmir', '02': 'Himachal Pradesh', '03': 'Punjab', '04': 'Chandigarh',
  '05': 'Uttarakhand', '06': 'Haryana', '07': 'Delhi', '08': 'Rajasthan',
  '09': 'Uttar Pradesh', '10': 'Bihar', '11': 'Sikkim', '12': 'Arunachal Pradesh',
  '13': 'Nagaland', '14': 'Manipur', '15': 'Mizoram', '16': 'Tripura',
  '17': 'Meghalaya', '18': 'Assam', '19': 'West Bengal', '20': 'Jharkhand',
  '21': 'Odisha', '22': 'Chhattisgarh', '23': 'Madhya Pradesh', '24': 'Gujarat',
  '26': 'Dadra and Nagar Haveli and Daman and Diu', '27': 'Maharashtra', '29': 'Karnataka',
  '30': 'Goa', '31': 'Lakshadweep', '32': 'Kerala', '33': 'Tamil Nadu', '34': 'Puducherry',
  '35': 'Andaman and Nicobar Islands', '36': 'Telangana', '37': 'Andhra Pradesh', '38': 'Ladakh',
};
const salesMoney = paise => paiseText(paise);
const salesOption = (value, label, selected) =>
  `<option value="${esc(value)}"${String(value) === String(selected) ? ' selected' : ''}>${esc(label)}</option>`;
const salesOptions = (rows, selected) => rows.map(row => salesOption(row.id, row.name, selected)).join('');
const salesBook = () => state.sales ||= {tab: 'quotes', companyId: null, clientId: null, form: null, q: '', statusFilter: 'all', stmtFrom: '', stmtTo: '', statementLoading: false, statementError: null};
const salesAddDays = addDaysIso;
const salesCompany = book => book.options.companies.find(row => row.id === book.companyId);
const salesProject = (book, id) => book.options.projects.find(row => Number(row.id) === Number(id));
function salesFormCompany(book, form) {
  const project = salesProject(book, form.elements.project_id?.value);
  return book.options.companies.find(row => row.id === project?.company_id) || salesCompany(book);
}
const salesName = (rows, id) => rows.find(row => row.id === id)?.name || '—';
const salesButton = (action, text, id = null, primary = false) =>
  `<button type="button" class="btn btn-${primary ? 'primary' : 'secondary'}" data-sales-action="${action}"${id === null ? '' : ` data-id="${Number(id)}"`}>${esc(text)}</button>`;
// A new invoice, quote or credit note can be started from any tab. The button for the open tab is the main one.
const salesCreateButtons = tab => [['invoice', 'New tax invoice', 'invoices'], ['quote', 'New quote', 'quotes'], ['credit', 'New credit note', 'credits']]
  .map(([action, text, own]) => salesButton(action, text, null, tab === own)).join('\n    ');
// The short money forms look like the New task form: the amount written large, everything else a chip (fields.js).
// Forms with item lines keep the ordinary boxed fields.
const SALES_COMPACT = ['receipt', 'advance', 'accept', 'decline', 'apply', 'apply-credit', 'refund-retainer', 'refund-credit', 'undo-refund', 'undo-retainer'];
let salesCompact = false;
const SALES_CHIP_ICONS = {client_id: 'me', project_id: 'projects', invoice_id: 'payment', deposit_account_id: 'books', paid_from_account_id: 'books'};
const SALES_CHIP_HINTS = {tds: 'TDS deducted (optional)', reference: 'Reference / UTR no.'};
function salesSelect(name, label, choices, required = true, disabled = false) {
  const control = `<select class="form-input" id="sales-field-${name}" name="${name}"${required ? ' required' : ''}${disabled ? ' disabled' : ''}>${choices}</select>`;
  if (salesCompact) return fieldChip({id: `sales-field-${name}`, label: esc(label), icon: SALES_CHIP_ICONS[name], control});
  return `<div class="field"><label for="sales-field-${name}">${esc(label)}</label>
    ${control}</div>`;
}
function salesInput(name, label, value = '', type = 'text', attributes = ' required') {
  const control = id => `<input class="form-input${id && ['reason', 'note'].includes(name) ? ' fc-brief' : ''}"${id ? ` id="${id}"` : ''} name="${name}" type="${type}" value="${esc(value)}"${attributes}>`;
  if (!salesCompact) return `<label class="field"><span>${esc(label)}</span>${control('')}</label>`;
  const id = `sales-field-${name}`;
  if (name === 'amount') return `<div class="sales-lead"><label for="${id}">${esc(label)}</label><div class="fc-name fc-amount"><span class="fc-rupee" aria-hidden="true">₹</span>${control(id).replace('class="form-input', 'class="form-input fc-title')}</div></div>`;
  if (name === 'reason' || name === 'note') return `<div class="sales-brief"><label class="sr-only" for="${id}">${esc(label)}</label>${control(id).replace('>', ` placeholder="${esc(label)}">`)}</div>`;
  return fieldChip({id, label: esc(label), kind: type === 'date' ? 'date' : 'text', prefix: type === 'date', icon: type === 'date' ? 'calendar' : name === 'tds' ? 'payment' : 'scope',
    control: type === 'date' ? control(id) : control(id).replace('>', ` placeholder="${esc((SALES_CHIP_HINTS[name] || label) + (/\brequired\b/.test(attributes) ? ' *' : ''))}">`)});
}
// Photos or PDFs of the slip or cheque. They are uploaded as they are picked; their numbers go with the payment.
const salesFilesField = () => `<div class="sales-brief sales-files"><label for="sales-field-files">Photo or PDF (optional, up to 5)</label>
  <input type="file" id="sales-field-files" data-sales-files accept="image/jpeg,image/png,application/pdf" multiple>
  <ul data-sales-file-list></ul></div>`;
function salesReferenceRule(form) {   // cash has no UTR or cheque number
  const field = form.elements.reference, account = form.elements.deposit_account_id;
  if (!field || !account) return;
  const chosen = salesCompany(salesBook())?.deposit_accounts.find(row => String(row.id) === account.value);
  field.required = chosen?.kind !== 'cash';
  field.placeholder = field.required ? 'Reference / UTR no.' : 'Reference (optional for cash)';
}
async function salesAddFiles(input) {
  const form = input.form, submit = form.querySelector('[type="submit"]'), list = form.querySelector('[data-sales-file-list]');
  const files = [...input.files];
  input.value = '';
  submit.disabled = true;   // a payment sent now would leave the file behind
  for (const file of files) {
    if (list.children.length >= 5) { notify('Attach up to five files per payment.', true); break; }
    try {
      const {filename, base64} = await encodeFile(file);
      const saved = await api('/api/expense-images', {method: 'POST', body: JSON.stringify({filename, base64})});
      list.insertAdjacentHTML('beforeend', `<li data-file-id="${Number(saved.id)}"><span>${esc(saved.filename)}</span> <button type="button" class="btn btn-secondary btn-sm" data-sales-action="remove-file">Remove</button></li>`);
    } catch (error) {
      notify(error.message || 'The file could not be added.', true);
    }
  }
  submit.disabled = false;
}
document.addEventListener('change', event => {
  if (event.target.matches?.('[data-sales-files]')) { salesAddFiles(event.target); return; }
  const form = event.target.closest?.('[data-sales-form]');
  if (form) salesReferenceRule(form);
});
document.addEventListener('click', event => {
  event.target.closest?.('[data-sales-action="remove-file"]')?.closest('li').remove();
});
const salesAmount = (name, label, value = '', required = true) => salesInput(name, label, value,
  'text', ` inputmode="decimal" autocomplete="off"${required ? ' required' : ''}`);

function salesCurrent(book, view) {
  return state.sales === book && state.view === view && hasFinance() && !state.mustSetup2fa;
}

// A half-filled quote or invoice waits in this tab, so opening another screen and coming back never empties it.
const SALES_KEPT_TYPES = ['quote', 'invoice'];
function salesDraftKey(type) {
  return `studioos-${type}-form:${state.user?.username}`;
}

function salesReadDraft(type) {
  try { return JSON.parse(sessionStorage.getItem(salesDraftKey(type)) || 'null'); }
  catch (_) { return null; }
}

function salesRememberQuote(form, book) {
  const type = form?.dataset.salesForm;
  if (type === 'credit' && book.form && !book.form.fromInvoice) {      // its fields are plain boxes, so they are kept as they stand
    try {
      sessionStorage.setItem(salesDraftKey(type), JSON.stringify({company: book.companyId, key: book.form.key, vendor: Boolean(book.form.vendor), saved: Object.fromEntries(new FormData(form))}));
    } catch (_) { /* kept on this screen only */ }
    return;
  }
  if (!SALES_KEPT_TYPES.includes(type) || !book.form) return;
  book.form.kept = salesKeepForm(form);
  try {
    sessionStorage.setItem(salesDraftKey(type), JSON.stringify({company: book.companyId, key: book.form.key,
      id: book.form.id ?? null, stage: book.form.stage, kept: book.form.kept}));
  } catch (_) { /* The in-memory draft stays available during navigation. */ }
}

function salesForgetQuote(form) {
  const type = form?.dataset.salesForm;
  if (type !== 'credit' && !SALES_KEPT_TYPES.includes(type)) return;
  try { sessionStorage.removeItem(salesDraftKey(type)); } catch (_) {}
}

// A statement response belongs to the latest read for this visit and exact filter scope.
function salesStatementRead(book) {
  const token = book.statementRead = {};
  const client = book.clientId, company = book.companyId;
  const from = book.stmtFrom, to = book.stmtTo;
  return {
    url: client ? salesStatementUrl(book, client) : null,
    invalid: Boolean(from && to && from > to),
    current: () => book.statementRead === token && salesCurrent(book, 'receipts')
      && book.companyId === company && book.clientId === client && book.stmtFrom === from && book.stmtTo === to,
  };
}

async function salesReadStatementPanel(book, {rerender = true} = {}) {
  const read = salesStatementRead(book);
  book.statementLoading = Boolean(read.url && !read.invalid);
  book.statementError = read.invalid ? 'The From date must be on or before the To date.' : null;
  if (rerender) render();
  if (!book.statementLoading) return;
  try {
    const statement = await api(read.url);
    if (read.current()) book.statement = statement;
  } catch (error) {
    if (read.current()) book.statementError = error.message;
  } finally {
    if (read.current()) {
      book.statementLoading = false;
      if (rerender) render();
    }
  }
}

async function salesLoad(book, view) {
  const request = {};
  book.request = request;
  const current = () => salesCurrent(book, view) && book.request === request;
  try {
    if (!book.options || !book.options.companies?.length) book.options = await api('/api/sales/options');
    if (!current()) return;
    // The Invoices tab brings back a half-filled invoice, the Quotes tab a half-filled quote.
    const type = book.tab === 'invoices' ? 'invoice' : book.tab === 'quotes' && !book.fromBooks ? 'quote' : null;
    const saved = view === 'sales' && !book.form && type ? salesReadDraft(type) : null;
    book.fromBooks = false;
    if (saved && book.options.companies.some(c => c.id === saved.company)) {
      book.companyId = saved.company;
      book.form = {type, id: saved.id ?? null, stage: saved.stage, key: saved.key, kept: saved.kept, back: true};
    }
    book.companyId ??= book.options.companies[0]?.id;
    if (!book.companyId) return;
    const entity = `?entity_id=${book.companyId}`;
    if (view === 'sales') {
      const [quotes, invoices, summary] = await Promise.all([
        api('/api/sales/quotes' + entity), api('/api/sales/invoices' + entity),
        api('/api/sales/summary' + entity + '&include_details=true'),
      ]);
      if (!current()) return;
      Object.assign(book, {clientEmail: Boolean(quotes.client_email), quotes: quotes.quotes, invoices: invoices.invoices, summary});
    } else {
      // Every payment and retainer the company received, so one can be found without first picking the client.
      const [received] = await Promise.all([api('/api/sales/payments-received' + entity),
        salesReadStatementPanel(book, {rerender: false})]);
      if (!current()) return;
      book.received = received;
    }
  } catch (error) {
    if (current()) book.error = error.message;
  } finally {
    if (current()) {
      book.request = null;
      book.loaded = true;
      render();
      salesOpenWaiting(book);
    }
  }
}

const SALES_NUM_COLS = new Set(['Total', 'Still owed', 'Available', 'Amount', 'TDS', 'Invoiced', 'Paid or credited', 'Balance']);
// The customer statement for the chosen period, so the opening balance, running balance and closing balance cover it.
function salesStatementUrl(book, clientId) {
  const params = new URLSearchParams({entity_id: String(book.companyId)});
  if (book.stmtFrom) params.set('date_from', book.stmtFrom);
  if (book.stmtTo) params.set('date_to', book.stmtTo);
  return `/api/sales/clients/${Number(clientId)}/statement?${params}`;
}

// Zoho's statement of account: what the client owed when the period began, each item with the balance after it, and
// what the client owed at the end.
function salesAccountHtml(book, account) {
  if (!account) return '';
  const label = {invoice: 'Invoice', payment: 'Payment', retainer_applied: 'Retainer applied', credit_note: 'Credit note', refund: 'Refund paid', write_off: 'Bad debt written off'};
  const money = paise => paise ? esc(salesMoney(paise)) : '';
  const start = book.stmtFrom ? `Opening balance on ${esc(book.stmtFrom)}` : 'Opening balance';
  const end = book.stmtTo ? `Closing balance on ${esc(book.stmtTo)}` : 'Closing balance';
  const rows = [`<tr><th scope="row" colspan="5">${start}</th><td class="num">${esc(salesMoney(account.opening_balance_paise))}</td></tr>`,
    ...account.activity.map(row => `<tr><td>${esc(salesDay(row.date))}</td><th scope="row">${esc(label[row.kind] || row.kind)} ${esc(row.reference || '')}</th>
      <td>${esc(row.kind==='invoice' && /^Due \d{4}-\d{2}-\d{2}$/.test(row.detail||'')?'Due '+salesDay(row.detail.slice(4)):row.detail||'')}</td><td class="num">${money(row.charge_paise)}</td><td class="num">${money(row.credit_paise)}</td>
      <td class="num">${esc(salesMoney(row.balance_paise))}</td></tr>`),
    `<tr><th scope="row" colspan="5">${end}</th><td class="num"><strong>${esc(salesMoney(account.closing_balance_paise))}</strong></td></tr>`];
  const note = account.activity.length ? '' : '<p class="muted">Nothing was invoiced, paid or credited in this period.</p>';
  return '<h3 class="w-sub">Account for this period</h3>' + note
    + salesTable(['Date', 'Item', 'Details', 'Invoiced', 'Paid or credited', 'Balance'], rows, '');
}

// Mobile cards reuse table headings, including after a live search replaces the rows.
function salesLabelRows(root) {
  for (const table of root.querySelectorAll('table.sales-register')) {
    const columns = Array.from(table.tHead.rows[0].cells, th => th.dataset.label || th.textContent);
    for (const row of table.tBodies[0].rows) {
      Array.from(row.cells).forEach((cell, i) => { cell.dataset.label = columns[i]; });
    }
  }
}

/* What each register column sorts by. A heading with no entry here (Actions) does not sort. */
const SALES_SORTS = {
  quotes: {Quote: x => x.quote_number, Client: (x, b) => salesName(b.options.clients, x.client_id), Project: (x, b) => salesName(b.options.projects, x.project_id),
    'Ver.': x => x.version, 'Valid until': x => x.valid_until, Total: x => x.total_paise,
    Status: (x, b) => salesQuoteStatus(x, salesQuoteGroups(b.quotes).get(x.quote_number), b.options.today || '').label},
  invoices: {Invoice: x => x.invoice_number, Client: x => x.client_name, Date: x => x.invoice_date, 'Due date': x => x.due_date,
    Total: x => x.total_paise, 'Still owed': x => (x.reversed ? 0 : x.owed_paise), Status: (x, b) => salesInvoiceStatus(x, b.options.today || '').label},
  credits: {'Credit note': x => x.note_number, Client: x => x.client_name, 'Against invoice': x => x.invoice_number, Date: x => x.note_date,
    Total: x => x.total_paise, Status: x => (x.reversed ? 'Reversed' : 'Posted')},
};
function salesSorted(book, list) {
  const [label, dir] = book.sort?.[book.tab] || [];
  const by = SALES_SORTS[book.tab]?.[label];
  if (!by) return list;                                  // nothing chosen: the order the server gave, newest first
  return list.map((x, i) => [by(x, book) ?? '', x, i]).sort(([a, , i], [b, , j]) =>
    (typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), 'en', {numeric: true, sensitivity: 'base'})) * dir || i - j).map(e => e[1]);
}
function salesHeading(label, book) {
  const num = SALES_NUM_COLS.has(label) ? ' class="num"' : '';
  if (!book || !SALES_SORTS[book.tab]?.[label]) return `<th scope="col"${num}>${esc(label)}</th>`;
  const [on, dir] = book.sort?.[book.tab] || [], mine = on === label;
  return `<th scope="col"${num} data-label="${esc(label)}" aria-sort="${mine ? (dir > 0 ? 'ascending' : 'descending') : 'none'}"><button type="button" class="ml-sort" data-sales-sort="${esc(label)}">${esc(label)}<span aria-hidden="true">${mine ? (dir > 0 ? ' ▲' : ' ▼') : ''}</span></button></th>`;
}
/* The one thing most often done next stays a button; the rest are one tap away. */
const salesMore = items => (items ? `<details class="money-more money-row-more"><summary class="btn btn-secondary btn-sm">More</summary><div class="money-more-menu">${items}</div></details>` : '');
const salesInvoiceLink = (id, number) => `<button type="button" class="link-btn" data-dp-open data-dp-kind="invoice" data-dp-id="${Number(id)}" data-dp-title="${esc(number)}">${esc(number)}</button>`;

function salesTable(headings, rows, emptyText, book = null) {
  if (!rows.length) return `<p class="muted">${esc(emptyText)}</p>`;
  return `<div class="w-table-wrap"><table class="w-table sales-register">
    <thead><tr>${headings.map(label => salesHeading(label, book)).join('')}</tr></thead>
    <tbody>${rows.join('')}</tbody></table></div>`;
}

function salesPanel(title, content, headExtra = '', extraClass = '') {
  return `<section class="panel${extraClass ? ' ' + extraClass : ''} section-gap"><div class="panel-head"><h2 class="panel-title">${esc(title)}</h2>${headExtra}</div><div class="panel-body">${content}</div></section>`;
}

function salesTiles(entries) {
  return `<div class="v-tiles section-gap">${entries.map(([label, amount, count]) => `<div class="v-tile">
    <div class="v-tile-value">${esc(salesMoney(amount).replace(/\.00$/, ''))}</div>
    <div class="v-tile-label">${esc(label)}${count === undefined ? '' : ` · ${count}`}</div></div>`).join('')}</div>`;
}

function salesQuoteGroups(quotes) {
  const groups = new Map();
  for (const quote of quotes) {
    const group = groups.get(quote.quote_number) || {};
    if (!group.latest || quote.version > group.latest.version) group.latest = quote;
    if (quote.accepted) group.accepted = quote;
    groups.set(quote.quote_number, group);
  }
  return groups;
}

function salesQuoteStatus(quote, group, today) {
  const active = !group.accepted && group.latest.id === quote.id;
  if (quote.invoice_id && quote.left_paise > 0) return {key: 'part', label: `Part billed · ${salesMoney(quote.left_total_paise ?? quote.left_paise)} left`, tone: 'warn', active: false};
  if (quote.invoice_id) return {key: 'invoiced', label: `Invoiced${quote.invoice_number ? ` · ${quote.invoice_number}` : ''}`, tone: 'success', active: false};
  if (quote.accepted) return {key: 'accepted', label: 'Accepted', tone: 'success', active};
  if (quote.declined) return {key: 'declined', label: 'Declined', tone: '', active};
  if (!active) return {key: 'earlier', label: 'Earlier version', tone: '', active};
  if (quote.valid_until && today && quote.valid_until < today) return {key: 'expired', label: 'Expired', tone: 'warn', active};
  // Approved and waiting for the client's answer. "Draft" read as not yet approved.
  return {key: 'open', label: 'Open', tone: '', active};
}

// What a payment form starts with: what is due now. Money held back as retention waits for its own day, as on the invoice.
const salesDueNow = row => ((Number(row.due_now_paise) || Number(row.owed_paise)) / 100).toFixed(2);
const salesInvoiceIsUnpaid = invoice => !invoice.reversed && invoice.owed_paise > 0;

// Paid in part and still owed, whether or not it is also late.
const salesInvoiceIsPartPaid = invoice => salesInvoiceIsUnpaid(invoice) && Number(invoice.owed_paise) < Number(invoice.total_paise);

function salesInvoiceStatus(invoice, today) {
  if (invoice.reversed) return {key: 'reversed', label: 'Reversed', tone: ''};
  // Written off is not paid: the money never came.
  if (Number(invoice.owed_paise) === 0 && Number(invoice.written_off_paise) > 0) return {key: 'written_off', label: Number(invoice.written_off_paise) < Number(invoice.total_paise) ? 'Part-paid, rest written off' : 'Written off', tone: 'warn'};
  if (Number(invoice.owed_paise) === 0) return {key: 'paid', label: 'Paid', tone: 'success'};
  // Retention the client holds is not late until its own day.
  if (invoice.due_date && today && invoice.due_date < today && Number(invoice.owed_paise) > Number(invoice.retention_held_paise || 0)) return {key: 'overdue', label: 'Overdue', tone: 'critical'};
  if (Number(invoice.owed_paise) < Number(invoice.total_paise)) return {key: 'part_paid', label: 'Part-paid', tone: 'warn'};
  return {key: 'unpaid', label: 'Unpaid', tone: ''};
}

/* One quote, opened from the list: what was quoted, where it stands, and everything that can be done with it. */
function salesQuoteDetail(quote, book) {
  const st = salesQuoteStatus(quote, salesQuoteGroups(book.quotes).get(quote.quote_number), book.options.today || '');
  const facts = [['Client', salesName(book.options.clients, quote.client_id)], ['Project', salesName(book.options.projects, quote.project_id)],
    ['Quote date', salesDay(quote.quote_date)], ['Valid until', salesDay(quote.valid_until)], ['Version', `v${Number(quote.version)}`],
    quote.accepted_date ? ['Accepted on', salesDay(quote.accepted_date)] : null,
    quote.declined ? ['Declined on', salesDay(quote.declined_date)] : null, quote.declined && quote.decline_reason ? ['Why', quote.decline_reason] : null,
    quote.note ? ['Notes', quote.note] : null].filter(Boolean);
  const cut = quote.lines.some(line => Number(salesLineDiscount(line)) > 0);
  const lines = quote.lines.map(line => `<tr><td>${esc(salesUnitOf(line.description)[0])}</td><td class="num">${esc(String(line.quantity))}${salesUnitOf(line.description)[1] ? ' ' + esc(salesUnitOf(line.description)[1]) : ''}</td><td class="num">${esc(salesMoney(salesLineRate(line)))}</td>${cut ? `<td class="num">${salesLineDiscount(line) ? esc(Number(salesLineDiscount(line)) + '%') : ''}</td>` : ''}
    <td class="num">${Number(line.tax_rate_bps) / 100}%</td><td class="num">${esc(salesMoney(line.line_total_paise))}</td></tr>`);
  const open = st.active && !quote.accepted && !quote.invoice_id;
  const id = Number(quote.id);
  return `<div class="modal-head"><h3 id="salesQuoteTitle">Quote ${esc(quote.quote_number)}</h3><button type="button" class="icon-btn" data-quote-shut aria-label="Close" title="Close">✕</button></div>
    <p>${pill(st.label, st.tone)}</p><dl class="dp-facts">${facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
    ${salesTable(['Item', 'Quantity', 'Rate', ...(cut ? ['Discount'] : []), 'GST', 'Total'], lines, 'No items.')}
    <p class="num"><strong>Total ${esc(salesMoney(quote.total_paise))}</strong> <span class="muted">including GST ${esc(salesMoney(quote.tax_paise))}</span></p>
    <div class="modal-actions"><a href="/api/sales/quotes/${id}/pdf" target="_blank" rel="noopener" class="btn btn-secondary">Open PDF</a>` +
    (open ? salesButton('decline', 'Client declined', id) + salesButton('accept', 'Mark accepted', id) + salesButton('revise', 'Revise', id) : '') +
    ((open && !quote.declined) || (quote.accepted && (!quote.invoice_id || quote.left_paise > 0)) ? salesButton('convert', quote.invoice_id ? 'Bill next stage' : 'Turn into invoice', id, true) : '') + '</div>';
}
function salesOpenQuote(id) {
  const book = salesBook(), quote = book.quotes.find(row => row.id === Number(id));
  if (!quote) return;
  const box = document.createElement('dialog');
  box.className = 'modal sales-quote-dialog';
  box.setAttribute('aria-labelledby', 'salesQuoteTitle');
  box.innerHTML = salesQuoteDetail(quote, book);
  box.addEventListener('close', () => box.remove());
  box.addEventListener('click', event => { if (event.target.closest('[data-quote-shut],[data-sales-action]')) box.close(); });
  document.body.append(box);
  box.showModal();
}
// Anywhere on a quote's row opens it; its own buttons and links keep their job.
document.addEventListener('click', event => {
  const row = event.target.closest('.sales-quote-row');
  if (!row || event.target.closest('button,a,summary,details,input')) return;
  salesOpenQuote(row.querySelector('[data-sales-action="open-quote"]')?.dataset.id);
});

function salesRegisterTableHtml(book) {
  const today = book.options.today || '';
  const q = String(book.q || '').trim().toLowerCase();
  const filt = book.statusFilter || 'all';
  if (book.tab === 'quotes') {
    const groups = salesQuoteGroups(book.quotes);
    const rows = salesSorted(book, book.quotes).filter(quote => {
      const group = groups.get(quote.quote_number);
      const st = salesQuoteStatus(quote, group, today);
      if (filt !== 'all' && st.key !== filt) return false;
      if (!q) return true;
      const clientName = salesName(book.options.clients, quote.client_id).toLowerCase();
      const projectName = salesName(book.options.projects, quote.project_id).toLowerCase();
      return String(quote.quote_number || '').toLowerCase().includes(q) || clientName.includes(q) || projectName.includes(q);
    }).map(quote => {
      const group = groups.get(quote.quote_number);
      const st = salesQuoteStatus(quote, group, today);
      const actions = (quote.invoice_id && quote.left_paise > 0
        ? `<button type="button" class="btn btn-primary btn-sm" data-sales-action="convert" data-id="${Number(quote.id)}">Bill next stage</button>` : '') + (quote.invoice_id
        ? `<button type="button" class="btn btn-secondary btn-sm" data-dp-open data-dp-kind="invoice" data-dp-id="${Number(quote.invoice_id)}" data-dp-title="${esc(quote.invoice_number || 'Invoice')}">View invoice</button>`
        : quote.accepted ? `<button type="button" class="btn btn-primary btn-sm" data-sales-action="convert" data-id="${Number(quote.id)}">Turn into invoice</button>` : st.active
        // An open quote can go straight to an invoice: approving the invoice also marks the quote accepted.
        ? `<button type="button" class="btn btn-primary btn-sm" data-sales-action="convert" data-id="${Number(quote.id)}">Turn into invoice</button>` : '');
      const more = `<a href="/api/sales/quotes/${Number(quote.id)}/pdf" target="_blank" rel="noopener" class="btn btn-secondary btn-sm">Open PDF</a>` +
        (book.clientEmail ? `<button type="button" class="btn btn-secondary btn-sm" data-sales-action="email-quote" data-id="${Number(quote.id)}">Email to client</button>` : '') +
        (st.active && !quote.accepted && !quote.invoice_id ? `<button type="button" class="btn btn-secondary btn-sm" data-sales-action="revise" data-id="${Number(quote.id)}">Revise</button><button type="button" class="btn btn-secondary btn-sm" data-sales-action="accept" data-id="${Number(quote.id)}">Mark accepted</button><button type="button" class="btn btn-secondary btn-sm" data-sales-action="decline" data-id="${Number(quote.id)}">Client declined</button>` : '') +
        `<button type="button" class="btn btn-secondary btn-sm" data-sales-action="clone-quote" data-id="${Number(quote.id)}">Clone</button>`;
      const status = st.key === 'invoiced'
        ? `<span class="sales-quote-status-desktop">${pill(st.label, st.tone)}</span><span class="sales-quote-status-mobile"><span>${pill('Invoiced', st.tone)}</span><span class="sales-quote-invoice-ref">${esc(quote.invoice_number || '')}</span></span>`
        : pill(st.label, st.tone);
      const total = esc(salesMoney(quote.total_paise));
      return `<tr class="sales-quote-row"><th scope="row" data-label="Quote"><button type="button" class="link-btn sales-quote-number" data-sales-action="open-quote" data-id="${Number(quote.id)}">${esc(quote.quote_number)}</button></th>
        <td data-label="Client"><span class="sales-quote-client">${esc(salesName(book.options.clients, quote.client_id))}</span></td>
        <td data-label="Project">${esc(salesName(book.options.projects, quote.project_id))}</td>
        <td data-label="Ver.">v${Number(quote.version)}</td><td data-label="Valid until">${esc(salesDay(quote.valid_until))}</td>
        <td class="num sales-quote-total-cell" data-label="Total"><span class="sales-quote-total">${total}</span></td>
        <td class="sales-quote-status-cell" data-label="Status"><span class="sales-quote-status">${status}</span></td>
        <td data-label="Actions"><div class="money-row-actions">${actions}${salesMore(more)}</div></td></tr>`;
    });
    return `<div class="sales-quote-table">${salesTable(
      ['Quote', 'Client', 'Project', 'Ver.', 'Valid until', 'Total', 'Status', 'Actions'],
      rows, book.quotes.length ? 'No quotes match your search or filter.' : 'No quotes for this company yet.', book)}</div>`;
  }
  if (book.tab === 'credits') {
    const notes = book.summary?.credit_notes || [];
    const rows = salesSorted(book, notes).filter(n => {
      if (filt === 'posted' && n.reversed) return false;
      if (filt === 'reversed' && !n.reversed) return false;
      if (!q) return true;
      return String(n.note_number || '').toLowerCase().includes(q) || String(n.client_name || '').toLowerCase().includes(q) || String(n.invoice_number || '').toLowerCase().includes(q);
    }).map(n => `<tr><th scope="row">${esc(n.note_number)}</th>
      <td>${esc(n.client_name)}</td><td>${esc(n.invoice_number || '—')}</td><td>${esc(salesDay(n.note_date))}</td>
      <td class="num">${esc(salesMoney(n.total_paise))}</td>
      <td>${n.reversed ? pill('Reversed', '') : pill('Posted', 'success')}</td>
      <td><div class="money-row-actions"><a href="/api/sales/credit-notes/${Number(n.id)}/pdf" target="_blank" rel="noopener" class="btn btn-secondary btn-sm">PDF</a>` +
      (n.reversed ? '' : `<button type="button" class="btn btn-secondary btn-sm" data-sales-reverse-credit="${Number(n.id)}" data-ref="${esc(n.note_number)}">Reverse</button>`) +
      `</div></td></tr>`);
    return '<p class="muted">This list shows client credit notes. For a supplier credit, open the supplier in Contacts.</p>' +
      '<button type="button" class="btn btn-secondary btn-sm" data-sense-new="contacts">Open Contacts</button>' + salesTable(
      ['Credit note', 'Client', 'Against invoice', 'Date', 'Total', 'Status', 'Actions'],
      rows, notes.length ? 'No credit notes match your search or filter.' : 'No posted client credit notes for this company yet.', book);
  }
  const rows = salesSorted(book, book.invoices).filter(invoice => {
    if (filt === 'unpaid') {
      if (!salesInvoiceIsUnpaid(invoice)) return false;
    } else if (filt === 'part_paid') {
      if (!salesInvoiceIsPartPaid(invoice)) return false;
    } else if (filt !== 'all' && salesInvoiceStatus(invoice, today).key !== filt) return false;
    if (!q) return true;
    const projectName = salesName(book.options.projects, invoice.project_id).toLowerCase();
    return String(invoice.invoice_number || '').toLowerCase().includes(q) || String(invoice.client_name || '').toLowerCase().includes(q) || projectName.includes(q);
  }).map(invoice => {
    const st = salesInvoiceStatus(invoice, today);
    return `<tr><th scope="row">${salesInvoiceLink(invoice.id, invoice.invoice_number)}</th>
      <td>${esc(invoice.client_name)}</td><td>${esc(salesDay(invoice.invoice_date))}</td><td>${esc(salesDay(invoice.due_date))}</td>
      <td class="num">${esc(salesMoney(invoice.total_paise))}</td><td class="num">${esc(salesMoney(invoice.owed_paise))}${invoice.retention_held_paise > 0 ? `<div class="muted">${esc(salesMoney(invoice.retention_held_paise))} held till ${esc(salesDay(invoice.retention_due_date))}</div>` : ''}</td>
      <td>${pill(st.label, st.tone)}${st.key === 'overdue' && salesInvoiceIsPartPaid(invoice) ? ' ' + pill('Part-paid', 'warn') : ''}</td>
      <td><div class="money-row-actions">${salesInvoiceIsUnpaid(invoice) ? `<button type="button" class="btn btn-primary btn-sm" data-sales-action="pay-invoice" data-id="${Number(invoice.id)}">Record payment</button>` : ''}` +
      salesMore(`<button type="button" class="btn btn-secondary btn-sm" data-dp-open data-dp-kind="invoice" data-dp-id="${Number(invoice.id)}" data-dp-title="${esc(invoice.invoice_number)}">${st.key === 'overdue' ? 'Remind' : 'Details'}</button><a href="/api/sales/invoices/${Number(invoice.id)}/pdf" target="_blank" rel="noopener" class="btn btn-secondary btn-sm">PDF</a>`) + `</div></td></tr>`;
  });
  return salesTable(
    ['Invoice', 'Client', 'Date', 'Due date', 'Total', 'Still owed', 'Status', 'Actions'],
    rows, book.invoices.length ? 'No invoices match your search or filter.' : 'No invoices for this company yet.', book);
}

function salesRegister(book) {
  const groups = salesQuoteGroups(book.quotes);
  const open = [...groups.values()].filter(group => !group.accepted && !group.latest.declined && group.latest.valid_until >= book.options.today)
    .map(group => group.latest);
  const unpaid = book.invoices.filter(salesInvoiceIsUnpaid);
  const sum = (rows, field) => rows.reduce((total, row) => total + row[field], 0);
  const stats = salesTiles([
    ['Open quotes', sum(open, 'total_paise'), open.length],
    ['Unpaid invoices', sum(unpaid, 'owed_paise'), unpaid.length],
    ['Collected this month', book.summary.collected_paise],
    ['Unallocated client retainers', book.summary.unallocated_advance_paise],
  ]);
  const pendingDrafts = book.summary?.pending_drafts || [];
  const pendingBanner = pendingDrafts.length
    ? `<div class="notice section-gap" role="status"><strong>${pendingDrafts.length} sales draft${pendingDrafts.length === 1 ? '' : 's'} waiting for approval</strong> (${pendingDrafts.slice(0, 4).map(d => esc(d.number)).join(', ')}${pendingDrafts.length > 4 ? '…' : ''}). <button type="button" class="btn btn-secondary btn-sm" data-view="inbox">Open Inbox</button></div>`
    : '';
  const tabs = `<div class="money-toolbar" aria-label="Sales register">
    <div class="sense-filter-bar" role="tablist" aria-label="Register view">
      <button type="button" class="sense-filter-pill${book.tab === 'quotes' ? ' active' : ''}" role="tab" aria-selected="${book.tab === 'quotes'}" data-sales-action="quotes" aria-pressed="${book.tab === 'quotes'}">Quotes (${salesQuoteGroups(book.quotes).size})</button>
      <button type="button" class="sense-filter-pill${book.tab === 'invoices' ? ' active' : ''}" role="tab" aria-selected="${book.tab === 'invoices'}" data-sales-action="invoices" aria-pressed="${book.tab === 'invoices'}">Invoices (${book.invoices.length})</button>
      <button type="button" class="sense-filter-pill${book.tab === 'credits' ? ' active' : ''}" role="tab" aria-selected="${book.tab === 'credits'}" data-sales-action="credits" aria-pressed="${book.tab === 'credits'}">Credit notes</button>
    </div>
    <div class="money-toolbar-group">${salesCreateButtons(book.tab)}</div></div>`;
  const filterChoices = book.tab === 'quotes'
    ? [['all', 'All'], ['open', 'Open'], ['accepted', 'Accepted'], ['part', 'Part billed'], ['invoiced', 'Invoiced'], ['declined', 'Declined'], ['expired', 'Expired']]
    : book.tab === 'credits'
    ? [['all', 'All'], ['posted', 'Posted'], ['reversed', 'Reversed']]
    : [['all', 'All'], ['unpaid', 'Unpaid'], ['overdue', 'Overdue'], ['part_paid', 'Part-paid'], ['paid', 'Paid'], ['written_off', 'Written off'], ['reversed', 'Reversed']];
  const filt = book.statusFilter || 'all';
  const controls = `<div class="sbar"><label class="sb-search">${icon('search', 14)}<input type="search" name="sales_search" placeholder="Search by number, client or project" value="${esc(book.q || '')}" aria-label="Search ${book.tab}"></label>` +
    `<div class="sb-seg sb-seg-scroll" role="group" aria-label="Filter by status">` +
    filterChoices.map(([k, l]) => `<button type="button" data-sales-filter="${k}" aria-pressed="${filt === k}">${esc(l)}</button>`).join('') + `</div></div>`;
  const panelTitle = book.tab === 'quotes' ? 'Quotes' : book.tab === 'credits' ? 'Credit notes' : 'Invoices';
  return stats + salesSetupNotice(book) + pendingBanner + tabs + salesPanel(panelTitle, controls + `<div data-sales-table>${salesRegisterTableHtml(book)}</div>`);
}

function salesStatement(book) {
  const statement = book.statement;
  const clientPicker = salesSelect('statement_client', 'Client',
    salesOption('', 'Choose a client', book.clientId) + salesOptions(book.options.clients, book.clientId), false);
  const dateFilter = `<div class="money-inline-filter"><label class="g-field"><span>From</span><input type="date" class="form-input" name="stmt_from" value="${esc(book.stmtFrom || '')}"></label><label class="g-field"><span>To</span><input type="date" class="form-input" name="stmt_to" value="${esc(book.stmtTo || '')}"></label></div>`;
  if (book.statementLoading) return salesPanel('Customer statement', clientPicker + dateFilter + '<div class="loading" role="status">Loading customer statement…</div>');
  if (book.statementError) return salesPanel('Customer statement', clientPicker + dateFilter + `<p role="alert">${esc(book.statementError)}</p>`);
  if (!statement) return salesPanel('Customer statement', clientPicker) + salesReceivedList(book);
  const inRange = d => (!book.stmtFrom || String(d || '') >= book.stmtFrom) && (!book.stmtTo || String(d || '') <= book.stmtTo);
  const filteredInvoices = statement.invoices.filter(row => inRange(row.invoice_date));
  const filteredAdvances = statement.advances.filter(row => inRange(row.receipt_date));
  const canApplyCredit = statement.invoices.some(row => !row.reversed && row.owed_paise > 0);
  const unused = row => Number(row.remaining_paise ?? row.total_paise);
  // A credit note not tied to an invoice can be applied to one later or paid back to the client (Zoho's Apply to invoices and Refund).
  const creditNotes = (statement.credit_notes || []).filter(row => inRange(row.note_date)).map(row => `<tr><th scope="row">${esc(row.note_number)}</th>
    <td>${esc(salesDay(row.note_date))}</td><td>${esc(row.reason || '')}</td><td class="num">${esc(salesMoney(row.total_paise))}</td>
    <td class="num">${esc(salesMoney(unused(row)))}</td>
    <td>${[canApplyCredit && unused(row) > 0 ? salesButton('apply-credit', 'Apply to invoice', row.id) : '',
      unused(row) > 0 ? salesButton('refund-credit', 'Refund', row.id) : ''].filter(Boolean).join(' ')}</td></tr>`);
  const refundSource = row => row.source_kind === 'advance'
    ? `Retainer ${(statement.advances.find(a => a.id === row.source_id) || {}).reference || ''}`
    : `Credit note ${((statement.credit_notes || []).find(c => c.id === row.source_id) || {}).note_number || ''}`;
  const refunds = (statement.refunds || []).filter(row => inRange(row.refund_date)).map(row => `<tr><th scope="row">${esc(row.reference)}</th>
    <td>${esc(salesDay(row.refund_date))}</td><td>${esc(refundSource(row).trim())}</td><td class="num">${esc(salesMoney(row.amount_paise))}</td>
    <td>${salesButton('undo-refund', 'Undo', row.id)}</td></tr>`);
  // A reversed invoice stays on the list, marked, so it is not mistaken for one the client paid.
  const invoices = filteredInvoices.map(row => `<tr><th scope="row">${esc(row.invoice_number)}${row.reversed ? ' ' + pill('Reversed', 'gray') : ''}</th>
    <td>${esc(salesDay(row.invoice_date))}</td><td>${esc(salesDay(row.due_date))}</td><td class="num">${esc(salesMoney(row.total_paise))}</td>
    <td class="num">${row.reversed ? 'Not owed' : esc(salesMoney(row.owed_paise))}</td></tr>`);
  const payments = (statement.payments || []).filter(row => inRange(row.receipt_date)).map(row => `<tr><th scope="row">${esc(row.reference)}${row.note ? `<div class="muted">${esc(row.note)}</div>` : ''}${row.attachments?.length ? approvalFiles(row) : ''}</th>
    <td>${esc(salesDay(row.receipt_date))}</td><td>${esc(row.invoice_number)}</td><td class="num">${esc(salesMoney(row.amount_paise))}</td>
    <td class="num">${row.tds_paise ? esc(salesMoney(row.tds_paise)) : '-'}</td>
    <td><a class="btn btn-secondary btn-sm" href="/api/sales/receipts/${Number(row.id)}/pdf" target="_blank" rel="noopener">Receipt PDF</a></td></tr>`);
  const canApply = statement.invoices.some(row => row.owed_paise > 0);
  const advances = filteredAdvances.map(row => `<tr><th scope="row">${esc(row.reference)}</th><td>${esc(salesDay(row.receipt_date))}</td>
    <td class="num">${esc(salesMoney(row.remaining_paise))}</td>
    <td>${[canApply && row.remaining_paise > 0 ? salesButton('apply', 'Apply retainer', row.id) : '',
      row.remaining_paise > 0 ? salesButton('refund-retainer', 'Refund', row.id) : '',
      // A retainer with nothing applied yet can be undone; one already applied is undone from the invoice first.
      row.remaining_paise === row.amount_paise ? salesButton('undo-retainer', 'Undo', row.id) : ''].filter(Boolean).join(' ')}</td></tr>`);
  const hasActivity = statement.invoices.length > 0 || statement.advances.length > 0 || (statement.credit_notes || []).length > 0;
  const pdfLink = hasActivity ? `<a class="btn btn-secondary btn-sm" href="${esc(salesStatementUrl(book, statement.client.id).replace('/statement?', '/statement.pdf?'))}" target="_blank" rel="noopener">Statement PDF</a>` : '';
  return salesPanel('Customer statement', `<div class="money-inline-filter">${clientPicker}${pdfLink}</div>` + dateFilter + salesTiles([
    ['Open receivable', statement.receivable_paise],
    ...(statement.unapplied_credit_paise ? [['Credit notes not on an invoice', statement.unapplied_credit_paise], ['Balance after credit notes', statement.balance_due_paise]] : []),
    ['Unallocated retainers', statement.unallocated_advance_paise],
  ]) + salesAccountHtml(book, statement.account) + '<h3 class="w-sub">Invoices</h3>' + salesTable(['Invoice', 'Date', 'Due date', 'Total', 'Still owed'], invoices, 'No invoices in this date range.')
    + '<h3 class="w-sub">Payments received</h3>' + salesTable(['Reference', 'Date', 'Invoice', 'Amount', 'TDS', ''], payments, 'No payments in this date range.')
    + (creditNotes.length ? '<h3 class="w-sub">Credit notes not tied to an invoice</h3>' + salesTable(['Credit note', 'Date', 'Reason', 'Amount', 'Available', 'Actions'], creditNotes, '') : '')
    + (refunds.length ? '<h3 class="w-sub">Refunds to the client</h3>' + salesTable(['Reference', 'Date', 'Refunded from', 'Amount', 'Actions'], refunds, '') : '')
    + '<h3 class="w-sub">Retainers</h3>' + salesTable(['Reference', 'Date', 'Available', 'Actions'], advances, 'No retainers in this date range.'));
}

// Zoho's Payments Received: every client payment and retainer for the company, newest first, with search.
function salesReceivedList(book) {
  const data = book.received;
  if (!data) return '';
  const rows = data.payments.map(row => {
    const what = row.kind === 'retainer' ? 'Retainer' : `Invoice ${row.invoice_number}`;
    const tds = row.tds_paise ? ` <span class="muted">+ TDS ${esc(salesMoney(row.tds_paise))}</span>` : '';
    const pdf = row.kind === 'payment'
      ? `<a class="btn btn-secondary" href="/api/sales/receipts/${Number(row.id)}/pdf" target="_blank" rel="noopener">Receipt PDF</a>` : '';
    const find = [row.client_name, row.reference, what, row.date].join(' ').toLowerCase();
    return `<tr data-sales-received-row data-find="${esc(find)}"><td>${esc(salesDay(row.date))}</td>
      <th scope="row"><button type="button" class="link-btn" data-sales-action="statement-for" data-id="${Number(row.client_id)}">${esc(row.client_name)}</button></th>
      <td>${esc(what)}${row.reversed ? ' ' + pill('Reversed', 'gray') : ''}</td><td>${esc(row.reference)}</td>
      <td class="num">${esc(salesMoney(row.amount_paise))}${tds}</td><td>${pdf}</td></tr>`;
  });
  const more = data.total > data.payments.length ? `<p class="muted">Showing the newest ${data.payments.length} of ${data.total}.</p>` : '';
  const search = rows.length ? `<input class="form-input money-search-input" type="search" name="sales_received_search" placeholder="Search by client, reference or invoice…" aria-label="Search payments received">` : '';
  return salesPanel('Payments received', `<p class="muted">Received so far: ${esc(salesMoney(data.received_paise))}${data.tds_paise ? `, plus ${esc(salesMoney(data.tds_paise))} TDS held by clients` : ''}. Pick a client to see their statement.</p>` +
    search + salesTable(['Date', 'Client', 'For', 'Reference', 'Amount', 'PDF'], rows, 'No client payments or retainers yet.') + more +
    '<p class="muted" data-sales-received-none hidden>No payments match your search.</p>');
}

function salesView(view) {
  const title = SALES_VIEWS[view];
  if (!hasFinance()) return head(title, 'This screen is for the owner, Managers, and Accounts.');
  const book = salesBook();
  if (!book.loaded && !book.request) salesLoad(book, view);
  const titleHtml = head(title, '');
  if (book.error) return titleHtml + salesPanel('Could not load', `<p role="alert">${esc(book.error)}</p>` + salesButton('retry', 'Try again'));
  if (!book.loaded) return titleHtml + '<div class="loading" role="status">Loading…</div>';
  if (!book.companyId) return titleHtml + salesPanel('No company set up', '<p>Set up your company in Books before you can create an invoice.</p>' +
    '<button type="button" class="btn btn-primary" data-sales-action="company-setup">Set up company</button>');
  const companyPicker = `<div class="money-inline-filter">${salesSelect('sales_company', 'Company', salesOptions(book.options.companies, book.companyId))}</div>`;
  const content = view === 'sales' ? salesRegister(book) :
    `<div class="money-action-bar">${book.form?.type === 'receipt' ? '' : salesButton('receipt', '+ Record client payment', null, true)}
      ${salesButton('advance', '+ Record client retainer')}</div>${salesStatement(book)}`;
  return titleHtml + `<div class="sales-screen" data-sales-screen>${companyPicker}${book.form ? salesForm(book) : ''}${content}</div>`;
}

function salesGstSelect(bps) {   // the GST slabs as a drop-down (like Zoho's tax picker); an older odd rate stays selectable
  const slabs = gstRatesBps().map(b => b / 100), current = Number(bps) / 100;   // the server's one GST list
  const rates = slabs.includes(current) ? slabs : [...slabs, current].sort((x, y) => x - y);
  return `<label class="field"><span>GST (%)</span><select class="form-input" name="gst" required>${rates.map(r => `<option value="${r}"${r === current ? ' selected' : ''}>${r}%</option>`).join('')}</select></label>`;
}

function salesDefaultLineIncome(line, company) {
  if (!company) return '';
  if (line.income_account_id) return line.income_account_id;
  const sac = String(line.sac_hsn || '').trim();
  const a = company.accounts || {};
  if (sac.startsWith('9954') && a.turnkey_income) return a.turnkey_income;
  if (sac === '998391' && a.design_income) return a.design_income;
  return a.income || company.income_accounts?.[0]?.id || '';
}

// A saved quote line keeps its discount and the rate before it (v102), so reopening shows both as they were typed.
// Lines saved before that, and lines being typed, show what they hold.
function salesLineRate(line) {
  return line.discount_bps && line.list_rate_paise ? Number(line.list_rate_paise) : Number(line.rate_paise || 0);
}

/* The unit a rate is for ("Wall panelling, per sq ft"). It is kept in the item's words, so it is on every quote and invoice PDF too. */
const SALES_UNITS = ['sq ft', 'sq m', 'running ft', 'running m', 'nos', 'set', 'kg', 'cu ft', 'day', 'hour', 'month', 'lump sum'];
function salesUnitOf(description) {
  const m = /^(.*), per (sq ft|sq m|running ft|running m|nos|set|kg|cu ft|day|hour|month|lump sum)( \([^()]*\))?$/.exec(String(description || ''));
  return m ? [m[1] + (m[3] || ''), m[2]] : [String(description || ''), ''];
}
const salesWithUnit = (words, unit) => unit && words ? `${words.slice(0, 250 - unit.length - 6)}, per ${unit}` : words;

function salesLineDiscount(line) {
  if (line.discount_pct !== undefined && line.discount_pct !== null && line.discount_pct !== '') return line.discount_pct;
  return line.discount_bps && line.list_rate_paise ? String(Number(line.discount_bps) / 100) : '';
}

const SALES_STAGES = [10, 20, 25, 30, 40, 50];
const salesLineValue = line => line.taxable_paise ?? Math.round(Math.round(Number(line.quantity) * 1000) * Number(line.rate_paise) / 1000);

/* The lines of one stage invoice: a share of every quote line, or everything still left to bill. */
function salesStageLines(quote, stage) {
  if (stage === 'rest' && !quote.billed_paise) return quote.lines;   // the whole quote, exactly as quoted
  const left = quote.left_paise ?? quote.subtotal_paise;
  const sum = String(stage).startsWith('sum:') ? Number(String(stage).slice(4)) : 0;      // a typed amount before GST, in paise
  const share = stage === 'rest' ? left / quote.subtotal_paise : sum ? sum / quote.subtotal_paise : Number(stage) / 100;
  const label = stage === 'rest' ? 'balance' : sum ? 'part bill' : `${Number(stage)}% stage`;
  const lines = quote.lines.map(line => ({description: `${salesUnitOf(line.description)[0].slice(0, 230)} (${label})`, sac_hsn: line.sac_hsn || line.billed_sac_hsn || '', quantity: 1,
    rate_paise: Math.round(salesLineValue(line) * share), tax_rate_bps: line.tax_rate_bps}));
  if (stage === 'rest' || sum) lines[lines.length - 1].rate_paise += (sum || left) - lines.reduce((total, line) => total + line.rate_paise, 0);   // no paisa left behind
  return lines.filter(line => line.rate_paise > 0);
}

function salesStageChoices(quote, chosen) {
  const left = quote.left_paise ?? quote.subtotal_paise;
  return salesOption('rest', quote.billed_paise ? `Everything left (${salesMoney(left)} before GST)` : 'The whole quote', chosen) +
    SALES_STAGES.filter(pct => quote.subtotal_paise * pct / 100 < left).map(pct => salesOption(String(pct), `${pct}% of the quote`, chosen)).join('') +
    (chosen !== 'rest' && !SALES_STAGES.includes(Number(chosen)) ? salesOption(chosen, String(chosen).startsWith('sum:') ? `${salesMoney(Number(chosen.slice(4)))} before GST` : `${Number(chosen)}% of the quote`, chosen) : '') +
    salesOption('other', 'Another percentage or amount…', chosen);
}

/* "15%" or "15" is a share of the quote; a figure of 100 or more, or one with ₹ or a comma, is rupees before GST. */
function salesTypedStage(text, quote) {
  const typed = String(text || '').trim(), left = quote.left_paise ?? quote.subtotal_paise;
  const number = Number(typed.replace(/[₹%,\s]/g, ''));
  if (!typed || !Number.isFinite(number) || number <= 0) throw new Error('Type a percentage such as 15%, or an amount such as 50000.');
  const rupees = !typed.includes('%') && (/[₹,]/.test(typed) || number >= 100);
  const paise = Math.round(rupees ? number * 100 : quote.subtotal_paise * number / 100);
  if (paise > left) throw new Error(`Only ${salesMoney(left)} of this quote is left to bill.`);
  if (paise === left) return 'rest';
  return rupees ? 'sum:' + paise : String(number);
}

function salesLine(line = {}, index = 0, company = null, isInvoice = false) {
  const incomeChoices = company?.income_accounts || [];
  const chosenIncome = isInvoice ? salesDefaultLineIncome(line, company) : '';
  const incomeSelect = isInvoice
    ? `<label class="field"><span>Income account</span><select class="form-input" name="line_income_account_id" required>${salesOption('', 'Choose income account', chosenIncome) + salesOptions(incomeChoices, chosenIncome)}</select></label>`
    : '';
  return `<fieldset class="sales-line section-gap" data-sales-line><legend data-sales-item-legend>Item ${index + 1}</legend><div class="form-grid">
    ${salesInput('description', 'Description', salesUnitOf(line.description)[0], 'text', ' required maxlength="250"')}
    <label class="field"><span>SAC or HSN</span><input class="form-input" name="sac_hsn" list="sales-sac" maxlength="20" placeholder="Choose or type SAC/HSN" value="${esc(line.sac_hsn || '')}"></label>
    ${incomeSelect}
    ${salesInput('quantity', 'Quantity', line.quantity ?? 1, 'number', ' required min="0.001" step="0.001"')}
    ${salesSelect('unit', 'Unit (optional)', salesOption('', 'No unit', salesUnitOf(line.description)[1]) + SALES_UNITS.map(u => salesOption(u, u, salesUnitOf(line.description)[1])).join(''), false)}
    ${salesAmount('rate', 'Rate (₹)', line.rate_input ?? (salesLineRate(line) ? (salesLineRate(line) / 100).toFixed(2) : ''))}
    ${salesInput('discount_pct', 'Discount (%)', salesLineDiscount(line), 'number', ' min="0" max="99.99" step="0.01" placeholder="0"')}
    ${salesGstSelect(line.tax_rate_bps ?? (typeof defaultGstRateBps === 'function' ? defaultGstRateBps() : 1800))}
    </div><div class="row-actions">${salesButton('remove-line', 'Remove item')} <span class="muted" data-sales-line-total></span></div></fieldset>`;
}

function salesRenumberLines(form) {
  const rows = form.querySelectorAll('[data-sales-line]');
  rows.forEach((row, i) => {
    const leg = row.querySelector('[data-sales-item-legend]');
    if (leg) leg.textContent = `Item ${i + 1}`;
    const rem = row.querySelector('[data-sales-action="remove-line"]');
    if (rem) rem.disabled = rows.length <= 1;
  });
}

const SALES_FORM_TITLES = {
  quote: 'New quote', revise: 'Revise quote', accept: 'Mark quote accepted', decline: 'Client declined this quote', invoice: 'New tax invoice',
  credit: 'Credit note', receipt: 'Record client payment', advance: 'Record client retainer', apply: 'Apply retainer',
  'undo-retainer': 'Undo client retainer', 'refund-retainer': 'Refund retainer to client',
  'refund-credit': 'Refund credit note to client', 'apply-credit': 'Apply credit note to an invoice', 'undo-refund': 'Undo client refund',
};
const SALES_SENT = 'sent for approval. It is not saved yet. Find it in Inbox → Waiting.';
const SALES_MESSAGES = {
  quote: 'Quote', revise: 'Quote revision', accept: 'Quote acceptance', decline: 'Declined quote', invoice: 'Invoice',
  credit: 'Credit note', receipt: 'Payment', advance: 'Retainer', apply: 'Retainer allocation', 'undo-retainer': 'Retainer undo',
  'refund-retainer': 'Refund', 'refund-credit': 'Refund', 'apply-credit': 'Credit note application', 'undo-refund': 'Refund undo',
};

// A credit can optionally link to an invoice for its own client and company.
function salesCreditInvoiceOptions(rows, company, client, selected) {
  const eligible = client ? (rows || []).filter(inv => !inv.reversed &&
    Number(inv.entity_id) === Number(company) && Number(inv.client_id) === Number(client)) : [];
  const keep = eligible.some(inv => String(inv.id) === String(selected)) ? selected : '';
  return salesOption('', 'Not linked to a specific invoice', keep) +
    eligible.map(inv => salesOption(inv.id, `${inv.invoice_number} · ${inv.client_name} · ${salesMoney(inv.total_paise)}`, keep)).join('');
}

function salesRememberClientCredit(form, book) {
  if (form?.dataset.salesForm !== 'credit' || !book.form || book.form.vendor) return;
  const saved = book.form.saved ||= {};
  for (const name of ['project_id', 'number', 'date', 'amount', 'tax', 'reason', 'credit_item',
    'tax_account_id', 'sgst_account_id', 'income_account_id']) {
    saved[name] = form.elements[name]?.value ?? '';
  }
  const party = form.elements.party_id;
  saved.party_id = party.disabled ? (party.dataset.manualClient || '') : party.value;
  if (!form.elements.invoice_id.disabled) saved.invoice_id = form.elements.invoice_id.value;
}

function salesCreditInvoice(form, book) {
  const id = Number(form.elements.invoice_id?.value) || 0;
  return [...(book.form.creditInvoiceRows?.rows || []), ...(book.invoices || [])].find(row => row.id === id) || null;
}

// Against an invoice, the credit note takes its project, and its GST is the invoice's own rate on the amount.
function salesCreditFromInvoice(form, book) {
  const invoice = salesCreditInvoice(form, book);
  if (invoice?.project_id && form.elements.project_id.value !== String(invoice.project_id)) {
    form.elements.project_id.value = String(invoice.project_id);
    syncSalesProject(form, book);
  }
  salesCreditItems(form, book);
  salesCreditTax(form, book);
}

function salesCreditItem(form, invoice) {
  const at = form.elements.credit_item?.value;
  return at ? (invoice?.lines || [])[Number(at) - 1] : undefined;
}

// Shown only against an invoice with items at different GST rates.
function salesCreditItems(form, book) {
  const box = form.querySelector('[data-credit-item]'), select = form.elements.credit_item;
  if (!box || !select) return;
  const lines = salesCreditInvoice(form, book)?.lines || [];
  const mixed = new Set(lines.map(line => Number(line.tax_rate_bps))).size > 1;
  const was = select.value || book.form.saved?.credit_item || '';
  box.hidden = !mixed;
  select.required = mixed;
  select.innerHTML = salesOption('', 'Choose the item', was) + (mixed ? lines.map((line, i) =>
    salesOption(i + 1, `${line.description} (GST ${Number(line.tax_rate_bps) / 100}%)`, was)).join('') : '');
}

function salesCreditTax(form, book) {
  const invoice = book.form?.vendor ? null : salesCreditInvoice(form, book), box = form.elements.tax;
  const amount = rupeesToPaise(form.elements.amount?.value);
  if (!invoice || !box || !(amount > 0) || (box.value.trim() && box.value !== box.dataset.worked)) return;
  const rates = [...new Set((invoice.lines || []).map(line => Number(line.tax_rate_bps)))];
  // Items at different rates: the GST is the rate of the item that comes back, so the person says which one it is.
  const rate = rates.length === 1 ? rates[0] : salesCreditItem(form, invoice)?.tax_rate_bps;
  if (rate === undefined) { box.value = box.dataset.worked = ''; return; }
  box.value = box.dataset.worked = (Number(salesLineTax(BigInt(amount), Number(rate), invoice.supply_type)) / 100).toFixed(2);
}

async function salesSyncCreditInvoices(form, book) {
  if (form?.dataset.salesForm !== 'credit' || !book.form || book.form.vendor) return;
  const draft = book.form, picker = form.elements.invoice_id;
  const status = form.querySelector('[data-credit-invoice-status]');
  const submit = form.querySelector('[type="submit"]');
  const client = form.elements.party_id.value;
  const company = salesFormCompany(book, form).id;
  const scope = `${company}:${client}`;
  const scopeChanged = draft.creditInvoiceScope !== undefined && draft.creditInvoiceScope !== scope;
  const selected = scopeChanged ? '' : picker.value || draft.saved?.invoice_id || '';
  draft.creditInvoiceScope = scope;
  if (scopeChanged) (draft.saved ||= {}).invoice_id = '';
  const request = draft.creditInvoiceRequest = {};
  const current = () => salesCurrent(book, 'sales') && book.loaded && book.options && book.form === draft && form.isConnected &&
    draft.creditInvoiceRequest === request && form.elements.party_id.value === client &&
    salesFormCompany(book, form).id === company;
  const apply = rows => {
    if (!current()) return;
    picker.innerHTML = salesCreditInvoiceOptions(rows, company, client, selected);
    picker.disabled = false;
    status.hidden = true;
    salesCreditItems(form, book);
    if (submit.dataset.creditInvoicesLoading) {
      delete submit.dataset.creditInvoicesLoading;
      submit.disabled = false;
    }
    salesRememberClientCredit(form, book);
  };
  if (!client || company === book.companyId) {
    apply(book.invoices);
    return;
  }
  const cached = draft.creditInvoiceRows;
  if (cached?.company === company) {
    apply(cached.rows);
    return;
  }
  picker.innerHTML = salesCreditInvoiceOptions([], company, client, '');
  picker.disabled = true;
  if (!submit.disabled) {
    submit.dataset.creditInvoicesLoading = '1';
    submit.disabled = true;
  }
  status.hidden = false;
  status.textContent = 'Loading invoices for the project company…';
  try {
    const result = await api('/api/sales/invoices?entity_id=' + company);
    if (!current()) return;
    draft.creditInvoiceRows = {company, rows: result.invoices};
    apply(result.invoices);
  } catch (_) {
    if (!current()) return;
    status.textContent = 'Could not load invoices for this company. ';
    status.insertAdjacentHTML('beforeend', salesButton('retry-credit-invoices', 'Try again'));
  }
}

// The project the app is open on, when this company can bill it.
function salesScopeProject(options, company) {
  const id = Number(state.scope?.project_id) || 0;
  return (options.projects || []).find(row => row.id === id && (!row.company_id || row.company_id === company.id)) || null;
}

function salesForm(book) {
  const {type, id, key} = book.form;
  salesCompact = SALES_COMPACT.includes(type);
  const {options, statement} = book;
  const company = salesCompany(book);
  const quote = book.quotes?.find(row => row.id === id);
  const cloneQuote = book.form.cloneQuoteId ? book.quotes?.find(row => row.id === book.form.cloneQuoteId) : null;
  const copy = book.form.kept ||   // what was typed before an approval reloaded the screen
    (book.form.copyId ? book.invoices?.find(row => row.id === book.form.copyId) : null);   // "Copy as new": client, project and items start from that invoice
  const nextNums = book.summary?.next_numbers || {};
  const today = options.today;
  const client = (selected = book.clientId, locked = false) => salesSelect('client_id', 'Client',
    salesOption('', 'Choose a client', selected) + salesOptions(options.clients, selected), true, locked);
  const project = (selected, locked = false) => salesSelect('project_id', 'Project',
    salesOption('', 'No project', selected) + salesOptions(options.projects.filter(row => row.company_id), selected) + bkWaitingProjects(options.projects), false, locked);
  const deposit = (selected = company.accounts?.deposit ?? null) => salesSelect('deposit_account_id', 'Received into',   // starts in the only bank account
    salesOption('', 'Choose a bank or cash account', selected) + salesOptions(company.deposit_accounts, selected));
  const invoicePicker = (rows, selected = null) => salesSelect('invoice_id', 'Unpaid invoice', salesOption('', 'Choose an invoice', selected) +
    rows.filter(row => row.owed_paise > 0).map(row =>
      salesOption(row.id, `${row.invoice_number} · ${salesMoney(row.owed_paise)} due`, selected)).join(''));
  let fields;
  let items = '';
  if (['quote', 'revise', 'invoice'].includes(type)) {
    const invoice = type === 'invoice';
    const linked = invoice && Boolean(quote);
    // A revision is a new version of the same quote: its client and project stay as they are, and it starts on its date.
    const revising = type === 'revise' && Boolean(quote);
    const locked = linked || revising;
    // A new document starts on the project that is open, with that project's client.
    const scoped = !quote && !cloneQuote && !copy ? salesScopeProject(options, company) : null;
    const chosenClientId = quote?.client_id ?? cloneQuote?.client_id ?? copy?.client_id ?? scoped?.client_id ?? book.clientId;
    const chosenClient = options.clients.find(c => Number(c.id) === Number(chosenClientId));
    const clientTerms = salesClientTerms(chosenClient);
    const terms = book.form.kept?.payment_terms_days ?? clientTerms;
    const defaultDue = invoice ? (salesAddDays(today, clientTerms) || today) : (quote?.valid_until || salesAddDays(today, 30) || today);
    const termsSelect = invoice ? salesSelect('payment_terms_days', 'Payment terms',
      salesTermsChoices(clientTerms).map(([d, l]) => salesOption(d, l, terms)).join(''), false) : '';
    const copyStateMatch = String(copy?.place_of_supply || '').match(/\((\d{2})\)/);
    const initialSiteState = (copyStateMatch && SALES_STATES[copyStateMatch[1]] ? copyStateMatch[1] : null)
      || (chosenClient?.state_code && SALES_STATES[chosenClient.state_code] ? chosenClient.state_code : null)
      || company.state_code;
    const defaultNumber = book.form.kept?.number ?? (invoice ? (nextNums.invoice || '') : (type === 'revise' ? quote?.quote_number : (nextNums.quote || '')));
    fields = client(chosenClientId, locked) + project(quote?.project_id ?? cloneQuote?.project_id ?? copy?.project_id ?? scoped?.id, locked) +
      salesInput('number', invoice ? 'Invoice number' : 'Quote number', defaultNumber, 'text',
        ' required maxlength="80"' + (type === 'revise' ? ' readonly' : '')) +
      // An invoice from a quote can't predate its acceptance, or its quote date when it is still open.
      salesInput('date', invoice ? 'Invoice date' : 'Quote date', book.form.kept?.date ?? (revising ? (quote.quote_date || today) : today), 'date',
        ' required' + (linked ? ` min="${esc(quote.accepted_date || quote.quote_date || '')}"` : '')) +
      termsSelect +
      salesInput('until', invoice ? 'Due date' : 'Valid until', book.form.kept?.until ?? defaultDue, 'date', invoice ? ' required' : ' required data-no-today') +
      (invoice ? salesInput('retention_pct', 'Retention held back (%, optional)', book.form.kept?.retention_pct ?? '', 'number', ' min="0.01" max="50" step="0.01"') +
        salesInput('retention_date', 'Retention due on (if any is held)', book.form.kept?.retention_date ?? '', 'date', '') : '');
    if (invoice) {
      // With no state known (no client state, no company state), the person chooses: a wrong state charges the wrong GST.
      const stateOptions = salesOption('', 'Choose a state', initialSiteState || '') +
        Object.entries(SALES_STATES).sort((a, b) => a[1].localeCompare(b[1]))
          .map(([code, name]) => salesOption(code, `${name} (${code})`, initialSiteState)).join('');
      fields += salesSelect('site_state', 'Site state', stateOptions);
      if (!company.state_code) fields += '<p class="muted" data-sales-state-missing>Set your company\u2019s GST state first, so the right GST is charged. <button type="button" class="btn btn-secondary btn-sm" data-view="taxtools" data-state-link>Set the GST state</button></p>';
    }
    fields += `<label class="field"><span>Notes &amp; Terms (optional)</span><textarea class="form-input" name="note" rows="2" maxlength="400">${esc(book.form.kept?.note ?? quote?.note ?? cloneQuote?.note ?? copy?.note ?? '')}</textarea></label>`;
    const clientHintText = chosenClient
      ? (chosenClient.state_code && SALES_STATES[chosenClient.state_code] ? `Client state: ${SALES_STATES[chosenClient.state_code]} (${chosenClient.state_code})` : 'Client has no GST state code on file.')
      : '';
    fields += `<p class="muted" data-sales-client-hint${clientHintText ? '' : ' hidden'}>${esc(clientHintText)}</p>`;
    if (linked && !quote.accepted) fields += `<p class="muted" data-sales-accept-note>Approving this invoice also marks quote ${esc(quote.quote_number)} accepted on the invoice date.</p>`;
    if (linked) fields += salesSelect('stage', 'How much to bill now', salesStageChoices(quote, book.form.stage || 'rest'), false) +
      `<p class="muted">Quote value before GST ${esc(salesMoney(quote.subtotal_paise))}${quote.billed_paise ? `, already billed ${esc(salesMoney(quote.billed_paise))}` : ''}.</p>`;
    items = (invoice ? '<div data-sales-billable></div><div data-sales-time></div>' : '') + `<datalist id="sales-sac"><option value="998391">Interior design</option><option value="9954">Turnkey works</option></datalist>
      <div data-sales-lines>${(book.form.kept?.lines || (linked ? salesStageLines(quote, book.form.stage || 'rest') : quote?.lines) || cloneQuote?.lines || copy?.lines || [{}]).map((ln, idx) => salesLine(ln, idx, company, invoice)).join('')}</div>
      ${salesButton('add-line', 'Add item')}`;
  } else if (type === 'accept') {
    fields = `<p>Accept quote <strong>${esc(quote.quote_number)}</strong>, version ${Number(quote.version)}. Approved acceptance locks this quote.</p>` +
      salesInput('date', 'Accepted on', today, 'date', ` required min="${esc(quote.quote_date || '')}" max="${esc(today || '')}"`) + salesInput('note', 'Note (optional)', '', 'text', ' maxlength="300"');
  } else if (type === 'decline') {
    fields = `<p>Quote <strong>${esc(quote.quote_number)}</strong> leaves the open quotes. To quote again later, revise it.</p>` +
      salesInput('date', 'Declined on', today, 'date', ` required min="${esc(quote.quote_date || '')}" max="${esc(today || '')}"`) + salesInput('reason', 'Why the client declined', '', 'text', ' required minlength="3" maxlength="300"');
  } else if (type === 'receipt') {
    const unpaidRows = (statement?.invoices || []).filter(row => row.owed_paise > 0);
    // Opened from an invoice's Record payment button: that invoice is chosen and its balance filled in, as in Zoho.
    const chosen = unpaidRows.find(row => row.id === book.form.invoiceId);
    // Opened from a bank deposit on the bank feed: its amount, date, reference and bank are filled in.
    const pre = book.form.prefill || {};
    fields = client() + `<div data-sales-invoice-picker>${book.clientId ? (unpaidRows.length ? invoicePicker(unpaidRows, chosen?.id ?? null) : `<p>No unpaid invoices for this client. If they paid in advance, record it as a retainer.</p>${salesButton('advance', 'Record an advance')}`) : '<p class="muted">Choose a client to see unpaid invoices.</p>'}</div>${book.clientId && !unpaidRows.length ? '' : `<p class="muted">Paid before any invoice? ${salesButton('advance', 'Record an advance')}</p>`}` +
      salesAmount('amount', 'Received from client (₹)', chosen ? salesDueNow(chosen) : (pre.amount || '')) + salesAmount('tds', 'TDS deducted by client (₹, optional)', '', false) +
      deposit(pre.depositAccountId ?? company.accounts?.deposit ?? null) + salesInput('date', 'Payment date', pre.date || today, 'date', ` required max="${esc(today || '')}"`) +
      salesInput('reference', 'Payment reference (UTR or cheque no.)', pre.reference || '', 'text', ' required maxlength="120"') +
      salesInput('note', 'Note (optional)', '', 'text', ' maxlength="500"') + salesFilesField();
  } else if (type === 'advance') {
    fields = client() + project() + deposit() + salesAmount('amount', 'Amount received (₹)') +
      salesInput('date', 'Payment date', today, 'date', ` required max="${esc(today || '')}"`) + salesInput('reference', 'Payment reference', '', 'text', ' required maxlength="120"');
  } else if (type === 'apply') {
    const advance = statement.advances.find(row => row.id === id);
    fields = `<p>Available to apply <strong>${esc(salesMoney(advance.remaining_paise))}</strong></p>` +
      invoicePicker(statement.invoices.filter(row => !row.reversed && row.owed_paise > 0)) + salesAmount('amount', 'Amount to apply (₹)') + salesInput('date', 'Apply on', today, 'date', ` required max="${esc(today || '')}"`);
  } else if (type === 'refund-retainer' || type === 'refund-credit') {
    // Money paid back to the client out of an unused retainer or an unused credit note (Zoho's Refund).
    const fromRetainer = type === 'refund-retainer';
    const source = fromRetainer ? statement.advances.find(row => row.id === id) : (statement.credit_notes || []).find(row => row.id === id);
    const left = Number(source.remaining_paise ?? source.total_paise);
    const floor = (fromRetainer ? source.receipt_date : source.note_date) || '';
    fields = `<p>${fromRetainer ? 'Retainer' : 'Credit note'} <strong>${esc(fromRetainer ? source.reference : source.note_number)}</strong> has ` +
      `<strong>${esc(salesMoney(left))}</strong> unused. Once approved, the refund leaves the account you pick.</p>` +
      salesSelect('paid_from_account_id', 'Paid from', salesOption('', 'Choose a bank or cash account', null) + salesOptions(company.deposit_accounts, null)) +
      salesAmount('amount', 'Amount refunded (₹)', (Number(left) / 100).toFixed(2)) +
      salesInput('date', 'Refund date', today, 'date', ` required min="${esc(floor)}" max="${esc(today)}"`) +
      salesInput('reference', 'Payment reference', '', 'text', ' required maxlength="120"');
  } else if (type === 'apply-credit') {
    const note = (statement.credit_notes || []).find(row => row.id === id);
    fields = `<p>Credit note <strong>${esc(note.note_number)}</strong> has <strong>${esc(salesMoney(note.remaining_paise))}</strong> unused. ` +
      'Applying it lowers what the client owes on the invoice; the client\'s total balance does not change.</p>' +
      // Only unpaid invoices in the note's own receivable account: applying posts no ledger entry.
      invoicePicker(statement.invoices.filter(row => !row.reversed && row.owed_paise > 0 &&
        (note.ar_account_id == null || row.ar_account_id === note.ar_account_id))) + salesAmount('amount', 'Amount to apply (₹)') +
      salesInput('date', 'Apply on', today, 'date', ` required min="${esc(note.note_date || '')}" max="${esc(today || '')}"`);
  } else if (type === 'undo-refund') {
    const refund = (statement.refunds || []).find(row => row.id === id);
    fields = `<p>Undo refund <strong>${esc(refund.reference)}</strong> of ${esc(salesMoney(refund.amount_paise))} paid on ${esc(salesDay(refund.refund_date))}. ` +
      'Once approved, the money is back on the client\'s unused retainer or credit note. Nothing is deleted; a reversing entry is added.</p>' +
      salesInput('reason', 'Reason', '', 'text', ' required minlength="5" maxlength="300"');
  } else if (type === 'undo-retainer') {
    const advance = statement.advances.find(row => row.id === id);
    fields = `<p>Undo retainer <strong>${esc(advance.reference)}</strong> of ${esc(salesMoney(advance.amount_paise))} received on ${esc(salesDay(advance.receipt_date))}. ` +
      'Once approved, it comes off the bank and off the client\'s unused retainers. Nothing is deleted; a reversing entry is added.</p>' +
      salesInput('reason', 'Reason', '', 'text', ' required minlength="5" maxlength="300"');
  } else {
    const vendor = book.form.vendor;
    const saved = book.form.saved || {};
    const parties = vendor ? options.vendors : options.clients;
    const selectedParty = Number(saved.party_id) || null;
    const supplierUnavailable = vendor && selectedParty !== null && !parties.some(row => Number(row.id) === selectedParty);
    const partyId = supplierUnavailable ? '' : selectedParty ?? '';
    const chooseParty = supplierUnavailable ? 'Selected supplier is unavailable. Choose a supplier.' : 'Choose a contact';
    const creditProject = vendor ? null : salesProject(book, saved.project_id);
    const creditCompany = options.companies.find(row => row.id === creditProject?.company_id) || company;
    const creditClient = creditProject?.client_id || partyId;
    const taxAccounts = vendor ? company.input_tax_accounts : creditCompany.output_tax_accounts;
    const creditInvoices = creditCompany.id === book.companyId ? book.invoices :
      (book.form.creditInvoiceRows?.company === creditCompany.id ? book.form.creditInvoiceRows.rows : []);
    const againstInvoice = vendor ? '' : salesSelect('invoice_id', 'Against invoice (optional)',
      salesCreditInvoiceOptions(creditInvoices, creditCompany.id, creditClient, saved.invoice_id || ''), false) +
      '<p class="muted" role="status" data-credit-invoice-status hidden></p>' +
      `<div data-credit-item hidden>${salesSelect('credit_item', 'Which item is it for? (its GST rate is used)', salesOption('', 'Choose the item', ''), false)}</div>`;
    fields = salesSelect('credit_kind', 'Credit for', salesOption('client', 'Client', vendor ? 'vendor' : 'client') +
      salesOption('vendor', 'Supplier', vendor ? 'vendor' : 'client')) +
      salesSelect('party_id', vendor ? 'Supplier' : 'Client', salesOption('', chooseParty, partyId) + salesOptions(parties, partyId)) +
      againstInvoice +
      project(saved.project_id || null) + salesInput('number', 'Credit note number', saved.number ?? nextNums.credit_note ?? '', 'text', ' required maxlength="80"') +
      salesInput('date', 'Credit note date', saved.date ?? today, 'date') + salesAmount('amount', 'Taxable amount (₹)', saved.amount || '') +
      salesAmount('tax', 'GST amount (₹)', saved.tax || '', false) +
      salesSelect('tax_account_id', vendor ? 'GST account, or CGST when split (if GST applies)' :
        'GST account, or CGST when split (if GST applies; against an invoice, leave empty to use its accounts)',
        salesOption('', taxAccounts.length ? 'Choose a GST account' : 'No GST accounts set up for this company', saved.tax_account_id ?? '') + salesOptions(taxAccounts, saved.tax_account_id), false) +
      salesSelect('sgst_account_id', 'SGST account (optional: splits the GST half and half into CGST and SGST)',
        salesOption('', 'No split: all GST to one account', saved.sgst_account_id ?? '') + salesOptions(taxAccounts, saved.sgst_account_id), false) +
      (vendor ? '' : salesSelect('income_account_id', 'Income account',
        salesOption('', creditCompany.income_accounts.length ? 'Choose an income account' : 'No income accounts set up', null) + salesOptions(creditCompany.income_accounts, saved.income_account_id || creditCompany.accounts.income))) +
      salesInput('reason', 'Reason', saved.reason || '', 'text', ' required minlength="3" maxlength="300"');
  }
  const receiptDisabled = type === 'receipt' && !(statement?.invoices || []).some(row => row.owed_paise > 0);
  // A payment form opened from an invoice says what is owed before anything is typed.
  const paying = type === 'receipt' && (statement?.invoices || []).find(row => row.id === book.form.invoiceId && row.owed_paise > 0);
  const summary = paying ? esc(salesPaymentSummary(paying, book.form.prefill?.amount ? null : 0)) : '';
  if (salesCompact) {
    salesCompact = false;
    return `<dialog class="modal fc-dialog" data-sales-dialog aria-labelledby="salesDialogTitle"><form data-sales-form="${type}" data-key="${esc(key)}">
      <div class="modal-head"><h3 id="salesDialogTitle">${esc(SALES_FORM_TITLES[type])}</h3><button type="button" class="icon-btn" data-sales-action="close" data-fc-shut aria-label="Close" title="Close">✕</button></div>
      <div class="fc-fields"><div class="fc"><p class="muted" aria-live="polite" data-sales-project-company hidden></p><div class="fc-chips sales-chips">${fields}</div>
      <div class="money-total-bar" aria-live="polite" data-sales-total>${summary}</div><div class="notice fail" role="alert" data-sales-error hidden></div></div></div>
      <div class="modal-actions"><button type="button" class="btn btn-secondary" data-sales-action="close">Cancel</button><button type="submit" class="btn btn-primary"${receiptDisabled ? ' disabled' : ''}>Send for approval</button></div></form></dialog>`;
  }
  return salesPanel(SALES_FORM_TITLES[type], `<form data-sales-form="${type}" data-key="${esc(key)}">
    ${book.form.back ? `<div class="notice section-gap" role="status">This is what you typed before. ${salesButton('start-over', 'Start again')}</div>` : ''}
    <p class="muted" aria-live="polite" data-sales-project-company hidden></p>
    <div class="form-grid">${fields}</div>${items}<div class="money-total-bar" aria-live="polite" data-sales-total>${summary}</div>
    <div class="notice fail" role="alert" data-sales-error hidden></div>
    <div class="money-form-actions"><button type="submit" class="btn btn-primary"${receiptDisabled ? ' disabled' : ''}>Send for approval</button>
    ${salesButton('close', 'Cancel')}</div></form>`,
    `<button type="button" class="btn btn-secondary btn-sm" data-sales-action="close">Close</button>`, 'money-inline-panel');
}

// A quantity may have up to three decimals (2.5 sqft). It is worked in thousandths, as the server does, so the
// totals here match the approved invoice to the paisa. Returns NaN for anything else.
function salesQtyMilli(raw) {
  const text = String(raw ?? '').trim();
  const match = /^(\d+)(?:\.(\d{1,3}))?$/.exec(text);
  if (!match) return NaN;
  const milli = Number(match[1]) * 1000 + Number((match[2] || '').padEnd(3, '0') || 0);
  return Number.isSafeInteger(milli) && milli > 0 && milli < 1e12 ? milli : NaN;
}

// The server's rule (quantity.line_value): a discount is taken off the whole line, so it never rounds each unit's rate.
function salesLineBase(milli, ratePaise, discountBps = 0, listRatePaise = 0) {
  if (discountBps && listRatePaise) return (BigInt(milli) * BigInt(listRatePaise) * BigInt(10000 - discountBps) + 5000000n) / 10000000n;
  return (BigInt(milli) * BigInt(ratePaise) + 500n) / 1000n;
}

// The server's rule (number_input.gst_amounts): CGST and SGST are each worked out on their own, so they are always equal.
function salesLineTax(base, bps, supplyType = '') {
  return supplyType === 'inter' ? (base * BigInt(bps) + 5000n) / 10000n : 2n * ((base * BigInt(bps) + 10000n) / 20000n);
}

function salesDocumentTotals(lines, supplyType = '') {
  let subtotal = 0n, tax = 0n, cgst = 0n;
  for (const line of lines) {
    const base = salesLineBase(salesQtyMilli(line.quantity), line.rate_paise, line.discount_bps, line.list_rate_paise);
    const lineTax = salesLineTax(base, line.tax_rate_bps, supplyType);
    subtotal += base;
    tax += lineTax;
    cgst += lineTax / 2n;
  }
  const raw = subtotal + tax;
  const total = supplyType ? (raw + 50n) / 100n * 100n : raw;
  if ([raw, total].some(value => value > BigInt(Number.MAX_SAFE_INTEGER))) throw new Error('The total is too large.');
  return {subtotal: Number(subtotal), tax: Number(tax), cgst: Number(cgst), sgst: Number(tax - cgst),
    total: Number(total), rounding: Number(total - raw)};
}

function salesEffectiveRate(ratePaise, discRaw) {
  const discPct = Number(String(discRaw || '').trim() || 0);
  if (!Number.isFinite(discPct) || discPct < 0 || discPct >= 100) return NaN;
  if (!discPct) return ratePaise;
  const discBps = BigInt(Math.round(discPct * 100));
  const net = (BigInt(ratePaise) * (10000n - discBps) + 5000n) / 10000n;
  return Number(net);
}

function salesReadLines(form) {
  return [...form.querySelectorAll('[data-sales-line]')].map((row, index) => {
    const value = name => (row.querySelector(`[name="${name}"]`)?.value ?? '').trim();
    const milli = salesQtyMilli(value('quantity'));
    const quantity = milli / 1000;
    const rawRate = rupeesToPaise(value('rate'));
    if (!Number.isSafeInteger(rawRate) || rawRate < 1)
      throw new Error(`Line ${index + 1}: enter a positive rate with up to two decimal places, such as ₹125.55.`);
    const rate = salesEffectiveRate(rawRate, value('discount_pct'));
    const gst = Math.round(Number(value('gst')) * 100);
    if (!Number.isSafeInteger(milli) || !Number.isSafeInteger(rate) || rate < 1 ||
        !Number.isInteger(gst) || gst < 0 || gst > 2800) throw new Error('Check the quantity (up to three decimals, such as 2.5), rate, discount, and GST on each item.');
    if (salesLineBase(milli, rate) < 1n) throw new Error('A quantity times its rate comes to less than one paisa. Check the quantity and rate.');
    const incomeId = Number(value('line_income_account_id')) || null;
    const line = {description: salesWithUnit(value('description'), value('unit')), sac_hsn: value('sac_hsn'), quantity, rate_paise: rate, tax_rate_bps: gst};
    if (incomeId) line.income_account_id = incomeId;
    // The discount and the rate before it go along, so the line comes to the same paise on the quote and its invoice.
    if (rate !== rawRate) {
      line.discount_bps = Math.round(Number(value('discount_pct')) * 100);
      line.list_rate_paise = rawRate;
    }
    return line;
  });
}

function salesReadAmount(data, name, allowZero = false) {
  const amount = rupeesToPaise(data.get(name));
  if (!Number.isSafeInteger(amount) || amount < (allowZero ? 0 : 1)) {
    throw new Error('Enter a valid amount in rupees.');
  }
  return amount;
}

function salesAvailable(invoice, advance, amount, tds = 0) {
  if (!invoice) throw new Error('Choose an unpaid invoice.');
  const available = Math.min(invoice.owed_paise, advance?.remaining_paise ?? invoice.owed_paise);
  if (amount + tds > available) throw new Error(`This exceeds the ${salesMoney(available)} available to apply.`);
  return invoice.owed_paise - amount - tds;
}

// What is owed now and, once the amounts are known, what will be left.
function salesPaymentSummary(invoice, remaining) {
  const due = `Due now ${salesMoney(invoice.owed_paise)}`;
  return remaining === null ? due : `${due} · Remaining after this payment ${salesMoney(remaining)}`;
}

function salesPreview(form, book) {
  const output = form.querySelector('[data-sales-total]');
  const type = form.dataset.salesForm;
  const data = new FormData(form);
  if (['quote', 'revise', 'invoice'].includes(type)) {
    form.querySelectorAll('[data-sales-line]').forEach(row => {
      const out = row.querySelector('[data-sales-line-total]');
      if (!out) return;
      const qty = salesQtyMilli(row.querySelector('[name="quantity"]')?.value);
      const rawRate = rupeesToPaise(row.querySelector('[name="rate"]')?.value);
      const rate = Number.isSafeInteger(rawRate) ? salesEffectiveRate(rawRate, row.querySelector('[name="discount_pct"]')?.value) : NaN;
      const gst = Math.round(Number(row.querySelector('[name="gst"]')?.value) * 100);
      if (Number.isSafeInteger(qty) && Number.isSafeInteger(rate) && rate >= 1 && Number.isInteger(gst)) {
        const sub = salesLineBase(qty, rate, rate !== rawRate ? Math.round(Number(row.querySelector('[name="discount_pct"]').value) * 100) : 0, rawRate);
        const site = data.get('site_state');
        const tax = salesLineTax(sub, gst, site && site !== salesFormCompany(book, form).state_code ? 'inter' : '');
        // A discount is taken off the rate: the quote keeps the rate after discount, which is what reopening shows.
        const off = rate !== rawRate ? `Rate after discount ${salesMoney(rate)} (rounded) · ` : '';
        out.textContent = `${off}Line total: ${salesMoney(Number(sub + tax))}`;
      } else {
        out.textContent = '';
      }
    });
  }
  try {
    if (['quote', 'revise', 'invoice'].includes(type)) {
      const site = data.get('site_state');
      const supply = site ? (site === salesFormCompany(book, form).state_code ? 'intra' : 'inter') : '';
      const totals = salesDocumentTotals(salesReadLines(form), supply);
      const taxes = supply === 'intra' ? `CGST ${salesMoney(totals.cgst)} + SGST ${salesMoney(totals.sgst)}` :
        `${supply === 'inter' ? 'IGST' : 'GST'} ${salesMoney(totals.tax)}`;
      output.textContent = `Subtotal ${salesMoney(totals.subtotal)} + ${taxes}${supply ? ` · Rounding ${salesMoney(totals.rounding)}` : ''} · Total ${salesMoney(totals.total)}`;
    } else if (type === 'receipt' || type === 'apply') {
      const invoice = book.statement?.invoices.find(row => row.id === Number(data.get('invoice_id')));
      const advance = type === 'apply' ? book.statement.advances.find(row => row.id === book.form.id) : null;
      const remaining = salesAvailable(invoice, advance, salesReadAmount(data, 'amount', true), salesReadAmount(data, 'tds', true));
      output.textContent = type === 'receipt' ? salesPaymentSummary(invoice, remaining)
        : `Remaining after this payment ${salesMoney(remaining)}`;
    } else if (type === 'advance' || type === 'credit') {
      output.textContent = 'Total ' + salesMoney(salesReadAmount(data, 'amount', true) + salesReadAmount(data, 'tax', true));
    }
  } catch (error) {
    const anyRate = ['quote', 'revise', 'invoice'].includes(type) && [...form.querySelectorAll('input[name="rate"]')].some(el => el.value.trim());
    output.textContent = type === 'receipt' || type === 'apply' ? error.message : anyRate ? 'Check the amounts to see the total.' : 'Total ₹0.00';
  }
}

function syncSalesProject(form, book) {
  const projectField = form.elements.project_id;
  if (!projectField) return;
  const project = salesProject(book, projectField.value);
  const company = salesFormCompany(book, form);
  const note = form.querySelector('[data-sales-project-company]');
  note.hidden = !project;
  if (project) note.textContent = 'Company from the project: ' + company.name + '.';
  const registerCompany = form.closest('[data-sales-screen]')?.querySelector('[name="sales_company"]');
  if (registerCompany) registerCompany.disabled = Boolean(project);
  const credit = form.dataset.salesForm === 'credit';
  const client = credit && !book.form.vendor ? form.elements.party_id : form.elements.client_id;
  if (client && !projectField.disabled) {
    if (project?.client_id) {
      if (!client.disabled) client.dataset.manualClient = client.value;
      client.value = String(project.client_id);
      client.disabled = true;
    } else if (client.disabled) {
      client.disabled = false;
      client.value = client.dataset.manualClient || '';
      delete client.dataset.manualClient;
    }
  }
  // A project bills its own approved client (the server refuses any other), so say why the
  // client changed and how to bill someone else, instead of switching it silently.
  if (project?.client_id && client?.disabled) {
    const clients = book.options?.clients || [];
    const nameOf = id => (clients.find(c => Number(c.id) === Number(id)) || {}).name || '';
    const projectClient = nameOf(project.client_id) || "the project's client";
    let text = `Client from the project: ${projectClient}. A project's documents go to its own client. ${projectField.disabled ? 'This change stays with the same project. To bill someone else, make a new one.' : 'To bill someone else, set Project to "No project".'}`;
    const manual = client.dataset.manualClient;
    const replaced = manual && manual !== String(project.client_id) ? nameOf(manual) : '';
    if (replaced) text += ` ${replaced} was replaced.`;
    note.textContent = `${note.textContent} ${text}`.trim();
  }
  // Show the notice as a warning while the project has set the client, so it is not missed.
  const warn = Boolean(project?.client_id && client?.disabled);
  note.classList?.toggle('notice', warn);
  note.classList?.toggle('warn', warn);
  note.classList?.toggle('muted', !warn);
  const refreshSelect = (field, choices, placeholder, fallback = null) => {
    if (!field) return;
    const previous = Number(field.value);
    const picked = choices.some(choice => choice.id === previous) ? previous : fallback;
    field.innerHTML = salesOption('', placeholder, picked) + salesOptions(choices, picked);
  };
  refreshSelect(form.elements.deposit_account_id, company.deposit_accounts, 'Choose a bank or cash account', company.accounts?.deposit ?? null);
  refreshSelect(form.elements.tax_account_id, book.form.vendor ? company.input_tax_accounts : company.output_tax_accounts, 'Choose a GST account');
  refreshSelect(form.elements.sgst_account_id, book.form.vendor ? company.input_tax_accounts : company.output_tax_accounts, 'No split: all GST to one account');
  refreshSelect(form.elements.income_account_id, company.income_accounts, 'Choose an income account', company.accounts.income);
  if (form.dataset.salesForm === 'invoice') {
    form.querySelectorAll('[name="line_income_account_id"]').forEach(sel => {
      refreshSelect(sel, company.income_accounts, 'Choose income account', company.accounts.income || company.income_accounts?.[0]?.id || null);
    });
  }
  salesSyncClientHint(form, book);
}

// A client's own payment terms (from the client's record), or the firm's default (Net 30) when none are set.
function salesClientTerms(client) {
  const days = Number(client?.payment_terms_days);
  return Number.isInteger(days) && days >= 0 && days <= 365 ? days : (typeof defaultTermsDays === 'function' ? defaultTermsDays() : 30);   // app.js's defaultTermsDays (the server's default)
}
function salesTermsChoices(extra) {
  const list = [[0, 'Due on receipt'], [7, 'Net 7'], [15, 'Net 15'], [30, 'Net 30'], [45, 'Net 45'], [60, 'Net 60']];
  if (!list.some(([d]) => d === extra)) list.push([extra, `Net ${extra}`]);
  return list.sort((a, b) => a[0] - b[0]);
}
// Choosing a client on an invoice puts that client's payment terms in, and moves the due date to match.
function salesApplyClientTerms(form, book) {
  const terms = form.elements.payment_terms_days;
  const c = (book.options?.clients || []).find(row => Number(row.id) === Number(form.elements.client_id?.value));
  if (!terms || !c) return;
  const days = salesClientTerms(c);
  if (![...terms.options].some(o => Number(o.value) === days)) {
    terms.innerHTML = salesTermsChoices(days).map(([d, l]) => salesOption(d, l, days)).join('');
  }
  terms.value = String(days);
  const invDate = form.elements.date, due = form.elements.until;
  const computed = invDate?.value ? salesAddDays(invDate.value, days) : '';
  if (due && computed) due.value = computed;
}
function salesSyncClientHint(form, book, autoSetState = false) {
  const clientEl = form.elements.client_id;
  if (!clientEl) return;
  const c = (book.options?.clients || []).find(row => Number(row.id) === Number(clientEl.value));
  const noteEl = form.querySelector('[data-sales-project-company]');
  const hint = form.querySelector('[data-sales-client-hint]');
  if (hint && hint !== noteEl) {
    if (!c) { hint.hidden = true; hint.textContent = ''; }
    else {
      hint.hidden = false;
      hint.textContent = c.state_code && SALES_STATES[c.state_code]
        ? `Client state: ${SALES_STATES[c.state_code]} (${c.state_code})`
        : 'Client has no GST state code on file.';
    }
  }
  if (autoSetState && c?.state_code && SALES_STATES[c.state_code] && form.elements.site_state) {
    form.elements.site_state.value = c.state_code;
  }
}
// A number StudioOS suggested follows the document date: 10 Feb 2024 takes a 23-24 number. A typed number is left alone.
async function salesRenumber(form, book) {
  const kind = {quote: 'quote', invoice: 'invoice', credit: 'credit_note'}[form.dataset.salesForm];
  const box = form.elements.number, day = form.elements.date?.value;
  const suggested = book.form?.suggested ?? book.summary?.next_numbers?.[kind];
  if (!kind || !box || box.readOnly || book.form?.vendor || !day || !suggested || box.value.trim() !== suggested) return;
  try {
    const next = await api(`/api/sales/next-numbers?entity_id=${salesFormCompany(book, form).id}&day=${encodeURIComponent(day)}`);
    if (!form.isConnected || box.value.trim() !== suggested) return;
    box.value = next[kind];
    book.form.suggested = next[kind];
  } catch (_) { /* the server still checks the number when the form is sent */ }
}
function salesNeedAccount(id, label, client = null) {
  if (!id && label === 'sales income') {
    // The line's SAC or HSN code picks the income account; the company default exists only when it has a single income account.
    const error = new Error('No income account matches this line. Enter its SAC or HSN code (9954... for turnkey work, 998391 for design fees), or set a single default income account in Chart of accounts.');
    error.accountMissing = true;
    throw error;
  }
  if (!id && label === 'accounts receivable') {
    // Clients each get their own account under Sundry Debtors. With a client picked, offer to open it from here
    // instead of a trip to the chart; without one, say where the account is added.
    const error = new Error(client
      ? `${client.name} has no client account in Books yet. Open one, approve it, then send this again.`
      : 'This company has no accounts receivable account yet. Add one under Money > Accounting and setup > Chart of accounts > + New account (type Accounts Receivable), then try again.');
    error.accountMissing = true;
    error.openClientAccount = client || null;
    throw error;
  }
  if (!id) {
    const error = new Error(`This company has no ${label} account yet. Add it in Money, Accounting and setup, Chart of accounts, + New account, then send this again.`);
    error.accountMissing = true;
    throw error;
  }
  return id;
}

// Keep what was typed on the form, so approving something else from this screen does not empty it.
function salesKeepForm(form) {
  const top = name => (form.querySelector(`[name="${name}"]`)?.value ?? '').trim();
  const lines = [...form.querySelectorAll('[data-sales-line]')].map(row => {
    const value = name => (row.querySelector(`[name="${name}"]`)?.value ?? '').trim();
    const rate = rupeesToPaise(value('rate'));
    return {description: salesWithUnit(value('description'), value('unit')), sac_hsn: value('sac_hsn'), quantity: Number(value('quantity')) || 1,
      rate_paise: Number.isSafeInteger(rate) && rate > 0 ? rate : 0, discount_pct: value('discount_pct'),
      tax_rate_bps: Math.round(Number(value('gst') || (typeof defaultGstRateBps === 'function' ? defaultGstRateBps() : 1800) / 100) * 100),
      income_account_id: Number(value('line_income_account_id')) || null};
  });
  const site = top('site_state');
  const kept = {client_id: Number(top('client_id')) || null, project_id: Number(top('project_id')) || null,
    note: top('note'), place_of_supply: site ? `(${site})` : '', lines};
  for (const field of ['number', 'date', 'until', 'payment_terms_days', 'retention_pct', 'retention_date']) {
    if (form.elements?.[field]) kept[field] = form.elements[field].value;
  }
  form.querySelectorAll('[data-sales-line]').forEach((row, index) => {   // exactly as typed, even half a number
    lines[index].rate_input = row.querySelector('[name="rate"]')?.value ?? '';
    lines[index].quantity = row.querySelector('[name="quantity"]')?.value ?? 1;
    if (row.dataset.expenseId) lines[index].expense_id = Number(row.dataset.expenseId);
    if (row.dataset.timeIds) lines[index].time_ids = row.dataset.timeIds;
  });
  return kept;
}

// One click from the invoice form: send the client's own account (under Sundry Debtors) for approval.
async function salesOpenClientAccount(button, form, book) {
  const client = (book.options?.clients || []).find(row => row.id === Number(button.dataset.id));
  const company = salesFormCompany(book, form);
  if (!client || !company) return;
  const box = form.querySelector('[data-sales-error]');
  button.disabled = true;
  if (book.form) book.form.kept = salesKeepForm(form);
  try {
    const result = await api('/api/finance-ledger/proposals', {method: 'POST', body: JSON.stringify({
      kind: 'finance_open_account',
      data: {entity_id: company.id, name: client.name, account_type: 'accounts_receivable'},
      evidence: `Client account for ${client.name}, opened from a sales form`})});
    if (box) box.textContent = `Approve the client account for ${client.name}, then send this again.`;
    notify(`Client account for ${client.name} sent for approval.`);
    if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(result.ticket_id, `Client account for ${client.name} ready for approval`);
  } catch (error) {
    button.disabled = false;
    if (box) box.textContent = error.message;
  }
}

// A company set up without a chart of accounts has no income or GST accounts, so its first invoice cannot be sent.
function salesSetupNotice(book) {
  const company = (book.options?.companies || []).find(row => row.id === book.companyId);
  if (!company || company.income_accounts?.length) return '';
  const head = '<div class="notice section-gap" role="status" data-sales-setup-notice><strong>Before your first invoice, add income and GST accounts.</strong> ';
  if (typeof isAdmin === 'function' && !isAdmin()) return head + 'Ask the owner to install the chart of accounts.</div>';
  return head + 'Install the Indian interiors chart of accounts once, then come back here. ' +
    '<button type="button" class="btn btn-primary btn-sm" data-view="chart">Set up accounts</button></div>';
}

function salesDraft(form, book) {
  const type = form.dataset.salesForm;
  const company = salesFormCompany(book, form);
  const accounts = company.accounts;
  const data = new FormData(form);
  const value = name => String(data.get(name) ?? form.elements[name]?.value ?? '').trim();
  const id = name => Number(value(name)) || null;
  const date = value('date');
  const shared = {entity_id: company.id, client_id: id('client_id'), project_id: id('project_id')};
  const receivable = client => salesNeedAccount(company.client_accounts[client] || accounts.receivable, 'accounts receivable',
    (book.options.clients || []).find(row => row.id === client) || null);
  const key = form.dataset.key;
  if (type === 'accept') return [`quotes/${book.form.id}/accept`, {accepted_date: date, note: value('note'), request_key: key}];
  if (type === 'decline') return [`quotes/${book.form.id}/decline`, {declined_date: date, reason: value('reason'), request_key: key}];
  if (type === 'revise') {   // a revision keeps the quote's own client and project
    const revised = book.quotes.find(row => row.id === book.form.id);
    if (revised) Object.assign(shared, {client_id: revised.client_id, project_id: revised.project_id ?? null});
  }
  if (type === 'quote' || type === 'revise') return ['quotes', {...shared, quote_number: value('number'),
    quote_date: date, valid_until: value('until'), lines: salesReadLines(form), note: value('note'), request_key: key}];
  if (type === 'invoice') {
    const linkedQuote = book.quotes.find(row => row.id === book.form.id);
    if (linkedQuote) Object.assign(shared, {client_id: linkedQuote.client_id, project_id: linkedQuote.project_id});
    const site = value('site_state');
    const supply = site === company.state_code ? 'intra' : 'inter';
    const expenseIds = [...form.querySelectorAll('[data-sales-line][data-expense-id]')].map(row => Number(row.dataset.expenseId));
    const timeIds = [...form.querySelectorAll('[data-sales-line][data-time-ids]')].flatMap(row => row.dataset.timeIds.split(',').map(Number));
    const lines = salesReadLines(form).map(line => ({...line, income_account_id: salesNeedAccount(
      line.income_account_id ||
      (line.sac_hsn.startsWith('9954') ? accounts.turnkey_income : line.sac_hsn === '998391' ? accounts.design_income : null) ||
      accounts.income, 'sales income')}));
    const total = salesDocumentTotals(lines, supply);
    const pct = Number(value('retention_pct') || 0);
    if (pct && !value('retention_date')) throw new Error('Choose the day the retention is due.');
    return ['invoices', {...shared, ...(pct ? {retention_paise: Math.round(total.total * pct / 100), retention_due_date: value('retention_date')} : {}),
      quote_id: book.form.id, invoice_number: value('number'), invoice_date: date,
      due_date: value('until'), place_of_supply: `${SALES_STATES[site]} (${site})`.slice(0, 40), supply_type: supply,
      ar_account_id: company.client_accounts[shared.client_id] || accounts.receivable || null,   // none yet: opened when the invoice is approved
      cgst_account_id: total.cgst && supply === 'intra' ? salesNeedAccount(accounts.cgst, 'output CGST') : null,
      sgst_account_id: total.sgst && supply === 'intra' ? salesNeedAccount(accounts.sgst, 'output SGST') : null,
      igst_account_id: total.tax && supply === 'inter' ? salesNeedAccount(accounts.igst, 'output IGST') : null,
      rounding_account_id: total.rounding ? accounts.rounding || null : null,
      lines, note: value('note'), request_key: key,
      ...(expenseIds.length ? {expense_ids: expenseIds} : {}), ...(timeIds.length ? {time_entry_ids: timeIds} : {})}];
  }
  if (type === 'undo-retainer') return ['/api/universal/proposals', {kind: 'sales_reverse_advance',
    data: {advance_id: book.form.id, reason: value('reason')}, evidence: 'Client retainer undone from the customer statement'}];
  if (type === 'undo-refund') return ['/api/universal/proposals', {kind: 'sales_reverse_client_refund',
    data: {refund_id: book.form.id, reason: value('reason')}, evidence: 'Client refund undone from the customer statement'}];
  const amount = salesReadAmount(data, 'amount');
  if (type === 'refund-retainer' || type === 'refund-credit') {
    const fromRetainer = type === 'refund-retainer';
    const source = fromRetainer ? book.statement.advances.find(row => row.id === book.form.id)
      : (book.statement.credit_notes || []).find(row => row.id === book.form.id);
    if (amount > Number(source.remaining_paise)) throw new Error(`Only ${salesMoney(source.remaining_paise)} is unused, so no more than that can be refunded.`);
    return ['/api/universal/proposals', {kind: 'sales_client_refund', evidence: 'Refund to the client from the customer statement',
      data: {source_kind: fromRetainer ? 'advance' : 'credit_note', source_id: source.id,
        paid_from_account_id: salesNeedAccount(id('paid_from_account_id'), 'bank or cash'), amount_paise: amount,
        refund_date: date, reference: value('reference'), idempotency_key: key}}];
  }
  if (type === 'apply-credit') {
    const note = (book.statement.credit_notes || []).find(row => row.id === book.form.id);
    const target = book.statement.invoices.find(row => row.id === id('invoice_id'));
    if (!target) throw new Error('Choose the invoice to apply the credit note to.');
    if (amount > Number(note.remaining_paise)) throw new Error(`Only ${salesMoney(note.remaining_paise)} of this credit note is unused.`);
    if (amount > Number(target.owed_paise)) throw new Error(`Invoice ${target.invoice_number} has only ${salesMoney(target.owed_paise)} still owed.`);
    return ['/api/universal/proposals', {kind: 'sales_apply_credit_note', evidence: 'Credit note applied from the customer statement',
      data: {credit_note_id: note.id, invoice_id: target.id, amount_paise: amount, allocation_date: date, idempotency_key: key}}];
  }
  if (type === 'credit') {
    const tax = salesReadAmount(data, 'tax', true);
    const back = book.form.vendor ? null : salesCreditItem(form, salesCreditInvoice(form, book));
    const why = value('reason'), item = String(back?.description || '').trim();
    const common = {entity_id: company.id, project_id: id('project_id'), note_number: value('number'), note_date: date,
      taxable_paise: amount, tax_paise: tax,
      // Against an invoice the GST account may be left empty: the server uses the invoice's CGST and SGST (or IGST).
      tax_account_id: tax ? (id('tax_account_id') || (!book.form.vendor && id('invoice_id') ? null : salesNeedAccount(id('tax_account_id'), 'GST'))) : null,
      sgst_account_id: tax ? id('sgst_account_id') : null,
      reason: item && !why.toLowerCase().includes(item.toLowerCase()) ? `${item}: ${why}`.slice(0, 300) : why, request_key: key};
    return book.form.vendor ? ['vendor-credits', {...common, supplier_id: id('party_id'),
      // Supplier bills and payments use the company's Accounts Payable, so the credit goes there too.
      ap_account_id: salesNeedAccount(accounts.payable, 'accounts payable'),
      expense_account_id: salesNeedAccount(accounts.expense, 'expense')}] :
      ['credit-notes', {...common, client_id: id('party_id'),
        invoice_id: id('invoice_id'),
        ar_account_id: receivable(id('party_id')),
        income_account_id: salesNeedAccount(id('income_account_id') || accounts.income, 'sales income')}];
  }
  if (type === 'advance') return ['advances', {...shared, receipt_date: date, amount_paise: amount,
    deposit_account_id: id('deposit_account_id'), advance_account_id: salesNeedAccount(accounts.client_advance, 'client retainers'),
    reference: value('reference'), request_key: key}];
  const invoice = book.statement?.invoices.find(row => row.id === id('invoice_id'));
  if (type === 'apply') {
    const advance = book.statement.advances.find(row => row.id === book.form.id);
    salesAvailable(invoice, advance, amount);
    return ['advances/allocate', {advance_id: advance.id, invoice_id: invoice.id, amount_paise: amount,
      allocation_date: date, request_key: key}];
  }
  const tds = salesReadAmount(data, 'tds', true);
  salesAvailable(invoice, null, amount, tds);
  const note = value('note'), files = [...(form.querySelectorAll?.('[data-file-id]') || [])].map(li => Number(li.dataset.fileId));
  return ['receipts', {...(note ? {note} : {}), ...(files.length ? {receipt_ids: files} : {}), invoice_id: invoice.id, deposit_account_id: id('deposit_account_id'), amount_paise: amount, tds_paise: tds,
    tds_account_id: tds ? salesNeedAccount(accounts.tds_receivable, 'TDS receivable') : null,
    receipt_date: date, reference: value('reference'), request_key: key}];
}

/* Approved hours on the chosen project that no invoice has billed yet. Ticking a person adds one line with their hours;
   the client's hourly rate is typed on that line. */
async function salesLoadTime(form, book, keep = false) {
  const box = form.querySelector('[data-sales-time]');
  if (!box) return;
  if (!keep) form.querySelectorAll('[data-sales-line][data-time-ids]').forEach(row => row.remove());
  const lines = form.querySelector('[data-sales-lines]');
  if (!lines.children.length) lines.insertAdjacentHTML('beforeend', salesLine({}, 0, salesFormCompany(book, form), true));
  salesRenumberLines(form);
  const projectId = Number(form.querySelector('[name="project_id"]')?.value) || null;
  const request = {};
  book.timeRequest = request;
  book.unbilledTime = [];
  const current = () => form.isConnected && book.timeRequest === request &&
    Number(form.querySelector('[name="project_id"]')?.value) === projectId;
  box.innerHTML = '';
  if (!projectId) return;
  try {
    const result = await api(`/api/sales/unbilled-time?project_id=${projectId}`);
    if (!current()) return;
    book.unbilledTime = result.people;
    box.innerHTML = result.people.length ? `<fieldset class="sales-billable"><legend>Approved hours not yet billed</legend>
      <p class="muted">Tick a person to add their hours to this invoice, then type the rate per hour. Hours are billed once.</p>
      ${result.people.map(p => `<label class="checkbox-row"><input type="checkbox" name="bill_time" value="${Number(p.user_id)}"> <span>${esc(p.name)} · <strong>${Number(p.hours)} h</strong> · ${esc(salesDay(p.from))} to ${esc(salesDay(p.to))}</span></label>`).join('')}
      </fieldset>` : '';
    form.querySelectorAll('[data-sales-line][data-time-ids]').forEach(row => {
      const person = result.people.find(p => p.entry_ids.join(',') === row.dataset.timeIds);
      const tick = person && box.querySelector(`[value="${Number(person.user_id)}"]`);
      if (tick) tick.checked = true; else row.remove();
    });
  } catch (error) {
    if (current()) box.innerHTML = `<div class="notice warn" role="status">Could not load unbilled hours (${esc(error.message)}).</div>`;
  }
}

function salesToggleTime(form, book, checkbox) {
  const box = form.querySelector('[data-sales-lines]');
  const person = (book.unbilledTime || []).find(p => String(p.user_id) === String(checkbox.value));
  if (!person) return;
  const ids = person.entry_ids.join(',');
  if (!checkbox.checked) {
    form.querySelector(`[data-sales-line][data-time-ids="${ids}"]`)?.remove();
    if (!box.children.length) box.insertAdjacentHTML('beforeend', salesLine({}, 0, salesFormCompany(book, form), true));
  } else {
    [...box.children].filter(row => !row.dataset.expenseId && !row.dataset.timeIds && !row.querySelector('[name="description"]').value.trim() && !row.querySelector('[name="rate"]').value.trim())
      .forEach(row => row.remove());
    box.insertAdjacentHTML('beforeend', salesLine({description: `Time: ${person.name}, ${salesDay(person.from)} to ${salesDay(person.to)}`.slice(0, 250),
      quantity: person.hours, tax_rate_bps: (typeof defaultGstRateBps === 'function' ? defaultGstRateBps() : 1800)}, box.children.length, salesFormCompany(book, form), true));
    box.lastElementChild.dataset.timeIds = ids;
  }
  salesRenumberLines(form);
}

/* v64 (Zoho Books): the client's billable expenses that are not on an invoice yet. Tick one to add it as an invoice line at
   cost plus mark-up; each can be billed once, and the server checks that again when the invoice is approved. */
async function salesLoadBillable(form, book, keep = false) {
  const box = form.querySelector('[data-sales-billable]');
  if (!box) return;
  if (!keep) form.querySelectorAll('[data-sales-line][data-expense-id]').forEach(row => row.remove());      // lines of a previous client
  const clientId = Number(form.querySelector('[name="client_id"]')?.value) || null, companyId = book.companyId;
  // M14: only the latest request for the client and company still chosen may show its answer or its error.
  const request = form.billableRequest = {};
  const stale = () => !form.isConnected || form.billableRequest !== request || book.companyId !== companyId
    || (Number(form.querySelector('[name="client_id"]')?.value) || null) !== clientId;
  book.billable = [];
  if (!clientId) { box.innerHTML = ''; return; }
  box.textContent = 'Checking billable expenses…';
  try {
    const result = await api(`/api/sales/unbilled-expenses?entity_id=${companyId}&client_id=${clientId}`);
    if (stale()) return;
    book.billable = result.expenses;
    box.innerHTML = result.expenses.length ? `<fieldset class="sales-billable"><legend>Billable expenses for this client</legend>
      <p class="muted">Tick an expense to add it to this invoice with its mark-up. Each one can be billed once.</p>
      ${result.expenses.map(e => `<label class="checkbox-row"><input type="checkbox" name="bill_expense" value="${Number(e.id)}"> <span>${esc(salesDay(e.date))} · ${esc(e.description)}${e.vendor ? ' · ' + esc(e.vendor) : ''}${e.project ? ' · ' + esc(e.project) : ''} · <strong>${esc(salesMoney(e.billable_paise))}</strong>${e.markup_bps ? ` (cost plus ${e.markup_bps / 100}% mark-up)` : ''}</span></label>`).join('')}
      </fieldset>` : '';
    form.querySelectorAll('[data-sales-line][data-expense-id]').forEach(row => {
      const tick = box.querySelector(`[value="${Number(row.dataset.expenseId)}"]`);
      if (tick) tick.checked = true; else row.remove();       // billed elsewhere meanwhile
    });
  } catch (error) {
    if (!stale()) {
      box.innerHTML = `<div class="notice warn" role="status">Could not load billable expenses (${esc(error.message)}). <button type="button" class="btn btn-secondary btn-sm" data-sales-action="retry-billable">Try again</button></div>`;
    }
  }
}

function salesToggleBillable(form, book, checkbox) {
  const box = form.querySelector('[data-sales-lines]');
  const id = String(checkbox.value);
  if (!checkbox.checked) {
    form.querySelector(`[data-sales-line][data-expense-id="${id}"]`)?.remove();
    if (!box.children.length) box.insertAdjacentHTML('beforeend', salesLine({}, 0, salesFormCompany(book, form), form.dataset.salesForm === 'invoice'));
    salesRenumberLines(form);
    return;
  }
  const expense = (book.billable || []).find(e => String(e.id) === id);
  if (!expense) return;
  const blank = [...box.children].filter(row => !row.dataset.expenseId && !row.querySelector('[name="description"]').value.trim() && !row.querySelector('[name="rate"]').value.trim());
  blank.forEach(row => row.remove());          // the empty starter line makes way for the first expense
  box.insertAdjacentHTML('beforeend', salesLine({description: `${expense.description}${expense.vendor ? ' (' + expense.vendor + ')' : ''}`.slice(0, 250),
    quantity: 1, rate_paise: expense.billable_paise, tax_rate_bps: (typeof defaultGstRateBps === 'function' ? defaultGstRateBps() : 1800)}, box.children.length, salesFormCompany(book, form), form.dataset.salesForm === 'invoice'));
  box.lastElementChild.dataset.expenseId = id;
  salesRenumberLines(form);
}

// The top bar's + New: open Sales or Receipts, then press that screen's own button once it has loaded.
function salesStartNew(type) {
  const view = type === 'receipt' ? 'receipts' : 'sales', book = salesBook();
  if (state.view !== view) {
    switchView(view);
    if (state.view !== view) return;                                        // the person chose to stay on a half-filled form
    book.fromBooks = type !== 'quote';                                      // a saved quote comes back only when a quote was asked for
  }
  if (view === 'sales') book.tab = {quote: 'quotes', invoice: 'invoices', credit: 'credits'}[type];
  book.startNew = type;
  if (book.loaded) { render(); salesOpenWaiting(book); }
}
function salesOpenWaiting(book) {
  const type = book.startNew;
  book.startNew = null;
  if (!type || book.error || (type === 'quote' && book.form?.type === 'quote')) return;
  document.querySelector(`[data-sales-screen] [data-sales-action="${type}"]`)?.click();
}

// Lines that came from an expense or from approved hours stay tied to them when the form is drawn again.
function salesRestoreTiedLines(form, book) {
  form.querySelectorAll('[data-sales-line]').forEach((row, index) => {
    const line = book.form.kept.lines?.[index];
    if (line?.expense_id) row.dataset.expenseId = String(line.expense_id);
    if (line?.time_ids) row.dataset.timeIds = line.time_ids;
  });
}

const salesPreviousRender = render;
// Record a client payment from a bank deposit (the bank feed's "+ Record client payment"), like Zoho's bank feed: open
// the payment form on Receipts for that company with the deposit's date, amount, reference and bank filled in.
function salesStartReceiptFromBank(prefill) {
  const book = salesBook();
  if (prefill.companyId && book.companyId !== prefill.companyId) {
    book.companyId = prefill.companyId;
    book.clientId = null;                       // a client chosen before may belong to another company
    book.statement = null;
  }
  switchView('receipts');
  book.form = {type: 'receipt', id: null, invoiceId: null, key: formRequestKey(),   // the switch clears forms
    prefill: {depositAccountId: prefill.depositAccountId ?? null, date: prefill.date || '',
      amount: prefill.amount || '', reference: prefill.reference || ''}};
  render();
}

render = function () {
  const label = SALES_VIEWS[state.view];
  if (!label || state.mustSetup2fa) return salesPreviousRender();
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = salesView(state.view);
  $('breadcrumb').textContent = label;
  const book = salesBook(), credit = document.querySelector('[data-sales-form="credit"]');
  salesOpenDialog();
  const kept = book.form?.kept && document.querySelector('[data-sales-form="quote"],[data-sales-form="revise"],[data-sales-form="invoice"]');
  if (kept) {      // drawn again with what was typed: the project list, the totals and the unbilled lists follow it
    syncSalesProject(kept, book);
    salesRestoreTiedLines(kept, book);
    salesPreview(kept, book);
    if (kept.dataset.salesForm === 'invoice') { salesLoadBillable(kept, book, true); salesLoadTime(kept, book, true); }
  }
  if (credit && !book.form.vendor) {
    syncSalesProject(credit, book);
    salesSyncCreditInvoices(credit, book);
    salesPreview(credit, book);
  }
};

// A short money form opens over the page, like New task. Escape closes it the same way the ✕ does.
function salesOpenDialog() {
  const box = document.querySelector('dialog[data-sales-dialog]');
  if (!box || box.open) return;
  box.addEventListener('cancel', event => { event.preventDefault(); box.querySelector('[data-sales-action="close"]').click(); });
  box.showModal();
  fcMount(box);
  salesReferenceRule(box.querySelector('[data-sales-form]'));
  box.querySelector('.fc-title')?.focus();
}

const salesPreviousSwitchView = switchView;
switchView = function (view) {
  if (SALES_VIEWS[state.view] && view !== state.view && state.sales) {
    Object.assign(state.sales, {loaded: false, request: null, form: null, error: null, statement: null, statementRead: null, statementLoading: false, statementError: null});
  }
  return salesPreviousSwitchView(view);
};
const salesPreviousRefresh = refresh;
refresh = async function () {
  if (state.sales) {
    if (state.sales.form?.type === 'credit') state.sales.form.creditInvoiceRows = null;
    const open = SALES_VIEWS[state.view] && document.querySelector('[data-sales-form]');
    if (open && state.sales.form && ['quote', 'revise', 'invoice'].includes(open.dataset.salesForm)) state.sales.form.kept = salesKeepForm(open);
    Object.assign(state.sales, {options: null, loaded: false, request: null, error: null, statementRead: null, statementLoading: false});
  }
  return salesPreviousRefresh();
};

/* A credit note is undone by a reversing entry that goes for approval; the original stays in the history.
   The Credit notes tab is the only place to reach a credit note that is not tied to an invoice. */
async function salesReverseCreditNote(button) {
  const reason = await askText(`Why reverse credit note ${button.dataset.ref || ''}? This drafts an approval request. Once approved, the client owes this amount again; the credit note and its reversal stay in the history.`, '', 'Draft reversal');
  if (typeof reason !== 'string' || reason.trim().length < 5) {
    if (typeof reason === 'string') notify('Give a reason of at least 5 characters.', true);
    return;
  }
  button.disabled = true;
  try {
    const res = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({
      kind: 'sales_reverse_credit_note', evidence: 'Reverse credit note from the Credit notes tab',
      data: {credit_note_id: Number(button.dataset.salesReverseCredit), reason: reason.trim()},
    })});
    notify(`Credit note reversal ${SALES_SENT}`);
    if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Credit note reversal ready');
    Object.assign(salesBook(), {loaded: false, request: null});
    refresh();
  } catch (err) {
    notify(err.message, true);
    if (button.isConnected) button.disabled = false;
  }
}

document.addEventListener('click', event => {
  const reverseCredit = event.target.closest('[data-sales-reverse-credit]');
  if (reverseCredit && SALES_VIEWS[state.view] && hasFinance()) {
    salesReverseCreditNote(reverseCredit);
    return;
  }
  const sortBtn = event.target.closest('[data-sales-sort]');
  if (sortBtn && state.sales) {
    const book = state.sales, label = sortBtn.dataset.salesSort, now = book.sort?.[book.tab] || [];
    const first = SALES_NUM_COLS.has(label) || /date|until/i.test(label) ? -1 : 1;      // biggest and newest first
    book.sort = {...book.sort, [book.tab]: [label, now[0] === label ? -now[1] : first]};
    render();
    document.querySelector(`[data-sales-sort="${label}"]`)?.focus();
    return;
  }
  const filterBtn = event.target.closest('[data-sales-filter]');
  if (filterBtn && SALES_VIEWS[state.view] && hasFinance()) {
    const book = salesBook();
    book.statusFilter = filterBtn.dataset.salesFilter || 'all';
    render();
    return;
  }
  const button = event.target.closest('[data-sales-action]');
  if (!button || !SALES_VIEWS[state.view] || !hasFinance()) return;
  const action = button.dataset.salesAction;
  const book = salesBook();
  const form = button.closest('[data-sales-form]');
  if (action === 'open-quote') { salesOpenQuote(button.dataset.id); return; }
  if (action === 'retry-billable' && form) {
    salesLoadBillable(form, book);
    return;
  }
  if (action === 'add-line' || action === 'remove-line') {
    const box = form.querySelector('[data-sales-lines]');
    if (action === 'add-line' && box.children.length < 100) {
      box.insertAdjacentHTML('beforeend', salesLine({}, box.children.length, salesFormCompany(book, form), form.dataset.salesForm === 'invoice'));
      salesRenumberLines(form);
      box.lastElementChild.querySelector('input').focus();
    } else if (action === 'remove-line' && box.children.length > 1) {
      const row = button.closest('[data-sales-line]');
      if (row.dataset.expenseId) {
        const checkbox = [...form.querySelectorAll('[name="bill_expense"]')].find(box => box.value === row.dataset.expenseId);
        if (checkbox) checkbox.checked = false;
      }
      row.remove();
      salesRenumberLines(form);
      form.querySelector('[data-sales-action="add-line"]').focus();
    }
    salesRememberQuote(form, book);
    salesPreview(form, book);
    return;
  }
  if (action === 'open-client-account' && form) {
    salesOpenClientAccount(button, form, book);
    return;
  }
  if (action === 'pay-invoice') {
    // Record a payment straight from an unpaid invoice: open the payment form on the Receipts screen with this
    // invoice's client and the invoice already chosen, instead of picking both again there.
    const invoice = (book.invoices || []).find(row => row.id === Number(button.dataset.id));
    if (!invoice) return;
    book.clientId = invoice.client_id;            // kept by the view switch, so the Receipts screen loads this client
    switchView('receipts');
    book.form = {type: 'receipt', id: null, invoiceId: invoice.id, key: formRequestKey()};   // the switch clears forms
    render();
    return;
  }
  if (action === 'statement-for') {
    const select = document.querySelector('[name="statement_client"]');
    if (select) {
      select.value = String(Number(button.dataset.id) || '');
      select.dispatchEvent(new Event('change', {bubbles: true}));
    }
    return;
  }
  if (action === 'company-setup') {
    if (typeof openBooksCompanySetup === 'function') openBooksCompanySetup();
    return;
  }
  if (action === 'retry-credit-invoices' && form) {
    salesSyncCreditInvoices(form, book);
    return;
  }
  if (action === 'email-quote') {
    button.disabled = true;
    api(`/api/sales/quotes/${Number(button.dataset.id)}/email`, {method: 'POST', body: '{}'})
      .then(out => { notify(`Sent to ${out.to}.`); button.textContent = 'Sent'; })
      .catch(err => { notify(err.message, true); button.disabled = false; });
    return;
  }
  if (action === 'retry') {
    Object.assign(book, {error: null, loaded: false});
  } else if (action === 'quotes' || action === 'invoices' || action === 'credits') {
    const moved = book.tab !== action;
    book.tab = action;
    book.statusFilter = 'all';
    book.form = null;
    if (moved && state.view === 'sales' && typeof flowNote === 'function') flowNote();
  } else if (action === 'close') {
    salesForgetQuote(form);
    book.form = null;
  } else if (action === 'start-over') {
    salesForgetQuote(form);
    book.form = {type: form.dataset.salesForm, id: null, key: formRequestKey()};
  } else if (action === 'clone-quote') {
    book.form = {type: 'quote', id: null, cloneQuoteId: Number(button.dataset.id) || null, key: formRequestKey()};
  } else {
    const draft = !button.dataset.id && (action === 'credit' || SALES_KEPT_TYPES.includes(action)) ? salesReadDraft(action) : null;
    book.form = draft && action === 'credit' && draft.company === book.companyId
      ? {type: 'credit', id: null, key: draft.key, saved: draft.saved, vendor: draft.vendor, back: true}
      : draft && draft.company === book.companyId
      ? {type: action, id: draft.id ?? null, stage: draft.stage, key: draft.key, kept: draft.kept, back: true}
      : action === 'copy'
      ? {type: 'invoice', id: null, copyId: Number(button.dataset.id) || null, key: formRequestKey()}
      : {type: action === 'convert' ? 'invoice' : action, id: Number(button.dataset.id) || null, key: formRequestKey()};
  }
  render();
  const opened = document.querySelector('[data-sales-form]');
  if (opened) {
    if (opened.dataset.salesForm !== 'credit' || book.form.vendor) syncSalesProject(opened, book);
    salesRenumberLines(opened);
    opened.querySelector('input, select')?.focus();
    salesPreview(opened, book);
    if (opened.dataset.salesForm === 'invoice' && !book.form.kept) { salesLoadBillable(opened, book); salesLoadTime(opened, book); }
  }
});

document.addEventListener('change', async event => {
  if (!SALES_VIEWS[state.view] || !hasFinance() || !event.target.closest('[data-sales-screen]')) return;
  const book = salesBook();
  const field = event.target;
  const form = field.closest('[data-sales-form]');
  if (field.name === 'stmt_from' || field.name === 'stmt_to') {
    book[field.name === 'stmt_from' ? 'stmtFrom' : 'stmtTo'] = field.value;
    await salesReadStatementPanel(book);
    return;
  }
  if (field.name === 'project_id' && form) {
    syncSalesProject(form, book);
    if (form.dataset.salesForm === 'credit' && !book.form.vendor) await salesSyncCreditInvoices(form, book);
    if (form.dataset.salesForm === 'invoice') await salesLoadTime(form, book);
    if (!form.isConnected) return;
    salesRememberQuote(form, book);
    salesPreview(form, book);
  } else if (field.name === 'sales_company') {
    const credit = document.querySelector('[data-sales-form="credit"]');
    const keep = credit && !book.form.vendor ? book.form : null;
    if (keep) {
      salesRememberClientCredit(credit, book);
      keep.saved.invoice_id = '';
      keep.creditInvoiceRows = null;
    }
    book.companyId = Number(field.value) || null;
    Object.assign(book, {statement: null, statementRead: null, statementLoading: false, statementError: null, form: keep, loaded: false, request: null, error: null});
    render();
  } else if (field.name === 'statement_client') {
    const clientId = Number(field.value) || null;
    const closedApply = book.form?.type === 'apply';
    if (closedApply) book.form = null;
    book.clientId = clientId;
    book.statement = null;
    if (closedApply) notify('Retainer form closed. Check Inbox for any application you sent.');
    await salesReadStatementPanel(book);
  } else if ((field.name === 'date' || field.name === 'payment_terms_days') && form?.dataset.salesForm === 'invoice') {
    const terms = form.querySelector('[name="payment_terms_days"]');
    const invDate = form.querySelector('[name="date"]');
    const dueInput = form.querySelector('[name="until"]');
    if (terms && invDate && dueInput && invDate.value) {
      const computed = salesAddDays(invDate.value, terms.value);
      if (computed) dueInput.value = computed;
    }
    if (field.name === 'date') await salesRenumber(form, book);
    salesRememberQuote(form, book);
  } else if (field.name === 'date' && (form?.dataset.salesForm === 'quote' || form?.dataset.salesForm === 'credit')) {
    await salesRenumber(form, book);
    salesRememberQuote(form, book);
  } else if (field.name === 'invoice_id' && form?.dataset.salesForm === 'credit' && !book.form.vendor) {
    salesCreditFromInvoice(form, book);
    salesRememberClientCredit(form, book);
    salesPreview(form, book);
  } else if (field.name === 'credit_item' && form) {
    salesCreditTax(form, book);
    salesRememberClientCredit(form, book);
    salesPreview(form, book);
  } else if (field.name === 'party_id' && form?.dataset.salesForm === 'credit') {
    if (book.form?.vendor) (book.form.saved ||= {}).party_id = Number(field.value) || null;
    else await salesSyncCreditInvoices(form, book);
  } else if (field.name === 'credit_kind' && form) {
    const fd = new FormData(form);
    book.form.saved = {
      project_id: fd.get('project_id') || '',
      number: fd.get('number') || '',
      date: fd.get('date') || '',
      amount: fd.get('amount') || '',
      tax: fd.get('tax') || '',
      reason: fd.get('reason') || '',
    };
    book.form.vendor = field.value === 'vendor';
    render();
    document.querySelector('[name="credit_kind"]')?.focus();
  } else if (field.name === 'sac_hsn' && form?.dataset.salesForm === 'invoice') {
    const row = field.closest('[data-sales-line]');
    const sel = row?.querySelector('[name="line_income_account_id"]');
    if (sel) {
      const suggested = salesDefaultLineIncome({sac_hsn: field.value}, salesFormCompany(book, form));
      if (suggested) sel.value = String(suggested);
    }
  } else if (field.name === 'bill_time' && form) {
    salesToggleTime(form, book, field);
    salesPreview(form, book);
  } else if (field.name === 'bill_expense' && form) {
    salesToggleBillable(form, book, field);
    salesPreview(form, book);
  } else if (field.name === 'client_id' && form?.dataset.salesForm === 'invoice') {
    salesSyncClientHint(form, book, true);
    salesApplyClientTerms(form, book);
    await salesLoadBillable(form, book);
    salesRememberQuote(form, book);
    salesPreview(form, book);
  } else if (field.name === 'client_id' && (form?.dataset.salesForm === 'quote' || form?.dataset.salesForm === 'revise')) {
    salesSyncClientHint(form, book, false);
  } else if (field.name === 'stage' && form?.dataset.salesForm === 'invoice') {
    const quote = book.quotes.find(row => row.id === book.form.id), before = book.form.stage || 'rest';
    if (field.value === 'other') {
      let stage = before;
      try {
        const typed = await askText('How much of the quote to bill now? Type a percentage such as 15%, or an amount before GST such as 50000.', '', 'Use this');
        if (typed !== null) stage = salesTypedStage(typed, quote);
      } catch (err) { notify(err.message, true); }
      field.innerHTML = salesStageChoices(quote, stage);
      field.value = stage;
      if (stage === before) return;
    }
    book.form.stage = field.value;
    const company = salesFormCompany(book, form);
    form.querySelector('[data-sales-lines]').innerHTML = salesStageLines(quote, field.value).map((ln, idx) => salesLine(ln, idx, company, true)).join('');
    form.querySelector('[data-sales-lines]').dispatchEvent(new Event('input', {bubbles: true}));
  } else if (field.name === 'invoice_id' && (form?.dataset.salesForm === 'receipt' || form?.dataset.salesForm === 'apply')) {
    const inv = book.statement?.invoices?.find(row => row.id === Number(field.value));
    const amtEl = form.querySelector('[name="amount"]');
    if (inv && amtEl && !amtEl.value.trim()) {
      const advance = form.dataset.salesForm === 'apply' ? book.statement?.advances?.find(row => row.id === book.form.id) : null;
      const cap = advance ? Math.min(inv.owed_paise, advance.remaining_paise) : inv.owed_paise;
      if (cap > 0) amtEl.value = (cap / 100).toFixed(2);
    }
    salesPreview(form, book);
  } else if (field.name === 'client_id' && form?.dataset.salesForm === 'receipt') {
    const clientId = Number(field.value) || null;
    for (const name of ['amount', 'tds', 'reference']) if (form.elements[name]) form.elements[name].value = '';
    book.clientId = clientId;
    book.statement = null;
    salesPreview(form, book);
    const stmtSel = document.querySelector('[name="statement_client"]');
    if (stmtSel) stmtSel.value = clientId ? String(clientId) : '';
    const picker = form.querySelector('[data-sales-invoice-picker]');
    const submitBtn = form.querySelector('[type="submit"]');
    if (submitBtn) submitBtn.disabled = true;
    picker.textContent = clientId ? 'Loading invoices…' : 'Choose a client to see unpaid invoices.';
    const read = salesStatementRead(book);
    book.statementLoading = false;
    book.statementError = null;
    if (!clientId) return;
    if (read.invalid) {
      picker.textContent = 'The From date must be on or before the To date.';
      return;
    }
    const active = () => read.current() && form.isConnected;
    try {
      const statement = await api(read.url);
      if (!active()) return;
      book.statement = statement;
      const rows = statement.invoices.filter(row => row.owed_paise > 0);
      salesCompact = true;
      picker.innerHTML = rows.length ? salesSelect('invoice_id', 'Unpaid invoice',
        salesOption('', 'Choose an invoice', null) + rows.map(row => salesOption(row.id,
          `${row.invoice_number} · ${salesMoney(row.owed_paise)} due`, null)).join('')) : '<p>No unpaid invoices for this client.</p>';
      salesCompact = false;
      fcMount(form);
      if (submitBtn) submitBtn.disabled = rows.length === 0;
    } catch (error) {
      if (active()) picker.textContent = error.message;
    }
  }
  if (form?.isConnected) salesRememberClientCredit(form, book);
});

document.addEventListener('input', event => {
  if (event.target.name === 'sales_search' && SALES_VIEWS[state.view] && hasFinance()) {
    const book = salesBook();
    book.q = event.target.value;
    const tbl = document.querySelector('[data-sales-table]');
    if (tbl) {
      tbl.innerHTML = salesRegisterTableHtml(book);
      salesLabelRows(tbl);
    }
    return;
  }
  if (event.target.name === 'sales_received_search') {
    const words = event.target.value.trim().toLowerCase();
    let shown = 0;
    document.querySelectorAll('[data-sales-received-row]').forEach(row => {
      row.hidden = Boolean(words) && !row.dataset.find.includes(words);
      if (!row.hidden) shown += 1;
    });
    const none = document.querySelector('[data-sales-received-none]');
    if (none) none.hidden = shown > 0;
    return;
  }
  const form = event.target.closest('[data-sales-form]');
  if (form && SALES_VIEWS[state.view] && hasFinance()) {
    const book = salesBook();
    if (form.dataset.salesForm === 'credit' && event.target.name === 'amount') salesCreditTax(form, book);
    salesRememberQuote(form, book);
    salesRememberClientCredit(form, book);
    salesPreview(form, book);
  }
});

// Native constraint validation runs before a form's submit event. Explain blocked sends in the form itself,
// since the browser's tooltip can be easy to miss on mobile.
document.addEventListener('invalid', event => {
  const field = event.target;
  const form = field.closest('[data-sales-form]');
  if (!form || !SALES_VIEWS[state.view] || !hasFinance()) return;
  const errorBox = form.querySelector('[data-sales-error]');
  if (!errorBox) return;
  const firstInvalid = form.querySelector('input:invalid, select:invalid, textarea:invalid') || field;
  const label = firstInvalid.labels?.[0]?.textContent?.trim() ||
    firstInvalid.closest('.field')?.querySelector('span')?.textContent?.trim() || firstInvalid.name || 'This field';
  errorBox.textContent = `${label.replace(/\s*\*$/, '')}: ${firstInvalid.validationMessage || 'Check this field before sending.'}`;
  errorBox.hidden = false;
}, true);

document.addEventListener('submit', async event => {
  const form = event.target.closest('[data-sales-form]');
  if (!form || !SALES_VIEWS[state.view] || !hasFinance()) return;
  event.preventDefault();
  const submit = form.querySelector('[type="submit"]');
  if (submit.disabled) return;
  const errorBox = form.querySelector('[data-sales-error]');
  const book = salesBook();
  const view = state.view;
  const active = () => salesCurrent(book, view) && form.isConnected;
  submit.disabled = true;
  errorBox.hidden = true;
  try {
    if (!book.options) book.options = await api('/api/sales/options');
    try {
      salesDraft(form, book);
    } catch (error) {
      // An account opened or a chart installed since this screen loaded is not in the saved choices yet: load them once more.
      if (!error.accountMissing) throw error;
      book.options = await api('/api/sales/options');
      if (!active()) return;
    }
    const [endpoint, data] = salesDraft(form, book);
    const result = await api(endpoint.startsWith('/') ? endpoint : '/api/sales/' + endpoint, {method: 'POST', body: JSON.stringify(data)});
    if (state.sales === book && salesReadDraft(form.dataset.salesForm)?.key === form.dataset.key) salesForgetQuote(form);
    if (!active()) return;
    salesForgetQuote(form);
    book.form = null;
    book.loaded = false;
    notify(`${SALES_MESSAGES[form.dataset.salesForm]} ${SALES_SENT}`, false, result.ticket_id);
    render();
    refresh();
    // The person who may approve it can do so right here, so an accepted quote can become an invoice without a trip to the Inbox.
    if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(result.ticket_id, `${SALES_MESSAGES[form.dataset.salesForm]} ready for approval`);
  } catch (error) {
    if (!active()) return;
    errorBox.textContent = error.message;
    const client = error.openClientAccount;
    if (client) {
      errorBox.insertAdjacentHTML('beforeend', ` <button type="button" class="btn btn-secondary btn-sm" data-sales-action="open-client-account" data-id="${Number(client.id)}">Open account for ${esc(client.name)}</button>`);
    }
    errorBox.hidden = !error.message;     // no message: the person chose to go back and check the form
  } finally {
    submit.disabled = false;
  }
});
