'use strict';
/* "Details" sheet for one supplier bill or client invoice, in the style of Zoho Books: status, how much is settled,
   how many part-payments were made, the payment list, and a switch that decides whether the PDF carries that payment
   history. It reads GET .../payment-history and opens the PDF in a new tab (the page's security rules do not allow showing
   a PDF inside the page). Recording a payment or reversing an entry only drafts an approval request. Loaded after books.js and sales.js. */

const DP_KINDS = {
  bill: {name: 'Bill', root: '/api/books/bills'},
  invoice: {name: 'Invoice', root: '/api/sales/invoices'},
};
const dpBase = (kind, id) => DP_KINDS[kind].root + '/' + Number(id);
const dpRs = paiseText;

/* Where each kind of history row has its own document: a bill payment has a voucher; a client receipt or credit note has a PDF. */
function dpRowLink(kind, r) {
  if (r.reversed) return '';
  const href = kind === 'bill' && r.kind === 'payment' ? `/api/books/payments/${Number(r.id)}/pdf`
    : kind === 'invoice' && r.kind === 'payment' ? `/api/sales/receipts/${Number(r.id)}/pdf`
    : kind === 'invoice' && r.kind === 'credit' ? `/api/sales/credit-notes/${Number(r.id)}/pdf` : '';
  const label = r.kind === 'credit' ? 'Credit note' : kind === 'bill' ? 'Voucher' : 'Receipt';
  return href ? `<a href="${href}" target="_blank" rel="noopener">${label} PDF</a>` : '';
}

const DP_TYPE_WORDS = {payment: 'Payment', tds: 'Tax deducted', advance: 'Advance applied', credit: 'Credit note',
  credit_applied: 'Credit note applied', write_off: 'Bad debt written off'};

/* Which history rows can be undone from the sheet, and the approval request that undoes each. A client's TDS row belongs to its
   receipt, so it goes with the receipt. A supplier credit applied to a bill comes back as an advance row whose source_kind is
   vendor_credit; it has its own wording, since the money goes back to the supplier credit, not to an advance. */
const DP_UNDO = {
  invoice: {payment: {kind: 'sales_reverse_receipt', key: 'receipt_id', noun: 'receipt', also: ' Any TDS recorded with it is undone too.'},
            credit: {kind: 'sales_reverse_credit_note', key: 'credit_note_id', noun: 'credit note', also: ''},
            advance: {kind: 'sales_reverse_advance_allocation', key: 'allocation_id', noun: 'applied advance',
                      also: ' The money goes back to the client\'s unused advance, ready to apply again.'},
            credit_applied: {kind: 'sales_reverse_credit_note_allocation', key: 'allocation_id', noun: 'applied credit note',
                             also: ' The credit goes back on the client\'s account, ready to apply again or refund.'},
            write_off: {kind: 'sales_reverse_write_off', key: 'write_off_id', noun: 'bad debt write-off', also: ''}},
  bill: {payment: {kind: 'finance_reverse_direct_bill_payment', key: 'payment_id', noun: 'payment', also: ''},
         credit: {kind: 'finance_reverse_vendor_credit', key: 'vendor_credit_id', noun: 'supplier credit', also: ''},
         advance: {kind: 'finance_reverse_direct_bill_allocation', key: 'allocation_id', noun: 'applied advance',
                   also: ' The money goes back to the supplier\'s unused advance, ready to apply again.'},
         supplier_credit: {kind: 'finance_reverse_direct_bill_allocation', key: 'allocation_id', noun: 'applied supplier credit',
                           also: ' The credit goes back to the supplier\'s unused credits, ready to apply again.'}},
};
const DP_WRITE_ROLES = ['admin', 'manager', 'accounts'];
const dpCanWrite = () => DP_WRITE_ROLES.includes(state.user?.role);

const dpUndoKey = (kind, r) => kind === 'bill' && r.kind === 'advance' && r.source_kind === 'vendor_credit' ? 'supplier_credit' : r.kind;

