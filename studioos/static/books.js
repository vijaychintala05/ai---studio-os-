'use strict';
/* Every draft says the same thing: not saved yet, and where to find it, as the rest of the app does (app.js). */
const bkSent = what => `${what} sent for approval. It is not saved yet. Find it in Inbox → Waiting.`;
const bkDay = typeof dayText === 'function' ? dayText : day => String(day ?? '');   // dates as people read them (app.js)
/* StudioOS Books home and Party page (App Flows map). Books home (owner and accounts): what is owed to suppliers, how old it is, bank
   balances, closed months and payments not yet matched to the bank. The Party page: one supplier or client, with amounts shown only to
   roles that may see them. Read-only; every change is still a ticket. No inline styles (strict CSP). Loaded after app.js. */

Object.assign(state, {bk: {home: null, party: null, partyId: null, activePanel: null, billOpts: null, billPrefillVendor: null, dueData: null, dueCompanyId: null, dueFilterVendor: null, journalOpts: null}});

const bkRs = paiseText;
const BK_AGE = {not_due: 'Not due yet', current: '1 to 30 days late', days_31_60: '31 to 60 days late', days_61_90: '61 to 90 days late', over_90: 'Over 90 days late'};

// Where an unpaid bill stands against its due date, in words.
function bkDueText(b) {
  if (b.reversed) return 'Reversed';               // undone, not paid
  if (Number(b.owed_paise) <= 0) return 'Paid';
  const late = Number(b.days_overdue);
  if (!Number.isFinite(late)) return `${Number(b.age_days)} d old`;
  if (late < 0) return `Due in ${-late} d`;
  return late === 0 ? 'Due today' : `${late} d late`;
}

function bkLoadHome() { return api('/api/books/home'); }
// The contact page for the chosen period, so a supplier's statement of account covers it.
function bkPartyUrl(id, suffix = '') {
  const params = new URLSearchParams();
  if (state.bk.partyFrom) params.set('date_from', state.bk.partyFrom);
  if (state.bk.partyTo) params.set('date_to', state.bk.partyTo);
  const query = params.toString();
  return `/api/books/parties/${Number(id)}${suffix}${query ? '?' + query : ''}`;
}
function bkLoadParty(id) { return api(bkPartyUrl(id)); }

async function bkLoad(view, partyId = null) {
  const book = state.bk;
  if (book.loading?.view === view && book.loading.partyId === partyId) return;
  const request = {view, partyId};
  book.loading = request;
  const current = () => state.bk === book && book.loading === request && state.view === view &&
    (view === 'books' || book.partyId === partyId);
  let result;
  try {
    result = await (view === 'books' ? bkLoadHome() : bkLoadParty(partyId));
  } catch (error) {
    if (!current()) return;
    book.loading = null;
    notify(error.message, true);
    if (view === 'party') {
      book.partyId = null;
      book.party = null;
      switchView('books');
      return;
    }
    book.home = {companies: [], note: ''};
    render();
    return;
  }
  if (!current()) return;
  book.loading = null;
  if (view === 'books') book.home = result;
  else book.party = result;
  render();
}

function bkAgeing(a) {
  const peak = Math.max(1, ...Object.keys(BK_AGE).map(k => Number(a?.[k] || 0)));
  return `<div class="v-tiles bk-age">${Object.keys(BK_AGE).map(k => {
    const val = Number(a?.[k] || 0);
    const tone = k === 'over_90' && val > 0 ? ' is-alert' : k === 'days_61_90' && val > 0 ? ' is-warn' : '';
    return `<div class="v-tile${tone}"><div class="v-tile-value">${esc(bkRs(val))}</div><progress aria-label="${esc(BK_AGE[k])}" max="${peak}" value="${Math.max(0,val)}"></progress><div class="v-tile-label">${esc(BK_AGE[k])}</div></div>`;
  }).join('')}</div>`;
}

function bkCompanyProjects(projects, label = 'Projects') {
  if (!projects?.length) return '';
  const rows = projects.map(p => '<tr><td><button type="button" class="cx-link" data-project-open="'+Number(p.id)+'">'+esc(p.name)+
    '</button></td><td class="num">'+esc(p.budget_undecided||p.budget_paise==null?'Not decided':bkRs(p.budget_paise))+'</td><td class="num">'+esc(bkRs(p.cost_to_date_paise))+
    (p.budget_paise > 0 && !p.budget_undecided ? `<progress aria-label="Budget used for ${esc(p.name)}" max="${Number(p.budget_paise)}" value="${Math.max(0,Number(p.cost_to_date_paise))}"></progress>${Math.round(p.cost_to_date_paise*100/p.budget_paise)}%` : '')+'</td></tr>').join('');
  return '<h3 class="w-sub">'+esc(label)+'</h3><div class="w-table-wrap"><table class="w-table">'+
    '<thead><tr><th scope="col">Project</th><th scope="col" class="num">Budget</th><th scope="col" class="num">Cost to date</th></tr></thead><tbody>'+rows+'</tbody></table></div>';
}
function bkCostBars(months, count) {
  const rows = months.slice(-count);
  const high = Math.max(0, ...rows.map(r => r.paise));
  const low = Math.min(0, ...rows.map(r => r.paise));
  const scale = 96 / (high - low || 1);
  const zero = high * scale + 2;
  const total = rows.reduce((sum, r) => sum + r.paise, 0);
  const bars = rows.map(r => {
    const label = new Date(r.month + '-01T00:00:00Z').toLocaleDateString('en-GB', {month:'short', year:'numeric', timeZone:'UTC'});
    const value = esc(label + ' · ' + bkRs(r.paise));
    const height = Math.abs(r.paise) * scale;
    return `<button type="button" aria-label="${value}" aria-pressed="false" title="${value}">
      <svg aria-hidden="true" viewBox="0 0 40 100" preserveAspectRatio="none">
        <rect x="0" y="${zero}" width="40" height="1" class="bk-zero"/>
        <rect x="6" width="28" rx="3" y="${r.paise > 0 ? zero-height : zero}" height="${height}" class="${r.paise < 0 ? 'bk-negative' : 'bk-positive'}"/>
      </svg><span>${esc(label.split(' ')[0])}</span></button>`;
  }).join('');
  const summary = rows.length ? `Period total · ${esc(bkRs(total))}` : 'No expense history';
  return `<output class="bk-readout" data-total="${summary}">${summary}</output>
    <div class="bk-bars">${bars}</div>
    <small>Includes supplier bill costs. GST in tax accounts is separate.</small>`;
}

function bkDueRing(ageing) {
  const buckets = Object.entries(BK_AGE).map(([key, label]) => ({key,label,value:Number(ageing?.[key] || 0)}));
  const total = buckets.reduce((sum,b) => sum + b.value, 0);
  const overdue = total - buckets[0].value;
  let offset = 0;
  const arcs = buckets.map(b => {
    const length = total ? 100 * b.value / total : 0;
    const arc = `<circle class="bk-${b.key}" cx="60" cy="60" r="51" pathLength="100"
      stroke-dasharray="${length} 100" stroke-dashoffset="${-offset}"/>`;
    offset += length;
    return length ? arc : '';
  }).join('');
  return `<div class="bk-age-chart"><div class="bk-ring">
    <svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="51"/>${arcs}</svg>
    <span>Overdue<strong>${esc(bkRs(overdue))}</strong></span></div>
    <ul>${buckets.map(b=>`<li><i class="bk-${b.key}"></i>${esc(b.label)}<b>${esc(bkRs(b.value))}</b></li>`).join('')}</ul></div>`;
}

function bkMetric(symbol, label, value, detail, target) {
  const glyph = typeof icon === 'function' ? icon(symbol,20) : '';
  return `<button type="button" ${target} class="bk-metric"><span><i>${glyph}</i>${label}</span>
    <strong>${esc(bkRs(value))}</strong><small>${detail}</small></button>`;
}

document.addEventListener('click', event => {
  const bar = event.target.closest('.bk-bars button');
  if (!bar) return;
  const chart = bar.closest('.bk-history');
  const readout = chart.querySelector('output');
  const selected = bar.getAttribute('aria-pressed') !== 'true';
  chart.querySelectorAll('.bk-bars button').forEach(b => b.setAttribute('aria-pressed', String(selected && b === bar)));
  readout.textContent = selected ? bar.getAttribute('aria-label') : readout.dataset.total;
});

document.addEventListener('change', event => {
  if (!event.target.matches('[data-cost-period]')) return;
  const panel = event.target.closest('.bk-history');
  const company = state.bk.home?.companies.find(c => Number(c.entity_id) === Number(panel.dataset.company));
  if (company) panel.querySelector('.bk-plot').innerHTML = bkCostBars(company.monthly_costs, Number(event.target.value));
});

function bkHomeView() {
  if (!roleIn('BOOKS_ROLES')) return head('Books', 'Books are for the owner and accounts.');
  if (!state.bk.home) {
    bkLoad('books');
    return head('Books', 'What is owed, what is in the bank.') + '<div class="loading">Loading…</div>';
  }
  const h = state.bk.home;
  const projectId = state.scope?.project_id;
  const scoped = projects => projectId ? (projects||[]).filter(p=>Number(p.id)===Number(projectId)) : projects;
  const cards = h.companies.map(c => {
    const cash = c.cash || [];
    const accountCount = c.banks.length + cash.length;
    const totalBankPaise = [...c.banks, ...cash].reduce((sum, b) => sum + Number(b.balance_paise || 0), 0);
    const cashRows = cash.map(a => `<tr><td>${esc(a.name)} <span class="muted">Cash</span></td><td class="num">${esc(bkRs(a.balance_paise))}</td></tr>`).join('');
    const banks = c.banks.map(b => `<tr><td>${esc(b.name)} <span class="muted">${esc(b.masked)}</span></td><td class="num">${esc(bkRs(b.balance_paise))}</td></tr>`).join('');
    const owed = c.owed_by_supplier.map(s => `<tr><td><button type="button" class="cx-link" data-bk="party" data-id="${Number(s.party_id)}">${esc(s.name || 'Supplier ' + s.party_id)}</button></td><td class="num">${esc(bkRs(s.owed_paise))}</td></tr>`).join('');
    const unmatchedCount = Number(c.unmatched_payments?.count || 0);
    const unmatchedPaise = Number(c.unmatched_payments?.paise || 0);
    const closedPills = c.closed_months.length
      ? `<span class="money-pill-list">${c.closed_months.map(m => pill(m, 'good')).join('')}</span>`
      : '<span class="muted">none yet</span>';
    const invoices = Number(c.open_invoices || 0);
    const bills = Number(c.open_bills || 0);
    return `<section class="bk-company"><header><h2>${esc(c.name)}</h2><span>${esc(bkDay(h.date))}</span></header>
      <div class="bk-summary">
        ${bkMetric('books','Bank &amp; cash',totalBankPaise,accountCount + (accountCount === 1 ? ' account' : ' accounts'),'data-view="bankfeed"')}
        ${bkMetric('payment','Clients owe you',c.receivable_paise,invoices + (invoices === 1 ? ' unpaid invoice' : ' unpaid invoices'),`data-bk-invoices="${Number(c.entity_id)}"`)}
        ${bkMetric('bill','Open supplier bills',c.payable_paise,bills + (bills === 1 ? ' unpaid bill' : ' unpaid bills'),'data-sense-new="bills"')}
        ${bkMetric('reconcile','Unmatched payments',unmatchedPaise,unmatchedCount + (unmatchedCount === 1 ? ' payment' : ' payments') + ' to match','data-view="bankfeed"')}
      </div>
      <div class="bk-widgets">
        <section class="bk-history" data-company="${Number(c.entity_id)}">
          <header><h3>Monthly expenses</h3><select data-cost-period aria-label="Expense period">
          <option value="6">6 months</option><option value="12">12 months</option></select></header>
          <div class="bk-plot">${bkCostBars(c.monthly_costs || [], 6)}</div>
          <footer>Net posted expense costs · All time <b>${esc(bkRs(c.posted_expense_paise))}</b></footer>
        </section>
        <section><header><h3>Supplier bill ageing</h3></header>
          ${bkDueRing(c.ageing)}
          <footer>${bkCreditBalanceHtml(c.payable_paise, c.available_supplier_credit_paise)}</footer>
        </section>
      </div>` +
      `<div class="money-split-grid">` +
      `<div class="money-split-col"><div class="w-sub">Bank and cash accounts</div>${banks || cashRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Account</th><th scope="col" class="num">Balance</th></tr></thead><tbody>${banks}${cashRows}</tbody></table></div>` : ''}${banks ? '' : '<p class="muted">No bank account yet. Add one so payments and receipts have somewhere to go.</p><button type="button" class="btn btn-secondary btn-sm" data-sense-new="account">+ Add a bank account</button>'}</div>` +
      `<div class="money-split-col"><div class="w-sub">Owed, by supplier</div>${owed ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Supplier</th><th scope="col" class="num">Owed</th></tr></thead><tbody>${owed}</tbody></table></div>` : '<p class="muted">Nothing owed.</p>'}</div>` +
      `</div>` +
      bkCompanyProjects(scoped(c.projects),projectId?'Selected project':'Projects') +
      `<div class="money-foot-row"><div class="muted">Closed months: ${closedPills}</div>` +
      (unmatchedCount > 0 ? `<button type="button" class="btn btn-secondary btn-sm" data-view="bankfeed">Match ${unmatchedCount} in Bank feed →</button>` : `<span class="muted">All supplier payments matched to bank.</span>`) +
      `</div></section>`;
  }).join('');
  const off = cards ? '' : ' disabled aria-disabled="true"';   // nothing to act on until a company is set up
  const ap = state.bk.activePanel;
  const moreOpen = ['vendor', 'transfer', 'journal'].includes(ap) ? ' open' : '';
  // The Money tabs above already reach Sales, Reports, Bank feed and Accounting, so Books does not repeat them as a second row.
  const addBillBtn = `<div class="money-action-bar" role="toolbar" aria-label="Books quick actions">` +
    `<button type="button" class="btn btn-accent" data-sense-new="bill" aria-pressed="${ap === 'bill'}"${off}>+ Supplier bill</button>` +
    `<button type="button" class="btn btn-secondary" data-sense-new="due" aria-pressed="${ap === 'due'}"${off}>Bills due &amp; Pay</button>` +
    `<button type="button" class="btn btn-secondary" data-sense-new="bills"${off}>All bills</button>` +
    `<button type="button" class="btn btn-secondary" data-sense-new="expenses"${off}>Expenses</button>` +
    `<button type="button" class="btn btn-secondary" data-sense-new="contacts">Contacts</button>` +
    `<details class="money-more"${moreOpen}><summary class="btn btn-secondary">More</summary><div class="money-more-menu">` +
    `<button type="button" class="btn btn-secondary btn-sm" data-sense-new="paid"${off}>Payments made</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-bk="open-vendor-credit"${off}>+ Supplier credit</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-sense-new="vendor" aria-pressed="${ap === 'vendor'}"${off}>+ New supplier</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-sense-new="client"${off}>+ New client</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-sense-new="account"${off}>+ New account</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-sense-new="transfer" aria-pressed="${ap === 'transfer'}"${off}>Move money</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-sense-new="journal" aria-pressed="${ap === 'journal'}"${off}>Manual journal</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-sense-new="entries"${off}>Past journals &amp; moves</button>` +
    `</div></details></div>` +
    (ap === 'vendor' ? bkVendorFormHtml() : ap === 'bill' ? bkBillFormHtml() : ap === 'due' ? bkBillsDueHtml() : ap === 'transfer' ? bkTransferFormHtml() : ap === 'journal' ? bkManualJournalFormHtml() : '');
  return head('Books', projectId ? 'The project table shows the selected project. The company summary covers all projects.' : 'What is owed, what is in the bank, and which months are closed.') + addBillBtn + (cards || empty('₹', 'Set up your company first', 'Set up a company and chart of accounts in Accounting and setup.') + '<div class="section-gap"><button type="button" class="btn btn-primary" data-view="ledger">Open Accounting &amp; setup</button></div>') + bkCompanyProjects(scoped(h.projects_without_company), 'Projects waiting for a company') + `<p class="muted">${esc(h.note)}</p>`;
}

function bkCreditBalanceHtml(owed, credit) {
  return `<div>Available supplier credit: ${esc(bkRs(credit || 0))}</div>` +
    `<div>Net after supplier credits: ${esc(bkRs(owed - (credit || 0)))}</div>`;
}

function bkDueCreditForm(bill, today) {
  const notes = bill.supplier_credits;
  const options = notes.map(note =>
    `<option value="${Number(note.id)}" data-remaining="${Number(note.unused_paise)}" data-date="${esc(note.note_date)}">` +
    `${esc(note.note_number)} · ${esc(bkRs(note.unused_paise))} available</option>`).join('');
  const available = Number(bill.available_payment_paise ?? bill.owed_paise);
  const amount = Math.min(notes[0].unused_paise, available);
  const floor = [bill.bill_date, notes[0].note_date].sort().pop();
  return `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Apply supplier credit to ${esc(bill.invoice_number)}</div></div>` +
    `<div class="panel-body"><form id="bkApplySourceForm" data-due-bill="${Number(bill.bill_id)}" data-owed="${Number(bill.owed_paise)}" ` +
    `data-available="${available}" data-bill-date="${esc(bill.bill_date)}" data-request-key="${esc(formRequestKey())}">` +
    `<div class="g-form"><label class="g-field"><span>Credit note</span><select name="credit_id" class="form-input">${options}</select></label>` +
    `<label class="g-field"><span>Credit to apply (₹)</span><input name="amount" class="form-input" inputmode="decimal" value="${(amount / 100).toFixed(2)}" required></label>` +
    `<label class="g-field"><span>Date applied</span><input name="allocation_date" type="date" class="form-input" min="${esc(floor)}" ` +
    `max="${esc(today)}" value="${esc(today)}" required></label></div>` +
    `<p class="muted" data-bk-credit-preview aria-live="polite"></p><p role="alert" data-bk-credit-error></p>` +
    `<p class="muted">Once the credit is approved, reopen Bills due &amp; Pay to record the remaining payment.</p>` +
    `<div class="row-actions"><button type="submit" class="btn btn-primary">Send credit for approval</button>` +
    `<button type="button" class="btn btn-secondary" data-bk-due-credit-cancel>Cancel</button></div></form></div></section>`;
}

function bkUpdateCreditPreview(form, resetAmount = false) {
  const note = form.credit_id.selectedOptions[0];
  const remaining = Number(note.dataset.remaining);
  const max = Math.min(remaining, Number(form.dataset.available));
  if (resetAmount) {
    form.amount.value = (max / 100).toFixed(2);
    form.allocation_date.min = [form.dataset.billDate, note.dataset.date].sort().pop();
    if (form.allocation_date.value < form.allocation_date.min) form.allocation_date.value = form.allocation_date.min;
  }
  const amount = bkParsePaise(form.amount.value);
  const valid = bkAmountOk(form.amount.value) && amount > 0 && amount <= max;
  form.querySelector('[data-bk-credit-preview]').textContent = valid
    ? `${bkRs(amount)} credit to apply · ${bkRs(Number(form.dataset.owed) - amount)} left on the bill · ${bkRs(remaining - amount)} credit left`
    : `Enter a credit amount up to ${bkRs(max)}.`;
  form.querySelector('[data-bk-credit-error]').textContent = '';
  form.querySelector('button[type="submit"]').disabled = !valid;
}

