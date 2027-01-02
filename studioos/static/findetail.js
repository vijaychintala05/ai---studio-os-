'use strict';
/* Money -> Stock and purchases: one supplier bill in detail, posted costs of a project, stock on a purchase order
   (receive, bill, issue to site) and the company's purchase path. Home -> My claims: your own out-of-pocket claims.
   Stock actions start from a chosen order, so nobody types record numbers. Loaded after gapkit.js. */

const FD_PATHS = [['bills', 'Purchase orders and supplier bills'], ['text', 'Typed entries in the chat']];
const FD_EVIDENCE = 'Entered on the Bills and stock screen; check the delivery or invoice papers before approving.';

const fdPropose = (kind, data) => gkDraft('/api/finance-ledger/proposals', {kind, data, evidence: FD_EVIDENCE});
const fdInvoiceScope = ui => `${Number(ui.fdEntity) || 0}:${Number(ui.fdVendor) || 0}:${Number(ui.fdOrder) || 0}`;
const fdStockUrl = ui => `/api/finance-ledger/inventory/po/${Number(ui.fdOrder)}`;

function fdInvoiceForm(fields, busy) {
  const controls = busy ? fields.replace(/<(input|select)\b/g, '<$1 disabled') : fields;
  return `<form class="g-form" data-gk-submit="invbill" aria-busy="${busy}">${controls}<div class="g-form-end"><button type="submit" class="btn btn-primary btn-sm"${busy ? ' disabled' : ''}>${busy ? 'Drafting…' : 'Draft stock invoice'}</button></div></form>`;
}

async function fdInvoicePropose(scope, order, data) {
  const result = await api(`/api/finance-ledger/inventory/po/${Number(order)}/bill`, {method: 'POST', body: JSON.stringify(data)});
  if (result.direct_saved) {
    notify('Saved.');
    refresh();
    return result;
  }
  const ticket = result.ticket_id || result.ticket?.id;
  if (fdInvoiceScope(state.gk.ui) === scope) gkDrafted(ticket, 'Drafted');
  else {
    refresh();
    notify('Stock invoice draft sent to your Inbox for approval.');
  }
  return result;
}

/* What a person typed in Receive goods, Issue to site or Switch on stays there when the server refuses it. */
const fdKept = (ui, form) => ui.fdTyped?.[`${form}:${fdInvoiceScope(ui)}`] || {};
function fdKeep(form, values) {
  const ui = state.gk.ui;
  ui.fdTyped ||= {};
  if (values) ui.fdTyped[`${form}:${fdInvoiceScope(ui)}`] = values;
  else delete ui.fdTyped[`${form}:${fdInvoiceScope(ui)}`];
}
const fdSubmit = (name, send) => async form => {
  const v = gkValues(form);
  fdKeep(name, v);
  await send(v);
  fdKeep(name, null);
};

/* Payment days and due date say the same thing, so filling one fills the other. */
function fdTermsFill(changed, v) {
  const day = raw => (/^\d{4}-\d{2}-\d{2}$/.test(String(raw || '')) ? Date.parse(`${raw}T00:00:00Z`) : NaN);
  const bill = day(v.bill_date), due = day(v.due_date), terms = String(v.terms ?? '').trim();
  const whole = /^\d{1,3}$/.test(terms);
  if (changed === 'due_date' || (changed === 'bill_date' && !whole)) {
    if (!Number.isNaN(bill) && due >= bill) return {...v, terms: String((due - bill) / 86400000)};
  } else if ((changed === 'terms' || changed === 'bill_date') && whole && !Number.isNaN(bill)) {
    return {...v, due_date: new Date(bill + Number(terms) * 86400000).toISOString().slice(0, 10)};
  }
  return v;
}

function fdQuantity(raw, what) {
  if (!/^\d{1,9}(\.\d{1,3})?$/.test(String(raw).trim()) || Number(raw) <= 0) throw new Error(`Give ${what} above zero, with at most three decimals, like 10 or 12.5.`);
  return Number(raw);
}

function fdMoney(raw, what) {
  const paise = gkPaise(raw);
  if (!paise) throw new Error(`Give ${what} in rupees, for example 350.50.`);
  return paise;
}