function dpUndoButton(kind, r) {
  const key = dpUndoKey(kind, r);
  const undo = !r.reversed && dpCanWrite() && DP_UNDO[kind]?.[key];
  return undo ? `<button type="button" class="btn btn-secondary btn-sm" data-dp-undo="${esc(key)}" data-id="${Number(r.id)}" data-ref="${esc(r.reference || '')}">Reverse</button>` : '';
}

function dpPartWords(h) {
  const n = Number(h.part_payment_count || 0);
  const held = Number(h.held_paise || 0);
  if (n) return `${n} part-payment${n === 1 ? '' : 's'}, ${held && !Number(h.due_now_paise) ? 'only the retention is left' : 'balance still due'}`;
  const all = Number(h.payment_count || 0);
  return all ? `${all} payment${all === 1 ? '' : 's'}, fully paid` : 'No payments yet';
}

function dpRows(h, kind) {
  if (!h.rows.length) return '<p class="muted">Nothing has been paid against this yet.</p>';
  return `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Reference</th><th>Type</th><th class="num">Amount</th><th>Document</th></tr></thead><tbody>` +
    h.rows.map(r => `<tr${r.reversed ? ' class="dp-reversed"' : ''}><td>${esc(r.date ? dayText(r.date) : '-')}</td><td>${esc(r.reference || '-')}</td>` +
      `<td>${esc(r.method || DP_TYPE_WORDS[r.kind] || '')}${r.reversed ? ' ' + pill('Reversed', 'warn') : ''}</td>` +
      `<td class="num">${esc(dpRs(r.amount_paise))}</td><td>${[dpRowLink(kind, r), dpUndoButton(kind, r)].filter(Boolean).join(' ')}</td></tr>`).join('') + '</tbody></table></div>' +
    (h.reversed_count ? '<p class="muted">Reversed entries stay on the record and are not counted in the totals.</p>' : '');
}

/* What the bill or invoice is for: who, when, which project, its lines, GST and TDS. Before, only the totals showed here. */
function dpDetailsHtml(d) {
  if (!d) return '';
  const fact = (label, value, html) => (value ? `<div><dt>${esc(label)}</dt><dd>${html || esc(value)}</dd></div>` : '');
  const rs = p => (Number(p) ? dpRs(p) : '');
  const facts = fact(d.party_label, d.party_name, `<button type="button" class="link-btn" data-dp-party="${Number(d.party_id)}">${esc(d.party_name)}</button>`) +
    fact('GSTIN', d.gstin) + fact('Date', d.date && dayText(d.date)) + fact('Due', d.due_date && dayText(d.due_date)) +
    fact('From quote', d.quote) + fact('Project', (d.projects || []).join(', ')) + fact('Company', d.company) + fact('Note', d.note);
  const lines = (d.lines || []).map(l => `<tr><td>${esc(l.description || l.account || 'Item')}${[l.description ? l.account : '', l.project].filter(Boolean).map(t => `<div class="muted">${esc(t)}</div>`).join('')}</td>` +
    `<td class="num">${l.quantity ? `${esc(l.quantity)}${l.rate_paise ? ` × ${esc(dpRs(l.rate_paise))}` : ''}` : ''}</td><td class="num">${l.tax_bps ? `${Number(l.tax_bps) / 100}%` : '—'}</td><td class="num">${esc(dpRs(l.amount_paise))}</td></tr>`).join('');
  const sums = fact('Before GST', rs(d.subtotal_paise)) + fact('CGST', rs(d.cgst_paise)) + fact('SGST', rs(d.sgst_paise)) + fact('IGST', rs(d.igst_paise)) +
    fact('Rounding off', rs(d.rounding_paise)) +
    fact('GST you pay (reverse charge)', rs(d.rcm_paise)) + fact(`TDS${d.tds_section ? ` (${d.tds_section})` : ''}`, rs(d.tds_paise));
  return `<dl class="dp-info">${facts}</dl>` + (lines ? `<h3 class="w-sub">Items</h3><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Item</th><th class="num">Quantity</th><th class="num">GST</th><th class="num">Before GST</th></tr></thead><tbody>${lines}</tbody></table></div>` : '') +
    (sums ? `<dl class="dp-info">${sums}</dl>` : '');
}