function bkDueGroupHtml(title, rows) {
  if (!rows.length) return '';
  const trs = rows.map(r => {
    const late = r.days_late > 0 ? ' ' + pill(`${Number(r.days_late)} days late`, 'critical') : '';
    const due = r.due_date ? `due ${esc(bkDay(r.due_date))}` : 'no due date';
    const available = Number(r.available_payment_paise ?? r.owed_paise);
    const pending = r.pending_payment_paise ? `<div class="muted">${esc(bkRs(r.pending_payment_paise))} awaiting approval</div>` : '';
    const disabled = available > 0 ? '' : ' disabled';
    const label = `${r.supplier_name || 'Supplier'} ${r.invoice_number}`;
    const credit = (r.supplier_credits || []).reduce((total, note) => total + Number(note.unused_paise), 0);
    const creditAction = credit && available > 0 && BK_WRITE_ROLES.includes(state.user?.role)
      ? `<div class="row-actions"><span>${esc(bkRs(credit))} supplier credit available</span> ` +
        `<button type="button" class="btn btn-secondary btn-sm" data-bk-due-credit="${Number(r.bill_id)}" aria-label="Apply credit to ${esc(label)}">Apply credit</button></div>`
      : '';
    return `<tr><td><input type="checkbox" name="due_pick" value="${esc(r.kind + ':' + r.bill_id)}" data-entity="${Number(r.entity_id)}" data-owed="${available}" data-available="${available}" aria-label="Select ${esc(label)}"${disabled}></td>` +
      `<td><strong>${esc(r.supplier_name || 'Supplier')}</strong> · ${esc(r.invoice_number)}<div class="muted">${due}${late}</div>${approvalFiles(r)}${creditAction}</td>` +
      `<td class="num">${esc(bkRs(r.owed_paise))}${pending}</td>` +
      `<td class="bk-due-pay"><input type="text" class="form-input" name="due_amt_${esc(r.kind + '_' + r.bill_id)}" inputmode="decimal" value="${esc((available / 100).toFixed(2))}" aria-label="Amount to pay in rupees for ${esc(label)}"${disabled}></td></tr>`;
  }).join('');
  return `<div class="w-sub">${esc(title)}</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th>Bill</th><th class="num">Owed</th><th class="bk-due-pay">Pay now (₹)</th></tr></thead><tbody>${trs}</tbody></table></div>`;
}

function bkUpdateDueSummary(form) {
  if (!form) return;
  const boxes = Array.from(form.querySelectorAll('input[name="due_pick"]:not(:disabled)'));
  const picked = boxes.filter(cb => cb.checked);
  let total = 0;
  let invalid = false;
  picked.forEach(cb => {
    const [kind, id] = cb.value.split(':');
    const inp = form.querySelector(`[name="due_amt_${kind}_${id}"]`);
    const amount = bkParsePaise(inp.value);
    const error = amount <= 0 ? 'Enter a positive amount with up to two decimal places.'
      : amount > Number(cb.dataset.available) ? 'Enter no more than ' + bkRs(Number(cb.dataset.available)) + '.' : '';
    inp.setCustomValidity(error);
    invalid ||= Boolean(error);
    total += amount;
  });
  form.querySelectorAll('input[name^="due_amt_"]').forEach(input => {
    if (!input.closest('tr').querySelector('[name=due_pick]').checked) input.setCustomValidity('');
  });
  const out = form.querySelector('#bkDueSummary');
  const issue = invalid && form.querySelector('input:invalid')?.validationMessage;
  if (out) out.textContent = `${picked.length} bill${picked.length === 1 ? '' : 's'} selected · ${issue || "Total " + bkRs(total)}`;
  const allCb = form.querySelector('#bkDueSelectAll');
  if (allCb) {
    allCb.checked = boxes.length > 0 && picked.length === boxes.length;
    allCb.indeterminate = picked.length > 0 && picked.length < boxes.length;
  }
}

function bkBillsDueHtml() {
  const d = state.bk.dueData;
  if (!d) return '<section class="panel section-gap"><div class="panel-body"><div class="loading">Loading bills due…</div></div></section>';
  const rawAll = [...(d.overdue || []), ...(d.due_this_week || []), ...(d.due_later || [])];
  const vendorFilter = state.bk.dueFilterVendor;
  if (!vendorFilter && !rawAll.length) return '<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Bills due</div></div><div class="panel-body"><p class="muted">No unpaid bills right now.</p></div></section>';
  const vendorId = Number(vendorFilter?.id);
  const matchesVendor = r => !vendorFilter || (Number.isSafeInteger(vendorId) && vendorId > 0 && Number(r.supplier_id) === vendorId);
  const companyIds = [...new Set(rawAll.filter(matchesVendor).map(r => Number(r.entity_id)))];
  if (companyIds.length && !companyIds.includes(Number(state.bk.dueCompanyId))) state.bk.dueCompanyId = companyIds[0];
  const entId = Number(state.bk.dueCompanyId);
  const compName = id => (state.bk.home?.companies || []).find(c => Number(c.entity_id ?? c.id) === Number(id))?.name || `Company #${id}`;
  const filterRow = r => Number(r.entity_id) === entId && matchesVendor(r);
  const overdue = (d.overdue || []).filter(filterRow);
  const week = (d.due_this_week || []).filter(filterRow);
  const later = (d.due_later || []).filter(filterRow);
  const shownCount = overdue.length + week.length + later.length;
  const eligible = rawAll.filter(r => filterRow(r) && Number(r.available_payment_paise ?? r.owed_paise) > 0).length;
  const accounts = (d.paying_accounts && d.paying_accounts[String(entId)]) || [];
  const defaultAcc = accounts.find(a => !/\bcash\b/i.test(String(a.name || ''))) || accounts[0];
  const defaultAccId = defaultAcc ? Number(defaultAcc.id) : null;
  const accOpts = accounts.map(a => `<option value="${Number(a.id)}"${Number(a.id) === defaultAccId ? ' selected' : ''}>${esc(bkBankBalanceLabel(entId, a))}</option>`).join('');
  const companyPicker = companyIds.length > 1
    ? `<label class="g-field"><span>Company</span><select id="bkDueCompany" class="form-input">${companyIds.map(id => `<option value="${id}"${id === entId ? ' selected' : ''}>${esc(compName(id))}</option>`).join('')}</select></label>`
    : '';
  const vendorBanner = vendorFilter
    ? `<div class="row-actions section-gap"><span class="muted">Showing bills for <strong>${esc(vendorFilter.name)}</strong></span> <button type="button" class="btn btn-secondary btn-sm" data-bk="due-clear-vendor">Show all suppliers</button></div>`
    : '';
  if (!shownCount) {
    return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div class="panel-title">Bills due</div><button type="button" class="btn btn-secondary btn-sm" data-bk="close-panel">Close</button></div><div class="panel-body">${vendorBanner}<p class="muted">No unpaid bills match this filter.</p></div></section>`;
  }
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><div class="panel-title">Bills due</div><div class="panel-sub">Tick the bills to pay together. Each payment becomes an item on one approval request.</div></div><button type="button" class="btn btn-secondary btn-sm" data-bk="close-panel">Close</button></div><div class="panel-body">` +
    vendorBanner + '<div data-bk-due-credit-panel></div>' +
    `<form id="bkPaySelectedForm" data-entity="${Number(entId)}" data-request-key="${esc(formRequestKey())}">` +
    (companyPicker ? `<div class="g-form section-gap">${companyPicker}</div>` : '') +
    `<div class="money-summary-bar"><label class="checkbox-row"><input type="checkbox" id="bkDueSelectAll"${eligible ? '' : ' disabled'}> <span>Select all (${eligible})</span></label>` +
    `<strong id="bkDueSummary" aria-live="polite">0 bills selected · Total ₹0.00</strong></div>` +
    bkDueGroupHtml('Overdue', overdue) + bkDueGroupHtml('Due this week', week) + bkDueGroupHtml('Due later', later) +
    `<div class="g-form money-form-divider"><label class="g-field"><span>Pay from</span><select name="paid_through_id" class="form-input" required>${accOpts}</select></label>` +
    `<label class="g-field"><span>Payment date</span><input type="date" name="payment_date" class="form-input" required value="${esc(d.today || '')}" max="${esc(d.today || '')}"></label>` +
    `<label class="g-field"><span>Reference (UTR or cheque no.)</span><input name="payment_reference" class="form-input" maxlength="120" required placeholder="UTR / cheque ref"></label></div>` +
    `<div class="money-form-actions"><button type="submit" class="btn btn-primary"${eligible ? '' : ' disabled'}>Pay selected</button><button type="button" class="btn btn-secondary" data-bk="close-panel">Cancel</button></div></form></div></section>`;
}

const bkAddDays = addDaysIso;

/* One definition of a supplier's or client's details. New supplier, New client and Edit details all draw from it, so
   Edit details always shows every field the create panel asked for, filled with what was saved, and the two cannot
   drift apart again. */
const PARTY_GST_TREATMENTS = {
  vendor: [['unregistered', 'Unregistered Business'], ['registered_regular', 'Registered — Regular'],
           ['registered_composition', 'Registered — Composition'], ['overseas', 'Overseas']],
  client: [['unregistered', 'Unregistered / Individual'], ['registered_regular', 'Registered — Regular'],
           ['registered_composition', 'Registered — Composition'], ['overseas', 'Overseas'], ['consumer', 'Consumer']],
};

function partyFields(kind) {
  const supplier = kind === 'vendor';
  return [
    {name: 'name', label: supplier ? 'Supplier name *' : 'Client name *', attrs: ' required minlength="2" maxlength="200"',
     placeholder: supplier ? 'e.g. Sri Ram Traders' : 'e.g. Meera & Rohan Residence'},
    {name: 'gst_treatment', label: 'GST treatment *', type: 'gst'},
    {name: 'gstin', label: 'GSTIN (mandatory if registered)', attrs: ' maxlength="15" data-party-format pattern="[0-9]{2}[A-Za-z]{5}[0-9]{4}[A-Za-z][1-9A-Za-z][Zz][0-9A-Za-z]" title="Enter a 15-character GSTIN such as 29ABCDE1234F1Z5."', placeholder: '29ABCDE1234F1Z5'},
    {name: 'pan', label: 'PAN', attrs: ' maxlength="10" data-party-format pattern="[A-Za-z]{5}[0-9]{4}[A-Za-z]" title="Enter five letters, four digits and one letter, like ABCDE1234F."', placeholder: 'ABCDE1234F'},
    {name: 'state_code', label: 'State code (2-digit)', attrs: ' maxlength="2" inputmode="numeric" data-party-format pattern="[0-9]{2}" title="Enter the two-digit GST state code, for example 29."', placeholder: '29'},
    {name: 'phone', label: 'Phone (10 digits)', attrs: ' maxlength="10" inputmode="numeric" data-party-format pattern="[6-9][0-9]{9}" title="Enter a 10-digit Indian phone number starting with 6, 7, 8 or 9."', placeholder: '9876543210'},
    {name: 'email', label: 'Email', attrs: ' type="email" maxlength="120"', placeholder: supplier ? 'accounts@vendor.example' : 'client@example.com'},
    {name: 'trade', label: 'Trade / category', attrs: ' maxlength="120"', placeholder: supplier ? 'Tiles, Carpentry, Electrical' : 'e.g. Hospitality'},
    {name: 'payment_terms_days', label: 'Payment terms (days)', type: 'number', attrs: ' type="number" min="0" max="365"'},
    ...(supplier ? [{name: 'default_tds_section', label: 'Default TDS section', type: 'tds'}] : []),
    {name: 'billing_address', label: 'Billing address', attrs: ' maxlength="300"', placeholder: 'Street, City, State'},
    {name: 'shipping_address', label: 'Shipping address', attrs: ' maxlength="300"', placeholder: 'Street, City, State'},
    ...(supplier ? [{name: 'bank_account_name', label: 'Bank account name', attrs: ' maxlength="120"', placeholder: 'Name on the account'},
                    {name: 'bank_ifsc', label: 'Bank IFSC', attrs: ' maxlength="11" data-party-format pattern="[A-Za-z]{4}0[A-Za-z0-9]{6}" title="Enter an 11-character IFSC with zero after the first four letters, like HDFC0001234."', placeholder: 'HDFC0001234'},
                    {name: 'bank_masked_number', label: 'Bank account (last digits only)', attrs: ' maxlength="40" data-party-format pattern="(?![0-9]{5,}$).*" title="Use only the last four digits or a masked value like XXXX1234."', placeholder: 'XXXX1234'}] : []),
  ];
}

// Chrome may omit the pattern hint from its validation bubble.
document.addEventListener('input', event => {
  const field = event.target;
  if (field.matches?.('input[data-party-format]')) {
    field.setCustomValidity(field.validity.patternMismatch ? field.title : '');
  }
});

// One supplier or client field's control. ``editing`` is true when ``saved`` is a saved record's value: a GST
// treatment that was never set then stays "Not set" until someone picks one, instead of quietly becoming Unregistered.
function partyControlHtml(kind, f, saved, editing = false, id = '') {
  const idAttr = id ? ` id="${esc(id)}"` : '';
  if (f.type === 'gst') {
    const options = PARTY_GST_TREATMENTS[kind === 'vendor' ? 'vendor' : 'client'].slice();
    if (saved && !options.some(([key]) => key === saved)) options.push([saved, String(saved).replace(/_/g, ' ')]);
    const unset = editing && !saved;
    const chosen = saved || (unset ? '' : 'unregistered');
    return `<select name="gst_treatment" class="form-input"${idAttr}${unset ? '' : ' required'}>${unset ? '<option value="" selected>Not set</option>' : ''}${options.map(([key, label]) =>
      `<option value="${esc(key)}"${key === chosen ? ' selected' : ''}>${esc(label)}</option>`).join('')}</select>`;
  }
  if (f.type === 'tds') {
    const opts = typeof tdsSectionOptions === 'function' ? tdsSectionOptions(String(saved), false) : '<option value="">None</option>';
    const known = typeof tdsSectionOptions !== 'function' || !saved || opts.includes(`value="${esc(saved)}"`);
    return `<select name="default_tds_section" class="form-input"${idAttr}>${opts}${known ? '' : `<option value="${esc(saved)}" selected>${esc(saved)}</option>`}</select>`;
  }
  return `<input name="${f.name}" class="form-input"${idAttr}${f.attrs || ''} value="${esc(saved)}"${f.placeholder ? ` placeholder="${esc(f.placeholder)}"` : ''}>`;
}

// The fields of a supplier (kind 'vendor') or client form. ``values`` is the saved record when editing; a new record
// gets the default payment terms.
function partyFieldsHtml(kind, values = null) {
  const v = values || {payment_terms_days: typeof defaultTermsDays === 'function' ? defaultTermsDays() : 30};
  return partyFields(kind).map(f =>
    `<label class="g-field"><span>${esc(f.label)}</span>${partyControlHtml(kind, f, v[f.name] ?? '', Boolean(values))}</label>`).join('');
}

// The Inbox draft editor: a new or changed client or supplier draft is edited with the same labels, choices and limits
// as the client and supplier forms (partyFields), not raw key names and free text.
const PARTY_DRAFT_KINDS = {create_client: 'client', update_client: 'client', create_vendor: 'vendor', update_vendor: 'vendor'};
function withContactFields(item, plan) {
  const kind = PARTY_DRAFT_KINDS[item?.item_type];
  if (!kind) return plan;
  const fields = partyFields(kind);
  return plan.map(entry => {
    const field = fields.find(f => f.name === entry.key);
    return field && entry.kind !== 'readonly' ? {...entry, contactField: {...field, kind}} : entry;
  });
}
function contactFieldLabel(field) {
  return field.label;
}
function contactControlHtml(field, values, id) {
  const saved = values[field.name] ?? '';
  return partyControlHtml(field.kind, field, saved, true, id);
}

// What a filled supplier or client form says, in the shape the server takes.
function partyFormValues(form, kind) {
  const out = {};
  for (const f of partyFields(kind)) {
    const el = form.elements.namedItem(f.name);
    if (!el) continue;
    if (f.type === 'number') out[f.name] = el.value === '' ? null : Number(el.value);
    else out[f.name] = f.type === 'gst' || f.type === 'tds' ? el.value : String(el.value).trim();
  }
  return out;
}

// The server's rule, said before sending: a GST-registered supplier or client needs its GSTIN.
function partyGstinMissing(values) {
  return String(values.gst_treatment || '').startsWith('registered') && !String(values.gstin || '').trim()
    ? 'GSTIN is mandatory for a GST-registered supplier or client. Enter it, or choose another GST treatment.' : '';
}

function bkVendorFormHtml() {
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><div class="panel-title">New supplier</div></div><button type="button" class="btn btn-secondary btn-sm" data-bk="close-panel">Close</button></div><div class="panel-body">` +
    `<form id="bkVendorForm" data-request-key="${esc(formRequestKey())}"><div class="g-form">` + partyFieldsHtml('vendor') +
    `</div><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send supplier for approval</button><button type="button" class="btn btn-secondary" data-bk="close-panel">Cancel</button></div></form></div></section>`;
}

// Projects with no company are listed but cannot be chosen, so a project made in Projects is never missing from
// Books without a reason (BOOKS_PROJECTS_GAPS C1). Shared by the Books and Sales forms.
function bkWaitingProjects(projects) {
  const waiting = (projects || []).filter(p => !p.company_id);
  if (!waiting.length) return '';
  return '<optgroup label="Choose a company on the project first">' +
    waiting.map(p => `<option value="" disabled>${esc(p.name)} (no company yet)</option>`).join('') + '</optgroup>';
}

function bkBillLineRow(opts, entityId, projectLinked = false) {
  const accs = (opts.accounts || []).filter(a => Number(a.entity_id) === Number(entityId));
  const accOpts = '<option value="">Choose an account</option>' + accs.map(a => `<option value="${Number(a.id)}">${esc(accountName(a))}</option>`).join('');
  const available = (opts.projects || []).filter(p => p.company_id && (!projectLinked || p.company_id === entityId));
  const projOpts = '<option value="">Office / no project</option>' + available.map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`).join('') + bkWaitingProjects(opts.projects);
  const itemOpts = '<option value="">Not on the item list</option>' + (opts.items || []).map(it => `<option value="${Number(it.id)}" data-unit="${esc(it.unit)}">${esc(it.name)} (${esc(it.unit)})</option>`).join('');
  return `<div class="g-form bk-bill-line"><label class="g-field"><span>Account (Expense/COGS/Asset)</span><select name="line_account" class="form-input" required>${accOpts}</select></label>` +
    `<label class="g-field"><span>Project (optional)</span><select name="line_project" class="form-input">${projOpts}</select></label>` +
    `<label class="g-field"><span>Item (optional)</span><select name="line_item" class="form-input">${itemOpts}</select></label>` +
    `<label class="g-field"><span>Description</span><input name="line_desc" class="form-input" maxlength="250" placeholder="What was supplied"></label>` +
    `<label class="g-field"><span>Quantity (optional)</span><input name="line_qty" class="form-input" inputmode="decimal" placeholder="e.g. 10 or 2.5"></label>` +
    `<label class="g-field"><span>Rate per unit (₹)</span><input name="line_rate" class="form-input" inputmode="decimal" placeholder="0.00"></label>` +
    `<label class="g-field"><span>Taxable (₹)</span><input name="line_amount" class="form-input" inputmode="decimal" required placeholder="0.00"></label>` +
    `<label class="g-field"><span>GST %</span><select name="line_gst" class="form-input">${gstRateOptions(0)}</select></label>` +
    `<div class="g-field"><span>&nbsp;</span><button type="button" class="btn btn-secondary btn-sm" data-bk="rm-line">Remove</button></div></div>`;
}

/* "Copy as new": fill the open New supplier bill form from a posted bill. The person still types the new invoice number and dates. */
function bkApplyBillCopy() {
  const tpl = state.bk.billCopy;
  const form = document.getElementById('bkBillForm');
  if (!tpl || !form || tpl.applied || !state.bk.billOpts) return;
  tpl.applied = true;
  form.entity_id.value = String(tpl.entity_id);
  form.supplier_id.value = String(tpl.supplier_id);
  form.supply_type.value = tpl.supply_type;
  if (form.tds_section) form.tds_section.value = tpl.tds_section;
  if (form.tds_amount) form.tds_amount.value = (tpl.tds_paise / 100).toFixed(2);
  form.payment_terms_days.value = String(tpl.payment_terms_days);
  const box = document.getElementById('bkBillLines');
  box.innerHTML = tpl.lines.map(() => bkBillLineRow(state.bk.billOpts, tpl.entity_id)).join('');
  const rows = box.querySelectorAll('.bk-bill-line');
  tpl.lines.forEach((ln, i) => {
    rows[i].querySelector('[name="line_account"]').value = String(ln.account_id);
    rows[i].querySelector('[name="line_project"]').value = ln.project_id ? String(ln.project_id) : '';
    rows[i].querySelector('[name="line_desc"]').value = ln.description;
    if (ln.item_id && rows[i].querySelector(`[name="line_item"] option[value="${Number(ln.item_id)}"]`)) {
      rows[i].querySelector('[name="line_item"]').value = String(ln.item_id);
    }
    rows[i].querySelector('[name="line_amount"]').value = (ln.amount_paise / 100).toFixed(2);
    if (ln.quantity && ln.unit_rate_paise) {
      rows[i].querySelector('[name="line_qty"]').value = String(ln.quantity);
      rows[i].querySelector('[name="line_rate"]').value = (ln.unit_rate_paise / 100).toFixed(2);
    }
    rows[i].querySelector('[name="line_gst"]').value = String(ln.tax_rate_bps);
  });
  bkSyncBillCompany(form, state.bk.billOpts);
  rows.forEach((row, i) => {                      // the company sync rebuilds the pickers, so set the choices again
    row.querySelector('[name="line_account"]').value = String(tpl.lines[i].account_id);
    row.querySelector('[name="line_project"]').value = tpl.lines[i].project_id ? String(tpl.lines[i].project_id) : '';
  });
  bkUpdateBillTotal(form);
  form.invoice_number.focus();
  notify(`Copied from bill ${tpl.copied_from}. Enter the new invoice number and dates, then send it for approval.`);
}

