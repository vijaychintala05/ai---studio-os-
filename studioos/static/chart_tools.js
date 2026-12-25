'use strict';
/* StudioOS chart tools (plan step 11): account page, move entries, merge accounts, import and export, code rules,
   default accounts, watchlist and the Moved entries report. Every change opens an approval ticket in the chat;
   nothing here writes a number by itself. Loaded after chart.js. */

Object.assign(state, {coaTool: null, coaDetails: null, coaWatch: null, coaImport: null, coaMoveLines: null, coaBulk: null, coaOpening: null, coaMoved: null, coaLedgerId: null});

const catEsc = esc;
function catMoney(p) { return coaMoney(Math.abs(Number(p || 0))) + (p > 0 ? ' Dr' : p < 0 ? ' Cr' : ''); }

function catAccountOptions(ch, withBlank, filterFn) {
  const rows = (ch.accounts || []).filter(a => !a.is_group && (!filterFn || filterFn(a))).sort((x, y) => x.name.localeCompare(y.name));
  return (withBlank ? '<option value="">Choose an account</option>' : '') + rows.map(a => `<option value="${Number(a.id)}">${catEsc(a.code)} · ${catEsc(a.name)}${a.active === false ? ' (inactive)' : ''}</option>`).join('');
}

function catTicketOpened(r, doneText) {
  notify(`Ticket #${r.ticket_id} opened. ${doneText}`);
  if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(r.ticket_id, 'Chart of accounts change ready for approval');
  return r;
}

/* ---------- panels ---------- */
function catToolbar() {
  if (!hasFinance()) return '';
  const b = (k, label) => `<button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="${k}" aria-pressed="${state.coaTool === k}">${esc(label)}</button>`;
  return `<details class="money-more"><summary class="btn btn-secondary btn-sm">Account tools</summary><div class="money-more-menu money-more-right" role="group" aria-label="Chart tools">` +
    b('move', 'Move entries') + b('merge', 'Merge accounts') + b('bulk', 'Change many accounts') + b('import', 'Import accounts') + b('opening', 'Opening balances from a file') + b('codes', 'Account codes') + b('defaults', 'Default accounts') + b('moved', 'Moved entries') +
    `<a class="btn btn-secondary btn-sm" href="/api/books/accounts/export.csv?entity_id=${Number(state.coaEntity)}&view=all" download>Export accounts</a></div></details>`;
}