/* Retention: part of what is owed that the client may keep until a later day. */
function dpHeldHtml(h) {
  if (!Number(h.held_paise)) return '';
  return `<p class="dp-held"><strong>${esc(dpRs(h.held_paise))}</strong> is held back until ${esc(dayText(h.held_until))}. ` +
    `${Number(h.due_now_paise) ? `<strong>${esc(dpRs(h.due_now_paise))}</strong> is due before that.` : 'Nothing else is due now.'}</p>`;
}

function dpPaint(root, ctx) {
  const h = ctx.history;
  const on = ctx.showPayments;
  root.querySelector('[data-dp-body]').innerHTML =
    `<div class="dp-chips">${pill(dpPartWords(h), Number(h.part_payment_count) ? 'warn' : 'good')}</div>` +
    `<progress class="dp-progress" max="${Number(h.total_paise) || 1}" value="${Number(h.settled_paise) || 0}" aria-label="Amount settled"></progress>` +
    `<dl class="dp-facts"><div><dt>Total</dt><dd>${esc(dpRs(h.total_paise))}</dd></div><div><dt>Settled</dt><dd>${esc(dpRs(h.settled_paise))}</dd></div>` +
    `<div><dt>Still owed</dt><dd>${esc(dpRs(h.owed_paise))}</dd></div></dl>` + dpHeldHtml(h) + dpDetailsHtml(h.details) +
    `<h3 class="w-sub">Payments and credits</h3>` + dpRows(h, ctx.kind) +
    `<label class="dp-switch"><input type="checkbox" role="switch" data-dp-toggle${on ? ' checked' : ''}><span class="dp-track" aria-hidden="true"></span>` +
    `<span>Show payment history on the PDF</span></label>`;
  root.querySelector('[data-dp-status]').textContent = `${dpPartWords(h)}. Still owed ${dpRs(h.owed_paise)}. Payment history on the PDF is ${on ? 'on' : 'off'}.`;
  const link = root.querySelector('[data-dp-pdf]');
  link.href = `${dpBase(ctx.kind, ctx.id)}/pdf?payments=${on ? 'true' : 'false'}`;
  const download = root.querySelector('[data-dp-download]');
  if (download) download.href = link.href;
}