// A registered supplier's GSTIN starts with its state: the company's own state means CGST + SGST, another means IGST.
function bkSyncBillSupplyType(form, opts) {
  const v = (opts.vendors || []).find(x => Number(x.id) === Number(form.supplier_id?.value));
  const company = (opts.companies || []).find(c => Number(c.id) === Number(form.entity_id?.value));
  const supState = String(v?.gstin || '').trim().slice(0, 2);
  if (!form.supply_type || !company?.state_code || !/^\d{2}$/.test(supState)) return;
  form.supply_type.value = supState === company.state_code ? 'intra' : 'inter';
}

// What the supplier's tax profile says about GST on this bill (registered, composition, unregistered, overseas).
const bkGstRequests = new WeakMap();
async function bkShowGstTreatment(form) {
  const note = form.querySelector('#bkGstNote');
  if (!note) return;
  const id = Number(form.supplier_id?.value);
  const date = form.bill_date?.value || '';
  const request = {};
  bkGstRequests.set(form, request);
  note.textContent = '';
  if (!id) return;
  const current = () => form.isConnected && bkGstRequests.get(form) === request &&
    Number(form.supplier_id?.value) === id && (form.bill_date?.value || '') === date;
  try {
    const t = await api(`/api/books/suppliers/${id}/gst-treatment?date=${encodeURIComponent(date)}`);
    if (current()) note.textContent = t.note || '';
  } catch (e) { if (current()) note.textContent = ''; }
}

/* An item's fields: the same name and unit, labels and limits wherever an item is added or changed (the bill form and
   Reports, Item list). The server's limit is item_list.clean_name: 2 to 120 characters. */
function bkItemFieldsHtml(units, item = {}, prefix = '') {
  return `<label class="g-field"><span>Item name</span><input name="${prefix}name" class="form-input" minlength="2" maxlength="120" placeholder="e.g. 18mm BWP plywood" value="${esc(item.name || '')}"></label>` +
    `<label class="g-field"><span>Unit</span><select name="${prefix}unit" class="form-input">${(units || []).map(u => `<option value="${esc(u)}"${u === item.unit ? ' selected' : ''}>${esc(u)}</option>`).join('')}</select></label>`;
}

function bkBillFormHtml() {
  const opts = state.bk.billOpts;
  if (!opts) return '<section class="panel section-gap"><div class="panel-body"><div class="loading">Loading bill form…</div></div></section>';
  if (!opts.companies.length) return '<section class="panel section-gap"><div class="panel-body"><p class="muted">Set up a company first before entering a bill.</p></div></section>';
  const entId = opts.companies[0].id;
  const compOpts = opts.companies.map(c => `<option value="${Number(c.id)}">${esc(c.name)}</option>`).join('');
  const prefillVendor = state.bk.billPrefillVendor ? Number(state.bk.billPrefillVendor) : null;
  const vendOpts = '<option value="">Choose a supplier</option>' + opts.vendors.map(v => `<option value="${Number(v.id)}"${prefillVendor === Number(v.id) ? ' selected' : ''}>${esc(v.name)}</option>`).join('');
  const poOpts = '<option value="">None (direct bill)</option>' + (opts.purchase_orders || []).map(p => `<option value="${Number(p.id)}">${esc(p.po_number)} (rem ${esc(bkRs(p.remaining_paise))})</option>`).join('');
  const docOpts = '<option value="">No file attached</option>' + opts.documents.map(d => `<option value="${Number(d.id)}">${esc(d.name)}</option>`).join('');
  const today = opts.today || '';
  const due = bkAddDays(today, 30);
  if (state.bk.billCopy && !state.bk.billCopy.applied) setTimeout(bkApplyBillCopy, 0);
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><div class="panel-title">New supplier bill</div><div class="panel-sub">Enter a supplier's bill with its GST and TDS. Pick a purchase order to bill part of it. Sends a draft for approval.</div></div><button type="button" class="btn btn-secondary btn-sm" data-bk="close-panel">Close</button></div><div class="panel-body">` +
    `<form id="bkBillForm" data-request-key="${esc(formRequestKey())}"><fieldset class="form-section"><legend>Who it is from</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Company *</span><select name="entity_id" class="form-input" required>${compOpts}</select><small class="muted" data-bk-company-source hidden>From the project</small></label>` +
    `<label class="g-field"><span>Supplier *</span><select name="supplier_id" class="form-input" required>${vendOpts}</select></label>` +
    `<label class="g-field"><span>Purchase order (optional)</span><select name="po_id" class="form-input">${poOpts}</select></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>Bill details</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Invoice number *</span><input name="invoice_number" class="form-input" maxlength="120" required placeholder="INV-2026-001"></label>` +
    `<label class="g-field"><span>Bill date *</span><input type="date" name="bill_date" class="form-input" required value="${esc(today)}" max="${esc(today)}"></label>` +
    `<label class="g-field"><span>Payment terms (days) *</span><input type="number" name="payment_terms_days" class="form-input" min="0" max="365" required value="${(typeof defaultTermsDays === 'function' ? defaultTermsDays() : 30)}"></label>` +
    `<label class="g-field"><span>Due date *</span><input type="date" name="due_date" class="form-input" required value="${esc(due)}"></label>` +
    `<label class="g-field"><span>Retention held back (₹, optional)</span><input name="retention_amount" class="form-input" inputmode="decimal"></label>` +
    `<label class="g-field"><span>Retention due on</span><input type="date" name="retention_due_date" class="form-input"></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>Tax</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Supply type</span><select name="supply_type" class="form-input"><option value="intra">Intra-state (CGST + SGST)</option><option value="inter">Inter-state (IGST)</option></select></label>` +
    `<label class="g-field"><span>Reverse charge (optional)</span><select name="rcm_kind" class="form-input"><option value="">Not under reverse charge</option><option value="gta_unregistered">Goods transport agency (5%)</option><option value="legal_advocate">Legal services from an advocate (18%)</option><option value="import_of_services">Import of services (18%)</option><option value="commercial_rent_unreg">Commercial rent from an unregistered landlord (18%)</option></select><small class="muted" id="bkGstNote"></small></label>` +
    `<label class="g-field"><span>TDS section (optional)</span><select name="tds_section" class="form-input">${tdsSectionOptions('', true)}</select></label>` +
    `<label class="g-field"><span>TDS deducted (₹)</span><input name="tds_amount" class="form-input" inputmode="decimal" value="0.00"></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>Extras</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Attachment (optional)</span><select name="attachment_id" class="form-input">${docOpts}</select></label>` +
    `<label class="g-field"><span>Note (optional)</span><input name="note" class="form-input" maxlength="500" placeholder="Reference or delivery note"></label>` +
    `</div></fieldset><div class="field files-field"><label for="bkBillFiles">Photos or PDF of the bill (optional)</label><input type="file" class="form-input" id="bkBillFiles" data-upload-files accept="image/jpeg,image/png,application/pdf" multiple>` +
    `<div class="file-previews" aria-live="polite">${typeof filePreviewsHtml === 'function' ? filePreviewsHtml() : ''}</div><small class="muted">Up to 5 photos (JPG or PNG) or PDFs, 8 MB each.</small></div>` +
    `<div class="w-sub">Bill lines</div><div id="bkBillLines">${bkBillLineRow(opts, entId)}</div>` +
    `<details class="bk-new-item"><summary>Item not on the list? Add it</summary><div class="g-form">` +
    bkItemFieldsHtml(opts.units, {}, 'new_item_') +
    `<div class="g-field"><span>&nbsp;</span><button type="button" class="btn btn-secondary btn-sm" data-bk="new-item">Send for approval</button></div></div>` +
    `<small class="muted">It joins the item list once approved, so every bill names it the same way.</small></details>` +
    ((opts.items || []).length ? `<details class="bk-item-costs"><summary>Compare an item's cost by project</summary>` +
      `<label class="g-field"><span>Item</span><select name="cost_item" class="form-input"><option value="">Choose an item</option>${opts.items.map(it => `<option value="${Number(it.id)}">${esc(it.name)} (${esc(it.unit)})</option>`).join('')}</select></label>` +
      `<div data-bk-item-costs aria-live="polite"></div></details>` : '') +
    `<div class="money-total-bar"><button type="button" class="btn btn-secondary btn-sm" data-bk="add-line">+ Add line</button>` +
    `<strong id="bkBillTotal" aria-live="polite">Net payable: ₹0.00</strong></div>` +
    `<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button><button type="button" class="btn btn-secondary" data-bk="close-panel">Cancel</button></div></form></div></section>`;
}

function bkSyncBillCompany(form, options) {
  const selectors = Array.from(form.querySelectorAll('[name="line_project"]'));
  const project = selectors.map(field => options.projects.find(row => Number(row.id) === Number(field.value))).find(Boolean);
  if (project) form.entity_id.value = String(project.company_id);
  const entityId = Number(form.entity_id.value);
  form.entity_id.disabled = Boolean(project);
  form.querySelector('[data-bk-company-source]').hidden = !project;
  const projects = options.projects.filter(row => row.company_id && (!project || row.company_id === entityId));
  const accounts = options.accounts.filter(row => row.entity_id === entityId);
  for (const field of selectors) {
    const selected = field.value;
    field.innerHTML = '<option value="">Office / no project</option>'+projects.map(row=>'<option value="'+Number(row.id)+'">'+esc(row.name)+'</option>').join('')+bkWaitingProjects(options.projects);
    if (projects.some(row => String(row.id) === selected)) field.value = selected;
  }
  for (const field of form.querySelectorAll('[name="line_account"]')) {
    const selected = field.value;
    field.innerHTML = '<option value="">Choose an expense account</option>'+accounts.map(row=>'<option value="'+Number(row.id)+'">'+esc(accountName(row))+'</option>').join('');
    if (accounts.some(row => String(row.id) === selected)) field.value = selected;
  }
  const poSel = form.elements?.po_id;
  if (poSel && options.purchase_orders) {
    const supplierId = Number(form.supplier_id?.value) || null;
    const prevPo = poSel.value;
    const pos = options.purchase_orders.filter(p => (!p.entity_id || Number(p.entity_id) === entityId) && (!supplierId || !p.supplier_id || Number(p.supplier_id) === supplierId));
    poSel.innerHTML = '<option value="">None (direct bill)</option>' + pos.map(p => `<option value="${Number(p.id)}">${esc(p.po_number)} (rem ${esc(bkRs(p.remaining_paise))})</option>`).join('');
    if (pos.some(p => String(p.id) === prevPo)) poSel.value = prevPo;
  }
}

/* TDS on a supplier bill is worked out by the server (tax_engine.compute_tds, the same rules as the tax calculator):
   1% for an individual or HUF and 2% for others under 194C, the yearly thresholds, and 20% when the supplier has no PAN.
   The amount stays editable; the server still checks it is not more than the bill value before GST. */
async function bkAutoCalcTds(form) {
  if (!form || !form.tds_section || !form.tds_amount) return;
  const sec = form.tds_section.value;
  if (!sec) { form.tds_amount.value = '0.00'; form.tds_amount.title = ''; bkUpdateBillTotal(form); return; }
  let taxable = 0;
  for (const row of form.querySelectorAll('.bk-bill-line')) {
    taxable += bkParsePaise(row.querySelector('[name="line_amount"]')?.value);
  }
  const entity = Number(form.entity_id?.value || 0), supplier = Number(form.supplier_id?.value || 0);
  if (!entity || !supplier || !(taxable > 0)) return;   // nothing to work out yet; the amount is left as typed
  const ask = ++bkAutoCalcTds.seq;
  try {
    const q = new URLSearchParams({entity_id: entity, supplier_id: supplier, section: sec, taxable_paise: taxable,
                                   bill_date: form.bill_date?.value || ''});
    const r = await api('/api/books/tds-suggest?' + q.toString());
    if (ask !== bkAutoCalcTds.seq) return;              // a newer change already asked
    form.tds_amount.value = (Number(r.tds_paise || 0) / 100).toFixed(2);
    form.tds_amount.title = r.reason || '';
    bkUpdateBillTotal(form);
  } catch (err) {
    notify(err.message || 'Could not work out the TDS. Type the amount.', true);
  }
}
bkAutoCalcTds.seq = 0;
function bkCleanAmount(raw) {               // "₹1,250.50", "Rs. 500" and "1250" all read as rupees
  return String(raw ?? '').trim().replace(/^(?:₹|rs\.?|inr)\s*/i, '').replace(/,/g, '').trim();
}

function bkAmountOk(raw) {                  // blank, or rupees with at most two decimals
  const clean = bkCleanAmount(raw);
  return clean === '' || /^\d+(\.\d{1,2})?$/.test(clean);
}

function bkParsePaise(raw) {
  const clean = bkCleanAmount(raw);
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return 0;
  const [rs, ps = ''] = clean.split('.');
  return Number(rs) * 100 + Number((ps + '00').slice(0, 2));
}

/* Quantity and rate on a bill line: up to three decimals (2.5 sqft) times rupees per unit.
   Returns {quantity, unit_rate_paise, milli} when both are filled, null when both are empty, and throws when only one is.
   A line that names an item from the item list needs both, so its cost can be compared across projects. */
function bkLineQtyRate(row) {
  const qtyRaw = String(row.querySelector('[name="line_qty"]')?.value || '').trim();
  const rateRaw = String(row.querySelector('[name="line_rate"]')?.value || '').trim();
  const itemPicked = !!row.querySelector('[name="line_item"]')?.value;
  if (!qtyRaw && !rateRaw) {
    if (itemPicked) throw new Error('Enter the quantity and rate on a line that names an item, so its cost can be compared across projects.');
    return null;
  }
  if (!qtyRaw || !rateRaw) throw new Error('Enter both the quantity and the rate on a bill line, or leave both empty.');
  if (!/^\d+(\.\d{1,3})?$/.test(qtyRaw) || Number(qtyRaw) <= 0) throw new Error('Bill line quantity must be above zero, with at most three decimals, like 10 or 2.5.');
  if (!bkAmountOk(rateRaw) || bkParsePaise(rateRaw) <= 0) throw new Error('Check the rate. Enter rupees like 450 or 1,250.50, with at most two decimals.');
  const [whole, frac = ''] = qtyRaw.split('.');
  const milli = Number(whole) * 1000 + Number((frac + '000').slice(0, 3));
  return {quantity: Number(qtyRaw), unit_rate_paise: bkParsePaise(rateRaw), milli};
}

/* Quantity times rate in whole paise, half a paisa rounding up, the way the server checks it (quantity.line_amount). */
function bkQtyAmount(qr) {
  return Math.floor((qr.milli * qr.unit_rate_paise + 500) / 1000);
}

/* When quantity and rate are both typed, the taxable amount is their product, so the three can't disagree. */
function bkFillLineAmount(row) {
  const box = row.querySelector('[name="line_amount"]');
  if (!box) return;
  const quantity = row.querySelector('[name="line_qty"]')?.value.trim();
  const rate = row.querySelector('[name="line_rate"]')?.value.trim();
  const wasCalculated = box.readOnly;
  box.readOnly = Boolean(quantity || rate);
  if (!box.readOnly) {
    if (wasCalculated) box.value = '';
    return;
  }
  try {
    const calculated = bkLineQtyRate(row);
    box.value = (bkQtyAmount(calculated) / 100).toFixed(2);
  } catch (_) {
    box.value = '';
  }
}

function bkUpdateBillTotal(form) {
  let taxable = 0, gst = 0;
  for (const row of form.querySelectorAll('.bk-bill-line')) {
    bkFillLineAmount(row);
    const amt = bkParsePaise(row.querySelector('[name="line_amount"]')?.value);
    const bps = Number(row.querySelector('[name="line_gst"]')?.value || 0);
    taxable += amt;
    gst += Math.floor((amt * bps + 5000) / 10000);
  }
  const tds = bkParsePaise(form.tds_amount?.value);
  const net = Math.max(0, taxable + gst - tds);
  const out = document.getElementById('bkBillTotal');
  if (out) out.textContent = `Taxable ${bkRs(taxable)} + GST ${bkRs(gst)} − TDS ${bkRs(tds)} = Net payable ${bkRs(net)}`;
}

function bkBankBalanceLabel(entId, acc) {
  const co = (state.bk.home?.companies || []).find(c => Number(c.entity_id ?? c.id) === Number(entId));
  const accName = String(acc.name || '').trim().toLowerCase();
  const found = co?.banks?.find(b => Number(b.gl_account_id) === Number(acc.id) || String(b.name || '').trim().toLowerCase() === accName);
  return `${accountName(acc)}${found ? ` (${bkRs(found.balance_paise)})` : ''}`;
}

// Money paid or received in cash has no UTR or cheque number, so picking a cash account fills an empty reference with "Cash".
document.addEventListener('change', e => {
  const sel = e.target;
  if (!sel || sel.tagName !== 'SELECT' || !['paid_through_id', 'deposit_account_id'].includes(sel.name)) return;
  const ref = sel.form?.elements?.payment_reference || sel.form?.elements?.reference;
  if (ref && !ref.value.trim() && /\bcash\b/i.test(sel.selectedOptions?.[0]?.textContent || '')) ref.value = 'Cash';
});

function bkTransferFormHtml() {
  const opts = state.bk.journalOpts;
  if (!opts) return '<section class="panel section-gap"><div class="panel-body"><div class="loading">Loading accounts…</div></div></section>';
  const entId = opts.companies[0]?.id;
  const compOpts = opts.companies.map(c => `<option value="${Number(c.id)}">${esc(c.name)}</option>`).join('');
  const bankCash = (opts.accounts || []).filter(a => a.entity_id === entId && (a.kind === 'bank' || a.kind === 'cash'));
  const fromOpts = bankCash.map((a, i) => `<option value="${Number(a.id)}"${i === 0 ? ' selected' : ''}>${esc(bkBankBalanceLabel(entId, a))}</option>`).join('');
  const toOpts = bankCash.map((a, i) => `<option value="${Number(a.id)}"${i === (bankCash.length > 1 ? 1 : 0) ? ' selected' : ''}>${esc(bkBankBalanceLabel(entId, a))}</option>`).join('');
  const sameBlocked = bankCash.length < 2;
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><div class="panel-title">Move money</div><div class="panel-sub">Transfer between two bank or cash accounts. Sends a draft for approval.</div></div><button type="button" class="btn btn-secondary btn-sm" data-bk="close-panel">Close</button></div><div class="panel-body">` +
    (sameBlocked ? '<p class="notice warn">Add at least two bank or cash accounts for this company before moving money between accounts.</p>' : '') +
    `<form id="bkTransferForm" data-request-key="${esc(formRequestKey())}"><fieldset class="form-section"><legend>Accounts</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Company</span><select name="entity_id" class="form-input" required>${compOpts}</select></label>` +
    `<label class="g-field"><span>From account</span><select name="from_account_id" class="form-input" required>${fromOpts}</select></label>` +
    `<label class="g-field"><span>To account</span><select name="to_account_id" class="form-input" required>${toOpts}</select></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>Amount and details</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Amount (₹)</span><input name="amount" class="form-input" inputmode="decimal" required placeholder="0.00"></label>` +
    `<label class="g-field"><span>Date</span><input type="date" name="transfer_date" class="form-input" required value="${esc(opts.today || '')}" max="${esc(opts.today || '')}"></label>` +
    `<label class="g-field"><span>Reference</span><input name="reference" class="form-input" maxlength="120" placeholder="UTR / slip no."></label>` +
    `<label class="g-field"><span>Note</span><input name="note" class="form-input" maxlength="400" placeholder="Optional note"></label>` +
    `</div></fieldset><div class="money-form-actions"><button type="submit" class="btn btn-primary"${sameBlocked ? ' disabled' : ''}>Send for approval</button><button type="button" class="btn btn-secondary" data-bk="close-panel">Cancel</button></div></form></div></section>`;
}

// Accounts Payable and Receivable are kept by bills and invoices, so a journal offers them only for opening balances.
function bkJournalAccountOption(a) {
  return a.control
    ? `<option value="${Number(a.id)}" data-control="1" hidden disabled>${esc(accountName(a))}</option>`
    : `<option value="${Number(a.id)}">${esc(accountName(a))}</option>`;
}

function bkJournalLineRow(opts, entId, side = 'debit', canRemove = false) {
  const accs = (opts.accounts || []).filter(a => Number(a.entity_id) === Number(entId));
  const accOpts = accs.map(bkJournalAccountOption).join('');
  const projOpts = '<option value="">No project</option>' + (opts.projects || []).filter(p => p.company_id === entId).map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`).join('') + bkWaitingProjects(opts.projects);
  return `<div class="g-form bk-jr-line">` +
    `<label class="g-field"><span>Account</span><select name="jr_account" class="form-input" required>${accOpts}</select></label>` +
    `<label class="g-field"><span>Side</span><select name="jr_side" class="form-input"><option value="debit"${side === 'debit' ? ' selected' : ''}>Debit</option><option value="credit"${side === 'credit' ? ' selected' : ''}>Credit</option></select></label>` +
    `<label class="g-field"><span>Amount (₹)</span><input name="jr_amount" class="form-input" inputmode="decimal" required placeholder="0.00"></label>` +
    `<label class="g-field"><span>Project (optional)</span><select name="jr_project" class="form-input">${projOpts}</select></label>` +
    `<label class="g-field"><span>Contact (optional)</span><select name="jr_party" class="form-input">${bkJournalPartyOptions(opts)}</select></label>` +
    `<div class="g-field"><span>&nbsp;</span><button type="button" class="btn btn-secondary btn-sm" data-bk="rm-jr-line"${canRemove ? '' : ' disabled'}>Remove</button></div></div>`;
}