function fdInvoiceTerms(rawTerms, billDate, dueDate) {
  const datePattern = /^\d{4}-\d{2}-\d{2}$/;
  const bill = datePattern.test(String(billDate || '')) ? new Date(`${billDate}T00:00:00Z`) : null;
  const due = datePattern.test(String(dueDate || '')) ? new Date(`${dueDate}T00:00:00Z`) : null;
  if (!bill || !due || Number.isNaN(bill.getTime()) || Number.isNaN(due.getTime()) ||
      bill.toISOString().slice(0, 10) !== billDate || due.toISOString().slice(0, 10) !== dueDate) {
    throw new Error('Enter both dates: invoice date and due date.');
  }
  const termsText = String(rawTerms ?? '').trim();
  if (!/^\d+$/.test(termsText) || !Number.isSafeInteger(Number(termsText))) throw new Error('Enter payment terms as a whole number of days. Use 0 when due on the invoice date.');
  const days = (due - bill) / 86400000;
  if (days < 0) throw new Error('Due date cannot be before the invoice date.');
  if (Number(termsText) !== days) throw new Error('Payment terms must equal the number of days from invoice date to due date.');
  return Number(termsText);
}

function fdView() {
  const title = 'Stock and purchases';
  const companies = gkGet('fd:companies', async () => (await api('/api/books/home')).companies);
  if (!Array.isArray(companies)) return head(title) + gkWait(companies);
  if (!companies.length) return head(title) + '<section class="panel section-gap"><div class="panel-body">' + companyFirst() + '</div></section>';
  const ui = state.gk.ui;
  if (!companies.some(c => c.entity_id === ui.fdEntity)) ui.fdEntity = companies[0].entity_id;
  const pick = `<div class="g-form">${gkSelect('Company', 'company', companies.map(c => [c.entity_id, c.name]), ui.fdEntity, 'data-gk-change="company"')}</div>`;
  return head(title, 'Supplier bills, project costs and materials on purchase orders.') + `<section class="panel section-gap"><div class="panel-body">${pick}</div></section>` +
    gkSections('fdSection', [['bills', 'Supplier bills', fdBills], ['stock', 'Stock on orders', fdStock], ['hand', 'Stock in hand', fdHand],
      ['costs', 'Project costs', fdProject], ['path', 'Purchase path', fdPath]]);
}

function fdBills() {
  const ui = state.gk.ui;
  const pay = gkGet(`fd:pay:${ui.fdEntity}`, () => api(`/api/finance-ledger/payables/${Number(ui.fdEntity)}`));
  if (!pay || !pay.bills) return gkPanel('Supplier bills', 'From purchase orders.', gkWait(pay));
  const bills = [...pay.bills.map(b => ({...b, key: `o${Number(b.bill_id)}`})),
    ...(pay.direct_bills || []).filter(b => b.po_id).map(b => ({...b, key: `d${Number(b.bill_id)}`}))];
  const list = gkStackTable(['Supplier', 'Invoice', 'Order', 'Amount', 'Still owed', 'Action'], bills.map(b => [esc(b.supplier_name || ''),
    esc(b.invoice_number) + (b.reversed ? ' ' + pill('Reversed', 'warn') : ''), esc(b.po_number || ''),
    `<span class="num">${esc(gkRs(b.gross_paise))}</span>`, `<span class="num">${esc(gkRs(b.outstanding_paise))}</span>`,
    gkButton('bill', ui.fdBill === b.key ? 'Viewing' : 'Details', `data-id="${esc(b.key)}" aria-pressed="${ui.fdBill === b.key}"`, ui.fdBill === b.key)]), 'No supplier bill from a purchase order yet.');
  const b = bills.find(x => x.key === ui.fdBill);
  const detail = b
    ? `<div class="money-subcard"><div class="money-toolbar"><h3 class="money-subcard-title">Invoice ${esc(b.invoice_number)}${b.supplier_name ? ` from ${esc(b.supplier_name)}` : ''}</h3>${gkButton('close-bill', 'Close')}</div>` +
      gkTable(['Bill', 'Value'], [['Bill date', esc(b.bill_date ? dayText(b.bill_date) : 'Not recorded')], ['Due', esc(b.due_date ? dayText(b.due_date) : 'Not recorded')],
      ['Amount', esc(gkRs(b.gross_paise))], ['Still owed', esc(gkRs(b.outstanding_paise))], ['Purchase order', esc(b.po_number || 'Not recorded')]], '') +
      '<p class="muted">Its papers are under Money, Attachments.</p></div>'
    : '';
  return gkPanel('Supplier bills', 'From purchase orders.', list + detail);
}

