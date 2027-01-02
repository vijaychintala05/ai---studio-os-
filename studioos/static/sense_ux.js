'use strict';
/* SENSE STUDIOS — Ease-of-Use Flows Layer (Global + New, Slide-Over Drawers, Smart Supplier Auto-Fill,
   Immediate Review & Approve Sheet, and Zoho-style Quick Account / Client / Bill creation).
   Every write still opens an approval ticket (the AI/UI proposes, a person approves).
   Zero inline styles or inline event handlers (strict CSP). Loaded after nav.js. */

const SENSE_DRAWER = {open: false, kind: null, ticketId: null, generation: 0};
const SENSE_AI = {thinking: false, messages: []};

/* Everything a person can add, in one list: the + New menu, the search box and the phone's long-press sheet all read it.
   Only things that open a form belong here; pages are found in the menu. roles: a named list from the server; view: a screen the person must be able to open. */
const SENSE_NEW = [
  {group: 'Work', items: [
    {id: 'task-new', title: 'Task', roles: 'STAFF_WRITE_ROLES', words: 'to do job'},
    {id: 'site-report', title: 'Site report', roles: 'SITE_UPDATE_ROLES', words: 'daily update progress log'},
    {id: 'snag-new', title: 'Site snag', roles: 'WORK_ROLES', words: 'defect punch list problem fix issue site'},
    {id: 'expense-new', title: 'Site expense', roles: 'SITE_EXPENSE_ROLES', words: 'receipt cost cash'},
    {id: 'project-new', title: 'Project', roles: 'PROJECT_MANAGE_ROLES', words: 'job site studio'},
    {id: 'time-new', title: 'Time entry', roles: 'TIME_LOG_ROLES', view: 'mytime', words: 'hours timesheet log'},
    {id: 'leave-new', title: 'Leave request', view: 'leave', words: 'holiday off sick casual'},
    {id: 'person-new', title: 'Person', roles: 'ADMIN_ONLY', words: 'staff login user employee team'},
  ]},
  {group: 'Sales', items: [
    {id: 'quote-new', title: 'Quote', view: 'sales', sales: 'quote', words: 'estimate proposal'},
    {id: 'invoice-new', title: 'Invoice', view: 'sales', sales: 'invoice', words: 'tax bill client'},
    {id: 'receipt-new', title: 'Client payment', view: 'receipts', sales: 'receipt', words: 'receipt received money'},
    {id: 'credit-new', title: 'Credit note', view: 'sales', sales: 'credit', words: 'refund return'},
  ]},
  {group: 'Purchases', items: [
    {id: 'order-new', title: 'Purchase order', roles: 'ADMIN_ONLY', words: 'po supplier'},
    {id: 'bill', title: 'Supplier bill', roles: 'BOOKS_ROLES', words: 'purchase cost vendor'},
    {id: 'books-expense', title: 'Expense', roles: 'MONEY_WRITE_ROLES', words: 'cost receipt purchase'},
    {id: 'due', title: 'Supplier payment', roles: 'BOOKS_ROLES', words: 'pay bills due record payment'},
  ]},
  {group: 'Contacts and accounts', items: [
    {id: 'client', title: 'Client', roles: 'MONEY_WRITE_ROLES', words: 'customer contact'},
    {id: 'vendor', title: 'Supplier', roles: 'MONEY_WRITE_ROLES', words: 'vendor contact'},
    {id: 'account', title: 'Bank or ledger account', roles: 'BOOKS_ROLES', words: 'chart cash card'},
    {id: 'transfer', title: 'Money transfer', roles: 'BOOKS_ROLES', words: 'move bank cash'},
    {id: 'journal', title: 'Manual journal', roles: 'BOOKS_ROLES', words: 'debit credit adjustment'},
  ]},
];

function senseNewGroups() {
  const allowed = it => (!it.roles || roleIn(it.roles)) && (!it.view || navCanOpen(it.view));
  return roleIn('STAFF_WRITE_ROLES')
    ? SENSE_NEW.map(g => ({group: g.group, items: g.items.filter(allowed)})).filter(g => g.items.length) : [];
}

function senseRenderQuickMenu() {
  const menu = $('senseQuickNewMenu');
  const btn = $('senseQuickNewBtn');
  if (!menu || !btn) return;
  const groups = senseNewGroups();
  btn.hidden = !groups.length;
  if (btn.hidden) { menu.hidden = true; return; }
  menu.innerHTML = groups.map(g =>
    `<div class="sense-quick-set" role="group" aria-label="${esc(g.group)}"><div class="sense-quick-group" aria-hidden="true">${esc(g.group)}</div>` +
    g.items.map(it => `<button type="button" class="sense-quick-item" role="menuitem" data-sense-new="${esc(it.id)}">${esc(it.title)}</button>`).join('') +
    '</div>'
  ).join('');
}

function senseCloseQuickMenu() {
  const menu = $('senseQuickNewMenu');
  const btn = $('senseQuickNewBtn');
  if (menu) menu.hidden = true;
  if (btn) btn.setAttribute('aria-expanded', 'false');
}

function openSenseDrawer(title, subtitle, bodyHtml, footHtml = '', kind = null) {
  const drawer = $('senseDrawer');
  const scrim = $('senseDrawerScrim');
  if (!drawer || !scrim) return;
  SENSE_DRAWER.generation += 1;
  SENSE_DRAWER.open = true;
  SENSE_DRAWER.kind = kind;
  if (kind !== 'ask') SENSE_DRAWER.held = null;
  senseDrawerHeadButtons();
  drawer.classList.toggle('sense-drawer-ask', kind === 'ask');
  if (typeof uiSheetReset === 'function') uiSheetReset(kind === 'ask');          // on a phone it opens at its own height (the Ask panel opens full)
  senseDrawerLayout();
  $('senseDrawerTitle').textContent = title || 'StudioOS';
  $('senseDrawerSub').textContent = subtitle || '';
  $('senseDrawerBody').innerHTML = bodyHtml || '';
  const foot = $('senseDrawerFoot');
  if (foot) {
    foot.innerHTML = footHtml || '';
    foot.hidden = !footHtml;
  }
  scrim.hidden = false;
  drawer.hidden = false;
  requestAnimationFrame(() => {
    scrim.classList.add('open');
    drawer.classList.add('open');
    const focusable = drawer.querySelector('input:not([type="hidden"]), select, textarea, button:not(#senseDrawerClose)');
    if (focusable) focusable.focus();
  });
}

/* The right-hand panel shows one record or Ask Sensy, never both. Asking from a record sets the record aside, whole (what was typed in
   it included), and "Back to …" puts it back. */