// A journal line can name the supplier or client it concerns, so it shows on their ledger (Zoho's Contact column).
function bkJournalPartyOptions(opts) {
  const kindLabel = kind => kind === 'vendor' ? 'Supplier' : 'Client';
  return '<option value="">No contact</option>' + (opts.parties || []).map(p =>
    `<option value="${Number(p.id)}">${esc(p.name)} (${kindLabel(p.kind)})</option>`).join('');
}

function bkUpdateJournalBalance(form) {
  if (!form) return;
  let dr = 0, cr = 0;
  form.querySelectorAll('.bk-jr-line').forEach(row => {
    const amt = bkParsePaise(row.querySelector('[name="jr_amount"]')?.value);
    if (row.querySelector('[name="jr_side"]')?.value === 'credit') cr += amt;
    else dr += amt;
  });
  const diff = Math.abs(dr - cr);
  const out = document.getElementById('bkJournalBalance');
  if (out) {
    const balanced = dr === cr && dr > 0;
    const status = balanced ? 'Balanced ✓' : diff > 0 ? `Difference: ${bkRs(diff)} (must match)` : 'Enter debit and credit amounts';
    out.textContent = `Debits: ${bkRs(dr)} · Credits: ${bkRs(cr)} · ${status}`;
    out.classList.toggle('is-balanced', balanced);
    out.classList.toggle('is-unbalanced', diff > 0);
  }
  const submitBtn = form.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.disabled = !(dr > 0 && dr === cr);
  const rows = form.querySelectorAll('.bk-jr-line');
  rows.forEach(row => {
    const rm = row.querySelector('[data-bk="rm-jr-line"]');
    if (rm) rm.disabled = rows.length <= 2;
  });
}

// Opening balances are the journal lines as signed amounts: debits positive, credits negative, one line per account.
function bkOpeningBalances(lines) {
  const seen = new Set();
  return lines.map(line => {
    if (line.project_id) throw new Error('Opening balances belong to the company, not a project. Clear the project on each line.');
    if (seen.has(line.account_id)) throw new Error('Use each account once in opening balances.');
    seen.add(line.account_id);
    return {account_id: line.account_id, signed_paise: line.side === 'credit' ? -line.amount_paise : line.amount_paise};
  });
}

// In opening mode the project column is cleared and switched off, because opening balances have no project.
function bkApplyOpeningMode(form) {
  const on = Boolean(form?.opening?.checked);
  form?.querySelectorAll('[name="jr_project"], [name="jr_party"]').forEach(sel => { if (on) sel.value = ''; sel.disabled = on; });
  form?.querySelectorAll('[name="jr_account"]').forEach(sel => {
    sel.querySelectorAll('option[data-control]').forEach(o => { o.hidden = !on; o.disabled = !on; });
    if (!on && sel.selectedOptions[0]?.dataset.control) sel.value = sel.querySelector('option:not([data-control])')?.value || '';
  });
}

/* Posted manual journals and money moves, so a wrong one can be reversed here rather than only by chat. */
function bkJournalsTransfersHtml(d) {
  const canReverse = BK_WRITE_ROLES.includes(state.user?.role);
  const action = (x, kind, ref) => x.reversed ? '<span class="muted">Reversed</span>'
    : x.bank_matched ? '<span class="muted">Matched to bank statement</span>'
    : canReverse && x.can_reverse ? `<button type="button" class="btn btn-secondary btn-sm" data-bk-reverse-entry data-kind="${kind}" data-id="${Number(x.id)}" data-ref="${esc(ref)}">Reverse</button>` : '';
  const journals = (d?.manual_journals || []).map(x => `<tr><td>${esc(bkDay(x.entry_date))}</td><td>${esc(x.company)}</td><td><span class="code-mono">${esc(x.reference || '—')}</span><div class="muted">${esc(x.narration)}</div></td><td class="num">${esc(bkRs(x.total_paise))}</td><td>${action(x, 'journal', x.reference || `journal #${Number(x.id)}`)}</td></tr>`).join('');
  const transfers = (d?.transfers || []).map(x => `<tr><td>${esc(bkDay(x.transfer_date))}</td><td>${esc(x.company)}</td><td>${esc(x.from_account)} → ${esc(x.to_account)}<div class="muted">${esc(x.reference || x.note || '')}</div></td><td class="num">${esc(bkRs(x.amount_paise))}</td><td>${action(x, 'transfer', x.reference || `money move #${Number(x.id)}`)}</td></tr>`).join('');
  if (!journals && !transfers) return '<p class="muted">No manual journals or money moves posted yet.</p>';
  const table = (title, head, rows) => rows ? `<h3 class="w-sub">${title}</h3><div class="w-table-wrap"><table class="w-table"><thead><tr>${head}<th class="num">Amount</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>` : '';
  return table('Manual journals', '<th>Date</th><th>Company</th><th>Reference</th>', journals) +
    table('Money moves', '<th>Date</th><th>Company</th><th>From → To</th>', transfers);
}

function bkProposeEntryReversal(kind, id, reason) {
  const journal = kind === 'journal';
  return api('/api/universal/proposals', {
    method: 'POST',
    body: JSON.stringify({
      kind: journal ? 'finance_reverse_manual_journal' : 'finance_reverse_transfer',
      evidence: 'Reverse a posted entry from Books',
      data: journal ? {manual_journal_id: Number(id), reason} : {transfer_id: Number(id), reason},
    }),
  });
}

/* Recorded expenses, like Zoho's Expenses list: reverse a wrong one or correct its amount; both drafts go for approval. */
function bkExpensesHtml(d) {
  if (state.bk) state.bk.expenses = d;
  const scope = state.scope?.project_id;
  const rows = (d?.expenses || []).filter(x=>!scope||Number(x.project_id)===Number(scope));
  if (!rows.length) return scope ? '<p class="muted">No expenses recorded for this project.</p>' : '<p class="muted">No expenses recorded yet.</p>';
  const canWrite = BK_WRITE_ROLES.includes(state.user?.role);
  const manyCompanies = new Set(rows.map(x => x.company || '')).size > 1;
  const billing = {unbilled: '<span class="tag warn">To bill the client</span>', invoiced: '<span class="tag good">Billed to the client</span>'};
  const body = rows.map(x => {
    const ref = `${x.vendor || x.note || 'expense'} on ${x.date}`;
    const btn = (act, label) => `<button type="button" class="btn btn-secondary btn-sm" data-bk-expense-action="${act}" data-id="${Number(x.id)}" data-paise="${Number(x.amount_paise)}" data-ref="${esc(ref)}">${label}</button>`;
    const actions = !canWrite ? '' : x.can_reverse ? `<div class="money-row-actions">${btn('edit', 'Change')}${btn('reverse', 'Reverse')}</div>`
      : `<span class="muted">${esc(x.blocked_reason)}</span>`;
    const sub = [x.note, x.project, x.category, x.reference_number ? `Ref ${x.reference_number}` : '', manyCompanies ? x.company : '']
      .filter(Boolean).map(esc).join(' · ');
    const tags = (billing[x.billing] || '') + (x.staff_claim ? ' <span class="tag">Staff claim</span>' : '');
    const find = [x.date, x.vendor, x.note, x.project, x.category, x.reference_number, x.company, x.paid_through]
      .filter(Boolean).join(' ').toLowerCase();
    return `<tr data-bk-exp-row data-find="${esc(find)}" data-paise="${Number(x.amount_paise)}"><td data-label="Date">${esc(bkDay(x.date))}</td><td data-label="Paid to"><div>${esc(x.vendor || '—')}<div class="muted">${sub}</div>${tags ? `<div>${tags}</div>` : ''}</div></td>` +
      `<td data-label="Paid through">${esc(x.paid_through)}</td><td data-label="Amount" class="num">${esc(bkRs(x.amount_paise))}</td><td>${actions}</td></tr>`;
  }).join('');
  const total = rows.reduce((sum, x) => sum + Number(x.amount_paise || 0), 0);
  // The list holds the latest 200; say so rather than let an older expense look missing.
  const more = d.truncated ? `<p class="muted">Showing the latest ${rows.length} expenses. Older ones are in the reports.</p>` : '';
  const editing = canWrite ? rows.find(x => x.id === Number(state.bk?.expenseEditId) && x.can_reverse) : null;
  return `${editing ? bkExpenseEditHtml(editing) : ''}<div data-bk-exp-list><label class="form-label" for="bkExpSearch">Search supplier, note, project, category or reference</label>` +
    `<input type="search" id="bkExpSearch" class="form-input" data-bk-exp-search autocomplete="off">` +
    `<p class="muted" data-bk-exp-summary aria-live="polite">${rows.length} expense${rows.length === 1 ? '' : 's'} · Total ${esc(bkRs(total))}</p>` +
    `<div class="w-table-wrap"><table class="w-table w-table-stack"><thead><tr><th>Date</th><th>Paid to</th><th>Paid through</th><th class="num">Amount</th><th></th></tr></thead><tbody>${body}</tbody></table></div>` +
    `<p class="muted" data-bk-exp-none hidden>No expenses match.</p>${more}</div>`;
}

/* Show only the expenses whose words match the search, and total what is shown. Rows are hidden, not redrawn, so the
   search box keeps its focus while typing. */
function bkFilterExpenses(root) {
  if (!root) return;
  const words = (root.querySelector('[data-bk-exp-search]')?.value || '').trim().toLowerCase();
  let shown = 0, total = 0;
  root.querySelectorAll('[data-bk-exp-row]').forEach(tr => {
    const ok = !words || String(tr.dataset.find || '').includes(words);
    tr.hidden = !ok;
    if (ok) { shown += 1; total += Number(tr.dataset.paise || 0); }
  });
  const summary = root.querySelector('[data-bk-exp-summary]');
  if (summary) summary.textContent = `${shown} expense${shown === 1 ? '' : 's'} · Total ${bkRs(total)}`;
  const none = root.querySelector('[data-bk-exp-none]');
  if (none) none.hidden = shown > 0;
}

/* Every supplier bill, paid or not, like Zoho's Bills list. Bills due & Pay lists only what is owed; this is where a
   paid, part-paid or reversed bill can be found again. Filter by status or search by supplier or bill number. */
const BK_BILL_STATUS_TONE = {Overdue: 'critical', Open: 'warn', 'Partly paid': 'warn', Paid: 'good', Reversed: ''};
function bkAllBillsHtml(d) {
  const rows = d?.bills || [];
  if (!rows.length) return '<p class="muted">No supplier bills posted yet.</p>';
  const counts = d.counts || {};
  const order = ['Overdue', 'Open', 'Partly paid', 'Paid', 'Reversed'].filter(k => counts[k]);
  const pills = `<div class="sense-books-bar" role="group" aria-label="Filter bills by status">` +
    `<button type="button" class="sense-filter-pill active" data-bk-bills-filter="" aria-pressed="true">All (${Number(d.total || rows.length)})</button>` +
    order.map(k => `<button type="button" class="sense-filter-pill" data-bk-bills-filter="${esc(k)}" aria-pressed="false">${esc(k)} (${Number(counts[k])})</button>`).join('') + `</div>`;
  const search = `<label class="form-label" for="bkBillsSearch">Search supplier or bill number</label>` +
    `<input type="search" id="bkBillsSearch" class="form-input" data-bk-bills-search autocomplete="off">`;
  const body = rows.map(b => {
    const due = b.due_date ? `Due ${esc(bkDay(b.due_date))}` : 'No due date';
    const late = b.status === 'Overdue' && b.days_overdue > 0 ? ` · ${Number(b.days_overdue)} days late` : '';
    const acts = b.kind === 'direct_bill'
      ? `<div class="money-row-actions"><button type="button" class="btn btn-secondary btn-sm" data-dp-open data-dp-kind="bill" data-dp-id="${Number(b.id)}" data-dp-title="${esc(b.invoice_number)}">Details</button><a class="btn btn-secondary btn-sm" href="/api/books/bills/${Number(b.id)}/pdf" target="_blank" rel="noopener">PDF</a></div>`
      : '<span class="muted">From a purchase order</span>';
    const find = `${b.supplier_name} ${b.invoice_number}`.toLowerCase();
    return `<tr data-bk-bill-row data-status="${esc(b.status)}" data-find="${esc(find)}"><td>${esc(bkDay(b.bill_date) || '')}</td>` +
      `<td><button type="button" class="link-btn" data-sense-open-party="${Number(b.supplier_id)}">${esc(b.supplier_name || 'Supplier')}</button>` +
      `<div class="muted"><span class="code-mono">${esc(b.invoice_number)}</span> · ${due}${late}</div></td>` +
      `<td>${pill(b.status, BK_BILL_STATUS_TONE[b.status] || '')}</td><td class="num">${esc(bkRs(b.amount_paise))}</td>` +
      `<td class="num">${esc(bkRs(b.owed_paise))}</td><td>${acts}</td></tr>`;
  }).join('');
  const more = Number(d.total) > rows.length ? `<p class="muted">Showing the newest ${rows.length} of ${Number(d.total)} bills.</p>` : '';
  return pills + search + `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Bill date</th><th>Supplier and bill</th><th>Status</th><th class="num">Amount</th><th class="num">Still owed</th><th></th></tr></thead><tbody>${body}</tbody></table></div>` +
    `<p class="muted" id="bkBillsNone" hidden>No bills match.</p>` + more;
}

/* Show only the bills that match the chosen status and the search words. Rows are hidden, not redrawn, so the
   search box keeps its focus while typing. */
function bkFilterAllBills(root) {
  if (!root) return;
  const active = root.querySelector('[data-bk-bills-filter].active');
  const status = active ? active.dataset.bkBillsFilter : '';
  const words = (root.querySelector('[data-bk-bills-search]')?.value || '').trim().toLowerCase();
  let shown = 0;
  root.querySelectorAll('[data-bk-bill-row]').forEach(tr => {
    const ok = (!status || tr.dataset.status === status) && (!words || tr.dataset.find.includes(words));
    tr.hidden = !ok;
    if (ok) shown += 1;
  });
  const none = root.querySelector('#bkBillsNone');
  if (none) none.hidden = shown > 0;
}

/* Every payment made to a supplier, like Zoho's Payments Made list. Until now a payment could only be found on its
   supplier's page. Search by supplier, bill number or reference; reversing stays on the supplier's page. */
function bkPaymentsMadeHtml(d) {
  const rows = d?.payments || [];
  if (!rows.length) return '<p class="muted">No payments to suppliers posted yet.</p>';
  const search = `<label class="form-label" for="bkPaidSearch">Search supplier, bill number or reference</label>` +
    `<input type="search" id="bkPaidSearch" class="form-input" data-bk-paid-search autocomplete="off">`;
  const body = rows.map(p => {
    const kind = encodeURIComponent(p.pdf_kind || '');
    const links = p.pdf_kind
      ? `<div class="money-row-actions"><a class="btn btn-secondary btn-sm" href="/api/books/payments/${Number(p.id)}/pdf?kind=${kind}" target="_blank" rel="noopener">Voucher PDF</a>` +
        `<a class="btn btn-secondary btn-sm" href="/api/books/payments/${Number(p.id)}/remittance.pdf?kind=${kind}" target="_blank" rel="noopener">Remittance advice</a></div>`
      : '';
    const find = `${p.supplier_name} ${p.bill_number} ${p.reference || ''}`.toLowerCase();
    const who = p.supplier_id
      ? `<button type="button" class="link-btn" data-sense-open-party="${Number(p.supplier_id)}">${esc(p.supplier_name || 'Supplier')}</button>`
      : esc(p.supplier_name || 'Supplier');
    const ref = p.reference ? ` · Ref <span class="code-mono">${esc(p.reference)}</span>` : '';
    const matched = p.matched ? ` ${pill('Matched to bank', 'good')}` : '';
    return `<tr data-bk-paid-row data-find="${esc(find)}"><td>${esc(bkDay(p.payment_date) || '')}</td>` +
      `<td>${who}<div class="muted">Bill <span class="code-mono">${esc(p.bill_number)}</span>${ref}</div></td>` +
      `<td>${esc(p.paid_through)}${matched}</td><td class="num">${esc(bkRs(p.amount_paise))}</td><td>${links}</td></tr>`;
  }).join('');
  return `<p>Total paid: <strong>${esc(bkRs(d.total_paise))}</strong> across ${rows.length} payments.</p>` + search +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Paid to</th><th>Paid through</th><th class="num">Amount</th><th></th></tr></thead><tbody>${body}</tbody></table></div>` +
    `<p class="muted" id="bkPaidNone" hidden>No payments match.</p>` +
    `<p class="muted">To reverse a payment, open the supplier and use Reverse payment there.</p>`;
}

function bkFilterPaymentsMade(root) {
  if (!root) return;
  const words = (root.querySelector('[data-bk-paid-search]')?.value || '').trim().toLowerCase();
  let shown = 0;
  root.querySelectorAll('[data-bk-paid-row]').forEach(tr => {
    const ok = !words || tr.dataset.find.includes(words);
    tr.hidden = !ok;
    if (ok) shown += 1;
  });
  const none = root.querySelector('#bkPaidNone');
  if (none) none.hidden = shown > 0;
}

/* Changing a recorded expense: the fields of New expense (same labels), filled with what was posted. The old entry is
   reversed and a corrected one posted once approved, so only what changed is sent, with the reason. */
// The Record expense form's own choices (accounts, suppliers, customers, paying accounts) for one company.
function bkExpenseEditOpts(entityId) {
  const r = state.bk.expenseOpts?.[Number(entityId)];
  return r ? (r.recipes || []).find(x => x.key === 'expense') || null : null;
}

// The Tax box of the Change form, with Record expense's GST rates. The amount is what was paid, so a rate is taken as
// included in it. An expense with several lines keeps its GST line by line.
function bkExpenseTaxField(x, recipe) {
  const rates = recipe?.gst?.rates_bps || (typeof gstRatesBps === 'function' ? gstRatesBps() : [0, 500, 1200, 1800, 2800]);
  if (Number(x.tax_lines) > 1) {
    return '<label class="g-field"><span>Tax</span><select name="tax_bps" class="form-input" disabled><option>Set line by line (several lines)</option></select></label>';
  }
  const now = String(Number(x.tax_bps || 0));
  const options = rates.map(b => `<option value="${Number(b)}"${String(Number(b)) === now ? ' selected' : ''}>${Number(b) === 0 ? 'Non-taxable' : `GST ${Number(b) / 100}%`}</option>`).join('');
  return `<label class="g-field"><span>Tax</span><select name="tax_bps" class="form-input">${options}</select></label>` +
    '<p class="muted" data-bk-exp-tax-note>The amount is what was paid, so any GST is taken as included in it.</p>';
}

function bkExpenseEditHtml(x) {
  const o = state.bk.billOpts;
  const r = bkExpenseEditOpts(x.entity_id);
  const head = `<section class="panel money-inline-panel section-gap" data-bk-exp-edit><div class="panel-head"><div><div class="panel-title">Change this expense</div>` +
    `<div class="muted">${esc(x.vendor || x.note || 'Expense')} on ${esc(bkDay(x.date))}. Once approved, the old entry is reversed and the corrected one posted.</div></div>` +
    '<button type="button" class="btn btn-secondary btn-sm" data-bk-exp-edit-cancel>Close</button></div><div class="panel-body">';
  if (!o || !r) return head + '<div class="loading">Loading the form…</div></div></section>';
  const opt = (value, label, chosen) => `<option value="${esc(value)}"${String(value) === String(chosen ?? '') ? ' selected' : ''}>${esc(label)}</option>`;
  const has = (list, id) => (list || []).some(a => Number(a.id) === Number(id));
  // The same lists, labels and limits as Record expense; a choice no longer offered there stays shown as it is.
  const groups = new Map();
  for (const a of r.items || []) {
    const g = a.account_type_label || 'Other';
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(opt(a.id, (a.code ? a.code + ' · ' : '') + a.name, x.expense_account_id));
  }
  const accounts = (has(r.items, x.expense_account_id) ? '' : opt(x.expense_account_id, 'The account it was posted to', x.expense_account_id)) +
    [...groups.entries()].map(([g, list]) => `<optgroup label="${esc(g)}">${list.join('')}</optgroup>`).join('');
  const vendorNow = x.vendor_id ? x.vendor_id : 'none';
  const vendors = '<option value="">Select a supplier</option>' + (has(r.parties, x.vendor_id) || !x.vendor_id ? '' : opt(x.vendor_id, x.vendor || 'Its supplier', vendorNow)) +
    (r.parties || []).map(v => opt(v.id, v.name, vendorNow)).join('') + opt('none', 'No supplier', vendorNow);
  const staffClaim = Boolean(x.staff_claim);
  const paid = staffClaim ? opt('', 'Paid by a staff member (a claim)', '') :
    '<option value="">Select an account</option>' + (has(r.paid_through, x.paid_through_id) ? '' : opt(x.paid_through_id, x.paid_through || 'Its paying account', x.paid_through_id)) +
    (r.paid_through || []).map(a => opt(a.id, a.name, x.paid_through_id)).join('');
  const customers = '<option value="">Select a customer</option>' + (has(r.customers, x.customer_id) || !x.customer_id ? '' : opt(x.customer_id, 'Its customer', x.customer_id)) +
    (r.customers || []).map(c => opt(c.id, c.name, x.customer_id)).join('');
  const projects = (o.projects || []).filter(pr => Number(pr.company_id) === Number(x.entity_id));
  const knownProject = !x.project_id || projects.some(pr => Number(pr.id) === Number(x.project_id));
  const field = (label, control) => `<label class="g-field"><span>${label}</span>${control}</label>`;
  return head + `<form id="bkExpenseEditForm" data-id="${Number(x.id)}"><fieldset class="form-section"><legend>What was spent</legend><div class="form-section-body">` +
    field('Date *', `<input type="date" name="date" class="form-input" required value="${esc(x.date)}">`) +
    field('Expense Account *', `<select name="expense_account_id" class="form-input" required>${accounts}</select>`) +
    field('Amount *', `<input name="amount" class="form-input" required inputmode="decimal" value="${(Number(x.amount_paise) / 100).toFixed(2)}">`) +
    bkExpenseTaxField(x, r) +
    `</div></fieldset><fieldset class="form-section"><legend>Who was paid and how</legend><div class="form-section-body">` +
    field('Paid Through *', `<select name="paid_through_id" class="form-input"${staffClaim ? ' disabled' : ' required'}>${paid}</select>`) +
    field('Supplier *', `<select name="vendor_id" class="form-input" required>${vendors}</select>`) +
    field('Who was paid? (only for No supplier)', `<input name="no_vendor_name" class="form-input" maxlength="120" value="${esc(x.no_vendor_name || '')}">`) +
    field('Invoice#', `<input name="reference_number" class="form-input" maxlength="80" value="${esc(x.reference_number || '')}">`) +
    `</div></fieldset><fieldset class="form-section"><legend>Billing and project</legend><div class="form-section-body">` +
    field('Customer Name', `<select name="customer_id" class="form-input">${customers}</select>`) +
    // A tick box, as on Record expense; it is sent only with a customer chosen.
    `<label class="zx-inline"><input type="checkbox" name="billable" value="true"${x.billable_flag ? ' checked' : ''}> <span>Billable</span></label>` +
    field('Project', `<select name="project_id" class="form-input"><option value="">Office / common costs</option>${knownProject ? '' : opt(x.project_id, x.project || 'Its project', x.project_id)}${projects.map(pr => opt(pr.id, pr.name, x.project_id)).join('')}</select>`) +
    `</div></fieldset><fieldset class="form-section"><legend>Notes and reason</legend><div class="form-section-body">` +
    field('Notes', `<textarea name="note" class="form-input" rows="3" maxlength="400">${esc(x.note || '')}</textarea>`) +
    field('Why *', '<input name="reason" class="form-input" required maxlength="400">') +
    '</div></fieldset><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send change for approval</button>' +
    '<button type="button" class="btn btn-secondary" data-bk-exp-edit-cancel>Cancel</button></div></form></div></section>';
}

// Only what the Change form changed, as the correction draft's fields. Throws when nothing changed.
function bkExpenseEditChanges(x, v) {
  const amount = bkParsePaise(v.amount);
  if (!amount) throw new Error('Enter an amount in rupees, like 1250.50.');
  const reason = String(v.reason || '').trim();
  if (!reason) throw new Error('Say why the expense is changing.');
  const data = {expense_id: Number(x.id), before_amount_paise: Number(x.amount_paise), amount_paise: amount, reason};
  const id = raw => (raw === '' || raw === undefined || raw === 'none' ? null : Number(raw));
  if (v.date && v.date !== x.date) data.date = v.date;
  if (v.vendor_id === '') throw new Error('Choose a supplier, or No supplier.');
  const vendor = id(v.vendor_id);
  if (vendor !== (x.vendor_id ?? null)) data.vendor_id = vendor;
  const payee = String(v.no_vendor_name || '').trim();
  if (vendor === null) {
    if (payee.length < 2) throw new Error('Say who was paid when you choose No supplier.');
    if (payee !== String(x.no_vendor_name || '')) data.no_vendor_name = payee;
  } else if (payee && payee !== String(x.no_vendor_name || '')) {
    throw new Error('Who was paid is only for No supplier. Clear it, or choose No supplier.');
  }
  if (v.paid_through_id !== undefined && !x.staff_claim && id(v.paid_through_id) !== (x.paid_through_id ?? null)) data.paid_through_id = id(v.paid_through_id);
  if (id(v.expense_account_id) !== (x.expense_account_id ?? null)) data.expense_account_id = id(v.expense_account_id);
  if (id(v.customer_id) !== (x.customer_id ?? null)) data.customer_id = id(v.customer_id);
  const billable = v.billable === 'true' || v.billable === true || v.billable === '1';
  if (billable && id(v.customer_id) === null) throw new Error('Choose a customer to make this expense billable.');
  if (billable !== Boolean(x.billable_flag)) data.billable = billable;
  if (id(v.project_id) !== (x.project_id ?? null)) data.project_id = id(v.project_id);
  if (Number(x.tax_lines) <= 1 && v.tax_bps !== undefined && v.tax_bps !== '') {
    const bps = Number(v.tax_bps);
    if (!Number.isInteger(bps) || bps < 0) throw new Error('Choose a GST rate for the expense.');
    if (bps !== Number(x.tax_bps || 0)) data.tax_bps = bps;
  }
  const ref = String(v.reference_number || '').trim();
  if (ref !== String(x.reference_number || '')) data.reference_number = ref;
  const note = String(v.note || '').trim();
  if (note !== String(x.note || '')) data.note = note;
  if (Object.keys(data).length === 4 && amount === Number(x.amount_paise)) throw new Error('Nothing is changed yet. Change a field first.');
  return data;
}

document.addEventListener('submit', async e => {
  const form = e.target.closest?.('#bkExpenseEditForm');
  if (!form) return;
  e.preventDefault();
  const x = (state.bk.expenses?.expenses || []).find(r => r.id === Number(form.dataset.id));
  if (!x) return;
  // A tick box counts only when ticked (its value is there either way).
  const v = Object.fromEntries([...form.elements].filter(el => el.name).map(el => [el.name, el.type === 'checkbox' ? (el.checked ? el.value : '') : el.value]));
  const button = form.querySelector('button[type="submit"]');
  try {
    const data = bkExpenseEditChanges(x, v);
    if (button) button.disabled = true;
    const res = await bkProposeExpenseChange('finance_correct_expense', data);
    state.bk.expenseEditId = null;
    notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Ticket #${res.ticket_id} sent for approval.`);
    bkRedrawExpenses();
  } catch (err) {
    notify(err.message, true);
    if (button) button.disabled = false;
  }
});