/* Painted once, so typing in the form is not lost when the switch is toggled. */
function dpPaintActions(root, ctx) {
  const h = ctx.history;
  const share = h.share || {};
  const isBill = ctx.kind === 'bill';
  const links = [
    share.whatsapp_url ? `<a class="btn btn-secondary btn-sm" href="${esc(share.whatsapp_url)}" target="_blank" rel="noopener">WhatsApp ${esc(share.party_name)}</a>` : '',
    share.can_send ? '<button type="button" class="btn btn-primary btn-sm" data-dp-send>Send with PDF</button>' : '',
    share.email_url ? `<a class="btn btn-secondary btn-sm" href="${esc(share.email_url)}">Email ${esc(share.party_name)}</a>` : '',
    share.message ? '<button type="button" class="btn btn-secondary btn-sm" data-dp-copy>Copy message</button>' : '',
  ].filter(Boolean).join(' ');
  // The same rule as New, Client payment: with one bank account it is chosen, with several the person picks.
  const banks = (h.accounts || []).filter(a => a.kind === 'bank');
  const only = banks.length === 1 ? banks[0].id : (h.accounts || []).length === 1 ? h.accounts[0].id : null;
  const options = (only === null ? '<option value="" selected>Choose a bank or cash account</option>' : '') + (h.accounts || []).map(a => `<option value="${Number(a.id)}" data-kind="${esc(a.kind || '')}"${a.id === only ? ' selected' : ''}>${esc(a.name)}</option>`).join('');
  const left = isBill && h.available_payment_paise != null ? Number(h.available_payment_paise) : Number(h.owed_paise);
  const waitingNote = isBill && Number(h.pending_payment_paise) > 0
    ? `<p class="muted">${esc(dpRs(h.pending_payment_paise))} is already waiting for approval, so ${esc(dpRs(left))} is left to pay.</p>` : '';
  // Retention is not due yet, so the amount starts at the rest. More can still be typed in.
  const start = Number(h.held_paise) ? Math.min(left, Number(h.due_now_paise)) : left;
  ctx.payStart = start;
  const pay = left > 0
    ? `<details class="dp-pay"><summary>Record a payment</summary>` + waitingNote +
      `<form class="g-form" data-dp-pay><label class="g-field"><span>Amount (Rs.)</span><input class="form-input" name="amount" inputmode="decimal" required value="${start ? (start / 100).toFixed(2) : ''}" placeholder="Up to ${esc(dpRs(left))}"></label>` +
      (isBill ? '' : `<label class="g-field"><span>TDS deducted by client (Rs., optional)</span><input class="form-input" name="tds" inputmode="decimal" placeholder="0.00"></label>`) +
      `<label class="g-field"><span>Date</span><input class="form-input" type="date" name="date" value="${esc(h.today || '')}" min="${esc(h.doc_date || '')}" required></label>` +
      `<label class="g-field"><span>${isBill ? 'Paid from' : 'Received into'}</span><select class="form-input" name="account" required>${options}</select></label>` +
      `<label class="g-field"><span>${isBill ? 'Reference (UTR or cheque no.)' : 'Reference'}</span><input class="form-input" name="reference" maxlength="120" required></label>` +
      `<p class="muted">This sends the payment for approval. Nothing is recorded until it is approved.</p>` +
      `<div><button type="submit" class="btn btn-primary btn-sm">Send for approval</button></div></form></details>`
    : '';
  // v88: write off what a client will not pay, like Zoho's bad debts. It only drafts an approval request.
  const expense = (h.expense_accounts || []).map(a => `<option value="${Number(a.id)}">${esc(a.name)}</option>`).join('');
  const writeOff = !isBill && dpCanWrite() && Number(h.owed_paise) > 0
    ? `<details class="dp-pay"><summary>Write off as a bad debt</summary>` +
      (expense ? `<form class="g-form" data-dp-write-off><label class="g-field"><span>Amount to write off (Rs.)</span><input class="form-input" name="amount" inputmode="decimal" required value="${(Number(h.owed_paise) / 100).toFixed(2)}" placeholder="Up to ${esc(dpRs(h.owed_paise))}"></label>` +
      `<label class="g-field"><span>Date</span><input class="form-input" type="date" name="date" value="${esc(h.today || '')}" min="${esc(h.doc_date || '')}" max="${esc(h.today || '')}" required></label>` +
      `<label class="g-field"><span>Expense account</span><select class="form-input" name="account" required>${expense}</select></label>` +
      `<label class="g-field"><span>Reason</span><input class="form-input" name="reason" minlength="5" maxlength="300" required placeholder="For example: client closed down, not recoverable"></label>` +
      `<p class="muted">The client then owes this much less and the amount goes to the expense account. The invoice stays on the record, and the write-off can be undone. Nothing changes until it is approved.</p>` +
      `<div><button type="submit" class="btn btn-secondary btn-sm">Send for approval</button></div></form>`
      : `<p class="muted">Add an expense account (for example Bad debts) in the chart of accounts to write off a debt.</p>`) + `</details>`
    : '';
  const canReverse = Number(h.settled_paise || 0) === 0 && dpCanWrite();
  const reverseBtn = canReverse
    ? `<div class="section-gap"><button type="button" class="btn btn-secondary btn-sm" data-dp-reverse-invoice>${isBill ? 'Reverse bill' : 'Reverse invoice'}</button></div>`
    : dpCanWrite() && Number(h.settled_paise || 0) > 0
      ? `<p class="muted section-gap">To reverse this ${isBill ? 'bill' : 'invoice'}, first reverse the payments and credits on it above.</p>`
      : '';
  root.querySelector('[data-dp-actions]').innerHTML = (typeof approvalFiles === 'function' && h.attachments?.length ? `<div class="dp-files"><strong>Files on this bill</strong>${approvalFiles(h)}</div>` : '') +
    (links ? `<div class="dp-share"><strong>${isBill ? 'Tell the supplier' : 'Send to the client'}</strong><div class="row-actions">${links}</div>` +
      `<p class="muted">${share.whatsapp_url || share.email_url ? 'Opens your own WhatsApp or email with the message filled in. Nothing is sent until you press send there; attach the PDF yourself.' : 'Copy the message and send it yourself, with the PDF.'}` +
      (share.whatsapp_url && share.email_url ? '' : ` ${esc(share.party_name || 'This contact')} has no ${[share.whatsapp_url ? '' : 'phone number', share.email_url ? '' : 'email'].filter(Boolean).join(' or ')} saved. Add it in Contacts to send from here.`) + `</p></div>` : '') + pay + writeOff + reverseBtn;
  const payForm = root.querySelector('[data-dp-pay]');
  if (payForm?.elements) dpReferenceRule(payForm);
}

