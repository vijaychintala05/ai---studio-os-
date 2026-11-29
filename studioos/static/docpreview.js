'use strict';
/* "Details" sheet for one supplier bill or client invoice, in the style of Zoho Books: status, how much is settled,
   how many part-payments were made, the payment list, and a switch that decides whether the PDF carries that payment
   history. Read-only: it only reads GET .../payment-history and opens the PDF in a new tab (the page's security rules
   do not allow showing a PDF inside the page). Loaded after books.js and sales.js. */

const DP_KINDS = {
  bill: {name: 'Bill', root: '/api/books/bills'},
  invoice: {name: 'Invoice', root: '/api/sales/invoices'},
};
const dpBase = (kind, id) => DP_KINDS[kind].root + '/' + Number(id);
const dpRs = paise => inr(Number(paise || 0) / 100);

const DP_TYPE_WORDS = {payment: 'Payment', tds: 'Tax deducted', advance: 'Advance applied', credit: 'Credit note'};

function dpPartWords(h) {
  const n = Number(h.part_payment_count || 0);
  if (n) return `${n} part-payment${n === 1 ? '' : 's'}, balance still due`;
  const all = Number(h.payment_count || 0);
  return all ? `${all} payment${all === 1 ? '' : 's'}, fully paid` : 'No payments yet';
}

function dpRows(h) {
  if (!h.rows.length) return '<p class="muted">Nothing has been paid against this yet.</p>';
  return `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Reference</th><th>Type</th><th class="num">Amount</th></tr></thead><tbody>` +
    h.rows.map(r => `<tr${r.reversed ? ' class="dp-reversed"' : ''}><td>${esc(r.date || '-')}</td><td>${esc(r.reference || '-')}</td>` +
      `<td>${esc(r.method || DP_TYPE_WORDS[r.kind] || '')}${r.reversed ? ' ' + pill('Reversed', 'warn') : ''}</td>` +
      `<td class="num">${esc(dpRs(r.amount_paise))}</td></tr>`).join('') + '</tbody></table></div>' +
    (h.reversed_count ? '<p class="muted">Reversed entries stay on the record and are not counted in the totals.</p>' : '');
}

function dpPaint(root, ctx) {
  const h = ctx.history;
  const on = ctx.showPayments;
  root.querySelector('[data-dp-body]').innerHTML =
    `<div class="dp-chips">${pill(dpPartWords(h), Number(h.part_payment_count) ? 'warn' : 'good')}</div>` +
    `<progress class="dp-progress" max="${Number(h.total_paise) || 1}" value="${Number(h.settled_paise) || 0}" aria-label="Amount settled"></progress>` +
    `<dl class="dp-facts"><div><dt>Total</dt><dd>${esc(dpRs(h.total_paise))}</dd></div><div><dt>Settled</dt><dd>${esc(dpRs(h.settled_paise))}</dd></div>` +
    `<div><dt>Still owed</dt><dd>${esc(dpRs(h.owed_paise))}</dd></div></dl>` +
    `<label class="dp-switch"><input type="checkbox" role="switch" data-dp-toggle${on ? ' checked' : ''}><span class="dp-track" aria-hidden="true"></span>` +
    `<span>Show payment history on the PDF</span></label>` + (on ? dpRows(h) : '');
  const link = root.querySelector('[data-dp-pdf]');
  link.href = `${dpBase(ctx.kind, ctx.id)}/pdf?payments=${on ? 'true' : 'false'}`;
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
    `<div data-dp-body><div class="loading">Loading…</div></div>` +
    `<footer class="dp-foot"><a class="btn btn-primary btn-sm" data-dp-pdf href="#" target="_blank" rel="noopener">Open PDF</a></footer></section>`;
  document.body.appendChild(root);
  root.querySelector('[data-dp-close]').focus();
  try {
    ctx.history = await api(`${dpBase(kind, ctx.id)}/payment-history`);
    ctx.showPayments = !!ctx.history.show_by_default;
    root.dpCtx = ctx;
    dpPaint(root, ctx);
  } catch (err) {
    root.querySelector('[data-dp-body]').innerHTML = `<p class="muted">${esc(err.message)}</p>`;
  }
}

document.addEventListener('click', e => {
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

document.addEventListener('keydown', e => { if (e.key === 'Escape') dpClose(); });