const SENSE_RECORDS = ['mywork', 'task-detail'];
function senseDrawerHeadButtons() {
  const ask = $('senseDrawerAsk'), back = $('senseDrawerBack');
  if (ask) ask.hidden = !SENSE_RECORDS.includes(SENSE_DRAWER.kind);
  if (!back) return;
  const held = SENSE_DRAWER.kind === 'ask' ? SENSE_DRAWER.held : null;
  back.hidden = !held;
  back.textContent = held ? '‹ Back to ' + held.title : '';
}
function senseHoldRecord() {
  if (!SENSE_DRAWER.open || !SENSE_RECORDS.includes(SENSE_DRAWER.kind) || $('senseDrawerBody').querySelector('.loading')) return null;
  const set = el => { const f = document.createDocumentFragment(); f.append(...el.childNodes); return f; };
  return {kind: SENSE_DRAWER.kind, view: state.view, title: $('senseDrawerTitle').textContent, sub: $('senseDrawerSub').textContent, body: set($('senseDrawerBody')), foot: set($('senseDrawerFoot'))};
}
function senseBackToRecord() {
  const held = SENSE_DRAWER.held;
  if (!held) return;
  openSenseDrawer(held.title, held.sub, '', '', held.kind);
  $('senseDrawerBody').replaceChildren(held.body);
  const foot = $('senseDrawerFoot');
  foot.hidden = !held.foot.childNodes.length;
  foot.replaceChildren(held.foot);
}
document.addEventListener('click', e => {
  if (e.target.closest('#senseDrawerAsk')) senseOpenAskDrawer();
  else if (e.target.closest('#senseDrawerBack')) senseBackToRecord();
});

/* Close, Escape and a tap outside ask first when something was typed; a form that was sent closes without asking. */
function senseLeaveDrawer() {
  const form = document.querySelector('#senseDrawer form[data-edited]');
  if (SENSE_DRAWER.open && form && !confirm(form.id === 'bkBillForm' ? 'Discard your unsaved supplier bill?' : 'Discard what you typed?')) return false;
  if (SENSE_DRAWER.open) closeSenseDrawer();
  return true;
}

function closeSenseDrawer() {
  const drawer = $('senseDrawer');
  const scrim = $('senseDrawerScrim');
  if (!drawer || !scrim) return;
  if (SENSE_DRAWER.kind === 'ask') { state.cxAbout = null; state.cxTask = null; state.cxScreenOff = ''; }
  SENSE_DRAWER.open = false;
  SENSE_DRAWER.kind = null;
  SENSE_DRAWER.held = null;
  SENSE_DRAWER.ticketId = null;
  SENSE_DRAWER.review = null;
  senseDrawerLayout();
  scrim.classList.remove('open');
  drawer.classList.remove('open', 'sense-drawer-ask');
  setTimeout(() => {
    if (!SENSE_DRAWER.open) {
      scrim.hidden = true;
      drawer.hidden = true;
    }
  }, 240);
}

function senseClientFormHtml() {
  return `<form id="senseClientForm" data-request-key="${esc(formRequestKey())}"><div class="g-form">` + partyFieldsHtml('client') +
    `</div><div class="section-gap"><button type="submit" class="btn btn-primary">Send client for approval</button></div></form>`;
}

function senseAccountFormHtml(opts) {
  const companies = opts?.companies || [];
  if (!companies.length) return '<p class="muted">Set up a company first before adding an account.</p>';
  const entId = companies[0].id;
  // The same fields, labels and limits as the Chart of accounts form (account_fields.js); types come from the server.
  const parents = (opts.accounts || []).filter(a => Number(a.entity_id) === Number(entId)).map(a => ({id: a.id, label: accountName(a)}));
  return `<form id="senseAccountForm" data-request-key="${esc(formRequestKey())}"><div class="g-form">` +
    accountCreateFieldsHtml({types: opts.account_types, parents, companies}) +
    `</div><div class="section-gap"><button type="submit" class="btn btn-primary">Send account for approval</button></div></form>`;
}

// A form that lives far down a page: wait until the page has drawn it, then bring it to the top and start in its first box.
async function senseShowForm(selector) {
  const session = state.session, view = state.view;
  for (let i = 0; i < 50; i += 1) {
    const form = document.querySelector('#mainContent')?.querySelector(selector);
    if (state.session !== session || state.view !== view) return;
    if (form) {
      (form.closest('.panel') || form).scrollIntoView({block: 'start'});
      form.querySelector('input:not([type="hidden"]), select, textarea')?.focus({preventScroll: true});
      return;
    }
    await new Promise(done => setTimeout(done, 100));
  }
}

async function senseOpenAction(actionId) {
  senseCloseQuickMenu();
  const item = SENSE_NEW.flatMap(g => g.items).find(it => it.id === actionId);
  if (item && !senseNewGroups().some(g => g.items.includes(item))) return;
  // The project on screen is the default, then the one chosen at the top.
  const projectId = (state.view === 'project' && state.pp?.id) || state.scope?.project_id;
  if (actionId === 'books-expense') {
    if (typeof openBooksExpense === 'function') await openBooksExpense(projectId);
    return;
  }
  if (item?.sales) { salesStartNew(item.sales); return; }
  if (actionId === 'time-new' || actionId === 'leave-new') {
    if (actionId === 'leave-new') state.gk.ui.peLeaveSection = 'mine';
    switchView(item.view);
    await senseShowForm(actionId === 'leave-new' ? 'form[data-gk-submit="ask"]' : 'form[data-time-entry]');
    return;
  }
  if (actionId === 'order-new') { await openPurchaseOrder(); return; }
  if (actionId === 'snag-new') { await swSnagNew(projectId); return; }
  const entryType = {'task-new': 'task', 'project-new': 'project', 'site-report': 'site', 'expense-new': 'siteexpense', 'person-new': 'user'}[actionId];
  if (entryType) {
    await modal(entryType, projectId ? {projectId} : {});
    return;
  }
  if (['expenses', 'orders', 'bills', 'paid', 'contacts'].includes(actionId)) {   // full pages (moneylists.js)
    if (SENSE_DRAWER.open) closeSenseDrawer();
    switchView(actionId);
    return;
  }
  if (actionId === 'vendor') {
    openSenseDrawer('New supplier', 'GST treatment, PAN, TDS section, and bank details.', bkVendorFormHtml(), '', 'vendor');
    return;
  }
  if (actionId === 'client') {
    openSenseDrawer('New client', 'Client billing profile with GSTIN and payment terms.', senseClientFormHtml(), '', 'client');
    return;
  }
  if (actionId === 'bill') {
    openSenseDrawer('New supplier bill', 'What the supplier charged, with GST and TDS. It can be for a whole purchase order, a part of one, or none.', '<div class="loading">Loading bill form…</div>', '', 'bill');
    try {
      if (!state.bk.billOpts) state.bk.billOpts = await api('/api/books/bill-options');
      if (SENSE_DRAWER.open && SENSE_DRAWER.kind === 'bill') {
        $('senseDrawerBody').innerHTML = bkBillFormHtml();
      }
    } catch (err) {
      notify(err.message, true);
      closeSenseDrawer();
    }
    return;
  }
  if (actionId === 'due') {      // a page of its own (books.js), for every supplier
    if (SENSE_DRAWER.open) closeSenseDrawer();
    openBooksDue();
    return;
  }
  if (actionId === 'entries') {
    openSenseDrawer('Past journals & money moves', 'Posted manual journals and transfers. Reverse a wrong one; both entries stay in the ledger.', '<div class="loading">Loading entries…</div>', '', 'entries');
    try {
      const d = await api('/api/books/journals-and-transfers');
      if (SENSE_DRAWER.open && SENSE_DRAWER.kind === 'entries') $('senseDrawerBody').innerHTML = bkJournalsTransfersHtml(d);
    } catch (err) {
      notify(err.message, true);
      closeSenseDrawer();
    }
    return;
  }
  if (actionId === 'transfer' || actionId === 'journal' || actionId === 'account') {
    const titles = {
      transfer: ['Move money', 'Transfer between two bank or cash accounts.'],
      journal: ['Manual journal', 'Owner or accountant adjustment. Debits and credits must match.'],
      account: ['New account / bank', 'Add a bank, a credit card, or any other account your books need.'],
    };
    openSenseDrawer(titles[actionId][0], titles[actionId][1], '<div class="loading">Loading accounts…</div>', '', actionId);
    try {
      if (!state.bk.journalOpts) state.bk.journalOpts = await api('/api/books/journal-options');
      if (SENSE_DRAWER.open && SENSE_DRAWER.kind === actionId) {
        if (actionId === 'transfer') $('senseDrawerBody').innerHTML = bkTransferFormHtml();
        else if (actionId === 'journal') $('senseDrawerBody').innerHTML = bkManualJournalFormHtml();
        else $('senseDrawerBody').innerHTML = senseAccountFormHtml(state.bk.journalOpts);
      }
    } catch (err) {
      notify(err.message, true);
      closeSenseDrawer();
    }
  }
}

