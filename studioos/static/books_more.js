'use strict';
/* StudioOS more Books tools (plan step 25): the new reports with save and PDF, bank period reconciliation, reporting tags,
   fixed assets and the GSTR-2B check. Shown under the Reports screen. Every change opens an approval ticket;
   nothing here writes a number by itself. Loaded after reports.js. */

state.bm = {found: null, impPrev: null, impCsv: null, inbox: null, cat: null, people: null, feed: null, setAside: null, pending: null, exp: null, expList: null, tool: null, kinds: null, result: null, saved: null, bankId: null, banks: null, dash: null, tags: null, assets: null, gstr: null};
const BM_KINDS = [
  ['day_book', 'Day book'], ['journal_report', 'Journal report'], ['general_ledger', 'Detailed general ledger'], ['account_type_summary', 'Account type summary'],
  ['business_ratios', 'Business performance ratios'], ['expenses_by_category', 'Expenses by category'], ['expenses_by_employee', 'Expenses by employee'],
  ['expenses_by_project', 'Expenses by project'], ['expenses_by_client', 'Expenses by client'], ['billable_expenses', 'Billable expenses'],
  ['expense_details', 'Expense details'], ['bank_status', 'Bank reconciliation status'], ['unmatched_by_age', 'Unmatched bank lines by age'],
  ['pnl_by_tag', 'Profit and loss by tag'], ['pnl', 'Profit and loss'], ['balance_sheet', 'Balance sheet'], ['trial_balance', 'Trial balance'],
  ['cash_flow', 'Cash flow'], ['moved_entries', 'Moved entries'], ['year_end_adjustments', 'Year-end adjustments'], ['budget_vs_actual', 'Budget vs actual'],
  ['ap_ageing', 'Payables ageing'], ['ar_ageing', 'Receivables ageing'], ['gstr1', 'GSTR-1 summary'], ['gstr3b', 'GSTR-3B summary'], ['tds_register', 'TDS register'],
];
const BM_PRESETS = [['this_year', 'This financial year'], ['last_year', 'Last financial year'], ['this_quarter', 'This quarter'], ['last_quarter', 'Last quarter'], ['this_month', 'This month'], ['last_month', 'Last month'], ['year_to_date', 'Year to date'], ['custom', 'Custom dates']];

const bmEsc = esc;
function bmEntity() { return Number(state.rp && state.rp.entityId) || 0; }
const bmRs = paiseText;
function bmLabel(k) { return String(k).replace(/_paise$/, '').replace(/_hundredths$/, ' (x100)').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase()); }
function bmCell(k, v) { return v == null ? '' : (/_paise$/.test(k) && Number.isInteger(v)) ? bmRs(v) : typeof v === 'object' ? '' : bmEsc(v); }