// Money a client pays in cash has no UTR or cheque number. Bills paid still name one.
function dpReferenceRule(form) {
  const chosen = form.elements.account.selectedOptions[0];
  form.elements.reference.required = !(form.closest('#dpSheet')?.dpCtx?.kind === 'invoice' && chosen?.dataset.kind === 'cash');
}
document.addEventListener('change', event => {
  const form = event.target.closest?.('[data-dp-pay]');
  if (form) dpReferenceRule(form);
});

async function dpSubmitWriteOff(form) {
  const root = form.closest('#dpSheet');
  const ctx = root.dpCtx;
  const amount = gkPaise(form.elements.amount.value);
  if (!amount || amount > Number(ctx.history.owed_paise)) throw new Error(`Enter an amount up to ${dpRs(ctx.history.owed_paise)}.`);
  const reason = form.elements.reason.value.trim();
  if (reason.length < 5) throw new Error('Give a short reason (at least 5 characters).');
  const res = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: 'sales_write_off',
    evidence: 'Bad debt written off from the invoice details', data: {invoice_id: ctx.id, amount_paise: amount,
      write_off_date: form.elements.date.value, expense_account_id: Number(form.elements.account.value), reason,
      idempotency_key: gkKey()}})});
  dpClose();
  notify(`Write-off sent for approval (change request #${res.ticket_id}).`);
  if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, 'Write-off ready');
  refresh();
}

async function dpSubmitPay(form) {
  const root = form.closest('#dpSheet');
  const ctx = root.dpCtx;
  const amount = gkPaise(form.elements.amount.value);
  const tds = form.elements.tds && form.elements.tds.value.trim() ? gkPaise(form.elements.tds.value) : 0;
  const left = ctx.kind === 'bill' && ctx.history.available_payment_paise != null ? Number(ctx.history.available_payment_paise) : Number(ctx.history.owed_paise);
  if (!amount || (amount + tds) > left) throw new Error(`Enter an amount${tds ? ' + TDS' : ''} up to ${dpRs(left)}.`);
  const date = form.elements.date.value;
  const account = Number(form.elements.account.value);
  const reference = form.elements.reference.value.trim();
  const key = gkKey();
  const res = ctx.kind === 'bill'
    ? await api('/api/books/pay-selected', {method: 'POST', body: JSON.stringify({entity_id: ctx.history.entity_id, paid_through_id: account,
        payment_date: date, payment_reference: reference, items: [{kind: 'direct_bill', bill_id: ctx.id, amount_paise: amount}], request_key: key})})
    : await api('/api/sales/receipts', {method: 'POST', body: JSON.stringify({invoice_id: ctx.id, deposit_account_id: account,
        amount_paise: amount, tds_paise: tds, receipt_date: date, reference, request_key: key})});
  dpClose();
  const ticket = res.ticket_id;
  notify(`Payment sent for approval (change request #${ticket}).`);
  if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(ticket, 'Payment ready');
  refresh();
}