document.addEventListener('click', e => {
  if (!e.target.closest?.('[data-bk-exp-edit-cancel]')) return;
  if (state.view === 'expenses' && !mlLeaveEdit()) return;
  state.bk.expenseEditId = null;
  bkRedrawExpenses();
});

// The expenses list lives in a drawer that render() does not draw, so it is drawn again in place.
function bkRedrawExpenses() {
  if (state.view === 'expenses') { render(); return; }
  const box = document.querySelector('[data-bk-exp-list]')?.parentElement;
  if (box && state.bk.expenses) box.innerHTML = bkExpensesHtml(state.bk.expenses);
}

function bkProposeExpenseChange(kind, data) {
  return api('/api/finance-ledger/proposals', {
    method: 'POST',
    body: JSON.stringify({kind, data, evidence: 'Expense changed from the Books expenses list'}),
  });
}

function bkManualJournalFormHtml() {
  const opts = state.bk.journalOpts;
  if (!opts) return '<section class="panel section-gap"><div class="panel-body"><div class="loading">Loading accounts…</div></div></section>';
  const entId = opts.companies[0]?.id;
  const compOpts = opts.companies.map(c => `<option value="${Number(c.id)}">${esc(c.name)}</option>`).join('');
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><div class="panel-title">Manual journal</div><div class="panel-sub">Owner / accountant adjustment. Debits and credits must match.</div></div><button type="button" class="btn btn-secondary btn-sm" data-bk="close-panel">Close</button></div><div class="panel-body">` +
    `<form id="bkJournalForm" data-request-key="${esc(formRequestKey())}"><div class="g-form">` +
    `<label class="g-field"><span>Company</span><select name="entity_id" class="form-input" required>${compOpts}</select></label>` +
    `<label class="g-field"><span>Date</span><input type="date" name="entry_date" class="form-input" required value="${esc(opts.today || '')}" max="${esc(opts.today || '')}"></label>` +
    `<label class="g-field"><span>Reference</span><input name="reference" class="form-input" maxlength="120" placeholder="JV-001"></label>` +
    `<label class="g-field"><span>Narration</span><input name="narration" class="form-input" maxlength="400" required placeholder="Reason for entry"></label>` +
    `</div>` + (opts.companies.some(c => c.opening_allowed)
      ? `<label class="bk-opening-toggle"${opts.companies[0]?.opening_allowed ? '' : ' hidden'}><input type="checkbox" name="opening"> Opening balances: what each account held on the date above, when you start keeping books here. Allowed once, before the first entry.</label>`
      : '') +
    `<div id="bkJournalLines">${bkJournalLineRow(opts, entId, 'debit', false)}${bkJournalLineRow(opts, entId, 'credit', false)}</div>` +
    `<div class="money-balance-bar" id="bkJournalBalance" aria-live="polite">Debits: ₹0.00 · Credits: ₹0.00 · Enter debit and credit amounts</div>` +
    `<div class="money-form-actions"><button type="button" class="btn btn-secondary btn-sm" data-bk="add-jr-line">+ Add line</button>` +
    `<button type="submit" class="btn btn-primary" disabled>Send for approval</button><button type="button" class="btn btn-secondary" data-bk="close-panel">Cancel</button></div></form></div></section>`;
}

// Roles that may draft a change to the books (the server checks again on every request).
const BK_WRITE_ROLES = ['admin', 'manager', 'accounts'];

// Actions on one row of a supplier's payments: the voucher, and for a direct bill payment, a reversal.
function bkPaymentActions(x, role) {
  // Direct, bank and cash payments are numbered separately, so the links say which kind this payment is.
  // A row that does not say its kind gets no buttons, so a link can never open another payment with the same number.
  const payKind = x.pdf_kind || (x.direct ? 'direct' : '');
  if (!x.id || !payKind) return '';
  const kind = encodeURIComponent(payKind);
  const pdf = x.id ? `<a class="btn btn-secondary btn-sm" href="/api/books/payments/${Number(x.id)}/pdf?kind=${kind}" target="_blank" rel="noopener">Voucher PDF</a> <a class="btn btn-secondary btn-sm" href="/api/books/payments/${Number(x.id)}/remittance.pdf?kind=${kind}" target="_blank" rel="noopener">Remittance advice</a>` : '';
  const reverse = x.id && BK_WRITE_ROLES.includes(role)
    ? `<button type="button" class="btn btn-secondary btn-sm" data-bk="reverse-payment" data-id="${Number(x.id)}" data-pay-kind="${esc(payKind)}" data-ref="${esc(x.reference)}">Reverse payment</button>`
    : '';
  return [pdf, reverse].filter(Boolean).join(' ');
}

// A reversal is a new, approved entry: the payment stays on record and the bill is owed again.
/* Supplier advances and supplier credits are applied to a supplier's own bills (direct bills only: a bill from a
   purchase order is paid against its order). Applying one is a draft: the bill's balance drops once it is approved. */
function bkOpenDirectBills(d, entity) {
  return (d.bills || []).filter(b => b.direct_bill && b.id && Number(b.owed_paise) > 0 &&
    (entity == null || Number(b.entity_id) === Number(entity)));
}

function bkApplyButton(kind, id, ref, remaining, date, entity) {
  return `<button type="button" class="btn btn-secondary btn-sm" data-bk-apply-source data-kind="${esc(kind)}" data-id="${Number(id)}"` +
    ` data-ref="${esc(ref || '')}" data-remaining="${Number(remaining) || 0}" data-date="${esc(date || '')}" data-entity="${Number(entity) || 0}">Apply to a bill</button>`;
}

function bkApplyPanel(d) {
  const src = state.bk.applySource;
  if (!src) return '';
  const bills = bkOpenDirectBills(d, src.entity);
  if (!bills.length) return '';
  const noun = src.kind === 'vendor_credit' ? 'supplier credit' : 'advance';
  const first = bills[0];
  const amount = Math.min(Number(src.remaining) || 0, Number(first.owed_paise) || 0);
  const floor = [src.date, first.bill_date].filter(Boolean).sort().pop() || '';
  const day = [d.today, floor].filter(Boolean).sort().pop() || '';
  const options = bills.map(b => `<option value="${Number(b.id)}" data-owed="${Number(b.owed_paise)}" data-date="${esc(b.bill_date || '')}">` +
    `${esc(b.invoice_number)} · ${esc(bkRs(b.owed_paise))} owed</option>`).join('');
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><div class="panel-title">Apply ${esc(noun)} ${esc(src.ref)} to a bill</div>` +
    `<div class="panel-sub">${esc(bkRs(src.remaining))} available. The bill's balance drops once this is approved.</div></div>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-bk="apply-cancel">Close</button></div><div class="panel-body">` +
    `<form id="bkApplySourceForm" data-request-key="${esc(formRequestKey())}"><div class="g-form">` +
    `<label class="g-field"><span>Bill</span><select name="bill_id" class="form-input" required>${options}</select></label>` +
    `<label class="g-field"><span>Amount (₹)</span><input name="amount" class="form-input" inputmode="decimal" required value="${(amount / 100).toFixed(2)}"></label>` +
    `<label class="g-field"><span>Date applied</span><input type="date" name="allocation_date" class="form-input" required value="${esc(day)}" min="${esc(floor)}" max="${esc(d.today || '')}"></label>` +
    `</div><div class="row-actions section-gap"><button type="submit" class="btn btn-primary">Send for approval</button>` +
    `<button type="button" class="btn btn-secondary" data-bk="apply-cancel">Cancel</button></div></form></div></section>`;
}

document.addEventListener('click', e => {
  const open = e.target.closest('[data-bk-apply-source]');
  const cancel = e.target.closest('[data-bk="apply-cancel"]');
  if (!open && !cancel) return;
  state.bk.applySource = open ? {kind: open.dataset.kind, id: Number(open.dataset.id), ref: open.dataset.ref || '',
    remaining: Number(open.dataset.remaining) || 0, date: open.dataset.date || '', entity: Number(open.dataset.entity) || null} : null;
  render();
});

// Choosing another bill moves the amount and the earliest allowed date to fit that bill.
document.addEventListener('change', e => {
  const select = e.target.closest('#bkApplySourceForm select[name="bill_id"]');
  if (!select) return;
  const form = select.form, src = state.bk.applySource, opt = select.selectedOptions[0];
  if (!src || !opt) return;
  form.amount.value = (Math.min(src.remaining, Number(opt.dataset.owed) || 0) / 100).toFixed(2);
  const floor = [src.date, opt.dataset.date].filter(Boolean).sort().pop() || '';
  form.allocation_date.min = floor;
  if (floor && form.allocation_date.value < floor) form.allocation_date.value = floor;
});