/* Every value being approved, in words: nobody should approve a change they cannot see. Money is in paise. */
function senseReviewRows(items) {
  const formatValue = (k, v) => {
    if (/_paise$/.test(k) && typeof v === 'number') return inr(v / 100);
    if (/_bps$/.test(k) && typeof v === 'number') return (v / 100).toFixed(v % 100 === 0 ? 0 : 2) + '%';
    if (typeof v === 'boolean') return v ? 'Yes' : 'No';
    if (typeof v === 'string' && /^[a-z]+(?:_[a-z]+)+$/.test(v)) return v.charAt(0).toUpperCase() + v.slice(1).replace(/_/g, ' ');
    if (Array.isArray(v)) {
      return v.map((row, idx) => {
        if (row && typeof row === 'object') {
          const desc = row.description || row.note || row.title || row.side || `Line ${idx + 1}`;
          const amt = typeof row.amount_paise === 'number' ? inr(row.amount_paise / 100)
            : typeof row.debit_paise === 'number' && row.debit_paise > 0 ? `Dr ${inr(row.debit_paise / 100)}`
            : typeof row.credit_paise === 'number' && row.credit_paise > 0 ? `Cr ${inr(row.credit_paise / 100)}`
            : typeof row.rate_paise === 'number' ? `${row.quantity || 1} × ${inr(row.rate_paise / 100)}` : '';
          return amt ? `${desc} (${amt})` : String(desc);
        }
        return String(row);
      }).join('; ');
    }
    return typeof v === 'object' ? JSON.stringify(v) : v;
  };
  const words = key => String(key).replace(/_paise$/, '').replace(/_bps$/, '').replace(/_id$/, '').replace(/_/g, ' ');
  const hidden = ['request_key', 'idempotency_key', 'receipt_ids'];   // files are shown as files below
  const year = yearBudgetFacts(items);
  if (year) return `<dt><strong>Change</strong></dt><dd><strong>Yearly budget</strong>${year}${items.map(approvalWarnings).join('')}</dd>`;
  return (items || []).map(it => {
    if (it.shared_review || it.facts?.length) {
      return `<dt><strong>Change</strong></dt><dd><strong>${esc(it.title)}</strong>${proposedValues(it, it.after)}${approvalFiles(it)}${approvalWarnings(it)}</dd>`;
    }
    const shown = it.display_values || {};
    // An id the server could not name ("bill 1", "paid through 3") means nothing to the reader, so it is left out.
    const fields = Object.entries(it.after || {}).filter(([k, v]) => !hidden.includes(k) && v !== null && v !== '' &&
      !(/(?:^|_)id$/.test(k) && shown[k] === undefined)).map(([k, v]) => {
      const value = shown[k] !== undefined ? shown[k] : formatValue(k, v);
      return `<dt>${esc(words(k))}</dt><dd>${esc(value)}</dd>`;
    }).join('');
    return `<dt><strong>Change</strong></dt><dd><strong>${esc(it.title || words(it.item_type || 'item'))}</strong></dd>${fields}` +
      (it.attachments?.length ? `<dt>files</dt><dd>${approvalFiles(it)}</dd>` : '');
  }).join('');
}