/* Ask why, then send a reversal for approval. Nothing changes in the books until someone approves it. */
function dpAskReversal(button, question, kind, data, evidence, label) {
  return askText(question, '', 'Draft reversal').then(async reason => {
    if (!reason || !String(reason).trim()) return;
    button.disabled = true;
    try {
      const res = await api('/api/universal/proposals', {
        method: 'POST', body: JSON.stringify({kind, evidence, data: {...data, reason: String(reason).trim()}}),
      });
      dpClose();
      notify(`${label} #${res.ticket_id} sent for approval.`);
      if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(res.ticket_id, `${label} ready`);
      refresh();
    } catch (err) {
      notify(err.message, true);
      button.disabled = false;
    }
  });
}

/* "Copy as new draft": opens the normal New bill or New invoice form with the old items filled in. Nothing is saved until the
   person sends the copy for approval, like any other bill or invoice. */
async function dpCopyAsNew(kind, id) {
  if (kind === 'bill') {
    const sheet = document.getElementById('dpSheet');
    const fromBills = SENSE_DRAWER.open && SENSE_DRAWER.kind === 'bills';
    const tpl = await api(`${DP_KINDS.bill.root}/${Number(id)}/copy-template`);
    const opts = state.bk.billOpts || await api('/api/books/bill-options');
    if (sheet && document.getElementById('dpSheet') !== sheet) return;
    dpClose();
    if (fromBills && SENSE_DRAWER.open && SENSE_DRAWER.kind === 'bills') closeSenseDrawer();
    state.bk.billCopy = tpl;
    state.bk.activePanel = 'bill';
    state.bk.billPrefillVendor = tpl.supplier_id;
    state.bk.billOpts = opts;
    if (state.view === 'books') render();
    else switchView('books');
    return;
  }
  dpClose();
  if (typeof salesLoad === 'function') await salesLoad(state.sales?.companyId || null);
  const book = salesBook();
  book.tab = 'invoices';
  book.form = {type: 'invoice', id: null, copyId: Number(id), key: formRequestKey()};
  switchView('sales');
  render();
  const f = document.getElementById('salesForm');
  if (f && typeof syncSalesProject === 'function') syncSalesProject(f, book);
  if (f && typeof salesPreview === 'function') salesPreview(f, book);
  if (f && typeof salesLoadBillable === 'function') salesLoadBillable(f, book);
}

function dpClose() {
  const root = document.getElementById('dpSheet');
  if (!root) return;
  const back = root.dpOpener;
  root.remove();
  if (back && back.focus) back.focus();
}

async function dpOpen(opener) {
  dpClose();
  const kind = opener.dataset.dpKind;
  const ctx = {kind, id: Number(opener.dataset.dpId), showPayments: false, history: null};
  if (!DP_KINDS[kind] || !ctx.id) return;
  const root = document.createElement('div');
  root.id = 'dpSheet';
  root.className = 'dp-wrap';
  root.dpOpener = opener;
  root.innerHTML = `<div class="dp-backdrop" data-dp-close></div><section class="dp-sheet" role="dialog" aria-modal="true" aria-label="${esc(DP_KINDS[kind].name)} details">` +
    `<header class="dp-head"><h2>${esc(DP_KINDS[kind].name)} ${esc(opener.dataset.dpTitle || '')}</h2><button type="button" class="btn btn-secondary btn-sm" data-dp-close aria-label="Close">Close</button></header>` +
    `<div class="sr-only" role="status" aria-live="polite" data-dp-status></div><div data-dp-body><div class="loading">Loading…</div></div><div data-dp-actions></div>` +
    `<footer class="dp-foot" hidden><button type="button" class="btn btn-secondary btn-sm" data-dp-ask>Ask Sensy</button> <button type="button" class="btn btn-secondary btn-sm" data-dp-copy-new>Copy as new draft</button> <a class="btn btn-secondary btn-sm" data-dp-download download>Download PDF</a> <a class="btn btn-primary btn-sm" data-dp-pdf target="_blank" rel="noopener">Open PDF</a></footer></section>`;
  document.body.appendChild(root);
  root.querySelector('button[data-dp-close]').focus();
  try {
    ctx.history = await api(`${dpBase(kind, ctx.id)}/payment-history`);
    ctx.showPayments = !!ctx.history.show_by_default;
    root.dpCtx = ctx;
    dpPaint(root, ctx);
    dpPaintActions(root, ctx);
    root.querySelector('.dp-foot').hidden = false;
  } catch (err) {
    root.querySelector('[data-dp-body]').innerHTML = `<p class="muted">${esc(err.message)}</p>`;
  }
}