const fdOverview = ui => gkGet(`fd:orders:${ui.fdEntity}`, () => api(`/api/finance-ledger/inventory/${Number(ui.fdEntity)}`));

/* The switch shows only until it is on; after that a line says which accounts are used. */
function fdSwitch(all) {
  if (all.stock_tracking) return all.accounts?.length ? `<p class="muted">Stock tracking is on. It uses ${all.accounts.map(a => `<strong>${esc(a)}</strong>`).join(' and ')}.</p>` : '';
  const off = '<div class="notice warn" id="fdStockOff"><strong>Stock tracking is switched off for this company.</strong> <span>Goods received, stock invoices and issues to site need it. ' +
    `${isAdmin() ? 'Switch it on below.' : 'Ask the owner to switch it on here.'} Without it, enter what you buy as a supplier bill.</span></div>`;
  if (!isAdmin()) return off;
  const v = fdKept(state.gk.ui, 'enable');
  return off + '<div class="money-subcard" id="fdSwitch"><h3 class="money-subcard-title">Switch stock tracking on</h3><p class="muted">Do this once for the company. It makes two accounts: one for stock you hold, and one for goods that came before their bill. Their codes are filled in; change them only if your accountant asks.</p>' +
    gkForm('enable', gkInput('Code for stock you hold', 'inventory_code', 'required maxlength="20"', 'text', v.inventory_code || all.new_codes?.inventory_code || '1400') +
    gkInput('Code for goods not billed yet', 'grni_code', 'required maxlength="20"', 'text', v.grni_code || all.new_codes?.grni_code || '2200'), 'Draft: turn stock tracking on') + '</div>';
}

function fdStock() {
  const ui = state.gk.ui;
  const title = 'Stock on purchase orders', sub = 'Receive goods, record the invoice, issue material to site.';
  const all = fdOverview(ui);
  if (!all || !all.orders) return gkPanel(title, sub, gkWait(all));
  if (!all.orders.length) return gkPanel(title, sub, fdSwitch(all) + '<p class="muted">No approved purchase order in this company yet. Make one under Purchase orders.</p>');
  const vendors = [...new Map(all.orders.map(o => [o.supplier_id, o.supplier])).entries()].sort((a, b) => String(a[1]).localeCompare(String(b[1])));
  if (!vendors.some(v => v[0] === ui.fdVendor)) ui.fdVendor = all.orders[0].supplier_id;   // start on the newest order
  const orders = all.orders.filter(o => o.supplier_id === ui.fdVendor);
  if (!orders.some(o => o.id === ui.fdOrder)) ui.fdOrder = orders[0].id;
  let body = fdSwitch(all) + `<div class="g-form">${gkSelect('Supplier', 'vendor', vendors, ui.fdVendor, 'data-gk-change="vendor"')}` +
    gkSelect('Purchase order', 'order', orders.map(o => [o.id, [o.po_number, (o.items || []).join(', ').slice(0, 60), gkRs(o.amount_paise), o.received, o.closed ? 'Closed' : ''].filter(Boolean).join(' · ')]), ui.fdOrder, 'data-gk-change="order"') + '</div>';
  const s = gkGet(`fd:stock:${ui.fdOrder}`, () => api(fdStockUrl(ui)));
  if (!s || !s.receipts) return gkPanel(title, sub, body + gkWait(s));
  body += fdItems(s) + fdEntries(s);
  if (all.stock_tracking) body += fdReceive(s) + fdInvoice(s) + fdIssue(s);
  return gkPanel(title, sub, body);
}

const fdRows = s => (s.items || []);