// The message a form has just shown, so that one request never leaves two.
function senseJustSaid() {
  return [...document.querySelectorAll('#toasts .toast:not(.error):not(.is-leaving)')].filter(node => Date.now() - Number(node.dataset.at || 0) < 4000).pop();
}
// How every form ends once its request is sent. Someone who may approve it now gets it to check in the side panel; everyone else gets
// one message that says it is waiting, with a button to see it.
async function senseOfferImmediateReview(ticketId, heading = 'Draft created') {
  if (!ticketId) return;
  let waiting = null;
  const now = state.session;
  try { waiting = await api(`/api/tickets/${Number(ticketId)}`); } catch (_) { /* the panel below says what happened */ }
  if (state.session !== now) return;
  const said = senseJustSaid();
  if (waiting && waiting.can_approve !== true) {
    const words = said?.querySelector('span')?.textContent || 'Sent for approval. It is not saved yet. Find it in Inbox → Waiting.';
    said?.remove();
    notify(words, false, null, typeof navCanOpen === 'function' && navCanOpen('tickets') ? {label: 'See it', run: () => openTicketReview(Number(ticketId))} : null);
    return;
  }
  said?.remove();
  SENSE_DRAWER.review = null;
  SENSE_DRAWER.ticketId = Number(ticketId);
  const session = state.session;
  const isCurrent = () => state.session === session && SENSE_DRAWER.open &&
    SENSE_DRAWER.kind === 'review' && SENSE_DRAWER.ticketId === Number(ticketId);
  openSenseDrawer(
    heading,
    'Check it before it is saved.',
    '<div class="loading">Loading approval preview…</div>',
    '',
    'review'
  );
  try {
    const ticket = waiting || await api(`/api/tickets/${Number(ticketId)}`);
    const items = ticket.items || [];
    const summaryRows = senseReviewRows(items);
    // Only offer to approve what the server says this person may approve, and what the sheet could show.
    const canDirectApprove = ticket.can_approve === true && summaryRows !== '';
    const approveBtn = canDirectApprove
      ? `<button type="button" class="btn btn-primary" data-sense-approve="${Number(ticketId)}">${reviewWorkItem(ticket) ? 'Approve the work' : 'Approve &amp; Post'}</button>` +
        `<button type="button" class="btn btn-secondary" data-sense-refuse="${Number(ticketId)}">${ticket.submitter_id === state.user?.id ? 'Take it back' : 'Say no'}</button>`
      : '';
    const body = `<div class="sense-review-box">` +
      `<div class="sense-review-kicker">${esc([ticketStatusWords(ticket.review_status || ticket.status || 'pending'), requestBy(ticket), 'Request #' + Number(ticketId)].filter(Boolean).join(' · '))}</div>` +
      `<p><strong>${esc(requestTitle(ticket))}</strong></p>` +
      (summaryRows ? `<dl class="sense-review-rows">${summaryRows}</dl>` : '') +
      (canDirectApprove ? changeChecksHtml(items.filter(item => item.status === 'pending')) : '') +
      `<p class="muted">${canDirectApprove ? 'You can approve and post this now, or leave it in the Inbox.' : 'Two-person rule: because you drafted this entry (or your role requires approval), the Owner or another approver will review it in Inbox.'}</p>` +
      `</div>`;
    const foot = `${approveBtn}<button type="button" class="btn btn-secondary" data-sense-goto-inbox="1">Open Inbox</button>` +
      `<button type="button" class="btn btn-secondary" data-sense-close="1">Done</button>`;
    if (isCurrent()) {
      SENSE_DRAWER.review = ticket;
      $('senseDrawerBody').innerHTML = body;
      const footEl = $('senseDrawerFoot');
      if (footEl) { footEl.innerHTML = foot; footEl.hidden = false; }
    }
  } catch (err) {
    if (isCurrent()) {
      $('senseDrawerBody').innerHTML = `<div class="sense-review-box"><p>Ticket #${Number(ticketId)} was created and sent to your Inbox.</p></div>`;
      const footEl = $('senseDrawerFoot');
      if (footEl) {
        footEl.innerHTML = `<button type="button" class="btn btn-secondary" data-sense-goto-inbox="1">Open Inbox</button><button type="button" class="btn btn-primary" data-sense-close="1">Done</button>`;
        footEl.hidden = false;
      }
    }
  }
}

// Smart Supplier Auto-Fill on #bkBillForm: selecting a supplier populates Payment Terms, Due Date, and Default TDS Section
function senseApplyVendorDefaults(form) {
  if (!form || !state.bk.billOpts?.vendors) return;
  const vid = Number(form.supplier_id?.value);
  const vendor = state.bk.billOpts.vendors.find(v => Number(v.id) === vid);
  if (!vendor) return;
  if (vendor.payment_terms_days != null && form.payment_terms_days) {
    form.payment_terms_days.value = String(vendor.payment_terms_days);
    const due = bkAddDays(form.bill_date?.value, vendor.payment_terms_days);
    if (due && form.due_date) form.due_date.value = due;
  }
  if (vendor.default_tds_section && form.tds_section) {
    form.tds_section.value = vendor.default_tds_section;
  }
}

// Run after the screen's render, including screens that do not call the base renderer.
const _senseUxRender = render;
render = function () {
  if (state.cxAbout && state.cxAbout.view !== state.view) state.cxAbout = null;      // they went to another screen
  _senseUxRender();
  senseRenderQuickMenu();
  senseRenderAskDrawer();
};

document.addEventListener('click', async e => {
  const qBtn = e.target.closest('#senseQuickNewBtn');
  if (qBtn) {
    const menu = $('senseQuickNewMenu');
    if (!menu) return;
    senseRenderQuickMenu();
    const opening = menu.hidden;
    menu.hidden = !opening;
    qBtn.setAttribute('aria-expanded', String(opening));
    if (opening) menu.querySelector('[role="menuitem"]')?.focus({preventScroll: true});
    return;
  }
  const qItem = e.target.closest('[data-sense-new]');
  if (qItem) {
    senseOpenAction(qItem.dataset.senseNew);
    return;
  }
  if (!e.target.closest('#senseQuickWrap')) senseCloseQuickMenu();

  if (e.target.closest('#senseDrawerClose') || e.target.closest('#senseDrawerScrim') || e.target.closest('[data-sense-close]')) {
    senseLeaveDrawer();
    return;
  }
  if (e.target.closest('[data-sense-goto-inbox]')) {
    const review = SENSE_DRAWER.review;
    state.ticketDetail = review && review.id === SENSE_DRAWER.ticketId ? review : null;
    state.ticketFilter = 'all';
    state.ticketPageOffset = 0;
    closeSenseDrawer();
    switchView('tickets');
    document.getElementById('ticketReview')?.scrollIntoView({block: 'start'});
    return;
  }
  const refuseBtn = e.target.closest('[data-sense-refuse]');
  if (refuseBtn) {
    const tid = Number(refuseBtn.dataset.senseRefuse), waiting = (SENSE_DRAWER.review?.items || []).filter(item => item.status === 'pending');
    const note = await askText('Why not? The person who asked sees this (optional).', '', 'Say no');
    if (note === null) return;
    refuseBtn.disabled = true;
    try {
      for (const item of waiting) await api(`/api/tickets/items/${Number(item.id)}/reject`, {method: 'POST', body: JSON.stringify({note})});
      document.querySelectorAll(`#toasts [data-pending-ticket="${tid}"]`).forEach(node => node.remove());
      notify('Refused. Nothing was saved.');
      closeSenseDrawer();
      await refreshAfterApproval();
    } catch (err) { notify(err.message, true); refuseBtn.disabled = false; }
    return;
  }
  const approveBtn = e.target.closest('[data-sense-approve]');
  if (approveBtn) {
    const tid = Number(approveBtn.dataset.senseApprove);
    const checks = [...document.querySelectorAll('#senseDrawerBody [name="change-check"]')];
    if (!changeChecksDone(checks)) return;
    approveBtn.disabled = true;
    try {
      const saved = await api(`/api/tickets/${tid}/approve-and-save`, {method: 'POST', body: JSON.stringify({confirmed: checks.map(check => check.value)})});
      await finishReviewedWork(await api(`/api/tickets/${tid}`));
      document.querySelectorAll(`#toasts [data-pending-ticket="${tid}"]`).forEach(node => node.remove());
      notify('Approved and saved.', false, null, savedNext(saved));
      closeSenseDrawer();
      state.bk.home = null;
      state.bk.billOpts = null;
      state.bk.journalOpts = null;
      state.home.data = null;
      if (state.rp) { state.rp.opts = null; state.rp.data = null; }
      if (state.sales) { state.sales.options = null; state.sales.books = {}; }
      if (state.gk) { state.gk.cache = {}; }
      if (state.g) { state.g.catalog = null; state.g.list = null; }
      if (state.wf) { state.wf.list = null; }
      if (state.cvd) { state.cvd.loaded = false; }
      if (state.nw) { state.nw.recycle = null; state.nw.views = null; }
      if (state.v) { state.v.home = null; }
      await refreshAfterApproval();
    } catch (err) {
      notify(err.message, true);
      approveBtn.disabled = false;
    }
    return;
  }
});

