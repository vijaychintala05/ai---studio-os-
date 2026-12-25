'use strict';
/* Money -> Stock and purchases: one supplier bill in detail, posted costs of a project, stock on a purchase order
   (receive, bill, issue to site) and the company's purchase path. Home -> My claims: your own out-of-pocket claims.
   Stock actions start from a chosen order, so nobody types record numbers. Loaded after gapkit.js. */

const FD_PATHS = [['bills', 'Purchase orders and supplier bills'], ['text', 'Typed entries in the chat']];
const FD_EVIDENCE = 'Entered on the Bills and stock screen; check the delivery or invoice papers before approving.';

const fdPropose = (kind, data) => gkDraft('/api/finance-ledger/proposals', {kind, data, evidence: FD_EVIDENCE});
const fdInvoiceScope = ui => `${Number(ui.fdEntity) || 0}:${Number(ui.fdVendor) || 0}:${Number(ui.fdOrder) || 0}`;

function fdInvoiceForm(fields, busy) {
  const controls = busy ? fields.replace(/<input\b/g, '<input disabled') : fields;
  return `<form class="g-form" data-gk-submit="invbill" aria-busy="${busy}">${controls}<div><button type="submit" class="btn btn-primary btn-sm"${busy ? ' disabled' : ''}>${busy ? 'Drafting…' : 'Draft stock invoice'}</button></div></form>`;
}

