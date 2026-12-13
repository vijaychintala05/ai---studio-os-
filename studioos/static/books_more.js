'use strict';
/* StudioOS more Books tools (plan step 25): the new reports with save and PDF, bank period reconciliation, reporting tags,
   fixed assets and the GSTR-2B check. Shown under the Reports screen. Every change opens an approval ticket;
   nothing here writes a number by itself. Loaded after reports.js. */

state.bm = {tool: null, kinds: null, result: null, saved: null, bankId: null, banks: null, dash: null, tags: null, assets: null, gstr: null};
const BM_KINDS = [
  ['day_book', 'Day book'], ['journal_report', 'Journal report'], ['general_ledger', 'Detailed general ledger'], ['account_type_summary', 'Account type summary'],
  ['business_ratios', 'Business performance ratios'], ['expenses_by_category', 'Expenses by category'], ['expenses_by_employee', 'Expenses by employee'],
  ['expenses_by_project', 'Expenses by project'], ['expenses_by_client', 'Expenses by client'], ['billable_expenses', 'Billable expenses'],
  ['expense_details', 'Expense details'], ['bank_status', 'Bank reconciliation status'], ['unmatched_by_age', 'Unmatched bank lines by age'],
  ['pnl_by_tag', 'Profit and loss by tag'], ['pnl', 'Profit and loss'], ['balance_sheet', 'Balance sheet'], ['trial_balance', 'Trial balance'],
  ['cash_flow', 'Cash flow'], ['moved_entries', 'Moved entries'],
];
const BM_PRESETS = [['this_year', 'This financial year'], ['last_year', 'Last financial year'], ['this_quarter', 'This quarter'], ['last_quarter', 'Last quarter'], ['this_month', 'This month'], ['last_month', 'Last month'], ['year_to_date', 'Year to date'], ['custom', 'Custom dates']];

function bmEsc(v) { return esc(String(v ?? '')); }
function bmEntity() { return Number(state.rp && state.rp.entityId) || 0; }
function bmRs(p) { return typeof inr === 'function' ? inr(Number(p || 0) / 100) : String(Number(p || 0) / 100); }
function bmLabel(k) { return String(k).replace(/_paise$/, '').replace(/_hundredths$/, ' (x100)').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase()); }
function bmCell(k, v) { return v == null ? '' : (/_paise$/.test(k) && Number.isInteger(v)) ? bmRs(v) : typeof v === 'object' ? '' : bmEsc(v); }

function bmTables(data) {
  const out = [];
  Object.entries(data || {}).forEach(([name, value]) => {
    if (name === 'report' || name === 'drill' || name === 'compare') return;
    if (Array.isArray(value) && value.length && value.every(r => r && typeof r === 'object' && !Array.isArray(r))) {
      const cols = Object.keys(value[0]).filter(k => typeof value[0][k] !== 'object' || value[0][k] === null).slice(0, 8);
      out.push(`<h3>${bmEsc(bmLabel(name))}</h3><div class="w-table-wrap"><table class="w-table"><thead><tr>${cols.map(c => `<th scope="col">${bmEsc(bmLabel(c))}</th>`).join('')}</tr></thead><tbody>` +
        value.slice(0, 500).map(r => `<tr>${cols.map(c => `<td${/_paise$/.test(c) ? ' class="b-num"' : ''}>${bmCell(c, r[c])}</td>`).join('')}</tr>`).join('') + '</tbody></table></div>');
    }
  });
  return out.join('') || '<p class="muted">Nothing to show for this period.</p>';
}

function bmClose() { return '<button type="button" class="btn btn-secondary btn-sm" data-action="bm-tool" data-tool="">Close</button>'; }
function bmPanel(title, sub, body) {
  return `<section class="panel section-gap" id="bmPanel"><div class="panel-head"><div><div class="panel-title">${bmEsc(title)}</div><div class="panel-sub">${bmEsc(sub)}</div></div>${bmClose()}</div><div class="panel-body">${body}</div></section>`;
}