document.addEventListener('submit', async e => {
  const form = e.target.closest('#bkApplySourceForm');
  if (!form) return;
  e.preventDefault();
  const dueBill = Number(form.dataset.dueBill);
  const note = dueBill ? form.credit_id.selectedOptions[0] : null;
  const src = note
    ? {kind: 'vendor_credit', id: Number(note.value), remaining: Math.min(Number(note.dataset.remaining), Number(form.dataset.available))}
    : state.bk.applySource;
  if (!src) return;
  const amount = bkParsePaise(form.amount.value);
  if (!bkAmountOk(form.amount.value) || amount <= 0 || amount > src.remaining) {
    const message = `Enter an amount up to ${bkRs(src.remaining)}.`;
    if (dueBill) form.querySelector('[data-bk-credit-error]').textContent = message;
    else notify(message, true);
    return;
  }
  const button = form.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  form.dataset.requestKey = form.dataset.requestKey || formRequestKey();
  try {
    const res = await api('/api/books/bills/allocate', {method: 'POST', body: JSON.stringify({
      bill_id: dueBill || Number(form.bill_id.value), source_kind: src.kind, source_id: src.id, amount_paise: amount,
      allocation_date: form.allocation_date.value, request_key: form.dataset.requestKey})});
    state.bk.applySource = null;
    if (dueBill) {
      form.closest('[data-bk-due-credit-panel]').replaceChildren();
      state.bk.activePanel = null;
      state.bk.dueData = null;
      state.bk.home = null;
    }
    notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Sent for approval (ticket #${res.ticket_id}).`);
    render();
    if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Applied credit ready');
  } catch (err) {
    if (dueBill) form.querySelector('[data-bk-credit-error]').textContent = err.message;
    else notify(err.message, true);
    if (button) button.disabled = false;
  }
});

/* A supplier's advances that still have money to apply. An advance that was never applied can be undone from here;
   one that was applied is undone bill by bill first. */
function bkSupplierAdvances(d) {
  const rows = d.unallocated_advances || [];
  if (!rows.length) return '';
  const canUndo = BK_WRITE_ROLES.includes(state.user?.role);
  const canApply = bkOpenDirectBills(d).length > 0;
  return `<div class="w-sub">Unused advances</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Reference</th><th>Date</th><th>Paid by</th><th class="num">Available</th><th>Actions</th></tr></thead><tbody>` +
    rows.map(a => `<tr><td><span class="code-mono">${esc(a.reference)}</span></td><td>${esc(bkDay(a.payment_date) || '-')}</td><td>${a.kind === 'cash' ? 'Cash' : 'Bank'}</td>` +
      `<td class="num">${esc(bkRs(a.remaining_paise))}</td><td><div class="money-row-actions">${canUndo && canApply && bkOpenDirectBills(d, a.entity_id).length
        ? bkApplyButton(a.kind === 'cash' ? 'cash_advance' : 'advance', a.id, a.reference, a.remaining_paise, a.payment_date, a.entity_id) : ''}${canUndo && Number(a.remaining_paise) > 0
        ? bkRefundButton(a.kind === 'cash' ? 'cash_advance' : 'advance', a, a.reference, a.remaining_paise, a.payment_date) : ''}${canUndo && Number(a.remaining_paise) === Number(a.amount_paise)
        ? `<button type="button" class="btn btn-secondary btn-sm" data-bk-undo-advance data-id="${Number(a.id)}" data-kind="${a.kind === 'cash' ? 'cash' : 'bank'}" data-ref="${esc(a.reference)}">Undo</button>` : ''}</div></td></tr>`).join('') +
    '</tbody></table></div>';
}

/* Credits a supplier gave (credit notes for returns or overcharges). A credit that is not used against a bill can be
   reversed from here; one that was used says why it cannot be. */
function bkSupplierCredits(d) {
  const rows = d.credits || [];
  if (!rows.length) return '';
  const canReverse = BK_WRITE_ROLES.includes(state.user?.role);
  const canApply = c => canReverse && bkOpenDirectBills(d, c.entity_id).length > 0;
  const status = c => c.reversed ? 'Reversed'
    : c.bill_number ? `Against bill ${esc(c.bill_number)}`
    : (c.applied_to || []).length ? `Used against bill ${esc(c.applied_to.join(', '))}`
    : 'Not used yet';
  return `<div class="w-sub">Supplier credits</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Credit note</th><th>Date</th><th class="num">Amount</th><th class="num">Unused</th><th>Status</th><th>Actions</th></tr></thead><tbody>` +
    rows.map(c => `<tr><td><span class="code-mono">${esc(c.note_number)}</span>${c.reason ? `<div class="muted">${esc(c.reason)}</div>` : ''}</td><td>${esc(bkDay(c.note_date) || '-')}</td>` +
      `<td class="num">${esc(bkRs(c.total_paise))}</td><td class="num">${esc(bkRs(c.unused_paise || 0))}</td><td>${status(c)}</td><td><div class="money-row-actions">${canApply(c) && !c.reversed && !c.bill_number && Number(c.unused_paise) > 0
        ? bkApplyButton('vendor_credit', c.id, c.note_number, c.unused_paise, c.note_date, c.entity_id) : ''}${canReverse && !c.reversed && !c.bill_number && Number(c.unused_paise) > 0
        ? bkRefundButton('vendor_credit', c, c.note_number, c.unused_paise, c.note_date) : ''}${canReverse && c.can_reverse
        ? `<button type="button" class="btn btn-secondary btn-sm" data-bk-reverse-credit data-id="${Number(c.id)}" data-ref="${esc(c.note_number)}">Reverse</button>`
        : (!c.reversed && c.blocked_reason ? `<span class="muted">${esc(c.blocked_reason)}</span>` : '')}</div></td></tr>`).join('') +
    '</tbody></table></div>';
}

/* Zoho's "Refund" on a vendor advance or vendor credit: the supplier paid money back. It comes into a bank or cash
   account and lowers what is left on the advance or credit. */
function bkRefundButton(kind, row, ref, remaining, date) {
  return `<button type="button" class="btn btn-secondary btn-sm" data-bk-refund-source data-kind="${esc(kind)}" data-id="${Number(row.id)}" ` +
    `data-entity="${Number(row.entity_id)}" data-ref="${esc(ref)}" data-remaining="${Number(remaining)}" data-date="${esc(date || '')}">Refund received</button>`;
}

function bkSupplierRefundPanel(d) {
  const src = state.bk.refundSource;
  if (!src) return '';
  const accounts = (d.refund_accounts || {})[String(src.entity)] || [];
  const noun = src.kind === 'vendor_credit' ? 'supplier credit' : 'advance';
  const day = [d.today, src.date].filter(Boolean).sort().pop() || '';
  const options = accounts.map(a => `<option value="${Number(a.id)}">${esc(a.name)}</option>`).join('');
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><div class="panel-title">Refund received on ${esc(noun)} ${esc(src.ref)}</div>` +
    `<div class="panel-sub">${esc(bkRs(src.remaining))} unused. Once approved, the money is in the account you pick and the ${esc(noun)} goes down by the same amount.</div></div>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-bk="refund-cancel">Close</button></div><div class="panel-body">` +
    (accounts.length ? `<form id="bkSupplierRefundForm" data-request-key="${esc(formRequestKey())}"><div class="g-form">` +
    `<label class="g-field"><span>Received into</span><select name="received_into_account_id" class="form-input" required>${options}</select></label>` +
    `<label class="g-field"><span>Amount (₹)</span><input name="amount" class="form-input" inputmode="decimal" required value="${(Number(src.remaining) / 100).toFixed(2)}"></label>` +
    `<label class="g-field"><span>Date received</span><input type="date" name="refund_date" class="form-input" required value="${esc(d.today || day)}" min="${esc(src.date || '')}" max="${esc(d.today || '')}"></label>` +
    `<label class="g-field"><span>Reference (UTR or cheque no.)</span><input name="reference" class="form-input" maxlength="120" required></label>` +
    `</div><div class="row-actions section-gap"><button type="submit" class="btn btn-primary">Send for approval</button>` +
    `<button type="button" class="btn btn-secondary" data-bk="refund-cancel">Cancel</button></div></form>`
      : '<p class="muted">This company has no bank or cash account to receive the refund into. Add one under Chart of accounts first.</p>') +
    '</div></section>';
}

/* Refunds this supplier paid back, each with Undo until it is matched on a bank statement. */
function bkSupplierRefunds(d) {
  const rows = d.supplier_refunds || [];
  if (!rows.length) return '';
  const canUndo = BK_WRITE_ROLES.includes(state.user?.role);
  const from = r => r.source_kind === 'vendor_credit'
    ? `Supplier credit ${((d.credits || []).find(c => c.id === r.source_id) || {}).note_number || ''}`
    : `${r.source_kind === 'cash_advance' ? 'Cash advance' : 'Advance'} ${((d.unallocated_advances || []).find(a => a.id === r.source_id && (a.kind === 'cash') === (r.source_kind === 'cash_advance')) || {}).reference || ''}`;
  return `<div class="w-sub">Refunds received</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Reference</th><th>Date</th><th>From</th><th class="num">Amount</th><th>Actions</th></tr></thead><tbody>` +
    rows.map(r => `<tr><td><span class="code-mono">${esc(r.reference)}</span></td><td>${esc(bkDay(r.refund_date))}</td><td>${esc(from(r).trim())}</td>` +
      `<td class="num">${esc(bkRs(r.amount_paise))}</td><td>${canUndo && r.can_undo
        ? `<button type="button" class="btn btn-secondary btn-sm" data-bk-undo-refund data-id="${Number(r.id)}" data-ref="${esc(r.reference)}">Undo</button>`
        : (r.can_undo ? '' : '<span class="muted">Matched on a bank statement</span>')}</td></tr>`).join('') +
    '</tbody></table></div>';
}

function bkProposeSupplierRefund(src, form) {
  return api('/api/universal/proposals', {
    method: 'POST',
    body: JSON.stringify({
      kind: 'finance_supplier_refund',
      evidence: 'Refund received from a supplier, recorded on the supplier page',
      data: {source_kind: src.kind, source_id: src.id, received_into_account_id: Number(form.received_into_account_id.value),
        amount_paise: bkParsePaise(form.amount.value), refund_date: form.refund_date.value,
        reference: String(form.reference.value || '').trim(), idempotency_key: form.dataset.requestKey},
    }),
  });
}

function bkProposeSupplierRefundUndo(id, reason) {
  return api('/api/universal/proposals', {
    method: 'POST',
    body: JSON.stringify({kind: 'finance_reverse_supplier_refund', evidence: 'Undo a supplier refund from the supplier page',
      data: {refund_id: Number(id), reason}}),
  });
}

document.addEventListener('click', e => {
  const open = e.target.closest('[data-bk-refund-source]');
  const cancel = e.target.closest('[data-bk="refund-cancel"]');
  if (open || cancel) {
    state.bk.refundSource = open ? {kind: open.dataset.kind, id: Number(open.dataset.id), entity: Number(open.dataset.entity),
      ref: open.dataset.ref || '', remaining: Number(open.dataset.remaining) || 0, date: open.dataset.date || ''} : null;
    render();
    if (open) document.querySelector('#bkSupplierRefundForm select, #bkSupplierRefundForm input')?.focus();
    return;
  }
  const undo = e.target.closest('[data-bk-undo-refund]');
  if (!undo) return;
  askText(`Why undo refund ${undo.dataset.ref || ''}? An undo is drafted for approval. Once approved, the money is back on the supplier's advance or credit; the original entry and its undo stay in the ledger history.`, '', 'Draft undo')
    .then(async reason => {
      if (!reason || String(reason).trim().length < 5) { if (reason) notify('Give a reason of at least 5 characters.', true); return; }
      undo.disabled = true;
      try {
        const res = await bkProposeSupplierRefundUndo(undo.dataset.id, String(reason).trim());
        notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Undo #${res.ticket_id} sent for approval.`);
      } catch (err) {
        notify(err.message, true);
        undo.disabled = false;
      }
    });
});