document.addEventListener('keydown', e => {
  const menu = $('senseQuickNewMenu');
  if (menu && !menu.hidden && menu.contains(e.target)) {
    const items = [...menu.querySelectorAll('[role="menuitem"]')];
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const next = items.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1);
      items[(next + items.length) % items.length]?.focus();
      return;
    }
    if (e.key === 'Escape') {
      e.preventDefault();
      senseCloseQuickMenu();
      $('senseQuickNewBtn')?.focus();
      return;
    }
  }
  if (e.key === 'Escape' && !e.defaultPrevented && !$('dpSheet')) {
    senseCloseQuickMenu();
    senseLeaveDrawer();
  }
});

document.addEventListener('input', e => {
  // Words typed to search or to ask StudioOS are not a form to be saved.
  const form = SENSE_DRAWER.kind === 'ask' || e.target.type === 'search' ? null : e.target.closest('#senseDrawer form');
  if (form) form.dataset.edited = 'true';
});

document.addEventListener('change', e => {
  const billForm = e.target.closest('#bkBillForm');
  if (billForm && e.target.name === 'supplier_id') {
    senseApplyVendorDefaults(billForm);
    return;
  }
  const accForm = e.target.closest('#senseAccountForm');
  if (accForm && e.target.name === 'entity_id' && state.bk.journalOpts) {
    const entId = Number(accForm.entity_id.value);
    const parents = (state.bk.journalOpts.accounts || []).filter(a => Number(a.entity_id) === entId);
    accForm.parent_id.innerHTML = accountParentOptions(parents.map(a => ({id: a.id, label: accountName(a)})));
  }
});

document.addEventListener('submit', async e => {
  const cForm = e.target.closest('#senseClientForm');
  if (cForm) {
    e.preventDefault();
    const gstError = typeof partyGstinMissing === 'function' ? partyGstinMissing(partyFormValues(cForm, 'client')) : '';
    if (gstError) { notify(gstError, true); return; }
    const btn = cForm.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    try {
      const res = await api('/api/books/clients', {
        method: 'POST',
        body: JSON.stringify({
          ...partyFormValues(cForm, 'client'),
          payment_terms_days: Number(cForm.payment_terms_days.value || defaultTermsDays()),
          request_key: cForm.dataset.requestKey || formRequestKey(),
        }),
      });
      notify(`Client draft #${res.ticket_id} sent for approval.`);
      await senseOfferImmediateReview(res.ticket_id, 'Client draft ready');
      refresh();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
    return;
  }
  const aForm = e.target.closest('#senseAccountForm');
  if (aForm) {
    e.preventDefault();
    const btn = aForm.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    try {
      const codeProblem = accountCodeProblem(aForm.code.value, 'new');
      if (codeProblem) throw new Error(codeProblem);
      const res = await api('/api/books/accounts', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: Number(aForm.entity_id.value),
          account_type: aForm.account_type.value,
          name: aForm.name.value.trim(),
          code: aForm.code.value.trim(),
          masked_identifier: aForm.masked_identifier ? aForm.masked_identifier.value.trim() : '',
          parent_id: aForm.parent_id.value ? Number(aForm.parent_id.value) : null,
          description: aForm.description.value.trim(),
          is_group: aForm.is_group ? aForm.is_group.value === 'true' : false,
          request_key: aForm.dataset.requestKey || formRequestKey(),
        }),
      });
      notify(`Account draft #${res.ticket_id} sent for approval.`);
      state.bk.journalOpts = null;
      await senseOfferImmediateReview(res.ticket_id, 'Account draft ready');
      refresh();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
    return;
  }
  const aiForm = e.target.closest('#senseAiDrawerForm');
  if (aiForm) {
    e.preventDefault();
    const text = String(aiForm.message?.value || '').trim();
    if (!text || SENSE_AI.thinking) return;
    aiForm.message.value = '';
    await senseSendAiDrawerMessage(text);
  }
});

// ------------------------------------------------------------------ Right-side Ask Sensy drawer

function senseAiDrawerBodyHtml() {
  return typeof assistant === 'function' ? assistant() : '';
}

function senseDrawerLayout() {
  const drawer = $('senseDrawer');
  const docked = SENSE_DRAWER.kind === 'ask' && window.matchMedia('(min-width: 1440px)').matches;
  drawer.setAttribute('aria-modal', String(!docked));
  drawer.classList.toggle('ask-wide', Boolean(SENSE_AI.wide && docked));
}

if (typeof window !== 'undefined' && window.matchMedia) {
  window.matchMedia('(min-width: 1440px)').addEventListener('change', () => {
    if (SENSE_DRAWER.open) senseDrawerLayout();
  });
}

document.addEventListener('click', event => {
  const toggle = event.target.closest('[data-ask-width]');
  if (!toggle) return;
  SENSE_AI.wide = !SENSE_AI.wide;
  toggle.textContent = SENSE_AI.wide ? 'Narrower' : 'Wider';
  senseDrawerLayout();
});

function senseOpenAskDrawer() {
  // If already on the full-screen Assistant view, focus it instead of rendering a duplicate #chatInput inside the drawer.
  if (state.view === 'assistant') {
    if (SENSE_DRAWER.open && SENSE_DRAWER.kind === 'ask') closeSenseDrawer();
    const inp = $('chatInput');
    if (inp) inp.focus();
    return;
  }
  // Renders the unified full-view Chat component (which posts to /api/chat) inside the side drawer.
  const foot = `<button type="button" class="btn btn-secondary btn-sm" data-sense-full-chat="1">Open full view</button>
    <button type="button" class="btn btn-secondary btn-sm" data-ask-width>${SENSE_AI.wide ? 'Narrower' : 'Wider'}</button>`;
  // A form being filled in is not swapped away without asking; a record is kept for "Back to".
  if (SENSE_DRAWER.open && SENSE_DRAWER.kind === 'task-detail') state.cxTask = {id: tpState.activeTaskId, view: state.view};
  const held = SENSE_DRAWER.held || senseHoldRecord();
  if (!held && SENSE_DRAWER.open && SENSE_DRAWER.kind !== 'ask' && !senseLeaveDrawer()) return;
  SENSE_DRAWER.held = held;
  openSenseDrawer('Ask Sensy', 'Drafts require approval before anything is saved.', senseAiDrawerBodyHtml(), foot, 'ask');
  if (typeof state.scope?.name === 'string' && state.scope.name) {
    $('senseDrawerSub').textContent = state.scope.name + ' · Drafts require approval.';
  }
  if (typeof afterChatRender === 'function') afterChatRender();
}