function fdItems(s) {
  if (!fdRows(s).length) return '';
  return '<h3 class="money-subcard-title section-gap">What is on this order</h3>' + gkStackTable(['Item', 'Ordered', 'Received', 'Issued to site', 'In hand', 'Cost of what is in hand'], fdRows(s).map(i => [esc(i.item),
    i.ordered_quantity == null ? '' : `${Number(i.ordered_quantity)}${i.unit ? ' ' + esc(i.unit) : ''} at ${esc(gkRs(i.ordered_rate_paise))}`, Number(i.received_quantity), Number(i.issued_quantity),
    `<strong>${Number(i.available_quantity)}</strong>`, esc(gkRs(i.available_value_paise))]), '');
}

function fdEntries(s) {
  const rows = [...s.receipts.map(r => ({...r, what: 'Received', key: 'receipt_id'})), ...(s.issues || []).map(i => ({...i, what: 'Issued to site', key: 'issue_id'}))]
    .sort((a, b) => Number(a.journal_id || 0) - Number(b.journal_id || 0));
  return '<h3 class="money-subcard-title section-gap">Received and issued so far</h3>' + gkStackTable(['Date', 'What', 'Item', 'Note or slip', 'Quantity', 'Value', ''], rows.map(r => [esc(r.date ? dayText(r.date) : ''),
    r.what + (r.reversed ? ' ' + pill('Undone', 'warn') : ''), esc(r.item || ''), esc(r.reference || ''), Number(r.quantity), esc(gkRs(r.value_paise)),
    r.can_undo ? gkButton('undo-stock', 'Undo', `data-key="${r.key}" data-id="${Number(r.id)}" data-what="${esc(`${r.what}: ${Number(r.quantity)} ${r.item || ''}`)}" aria-label="Undo ${esc(r.what)} ${esc(r.reference || '')}"`) : '']),
  'Nothing received on this order yet.');
}

function fdReceive(s) {
  const v = fdKept(state.gk.ui, 'grn');
  const items = fdRows(s).filter(i => i.po_line_id);
  const open = items.filter(i => Number(i.received_quantity) < Number(i.ordered_quantity));
  const heading = '<div class="money-subcard"><h3 class="money-subcard-title">1. Receive goods (GRN)</h3>';
  if (s.closed) return heading + '<p class="muted">This order is closed, so no more goods can come in on it. You can still bill what came and send it to site.</p></div>';
  if (items.length && !open.length) return heading + '<p class="muted">Everything on this order has been received.</p></div>';
  const chosen = open.find(i => String(i.po_line_id) === String(v.po_line_id)) || open[0];
  const rate = chosen ? String(Number(chosen.ordered_rate_paise) / 100) : '';
  const pick = items.length > 1
    ? gkSelect('Which item came', 'po_line_id', open.map(i => [i.po_line_id, `${i.item} (${+(Number(i.ordered_quantity) - Number(i.received_quantity)).toFixed(3)} left)`]), chosen.po_line_id, 'data-gk-change="grn-item"') : '';
  return heading + gkForm('grn', pick + gkInput('Quantity received', 'quantity', 'required inputmode="decimal"', 'text', v.quantity || '') +
    gkInput('Cost of one, before GST (₹)', 'unit', 'required inputmode="decimal"', 'text', v.unit || rate) +
    gkInput('Date received', 'day', `required max="${esc(localTodayIso())}"`, 'date', v.day || localTodayIso()) +
    gkInput('Delivery note number', 'reference', 'required maxlength="120"', 'text', v.reference || ''), 'Draft goods receipt') + '</div>';
}