function bmTables(data) {
  const out = [];
  Object.entries(data || {}).forEach(([name, value]) => {
    if (name === 'report' || name === 'drill' || name === 'compare') return;
    if (name === 'compare_projects') { out.push(`<h3>Compared projects</h3>` + value.map(c => `<h4>${bmEsc(c.name)}</h4>${bmTables(c.data)}`).join('')); return; }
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

function bmFirstColumns(data) {
  for (const [name, value] of Object.entries(data || {})) {
    if (['report', 'drill', 'compare', 'compare_projects'].includes(name)) continue;
    if (Array.isArray(value) && value.length && typeof value[0] === 'object') return Object.keys(value[0]).filter(k => typeof value[0][k] !== 'object' || value[0][k] === null);
  }
  return [];
}
function bmColumnChooser() {
  const b = state.bm, have = bmFirstColumns(b.result);
  if (!have.length) return '';
  if (!b.cols || b.colsKind !== b.result.report.kind) { b.cols = have.map(k => ({key: k, on: true})); b.colsKind = b.result.report.kind; }
  const row = (c, i) => `<li><label><input type="checkbox" data-bm-col="${i}"${c.on ? ' checked' : ''}> ${bmEsc(bmLabel(c.key))}</label> ` +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-col-up" data-i="${i}" aria-label="Move ${bmEsc(bmLabel(c.key))} up">Up</button> ` +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-col-down" data-i="${i}" aria-label="Move ${bmEsc(bmLabel(c.key))} down">Down</button></li>`;
  return `<details class="section-gap"><summary>Choose and order columns</summary><ul class="cx-notes">${b.cols.map(row).join('')}</ul>` +
    '<button type="button" class="btn btn-secondary btn-sm" data-action="bm-col-apply">Apply columns</button></details>';
}

function bmReportsPanel() {
  const b = state.bm;
  const ran = new URLSearchParams(b.query || '');           // the form keeps showing what the report below was run with
  const kinds = BM_KINDS.map(([k, l]) => `<option value="${k}"${ran.get('kind') === k ? ' selected' : ''}>${bmEsc(l)}</option>`).join('');
  const presets = BM_PRESETS.map(([k, l]) => `<option value="${k}"${ran.get('preset') === k ? ' selected' : ''}>${bmEsc(l)}</option>`).join('');
  const saved = (b.saved || []).map(s => `<li><button type="button" class="cx-link" data-action="bm-run-saved" data-id="${Number(s.id)}">${bmEsc(s.name)}</button> <button type="button" class="btn btn-secondary btn-sm" data-action="bm-remove-saved" data-id="${Number(s.id)}">Remove</button></li>`).join('');
  const pdf = b.query ? `<a class="btn btn-secondary btn-sm" href="/api/books/reports/run.pdf?${bmEsc(b.query)}" target="_blank" rel="noopener">Download PDF</a>` : '';
  return bmPanel('More reports', 'Every report uses the same periods and can be saved or downloaded as a PDF. Figures come from approved, posted entries only.',
    `<form id="bmReportForm"><fieldset class="form-section"><legend>What to run</legend><div class="form-section-body"><label class="g-field"><span>Report</span><select name="kind" class="form-input">${kinds}</select></label>` +
    `<label class="g-field"><span>Period</span><select name="preset" class="form-input">${presets}</select></label>` +
    '<label class="g-field"><span>From (custom)</span><input type="date" name="date_from" class="form-input" value="' + bmEsc(ran.get('date_from') || '') + '"></label><label class="g-field"><span>To (custom)</span><input type="date" name="date_to" class="form-input" value="' + bmEsc(ran.get('date_to') || '') + '"></label>' +
    '</div></fieldset><fieldset class="form-section"><legend>Narrow it down</legend><p class="form-section-hint">Optional. Leave these as they are to cover everything.</p><div class="form-section-body"><label class="g-field"><span>Tag name (for “by tag”)</span><input name="tag" class="form-input" maxlength="60"></label>' +
    `<label class="g-field"><span>Compare projects (profit and loss, cash flow; pick 2 to 6)</span><select name="projects" class="form-input" multiple size="4">${((state.rp.opts && state.rp.opts.projects) || []).filter(p => Number(p.company_id) === bmEntity()).map(p => `<option value="${Number(p.id)}">${bmEsc(p.name)}</option>`).join('')}</select></label>` +
    `<label class="g-field"><span>Only this account (day book, journals, ledger, expenses)</span><select name="account" class="form-input"><option value="">All accounts</option>${(b.jaccounts || []).map(a => `<option value="${Number(a.id)}">${bmEsc(bmAccountLabel(a))}</option>`).join('')}</select></label>` +
    `<label class="g-field"><span>Only this supplier or client</span><select name="party" class="form-input"><option value="">Everyone</option>${(b.jparties || []).map(p => `<option value="${Number(p.id)}">${bmEsc(p.name)}</option>`).join('')}</select></label>` +
    '<label class="g-field"><span>Earlier periods to compare</span><input type="number" name="compare" class="form-input" min="0" max="5" value="0"></label></div></fieldset>' +
    `<div class="money-form-actions"><button type="submit" class="btn btn-primary">Run</button> ${pdf}</div></form>` +
    (b.result ? `<div class="section-gap" id="bmResult"><h3>${bmEsc(b.result.report.title)}</h3>${bmColumnChooser()}${bmTables(b.result)}</div>` +
      '<form id="bmSaveForm" class="section-gap"><div class="g-form"><label class="g-field"><span>Save this report as</span><input name="name" class="form-input" required minlength="2" maxlength="120"></label></div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Save</button></div></form>' : '') +
    (saved ? `<h3>Your saved reports</h3><ul class="cx-notes">${saved}</ul>` + bmScheduleForm() : ''));
}

function bmPeopleBoxes(name, checked) {
  return (state.bm.people || []).map(p => `<label class="g-check"><input type="checkbox" name="${name}" value="${Number(p.id)}"${(checked || []).includes(p.id) ? ' checked' : ''}> ${bmEsc(p.name)} (${bmEsc(p.role)})</label>`).join('');
}

function bmScheduleForm() {
  const opts = (state.bm.saved || []).map(s => `<option value="${Number(s.id)}">${bmEsc(s.name)}</option>`).join('');
  return '<form id="bmScheduleForm" class="section-gap"><h3>Send a saved report on a schedule</h3><p class="muted">The person gets a notice with a sign-in link. Figures are never sent by email or notice.</p>' +
    `<div class="g-form"><label class="g-field"><span>Report</span><select name="report" class="form-input">${opts}</select></label>` +
    '<label class="g-field"><span>How often</span><select name="cadence" class="form-input"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label></div>' +
    `<fieldset class="g-field"><legend>Send to</legend>${bmPeopleBoxes('person')}</fieldset><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Schedule</button></div></form>`;
}

function bmCatSection() {
  const id = state.bm.cat;
  if (!id) return '';
  const line = ((state.bm.feed || {}).uncategorised || []).find(l => l.id === id);
  if (!line) return '';
  const accts = bmAccountOptions(() => true);
  const kinds = [['expense', 'Expense'], ['charges', 'Bank charges'], ['interest', 'Interest'], ['drawing', 'Owner drawing'], ['contribution', 'Owner contribution'], ['refund', 'Refund'], ['loan', 'Loan'], ['transfer', 'Transfer']]
    .map(([k, l]) => `<option value="${k}">${l}</option>`).join('');
  return `<form id="bmCatForm" class="section-gap"><h3>Categorise: ${bmEsc(line.statement_reference)} (${bmEsc(bmRs(line.signed_amount_paise))})</h3><div class="g-form">` +
    `<label class="g-field"><span>Account</span><select name="account" class="form-input" required><option value="">Choose an account</option>${accts}</select></label>` +
    `<label class="g-field"><span>Record as</span><select name="record_as" class="form-input">${kinds}</select></label>` +
    '<label class="g-field"><span>Note</span><input name="note" class="form-input" maxlength="300"></label></div>' +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button> <button type="button" class="btn btn-secondary" data-action="bm-cat-cancel">Cancel</button></div></form>';
}

function bmFeedSection() {
  const feed = state.bm.feed;
  if (!feed) return '';
  const rows = (feed.uncategorised || []).slice(0, 100).map(l => `<tr><td><input type="checkbox" name="line" value="${Number(l.id)}" aria-label="Select this line"></td><td>${bmEsc(dayText(l.booking_date))}</td><td>${bmEsc(l.statement_reference)}</td><td class="b-num">${bmEsc(bmRs(l.signed_amount_paise))}</td>` +
    `<td><button type="button" class="btn btn-secondary btn-sm" data-action="bm-categorise" data-id="${Number(l.id)}">Categorise…</button></td></tr>`).join('');
  const back = ((state.bm.setAside || {}).lines || []).map(l => `<tr><td><input type="checkbox" name="back" value="${Number(l.exclusion_id)}" aria-label="Put this line back"></td><td>${bmEsc(dayText(l.booking_date))}</td><td>${bmEsc(l.statement_reference)}</td><td class="b-num">${bmEsc(bmRs(l.signed_amount_paise))}</td><td>${bmEsc(l.reason)}</td></tr>`).join('');
  return '<h3>Lines still to settle</h3><form id="bmLinesForm"><div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th scope="col">Date</th><th scope="col">Statement says</th><th scope="col">Amount</th><th></th></tr></thead>' +
    `<tbody>${rows || '<tr><td colspan="5">Every line is matched or set aside.</td></tr>'}</tbody></table></div>` +
    '<div class="money-form-actions"><button type="submit" class="btn btn-secondary">Set the ticked lines aside</button> <button type="button" class="btn btn-secondary" data-action="bm-approve-all">Send all suggested matches for approval</button></div></form>' +
    (back ? '<h3>Set aside</h3><form id="bmBackForm"><div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th scope="col">Date</th><th scope="col">Statement says</th><th scope="col">Amount</th><th scope="col">Why</th></tr></thead>' +
      `<tbody>${back}</tbody></table></div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Put the ticked lines back</button></div></form>` : '');
}

function bmDepositSection() {
  const r = (state.bm.pending || {}).receipts;
  if (!r) return '';
  return '<h3>Bank receipts together</h3>' + (r.length ? '<form id="bmDepositForm"><div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th scope="col">Date</th><th scope="col">Receipt</th><th scope="col">Amount</th></tr></thead><tbody>' +
    r.map(x => `<tr><td><input type="checkbox" name="receipt" value="${Number(x.journal_id)}" aria-label="Include this receipt"></td><td>${bmEsc(x.date || '')}</td><td>${bmEsc(String(x.source || '').replace(/_/g, ' ').toLowerCase())}</td><td class="b-num">${bmEsc(bmRs(x.amount_paise))}</td></tr>`).join('') +
    '</tbody></table></div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Bank the ticked receipts</button></div></form>' : '<p class="muted">No receipts are waiting in Undeposited Funds.</p>');
}

function bmAccessSection() {
  return '<h3>Who may see this bank</h3><form id="bmAccessForm"><p class="muted">Tick nobody to let every finance role see it. The owner always can.</p>' +
    `<fieldset class="g-field"><legend>People</legend>${bmPeopleBoxes('person')}</fieldset><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Send for approval</button></div></form>`;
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
      '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>' + bmFeedSection() + bmCatSection() + bmMatchSection() + bmDepositSection() + bmAccessSection() : ''));
}

// Several statement lines against several entries in one go: for example one deposit slip that covers three receipts.
function bmMatchTotals(lines, journals, extra) {
  const statement = lines.reduce((s, l) => s + l, 0), books = journals.reduce((s, j) => s + j, 0) + (extra || 0);
  return {statement, books, difference: statement - books};
}

function bmBookEntries() {
  const by = new Map();
  ((state.bm.book || {}).movements || []).filter(m => !m.bank_reconciled).forEach(m => {
    const row = by.get(m.journal_id) || {id: m.journal_id, date: m.date, what: [m.what, m.details].filter(Boolean).join(' · '), paise: 0};
    row.paise += m.side === 'debit' ? m.amount_paise : -m.amount_paise;
    by.set(m.journal_id, row);
  });
  return [...by.values()];
}

function bmMatchSection() {
  const b = state.bm;
  if (!b.feed || !b.book) return '';
  const lines = (b.feed.uncategorised || []).slice(0, 100), entries = bmBookEntries().slice(-200).reverse();
  const accts = (b.accounts || []).map(x => [x.id, bmAccountLabel(x)]);
  const table = (name, rows, label, none) => `<div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th scope="col">Date</th><th scope="col">${label}</th><th scope="col">Amount</th></tr></thead><tbody>${rows.map(r =>
    `<tr><td><input type="checkbox" name="${name}" value="${Number(r.id)}" data-paise="${Number(r.paise)}" aria-label="Match ${bmEsc(r.text)}"></td><td>${bmEsc(r.date || '')}</td><td>${bmEsc(r.text)}</td><td class="b-num">${bmEsc(bmRs(r.paise))}</td></tr>`).join('') || `<tr><td colspan="4">${none}</td></tr>`}</tbody></table></div>`;
  return '<h3>Match several at once</h3><p class="muted">Use this when one bank line covers several entries, or several lines cover one entry. Tick both sides until the difference is zero.</p><form id="bmMatchForm">' +
    table('match_line', lines.map(l => ({id: l.id, date: l.booking_date, text: l.statement_reference, paise: l.signed_amount_paise})), 'Statement says', 'Every line is matched or set aside.') +
    table('match_journal', entries.map(x => ({id: x.id, date: x.date, text: x.what, paise: x.paise})), 'Entry in the books', 'No entry is waiting to be matched.') +
    '<div class="g-form">' + fieldRow('match', 'adjust', {label: 'Bank charge or interest to add (₹, optional)', attrs: 'inputmode="decimal"'}) +
    fieldRow('match', 'adjust_side', {label: 'It is', kind: 'select', blank: false, options: [['debit', 'A charge the bank took'], ['credit', 'Interest or a refund the bank gave']]}) +
    fieldRow('match', 'adjust_account', {label: 'Account for it', kind: 'select', blank: 'Choose an account', options: accts}) +
    fieldRow('match', 'note', {label: 'Note', maxlength: 300}) + '</div>' +
    '<p id="bmMatchTotal" class="muted" role="status">Nothing ticked yet.</p><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send the match for approval</button></div></form>';
}

function bmMatchState(f) {
  const ticked = n => Array.from(f.querySelectorAll(`input[name=${n}]:checked`));
  const typed = String(f.adjust.value || '').trim(), adjust = typed ? bmPaise(typed) : 0;
  const lines = ticked('match_line'), journals = ticked('match_journal');
  const total = bmMatchTotals(lines.map(x => Number(x.dataset.paise)), journals.map(x => Number(x.dataset.paise)),
    adjust ? (f.adjust_side.value === 'debit' ? -adjust : adjust) : 0);
  return {adjust, total, lineIds: lines.map(x => Number(x.value)), journalIds: journals.map(x => Number(x.value))};
}

function bmTagsPanel() {
  const t = state.bm.tags || [];
  const rows = t.map(x => `<tr><td>${bmEsc(x.name)}</td><td>${bmEsc((x.options || []).join(', '))}</td></tr>`).join('');
  return bmPanel('Reporting tags', 'Up to 5 tags with up to 200 options each. A tag never changes the books; it gives reports another way to cut the figures.',
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Tag</th><th scope="col">Options</th></tr></thead><tbody>${rows || '<tr><td colspan="2">No tags yet.</td></tr>'}</tbody></table></div>` +
    '<form id="bmTagForm" class="section-gap"><div class="g-form"><label class="g-field"><span>Tag name</span><input name="name" class="form-input" required maxlength="60"></label>' +
    '<label class="g-field"><span>Options, separated by commas</span><input name="options" class="form-input" required></label></div><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>' + bmTagEntries(t));
}

// Marking posted entries with a tag. Tags never change an amount.
function bmTagEntries(tags) {
  if (!tags.length) return '';
  const book = state.bm.tagBook;
  const range = '<h3>Mark entries with a tag</h3><form id="bmTagFindForm"><div class="g-form">' + fieldRow('tag', 'date_from', {label: 'Entries from', kind: 'date', required: true, value: state.bm.tagRange?.from}) +
    fieldRow('tag', 'date_to', {label: 'To', kind: 'date', required: true, value: state.bm.tagRange?.to}) + '</div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Show entries</button></div></form>';
  if (!book) return range;
  const choices = tags.flatMap(t => (t.options || []).map((o, i) => [`${Number(t.id)}:${i}`, `${t.name}: ${o}`]).concat([[`${Number(t.id)}:-1`, `Take “${t.name}” off`]]));
  const rows = book.journals.map(j => {
    const names = [...new Set((j.lines || []).map(l => l.name))].join(', ');
    const paise = (j.lines || []).filter(l => l.side === 'debit').reduce((s, l) => s + l.amount_paise, 0);
    return `<tr><td><input type="checkbox" name="tag_journal" value="${Number(j.journal_id)}" aria-label="Tag entry ${Number(j.journal_id)}"></td><td>${bmEsc(j.date)}</td><td>${bmEsc(names)}</td><td class="b-num">${bmEsc(bmRs(paise))}</td></tr>`;
  }).join('');
  return range + (rows ? `<form id="bmTagEntriesForm" class="section-gap">${fieldRow('tag', 'choice', {label: 'Mark the ticked entries as', kind: 'select', required: true, blank: 'Choose a tag', options: choices})}` +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th scope="col">Date</th><th scope="col">Accounts</th><th scope="col">Amount</th></tr></thead><tbody>${rows}</tbody></table></div>` +
    (book.truncated ? '<p class="muted">Only the first entries are shown. Choose a shorter period to see the rest.</p>' : '') +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>' : '<p class="muted">No entries in that period.</p>');
}

// Tax clients held back from their payments, by client, to check against Form 26AS.
function bmTdsPanel() {
  const d = state.bm.tds, r = state.bm.tdsRange || {};
  const rows = ((d || {}).clients || []).map(c => `<tr><td>${bmEsc(c.client_name)}</td><td class="b-num">${Number(c.receipts)}</td><td class="b-num">${bmEsc(bmRs(c.tds_paise))}</td></tr>`).join('');
  return bmPanel('Tax deducted by clients', 'The tax (TDS) each client held back from their payments to you. Check it against Form 26AS before you file.',
    `<form id="bmTdsForm"><div class="g-form">${fieldRow('tds', 'date_from', {label: 'From', kind: 'date', value: r.from})}${fieldRow('tds', 'date_to', {label: 'To', kind: 'date', value: r.to})}</div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Show</button></div></form>` +
    (d ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Client</th><th scope="col">Receipts</th><th scope="col">Tax held back</th></tr></thead><tbody>${rows || '<tr><td colspan="3">No client held back tax in this period.</td></tr>'}</tbody><tfoot><tr><th scope="row">Total</th><td></td><td class="b-num">${bmEsc(bmRs(d.total_tds_paise))}</td></tr></tfoot></table></div>` : ''));
}

async function bmLoadTds() {
  const r = state.bm.tdsRange || {}, q = new URLSearchParams();
  if (r.from) q.set('date_from', r.from);
  if (r.to) q.set('date_to', r.to);
  state.bm.tds = await api(`/api/books/reports/tds-receivable?entity_id=${bmEntity()}&${q.toString()}`);
}

// Accounts for a list: by name, with a code only where it is a number people use, and the likely ones first.
function bmAccountOptions(keep, first = () => false) {
  const rows = (state.bm.accounts || []).filter(keep).sort((x, y) => Number(first(y)) - Number(first(x)) || String(x.name).localeCompare(String(y.name)));
  return rows.map(x => `<option value="${Number(x.id)}">${bmEsc(bmAccountLabel(x))}</option>`).join('');
}
function bmAccountLabel(x) {
  return accountLabel(x);
}
const BM_ASSET_METHODS = {slm: 'Same amount every month', wdv: 'Share of what is left'};

// Taking an asset off the list: sold, thrown away, or entered by mistake (then it can be registered again, correctly).
function bmAssetOutForm(list) {
  const x = list.find(row => Number(row.asset_id) === Number(state.bm.assetOut));
  if (!x) return '';
  const how = state.bm.assetHow || 'sold', f = state.bm.assetKept || {};
  const pick = (name, label, options, help) => bmField(label, `<select name="${name}" class="form-input" required><option value="">Choose an account</option>${options}</select>`, help);
  return `<form id="bmAssetOutForm" class="section-gap" data-id="${Number(x.asset_id)}"><h3>Sell or remove: ${bmEsc(x.name)}</h3><p class="muted">In the books now: ${bmEsc(bmRs(x.book_value_paise))}. It leaves the list once this is approved.</p><div class="g-form">` +
    bmField('What happened', `<select name="how" class="form-input">${[['sold', 'Sold'], ['scrapped', 'Thrown away or lost'], ['mistake', 'Entered by mistake']].map(([k, t]) => `<option value="${k}"${k === how ? ' selected' : ''}>${t}</option>`).join('')}</select>`) +
    bmField('Date', `<input type="date" name="date" class="form-input" required max="${localTodayIso()}" value="${bmEsc(f.date || localTodayIso())}">`) +
    (how === 'sold' ? bmField('Sold for (₹)', `<input name="amount" class="form-input" required inputmode="decimal" value="${bmEsc(f.amount || '')}">`) +
      pick('received', 'Money came into', bmAccountOptions(a => ['bank', 'cash'].includes(a.kind)), 'The bank or cash account that received it.') : '') +
    (how === 'mistake' ? '' : pick('result', 'Account for the profit or loss', bmAccountOptions(a => ['income', 'expense'].includes(a.kind), a => /sale of|profit|gain|loss/i.test(a.name)), 'The difference from its value in the books goes here.')) +
    bmField(how === 'mistake' ? 'What was wrong' : 'Note (optional)', `<input name="reason" class="form-input" maxlength="300"${how === 'mistake' ? ' required minlength="3"' : ''} value="${bmEsc(f.reason || '')}">`) + '</div>' +
    (how === 'mistake' ? '<p class="muted">Any depreciation already posted for it is taken back. Then register it again with the right details.</p>' : '') +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button><button type="button" class="btn btn-secondary" data-action="bm-asset-out" data-id="0">Cancel</button></div></form>';
}
function bmAssetsGone() {
  const past = state.bm.assets?.gone || [];
  return past.length ? `<details class="section-gap"><summary>Sold or removed (${past.length})</summary><div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Asset</th><th scope="col">What happened</th><th scope="col">Date</th><th scope="col">Cost</th><th scope="col">Sold for</th></tr></thead><tbody>` +
    past.map(x => `<tr><td>${bmEsc(x.name)}</td><td>${bmEsc(x.how)}</td><td>${bmEsc(dayText(x.date))}</td><td class="b-num">${bmEsc(bmRs(x.cost_paise))}</td><td class="b-num">${x.amount_paise ? bmEsc(bmRs(x.amount_paise)) : ''}</td></tr>`).join('') + '</tbody></table></div></details>' : '';
}
document.addEventListener('change', e => {
  const form = e.target.closest?.('#bmAssetOutForm');
  if (!form || e.target.name !== 'how') return;
  Object.assign(state.bm, {assetHow: e.target.value, assetKept: Object.fromEntries(new FormData(form))});
  render();
  document.querySelector('#bmAssetOutForm [name="how"]')?.focus();
});

function bmAssetsPanel() {
  const list = (state.bm.assets && state.bm.assets.assets) || [];
  const rows = list.map(x => `<tr><td>${bmEsc(x.name)}</td><td>${bmEsc(BM_ASSET_METHODS[x.method] || x.method)}</td><td class="b-num">${bmEsc(bmRs(x.cost_paise))}</td><td class="b-num">${bmEsc(bmRs(x.depreciation_paise))}</td>` +
    `<td class="b-num">${bmEsc(bmRs(x.book_value_paise))}</td><td>${x.next_charge_paise ? `${bmEsc(bmMonth(x.next_month))}: ${bmEsc(bmRs(x.next_charge_paise))}` : 'Nothing left to post'}</td><td><button type="button" class="btn btn-secondary btn-sm" data-action="bm-asset-out" data-id="${Number(x.asset_id)}" aria-label="Sell or remove ${bmEsc(x.name)}">Sell or remove</button></td></tr>`).join('');
  const losesValue = x => /deprec/i.test(x.name);
  const owned = x => x.account_type === 'fixed_asset', spent = x => ['expense', 'other_expense'].includes(x.account_type);
  const sel = (n, l, options, help) => bmField(l, `<select name="${n}" class="form-input" required><option value="">Choose an account</option>${options}</select>`, help);
  const all = state.bm.accounts || [], missing = [!all.some(x => spent(x) && losesValue(x)) && 'Depreciation, under expenses', !all.some(x => !spent(x) && losesValue(x)) && 'Accumulated Depreciation, under Fixed Assets'].filter(Boolean);
  const first = missing.length ? `<p class="notice">Add ${missing.length > 1 ? 'these accounts' : 'this account'} first, so depreciation is kept apart from your other spending: ${missing.map(m => `<strong>${m}</strong>`).join(' and ')}. ` +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-asset-accounts">Add ${missing.length > 1 ? 'both' : 'it'} for me</button> <button type="button" class="cx-link" data-view="chart">Open the chart of accounts</button></p>` : '';
  return bmPanel('Fixed assets', 'Things you own and use for years, such as a scooter or a laptop. Register each one, then post its depreciation every month.',
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Asset</th><th scope="col">How it loses value</th><th scope="col">Cost</th><th scope="col">Depreciation so far</th><th scope="col">Book value</th><th scope="col">Next to post</th><th scope="col"><span class="sr-only">Change</span></th></tr></thead><tbody>${rows || '<tr><td colspan="7">No assets yet.</td></tr>'}</tbody></table></div>` + bmAssetOutForm(list) + bmAssetsGone() +
    (list.length ? '<form id="bmDepForm" class="section-gap"><div class="g-form"><label class="g-field"><span>Post depreciation for month</span><input type="month" name="ym" class="form-input" required></label></div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Send for approval</button></div></form>' : '') +
    `<form id="bmAssetForm" class="section-gap"><h3>Register an asset</h3>${first}<fieldset class="form-section"><legend>Asset</legend><div class="form-section-body"><label class="g-field"><span>Name</span><input name="name" class="form-input" required maxlength="150"></label>` +
    '<label class="g-field"><span>Purchase date</span><input type="date" name="purchase_date" class="form-input" required></label>' +
    '<label class="g-field"><span>Cost (₹)</span><input name="cost" class="form-input" required inputmode="decimal"></label><label class="g-field"><span>Worth at the end of its life (₹)</span><input name="salvage" class="form-input" inputmode="decimal" value="0"></label>' +
    '</div></fieldset><fieldset class="form-section"><legend>Depreciation</legend><div class="form-section-body"><label class="g-field"><span>Method</span><select name="method" class="form-input"><option value="slm">Same amount every month (straight line)</option><option value="wdv">Share of what is left (written-down value)</option></select></label>' +
    '<label class="g-field" data-bm-method="slm"><span>Life in months</span><input type="number" name="life" class="form-input" min="1" max="600"></label>' +
    '<label class="g-field" data-bm-method="wdv" hidden><span>Yearly rate %</span><input name="rate" class="form-input" inputmode="decimal"></label>' +
    '</div></fieldset><fieldset class="form-section"><legend>Accounts in the books</legend><div class="form-section-body">' +
    sel('asset_account_id', 'Asset account', bmAccountOptions(x => owned(x) && !losesValue(x)), 'Where the asset itself is kept.') +
    sel('expense_account_id', 'Depreciation expense account', bmAccountOptions(spent, losesValue), 'Each month’s depreciation is added here.') +
    sel('accum_account_id', 'Accumulated depreciation account', bmAccountOptions(x => (owned(x) || x.account_type === 'other_liability') && (losesValue(x) || !missing.length || owned(x)), losesValue), 'The value lost so far is kept here.') + '</div></fieldset>' +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>');
}
// Only the box that fits the chosen method shows.
document.addEventListener('change', e => {
  const form = e.target.closest?.('#bmAssetForm');
  if (!form || e.target.name !== 'method') return;
  form.querySelectorAll('[data-bm-method]').forEach(el => { el.hidden = el.dataset.bmMethod !== e.target.value; });
});
// One labelled box of these forms: its name, the control and a line of help.
function bmField(label, control, help = '') { return `<label class="g-field"><span>${label}</span>${control}${help ? `<small class="muted">${help}</small>` : ''}</label>`; }
function bmMonth(ym) { return /^\d{4}-\d{2}$/.test(ym || '') ? homeDate(`${ym}-01`, {month: 'long', year: 'numeric'}) : String(ym || ''); }

function bmJournalPanel() {
  const j = state.bm.journals || [], t = state.bm.templates || [];
  const rows = j.filter(x => Number(x.entity_id) === bmEntity()).slice(0, 30).map(x => `<tr><td>${bmEsc(dayText(x.entry_date))}</td><td>${bmEsc(x.reference)}</td><td>${bmEsc(x.narration)}</td><td class="b-num">${bmEsc(bmRs(x.total_paise))}</td>` +
    `<td><button type="button" class="btn btn-secondary btn-sm" data-action="bm-jcopy" data-id="${Number(x.id)}">Copy</button> ` +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-jrev" data-id="${Number(x.id)}">Reverse on a date</button> ` +
    `<a class="btn btn-secondary btn-sm" href="/api/books/manual-journals/${Number(x.id)}/print.pdf" target="_blank" rel="noopener">Print</a></td></tr>`).join('');
  const trows = t.map(x => `<tr><td>${bmEsc(x.name)}</td><td>${bmEsc(x.narration)}</td><td>${(x.lines || []).length} lines</td><td>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-juse" data-id="${Number(x.id)}">Use</button> ` +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-jtdel" data-id="${Number(x.id)}">Remove</button></td></tr>`).join('');
  return bmPanel('Journal tools', 'Copy a journal, reuse a template, import many journals from a CSV, or plan a reversing journal for a later date. Every journal is still a change request that a person approves.',
    `<h3>Posted journals</h3><div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Date</th><th scope="col">Reference</th><th scope="col">Narration</th><th scope="col">Total</th><th scope="col">Actions</th></tr></thead><tbody>${rows || '<tr><td colspan="5">No journals yet.</td></tr>'}</tbody></table></div>` +
    `<h3 class="section-gap">Templates</h3><div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Name</th><th scope="col">Narration</th><th scope="col">Lines</th><th scope="col">Actions</th></tr></thead><tbody>${trows || '<tr><td colspan="4">No templates yet.</td></tr>'}</tbody></table></div>` +
    '<form id="bmJTemplateForm" class="section-gap"><h3>Save a template</h3><div class="g-form"><label class="g-field"><span>Name</span><input name="name" class="form-input" required maxlength="120"></label>' +
    '<label class="g-field"><span>Narration</span><input name="narration" class="form-input" maxlength="400"></label>' +
    '<label class="g-field"><span>Lines: one per row as account code, debit or credit, amount in ₹</span><textarea name="rows" class="form-input" rows="4" required></textarea></label></div>' +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Save template</button></div></form>' +
    '<form id="bmJImportForm" class="section-gap"><h3>Import journals from a CSV</h3><p>Columns: date, reference, narration, account, debit, credit. Rows with the same date and reference make one journal. Up to 50 journals.</p>' +
    '<label class="g-field"><span>CSV file</span><input type="file" id="bmJFile" class="form-input" accept=".csv,text/csv">' + fileChosenHtml('bmJFile') + '</label>' +
    (state.bm.jprev ? `<p>${state.bm.jprev.length} journal(s) ready.</p><div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div>` : '') + '</form>');
}

async function bmLoadBudgets() {
  const p = state.bm.budgetPick = state.bm.budgetPick || {year: studioFyStart(), project: ''};
  state.bm.budgets = await api(`/api/books/account-budgets/year?entity_id=${bmEntity()}&start_year=${Number(p.year)}${p.project ? `&project_id=${Number(p.project)}` : ''}`);
}

function bmBudgetPanel() {
  const accts = bmAccountOptions(x => ['income', 'expense'].includes(x.nature));   // only what came in or went out can be compared with a budget
  const yr = studioFyStart();   // the current financial year, not the calendar year (in Feb 2027 that is still 2026-27)
  const pick = state.bm.budgetPick || {year: yr, project: ''}, saved = state.bm.budgets;
  const yearOptions = (list, chosen) => list.map(y => `<option value="${y}"${y === Number(chosen) ? ' selected' : ''}>${y}-${String(y + 1).slice(2)}</option>`).join('');
  const projects = chosen => '<option value="">Whole company</option>' + ((state.rp.opts && state.rp.opts.projects) || []).filter(p => Number(p.company_id) === bmEntity()).map(p => `<option value="${Number(p.id)}"${String(p.id) === String(chosen) ? ' selected' : ''}>${bmEsc(p.name)}</option>`).join('');
  const monthly = b => { const paid = Object.values(b.months), even = paid.every(x => Math.abs(x - paid[0]) < 1200); return even ? `${bmRs(paid[0])} a month` : 'Different each month'; };
  const rows = saved ? saved.budgets.map(b => `<tr><td>${bmEsc(b.name)}</td><td>${bmEsc(monthly(b))}</td><td class="b-num">${bmEsc(bmRs(b.total_paise))}</td><td><button type="button" class="btn btn-secondary btn-sm" data-action="bm-budget-change" data-id="${Number(b.account_id)}" data-paise="${Number(b.total_paise)}" aria-label="Change the budget for ${bmEsc(b.name)}">Change</button></td></tr>`).join('') : '';
  return bmPanel('Yearly budgets', 'What you plan to spend or earn in a financial year (April to March), account by account. The Budget vs actual report compares it with the books.',
    `<h3>Budgets already set</h3><div class="g-form">` + bmField('Financial year', `<select data-bm-budget="year" class="form-input">${yearOptions([yr - 1, yr, yr + 1], pick.year)}</select>`) +
    bmField('For', `<select data-bm-budget="project" class="form-input">${projects(pick.project)}</select>`) + '</div>' +
    (saved ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Account</th><th scope="col">By month</th><th scope="col">For the year</th><th scope="col"><span class="sr-only">Change</span></th></tr></thead><tbody>${rows || '<tr><td colspan="4">No budgets are set for this year yet.</td></tr>'}</tbody>` +
      `${rows ? `<tfoot><tr><th scope="row" colspan="2">Total</th><td class="b-num"><strong>${bmEsc(bmRs(saved.total_paise))}</strong></td><td></td></tr></tfoot>` : ''}</table></div>` : '<div class="loading">Loading…</div>') +
    `<form id="bmBudgetYearForm" class="section-gap"><h3>Set a year</h3><div class="g-form"><label class="g-field"><span>Account</span><select name="account" class="form-input" required><option value="">Choose an account</option>${accts}</select></label>` +
    `<label class="g-field"><span>Financial year</span><select name="year" class="form-input">${yearOptions([yr - 1, yr, yr + 1], pick.year)}</select></label>` +
    `<label class="g-field"><span>For one project (optional)</span><select name="project" class="form-input">${projects(pick.project)}</select></label>` +
    '<label class="g-field"><span>Yearly amount (₹), split evenly over 12 months</span><input name="annual" class="form-input" required inputmode="decimal"></label></div>' +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>' +
    `<form id="bmBudgetCopyForm" class="section-gap"><h3>Copy a year to the next</h3><div class="g-form"><label class="g-field"><span>Copy from</span><select name="from" class="form-input">${yearOptions([yr - 1, yr, yr + 1], yr)}</select></label>` +
    `<label class="g-field"><span>Copy to</span><select name="to" class="form-input">${yearOptions([yr, yr + 1, yr + 2], yr + 1)}</select></label>` +
    `<label class="g-field"><span>For one project (optional)</span><select name="cproject" class="form-input">${projects('')}</select></label>` +
    '<label class="g-field"><span>Rise (%)</span><input name="rise" class="form-input" inputmode="decimal" value="0"></label></div>' +
    '<div class="money-form-actions"><button type="submit" class="btn btn-secondary">Send for approval</button></div></form>');
}
document.addEventListener('change', async e => {
  const part = e.target.dataset?.bmBudget;
  if (!part) return;
  state.bm.budgetPick = {...state.bm.budgetPick, [part]: e.target.value};
  try { await bmLoadBudgets(); render(); } catch (err) { notify(err.message, true); }
});

const BM_GSTR_SUMS = [['Before GST', m => m.taxable_paise], ['CGST', m => m.cgst_paise], ['SGST', m => m.sgst_paise], ['IGST', m => m.igst_paise]];
function bmGstrTable(title, rows, sums, day) {
  if (!rows?.length) return '';
  return `<h3>${title} (${rows.length})</h3><div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Supplier</th><th scope="col">Invoice</th>${day ? '<th scope="col">Date</th>' : ''}${sums.map(s => `<th scope="col" class="num">${s[0]}</th>`).join('')}</tr></thead><tbody>` +
    rows.slice(0, 500).map(m => `<tr><td>${bmEsc(m.supplier_name || 'Not in your contacts')}<div class="muted">${bmEsc(m.gstin)}</div></td><td>${bmEsc(m.invoice_number)}</td>` +
      `${day ? `<td>${bmEsc(typedDayIso(day(m)) ? dayText(typedDayIso(day(m))) : day(m) || '')}</td>` : ''}${sums.map(s => `<td class="num">${bmEsc(bmRs(s[1](m)))}</td>`).join('')}</tr>`).join('') + '</tbody></table></div>';
}

function bmGstrPanel() {
  const g = state.bm.gstr;
  const t = g && g.totals;
  const sum = t ? `<p>Matched <strong>${Number(t.matched)}</strong> · Different <strong>${Number(t.mismatch)}</strong> · Only in your books <strong>${Number(t.in_books_only)}</strong> · Only on GSTR-2B <strong>${Number(t.in_2b_only)}</strong>. Tax at risk: ${bmEsc(bmRs(t.tax_at_risk_paise))}. A difference of ₹1 or less in a tax head counts as matched.</p>` +
    bmGstrTable('Different amounts', g.mismatch, [['IGST in the file', m => m.gstr2b.igst_paise], ['IGST in your books', m => m.books.igst_paise], ['CGST in the file', m => m.gstr2b.cgst_paise],
      ['CGST in your books', m => m.books.cgst_paise], ['SGST in the file', m => m.gstr2b.sgst_paise], ['SGST in your books', m => m.books.sgst_paise]]) +
    bmGstrTable('Only in your books', g.in_books_only, BM_GSTR_SUMS, m => m.bill_date) + bmGstrTable('Only in the GSTR-2B file', g.in_2b_only, BM_GSTR_SUMS, m => m.invoice_date) : '';
  return bmPanel('Check supplier bills against GSTR-2B', 'Upload the GSTR-2B file from the GST portal (JSON), or a CSV with the columns gstin, invoice_number, invoice_date, taxable, cgst, sgst, igst (in rupees). Nothing is saved.',
    '<label class="g-field"><span>GSTR-2B file</span><input type="file" id="bmGstrFile" class="form-input" accept=".json,.csv,application/json,text/csv">' + fileChosenHtml('bmGstrFile') + '</label>' + sum);
}

function bmExpOptions(list, blank) { return `<option value="">${blank}</option>` + (list || []).map(x => `<option value="${Number(x.id)}">${bmEsc(x.name)}</option>`).join(''); }

function bmExpensePanel() {
  const e = state.bm.exp;
  if (!e) return bmPanel('Expense tools', 'Loading…', '<div class="loading">Loading…</div>');
  const shared = `<label class="g-field"><span>Paid through</span><select name="paid" class="form-input" required>${bmExpOptions(e.paid_through, 'Choose')}</select></label>` +
    `<label class="g-field"><span>Expense account</span><select name="account" class="form-input" required>${bmExpOptions(e.items, 'Choose')}</select></label>` +
    `<label class="g-field"><span>Supplier</span><select name="vendor" class="form-input" required>${bmExpOptions(e.parties, 'Choose')}</select></label>`;
  const projects = ((state.rp.opts || {}).projects || []).filter(p => !state.rp.entityId || Number(p.company_id) === Number(state.rp.entityId));
  const shareRows = [0, 1, 2, 3].map(i => `<div class="g-form"><label class="g-field"><span>Project ${i + 1}</span><select name="sp${i}" class="form-input">${bmExpOptions(projects, 'None')}</select></label><label class="g-field"><span>Share (₹)</span><input name="sa${i}" class="form-input" inputmode="decimal"></label></div>`).join('');
  const recent = (state.bm.expList || []).slice(0, 15).map(x => `<tr><td>${bmEsc(dayText(x.date))}</td><td>${bmEsc(x.vendor || '')}</td><td>${bmEsc(x.note || '')}</td><td class="b-num">${bmEsc(bmRs(x.amount_paise))}</td><td><button type="button" class="btn btn-secondary btn-sm" data-action="bm-copy-expense" data-id="${Number(x.id)}">Copy…</button></td></tr>`).join('');
  return bmPanel('Expense tools', 'Share one bill between projects, copy an earlier expense, or add several at once. Each becomes an ordinary expense on one change request.',
    `<form id="bmSplitForm"><h3>Share one bill between projects</h3><div class="g-form"><label class="g-field"><span>Date</span><input type="date" name="date" class="form-input" required></label>${shared}` +
    '<label class="g-field"><span>Bill total (₹)</span><input name="total" class="form-input" required inputmode="decimal"></label><label class="g-field"><span>Note</span><input name="note" class="form-input" maxlength="400"></label></div>' +
    `${shareRows}<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>` +
    `<form id="bmBulkForm" class="section-gap"><h3>Add several expenses</h3><div class="g-form">${shared}</div>` +
    '<label class="g-field"><span>One expense per line: date, amount in ₹, note</span><textarea name="rows" class="form-input" rows="6" required placeholder="02/01/2027, 1250, Courier"></textarea></label>' +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>' +
    '<form id="bmFindForm" class="section-gap"><h3>Find expenses</h3><div class="g-form">' +
    `<label class="g-field"><span>Entered by</span><select name="by" class="form-input"><option value="">Anyone</option>${(state.bm.people || []).map(p => `<option value="${Number(p.id)}">${bmEsc(p.name)}</option>`).join('')}</select></label>` +
    '<label class="g-field"><span>Billing</span><select name="billing" class="form-input"><option value="">Any</option><option value="unbilled">Billable, not yet invoiced</option><option value="invoiced">Invoiced to the client</option><option value="non_billable">Not billable</option></select></label>' +
    '<label class="g-field"><span>From</span><input type="date" name="from" class="form-input"></label><label class="g-field"><span>To</span><input type="date" name="to" class="form-input"></label>' +
    '<label class="g-field"><span>Words in the note</span><input name="q" class="form-input" maxlength="80"></label></div><div class="money-form-actions"><button type="submit" class="btn btn-secondary">Find</button></div>' +
    (state.bm.found ? bmTables({expenses: state.bm.found.map(x => ({date: x.date, supplier: x.vendor, note: x.note, entered_by: x.submitted_by, billing: x.billing || 'not billable', amount_paise: x.amount_paise}))}) : '') + '</form>' +
    `<form id="bmImportForm" class="section-gap"><h3>Import from a file</h3><p class="muted">A CSV with the columns date (like 02/01/2027, day first), amount (₹) and note. It uses the paying account, expense account and supplier chosen above, and takes up to 50 rows.</p>` +
    `<div class="g-form">${shared}<label class="g-field"><span>CSV file</span><input type="file" id="bmImportFile" class="form-input" accept=".csv,text/csv">${fileChosenHtml('bmImportFile')}</label></div>` +
    (state.bm.impPrev ? `<p>${Number(state.bm.impPrev.rows.length)} expenses, ${bmEsc(bmRs(state.bm.impPrev.total_paise))} in all.</p>${bmTables({rows: state.bm.impPrev.rows})}<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div>` : '') + '</form>' +
    ((state.bm.inbox || []).length ? '<h3>Receipts waiting in the inbox</h3><p class="muted">Expenses with no receipt, and inbox items that show the same amount. Open the inbox to attach one.</p>' + bmTables({matches: state.bm.inbox.map(m => ({date: m.date, amount_paise: m.amount_paise, note: m.note, may_be: m.candidates.map(c => c.filename + ' (' + c.source + ')').join('; ')}))}) : '') +
    `<h3>Copy an earlier expense</h3><div class="w-table-wrap"><table class="w-table"><thead><tr><th scope="col">Date</th><th scope="col">Supplier</th><th scope="col">Note</th><th scope="col">Amount</th><th></th></tr></thead><tbody>${recent || '<tr><td colspan="5">No expenses yet.</td></tr>'}</tbody></table></div>`);
}

/* The item and material list: add, change (name and unit, as on the bill form) and retire. Each is a change request. */
function bmItemsPanel() {
  const list = state.bm.itemList;
  if (!list) return bmPanel('Item list', '', '<div class="loading">Loading…</div>');
  const units = list.units || [];
  const rows = (list.items || []).map(it => `<form class="g-form section-gap" data-bm-item-edit="${Number(it.id)}">` +
    bkItemFieldsHtml(units, it) +
    `<div class="money-form-actions"><button type="submit" class="btn btn-secondary btn-sm">Send change for approval</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-item-retire" data-id="${Number(it.id)}" data-name="${bmEsc(it.name)}">Retire</button></div></form>`).join('');
  return bmPanel('Item list', 'One name and one unit per item, so every supplier bill names it the same way. A change keeps the same item (spelling, spaces or unit); a retired item stays on past bills.',
    (rows || '<p class="muted">No items yet.</p>') +
    `<form id="bmItemAddForm" class="section-gap"><h3>Add an item</h3><div class="g-form">${bkItemFieldsHtml(units)}</div>` +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary">Send for approval</button></div></form>');
}

async function bmItemDraft(kind, data, text) {
  bmTicket(await api('/api/finance-ledger/proposals', {method: 'POST', body: JSON.stringify({kind, data, evidence: 'Item list in Reports'})}), text);
  state.bm.itemList = await api('/api/books/items');
  render();
}

document.addEventListener('submit', async e => {
  const f = e.target.closest?.('#bmItemAddForm, [data-bm-item-edit]');
  if (!f) return;
  e.preventDefault();
  try {
    const name = String(f.elements.name.value || '').trim(), unit = f.elements.unit.value;
    if (name.length < 2) throw new Error('Give the item a name, like 18mm BWP plywood.');
    if (f.id === 'bmItemAddForm') { await bmItemDraft('finance_item', {name, unit}, 'Approve it to add the item.'); return; }
    const id = Number(f.dataset.bmItemEdit);
    const was = (state.bm.itemList?.items || []).find(it => it.id === id) || {};
    if (name === was.name && unit === was.unit) throw new Error('Nothing is changed yet. Change the name or the unit first.');
    await bmItemDraft('finance_item', {item_id: id, name, unit}, 'Approve it to change the item.');
  } catch (err) { notify(err.message, true); }
});

function bmToolbar() {
  const b = (k, l) => `<button type="button" class="btn btn-secondary btn-sm" data-action="bm-tool" data-tool="${k}" aria-pressed="${state.bm.tool === k}">${bmEsc(l)}</button>`;
  return '<h2 class="w-sub section-gap">Other reports</h2><div class="money-filter-row" role="group" aria-label="Other reports"><div class="money-toolbar-group">' +
    b('reports', 'More reports') + '<button type="button" class="btn btn-secondary btn-sm" data-action="bm-report" data-kind="expenses_by_category">Expenses by category</button>' + '<button type="button" class="btn btn-secondary btn-sm" data-action="bm-report" data-kind="expenses_by_project">Expenses by project</button>' +
    '</div></div><h2 class="w-sub">Books tools</h2><div class="money-filter-row" role="group" aria-label="More Books tools"><div class="money-toolbar-group">' + b('bank', 'Bank reconciliation') + b('tags', 'Reporting tags') + b('assets', 'Fixed assets') + b('expenses', 'Expense tools') + b('journals', 'Journal tools') + b('budgets', 'Yearly budgets') + b('gstr', 'GSTR-2B check') + b('tds', 'Tax deducted by clients') + b('items', 'Item list') + '</div></div>';
}

function bmToolPanel() {
  if (state.bm.stale && typeof bmLoad === 'function') {      // something was approved since this list was read: read it again
    state.bm.stale = false;
    Promise.resolve().then(() => bmLoad(state.bm.tool)).then(render).catch(() => {});
  }
  switch (state.bm.tool) {
    case 'reports': return bmReportsPanel();
    case 'bank': return bmBankPanel();
    case 'tags': return bmTagsPanel();
    case 'assets': return bmAssetsPanel();
    case 'journals': return bmJournalPanel();
    case 'budgets': return bmBudgetPanel();
    case 'gstr': return bmGstrPanel();
    case 'tds': return bmTdsPanel();
    case 'expenses': return bmExpensePanel();
    case 'items': return bmItemsPanel();
    default: return '';
  }
}

const _bmReportsView = rpReportsView;
rpReportsView = function () {
  const html = _bmReportsView();
  if (!state.rp.opts || !state.rp.entityId) return html;
  if (state.bm.page && BM_PAGES[state.bm.page]) return bmToolPage();
  return html + bmToolbar() + bmToolPanel();
};
// The tools the Money menu opens on their own page. The same panels stay under Reports, where they always were.
const BM_PAGES = {items: ['Item list', 'One name and one unit for each material you buy.'], assets: ['Fixed assets', 'What the firm owns, and its value going down each month.'],
  budgets: ['Yearly budgets', 'A budget for the year on one account.'], bank: ['Bank reconciliation', 'Check that the bank and the books agree.'],
  gstr: ['GSTR-2B check', 'Compare your supplier bills with the GST portal’s file.']};
function bmToolPage() {
  const [title, sub] = BM_PAGES[state.bm.page], companies = state.rp.opts.companies;
  return head(title, sub) + (companies.length > 1 ? '<section class="panel section-gap"><div class="panel-body"><div class="g-form"><label class="field"><span>Company</span><select id="rpCompany" class="form-input">' +
    companies.map(c => `<option value="${Number(c.id)}"${c.id === state.rp.entityId ? ' selected' : ''}>${bmEsc(c.name)}</option>`).join('') + '</select></label></div></div></section>' : '') + bmToolPanel();
}
async function openBooksTool(tool) {
  if (!BM_PAGES[tool]) return;
  Object.assign(state.bm, {tool, page: tool, result: null, query: null, gstr: null});
  if (state.view === 'reports') { render(); if (typeof flowNote === 'function' && history.state?.pid !== tool) flowNote(); } else switchView('reports');
  try {
    await rpInit();
    for (let i = 0; !state.rp.opts && state.rp.loading && i < 100; i += 1) await new Promise(done => setTimeout(done, 100));   // the page is loading them already
    if (!state.rp.opts) return;
    await bmLoad(tool);
    if (state.view === 'reports' && state.bm.page === tool) render();
  } catch (err) { notify(err.message, true); }
}
document.addEventListener('click', e => {
  if (e.target.closest?.('[data-view="reports"]') && state.bm.page) Object.assign(state.bm, {page: null, tool: null});
}, true);
if (typeof RP_VIEWS !== 'undefined' && RP_VIEWS.reports) RP_VIEWS.reports[1] = rpReportsView;

function bmTicket(r, text) {
  notify(`Ticket #${r.ticket_id} opened. ${text}`);
  if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(r.ticket_id, 'Books change ready for approval');
}
/* One typed line of "Add several expenses": date, amount, note. An amount may carry its own commas (1,250 or 1,25,000.50):
   those have no space after them and end in three digits, so they are never read as the start of the note. */
function bmExpenseLine(line) {
  const m = /^\s*([^,]{6,20}?)\s*,\s*(₹?\s*(?:\d{1,3}(?:,\d{2,3})*,\d{3}|\d+)(?:\.\d{1,2})?)\s*(?:,\s*(.*))?$/.exec(line);
  const paise = m ? bmPaise(m[2].replace(/\s/g, '')) : null;
  const date = m ? typedDayIso(m[1]) : '';
  return paise && date ? {date, amount_paise: paise, note: (m[3] || '').trim()} : null;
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
  const picked = Array.from(f.projects.selectedOptions).map(o => o.value);
  if (picked.length) p.set('compare_projects', picked.join(','));
  if (f.account.value) p.set('account_id', f.account.value);
  if (f.party.value) p.set('party_id', f.party.value);
  if (state.bm.cols && state.bm.cols.some(c => c.on) && state.bm.cols.length && f.kind.value === state.bm.colsKind) p.set('columns', state.bm.cols.filter(c => c.on).map(c => c.key).join(','));
  return p;
}

async function bmLoad(tool) {
  const b = state.bm, ent = bmEntity();
  if (tool === 'reports' || tool === 'bank') { try { b.people = (await api('/api/books/finance-people')).people; } catch (e) { b.people = []; } }
  if (tool === 'expenses') {
    const f = await api(`/api/finance-ledger/entry-form/${ent}`);
    b.exp = (f.recipes || []).find(r => r.key === 'expense') || {};
    b.expList = (await api(`/api/books/expenses?entity_id=${ent}`)).expenses;
    b.found = null; b.impPrev = null; b.impCsv = null;
    b.inbox = (await api(`/api/books/expenses/inbox-matches?entity_id=${ent}`)).matches;
  }
  if (tool === 'reports') { try { const o = await api('/api/books/journal-options'); b.jaccounts = o.accounts.filter(a => Number(a.entity_id) === ent); b.jparties = o.parties; } catch (e) { b.jaccounts = []; b.jparties = []; } }
  if (tool === 'reports') { try { b.saved = (await api('/api/books/reports/saved')).reports; } catch (e) { b.saved = []; } }
  if (tool === 'bank') {
    b.banks = await api(`/api/finance-ledger/banks/${ent}`); b.dash = null; b.feed = null; b.book = null; b.cat = null;
    b.accounts = ((await api(`/api/finance-ledger/chart/${ent}`)).accounts || []).filter(a => !a.is_group && a.active !== false);
  }
  if (tool === 'budgets') {
    b.accounts = ((await api(`/api/finance-ledger/chart/${ent}`)).accounts || []).filter(a => !a.is_group && a.active !== false);
    await bmLoadBudgets();
  }
  if (tool === 'journals') {
    b.journals = (await api('/api/books/journals-and-transfers')).manual_journals;
    b.templates = (await api(`/api/books/journal-templates?entity_id=${ent}`)).templates;
    b.accounts = ((await api(`/api/finance-ledger/chart/${ent}`)).accounts || []).filter(a => !a.is_group && a.active !== false);
    b.jprev = null; b.jcsv = null;
  }
  if (tool === 'tds') { b.tds = null; await bmLoadTds(); }
  if (tool === 'tags') b.tagBook = null;
  if (tool === 'tags') b.tags = (await api(`/api/books/tags?entity_id=${ent}`)).tags;
  if (tool === 'items') b.itemList = await api('/api/books/items');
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
    if (a === 'bm-tool') { b.tool = el.dataset.tool || null; if (state.view === 'expenses') state.ml.tools = Boolean(b.tool); b.result = null; b.query = null; b.gstr = null; render(); if (b.tool) { await bmLoad(b.tool); render(); } return; }
    if (a === 'bm-report') {
      const p = new URLSearchParams({kind: el.dataset.kind, entity_id: String(bmEntity())});
      if (state.rp.dateFrom || state.rp.dateTo) { p.set('preset', 'custom'); if (state.rp.dateFrom) p.set('date_from', state.rp.dateFrom); if (state.rp.dateTo) p.set('date_to', state.rp.dateTo); }
      Object.assign(b, {tool: 'reports', result: null, gstr: null, query: p.toString()});
      render(); await bmLoad('reports');
      b.result = await api('/api/books/reports/run?' + b.query); render();
      document.getElementById('bmResult')?.scrollIntoView({block: 'start'}); return;
    }
    if (a === 'bm-run-saved') {
      const s = (b.saved || []).find(x => x.id === Number(el.dataset.id));
      if (!s) return;
      const p = new URLSearchParams({kind: s.kind});
      Object.entries(s.params || {}).forEach(([k, v]) => { if (v != null && v !== '') p.set(k, String(v)); });
      if (!p.has('entity_id')) p.set('entity_id', String(bmEntity()));
      b.query = p.toString(); b.result = await api('/api/books/reports/run?' + b.query); render(); return;
    }
    if (a === 'bm-asset-out') {
      Object.assign(b, {assetOut: Number(el.dataset.id) || null, assetHow: 'sold', assetKept: null});
      render();
      document.getElementById('bmAssetOutForm')?.scrollIntoView({block: 'nearest'});
      return;
    }
    if (a === 'bm-budget-change') {
      const form = document.getElementById('bmBudgetYearForm'), pick = b.budgetPick || {};
      form.account.value = el.dataset.id;
      if (pick.year) form.year.value = pick.year;
      form.project.value = pick.project || '';
      form.annual.value = (Number(el.dataset.paise) / 100).toFixed(2);
      form.scrollIntoView({block: 'center'});
      form.annual.focus(); form.annual.select();
      return;
    }
    if (a === 'bm-remove-saved') {
      await api(`/api/books/reports/saved/${Number(el.dataset.id)}/remove`, {method: 'POST', body: JSON.stringify({})});
      b.saved = (await api('/api/books/reports/saved')).reports; render(); return;
    }
    const jday = q => askDate(q);
    const jkey = () => 'j-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8);
    if (a === 'bm-jcopy') {
      const day = await jday('Date for the new journal'); if (!day) return;
      bmTicket(await api(`/api/books/manual-journals/${Number(el.dataset.id)}/copy`, {method: 'POST', body: JSON.stringify({entry_date: day, reference: '', request_key: jkey()})}), 'Approve it to post the copy.'); return;
    }
    if (a === 'bm-jrev') {
      const day = await jday('Date to reverse it on (after the journal)'); if (!day) return;
      await api(`/api/books/manual-journals/${Number(el.dataset.id)}/reverse-on`, {method: 'POST', body: JSON.stringify({reverse_on: day})});
      notify('Planned. On that day a reversing journal is drafted for approval.'); return;
    }
    if (a === 'bm-juse') {
      const day = await jday('Date for the journal'); if (!day) return;
      bmTicket(await api(`/api/books/journal-templates/${Number(el.dataset.id)}/use`, {method: 'POST', body: JSON.stringify({entry_date: day, reference: '', request_key: jkey()})}), 'Approve it to post the journal.'); return;
    }
    if (a === 'bm-jtdel') {
      await api(`/api/books/journal-templates/${Number(el.dataset.id)}/remove`, {method: 'POST', body: JSON.stringify({})});
      b.templates = (await api(`/api/books/journal-templates?entity_id=${bmEntity()}`)).templates; render(); return;
    }
    if (a === 'bm-col-up' || a === 'bm-col-down') {
      const i = Number(el.dataset.i), j = a === 'bm-col-up' ? i - 1 : i + 1;
      if (b.cols && j >= 0 && j < b.cols.length) { [b.cols[i], b.cols[j]] = [b.cols[j], b.cols[i]]; render(); }
      return;
    }
    if (a === 'bm-col-apply') {
      const p = new URLSearchParams(b.query || '');
      p.set('columns', b.cols.filter(c => c.on).map(c => c.key).join(','));
      if (!p.get('columns')) { notify('Keep at least one column.', true); return; }
      b.query = p.toString(); b.result = await api('/api/books/reports/run?' + b.query); render(); return;
    }
    if (a === 'bm-item-retire') {
      if (typeof askConfirm === 'function' && !(await askConfirm(`Retire ${el.dataset.name || 'this item'} from the item list? Past bills keep it.`, 'Draft retiring'))) return;
      await bmItemDraft('finance_item_retire', {item_id: Number(el.dataset.id)}, 'Approve it to retire the item.'); return;
    }
    if (a === 'bm-cat-cancel') { b.cat = null; render(); return; }
    if (a === 'bm-approve-all') {
      bmTicket(await api(`/api/books/bank-feed/${Number(b.bankId)}/approve-suggested`, {method: 'POST', body: JSON.stringify({})}), 'Approve it to match the suggested lines.'); return;
    }
    if (a === 'bm-asset-accounts') {
      const all = b.accounts || [], lost = x => /deprec/i.test(x.name), spent = x => ['expense', 'other_expense'].includes(x.account_type);
      const wanted = [!all.some(x => spent(x) && lost(x)) && ['Depreciation', 'expense'], !all.some(x => !spent(x) && lost(x)) && ['Accumulated Depreciation', 'fixed_asset']].filter(Boolean);
      const sent = [];
      for (const [name, account_type] of wanted) sent.push(await api('/api/books/accounts', {method: 'POST', body: JSON.stringify({entity_id: bmEntity(), name, account_type, request_key: `asset-accounts:${bmEntity()}:${name}`})}));
      if (sent.length) { await refresh(); notify(sent.length === 1 ? 'The account is in your Inbox. Approve it, then register the asset.' : 'Both accounts are in your Inbox. Approve them, then register the asset.'); }
      return;
    }
    if (a === 'bm-categorise') {
      b.cat = Number(el.dataset.id); render(); document.getElementById('bmCatForm')?.scrollIntoView({block: 'center'}); return;
    }
    if (a === 'bm-copy-expense') {
      const day = await askDate('Date for the new expense');
      if (!day) return;
      bmTicket(await api(`/api/books/expenses/${Number(el.dataset.id)}/clone`, {method: 'POST', body: JSON.stringify({date: day.trim(), request_key: 'copy-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8)})}), 'Approve it to record the copy.'); return;
    }
    if (a === 'bm-undo-period') {
      const reason = await askReason('Why are you undoing this reconciliation?');
      if (!reason) return;
      bmTicket(await api('/api/books/bank-periods/undo', {method: 'POST', body: JSON.stringify({period_rec_id: Number(el.dataset.id), reason: reason.trim()})}), 'Approve it to unlock the period.');
      return;
    }
  } catch (err) { notify(err.message, true); }
}, true);

document.addEventListener('change', async e => {
  try {
    if (e.target.dataset && e.target.dataset.bmCol !== undefined && state.bm.cols) { state.bm.cols[Number(e.target.dataset.bmCol)].on = e.target.checked; return; }
    if (e.target.id === 'bmBank') {
      state.bm.bankId = Number(e.target.value) || null;
      const id = state.bm.bankId;
      state.bm.dash = id ? await api(`/api/books/bank-dashboard/${id}`) : null;
      state.bm.feed = id ? await api(`/api/books/bank-feed/${id}`) : null;
      state.bm.book = id ? await api(`/api/finance-ledger/bank-book/${id}`) : null;
      state.bm.setAside = id ? await api(`/api/books/bank-lines/set-aside?bank_id=${id}`) : null;
      state.bm.pending = id ? await api(`/api/books/deposits/pending?bank_id=${id}`) : null;
      render(); return;
    }
    if (e.target.id === 'bmImportFile') {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      if (file.size > 1000000) { notify('The file is larger than 1 MB.', true); return; }
      const text = await file.text(), form = document.getElementById('bmImportForm');
      const c = {paid_through_id: Number(form.paid.value), expense_account_id: Number(form.account.value), vendor_id: Number(form.vendor.value)};
      if (!c.paid_through_id || !c.expense_account_id || !c.vendor_id) { notify('Choose the paying account, expense account and supplier first.', true); e.target.value = ''; return; }
      state.bm.impPrev = await api('/api/books/expenses/import', {method: 'POST', body: JSON.stringify({entity_id: bmEntity(), ...c, csv_text: text, preview: true, batch_key: 'preview-' + Date.now()})});
      state.bm.impCsv = text; render(); return;
    }
    if (e.target.id === 'bmJFile') {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      if (file.size > 1000000) { notify('The file is larger than 1 MB.', true); return; }
      const text = await file.text();
      state.bm.jprev = (await api('/api/books/manual-journals/import', {method: 'POST', body: JSON.stringify({entity_id: bmEntity(), csv_text: text, preview: true})})).journals;
      state.bm.jcsv = text; render(); return;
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
  const f = e.target.closest('#bmMatchForm, #bmTagFindForm, #bmTagEntriesForm, #bmTdsForm, #bmReportForm, #bmSaveForm, #bmPeriodForm, #bmTagForm, #bmAssetForm, #bmAssetOutForm, #bmDepForm, #bmLinesForm, #bmBackForm, #bmDepositForm, #bmAccessForm, #bmScheduleForm, #bmCatForm, #bmSplitForm, #bmBulkForm, #bmFindForm, #bmImportForm, #bmJTemplateForm, #bmJImportForm, #bmBudgetYearForm, #bmBudgetCopyForm');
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
    const ticked = n => Array.from(f.querySelectorAll(`input[name=${n}]:checked`)).map(x => Number(x.value));
    const key = p => p + '-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8);
    if (f.id === 'bmMatchForm') {
      const m = bmMatchState(f);
      if (!m.lineIds.length) { notify('Tick at least one bank line.', true); return; }
      if (m.adjust === null || m.adjust < 0) { notify('Enter the charge or interest like 118 or 118.50', true); return; }
      if (m.adjust && !f.adjust_account.value) { notify('Choose the account for the charge or interest.', true); return; }
      if (!m.journalIds.length && !m.adjust) { notify('Tick at least one entry in the books.', true); return; }
      if (m.total.difference) { notify(`The two sides differ by ${bmRs(Math.abs(m.total.difference))}. Tick entries until they agree.`, true); return; }
      const adjustments = m.adjust ? [{account_id: Number(f.adjust_account.value), side: f.adjust_side.value, amount_paise: m.adjust}] : [];
      bmTicket(await api('/api/books/bank-matches', {method: 'POST', body: JSON.stringify({bank_id: Number(b.bankId), statement_line_ids: m.lineIds, journal_ids: m.journalIds, adjustments, note: f.note.value.trim(), request_key: key('match')})}), 'Approve it to match them.'); return;
    }
    if (f.id === 'bmTagFindForm') {
      b.tagRange = {from: f.date_from.value, to: f.date_to.value};
      const q = new URLSearchParams({kind: 'day_book', entity_id: String(ent), preset: 'custom', date_from: b.tagRange.from, date_to: b.tagRange.to});
      b.tagBook = await api('/api/books/reports/run?' + q.toString()); render(); return;
    }
    if (f.id === 'bmTagEntriesForm') {
      const ids = ticked('tag_journal');
      if (!ids.length) { notify('Tick at least one entry.', true); return; }
      if (ids.length > 200) { notify('Tick at most 200 entries at a time.', true); return; }
      const [tagId, at] = f.choice.value.split(':').map(Number), tag = (b.tags || []).find(t => Number(t.id) === tagId);
      if (!tag) { notify('Choose a tag.', true); return; }
      bmTicket(await api('/api/books/tags/assign', {method: 'POST', body: JSON.stringify({entity_id: ent, tag_id: tagId, option: at < 0 ? null : tag.options[at], journal_ids: ids, request_key: key('tag')})}), 'Approve it to mark the entries.'); return;
    }
    if (f.id === 'bmTdsForm') {
      b.tdsRange = {from: f.date_from.value, to: f.date_to.value};
      await bmLoadTds(); render(); return;
    }
    if (f.id === 'bmLinesForm') {
      const ids = ticked('line');
      if (!ids.length) { notify('Tick at least one line.', true); return; }
      const reason = await askReason('Why are these lines set aside?');
      if (!reason) return;
      bmTicket(await api('/api/books/bank-lines/exclude', {method: 'POST', body: JSON.stringify({bank_id: Number(b.bankId), statement_line_ids: ids, reason: reason.trim()})}), 'Approve it to set the lines aside.'); return;
    }
    if (f.id === 'bmBackForm') {
      const ids = ticked('back');
      if (!ids.length) { notify('Tick at least one line.', true); return; }
      const reason = await askReason('Why are these lines being put back?');
      if (!reason) return;
      bmTicket(await api('/api/books/bank-lines/restore', {method: 'POST', body: JSON.stringify({exclusion_ids: ids, reason: reason.trim()})}), 'Approve it to put the lines back.'); return;
    }
    if (f.id === 'bmCatForm') {
      bmTicket(await api('/api/books/bank-lines/categorise', {method: 'POST', body: JSON.stringify({bank_id: Number(b.bankId), statement_line_id: Number(b.cat), account_id: Number(f.account.value), record_as: f.record_as.value, note: f.note.value.trim()})}), 'Approve it to match the line.');
      b.cat = null; return;
    }
    if (f.id === 'bmDepositForm') {
      const ids = ticked('receipt');
      if (!ids.length) { notify('Tick at least one receipt.', true); return; }
      bmTicket(await api('/api/books/deposits', {method: 'POST', body: JSON.stringify({bank_id: Number(b.bankId), receipt_journal_ids: ids})}), 'Approve it to bank the receipts.'); return;
    }
    if (f.id === 'bmAccessForm') {
      bmTicket(await api('/api/books/bank-access', {method: 'POST', body: JSON.stringify({bank_id: Number(b.bankId), user_ids: ticked('person')})}), 'Approve it to change who sees this bank.'); return;
    }
    if (f.id === 'bmScheduleForm') {
      const ids = ticked('person');
      if (!ids.length || !f.report.value) { notify('Choose a saved report and at least one person.', true); return; }
      await api('/api/books/reports/schedules', {method: 'POST', body: JSON.stringify({saved_report_id: Number(f.report.value), cadence: f.cadence.value, recipient_ids: ids})});
      notify('Scheduled. They will get a notice with a sign-in link.'); return;
    }
    const expCommon = () => ({date: f.date ? f.date.value : undefined, paid_through_id: Number(f.paid.value), expense_account_id: Number(f.account.value), vendor_id: Number(f.vendor.value)});
    if (f.id === 'bmFindForm') {
      const p = new URLSearchParams({entity_id: String(ent)});
      if (f.by.value) p.set('submitted_by', f.by.value);
      if (f.billing.value) p.set('billing', f.billing.value);
      if (f.from.value) p.set('date_from', f.from.value);
      if (f.to.value) p.set('date_to', f.to.value);
      if (f.q.value.trim()) p.set('q', f.q.value.trim());
      b.found = (await api('/api/books/expenses?' + p.toString())).expenses; render(); return;
    }
    if (f.id === 'bmImportForm') {
      if (!b.impCsv) { notify('Choose a CSV file first.', true); return; }
      const c = expCommon();
      bmTicket(await api('/api/books/expenses/import', {method: 'POST', body: JSON.stringify({entity_id: ent, paid_through_id: c.paid_through_id, expense_account_id: c.expense_account_id, vendor_id: c.vendor_id, csv_text: b.impCsv, batch_key: key('import')})}), 'Approve it to record the expenses.');
      b.impPrev = null; b.impCsv = null; return;
    }
    if (f.id === 'bmSplitForm') {
      const total = bmPaise(f.total.value), shares = [];
      for (let i = 0; i < 4; i++) {
        const pid = Number(f.elements['sp' + i].value), amt = bmPaise(f.elements['sa' + i].value);
        if (pid && amt) shares.push({project_id: pid, amount_paise: amt});
      }
      if (total === null || shares.length < 2) { notify('Enter the total and at least two project shares.', true); return; }
      const common = {...expCommon(), total_paise: total, note: f.note.value.trim()};
      bmTicket(await api('/api/books/expenses/split', {method: 'POST', body: JSON.stringify({common, shares, batch_key: key('split')})}), 'Approve it to record the expenses.'); return;
    }
    if (f.id === 'bmBulkForm') {
      const base = expCommon(); delete base.date;
      const expenses = [];
      for (const line of f.rows.value.split('\n').map(x => x.trim()).filter(Boolean)) {
        const read = bmExpenseLine(line);
        if (!read) { notify(`This line can’t be read: ${line}. Write the date, the amount and a note with commas between them, like 02/01/2027, 1250, Courier.`, true); return; }
        expenses.push({...base, ...read});
      }
      bmTicket(await api('/api/books/expenses/bulk', {method: 'POST', body: JSON.stringify({expenses, batch_key: key('bulk')})}), 'Approve it to record the expenses.'); return;
    }
    if (f.id === 'bmBudgetYearForm') {
      const amt = bmPaise(f.annual.value);
      if (amt === null || amt < 12) { notify('Enter the yearly amount like 120000 or 120000.50', true); return; }
      bmTicket(await api('/api/books/account-budgets/year', {method: 'POST', body: JSON.stringify({entity_id: ent, account_id: Number(f.account.value), start_year: Number(f.year.value), annual_paise: amt, project_id: f.project.value ? Number(f.project.value) : null})}), 'Approve it to set the 12 monthly budgets.'); return;
    }
    if (f.id === 'bmBudgetCopyForm') {
      const rise = bmPaise(f.rise.value || '0');
      if (rise === null) { notify('Enter the rise like 10 or 7.5', true); return; }
      bmTicket(await api('/api/books/account-budgets/copy-year', {method: 'POST', body: JSON.stringify({entity_id: ent, from_year: Number(f.from.value), to_year: Number(f.to.value), rise_bps: rise, project_id: f.cproject.value ? Number(f.cproject.value) : null})}), 'Approve it to set the copied budgets.'); return;
    }
    if (f.id === 'bmJTemplateForm') {
      const byCode = {}; (b.accounts || []).forEach(a => { byCode[String(a.code).toLowerCase()] = Number(a.id); });
      const lines = [];
      for (const row of f.rows.value.split('\n').map(x => x.trim()).filter(Boolean)) {
        const [code, side, amt] = row.split(',').map(x => x.trim());
        const paise = bmPaise(amt), aid = byCode[String(code).toLowerCase()];
        if (!aid || !['debit', 'credit'].includes((side || '').toLowerCase()) || !paise || paise <= 0) { notify(`Check this line: ${row}`, true); return; }
        lines.push({account_id: aid, side: side.toLowerCase(), amount_paise: paise});
      }
      await api('/api/books/journal-templates', {method: 'POST', body: JSON.stringify({entity_id: ent, name: f.name.value.trim(), narration: f.narration.value.trim(), lines})});
      b.templates = (await api(`/api/books/journal-templates?entity_id=${ent}`)).templates; notify('Template saved.'); render(); return;
    }
    if (f.id === 'bmJImportForm') {
      if (!b.jcsv) { notify('Choose a CSV file first.', true); return; }
      bmTicket(await api('/api/books/manual-journals/import', {method: 'POST', body: JSON.stringify({entity_id: ent, csv_text: b.jcsv, preview: false, batch_key: key('jimport')})}), 'Approve it to post the journals.');
      b.jprev = null; b.jcsv = null; return;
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
    if (f.id === 'bmAssetOutForm') {
      const how = f.how.value, amount = how === 'sold' ? bmPaise(f.amount.value) : 0;
      if (amount === null || amount < 0) { notify('Enter what it was sold for, like 45000 or 45000.50.', true); return; }
      const body = {entity_id: ent, asset_id: Number(f.dataset.id), how, date: f.date.value, amount_paise: amount, reason: f.reason.value.trim()};
      if (how === 'sold') body.received_account_id = Number(f.received.value);
      if (how !== 'mistake') body.result_account_id = Number(f.result.value);
      const r = await api('/api/books/fixed-assets/dispose', {method: 'POST', body: JSON.stringify(body)});
      b.assetOut = null; render(); bmTicket(r, 'Approve it to take the asset off the list.'); return;
    }
    if (f.id === 'bmAssetForm') {
      const cost = bmPaise(f.cost.value), salvage = bmPaise(f.salvage.value || '0');
      if (cost === null || salvage === null) { notify('Enter the cost, and its worth at the end, like 45000 or 45000.50.', true); return; }
      const body = {entity_id: ent, name: f.name.value.trim(), purchase_date: f.purchase_date.value, cost_paise: cost, salvage_paise: salvage, method: f.method.value,
        asset_account_id: Number(f.asset_account_id.value), expense_account_id: Number(f.expense_account_id.value), accum_account_id: Number(f.accum_account_id.value)};
      if (f.method.value === 'slm') body.life_months = Number(f.life.value);
      else { const bp = bmPaise(f.rate.value); body.rate_bps = bp === null ? null : bp; }
      bmTicket(await api('/api/books/fixed-assets', {method: 'POST', body: JSON.stringify(body)}), 'Approve it to register the asset.');
    }
  } catch (err) { notify(err.message, true); }
});

// The running difference while someone ticks lines and entries.
function bmShowMatchTotal(e) {
  const f = e.target.closest?.('#bmMatchForm');
  if (!f) return;
  const m = bmMatchState(f), out = document.getElementById('bmMatchTotal');
  if (out) out.textContent = m.adjust === null ? 'Enter the charge or interest like 118 or 118.50'
    : `Bank lines ${bmRs(m.total.statement)} · Books ${bmRs(m.total.books)} · ${m.total.difference ? 'Difference ' + bmRs(m.total.difference) : 'They agree'}`;
}
document.addEventListener('change', bmShowMatchTotal);
document.addEventListener('input', bmShowMatchTotal);