document.addEventListener('click', async event => {
  const link = event.target.closest('[data-dp-download]');
  if (!link) return;
  event.preventDefault();
  if (link.hasAttribute('aria-busy')) return;
  const sheet = link.closest('#dpSheet');
  const {kind, id} = sheet.dpCtx;
  const href = link.getAttribute('href');
  link.setAttribute('aria-busy', 'true');
  link.textContent = 'Preparing PDF…';
  try {
    const blob = await api(href, {responseType:'pdf'});
    if (!link.isConnected || link.getAttribute('href') !== href) return;
    const file = document.createElement('a');
    file.download = sheet.dpOpener.dataset.dpTitle ? kind + '-' + sheet.dpOpener.dataset.dpTitle + '.pdf' : kind + '-' + id + '.pdf';
    file.href = URL.createObjectURL(blob);
    file.click();
    setTimeout(() => URL.revokeObjectURL(file.href), 60000);
  } catch (error) {
    if (link.isConnected) notify(error.message, true);
  } finally {
    link.removeAttribute('aria-busy');
    link.textContent = 'Download PDF';
  }
});

document.addEventListener('click', e => {
  const revBtn = e.target.closest('[data-dp-reverse-invoice]');
  const revRoot = revBtn && revBtn.closest('#dpSheet');
  if (revRoot && revRoot.dpCtx) {
    const isBill = revRoot.dpCtx.kind === 'bill';
    const noun = isBill ? 'bill' : 'invoice';
    dpAskReversal(revBtn, `Why reverse this ${noun}? Reversing drafts an approval request. The original ${noun} stays in the ledger history.`,
      isBill ? 'finance_reverse_direct_bill' : 'sales_reverse_invoice', isBill ? {bill_id: revRoot.dpCtx.id} : {invoice_id: revRoot.dpCtx.id},
      `Reverse supplier ${noun} from ${noun} details`, isBill ? 'Bill reversal' : 'Invoice reversal');
    return;
  }
  const undoBtn = e.target.closest('[data-dp-undo]');
  const undoRoot = undoBtn && undoBtn.closest('#dpSheet');
  const undo = undoRoot && undoRoot.dpCtx && DP_UNDO[undoRoot.dpCtx.kind]?.[undoBtn.dataset.dpUndo];
  if (undo) {
    const ref = undoBtn.dataset.ref ? ` ${undoBtn.dataset.ref}` : '';
    const owedAgain = undoRoot.dpCtx.kind === 'bill' ? 'the supplier is owed this amount again' : 'the client owes this amount again';
    dpAskReversal(undoBtn, [`Why reverse ${undo.noun}`, {literal: ref}, `? This drafts an approval request. Once approved, ${owedAgain}; the original entry and its reversal stay in the ledger history.${undo.also}`],
      undo.kind, {[undo.key]: Number(undoBtn.dataset.id)}, `Reverse ${undo.noun} from ${undoRoot.dpCtx.kind} details`,
      `${undo.noun[0].toUpperCase()}${undo.noun.slice(1)} reversal`);
    return;
  }
  const ask = e.target.closest('[data-dp-ask]');
  if (ask) { const {kind, id} = ask.closest('#dpSheet').dpCtx, label = ask.closest('#dpSheet').querySelector('h2').textContent.trim(); dpClose(); cxAskAbout({kind, id, label}); return; }
  const copyNew = e.target.closest('[data-dp-copy-new]');
  const copyRoot = copyNew && copyNew.closest('#dpSheet');
  if (copyRoot && copyRoot.dpCtx) { dpCopyAsNew(copyRoot.dpCtx.kind, copyRoot.dpCtx.id).catch(err => notify(err.message, true)); return; }
  const chatCopy = e.target.closest('[data-dp-chat-copy]');
  if (chatCopy) { dpCopyAsNew(chatCopy.dataset.dpChatCopy, chatCopy.dataset.dpId).catch(err => notify(err.message, true)); return; }
  const opener = e.target.closest('[data-dp-open]');
  if (opener) { e.preventDefault(); dpOpen(opener); return; }
  if (e.target.closest('[data-dp-close]')) dpClose();
});