async function senseSendAiDrawerMessage(text) {
  const clean = String(text || '').trim();
  if (!clean) return;
  if (typeof sendChat === 'function') await sendChat(clean);
}

function senseRenderAskDrawer() {
  if (!SENSE_DRAWER.open || SENSE_DRAWER.kind !== 'ask') return;
  if (state.view === 'assistant') {
    closeSenseDrawer();
    return;
  }
  const body = $('senseDrawerBody');
  if (!body) return;
  const focusedInput = body.querySelector('#chatInput:focus');
  const caret = focusedInput?.selectionStart;
  const place = state.keepScroll ? $('chatMessages')?.scrollTop : 0;
  body.innerHTML = senseAiDrawerBodyHtml();
  if (typeof afterChatRender === 'function') afterChatRender();
  if (place) $('chatMessages')?.scrollTo({top: place, behavior: 'instant'});
  if (!focusedInput) return;
  const input = body.querySelector('#chatInput');
  if (!input) return;
  input.focus();
  if (caret != null) input.setSelectionRange(caret, caret);
}

// ------------------------------------------------------------------ Approvals as a decision inbox
/* The Approvals tab answers one question: what needs my decision, and why. Ideas from affectUI's Decision Inbox and approval gates
   and Beautiful UI's one-at-a-time ApprovalCard (no code copied). Every decision still goes through the existing review buttons in
   the change request (the checks, the fingerprint and the second-person rule stay exactly as they are); this only orders, explains
   and steps through what is waiting. Requests you can decide come first, then ones sent back, then ones waiting on someone else. */
const DI_FLAG_WORDS = [[/possible_duplicate|near_match_existing/, 'Check for a duplicate'], [/unusually_high_amount|amount_from_file/, 'Check the amount'],
  [/low_confidence|ambiguous_project/, 'Check the details']];