async function fdInvoicePropose(scope, data) {
  const result = await api('/api/finance-ledger/proposals', {
    method: 'POST', body: JSON.stringify({kind: 'finance_inventory_bill', data, evidence: FD_EVIDENCE}),
  });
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

function fdWhole(raw, what) {
  if (!/^\d{1,9}$/.test(String(raw).trim()) || Number(raw) <= 0) throw new Error(`Give ${what} as a whole number above zero.`);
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
    gkSections('fdSection', [['bills', 'Supplier bills', fdBills], ['stock', 'Stock on orders', fdStock],
      ['costs', 'Project costs', fdProject], ['path', 'Purchase path', fdPath]]);
}

function fdBills() {
  const ui = state.gk.ui;
  const pay = gkGet(`fd:pay:${ui.fdEntity}`, () => api(`/api/finance-ledger/payables/${Number(ui.fdEntity)}`));
  let list = gkWait(pay);
  if (pay && pay.bills) {
    list = gkTable(['Invoice', 'Amount', 'Still owed', 'Action'], pay.bills.map(b => [esc(b.invoice_number) + (b.reversed ? ' ' + pill('Reversed', 'warn') : ''),
      `<span class="num">${esc(gkRs(b.gross_paise))}</span>`, `<span class="num">${esc(gkRs(b.outstanding_paise))}</span>`,
      gkButton('bill', ui.fdBill === Number(b.bill_id) ? 'Viewing' : 'Details', `data-id="${Number(b.bill_id)}" aria-pressed="${ui.fdBill === Number(b.bill_id)}"`, ui.fdBill === Number(b.bill_id))]), 'No supplier bill from a purchase order yet.');
  }
  let detail = '';
  if (ui.fdBill) {
    const b = gkGet(`fd:bill:${ui.fdBill}`, () => api(`/api/finance-ledger/bills/${Number(ui.fdBill)}`));
    detail = b && b.bill_id
      ? `<div class="money-subcard"><div class="money-toolbar"><h3 class="money-subcard-title">Supplier bill #${Number(b.bill_id)}</h3>${gkButton('close-bill', 'Close')}</div>` +
        gkTable(['Bill', 'Value'], [['Bill date', esc(b.bill_date ? dayText(b.bill_date) : 'Not recorded')], ['Due', esc(b.due_date ? dayText(b.due_date) : 'Not recorded')],
        ['Amount', esc(gkRs(b.amount_paise))], ['Still owed', esc(gkRs(b.outstanding_paise))], ['Purchase order', `#${Number(b.po_id)}`],
        ['Posted in the books as', `journal ${Number(b.posted_journal_id)}`]], '') +
        `<p class="muted">Its documents are under Money → Attachments (supplier bill #${Number(b.bill_id)}).</p></div>`
      : gkWait(b);
  }
  return gkPanel('Supplier bills', 'From purchase orders.', list + detail);
}

function fdStock() {
  const ui = state.gk.ui;
  const opts = gkGet('fd:options', () => api('/api/sales/options'));
  if (!opts || !opts.vendors) return gkPanel('Stock on purchase orders', '', gkWait(opts));
  if (!opts.vendors.length) return gkPanel('Stock on purchase orders', '', '<p class="muted">No supplier yet.</p>');
  if (!opts.vendors.some(v => v.id === ui.fdVendor)) ui.fdVendor = opts.vendors[0].id;
  const party = gkGet(`fd:party:${ui.fdVendor}`, () => api(`/api/books/parties/${Number(ui.fdVendor)}`));
  const orders = party && party.orders ? party.orders : null;
  let body = `<div class="g-form">${gkSelect('Supplier', 'vendor', opts.vendors.map(v => [v.id, v.name]), ui.fdVendor, 'data-gk-change="vendor"')}`;
  if (!orders) return gkPanel('Stock on purchase orders', '', body + '</div>' + gkWait(party));
  if (!orders.some(o => o.id === ui.fdOrder)) ui.fdOrder = orders.length ? orders[orders.length - 1].id : null;
  body += orders.length ? gkSelect('Purchase order (last 10)', 'order', orders.map(o => [o.id, `${o.po_number} · ${gkRs(o.amount_paise)}`]), ui.fdOrder, 'data-gk-change="order"') + '</div>' : '</div><p class="muted">No purchase order for this supplier.</p>';
  if (ui.fdOrder) {
    const s = gkGet(`fd:stock:${ui.fdOrder}`, () => api(`/api/finance-ledger/inventory/po/${Number(ui.fdOrder)}`));
    if (!s || !s.receipts) body += gkWait(s);
    else {
      body += gkTable(['Received', 'Quantity', 'Value'], s.receipts.map(r => ['Received', Number(r.quantity), esc(gkRs(r.value_paise))])
        .concat(s.issues.map(i => ['Issued to site', Number(i.quantity), esc(gkRs(i.value_paise))])), 'Nothing received on this order yet.');
      if (s.stock_tracking === false) body += `<div class="notice warn" id="fdStockOff"><strong>Stock tracking is switched off for this company.</strong> <span>Goods received, stock invoices and issues to site need it. ` +
        `${isAdmin() ? 'Switch it on below.' : 'Ask the owner to switch it on here.'} Without it, enter what you buy as a supplier bill.</span></div>`;
      else {
      body += `<div class="money-subcard"><h3 class="money-subcard-title">1. Receive goods (GRN)</h3>` +
        gkForm('grn', gkInput('Quantity received', 'quantity', 'required inputmode="numeric"') + gkInput('Cost of one (₹)', 'unit', 'required inputmode="decimal"') +
        gkInput('Delivery note number', 'reference', 'required maxlength="120"'), 'Draft goods receipt') + '</div>';
      body += `<div class="money-subcard"><h3 class="money-subcard-title">2. Record supplier stock invoice</h3>` +
        (ui.fdInvoiceErrors?.[fdInvoiceScope(ui)] ? `<p class="muted" id="fdInvoiceError" role="alert">${esc(ui.fdInvoiceErrors[fdInvoiceScope(ui)])}</p>` : '') +
        `<p class="muted">Fill in every box. Payment terms are whole days from invoice date to due date; use 0 when due on the invoice date.</p>` +
        (() => {
          const scope = fdInvoiceScope(ui);
          const draft = ui.fdInvoiceDrafts?.[scope] || {};
          const busy = Boolean(ui.fdInvoiceSubmitting?.[scope]);
          return fdInvoiceForm(gkInput('Supplier invoice number', 'invoice', 'required maxlength="120"', 'text', draft.invoice || '') +
            gkInput('Invoice amount (₹)', 'amount', 'required inputmode="decimal"', 'text', draft.amount || '') +
            gkInput('Invoice date', 'bill_date', 'required', 'date', draft.bill_date || '') +
            gkInput('Due date', 'due_date', 'required', 'date', draft.due_date || '') +
            gkInput('Payment terms (days)', 'terms', 'required inputmode="numeric"', 'text', draft.terms || ''), busy);
        })() + '</div>';
      body += `<div class="money-subcard"><h3 class="money-subcard-title">3. Issue material to site</h3>` +
        gkForm('issue', gkInput('Quantity issued to site', 'quantity', 'required inputmode="numeric"') + gkInput('Issue slip number', 'reference', 'required maxlength="120"'), 'Draft material issue') + '</div>';
      }
    }
  }
  const enable = isAdmin() ? `<div class="money-subcard"><h3 class="money-subcard-title">Switch stock tracking on</h3><p class="muted">Do this once for the company. It needs an account for stock you hold, and one for goods that came before their bill.</p>` +
    gkForm('enable', gkInput('Stock account code', 'inventory_code', 'required maxlength="20" placeholder="1400"') +
    gkInput('Goods-received-not-billed account code', 'grni_code', 'required maxlength="20" placeholder="2200"'), 'Draft: turn stock tracking on') + '</div>' : '';
  return gkPanel('Stock on purchase orders', 'Receive goods, record the invoice, issue material to site.', body + enable);
}

function fdProject() {
  const ui = state.gk.ui;
  const projects = gkGet('fd:projects', () => api('/api/projects'));
  if (!Array.isArray(projects)) return gkPanel('Posted project costs', '', gkWait(projects));
  if (!projects.length) return '';
  if (!projects.some(p => p.id === ui.fdProject)) ui.fdProject = projects[0].id;
  const c = gkGet(`fd:cost:${ui.fdProject}`, () => api(`/api/finance-ledger/project-costs/${Number(ui.fdProject)}`));
  const result = c && c.entries
    ? `<p><strong>${esc(gkRs(c.posted_material_expense_net_paise))}</strong> posted as expense. ${esc(c.basis)}${c.truncated ? ' Showing the first 1,000 lines.' : ''}</p>` +
      gkTable(['Journal', 'Account', 'Amount'], c.entries.slice(-50).reverse().map(e => [Number(e.journal_id), esc(e.account_code), (e.side === 'credit' ? '−' : '') + esc(gkRs(e.amount_paise))]), 'Nothing posted for this project yet.')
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
  },
  click: {bill: el => { state.gk.ui.fdBill = Number(el.dataset.id); }, 'close-bill': () => { state.gk.ui.fdBill = null; }},
  submit: {
    grn: async form => { const v = gkValues(form); await fdPropose('finance_goods_receipt', {po_id: state.gk.ui.fdOrder, quantity: fdWhole(v.quantity, 'the quantity'),
      unit_cost_paise: fdMoney(v.unit, 'the cost of one'), receipt_reference: v.reference, idempotency_key: gkKey()}); },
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
        await fdInvoicePropose(scope, {po_id: ui.fdOrder, invoice_number: v.invoice, amount_paise: amountPaise,
          bill_date: v.bill_date, due_date: v.due_date, payment_terms_days: paymentTerms});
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
    issue: async form => { const v = gkValues(form); await fdPropose('finance_material_issue', {po_id: state.gk.ui.fdOrder, quantity: fdWhole(v.quantity, 'the quantity'),
      issue_reference: v.reference, idempotency_key: gkKey()}); },
    enable: async form => { const v = gkValues(form); await fdPropose('finance_enable_inventory', {entity_id: state.gk.ui.fdEntity, inventory_code: v.inventory_code, grni_code: v.grni_code}); },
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
  const form = event.target.closest('form[data-gk-submit="invbill"]');
  if (!form) return;
  ui.fdInvoiceDrafts ||= {};
  ui.fdInvoiceDrafts[scope] = gkValues(form);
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