document.addEventListener('submit', async e => {
  const form = e.target.closest('#bkSupplierRefundForm');
  if (!form) return;
  e.preventDefault();
  const src = state.bk.refundSource;
  if (!src) return;
  const amount = bkParsePaise(form.amount.value);
  if (amount <= 0 || amount > src.remaining) { notify(`Enter an amount up to ${bkRs(src.remaining)}.`, true); return; }
  const button = form.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  try {
    const res = await bkProposeSupplierRefund(src, form);
    state.bk.refundSource = null;
    notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Sent for approval (ticket #${res.ticket_id}).`);
    render();
    if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Supplier refund ready');
  } catch (err) {
    notify(err.message, true);
    if (button) button.disabled = false;
  }
});

function bkProposeCreditReversal(id, reason) {
  return api('/api/universal/proposals', {
    method: 'POST',
    body: JSON.stringify({
      kind: 'finance_reverse_vendor_credit',
      evidence: 'Reverse a supplier credit from the supplier page',
      data: {vendor_credit_id: Number(id), reason},
    }),
  });
}

function bkProposeAdvanceUndo(id, kind, reason) {
  return api('/api/universal/proposals', {
    method: 'POST',
    body: JSON.stringify({
      kind: 'finance_reverse_advance',
      evidence: 'Undo an unused supplier advance from the supplier page',
      data: {[kind === 'cash' ? 'cash_advance_id' : 'advance_id']: Number(id), reason},
    }),
  });
}

function bkProposePaymentReversal(paymentId, reason, payKind = 'direct') {
  // A direct-bill payment and a purchase-order bill payment (bank or cash) are reversed by different entries.
  const id = Number(paymentId);
  const kind = payKind === 'direct' ? 'finance_reverse_direct_bill_payment' : 'finance_reverse_payment';
  const data = payKind === 'direct' ? {payment_id: id, reason}
    : payKind === 'po_cash' ? {cash_payment_id: id, reason} : {payment_id: id, reason};
  return api('/api/universal/proposals', {
    method: 'POST',
    body: JSON.stringify({kind, evidence: 'Reverse a supplier payment from the supplier page', data}),
  });
}

/* One bill on the contact page. Purchase-order bills and direct bills are numbered separately, so only a direct
   bill gets the Details and PDF buttons, which look bills up by direct-bill number. */
function bkPartyBillRow(b) {
  const invoiceDate = b.bill_date ? `Bill date ${esc(bkDay(b.bill_date))}` : 'Date unknown';
  const terms = b.payment_terms_days === 0 ? 'Due on receipt' : `${Number(b.payment_terms_days)} days`;
  const due = b.due_date ? ` · Due ${esc(bkDay(b.due_date))}${b.payment_terms_days == null ? '' : ` · ${terms}`}` : '';
  const pdf = !b.id ? '' : !b.direct_bill ? '<span class="muted">From a purchase order</span>' : `<div class="money-row-actions"><button type="button" class="btn btn-secondary btn-sm" data-dp-open data-dp-kind="bill" data-dp-id="${Number(b.id)}" data-dp-title="${esc(b.invoice_number)}">Details</button><a class="btn btn-secondary btn-sm" href="/api/books/bills/${Number(b.id)}/pdf" target="_blank" rel="noopener">PDF</a></div>`;
  return `<tr><td><span class="code-mono">${esc(b.invoice_number)}</span><div class="muted">${invoiceDate}${due}</div>${b.attachments?.length ? approvalFiles(b) : ''}</td><td class="num">${esc(bkRs(b.amount_paise))}</td><td class="num">${esc(bkRs(b.paid_paise))}</td><td class="num">${esc(bkRs(b.owed_paise))}</td><td class="num">${esc(bkDueText(b))}</td><td>${pdf}</td></tr>`;
}

/* One invoice on a client's contact page. A reversed invoice owes nothing, so without its mark it would read as paid. */
function bkClientInvoiceRow(inv) {
  const owed = Number(inv.owed_paise) || 0;
  const status = inv.reversed ? pill('Reversed', 'gray')
    : owed <= 0 ? pill('Paid', 'good')
    : owed < Number(inv.total_paise) ? pill('Part-paid', 'warn') : pill('Unpaid', 'warn');
  return `<tr><td><span class="code-mono">${esc(inv.invoice_number)}</span></td><td>${esc(bkDay(inv.invoice_date))}</td><td>${esc(bkDay(inv.due_date))}</td>` +
    `<td class="num">${esc(bkRs(inv.total_paise))}</td><td class="num">${inv.reversed ? '-' : esc(bkRs(owed))}</td><td>${status}</td>` +
    `<td><div class="money-row-actions"><button type="button" class="btn btn-secondary btn-sm" data-dp-open data-dp-kind="invoice" data-dp-id="${Number(inv.id)}" data-dp-title="${esc(inv.invoice_number)}">Details</button>` +
    `<a class="btn btn-secondary btn-sm" href="/api/sales/invoices/${Number(inv.id)}/pdf" target="_blank" rel="noopener">PDF</a></div></td></tr>`;
}

function bkPartyView() {
  if (!state.bk.partyId) return head('Contact', 'Choose a contact.') + empty('☎', 'No contact chosen', 'Open one from Books or from search.');
  if (!state.bk.party || state.bk.party.party.id !== state.bk.partyId) {
    bkLoad('party', state.bk.partyId);
    return head('Contact', 'Loading…') + '<div class="loading">Loading…</div>';
  }
  const d = state.bk.party, p = d.party;
  const bills = (d.bills || []).map(bkPartyBillRow).join('');
  const hasOpenBills = (d.bills || []).some(b => Number(b.owed_paise) > 0);
  const openBillCount = (d.bills || []).filter(b => Number(b.owed_paise) > 0).length;
  const payments = d.payments || [];
  const pays = payments.map(x => {
    const acts = bkPaymentActions(x, state.user?.role);
    return `<tr><td><span class="code-mono">${esc(x.reference)}</span><div class="muted">${x.payment_date ? esc(bkDay(x.payment_date)) : 'Date unknown'}</div>${x.attachments?.length ? approvalFiles(x) : ''}</td><td class="num">${esc(bkRs(x.amount_paise))}</td><td>${x.kind === 'cash' ? 'Cash' : x.matched ? pill('Matched', 'good') : pill('Not matched', 'warn')}</td><td>${acts ? `<div class="money-row-actions">${acts}</div>` : ''}</td></tr>`;
  }).join('');
  const projects = d.projects.map(x => {
    const roles = (x.roles || []).map(role => pill(role[0].toUpperCase() + role.slice(1), 'gray')).join(' ');
    const amounts = d.amounts ? [x.spending_paise ? `Spent ${bkRs(x.spending_paise)}` : '',
      x.billed_paise ? `Billed ${bkRs(x.billed_paise)}` : ''].filter(Boolean).join(' · ') : '';
    return `<li><button type="button" class="cx-link" data-project-open="${Number(x.id)}">${esc(x.name)}</button> ${roles}${amounts ? `<div class="muted">${esc(amounts)}</div>` : ''}</li>`;
  }).join('');
  const backBar = `<div class="money-toolbar"><div class="money-toolbar-group"><button type="button" class="btn btn-secondary btn-sm" data-bk="back-books">← Back to Books</button></div>` +
    (d.amounts && p.kind !== 'client' ? `<div class="money-toolbar-group"><button type="button" class="btn btn-primary btn-sm" data-bk="party-add-bill" data-vendor="${Number(p.id)}">+ Add bill</button>` +
      `<button type="button" class="btn btn-secondary btn-sm" data-bk="open-vendor-credit" data-vendor="${Number(p.id)}">Supplier credit</button>` +
      (hasOpenBills ? `<button type="button" class="btn btn-accent btn-sm" data-bk="party-pay-bills" data-vendor="${Number(p.id)}" data-vendor-name="${esc(p.name)}">Pay open bills (${openBillCount})</button>` : '') + `</div>` : '') +
    `</div>`;
  const metaItems = [['Type', {vendor: 'Supplier', client: 'Client'}[p.kind] || p.kind], ...bkPartyDetails(p)]
    .map(([k, v]) => `<div class="money-meta-item"><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
  const isClient = p.kind === 'client' || Boolean(d.client_statement);
  const cs = d.client_statement;
  const clientSection = isClient && d.amounts
    ? `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Client receivables &amp; invoices</div><div class="panel-sub">${esc(bkRs(cs?.receivable_paise || 0))} still to collect${cs?.unallocated_advance_paise ? ` · ${esc(bkRs(cs.unallocated_advance_paise))} paid in advance, not yet used on an invoice` : ''}</div></div><a class="btn btn-secondary btn-sm" href="/api/sales/clients/${Number(p.id)}/statement.pdf" target="_blank" rel="noopener">Download statement (PDF)</a></div><div class="panel-body">` +
      `<div class="v-tiles section-gap"><div class="v-tile"><div class="v-tile-value">${esc(bkRs(cs?.receivable_paise || 0))}</div><div class="v-tile-label">Open receivable</div></div>${cs?.unapplied_credit_paise ? `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(cs.unapplied_credit_paise))}</div><div class="v-tile-label">Credit notes not on an invoice</div></div><div class="v-tile"><div class="v-tile-value">${esc(bkRs(cs.balance_due_paise))}</div><div class="v-tile-label">Balance after credit notes</div></div>` : ''}<div class="v-tile"><div class="v-tile-value">${esc(bkRs(cs?.unallocated_advance_paise || 0))}</div><div class="v-tile-label">Unallocated retainers</div></div></div>` +
      (cs?.invoices?.length
        ? `<div class="w-sub">Invoices</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Invoice</th><th>Date</th><th>Due date</th><th class="num">Total</th><th class="num">Still owed</th><th>Status</th><th>Actions</th></tr></thead><tbody>${cs.invoices.map(bkClientInvoiceRow).join('')}</tbody></table></div>`
        : '<p class="muted">No client invoices yet.</p>') +
      (cs?.payments?.length
        ? `<div class="w-sub">Payments received</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Reference</th><th>Date</th><th>Invoice</th><th class="num">Amount</th><th class="num">TDS</th></tr></thead><tbody>${cs.payments.map(pay => `<tr><td>${esc(pay.reference || '-')}</td><td>${esc(bkDay(pay.receipt_date))}</td><td><span class="code-mono">${esc(pay.invoice_number)}</span></td><td class="num">${esc(bkRs(pay.amount_paise))}</td><td class="num">${pay.tds_paise ? esc(bkRs(pay.tds_paise)) : '-'}</td></tr>`).join('')}</tbody></table></div>`
        : '') +
      (cs?.credit_notes?.length
        ? `<div class="w-sub">Credit notes not tied to an invoice</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Credit note</th><th>Date</th><th class="num">Amount</th><th>Actions</th></tr></thead><tbody>${cs.credit_notes.map(cn => `<tr><td><span class="code-mono">${esc(cn.note_number)}</span>${cn.reason ? `<div class="muted">${esc(cn.reason)}</div>` : ''}</td><td>${esc(bkDay(cn.note_date))}</td><td class="num">${esc(bkRs(cn.total_paise))}</td><td><a class="btn btn-secondary btn-sm" href="/api/sales/credit-notes/${Number(cn.id)}/pdf" target="_blank" rel="noopener">PDF</a></td></tr>`).join('')}</tbody></table></div>`
        : '') +
      (cs?.advances?.length
        ? `<div class="w-sub">Retainers</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Reference</th><th>Date</th><th class="num">Available</th></tr></thead><tbody>${cs.advances.map(adv => `<tr><td>${esc(adv.reference)}</td><td>${esc(bkDay(adv.receipt_date))}</td><td class="num">${esc(bkRs(adv.remaining_paise))}</td></tr>`).join('')}</tbody></table></div>`
        : '') +
      `</div></section>`
    : '';
  const supplierSection = !isClient && d.amounts
    ? `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Supplier balances</div><div class="panel-sub">${esc(bkRs(d.owed_paise))} in open bills${d.unallocated_advance_paise ? ` · ${esc(bkRs(d.unallocated_advance_paise))} paid in advance, not yet used on a bill` : ''}</div></div><a class="btn btn-secondary btn-sm" href="${esc(bkPartyUrl(p.id, '/statement.pdf'))}" target="_blank" rel="noopener">Download statement (PDF)</a></div><div class="panel-body">${bkCreditBalanceHtml(d.owed_paise, d.available_supplier_credit_paise)}${bkAgeing(d.ageing)}` +
      bkSupplierAccount(d.account) +
      (bills ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Invoice</th><th class="num">Bill</th><th class="num">Paid</th><th class="num">Owed</th><th class="num">Due</th><th>Actions</th></tr></thead><tbody>${bills}</tbody></table></div>` : '<p class="muted">No bills.</p>') +
      bkSupplierAdvances(d) +
      bkSupplierCredits(d) +
      bkApplyPanel(d) +
      bkSupplierRefundPanel(d) +
      bkSupplierRefunds(d) +
      '</div></section>' +
      `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Payments</div></div><div class="panel-body">${pays ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Reference</th><th class="num">Amount</th><th>Bank</th><th>Actions</th></tr></thead><tbody>${pays}</tbody></table></div>` : '<p class="muted">No payments.</p>'}</div></section>`
    : '';
  return head(p.name, [p.kind, p.trade, p.phone].filter(Boolean).join(' · ')) + backBar +
    `<section class="panel"><div class="panel-head"><div class="panel-title">Contact</div>${bkMayEditParty() && !state.bk.partyEdit ? '<button type="button" class="btn btn-secondary btn-sm" data-bk="party-edit">Edit details</button>' : ''}</div><div class="panel-body">${state.bk.partyEdit ? bkPartyEditForm(p) : `<dl class="money-meta-grid">${metaItems}</dl>`}</div></section>` +
    `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Projects</div></div><div class="panel-body">${projects ? `<ul>${projects}</ul>` : '<p class="muted">Not on any project you can see.</p>'}</div></section>` +
    clientSection + supplierSection;
}

// Zoho's statement of account for a supplier: what was owed when the period began, each bill, payment and credit with
// the balance after it, and what was owed at the end.
function bkSupplierAccount(acc) {
  if (!acc) return '';
  const label = {bill: 'Bill', payment: 'Payment', advance_applied: 'Advance applied', supplier_credit: 'Supplier credit', refund: 'Refund received'};
  const money = paise => paise ? esc(bkRs(paise)) : '';
  const from = state.bk.partyFrom || '';
  const to = state.bk.partyTo || '';
  const rows = [`<tr><th scope="row" colspan="5">${from ? `Opening balance on ${esc(from)}` : 'Opening balance'}</th><td class="num">${esc(bkRs(acc.opening_balance_paise))}</td></tr>`,
    ...acc.activity.map(r => `<tr><td>${esc(bkDay(r.date))}</td><th scope="row">${esc(label[r.kind] || r.kind)} ${esc(r.reference || '')}</th><td>${esc(r.detail || '')}</td>
      <td class="num">${money(r.charge_paise)}</td><td class="num">${money(r.credit_paise)}</td><td class="num">${esc(bkRs(r.balance_paise))}</td></tr>`),
    `<tr><th scope="row" colspan="5">${to ? `Closing balance on ${esc(to)}` : 'Closing balance'}</th><td class="num"><strong>${esc(bkRs(acc.closing_balance_paise))}</strong></td></tr>`];
  return `<div class="w-sub">Account for this period</div>
    <div class="money-inline-filter"><label class="g-field"><span>From</span><input type="date" class="form-input" id="bkPartyFrom" value="${esc(from)}"></label>
    <label class="g-field"><span>To</span><input type="date" class="form-input" id="bkPartyTo" value="${esc(to)}"></label></div>` +
    (acc.activity.length ? '' : '<p class="muted">Nothing was billed, paid or credited in this period.</p>') +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Item</th><th>Details</th><th class="num">Billed</th><th class="num">Paid or credited</th><th class="num">Balance</th></tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
}

// Edit a client's or supplier's details (BOOKS_PROJECTS_GAPS A7). The change is a draft until a person approves it.
function bkMayEditParty() { return roleIn('MONEY_READ_ROLES'); }

// What the contact page lists: every field the New and Edit forms collect, with the same labels, shown as read.
function bkPartyDetails(p) {
  const kind = p.kind === 'vendor' ? 'vendor' : 'client';
  const gst = Object.fromEntries(PARTY_GST_TREATMENTS[kind]);
  return partyFields(kind).filter(f => f.name !== 'name').map(f => {
    const raw = p[f.name];
    if ((raw == null || raw === '') && f.name === 'gst_treatment') return [f.label.replace(/\s*\*$/, ''), 'Not set'];
    if (raw == null || raw === '') return null;
    const shown = f.name === 'gst_treatment' ? (gst[raw] || String(raw).replace(/_/g, ' '))
      : f.name === 'payment_terms_days' ? `${Number(raw)} days` : String(raw);
    return [f.label.replace(/\s*\*$/, ''), shown];
  }).filter(Boolean);
}

// Only what the Edit details form changed. A field left as it was is not sent, so "Not set" stays not set; cleared
// payment terms are sent as null, which the server reads as "the usual terms".
function bkPartyEditChanges(values, saved) {
  const out = {};
  for (const [name, value] of Object.entries(values)) {
    if (value !== (saved[name] ?? (name === 'payment_terms_days' ? null : ''))) out[name] = value;
  }
  return out;
}

function bkPartyEditForm(p) {
  const kind = p.kind === 'vendor' ? 'vendor' : 'client';
  return `<form id="bkPartyEditForm" data-party="${Number(p.id)}"><div class="g-form">` + partyFieldsHtml(kind, p) +
    `</div>${kind === 'client' ? '<p class="muted">A new name or phone also shows on this client’s projects once approved.</p>' : ''}` +
    '<div class="row-actions section-gap"><button type="submit" class="btn btn-primary">Send for approval</button>' +
    '<button type="button" class="btn btn-secondary" data-bk="party-edit-cancel">Cancel</button></div></form>';
}

document.addEventListener('click', e => {
  const b = e.target.closest('[data-bk="party-edit"], [data-bk="party-edit-cancel"]');
  if (!b) return;
  state.bk.partyEdit = b.dataset.bk === 'party-edit';
  render();
});

document.addEventListener('submit', async e => {
  const form = e.target.closest('#bkPartyEditForm');
  if (!form) return;
  e.preventDefault();
  const p = state.bk.party?.party;
  if (!p) return;
  const body = {request_key: form.dataset.requestKey || formRequestKey()};
  form.dataset.requestKey = body.request_key;
  const values = partyFormValues(form, p.kind === 'vendor' ? 'vendor' : 'client');
  const gstError = partyGstinMissing(values);
  if (gstError) { notify(gstError, true); return; }
  Object.assign(body, bkPartyEditChanges(values, p));
  const button = form.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  try {
    await api(`/api/books/parties/${Number(form.dataset.party)}/edit`, {method: 'POST', body: JSON.stringify(body)});
    state.bk.partyEdit = false;
    notify(typeof draftSentMessage === 'function' ? draftSentMessage() : 'Change sent for approval.');
    render();
  } catch (err) {
    notify(err.message, true);
    if (button) button.disabled = false;
  }
});

const BK_VIEWS = {books: ['Books', bkHomeView], party: ['Contact', bkPartyView]};
const _bkRender = render;
render = function () {
  const v = BK_VIEWS[state.view];
  if (!v) { _bkRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = v[1]().replace(/STUDIOOS \/ [A-Z]+/, 'STUDIOOS / ' + v[0].toUpperCase());
  $('breadcrumb').textContent = state.view === 'party' && state.bk.party ? state.bk.party.party.name : v[0];
  document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === 'books'));
};

function openParty(id) { Object.assign(state.bk, {partyId: Number(id), party: null, loading: null, partyEdit: false, applySource: null, refundSource: null, partyFrom: '', partyTo: ''}); switchView('party'); }

async function openBooksDue() {
  const session = state.session;
  state.bk.dueOpen = true;
  if (state.view === 'books') render();
  else switchView('books');
  try {
    const data = await api('/api/books/bills-due');
    if (state.session !== session) return;
    state.bk.dueData = data;
    if (state.view === 'books') render();
  } catch (error) { notify(error.message, true); }
}

const _bkSwitchView = switchView;
switchView = function (view) {
  if (view === 'books') {
    state.bk.home = null;
    state.bk.loading = null;
  }
  return _bkSwitchView(view);
};

document.addEventListener('click', e => {
  const reverseCredit = e.target.closest('[data-bk-reverse-credit]');
  if (reverseCredit) {
    const ref = reverseCredit.dataset.ref || 'this credit';
    askText(`Why reverse supplier credit ${ref}? A reversal is drafted for approval. Once it is approved, the supplier is owed this amount again; the credit and its reversal stay in the ledger history.`, '', 'Draft reversal')
      .then(async reason => {
        const text = String(reason || '').trim();
        if (!text) return;
        if (text.length < 5) { notify('Give a short reason (at least 5 characters).', true); return; }
        reverseCredit.disabled = true;
        try {
          const res = await bkProposeCreditReversal(reverseCredit.dataset.id, text);
          notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Reversal #${res.ticket_id} sent for approval.`);
          if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Credit reversal ready');
        } catch (err) {
          notify(err.message, true);
          reverseCredit.disabled = false;
        }
      });
    return;
  }
  const undoAdvance = e.target.closest('[data-bk-undo-advance]');
  if (undoAdvance) {
    const ref = undoAdvance.dataset.ref || 'this advance';
    askText(`Why undo advance ${ref}? An undo is drafted for approval. Once it is approved, the advance leaves this list and the money goes back to the account it was paid from; the original entry and its undo stay in the ledger history.`, '', 'Draft undo')
      .then(async reason => {
        if (!reason || !String(reason).trim()) return;
        undoAdvance.disabled = true;
        try {
          const res = await bkProposeAdvanceUndo(undoAdvance.dataset.id, undoAdvance.dataset.kind, String(reason).trim());
          notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Undo #${res.ticket_id} sent for approval.`);
        } catch (err) {
          notify(err.message, true);
          undoAdvance.disabled = false;
        }
      });
    return;
  }
  const billsFilter = e.target.closest('[data-bk-bills-filter]');
  if (billsFilter) {
    const bar = billsFilter.parentElement;
    bar.querySelectorAll('[data-bk-bills-filter]').forEach(b => {
      const on = b === billsFilter;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', String(on));
    });
    bkFilterAllBills(bar.parentElement);
    return;
  }
  const reverseEntry = e.target.closest('[data-bk-reverse-entry]');
  if (reverseEntry) {
    const ref = reverseEntry.dataset.ref || 'this entry';
    askText(`Why reverse ${ref}? A reversing entry is drafted for approval. Once it is approved, the amounts go back to where they were; the original entry and its reversal stay in the ledger history.`, '', 'Draft reversal')
      .then(async reason => {
        if (!reason || !String(reason).trim()) return;
        reverseEntry.disabled = true;
        try {
          const res = await bkProposeEntryReversal(reverseEntry.dataset.kind, reverseEntry.dataset.id, String(reason).trim());
          notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Reversal #${res.ticket_id} sent for approval.`);
        } catch (err) {
          notify(err.message, true);
          reverseEntry.disabled = false;
        }
      });
    return;
  }
  const expenseAction = e.target.closest('[data-bk-expense-action]');
  if (expenseAction && !expenseAction.disabled) {
    const id = Number(expenseAction.dataset.id);
    const ref = expenseAction.dataset.ref || 'this expense';
    (async () => {
      if (expenseAction.dataset.bkExpenseAction === 'edit') {
        state.bk.expenseEditId = id;
        if (!state.bk.billOpts) {
          api('/api/books/bill-options').then(r => { state.bk.billOpts = r; bkRedrawExpenses(); }).catch(err => notify(err.message, true));
        }
        const row = (state.bk.expenses?.expenses || []).find(r => r.id === id);
        if (row && !bkExpenseEditOpts(row.entity_id)) {
          api('/api/finance-ledger/entry-form/' + Number(row.entity_id))
            .then(r => { state.bk.expenseOpts = {...(state.bk.expenseOpts || {}), [Number(row.entity_id)]: r}; bkRedrawExpenses(); })
            .catch(err => notify(err.message, true));
        }
        bkRedrawExpenses();
        document.querySelector('[data-bk-exp-edit]')?.scrollIntoView?.({block: 'start'});
        return;
      }
      const reason = await askText(`Why reverse ${ref}? A reversing entry is drafted for approval; the expense and its reversal stay in the ledger history.`, '', 'Draft reversal');
      if (!reason || !String(reason).trim()) return;
      expenseAction.disabled = true;
      try {
        const res = await bkProposeExpenseChange('finance_reverse_expense', {expense_id: id, reason: String(reason).trim()});
        notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Ticket #${res.ticket_id} sent for approval.`);
      } catch (err) {
        notify(err.message, true);
        expenseAction.disabled = false;
      }
    })();
    return;
  }
  const reversePayment = e.target.closest('[data-bk="reverse-payment"]');
  if (reversePayment) {
    const ref = reversePayment.dataset.ref || 'this payment';
    askText(`Why reverse ${ref}? A reversing entry is drafted for approval. Once it is approved, the bill is owed again and the payment leaves this list; the original payment and its reversal stay in the ledger history.`, '', 'Draft reversal')
      .then(async reason => {
        if (!reason || !String(reason).trim()) return;
        reversePayment.disabled = true;
        try {
          const res = await bkProposePaymentReversal(reversePayment.dataset.id, String(reason).trim(), reversePayment.dataset.payKind || 'direct');
          notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Reversal #${res.ticket_id} sent for approval.`);
        } catch (err) {
          notify(err.message, true);
          reversePayment.disabled = false;
        }
      });
    return;
  }
  const closePanel = e.target.closest('[data-bk="close-panel"]');
  if (closePanel) {
    if (closePanel.closest('#senseDrawer')) closeSenseDrawer();
    state.bk.activePanel = null;
    state.bk.dueFilterVendor = null;
    render();
    return;
  }
  if (e.target.closest('[data-bk="back-books"]')) {
    switchView('books');
    return;
  }
  const invoices = e.target.closest('[data-bk-invoices]');
  if (invoices) {
    Object.assign(salesBook(), {
      companyId: Number(invoices.dataset.bkInvoices), tab: 'invoices', statusFilter: 'unpaid',
      q: '', form: null, loaded: false, clientId: null, statement: null, fromBooks: true,
    });
    switchView('sales');
    return;
  }
  const vcBtn = e.target.closest('[data-bk="open-vendor-credit"]');
  if (vcBtn && typeof salesBook === 'function') {
    const sb = salesBook();
    sb.tab = 'credits';
    sb.form = {type: 'credit', vendor: true, id: null, key: formRequestKey(),
      saved: {party_id: Number(vcBtn.dataset.vendor) || null}};
    switchView('sales');
    return;
  }
  const partyAddBill = e.target.closest('[data-bk="party-add-bill"]');
  if (partyAddBill) {
    state.bk.activePanel = 'bill';
    state.bk.billPrefillVendor = Number(partyAddBill.dataset.vendor) || null;
    if (!state.bk.billOpts) {
      api('/api/books/bill-options').then(r => { state.bk.billOpts = r; render(); }).catch(err => notify(err.message, true));
    }
    switchView('books');
    return;
  }
  const applyDueCredit = e.target.closest('[data-bk-due-credit]');
  const cancelDueCredit = e.target.closest('[data-bk-due-credit-cancel]');
  if (applyDueCredit || cancelDueCredit) {
    const panel = e.target.closest('.money-inline-panel').querySelector('[data-bk-due-credit-panel]');
    if (cancelDueCredit) { panel.replaceChildren(); return; }
    const d = state.bk.dueData;
    const bill = [...d.overdue, ...d.due_this_week, ...d.due_later].find(
      row => row.kind === 'direct_bill' && Number(row.bill_id) === Number(applyDueCredit.dataset.bkDueCredit));
    if (!bill?.supplier_credits?.length) return;
    panel.innerHTML = bkDueCreditForm(bill, d.today);
    const form = panel.querySelector('form');
    bkUpdateCreditPreview(form);
    form.credit_id.focus();
    return;
  }
  const partyPayBills = e.target.closest('[data-bk="party-pay-bills"]');
  if (partyPayBills) {
    state.bk.activePanel = 'due';
    state.bk.dueFilterVendor = {id: Number(partyPayBills.dataset.vendor) || 0, name: partyPayBills.dataset.vendorName || 'Supplier'};
    state.bk.dueData = null;
    api('/api/books/bills-due').then(r => { state.bk.dueData = r; render(); }).catch(err => notify(err.message, true));
    switchView('books');
    return;
  }
  if (e.target.closest('[data-bk="due-clear-vendor"]')) {
    state.bk.dueFilterVendor = null;
    render();
    return;
  }
  const toggleVendor = e.target.closest('[data-bk="toggle-vendor"]');
  if (toggleVendor) {
    state.bk.activePanel = state.bk.activePanel === 'vendor' ? null : 'vendor';
    render();
    return;
  }
  const toggleTransfer = e.target.closest('[data-bk="toggle-transfer"]');
  if (toggleTransfer) {
    state.bk.activePanel = state.bk.activePanel === 'transfer' ? null : 'transfer';
    if (state.bk.activePanel === 'transfer' && !state.bk.journalOpts) {
      api('/api/books/journal-options').then(r => { state.bk.journalOpts = r; render(); }).catch(err => notify(err.message, true));
    }
    render();
    return;
  }
  const toggleJournal = e.target.closest('[data-bk="toggle-journal"]');
  if (toggleJournal) {
    state.bk.activePanel = state.bk.activePanel === 'journal' ? null : 'journal';
    if (state.bk.activePanel === 'journal' && !state.bk.journalOpts) {
      api('/api/books/journal-options').then(r => { state.bk.journalOpts = r; render(); }).catch(err => notify(err.message, true));
    }
    render();
    return;
  }
  const addJrLine = e.target.closest('[data-bk="add-jr-line"]');
  if (addJrLine && state.bk.journalOpts) {
    const form = document.getElementById('bkJournalForm');
    const entId = form ? Number(form.entity_id.value) : state.bk.journalOpts.companies[0]?.id;
    const box = document.getElementById('bkJournalLines');
    if (box) {
      box.insertAdjacentHTML('beforeend', bkJournalLineRow(state.bk.journalOpts, entId, 'debit', true));
      bkApplyOpeningMode(form);
      bkUpdateJournalBalance(form);
    }
    return;
  }
  const rmJrLine = e.target.closest('[data-bk="rm-jr-line"]');
  if (rmJrLine) {
    const form = document.getElementById('bkJournalForm');
    const box = document.getElementById('bkJournalLines');
    if (box && box.querySelectorAll('.bk-jr-line').length > 2) {
      rmJrLine.closest('.bk-jr-line')?.remove();
      bkUpdateJournalBalance(form);
    }
    return;
  }
  const toggleDue = e.target.closest('[data-bk="toggle-due"]');
  if (toggleDue) {
    state.bk.dueFilterVendor = null;
    if (state.bk.activePanel === 'due') { state.bk.activePanel = null; render(); }
    else { state.bk.activePanel = 'due'; openBooksDue(); }
    return;
  }
  const toggle = e.target.closest('[data-bk="toggle-bill"]');
  if (toggle) {
    state.bk.activePanel = state.bk.activePanel === 'bill' ? null : 'bill';
    state.bk.billPrefillVendor = null;
    if (state.bk.activePanel === 'bill' && !state.bk.billOpts) {
      api('/api/books/bill-options').then(r => { state.bk.billOpts = r; render(); }).catch(err => notify(err.message, true));
    }
    render();
    return;
  }
  const newItem = e.target.closest('[data-bk="new-item"]');
  if (newItem) {
    const box = newItem.closest('.bk-new-item');
    const name = String(box.querySelector('[name="new_item_name"]').value || '').trim();
    const unit = box.querySelector('[name="new_item_unit"]').value;
    if (name.length < 2) { notify('Give the item a name, like 18mm BWP plywood.', true); return; }
    newItem.disabled = true;
    api('/api/finance-ledger/proposals', {method: 'POST', body: JSON.stringify({kind: 'finance_item', data: {name, unit}, evidence: 'Item added from the New supplier bill form'})})
      .then(() => { box.querySelector('[name="new_item_name"]').value = ''; box.open = false; notify(`${name} was sent for approval. It shows in the item picker once approved.`); })
      .catch(err => notify(err.message, true))
      .finally(() => { newItem.disabled = false; });
    return;
  }
  const addLine = e.target.closest('[data-bk="add-line"]');
  if (addLine && state.bk.billOpts) {
    const form = document.getElementById('bkBillForm');
    const entId = form ? Number(form.entity_id.value) : state.bk.billOpts.companies[0]?.id;
    const box = document.getElementById('bkBillLines');
    if (box) box.insertAdjacentHTML('beforeend', bkBillLineRow(state.bk.billOpts, entId, form.entity_id.disabled));
    return;
  }
  const rmLine = e.target.closest('[data-bk="rm-line"]');
  if (rmLine) {
    const box = document.getElementById('bkBillLines');
    if (box && box.querySelectorAll('.bk-bill-line').length > 1) {
      rmLine.closest('.bk-bill-line')?.remove();
      const form = document.getElementById('bkBillForm');
      if (form) { bkSyncBillCompany(form, state.bk.billOpts); bkUpdateBillTotal(form); }
    }
    return;
  }
  const b = e.target.closest('[data-bk="party"]');
  if (b) openParty(b.dataset.id);
});