function fdInvoice(s) {
  const ui = state.gk.ui;
  const scope = fdInvoiceScope(ui);
  const draft = ui.fdInvoiceDrafts?.[scope] || {};
  const busy = Boolean(ui.fdInvoiceSubmitting?.[scope]);
  const left = s.to_bill_paise;
  const rate = draft.gst ?? (s.supplier_gstin === false ? 0 : defaultGstRateBps());
  const heading = '<div class="money-subcard"><h3 class="money-subcard-title">2. Record supplier stock invoice</h3>';
  if (left === 0 && !draft.invoice) return heading + `<p class="muted">${s.receipts.length ? 'Everything received so far is billed.' : 'Receive goods first. Then enter their invoice here.'}</p></div>`;
  return heading + (ui.fdInvoiceErrors?.[scope] ? `<p class="field-error" id="fdInvoiceError" role="alert">${esc(ui.fdInvoiceErrors[scope])}</p>` : '') +
    `<p class="muted">${left ? `Received and not billed yet: <strong>${esc(gkRs(left))}</strong> before GST. ` : ''}Fill in every box. The invoice can be for all of the goods or a part. ` +
    `Due date and payment days fill each other; use 0 days when due on the invoice date.${s.supplier_gstin === false ? ' This supplier has no GSTIN, so no GST can be claimed.' : ''}</p>` +
    fdInvoiceForm(gkInput('Supplier invoice number', 'invoice', 'required maxlength="120"', 'text', draft.invoice || '') +
      gkInput('Amount before GST (₹)', 'amount', 'required inputmode="decimal"', 'text', draft.amount || '') +
      gkSelect('GST', 'gst', [...new Set([...gstRatesBps(), Number(rate)])].sort((a, b) => a - b).map(b => [b, `${b / 100}%`]), rate) +
      gkInput('Invoice date', 'bill_date', 'required', 'date', draft.bill_date || '') +
      gkInput('Payment terms (days)', 'terms', 'required inputmode="numeric"', 'text', draft.terms ?? (s.payment_terms_days == null ? '' : String(s.payment_terms_days))) +
      gkInput('Due date', 'due_date', 'required', 'date', draft.due_date || '') +
      `<p class="muted g-form-end" id="fdInvoiceTotal" role="status">${fdInvoiceTotal(draft.amount, rate)}</p>`, busy) + '</div>';
}

function fdInvoiceTotal(amount, rate) {
  const paise = gkPaise(amount);
  return paise ? `Invoice total with GST: ${esc(gkRs(paise + Math.floor((paise * Number(rate) + 5000) / 10000)))}` : '';
}

function fdIssue(s) {
  const v = fdKept(state.gk.ui, 'issue');
  const held = fdRows(s).filter(i => Number(i.available_quantity) > 0);
  const heading = '<div class="money-subcard"><h3 class="money-subcard-title">3. Issue material to site</h3>';
  if (s.items && !held.length) return heading + '<p class="muted">Nothing from this order is in stock now.</p></div>';
  const pick = held.length > 1
    ? gkSelect('Which item goes to site', 'po_line_id', held.map(i => [i.po_line_id, `${i.item} (${Number(i.available_quantity)} in hand)`]), v.po_line_id)
    : held.length ? `<p>${esc(held[0].item)}, ${Number(held[0].available_quantity)} in hand</p>` : '';
  return heading + gkForm('issue', pick + gkInput('Quantity issued to site', 'quantity', 'required inputmode="decimal"', 'text', v.quantity || '') +
    gkInput('Date sent', 'day', `required max="${esc(localTodayIso())}"`, 'date', v.day || localTodayIso()) +
    gkInput('Issue slip number', 'reference', 'required maxlength="120"', 'text', v.reference || ''), 'Draft material issue') + '</div>';
}

function fdHand() {
  const all = fdOverview(state.gk.ui);
  if (!all || !all.in_hand) return gkPanel('Stock in hand', '', gkWait(all));
  const value = all.in_hand.reduce((sum, i) => sum + Number(i.value_paise), 0);
  return gkPanel('Stock in hand', 'Material received on orders and not issued to site yet.', (value ? `<p><strong>${esc(gkRs(value))}</strong> of material, at what it cost before GST.</p>` : '') +
    gkStackTable(['Material', 'In hand', 'Cost', 'From'], all.in_hand.map(i => [esc(i.item), `<strong>${Number(i.quantity)}</strong>`, esc(gkRs(i.value_paise)),
      i.where.map(w => gkButton('open-order', `${w.po_number}${w.project ? `, ${w.project}` : ''} (${Number(w.quantity)})`, `data-id="${Number(w.po_id)}"`)).join(' ')]), 'Nothing in stock. Material shows here once you receive goods on an order.'));
}