function bmReportsPanel() {
  const b = state.bm;
  const kinds = BM_KINDS.map(([k, l]) => `<option value="${k}">${bmEsc(l)}</option>`).join('');
  const presets = BM_PRESETS.map(([k, l]) => `<option value="${k}">${bmEsc(l)}</option>`).join('');
  const saved = (b.saved || []).map(s => `<li><button type="button" class="cx-link" data-action="bm-run-saved" data-id="${Number(s.id)}">${bmEsc(s.name)}</button> <button type="button" class="btn btn-secondary btn-sm" data-action="bm-remove-saved" data-id="${Number(s.id)}">Remove</button></li>`).join('');
  const pdf = b.query ? `<a class="btn btn-secondary btn-sm" href="/api/books/reports/run.pdf?${bmEsc(b.query)}" target="_blank" rel="noopener">Download PDF</a>` : '';
  return bmPanel('More reports', 'Every report uses the same periods and can be saved or downloaded as a PDF. Figures come from approved, posted entries only.',
    `<form id="bmReportForm"><div class="g-form"><label class="g-field"><span>Report</span><select name="kind" class="form-input">${kinds}</select></label>` +
    `<label class="g-field"><span>Period</span><select name="preset" class="form-input">${presets}</select></label>` +
    '<label class="g-field"><span>From (custom)</span><input type="date" name="date_from" class="form-input"></label><label class="g-field"><span>To (custom)</span><input type="date" name="date_to" class="form-input"></label>' +
    '<label class="g-field"><span>Tag name (for “by tag”)</span><input name="tag" class="form-input" maxlength="60"></label>' +
    '<label class="g-field"><span>Earlier periods to compare</span><input type="number" name="compare" class="form-input" min="0" max="5" value="0"></label></div>' +
    `<div class="money-form-actions"><button type="submit" class="btn btn-primary">Run</button> ${pdf}</div></form>` +
    (b.result ? `<div class="section-gap"><h3>${bmEsc(b.result.report.title)}</h3>${bmTables(b.result)}</div>` +
      '<form id="bmSaveForm" class="section-gap"><div class="g-form"><label class="g-field"><span>Save this report as</span><input name="name" class="form-input" required minlength="2" maxlength="120"></label></div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Save</button></div></form>' : '') +
    (saved ? `<h3>Your saved reports</h3><ul class="cx-notes">${saved}</ul>` : ''));
}

function bmBankPanel() {
  const b = state.bm;
  const opts = (b.banks || []).map(x => `<option value="${Number(x.id)}"${Number(b.bankId) === Number(x.id) ? ' selected' : ''}>${bmEsc(x.display_name || x.name)}</option>`).join('');
  const d = b.dash;
  const card = d ? `<div class="sense-kpi-row"><div class="sense-kpi"><div class="sense-kpi-label">Lines still open</div><div class="sense-kpi-val">${Number(d.lines_open)}</div><div class="sense-kpi-sub">of ${Number(d.lines_total)}; ${Number(d.lines_set_aside)} set aside</div></div>` +
    `<div class="sense-kpi"><div class="sense-kpi-label">Books balance</div><div class="sense-kpi-val">${bmEsc(bmRs(d.book_balance_paise))}</div></div>` +
    `<div class="sense-kpi"><div class="sense-kpi-label">Statement balance</div><div class="sense-kpi-val">${bmEsc(bmRs(d.statement_balance_paise))}</div></div>` +
    `<div class="sense-kpi"><div class="sense-kpi-label">Reconciled up to</div><div class="sense-kpi-val">${d.last_reconciled ? bmEsc(d.last_reconciled.date_to) : 'Not yet'}</div></div></div>` +
    (d.last_reconciled ? `<div class="money-form-actions"><button type="button" class="btn btn-secondary btn-sm" data-action="bm-undo-period" data-id="${Number(d.last_reconciled.id)}">Undo the last reconciliation</button></div>` : '') : '';
  return bmPanel('Bank accounts', 'Reconcile a period when every statement line is matched or set aside and the difference is zero. A reconciled period is locked until you undo it.',
    `<label class="g-field"><span>Bank account</span><select id="bmBank" class="form-input"><option value="">Choose a bank</option>${opts}</select></label>${card}` +
    (d ? '<form id="bmPeriodForm" class="section-gap"><div class="g-form"><label class="g-field"><span>Period starts</span><input type="date" name="date_from" class="form-input" required></label>' +
      '<label class="g-field"><span>Period ends</span><input type="date" name="date_to" class="form-input" required></label>' +
      '<label class="g-field"><span>Statement closing balance (₹, minus if overdrawn)</span><input name="closing" class="form-input" required inputmode="decimal"></label></div>' +
      '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>' : ''));
}