/* Enter in the Add item box must not send the whole bill. */
document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target?.name === 'new_item_name') { e.preventDefault(); e.target.closest('.bk-new-item')?.querySelector('[data-bk="new-item"]')?.click(); }
});

document.addEventListener('input', e => {
  if (e.target.matches?.('[data-bk-bills-search]')) { bkFilterAllBills(e.target.parentElement); return; }
  if (e.target.matches?.('[data-bk-paid-search]')) { bkFilterPaymentsMade(e.target.parentElement); return; }
  const creditForm = e.target.closest('#bkApplySourceForm[data-due-bill]');
  if (creditForm && e.target.name === 'amount') { bkUpdateCreditPreview(creditForm); return; }
  const jrForm = e.target.closest('#bkJournalForm');
  if (jrForm && e.target.name === 'jr_amount') { bkUpdateJournalBalance(jrForm); return; }
  const payForm = e.target.closest('#bkPaySelectedForm');
  if (payForm && e.target.name && e.target.name.startsWith('due_amt_')) { bkUpdateDueSummary(payForm); return; }
  if (e.target.matches?.('[data-bk-exp-search]')) { bkFilterExpenses(e.target.closest('[data-bk-exp-list]')); return; }
  const form = e.target.closest('#bkBillForm');
  if (!form) return;
  if (e.target.name === 'cost_item') {
    const out = e.target.closest('.bk-item-costs')?.querySelector('[data-bk-item-costs]');
    if (!out) return;
    if (!e.target.value) { out.innerHTML = ''; return; }
    out.textContent = 'Loading…';
    api(`/api/books/items/${Number(e.target.value)}/costs`).then(r => {
      const rupees = p => p == null ? '' : `₹${(p / 100).toFixed(2)}`;
      out.innerHTML = r.projects.length
        ? `<table class="data-table"><thead><tr><th>Project</th><th>Quantity (${esc(r.item.unit)})</th><th>Amount before GST</th><th>Average rate</th></tr></thead><tbody>` +
          r.projects.map(row => `<tr><td>${esc(row.project)}</td><td>${esc(row.quantity)}</td><td>${rupees(row.amount_paise)}</td><td>${rupees(row.average_rate_paise)}</td></tr>`).join('') + '</tbody></table>'
        : '<p class="muted">No posted bill names this item yet.</p>';
    }).catch(err => { out.textContent = err.message; });
    return;
  }
  if (e.target.name === 'line_item') {
    const row = e.target.closest('.bk-bill-line');
    const pick = e.target.selectedOptions?.[0];
    const desc = row?.querySelector('[name="line_desc"]');
    if (desc && pick?.value && !desc.value.trim()) desc.value = pick.textContent.replace(/ \([^)]*\)$/, '');
    const qty = row?.querySelector('[name="line_qty"]');
    if (qty) qty.placeholder = pick?.dataset.unit ? `e.g. 10 ${pick.dataset.unit}` : 'e.g. 10 or 2.5';
    return;
  }
  if (e.target.name === 'line_qty' || e.target.name === 'line_rate') {
    const row = e.target.closest('.bk-bill-line');
    if (row) bkFillLineAmount(row);
    bkAutoCalcTds(form);
    bkUpdateBillTotal(form);
  }
  if (e.target.name === 'line_amount' || e.target.name === 'tds_amount') bkUpdateBillTotal(form);
  if (e.target.name === 'bill_date' || e.target.name === 'payment_terms_days') {
    const computed = bkAddDays(form.bill_date.value, form.payment_terms_days.value);
    if (computed) form.due_date.value = computed;
  }
});

document.addEventListener('change', e => {
  if (e.target.id === 'bkPartyFrom' || e.target.id === 'bkPartyTo') {
    state.bk[e.target.id === 'bkPartyFrom' ? 'partyFrom' : 'partyTo'] = e.target.value;
    if (state.bk.partyFrom && state.bk.partyTo && state.bk.partyFrom > state.bk.partyTo) {
      notify('The From date must be on or before the To date.', true);
      return;
    }
    Object.assign(state.bk, {party: null, loading: null});
    render();
    return;
  }
  const creditForm = e.target.closest('#bkApplySourceForm[data-due-bill]');
  if (creditForm && e.target.name === 'credit_id') { bkUpdateCreditPreview(creditForm, true); return; }
  if (e.target.id === 'bkDueCompany') {
    state.bk.dueCompanyId = Number(e.target.value);
    const drawer = e.target.closest('#senseDrawerBody');
    if (drawer) {
      drawer.innerHTML = bkBillsDueHtml();
      drawer.querySelector('#bkDueCompany')?.focus();
    } else render();
    return;
  }
  const payForm = e.target.closest('#bkPaySelectedForm');
  if (payForm) {
    if (e.target.id === 'bkDueSelectAll') {
      payForm.querySelectorAll('input[name="due_pick"]:not(:disabled)').forEach(cb => { cb.checked = e.target.checked; });
      bkUpdateDueSummary(payForm);
      return;
    }
    if (e.target.name === 'due_pick') { bkUpdateDueSummary(payForm); return; }
  }
  const trForm = e.target.closest('#bkTransferForm');
  if (trForm && e.target.name === 'entity_id' && state.bk.journalOpts) {
    const entId = Number(trForm.entity_id.value);
    const bankCash = (state.bk.journalOpts.accounts || []).filter(a => Number(a.entity_id) === entId && (a.kind === 'bank' || a.kind === 'cash'));
    const fromSel = trForm.querySelector('select[name="from_account_id"]');
    const toSel = trForm.querySelector('select[name="to_account_id"]');
    if (fromSel) fromSel.innerHTML = bankCash.map((a, i) => `<option value="${Number(a.id)}"${i === 0 ? ' selected' : ''}>${esc(bkBankBalanceLabel(entId, a))}</option>`).join('');
    if (toSel) toSel.innerHTML = bankCash.map((a, i) => `<option value="${Number(a.id)}"${i === (bankCash.length > 1 ? 1 : 0) ? ' selected' : ''}>${esc(bkBankBalanceLabel(entId, a))}</option>`).join('');
    const submitBtn = trForm.querySelector('button[type="submit"]');
    if (submitBtn) submitBtn.disabled = bankCash.length < 2;
    return;
  }
  const jrForm = e.target.closest('#bkJournalForm');
  if (jrForm) {
    if (e.target.name === 'jr_side') { bkUpdateJournalBalance(jrForm); return; }
    if (e.target.name === 'opening') { bkApplyOpeningMode(jrForm); return; }
    if (e.target.name === 'entity_id' && state.bk.journalOpts) {
      const entId = Number(jrForm.entity_id.value);
      const toggle = jrForm.querySelector('.bk-opening-toggle');
      if (toggle) {
        toggle.hidden = !(state.bk.journalOpts.companies || []).find(c => Number(c.id) === entId)?.opening_allowed;
        if (toggle.hidden && jrForm.opening) jrForm.opening.checked = false;
      }
      const accounts = (state.bk.journalOpts.accounts || []).filter(a => Number(a.entity_id) === entId);
      const projects = (state.bk.journalOpts.projects || []).filter(p => Number(p.company_id) === entId);
      const accOpts = '<option value="">Choose an account</option>' + accounts.map(bkJournalAccountOption).join('');
      const projOpts = '<option value="">No project</option>' + projects.map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`).join('') + bkWaitingProjects(state.bk.journalOpts.projects);
      jrForm.querySelectorAll('[name="jr_account"]').forEach(sel => { sel.innerHTML = accOpts; });
      jrForm.querySelectorAll('[name="jr_project"]').forEach(sel => { sel.innerHTML = projOpts; });
      bkApplyOpeningMode(jrForm);
      return;
    }
  }
  const form = e.target.closest('#bkBillForm');
  if (!form) return;
  if (e.target.name === 'bill_date') { bkShowGstTreatment(form); return; }
  if (e.target.name === 'line_gst') { bkUpdateBillTotal(form); return; }
  if (e.target.name === 'tds_section') { bkAutoCalcTds(form); return; }
  if (e.target.name === 'supplier_id' && state.bk.billOpts) {
    const v = (state.bk.billOpts.vendors || []).find(x => Number(x.id) === Number(form.supplier_id.value));
    if (v?.payment_terms_days != null) {
      form.payment_terms_days.value = String(v.payment_terms_days);
      const computed = bkAddDays(form.bill_date.value, v.payment_terms_days);
      if (computed) form.due_date.value = computed;
    }
    if (v?.default_tds_section && form.tds_section) {
      form.tds_section.value = v.default_tds_section;
      bkAutoCalcTds(form);
    }
    bkSyncBillCompany(form, state.bk.billOpts);
    bkSyncBillSupplyType(form, state.bk.billOpts);
    bkShowGstTreatment(form);
    return;
  }
  if (e.target.name === 'entity_id' && state.bk.billOpts) bkSyncBillSupplyType(form, state.bk.billOpts);
  if (e.target.name === 'po_id' && state.bk.billOpts) {
    const po = (state.bk.billOpts.purchase_orders || []).find(p => Number(p.id) === Number(form.po_id.value));
    if (po) {
      if (po.supplier_id && form.supplier_id) form.supplier_id.value = String(po.supplier_id);
      const firstProj = form.querySelector('[name="line_project"]');
      if (po.project_id && firstProj && !firstProj.value) firstProj.value = String(po.project_id);
      bkSyncBillCompany(form, state.bk.billOpts);
      bkShowGstTreatment(form);
    }
    return;
  }
  if (!['entity_id', 'line_project'].includes(e.target.name) || !state.bk.billOpts) return;
  bkSyncBillCompany(form, state.bk.billOpts);
});

document.addEventListener('submit', async e => {
  const trForm = e.target.closest('#bkTransferForm');
  if (trForm) {
    e.preventDefault();
    if (Number(trForm.from_account_id.value) === Number(trForm.to_account_id.value)) {
      notify('Choose two different accounts to move money between.', true);
      return;
    }
    const btn = trForm.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    try {
      const res = await api('/api/books/transfers', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: Number(trForm.entity_id.value),
          from_account_id: Number(trForm.from_account_id.value),
          to_account_id: Number(trForm.to_account_id.value),
          amount_paise: bkParsePaise(trForm.amount.value),
          transfer_date: trForm.transfer_date.value,
          reference: trForm.reference.value.trim(),
          note: trForm.note.value.trim(),
          request_key: trForm.dataset.requestKey || formRequestKey(),
        }),
      });
      notify(bkSent('The transfer'));
      state.bk.activePanel = null;
      if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Transfer draft ready');
      refresh();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
    return;
  }
  const jrForm = e.target.closest('#bkJournalForm');
  if (jrForm) {
    e.preventDefault();
    const lines = Array.from(jrForm.querySelectorAll('.bk-jr-line')).map(row => ({
      account_id: Number(row.querySelector('[name="jr_account"]').value),
      side: row.querySelector('[name="jr_side"]').value,
      amount_paise: bkParsePaise(row.querySelector('[name="jr_amount"]').value),
      project_id: row.querySelector('[name="jr_project"]').value ? Number(row.querySelector('[name="jr_project"]').value) : null,
      supplier_id: row.querySelector('[name="jr_party"]')?.value ? Number(row.querySelector('[name="jr_party"]').value) : null,
    }));
    const dr = lines.filter(l => l.side === 'debit').reduce((s, l) => s + l.amount_paise, 0);
    const cr = lines.filter(l => l.side === 'credit').reduce((s, l) => s + l.amount_paise, 0);
    if (dr <= 0 || dr !== cr) {
      notify('Debits and credits must be greater than zero and match before sending for approval.', true);
      return;
    }
    const btn = jrForm.querySelector('button[type="submit"]');
    if (jrForm.opening?.checked) {
      let balances;
      try { balances = bkOpeningBalances(lines); } catch (err) { notify(err.message, true); return; }
      if (btn) btn.disabled = true;
      try {
        const res = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({
          kind: 'finance_opening_balances',
          data: {entity_id: Number(jrForm.entity_id.value), as_of: jrForm.entry_date.value, balances},
          evidence: 'Opening balances entered in Books' + (jrForm.narration.value.trim() ? ': ' + jrForm.narration.value.trim() : ''),
        })});
        notify(bkSent('The opening balances'));
        state.bk.activePanel = null;
        state.bk.journalOpts = null;
        if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Opening balances ready');
        refresh();
      } catch (err) {
        notify(err.message, true);
      } finally {
        if (btn) btn.disabled = false;
      }
      return;
    }
    if (btn) btn.disabled = true;
    try {
      const res = await api('/api/books/manual-journals', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: Number(jrForm.entity_id.value),
          entry_date: jrForm.entry_date.value,
          reference: jrForm.reference.value.trim(),
          narration: jrForm.narration.value.trim(),
          lines,
          request_key: jrForm.dataset.requestKey || formRequestKey(),
        }),
      });
      notify(bkSent('The journal'));
      state.bk.activePanel = null;
      if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Journal draft ready');
      refresh();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
    return;
  }
  const payForm = e.target.closest('#bkPaySelectedForm');
  if (payForm) {
    e.preventDefault();
    const picked = Array.from(payForm.querySelectorAll('input[name="due_pick"]:checked'));
    if (!picked.length) { notify('Tick at least one bill to pay.', true); return; }
    const entities = new Set(picked.map(cb => Number(cb.dataset.entity)));
    if (entities.size > 1) { notify('Select bills from one company at a time.', true); return; }
    const btn = payForm.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    try {
      const items = picked.map(cb => {
        const [kind, id] = cb.value.split(':');
        const amtInput = payForm.querySelector(`[name="due_amt_${kind}_${id}"]`);
        const amount = bkParsePaise(amtInput?.value);
        if (amount <= 0 || amount > Number(cb.dataset.available)) throw new Error('Enter a payment up to the available amount for each selected bill.');
        return {kind, bill_id: Number(id), amount_paise: amount};
      });
      const res = await api('/api/books/pay-selected', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: Number(payForm.dataset.entity),
          paid_through_id: Number(payForm.paid_through_id.value),
          payment_date: payForm.payment_date.value,
          payment_reference: payForm.payment_reference.value.trim(),
          items,
          request_key: payForm.dataset.requestKey || formRequestKey(),
        }),
      });
      notify(bkSent(res.item_count === 1 ? 'The payment' : `${Number(res.item_count)} payments`));
      state.bk.activePanel = null;
      state.bk.dueData = null;
      if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Payment batch ready');
      state.bk.dueFilterVendor = null;
      refresh();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
    return;
  }
  const vForm = e.target.closest('#bkVendorForm');
  if (vForm) {
    e.preventDefault();
    const gstError = typeof partyGstinMissing === 'function' ? partyGstinMissing(partyFormValues(vForm, 'vendor')) : '';
    if (gstError) { notify(gstError, true); return; }
    const btn = vForm.querySelector('button[type="submit"]');
    if (btn) btn.disabled = true;
    try {
      const res = await api('/api/books/vendors', {
        method: 'POST',
        body: JSON.stringify({
          ...partyFormValues(vForm, 'vendor'),
          payment_terms_days: Number(vForm.payment_terms_days.value || (typeof defaultTermsDays === 'function' ? defaultTermsDays() : 30)),
          request_key: vForm.dataset.requestKey || formRequestKey(),
        }),
      });
      notify(bkSent('The supplier'));
      state.bk.activePanel = null;
      state.bk.billOpts = null;
      if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Supplier draft ready');
      refresh();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
    return;
  }
  const form = e.target.closest('#bkBillForm');
  if (!form) return;
  e.preventDefault();
  const submitBtn = form.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.disabled = true;
  try {
    form.querySelectorAll('.bk-bill-line').forEach(bkFillLineAmount);
    const amountBoxes = Array.from(form.querySelectorAll('[name="line_amount"], [name="tds_amount"]'));
    if (amountBoxes.some(box => !bkAmountOk(box.value))) {
      throw new Error('Check the amounts. Enter rupees like 1250 or 1,250.50, with at most two decimals.');
    }
    let taxable = 0, gstTotal = 0;
    const lines = Array.from(form.querySelectorAll('.bk-bill-line')).map(row => {
      const qr = bkLineQtyRate(row);
      const amount_paise = qr ? bkQtyAmount(qr) : bkParsePaise(row.querySelector('[name="line_amount"]').value);
      const itemId = row.querySelector('[name="line_item"]')?.value;
      const tax_rate_bps = Number(row.querySelector('[name="line_gst"]')?.value || 0);
      taxable += amount_paise;
      gstTotal += Math.floor((amount_paise * tax_rate_bps + 5000) / 10000);
      return {
        account_id: Number(row.querySelector('[name="line_account"]').value),
        project_id: row.querySelector('[name="line_project"]').value ? Number(row.querySelector('[name="line_project"]').value) : null,
        description: row.querySelector('[name="line_desc"]').value.trim(),
        amount_paise,
        tax_rate_bps,
        ...(qr ? {quantity: qr.quantity, unit_rate_paise: qr.unit_rate_paise} : {}),
        ...(itemId ? {item_id: Number(itemId)} : {}),
      };
    });
    const tds_paise = bkParsePaise(form.tds_amount?.value);
    const amount_paise = taxable + gstTotal - tds_paise;
    const body = {
      entity_id: Number(form.entity_id.value),
      supplier_id: Number(form.supplier_id.value),
      po_id: form.po_id?.value ? Number(form.po_id.value) : null,
      invoice_number: form.invoice_number.value.trim(),
      bill_date: form.bill_date.value,
      due_date: form.due_date.value,
      payment_terms_days: Number(form.payment_terms_days.value),
      supply_type: form.supply_type?.value || 'intra',
      rcm_kind: form.rcm_kind?.value || '',
      tds_section: form.tds_section?.value || '',
      tds_paise,
      amount_paise,
      lines,
      retention_paise: form.retention_amount.value.trim() ? bkParsePaise(form.retention_amount.value) : null,
      retention_due_date: form.retention_due_date.value || null,
      note: form.note.value.trim(),
      attachment_id: form.attachment_id.value ? Number(form.attachment_id.value) : null,
      receipt_ids: typeof formReceiptIds === 'function' ? formReceiptIds(form) : [],
      request_key: form.dataset.requestKey || formRequestKey(),
    };
    const res = await api('/api/books/bills', {method: 'POST', body: JSON.stringify(body)});
    notify(bkSent('The bill'));
    state.bk.activePanel = null;
    state.bk.billPrefillVendor = null;
    state.bk.home = null;
    if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Supplier bill draft ready');
    refresh();
  } catch (err) {
    notify(err.message, true);
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
});