function fdProject() {
  const ui = state.gk.ui;
  const projects = gkGet('fd:projects', () => api('/api/projects'));
  if (!Array.isArray(projects)) return gkPanel('Posted project costs', '', gkWait(projects));
  if (!projects.length) return '';
  if (!projects.some(p => p.id === ui.fdProject)) ui.fdProject = projects[0].id;
  const c = gkGet(`fd:cost:${ui.fdProject}`, () => api(`/api/finance-ledger/project-costs/${Number(ui.fdProject)}`));
  const result = c && c.entries
    ? `<p><strong>${esc(gkRs(c.posted_material_expense_net_paise))}</strong> spent on this project so far. Orders that are not billed yet, and stock not issued yet, are not counted.${c.truncated ? ' Showing the first 1,000 lines.' : ''}</p>` +
      gkStackTable(['Date', 'What', 'Kind of cost', 'Amount'], c.entries.slice(-50).reverse().map(e => [esc(e.date ? dayText(e.date) : ''), esc(e.what || ''), esc(e.account_name || e.account_code),
        (e.side === 'credit' ? '−' : '') + esc(gkRs(e.amount_paise))]), 'Nothing posted for this project yet.')
    : gkWait(c);
  return gkPanel('Posted project costs', 'What the books actually hold for a project.',
    `<div class="g-form">${gkSelect('Project', 'project', projects.map(p => [p.id, p.name]), ui.fdProject, 'data-gk-change="project"')}</div>` + result);
}

function fdPath() {
  const ui = state.gk.ui;
  const p = gkGet(`fd:path:${ui.fdEntity}`, () => api(`/api/finance-ledger/purchase-path/${Number(ui.fdEntity)}`));
  if (!p || p.gkError || p.how === undefined) return gkPanel('How purchases reach the books', '', gkWait(p));
  const now = p.path ? (FD_PATHS.find(x => x[0] === p.path) || [0, p.path])[1] : 'Not chosen yet';
  const form = isAdmin() ? gkForm('path', gkSelect('Use', 'path', FD_PATHS, p.path || 'bills'), 'Save choice') : '<p class="muted">Only the Admin can change this.</p>';
  return gkPanel('How purchases reach the books', 'One way per company, so a purchase is never counted twice.', `<p>Now: <strong>${esc(now)}</strong></p>` + form);
}