function diKind(t) {
  const type = String(t.items?.[0]?.item_type || '');
  if (/payment|advance|topup|reimburse/.test(type)) return ['payment', 'Money'];
  if (/^finance_|bill|expense|invoice|journal|transfer/.test(type)) return ['bill', 'Money'];
  if (/task|time_|timer|leave/.test(type)) return ['task', 'Work'];
  if (/project|member/.test(type)) return ['projects', 'Project'];
  if (/document|file/.test(type)) return ['sheet', 'File'];
  return ['draft', 'Change'];
}
function diLane(t) {
  if (t.can_approve === true || t.can_commit === true) return 'ready';
  if ((t.items || []).some(i => i.status === 'returned')) return 'returned';
  return 'waiting';
}
function diOrder(rows) {
  const rank = {ready: 0, returned: 1, waiting: 2};
  return rows.map((t, i) => ({t, i})).sort((a, b) => rank[diLane(a.t)] - rank[diLane(b.t)] || a.i - b.i).map(x => x.t);
}
// The specifics that tell one request from the next: its amount and its own note (from the proposed values, never invented).
function diWhat(item) {
  const a = item?.after || {};
  const paise = [a.amount_paise, a.total_paise].find(v => Number.isInteger(v));
  const note = [a.note, a.description, a.title, a.name].find(v => typeof v === 'string' && v.trim()) || '';
  return {amount: paise !== undefined && typeof paiseText === 'function' ? paiseText(paise) : '', note: note.trim()};
}
function diRow(t, activeId) {
  const lane = diLane(t), [glyph, kindWord] = diKind(t);
  const items = t.items || [], first = items[0] || {};
  const what = diWhat(first);
  const title = requestTitle(t);
  const sub = [requestBy(t), what.note].filter(Boolean).join(' · ');
  const flags = items.flatMap(i => i.flags || []).join(' ').toLowerCase();
  const checks = DI_FLAG_WORDS.filter(([re]) => re.test(flags)).map(([, w]) => `<span class="di-chip di-chip-warn">${icon('attention', 12)}${esc(w)}</span>`).join('');
  const laneChip = lane === 'ready' ? `<span class="di-chip di-chip-ok">${icon('check', 12)}Ready for you</span>`
    : lane === 'returned' ? `<span class="di-chip di-chip-info">${icon('history', 12)}Sent back for a fix</span>`
    : `<span class="di-chip">${icon('locked', 12)}${esc(plainChangeCopy(t.reason || 'Waiting on another reviewer'))}</span>`;
  const mine = state.user && t.submitter_id === state.user.id ? '<span class="di-mine">You started this</span>' : '';
  return `<button type="button" class="di-row di-${lane}${activeId === t.id ? ' active' : ''}" data-action="open-ticket" data-id="${Number(t.id)}" aria-current="${activeId === t.id}">` +
    `<span class="di-tile di-tile-${glyph}" aria-hidden="true">${icon(glyph, 18)}</span>` +
    `<span class="di-main"><span class="di-top"><span class="di-title">${esc(title)}</span><span class="di-age">${esc(time(t.created_at))}</span></span>` +
    `<span class="di-sum">${esc(sub)}</span>` +
    `<span class="di-chips"><span class="sr-only">${esc(kindWord)}, change request #${Number(t.id)}. </span>${laneChip}${checks}${mine}</span></span></button>`;
}
function diHead(rows) {
  const all = Number(state.workQueue?.waiting_tickets) || 0;      // the same number as the Inbox tab; a long list comes a page at a time
  const ready = rows.filter(t => diLane(t) === 'ready').length, back = rows.filter(t => diLane(t) === 'returned').length, wait = rows.length - ready - back;
  const words = ready ? `${ready === 1 ? 'needs' : 'need'} your decision` : rows.length ? 'Nothing needs your decision right now' : 'All clear';
  const meter = typeof homeSegs === 'function' && rows.length
    ? homeSegs([[ready, 'hm-ok'], [back, 'hm-soon'], [wait, 'hm-later']], `${ready} ready for you, ${back} sent back, ${wait} waiting on someone else`) : '';
  const key = (cls, text) => `<span class="di-legend-item"><span class="di-key di-key-${cls}"></span>${text}</span>`;
  const legend = rows.length ? `<span class="di-legend">${key('ok', `${ready} ready`)}${key('info', `${back} sent back`)}${key('muted', `${wait} waiting on others`)}</span>` : '';
  const count = ready ? (typeof uiDigits === 'function' ? uiDigits(ready, 'di-ready') : String(ready)) + ' ' : '';
  return `<header class="di-head${ready ? '' : ' is-clear'}"><div class="di-headline" aria-live="polite">${icon(ready ? 'attention' : 'done', 20)}<strong>${count}${esc(words)}${all > rows.length ? ` on this page, ${all} waiting in all` : ''}</strong></div>` +
    `${meter ? `<div class="di-meter">${meter}${legend}</div>` : ''}</header>`;
}
// "Request 2 of 5" above the open request, with Previous and Next (also J and K on a keyboard).
function diStepper(rows, id) {
  const at = rows.findIndex(t => t.id === id);
  if (at < 0 || rows.length < 2) return '';
  return `<nav class="di-step" aria-label="Step through waiting requests"><span class="di-step-count">Request ${uiDigitsOr(at + 1, 'di-step')} of ${rows.length}</span>` +
    `<span class="di-step-keys" aria-hidden="true"><kbd>K</kbd><kbd>J</kbd></span>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-di-step="-1" ${at === 0 ? 'disabled' : ''}>Previous</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-di-step="1" ${at === rows.length - 1 ? 'disabled' : ''}>Next</button></nav>`;
}
function uiDigitsOr(n, key) { return typeof uiDigits === 'function' ? uiDigits(n, key) : String(n); }
// The row just decided says so for a moment, then folds away (affectUI's Decision Inbox): state.diDone = {id, word}.
function diDoneRow() {
  const d = state.diDone;
  return d ? `<div class="di-row di-done" role="status">${icon('check', 18)}<span>Change request #${Number(d.id)}: ${esc(d.word)}</span></div>` : '';
}
function senseDecisionInbox(rows, {loading, loadFailed, activeId}) {
  const ordered = diOrder(rows);
  const list = loadFailed ? empty('◇', 'Could not load requests', 'Refresh data to try again.')
    : loading ? (typeof uiSkeleton === 'function' ? uiSkeleton(3, 'Loading requests…') : '<p class="muted" role="status">Loading requests…</p>')
    : ordered.length || state.diDone ? diDoneRow() + ordered.map(t => diRow(t, activeId)).join('')
    : empty('✓', 'Nothing is waiting for you', 'Requests that need your decision appear here.');
  const detail = state.ticketDetail ? diStepper(ordered, state.ticketDetail.id) + ticketDetail(state.ticketDetail)
    : ordered.length ? `<section class="panel di-pick"><div class="panel-body">${empty('◇', 'Open the first request', 'Choose a request from the list, or press J to start with the first one.')}</div></section>` : '';
  return head('Approvals', 'What needs your decision, and why. Requests you can decide are first.') +
    (loading || loadFailed ? '' : diHead(ordered)) +
    `<div class="sense-split di-split${state.ticketDetail ? ' has-open' : ''}"><div class="sense-split-left di-list">${list}${loading || loadFailed ? '' : diPager(rows.length)}</div><div class="sense-split-right">${detail}</div></div>`;
}
// The server sends the waiting requests a page at a time (DECISION_PAGE). Only when there is more than one page does this show.
function diPager(shown) {
  const offset = state.ticketPageOffset || 0, size = typeof DECISION_PAGE === 'number' ? DECISION_PAGE : 200;
  const total = Number(state.workQueue?.waiting_tickets) || 0;
  const more = shown >= size || total > offset + shown;
  if (!offset && !more) return '';
  const range = shown ? `${offset + 1}–${offset + shown}${total ? ` of ${total}` : ''}` : '0';
  return `<div class="g-actions ticket-pager di-pager"><button type="button" class="btn btn-secondary btn-sm" data-action="ticket-page" data-offset="${Math.max(0, offset - size)}"${offset ? '' : ' disabled'}>Newer</button>` +
    `<span class="muted">Showing ${range}</span><button type="button" class="btn btn-secondary btn-sm" data-action="ticket-page" data-offset="${offset + size}"${more ? '' : ' disabled'}>Older</button></div>`;
}
async function diOpen(id) {
  const gen = state.session;
  try {
    const t = await api('/api/tickets/' + Number(id));
    if (gen !== state.session || state.view !== 'approvals') return;
    state.ticketDetail = t;
    render();
    // Side by side, keep the chosen row in view; on a phone the request sits under the list, so go to it.
    const stacked = document.querySelector('.di-split') && getComputedStyle(document.querySelector('.di-split')).gridTemplateColumns.split(' ').length < 2;
    (stacked ? document.querySelector('.di-step') || document.getElementById('ticketReview') : document.querySelector('.di-row.active'))
      ?.scrollIntoView({block: stacked ? 'start' : 'nearest', behavior: typeof uiReducedMotion === 'function' && uiReducedMotion() ? 'auto' : 'smooth'});
  } catch (err) { notify(err.message, true); }
}
function diWaitingRows() {
  return diOrder((state.tickets || []).filter(t => !['committed', 'rejected', 'replaced', 'reversed'].includes(t.review_status || t.status)));
}
function diMove(step) {
  const rows = diWaitingRows();
  if (!rows.length) return;
  const at = rows.findIndex(t => t.id === state.ticketDetail?.id);
  const next = rows[Math.min(rows.length - 1, Math.max(0, at < 0 ? 0 : at + step))];
  if (next && next.id !== state.ticketDetail?.id) diOpen(next.id);
}
// Called by app.js after a review is saved. On Approvals, the decided request confirms briefly, folds away and the next one opens.
function senseAfterDecision(id) {
  if (state.view !== 'approvals') return;
  const stillWaiting = diWaitingRows().some(t => t.id === id);
  if (stillWaiting) return;                                  // more to decide inside this request: stay on it
  const word = state.ticketDetail?.id === id ? ticketStatusWords(state.ticketDetail.review_status || state.ticketDetail.status) : 'decided';
  state.diDone = {id, word};
  render();
  setTimeout(() => {
    if (state.diDone?.id !== id) return;
    state.diDone = null;
    const next = diWaitingRows().find(t => diLane(t) === 'ready') || diWaitingRows()[0];
    if (next && state.view === 'approvals') diOpen(next.id); else render();
  }, typeof uiReducedMotion === 'function' && uiReducedMotion() ? 300 : 1100);
}
document.addEventListener('click', e => {
  const step = e.target.closest('[data-di-step]');
  if (step) diMove(Number(step.dataset.diStep));
});
document.addEventListener('keydown', e => {
  if (state.view !== 'approvals' || state.ov || e.ctrlKey || e.metaKey || e.altKey) return;
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '') || document.activeElement?.isContentEditable) return;
  if (document.querySelector('dialog[open]') || (typeof SENSE_DRAWER !== 'undefined' && SENSE_DRAWER.open)) return;
  if (e.key === 'j' || e.key === 'J') { e.preventDefault(); diMove(1); }
  else if (e.key === 'k' || e.key === 'K') { e.preventDefault(); diMove(-1); }
});