function catWatchCard() {
  const w = state.coaWatch;
  if (!w || !w.length) return '';
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Accounts you watch</div><div class="panel-sub">Only you see this list.</div></div></div><div class="panel-body w-list">` +
    w.map(x => `<div class="ck-row"><div><button class="cx-link" data-action="cat-details" data-id="${Number(x.account_id)}">${catEsc(x.code)} · ${catEsc(x.name)}</button>${x.active === false ? ' ' + pill('inactive', 'warn') : ''}</div><div class="b-num">${x.balance_paise != null ? catMoney(x.side === 'Cr' ? -x.balance_paise : x.balance_paise) : ''}</div></div>`).join('') + '</div></section>';
}

function catDetailsPanel() {
  const d = state.coaDetails;
  if (!d) return '';
  const a = d.account;
  const crumbs = (d.breadcrumb || []).map(c => catEsc(c.name)).join(' › ');
  const used = (d.where_used || []).length
    ? `<ul class="cx-notes">${d.where_used.map(u => `<li>${catEsc(u.text)}${u.count > 1 ? ` (${Number(u.count)})` : ''}</li>`).join('')}</ul>`
    : '<p class="muted">Nothing depends on this account, so it can be made inactive.</p>';
  const hist = (d.history || []).map(h => `<tr><td>${catEsc((h.when || '').slice(0, 10))}</td><td>${catEsc(h.name)}</td><td>${catEsc(h.account_type)}</td><td>${h.active ? 'Active' : 'Inactive'}</td><td><button class="cx-link" data-action="open-ticket" data-id="${Number(h.ticket_id)}">#${Number(h.ticket_id)}</button></td></tr>`).join('');
  const subs = (d.sub_accounts || []).map(s => `<li><button class="cx-link" data-action="cat-details" data-id="${Number(s.id)}">${catEsc(s.code)} · ${catEsc(s.name)}</button>${s.balance_paise != null ? ' ' + catMoney(s.side === 'Cr' ? -s.balance_paise : s.balance_paise) : ''}</li>`).join('');
  const files = (d.files || []).map(f => `<li>${catEsc(f.filename || f.name || 'File')}</li>`).join('');
  const purposes = (d.purposes || []).length ? `<p>Used as: ${d.purposes.map(p => pill(p)).join(' ')}</p>` : '';
  return `<section class="panel section-gap" id="coaDetails"><div class="panel-head"><div><div class="panel-title">${catEsc(a.display_code || a.code)} · ${catEsc(a.name)}</div><div class="panel-sub">${catEsc(crumbs)}</div></div>` +
    `<div class="row-actions"><button type="button" class="btn btn-secondary btn-sm" data-action="cat-watch" data-id="${Number(a.id)}" aria-pressed="${Boolean(d.watching)}">${d.watching ? 'Stop watching' : 'Watch this account'}</button><button type="button" class="btn btn-secondary btn-sm" data-action="cat-details-close">Close</button></div></div>` +
    `<div class="panel-body">${purposes}<h3>Where it is used</h3>${used}${subs ? `<h3>Sub-accounts</h3><ul class="cx-notes">${subs}</ul>` : ''}${files ? `<h3>Files</h3><ul class="cx-notes">${files}</ul>` : ''}</div>` +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Changed</th><th>Name</th><th>Type</th><th>Status</th><th>Ticket</th></tr></thead><tbody>${hist || '<tr><td colspan="5">No changes yet.</td></tr>'}</tbody></table></div></section>`;
}

function catMovePanel(ch) {
  const lines = state.coaMoveLines;
  const rows = lines ? (lines.entries || []).map(r => `<tr><td><input type="checkbox" name="line" value="${Number(r.line_id)}" aria-label="Move this entry"></td><td>${catEsc(r.posted_date_utc)}</td><td>${catEsc(r.narration || String(r.source_event || '').replace(/_/g, ' ').toLowerCase())}</td><td class="b-num">${r.side === 'debit' ? coaMoney(r.amount_paise) : ''}</td><td class="b-num">${r.side === 'credit' ? coaMoney(r.amount_paise) : ''}</td></tr>`).join('') : '';
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Move entries to another account</div><div class="panel-sub">Posted entries are never edited. An approved correction moves the amount; both journals stay in the history. Accounts for customers, suppliers and bank rules cannot be moved here.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div><div class="panel-body">` +
    `<form id="catMoveForm"><div class="g-form"><label class="g-field"><span>Move from</span><select name="from" class="form-input" required>${catAccountOptions(ch, true)}</select></label>` +
    `<label class="g-field"><span>Move to</span><select name="to" class="form-input" required>${catAccountOptions(ch, true)}</select></label>` +
    `<label class="g-field"><span>Date of the correction</span><select name="date_rule" class="form-input"><option value="original">Same date as the original entry</option><option value="today">Today</option></select></label>` +
    `<label class="g-field"><span>Why (at least 10 characters)</span><input name="reason" class="form-input" required minlength="10" maxlength="400"></label></div>` +
    `<div class="money-form-actions"><button type="button" class="btn btn-secondary" data-action="cat-load-lines">Show entries on the “from” account</button></div>` +
    (lines ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th>Date</th><th>Entry</th><th>Debit</th><th>Credit</th></tr></thead><tbody>${rows || '<tr><td colspan="5">No entries on this account.</td></tr>'}</tbody></table></div><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div>` : '') +
    '</form></div></section>';
}

function catMergePanel(ch) {
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Merge two accounts</div><div class="panel-sub">Every entry on the first account moves to the second; the first becomes inactive and its name stays as another name for the second.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div><div class="panel-body">` +
    `<form id="catMergeForm"><div class="g-form"><label class="g-field"><span>Merge this account</span><select name="from" class="form-input" required>${catAccountOptions(ch, true)}</select></label>` +
    `<label class="g-field"><span>Into this account</span><select name="into" class="form-input" required>${catAccountOptions(ch, true, a => a.active !== false)}</select></label>` +
    `<label class="g-field"><span>Date of the correction</span><select name="date_rule" class="form-input"><option value="original">Same date as the original entries</option><option value="today">Today</option></select></label>` +
    `<label class="g-field"><span>Why (at least 10 characters)</span><input name="reason" class="form-input" required minlength="10" maxlength="400"></label></div>` +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form></div></section>';
}

function catImportPanel() {
  const p = state.coaImport;
  const preview = p ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Row</th><th>Name</th><th>Status</th><th>Note</th></tr></thead><tbody>${(p.rows || []).map(r => `<tr><td>${Number(r.row || r.line || 0)}</td><td>${catEsc(r.name)}</td><td>${r.status === 'error' ? pill('Problem', 'critical') : r.status === 'new' ? pill('New', 'good') : pill('Already there')}</td><td>${catEsc(r.message || r.reason || '')}</td></tr>`).join('')}</tbody></table></div><p class="muted">${Number(p.counts.new)} new, ${Number(p.counts['same name'])} already there, ${Number(p.counts.error)} with a problem.</p>` +
    (p.counts.new && !p.counts.error ? '<div class="money-form-actions"><button type="button" class="btn btn-primary" data-action="cat-import-send">Send the new accounts for approval</button></div>' : '') : '';
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Import accounts from a file</div><div class="panel-sub">A CSV with a name and an account type for each row. Parent accounts must already exist. Importing never creates a balance; opening balances are entered separately.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div><div class="panel-body">` +
    `<label class="g-field"><span>Choose a CSV file (up to 1 MB)</span><input type="file" id="catImportFile" accept=".csv,text/csv" class="form-input"></label>${preview}</div></section>`;
}

// One change to many accounts. Checked first, then sent as one change request.
const CAT_BULK = [['inactive', 'Make inactive'], ['active', 'Make active again'], ['parent', 'Move under another group'], ['type', 'Change the account type'], ['set_codes', 'Give a code to those without one']];
function catBulkPanel(ch) {
  const b = state.coaBulk || (state.coaBulk = {picked: [], action: 'inactive', value: '', check: null});
  const rows = (ch.accounts || []).filter(a => !a.is_group).sort((x, y) => x.name.localeCompare(y.name));
  const groups = (ch.accounts || []).filter(a => a.is_group).sort((x, y) => x.name.localeCompare(y.name));
  const why = new Map(((b.check || {}).accounts || []).map(r => [Number(r.account_id), r]));
  const value = b.action === 'parent' ? fieldRow('bulk', 'value', {label: 'New group', kind: 'select', required: true, value: b.value, blank: 'Choose a group', options: groups.map(g => [g.id, g.name])})
    : b.action === 'type' ? fieldRow('bulk', 'value', {label: 'New type', kind: 'select', required: true, value: b.value, blank: 'Choose a type', options: (ch.account_types || []).map(t => [t.key, t.label])}) : '';
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Change many accounts</div><div class="panel-sub">Tick up to 200 accounts, check them, then send one change request.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div><div class="panel-body"><form id="catBulkForm"><div class="g-form">` +
    `${fieldRow('bulk', 'action', {id: 'catBulkAction', label: 'What to do', kind: 'select', blank: false, value: b.action, options: CAT_BULK})}${value}</div>` +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th scope="col">Account</th><th scope="col">Status</th><th scope="col">Check</th></tr></thead><tbody>${rows.map(a => { const c = why.get(Number(a.id));
      return `<tr><td><input type="checkbox" name="account" value="${Number(a.id)}"${b.picked.includes(Number(a.id)) ? ' checked' : ''} aria-label="Choose ${catEsc(a.name)}"></td><td>${catEsc(a.code)} · ${catEsc(a.name)}</td><td>${a.active === false ? 'Inactive' : 'Active'}</td><td>${c ? (c.ok ? pill('Can change', 'good') : pill('Cannot', 'critical') + ' ' + catEsc(c.reason)) : ''}</td></tr>`; }).join('')}</tbody></table></div>` +
    `<div class="money-form-actions"><button type="submit" class="btn btn-secondary">Check these accounts</button>${b.check && b.check.can_change && !b.check.cannot_change ? `<button type="button" class="btn btn-primary" data-action="cat-bulk-send">Send ${Number(b.check.can_change)} for approval</button>` : ''}</div></form></div></section>`;
}
function catBulkBody() { const b = state.coaBulk; return JSON.stringify({entity_id: state.coaEntity, account_ids: b.picked, action: b.action, value: b.action === 'set_codes' ? 'missing' : b.action === 'parent' ? Number(b.value) : b.action === 'type' ? b.value : null}); }

// Opening balances from a file: fills a list to read through, then one change request.
function catOpeningPanel(ch) {
  const o = state.coaOpening, by = new Map((ch.accounts || []).map(a => [Number(a.id), a]));
  let body = '';
  if (o) {
    const dr = o.balances.filter(b => b.signed_paise > 0).reduce((s, b) => s + b.signed_paise, 0), cr = o.balances.filter(b => b.signed_paise < 0).reduce((s, b) => s - b.signed_paise, 0);
    const ready = o.balances.length && !o.problems.length && dr === cr;
    body = (o.problems.length ? `<div class="notice warn"><strong>Fix these in the file, then choose it again:</strong><ul>${o.problems.map(p => `<li>${catEsc(p)}</li>`).join('')}</ul></div>` : '') +
      `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Account</th><th scope="col">Debit</th><th scope="col">Credit</th></tr></thead><tbody>${o.balances.map(b => { const a = by.get(Number(b.account_id)) || {};
        return `<tr><td>${catEsc(a.code || '')} · ${catEsc(a.name || '')}</td><td class="b-num">${b.signed_paise > 0 ? coaMoney(b.signed_paise) : ''}</td><td class="b-num">${b.signed_paise < 0 ? coaMoney(-b.signed_paise) : ''}</td></tr>`; }).join('')}</tbody><tfoot><tr><th scope="row">Total</th><td class="b-num">${coaMoney(dr)}</td><td class="b-num">${coaMoney(cr)}</td></tr></tfoot></table></div>` +
      (dr !== cr ? `<p class="muted">Debits and credits differ by ${coaMoney(Math.abs(dr - cr))}. They must match.</p>` : '') +
      (ready ? '<form id="catOpeningForm">' + fieldRow('opening', 'as_of', {label: 'Balances as on', kind: 'date', required: true}) + '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>' : '');
  }
  return '<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Opening balances from a file</div><div class="panel-sub">A CSV with an Account column (name or code) and either Debit and Credit columns or one Balance column, in rupees. Allowed once, before the first entry.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div><div class="panel-body">' +
    `<div class="field"><label for="catOpeningFile">Choose a CSV file (up to 1 MB)</label><input type="file" id="catOpeningFile" accept=".csv,text/csv" class="form-input"></div>${body}</div></section>`;
}

function catCodesPanel(ch) {
  const s = ch.settings || {auto_codes: false, require_code: false, code_series: {}};
  const natures = ['asset', 'liability', 'equity', 'income', 'expense'];
  const series = natures.map(n => { const x = (s.code_series || {})[n] || {}; return `<tr><td>${esc(n)}</td><td><input class="form-input" name="prefix_${n}" value="${catEsc(x.prefix || '')}" maxlength="6" aria-label="Prefix for ${n}"></td><td><input class="form-input" type="number" min="0" name="start_${n}" value="${x.start != null ? Number(x.start) : ''}" aria-label="First number for ${n}"></td><td><input class="form-input" type="number" min="1" max="8" name="width_${n}" value="${x.width != null ? Number(x.width) : ''}" aria-label="Digits for ${n}"></td></tr>`; }).join('');
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Account codes</div><div class="panel-sub">Rules for new accounts only. Existing codes never change by themselves.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div><div class="panel-body">` +
    `<form id="catCodesForm"><label class="checkbox-row"><input type="checkbox" name="auto_codes"${s.auto_codes ? ' checked' : ''}> <span>Number new accounts automatically</span></label>` +
    `<label class="checkbox-row"><input type="checkbox" name="require_code"${s.require_code ? ' checked' : ''}> <span>Every new account must have a code</span></label>` +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Kind</th><th>Prefix</th><th>First number</th><th>Digits</th></tr></thead><tbody>${series}</tbody></table></div>` +
    `<label class="g-field"><span>Why</span><input name="why" class="form-input" maxlength="400"></label><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form></div></section>`;
}

function catDefaultsPanel(ch) {
  const rows = (ch.defaults || []).map(d => `<tr><td>${catEsc(d.label)}<div class="muted">${catEsc(d.applies_to)}</div></td><td>${(d.choices || []).length
    ? `<select class="form-input" name="acc_${catEsc(d.purpose)}" data-purpose="${catEsc(d.purpose)}" data-current="${Number(d.account_id || 0)}" aria-label="Account for ${catEsc(d.label)}">${d.account_id ? '' : '<option value="">Not chosen yet</option>'}${catAccountOptions(ch, false, a => d.choices.includes(a.id)).replace(`value="${Number(d.account_id)}"`, `value="${Number(d.account_id)}" selected`)}</select>`
    : `<span class="muted">No account of this kind yet. ${['inventory', 'grni'].includes(d.purpose) ? 'It is made when stock tracking is switched on.' : 'Add one under New account first.'}</span>`}</td></tr>`).join('');
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Default accounts</div><div class="panel-sub">Which account the books use for each job. A change affects entries made from now on, never ones already posted.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div><div class="panel-body">` +
    `<form id="catDefaultsForm"><div class="w-table-wrap"><table class="w-table"><tbody>${rows}</tbody></table></div><label class="g-field"><span>Why</span><input name="why" class="form-input" maxlength="400"></label><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send changes for approval</button></div></form></div></section>`;
}

function catMovedPanel() {
  const m = state.coaMoved;
  const rows = m ? (m.rows || []).map(r => `<tr><td>${catEsc(r.date)}</td><td>${catEsc(r.from_account)}</td><td>${catEsc(r.to_account)}</td><td class="b-num">${coaMoney(r.amount_paise)}</td><td>${catEsc(r.reason)}</td></tr>`).join('') : '';
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Moved entries</div><div class="panel-sub">Entries an approved correction moved from one account to another.</div></div><button type="button" class="btn btn-secondary btn-sm" data-action="cat-tool" data-tool="">Close</button></div>` +
    (m ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>From</th><th>To</th><th>Amount</th><th>Why</th></tr></thead><tbody>${rows || '<tr><td colspan="5">Nothing has been moved.</td></tr>'}</tbody></table></div>` : '<div class="panel-body">Loading…</div>') + '</section>';
}

function catToolPanel(ch) {
  switch (state.coaTool) {
    case 'move': return catMovePanel(ch);
    case 'merge': return catMergePanel(ch);
    case 'import': return catImportPanel();
    case 'opening': return catOpeningPanel(ch);
    case 'bulk': return catBulkPanel(ch);
    case 'codes': return catCodesPanel(ch);
    case 'defaults': return catDefaultsPanel(ch);
    case 'moved': return catMovedPanel();
    default: return '';
  }
}

/* ---------- wiring into the chart page ---------- */
const _catChartView = chartView;
chartView = function () {
  let html = _catChartView();
  const ch = state.coa && state.coa.chart;
  if (!ch || !ch.standard) return html;
  if (state.coaWatch === null) catLoadWatch();
  const marker = '<section class="panel"><div class="panel-head"><div><div class="panel-title">Accounts</div>';
  const slot = '<!--chart-tools-->', placed = html.includes(slot);
  if (placed) html = html.replace(slot, () => catToolbar());
  const extra = (placed ? '' : catToolbar()) + catToolPanel(ch) + catDetailsPanel() + catWatchCard();
  if (html.includes(marker)) html = html.replace(marker, extra + marker);
  const ledgerClose = '<button class="btn btn-secondary btn-sm" data-action="coa-ledger-close">Close</button>';
  if (state.coaLedgerId && html.includes(ledgerClose)) {
    html = html.replace(ledgerClose, `<button class="btn btn-secondary btn-sm" data-action="cat-details" data-id="${Number(state.coaLedgerId)}">Account page</button> ` + ledgerClose);
  }
  return html;
};

async function catLoadWatch() {
  state.coaWatch = [];
  try { state.coaWatch = await api('/api/finance-ledger/watchlist'); } catch (e) { state.coaWatch = []; }
  render();
}

/* ---------- events ---------- */
window.addEventListener('click', e => {
  const l = e.target.closest('[data-action="coa-ledger"]');
  if (l) state.coaLedgerId = Number(l.dataset.id);
  if (e.target.closest('[data-action="coa-ledger-close"]')) state.coaLedgerId = null;
}, true);

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-action^="cat-"]');
  if (!b) return;
  e.stopImmediatePropagation();
  const a = b.dataset.action;
  try {
    if (a === 'cat-tool') {
      state.coaTool = b.dataset.tool || null; state.coaImport = null; state.coaMoveLines = null; state.coaBulk = null; state.coaOpening = null;
      if (state.coaTool === 'moved') { state.coaMoved = null; render(); state.coaMoved = await api('/api/books/reports/moved-entries?entity_id=' + state.coaEntity); }
      render(); return;
    }
    if (a === 'cat-details') {
      state.coaDetails = await api(`/api/finance-ledger/account/${state.coaEntity}/${Number(b.dataset.id)}`);
      render(); $('coaDetails')?.scrollIntoView({block: 'start'}); return;
    }
    if (a === 'cat-details-close') { state.coaDetails = null; render(); return; }
    if (a === 'cat-watch') {
      const on = !state.coaDetails.watching;
      await api(`/api/finance-ledger/account/${state.coaEntity}/${Number(b.dataset.id)}/watch?on=${on}`, {method: 'PUT'});
      state.coaDetails.watching = on; state.coaWatch = null; render(); return;
    }
    if (a === 'cat-load-lines') {
      const from = Number(document.querySelector('#catMoveForm [name=from]').value);
      if (!from) { notify('Choose the account to move entries from.', true); return; }
      const keep = {to: document.querySelector('#catMoveForm [name=to]').value, reason: document.querySelector('#catMoveForm [name=reason]').value};
      const r = await api(`/api/finance-ledger/general-ledger/${state.coaEntity}/${from}`);
      state.coaMoveLines = r; state.coaMoveFrom = from; render();
      const f = document.getElementById('catMoveForm');
      if (f) { f.from.value = from; f.to.value = keep.to; f.reason.value = keep.reason; }
      return;
    }
    if (a === 'cat-bulk-send') {
      b.disabled = true;
      catTicketOpened(await api('/api/books/accounts/bulk', {method: 'POST', body: catBulkBody()}), 'Approve it to change the accounts.');
      state.coaBulk = null; state.coaTool = null; state.coa = null; render(); return;
    }
    if (a === 'cat-import-send') {
      b.disabled = true;
      catTicketOpened(await api('/api/books/accounts/import/draft', {method: 'POST', body: JSON.stringify({entity_id: state.coaEntity, csv_text: state.coaImport.csv})}), 'Approve it to add the new accounts.');
      state.coaImport = null; state.coaTool = null; state.coa = null; render(); return;
    }
  } catch (err) { b.disabled = false; notify(err.message, true); }
}, true);

document.addEventListener('change', async e => {
  if (e.target.closest?.('#catBulkForm')) {
    const b = state.coaBulk, had = Boolean(b.check);
    b.picked = Array.from(e.target.form.querySelectorAll('input[name=account]:checked')).map(x => Number(x.value));
    b.check = null;                                  // any change needs a fresh check before it can be sent
    if (e.target.name === 'value') b.value = e.target.value;
    if (e.target.id === 'catBulkAction') { b.action = e.target.value; b.value = ''; }
    if (had || e.target.id === 'catBulkAction') render();
    return;
  }
  if (e.target.id === 'catOpeningFile') {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    if (file.size > 1000000) { notify('The file is larger than 1 MB.', true); return; }
    try { state.coaOpening = await api('/api/books/opening-balances/csv', {method: 'POST', body: JSON.stringify({entity_id: state.coaEntity, csv_text: await file.text()})}); render(); }
    catch (err) { notify(err.message, true); }
    return;
  }
  if (e.target.id !== 'catImportFile') return;
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  if (file.size > 1000000) { notify('The file is larger than 1 MB.', true); return; }
  try {
    const csv = await file.text();
    const p = await api('/api/books/accounts/import/preview', {method: 'POST', body: JSON.stringify({entity_id: state.coaEntity, csv_text: csv})});
    p.csv = csv; state.coaImport = p; render();
  } catch (err) { notify(err.message, true); }
});

document.addEventListener('submit', async e => {
  const f = e.target.closest('#catBulkForm, #catOpeningForm, #catMoveForm, #catMergeForm, #catCodesForm, #catDefaultsForm');
  if (!f) return;
  e.preventDefault();
  try {
    if (f.id === 'catBulkForm') {
      if (!state.coaBulk.picked.length) { notify('Tick at least one account.', true); return; }
      if (state.coaBulk.picked.length > 200) { notify('Tick at most 200 accounts at a time.', true); return; }
      state.coaBulk.check = await api('/api/books/accounts/bulk/preview', {method: 'POST', body: catBulkBody()}); render(); return;
    }
    if (f.id === 'catOpeningForm') {
      catTicketOpened(await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: 'finance_opening_balances', data: {entity_id: state.coaEntity, as_of: f.as_of.value, balances: state.coaOpening.balances}, evidence: 'Opening balances read from a file'})}), 'Approve it to start the books with these balances.');
      state.coaOpening = null;
    } else if (f.id === 'catMoveForm') {
      const ids = Array.from(f.querySelectorAll('input[name=line]:checked')).map(x => Number(x.value));
      if (!ids.length) { notify('Tick at least one entry to move.', true); return; }
      catTicketOpened(await api('/api/books/accounts/move-entries', {method: 'POST', body: JSON.stringify({entity_id: state.coaEntity, from_account_id: Number(f.from.value), to_account_id: Number(f.to.value), line_ids: ids, date_rule: f.date_rule.value, reason: f.reason.value.trim()})}), 'Approve it to move the entries.');
    } else if (f.id === 'catMergeForm') {
      catTicketOpened(await api('/api/books/accounts/merge', {method: 'POST', body: JSON.stringify({entity_id: state.coaEntity, from_account_id: Number(f.from.value), into_account_id: Number(f.into.value), date_rule: f.date_rule.value, reason: f.reason.value.trim()})}), 'Approve it to merge the accounts.');
    } else if (f.id === 'catCodesForm') {
      const series = {};
      ['asset', 'liability', 'equity', 'income', 'expense'].forEach(n => {
        const start = f.elements['start_' + n].value, width = f.elements['width_' + n].value;
        if (start !== '' && width !== '') series[n] = {prefix: f.elements['prefix_' + n].value.trim(), start: Number(start), width: Number(width)};
      });
      catTicketOpened(await api('/api/books/chart-settings', {method: 'POST', body: JSON.stringify({entity_id: state.coaEntity, auto_codes: f.auto_codes.checked, require_code: f.require_code.checked, code_series: series, why: f.why.value.trim()})}), 'Approve it to change the code rules.');
    } else {
      const changed = Array.from(f.querySelectorAll('select[data-purpose]')).filter(s => Number(s.value) && Number(s.value) !== Number(s.dataset.current));
      if (!changed.length) { notify('No default account was changed.', true); return; }
      for (const s of changed) catTicketOpened(await api('/api/books/default-accounts', {method: 'POST', body: JSON.stringify({entity_id: state.coaEntity, purpose: s.dataset.purpose, account_id: Number(s.value), why: f.why.value.trim()})}), 'Approve it to change the default account.');
    }
    state.coaTool = null; state.coa = null; render();
  } catch (err) { notify(err.message, true); }
});