gkScreen('findetail', {
  title: 'Stock and purchases', roles: ['admin', 'accounts'], view: fdView,
  change: {
    company: el => Object.assign(state.gk.ui, {fdEntity: Number(el.value), fdBill: null}),
    vendor: el => Object.assign(state.gk.ui, {fdVendor: Number(el.value), fdOrder: null}),
    order: el => { state.gk.ui.fdOrder = Number(el.value); },
    project: el => { state.gk.ui.fdProject = Number(el.value); },
    'grn-item': el => {   // the cost of the item just chosen, as ordered
      const ui = state.gk.ui;
      const item = (state.gk.data[`fd:stock:${ui.fdOrder}`]?.value?.items || []).find(i => String(i.po_line_id) === el.value);
      fdKeep('grn', {...gkValues(el.form), unit: item ? String(Number(item.ordered_rate_paise) / 100) : ''});
    },
  },
  click: {bill: el => { state.gk.ui.fdBill = el.dataset.id; }, 'close-bill': () => { state.gk.ui.fdBill = null; },
    'open-order': el => {
      const ui = state.gk.ui;
      const order = (state.gk.data[`fd:orders:${ui.fdEntity}`]?.value?.orders || []).find(o => o.id === Number(el.dataset.id));
      if (order) Object.assign(ui, {fdSection: 'stock', fdVendor: order.supplier_id, fdOrder: order.id});
    },
    'undo-stock': async el => {
      const reason = await askReason(`Why undo this? ${el.dataset.what}. The books keep both entries.`, 'Send for approval');
      if (reason) await fdPropose('finance_reverse_bill', {[el.dataset.key]: Number(el.dataset.id), reason});
    }},
  submit: {
    grn: fdSubmit('grn', v => fdPropose('finance_goods_receipt', {po_id: state.gk.ui.fdOrder, quantity: fdQuantity(v.quantity, 'the quantity'),
      unit_cost_paise: fdMoney(v.unit, 'the cost of one'), receipt_date: v.day, receipt_reference: v.reference, idempotency_key: gkKey(), ...(v.po_line_id ? {po_line_id: Number(v.po_line_id)} : {})})),
    invbill: async form => {
      const v = gkValues(form);
      const ui = state.gk.ui;
      const scope = fdInvoiceScope(ui);
      ui.fdInvoiceDrafts ||= {};
      ui.fdInvoiceErrors ||= {};
      ui.fdInvoiceSubmitting ||= {};
      if (ui.fdInvoiceSubmitting[scope]) return;
      ui.fdInvoiceDrafts[scope] = v;
      delete ui.fdInvoiceErrors[scope];
      ui.fdInvoiceSubmitting[scope] = true;
      render();
      try {
        const paymentTerms = fdInvoiceTerms(v.terms, v.bill_date, v.due_date);
        const amountPaise = fdMoney(v.amount, 'the invoice amount');
        await fdInvoicePropose(scope, ui.fdOrder, {invoice_number: v.invoice, amount_paise: amountPaise, gst_rate_bps: Number(v.gst) || 0,
          bill_date: v.bill_date, due_date: v.due_date, payment_terms_days: paymentTerms, request_key: gkKey()});
        delete ui.fdInvoiceDrafts[scope];
        delete ui.fdInvoiceErrors[scope];
      } catch (error) {
        ui.fdInvoiceErrors[scope] = error.message;
        const field = /payment terms/i.test(error.message) ? 'terms' : /invoice amount/i.test(error.message) ? 'amount' :
          /due date/i.test(error.message) ? 'due_date' : /bill date|invoice date|both dates/i.test(error.message) ? 'bill_date' : null;
        if (field) setTimeout(() => {
          if (fdInvoiceScope(state.gk.ui) === scope) document.querySelector(`[data-gk-submit="invbill"] [name="${field}"]`)?.focus();
        }, 0);
      } finally {
        delete ui.fdInvoiceSubmitting[scope];
      }
    },
    issue: fdSubmit('issue', v => fdPropose('finance_material_issue', {po_id: state.gk.ui.fdOrder, quantity: fdQuantity(v.quantity, 'the quantity'),
      issue_date: v.day, issue_reference: v.reference, idempotency_key: gkKey(), ...(v.po_line_id ? {po_line_id: Number(v.po_line_id)} : {})})),
    enable: fdSubmit('enable', v => fdPropose('finance_enable_inventory', {entity_id: state.gk.ui.fdEntity, inventory_code: v.inventory_code, grni_code: v.grni_code})),
    path: async form => {
      const v = gkValues(form);
      if (!await askConfirm('Change how purchases reach the books for this company?', 'Save choice')) return;
      await api(`/api/finance-ledger/purchase-path/${Number(state.gk.ui.fdEntity)}`, {method: 'PUT', body: JSON.stringify({path: v.path})});
      gkForget('fd:path:');
      notify('Purchase path saved.');
    },
  },
});

document.addEventListener('input', event => {
  const ui = state.gk.ui;
  const scope = fdInvoiceScope(ui);
  const other = event.target.closest('form[data-gk-submit="grn"], form[data-gk-submit="issue"], form[data-gk-submit="enable"]');
  if (other && state.view === 'findetail') fdKeep(other.dataset.gkSubmit, gkValues(other));
  const form = event.target.closest('form[data-gk-submit="invbill"]');
  if (!form) return;
  ui.fdInvoiceDrafts ||= {};
  const typed = gkValues(form), filled = fdTermsFill(event.target.name, typed);
  for (const name of ['terms', 'due_date']) if (filled[name] !== typed[name]) {
    form.elements[name].value = filled[name];
    if (typeof fuClearError === 'function') fuClearError(form.elements[name]);
  }
  ui.fdInvoiceDrafts[scope] = filled;
  const total = form.querySelector('#fdInvoiceTotal');
  if (total) total.innerHTML = fdInvoiceTotal(filled.amount, filled.gst);
  if (ui.fdInvoiceErrors?.[scope]) {
    delete ui.fdInvoiceErrors[scope];
    document.getElementById('fdInvoiceError')?.remove();
  }
});