async function inboxFind(words) {
  if ((state.ticketWords || '') === words) return;
  Object.assign(state, {ticketWords: words, ticketPageOffset: 0, ticketDetail: null});
  await refresh();
  const box = document.querySelector('#inboxFind input');
  if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
}
document.addEventListener('submit', e => { if (e.target.id === 'inboxFind') { e.preventDefault(); inboxFind(e.target.elements.q.value.trim()); } });
document.addEventListener('search', e => { if (e.target.closest?.('#inboxFind') && !e.target.value) inboxFind(''); });      // the box's own cross

// ------------------------------------------------------------------ Split-Pane Approvals Inbox
if (typeof tickets === 'function') {
  tickets = function () {
    const filter = state.ticketFilter || 'all';
    const pageKey = ticketPageKey();
    const loading = state.loadedTicketPage !== pageKey;
    const loadFailed = (state.refreshFailed || []).includes(pageKey);
    const allRows = loading ? [] : (state.tickets || []);
    const offset = state.ticketPageOffset || 0;
    const approvalsPage = state.view === 'approvals';   // Approvals shows only what waits for a decision; Change requests keeps the whole history
    const filtered = allRows.filter(t => {
      const status = t.review_status || t.status;
      if (approvalsPage) return !['committed', 'rejected', 'replaced', 'reversed'].includes(status);
      if (filter === 'approved') return status === 'committed';
      if (filter === 'rejected') return ['rejected', 'replaced', 'reversed'].includes(status);
      return true;
    });
    const activeId = state.ticketDetail?.id;
    if (approvalsPage) return senseDecisionInbox(filtered, {loading, loadFailed, activeId});
    const filters = `<div class="sense-filter-bar" role="tablist" aria-label="Filter change requests">` +
      [['all', 'All'], ['pending', `Waiting (${state.workQueue?.waiting_tickets || 0})`], ['approved', 'Saved'], ['rejected', 'Rejected or undone']].map(([k, l]) =>
        `<button type="button" class="sense-filter-pill${filter === k ? ' active' : ''}" data-sense-tfilter="${k}">${esc(l)}</button>`
      ).join('') + `</div><form class="sbar sbar-in" id="inboxFind" role="search"><label class="sb-search">${icon('search', 14)}<input type="search" name="q" maxlength="80" placeholder="Find by project, client, person, number or words" aria-label="Find a request" value="${esc(state.ticketWords || '')}"></label><button type="submit" class="btn btn-secondary btn-sm">Find</button></form>`;
    const queue = filtered.length
      ? filtered.map(t => {
          const status = t.review_status || t.status;
          const tone = ticketTone(status);
          return `<button type="button" class="sense-queue-item${activeId === t.id ? ' active' : ''}" data-action="open-ticket" data-id="${t.id}">` +
            `<div class="sense-queue-top"><span class="sense-queue-title">${esc(requestTitle(t))}</span>${pill(ticketStatusWords(status), tone)}</div>` +
            `<div class="sense-queue-meta">${esc([requestBy(t), time(t.created_at), 'Request #' + Number(t.id)].filter(Boolean).join(' · '))}</div></button>`;
        }).join('')
      : loadFailed ? empty('◇', 'Could not load change requests', 'Refresh data to try again.')
      : loading ? '<p class="muted" role="status">Loading change requests…</p>'
      : empty('◇', 'No matching requests', 'Change requests for this filter appear here.');
    const rightPane = state.ticketDetail
      ? ticketDetail(state.ticketDetail)
      : !filtered.length ? '' : `<section class="panel"><div class="panel-body">${empty('◇', 'Select a change request', 'Choose a request from the list to review its details and available actions.')}</div></section>`;
    const rangeText = allRows.length ? `Showing ${offset + 1}–${offset + allRows.length}` : 'Showing 0';
    return head('Change requests', 'Every proposed change, waiting or done. Review side by side and approve what is ready.') + filters +
      `<div class="sense-split${state.ticketDetail ? ' has-open' : ''}"><div class="sense-split-left">${queue}` +
      `<div class="g-actions ticket-pager"><button class="btn btn-secondary btn-sm" data-action="ticket-page" data-offset="${Math.max(0, offset - 100)}" ${offset === 0 ? 'disabled' : ''}>Newer</button>` +
      `<span class="muted">${rangeText}</span><button class="btn btn-secondary btn-sm" data-action="ticket-page" data-offset="${offset + 100}" ${allRows.length < 100 ? 'disabled' : ''}>Older</button></div>` +
      `</div><div class="sense-split-right">${rightPane}</div></div>`;
  };
}

// Intercept topbar Ask button to open Right-Side 5-Orb AI Drawer instead of navigating away
document.addEventListener('click', e => {
  const ask = e.target.closest('#askBtn');
  if (ask && state.view !== 'assistant') {
    e.preventDefault();
    e.stopImmediatePropagation();
    senseOpenAskDrawer();
    return;
  }
}, true);

document.addEventListener('click', async e => {
  const tf = e.target.closest('[data-sense-tfilter]');
  if (tf) {
    const previous = ticketPageKey();
    state.ticketFilter = tf.dataset.senseTfilter;
    state.ticketPageOffset = 0;
    state.ticketDetail = null;
    render();
    if (ticketPageKey() !== previous) await refresh();
    return;
  }
  const op = e.target.closest('[data-sense-open-party]');
  if (op) { closeSenseDrawer(); openParty(Number(op.dataset.senseOpenParty)); return; }
  const fillChip = e.target.closest('[data-sense-ai-fill]');
  if (fillChip) {
    const inp = $('senseAiInput');
    if (inp) { inp.value = fillChip.dataset.senseAiFill; inp.focus(); }
    return;
  }
  const chip = e.target.closest('[data-sense-ai-chip]');
  if (chip) { senseSendAiDrawerMessage(chip.dataset.senseAiChip); return; }
  const rev = e.target.closest('[data-sense-review-ticket]');
  if (rev) { senseOfferImmediateReview(Number(rev.dataset.senseReviewTicket), 'AI Draft ready'); return; }
  if (e.target.closest('[data-sense-full-chat]')) {
    const about = cxOnScreen(), task = cxTaskId();           // what is open goes along to the full chat
    closeSenseDrawer();
    state.cxTask = task ? {id: task, view: 'assistant'} : null;
    state.cxAbout = about ? {...about, view: 'assistant'} : null;
    switchView('assistant');
  }
});