document.addEventListener('change', e => {
  const toggle = e.target.closest('[data-dp-toggle]');
  const root = toggle && toggle.closest('#dpSheet');
  if (!root || !root.dpCtx) return;
  root.dpCtx.showPayments = toggle.checked;
  dpPaint(root, root.dpCtx);
  const again = root.querySelector('[data-dp-toggle]');
  if (again) again.focus();
});

/* The amount starts at what is still owed. When the client held back TDS, the cash received is that much less, so
   typing the TDS lowers the amount too, unless the amount was already changed by hand. */
function dpTdsChanged(form, owedPaise) {
  const amount = form.elements.amount;
  const auto = form.dataset.autoAmount ?? amount.defaultValue;
  if (amount.value !== auto) return;
  const tds = gkPaise(form.elements.tds.value) || 0;
  amount.value = (Math.max(0, Number(owedPaise) - tds) / 100).toFixed(2);
  form.dataset.autoAmount = amount.value;
}

document.addEventListener('input', e => {
  const tds = e.target.closest('[data-dp-pay] input[name="tds"]');
  const root = tds && tds.closest('#dpSheet');
  if (!root || !root.dpCtx) return;
  dpTdsChanged(tds.form, root.dpCtx.payStart ?? root.dpCtx.history.owed_paise);
});

document.addEventListener('submit', e => {
  const form = e.target.closest('[data-dp-pay]');
  if (!form) return;
  e.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  dpSubmitPay(form).catch(err => { notify(err.message, true); button.disabled = false; });
});

document.addEventListener('submit', e => {
  const form = e.target.closest('[data-dp-write-off]');
  if (!form) return;
  e.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  dpSubmitWriteOff(form).catch(err => { notify(err.message, true); button.disabled = false; });
});

document.addEventListener('click', e => {
  const send = e.target.closest('[data-dp-send]');
  const sheet = send && send.closest('#dpSheet');
  if (sheet && sheet.dpCtx) {
    send.disabled = true;
    api(`/api/sales/invoices/${Number(sheet.dpCtx.id)}/email`, {method: 'POST', body: '{}'})
      .then(out => { notify(`Sent to ${out.to}.`); send.textContent = 'Sent'; })
      .catch(err => { notify(err.message, true); send.disabled = false; });
    return;
  }
  const party = e.target.closest('[data-dp-party]');
  if (party) { dpClose(); openParty(party.dataset.dpParty); return; }
  const copy = e.target.closest('[data-dp-copy]');
  const root = copy && copy.closest('#dpSheet');
  if (!root || !root.dpCtx) return;
  const text = root.dpCtx.history.share.message;
  const done = () => notify('Message copied. Paste it into WhatsApp or email.');
  if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, () => notify('Could not copy. Select the text and copy it yourself.', true));
  else notify('Copying is not available in this browser.', true);
});

/* Escape closes the sheet; Tab and Shift+Tab stay inside it while it is open. */
document.addEventListener('keydown', e => {
  const root = document.getElementById('dpSheet');
  if (!root) return;
  if (e.key === 'Escape') { e.preventDefault(); dpClose(); return; }
  if (e.key !== 'Tab') return;
  const items = [...root.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), summary')]
    .filter(el => el.offsetParent !== null);
  if (!items.length) return;
  const first = items[0], last = items[items.length - 1];
  if (!root.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
  else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
});