function bmTagsPanel() {
  const t = state.bm.tags || [];
  const rows = t.map(x => `<tr><td>${bmEsc(x.name)}</td><td>${bmEsc((x.options || []).join(', '))}</td></tr>`).join('');
  return bmPanel('Reporting tags', 'Up to 5 tags with up to 200 options each. A tag never changes the books; it gives reports another way to cut the figures.',
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Tag</th><th scope="col">Options</th></tr></thead><tbody>${rows || '<tr><td colspan="2">No tags yet.</td></tr>'}</tbody></table></div>` +
    '<form id="bmTagForm" class="section-gap"><div class="g-form"><label class="g-field"><span>Tag name</span><input name="name" class="form-input" required maxlength="60"></label>' +
    '<label class="g-field"><span>Options, separated by commas</span><input name="options" class="form-input" required></label></div><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>');
}

function bmAssetsPanel(ch) {
  const a = state.bm.assets;
  const rows = ((a && a.assets) || []).map(x => `<tr><td>${bmEsc(x.name)}</td><td>${bmEsc(x.method.toUpperCase())}</td><td class="b-num">${bmEsc(bmRs(x.cost_paise))}</td><td class="b-num">${bmEsc(bmRs(x.depreciation_paise))}</td><td class="b-num">${bmEsc(bmRs(x.book_value_paise))}</td><td>${bmEsc(x.next_month)}</td></tr>`).join('');
  const accts = (state.bm.accounts || []).map(x => `<option value="${Number(x.id)}">${bmEsc(x.code)} · ${bmEsc(x.name)}</option>`).join('');
  const sel = (n, l) => `<label class="g-field"><span>${l}</span><select name="${n}" class="form-input" required><option value="">Choose an account</option>${accts}</select></label>`;
  return bmPanel('Fixed assets', 'Register an asset, then post each month’s depreciation. Straight line or written-down value; the first month is pro rata by days.',
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Asset</th><th scope="col">Method</th><th scope="col">Cost</th><th scope="col">Depreciation so far</th><th scope="col">Book value</th><th scope="col">Next month</th></tr></thead><tbody>${rows || '<tr><td colspan="6">No assets yet.</td></tr>'}</tbody></table></div>` +
    '<form id="bmDepForm" class="section-gap"><div class="g-form"><label class="g-field"><span>Post depreciation for month</span><input type="month" name="ym" class="form-input" required></label></div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Send for approval</button></div></form>' +
    '<form id="bmAssetForm" class="section-gap"><h3>Register an asset</h3><div class="g-form"><label class="g-field"><span>Name</span><input name="name" class="form-input" required maxlength="150"></label>' +
    '<label class="g-field"><span>Purchase date</span><input type="date" name="purchase_date" class="form-input" required></label>' +
    '<label class="g-field"><span>Cost (₹)</span><input name="cost" class="form-input" required inputmode="decimal"></label><label class="g-field"><span>Salvage value (₹)</span><input name="salvage" class="form-input" inputmode="decimal" value="0"></label>' +
    '<label class="g-field"><span>Method</span><select name="method" class="form-input"><option value="slm">Straight line</option><option value="wdv">Written-down value</option></select></label>' +
    '<label class="g-field"><span>Life in months (straight line)</span><input type="number" name="life" class="form-input" min="1" max="600"></label>' +
    '<label class="g-field"><span>Yearly rate % (written-down value)</span><input name="rate" class="form-input" inputmode="decimal"></label>' +
    `${sel('asset_account_id', 'Asset account')}${sel('expense_account_id', 'Depreciation expense account')}${sel('accum_account_id', 'Accumulated depreciation account')}</div>` +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>');
}

function bmGstrPanel() {
  const g = state.bm.gstr;
  const t = g && g.totals;
  const sum = t ? `<p>Matched <strong>${Number(t.matched)}</strong> · Different <strong>${Number(t.mismatch)}</strong> · Only in your books <strong>${Number(t.in_books_only)}</strong> · Only on GSTR-2B <strong>${Number(t.in_2b_only)}</strong>. Tax at risk: ${bmEsc(bmRs(t.tax_at_risk_paise))}. A difference of ₹1 or less in a tax head counts as matched.</p>` +
    bmTables({different: (g.mismatch || []).map(m => ({gstin: m.gstin, invoice_number: m.invoice_number, igst_diff_paise: m.difference.igst_paise, cgst_diff_paise: m.difference.cgst_paise, sgst_diff_paise: m.difference.sgst_paise})),
      only_in_books: g.in_books_only, only_on_gstr2b: g.in_2b_only}) : '';
  return bmPanel('Check supplier bills against GSTR-2B', 'Upload the GSTR-2B file from the GST portal (JSON), or a CSV with the columns gstin, invoice_number, invoice_date, taxable, cgst, sgst, igst (in rupees). Nothing is saved.',
    '<label class="g-field"><span>GSTR-2B file</span><input type="file" id="bmGstrFile" class="form-input" accept=".json,.csv,application/json,text/csv"></label>' + sum);
}

function bmToolbar() {
  const b = (k, l) => `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-tool" data-tool="${k}" aria-pressed="${state.bm.tool === k}">${bmEsc(l)}</button>`;
  return '<div class="money-filter-row section-gap" role="group" aria-label="More Books tools"><div class="money-toolbar-group">' +
    b('reports', 'More reports') + b('bank', 'Bank reconciliation') + b('tags', 'Reporting tags') + b('assets', 'Fixed assets') + b('gstr', 'GSTR-2B check') + '</div></div>';
}

function bmToolPanel() {
  switch (state.bm.tool) {
    case 'reports': return bmReportsPanel();
    case 'bank': return bmBankPanel();
    case 'tags': return bmTagsPanel();
    case 'assets': return bmAssetsPanel();
    case 'gstr': return bmGstrPanel();
    default: return '';
  }
}

const _bmReportsView = rpReportsView;
rpReportsView = function () {
  const html = _bmReportsView();
  if (!state.rp.opts || !state.rp.entityId) return html;
  return html + bmToolbar() + bmToolPanel();
};
if (typeof RP_VIEWS !== 'undefined' && RP_VIEWS.reports) RP_VIEWS.reports[1] = rpReportsView;

function bmTicket(r, text) {
  notify(`Ticket #${r.ticket_id} opened. ${text}`);
  if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(r.ticket_id, 'Books change ready for approval');
}
function bmPaise(raw) {
  const s = String(raw || '').trim().replace(/,/g, '').replace(/^₹/, '');
  const m = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(s);
  if (!m) return null;
  const v = Number(m[2]) * 100 + Number((m[3] || '').padEnd(2, '0') || 0);
  return m[1] ? -v : v;
}
function bmParams(f) {
  const p = new URLSearchParams({kind: f.kind.value, entity_id: String(bmEntity()), preset: f.preset.value});
  if (f.preset.value === 'custom') { if (f.date_from.value) p.set('date_from', f.date_from.value); if (f.date_to.value) p.set('date_to', f.date_to.value); }
  if (f.tag.value.trim()) p.set('tag', f.tag.value.trim());
  if (Number(f.compare.value) > 0) p.set('compare', String(Number(f.compare.value)));
  return p;
}

async function bmLoad(tool) {
  const b = state.bm, ent = bmEntity();
  if (tool === 'reports') { try { b.saved = (await api('/api/books/reports/saved')).reports; } catch (e) { b.saved = []; } }
  if (tool === 'bank') { b.banks = await api(`/api/finance-ledger/banks/${ent}`); b.dash = null; }
  if (tool === 'tags') b.tags = (await api(`/api/books/tags?entity_id=${ent}`)).tags;
  if (tool === 'assets') {
    b.assets = await api(`/api/books/fixed-assets?entity_id=${ent}`);
    const ch = await api(`/api/finance-ledger/chart/${ent}`);
    b.accounts = (ch.accounts || []).filter(a => !a.is_group && a.active !== false);
  }
}

document.addEventListener('click', async e => {
  const el = e.target.closest('[data-action^="bm-"]');
  if (!el) return;
  e.stopImmediatePropagation();
  const a = el.dataset.action, b = state.bm;
  try {
    if (a === 'bm-tool') { b.tool = el.dataset.tool || null; b.result = null; b.query = null; b.gstr = null; render(); if (b.tool) { await bmLoad(b.tool); render(); } return; }
    if (a === 'bm-run-saved') {
      const s = (b.saved || []).find(x => x.id === Number(el.dataset.id));
      if (!s) return;
      const p = new URLSearchParams({kind: s.kind});
      Object.entries(s.params || {}).forEach(([k, v]) => { if (v != null && v !== '') p.set(k, String(v)); });
      if (!p.has('entity_id')) p.set('entity_id', String(bmEntity()));
      b.query = p.toString(); b.result = await api('/api/books/reports/run?' + b.query); render(); return;
    }
    if (a === 'bm-remove-saved') {
      await api(`/api/books/reports/saved/${Number(el.dataset.id)}/remove`, {method: 'POST', body: JSON.stringify({})});
      b.saved = (await api('/api/books/reports/saved')).reports; render(); return;
    }
    if (a === 'bm-undo-period') {
      const reason = window.prompt('Why are you undoing this reconciliation? (at least 5 characters)');
      if (!reason) return;
      bmTicket(await api('/api/books/bank-periods/undo', {method: 'POST', body: JSON.stringify({period_rec_id: Number(el.dataset.id), reason: reason.trim()})}), 'Approve it to unlock the period.');
      return;
    }
  } catch (err) { notify(err.message, true); }
}, true);

document.addEventListener('change', async e => {
  try {
    if (e.target.id === 'bmBank') {
      state.bm.bankId = Number(e.target.value) || null;
      state.bm.dash = state.bm.bankId ? await api(`/api/books/bank-dashboard/${state.bm.bankId}`) : null; render(); return;
    }
    if (e.target.id === 'bmGstrFile') {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      if (file.size > 4000000) { notify('The file is larger than 4 MB.', true); return; }
      const text = await file.text();
      state.bm.gstr = await api('/api/books/reports/gstr2b-reconcile', {method: 'POST', body: JSON.stringify({entity_id: bmEntity(), file_text: text})}); render();
    }
  } catch (err) { notify(err.message, true); }
});

document.addEventListener('submit', async e => {
  const f = e.target.closest('#bmReportForm, #bmSaveForm, #bmPeriodForm, #bmTagForm, #bmAssetForm, #bmDepForm');
  if (!f) return;
  e.preventDefault();
  const b = state.bm, ent = bmEntity();
  try {
    if (f.id === 'bmReportForm') {
      const p = bmParams(f); b.query = p.toString(); b.result = await api('/api/books/reports/run?' + b.query); render(); return;
    }
    if (f.id === 'bmSaveForm') {
      const p = Object.fromEntries(new URLSearchParams(b.query)); const kind = p.kind; delete p.kind;
      if (p.entity_id) p.entity_id = Number(p.entity_id);
      if (p.compare) p.compare = Number(p.compare);
      await api('/api/books/reports/saved', {method: 'POST', body: JSON.stringify({name: f.name.value.trim(), kind, params: p})});
      b.saved = (await api('/api/books/reports/saved')).reports; notify('Report saved.'); render(); return;
    }
    if (f.id === 'bmPeriodForm') {
      const closing = bmPaise(f.closing.value);
      if (closing === null) { notify('Enter the closing balance like 12500.50', true); return; }
      bmTicket(await api('/api/books/bank-periods/reconcile', {method: 'POST', body: JSON.stringify({bank_id: Number(b.bankId), date_from: f.date_from.value, date_to: f.date_to.value, statement_closing_paise: closing})}), 'Approve it to lock the period.');
      return;
    }
    if (f.id === 'bmTagForm') {
      const options = f.options.value.split(',').map(x => x.trim()).filter(Boolean);
      bmTicket(await api('/api/books/tags', {method: 'POST', body: JSON.stringify({entity_id: ent, name: f.name.value.trim(), options})}), 'Approve it to add the tag.'); return;
    }
    if (f.id === 'bmDepForm') {
      bmTicket(await api('/api/books/fixed-assets/depreciate', {method: 'POST', body: JSON.stringify({entity_id: ent, year_month: f.ym.value})}), 'Approve it to post the depreciation.'); return;
    }
    if (f.id === 'bmAssetForm') {
      const cost = bmPaise(f.cost.value), salvage = bmPaise(f.salvage.value || '0');
      if (cost === null || salvage === null) { notify('Enter the cost and salvage value like 45000 or 45000.50', true); return; }
      const body = {entity_id: ent, name: f.name.value.trim(), purchase_date: f.purchase_date.value, cost_paise: cost, salvage_paise: salvage, method: f.method.value,
        asset_account_id: Number(f.asset_account_id.value), expense_account_id: Number(f.expense_account_id.value), accum_account_id: Number(f.accum_account_id.value)};
      if (f.method.value === 'slm') body.life_months = Number(f.life.value);
      else { const bp = bmPaise(f.rate.value); body.rate_bps = bp === null ? null : bp; }
      bmTicket(await api('/api/books/fixed-assets', {method: 'POST', body: JSON.stringify(body)}), 'Approve it to register the asset.');
    }
  } catch (err) { notify(err.message, true); }
});