function claimsView() {
  const title = 'My claims';
  const heading = homeHeading(title, '');
  const c = gkGet('claims:mine', () => api('/api/reimbursements/mine'));
  if (!c || !c.claims) return heading + (c?.gkError
    ? '<p class="notice fail" role="alert">Your claims are unavailable. ' + gkButton('retry-claims', 'Try again') + '</p>' : gkWait(c));
  const h = gkGet('claims:history', () => api('/api/reimbursements/mine?include_history=true'));
  if (!h || h.gkError) {
    const historyState = h && h.gkError
      ? `<div class="notice warn" role="alert"><p>Payment history is unavailable.</p>${gkButton('retry-history', 'Try again')}</div>`
      : '<div class="loading" role="status">Loading payment history…</div>';
    const count = () => h && h.gkError ? 'Unavailable' : 'Loading…';
    return heading +
      `<div class="sense-kpi-grid"><div class="sense-kpi"><div class="sense-kpi-label">Owed to you (approved)</div><div class="sense-kpi-val">${esc(gkRs(c.owed_paise))}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Pending approval</div><div class="sense-kpi-val">${count()}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Paid back (recent)</div><div class="sense-kpi-val">${count()}</div></div></div>` +
      gkPanel('Approved — awaiting payout', '', gkTable(['Date', 'What for', 'Amount'], c.claims.map(x => [esc(dayText(x.date)), esc(x.note || ''), esc(gkRs(x.amount_paise))]), 'Nothing is owed to you right now.')) +
      gkPanel('Claim history', '', historyState);
  }
  const pending = h.pending || [];
  const rejected = h.rejected || [];
  const paid = h.paid || [];
  const pendingTotal = pending.reduce((s, x) => s + Number(x.amount_paise || 0), 0);
  const paidTotal = paid.reduce((s, x) => s + Number(x.amount_paise || 0), 0);
  return heading +
    `<div class="sense-kpi-grid">` +
    `<div class="sense-kpi"><div class="sense-kpi-label">Owed to you (approved)</div><div class="sense-kpi-val">${esc(gkRs(c.owed_paise))}</div></div>` +
    `<div class="sense-kpi"><div class="sense-kpi-label">Pending approval</div><div class="sense-kpi-val">${esc(gkRs(pendingTotal))}</div></div>` +
    `<div class="sense-kpi"><div class="sense-kpi-label">Paid back (recent)</div><div class="sense-kpi-val">${esc(gkRs(paidTotal))}</div></div>` +
    `</div>` +
    gkPanel('Approved — awaiting payout', '', gkTable(['Date', 'What for', 'Amount'], c.claims.map(x => [esc(dayText(x.date)), esc(x.note || ''), esc(gkRs(x.amount_paise))]), 'Nothing is owed to you right now.')) +
    gkPanel('Pending approval', '', gkTable(['Date', 'What for', 'Amount', 'Status'], pending.map(x => [esc(dayText(x.date)), esc(x.note || ''), esc(gkRs(x.amount_paise)), pill('Pending #' + Number(x.ticket_id), 'warn')]), 'No claims waiting for approval.')) +
    (rejected.length ? gkPanel('Returned / rejected', '', gkTable(['Date', 'What for', 'Amount', 'Reviewer note'], rejected.map(x => [esc(dayText(x.date)), esc(x.note || ''), esc(gkRs(x.amount_paise)), esc(x.reason || 'No note provided')]), '')) : '') +
    gkPanel('Paid history', '', gkTable(['Expense date', 'Paid on', 'What for', 'Amount'], paid.map(x => [esc(dayText(x.date)), esc(x.payment_date ? dayText(x.payment_date) : ""), esc(x.note || ''), esc(gkRs(x.amount_paise))]), 'No reimbursements paid yet.'));
}

gkScreen('myclaims', {title: 'My claims', view: claimsView,
  click: {'retry-history': () => gkForget('claims:history'), 'retry-claims': () => gkForget('claims:mine')},
});
