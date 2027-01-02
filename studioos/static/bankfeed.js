'use strict';
const bfDay = typeof dayText === 'function' ? dayText : day => String(day ?? '');   // dates as people read them (app.js)
/* StudioOS Bank feed (Money -> Bank feed): bring in a bank statement, match its lines to what is in the books,
   and keep matching rules. Built on the M2-5 endpoints in books_routes.py and universal_routes.py.
   Nothing here writes to the books: every action drafts a ticket for the Admin to approve.
   Strict CSP: no inline styles or handlers; one delegated click and change listener. Loaded after books.js. */

Object.assign(state, {
  bf: {
    home: null, opts: null, docs: null, entityId: null, bankId: null,
    tab: 'feed', feed: null, statement: null, matched: null, book: null,
    picked: {}, ruleFor: null, importOpen: false, csv: null, evidenceId: null, loading: false, gen: 0, brsAsOf: '',
  },
});

const BF_ROLES = ['admin', 'accounts'];
/* The app's review sheet for what was just drafted (the Admin may approve there). */
const bfReview = (ticket, what) => { if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(ticket, what); };
const BF_EVIDENCE_TYPES = ['pdf', 'csv', 'xlsx', 'bank_statement'];
const BF_COLUMN_FIELDS = [
  ['date', 'Date'], ['reference', 'Reference (or description)'], ['description', 'Description, if separate'],
  ['amount', 'Signed amount (rupees)'], ['amount_paise', 'Signed amount (paise)'],
  ['debit', 'Money out (rupees)'], ['credit', 'Money in (rupees)'], ['balance', 'Balance, if the file has one'],
];
// What the reconciliation can honestly say. Nothing counts as reconciled while lines are unmatched or no statement came in.
const BF_BRS_STATUS = {
  no_statement: ['No statement imported yet', 'warn', 'Import a bank statement first. Until then there is nothing to compare the books with.'],
  lines_left: ['Not finished', 'warn', ''], difference: ['Not reconciled', 'bad', ''], reconciled: ['Reconciled', 'good', ''],
};
const BF_THIS_FILE = 'this-file';
const BF_TABS = [['feed', 'To match'], ['matched', 'Matched'], ['statement', 'Statement'], ['book', 'Bank book'], ['brs', 'Reconciliation statement']];
const bfRs = p => paiseText(p, {abs: true});
const bfKey = () => (globalThis.crypto && crypto.randomUUID ? crypto.randomUUID() : 'bf-' + Date.now() + '-' + Math.random().toString(36).slice(2));

function bfBanks() {
  const company = (state.bf.home?.companies || []).find(c => c.entity_id === state.bf.entityId);
  return company ? company.banks : [];
}

function bfBank() { return bfBanks().find(b => b.id === state.bf.bankId) || null; }

function bfAccounts() {
  return state.bf.feed?.accounts || [];
}

/* Money in is a positive signed amount, money out a negative one. */
function bfAmountHtml(signed) {
  const n = Number(signed || 0);
  const cls = n >= 0 ? 'money-amt-in' : 'money-amt-out';
  return `<span class="num ${cls}">${n >= 0 ? 'In ' : 'Out '}${esc(bfRs(n))}</span>`;
}

async function bfInit() {
  if (state.bf.loading) return;
  state.bf.loading = true;
  try {
    const [home, opts] = await Promise.all([api('/api/books/home'), api('/api/sales/options')]);
    state.bf.home = home;
    state.bf.opts = opts;
    const first = (home.companies || []).find(c => c.banks.length) || (home.companies || [])[0];
    if (!state.bf.entityId && first) state.bf.entityId = first.entity_id;
    if (!state.bf.bankId && bfBanks().length) state.bf.bankId = bfBanks()[0].id;
    await bfLoadTab();
  } catch (err) {
    state.bf.home = {companies: [], loadError: err.message};
    notify(err.message, true);
  } finally {
    state.bf.loading = false;
    render();
  }
}

/* Loads the open tab for the chosen bank. A slow answer for a bank the person has since left is ignored. */
async function bfLoadTab() {
  const bankId = state.bf.bankId;
  if (!bankId) return;
  const gen = ++state.bf.gen;
  const tab = state.bf.tab;
  const url = {
    feed: `/api/books/bank-feed/${Number(bankId)}`,
    matched: `/api/finance-ledger/bank-reconciliations/${Number(bankId)}`,
    statement: `/api/finance-ledger/bank-statement-lines/${Number(bankId)}`,
    book: `/api/finance-ledger/bank-book/${Number(bankId)}`,
    brs: `/api/books/banks/${Number(bankId)}/brs` + (state.bf.brsAsOf ? `?as_of=${encodeURIComponent(state.bf.brsAsOf)}` : ''),
  }[tab];
  const result = await api(url);
  if (gen !== state.bf.gen) return;
  state.bf[tab] = result;
  // The matched list needs to know which matches were later un-matched; that comes with the feed.
  if (tab === 'matched' && !state.bf.feed) {
    const feedRes = await api(`/api/books/bank-feed/${Number(bankId)}`);
    if (gen !== state.bf.gen) return;
    state.bf.feed = feedRes;
  }
}

function bfReset() {
  Object.assign(state.bf, {feed: null, statement: null, matched: null, book: null, brs: null, picked: {}, ruleFor: null, csv: null});
}

function bfPickersHtml() {
  const companies = (state.bf.home?.companies || []).map(c =>
    `<option value="${Number(c.entity_id)}"${c.entity_id === state.bf.entityId ? ' selected' : ''}>${esc(c.name)}</option>`).join('') || '<option value="">No company set up yet</option>';
  const banks = bfBanks().map(b =>
    `<option value="${Number(b.id)}"${b.id === state.bf.bankId ? ' selected' : ''}>${esc(b.name)} ${esc(b.masked || '')}</option>`).join('');
  const tabs = BF_TABS.map(([k, label]) =>
    `<button type="button" class="sense-filter-pill${state.bf.tab === k ? ' active' : ''}" role="tab" aria-selected="${state.bf.tab === k}" data-bf="tab" data-tab="${k}">${esc(label)}</button>`).join('');
  return `<section class="panel section-gap"><div class="panel-body"><div class="g-form">` +
    `<label class="g-field"><span>Company</span><select id="bfCompany" class="form-input">${companies}</select></label>` +
    `<label class="g-field"><span>Bank account</span><select id="bfBank" class="form-input">${banks || '<option value="">No bank account registered</option>'}</select></label>` +
    `</div><div class="money-toolbar section-gap"><div class="sense-filter-bar" role="tablist">${tabs}</div><div class="money-utility-actions"><button type="button" class="btn btn-secondary btn-sm" data-bf="refresh">Refresh</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-bf="toggle-import" aria-pressed="${Boolean(state.bf.importOpen)}">Import statement (CSV)</button></div></div></div></section>`;
}

// The first rows of a statement file for the preview. A comma inside quote marks belongs to its box: "50,000.00" is one amount.
function bfCsvRows(text, most) {
  const rows = [[]];
  let box = '', quoted = false;
  const close = () => { rows.at(-1).push(box.trim()); box = ''; };
  for (let i = 0; i < text.length && rows.length <= most; i += 1) {
    const c = text[i];
    if (quoted) { if (c !== '"') box += c; else if (text[i + 1] === '"') { box += '"'; i += 1; } else quoted = false; }
    else if (c === '"') quoted = true;
    else if (c === ',') close();
    else if (c === '\n') { close(); rows.push([]); }
    else if (c !== '\r') box += c;
  }
  if (box || rows.at(-1).length) close();
  return rows.filter(row => row.some(Boolean)).slice(0, most);
}

function bfImportHtml() {
  if (!state.bf.importOpen) return '';
  const docs = (state.bf.docs || []).filter(d => BF_EVIDENCE_TYPES.includes(String(d.doc_type || '').toLowerCase()));
  if (state.bf.evidenceId !== BF_THIS_FILE && !docs.some(d => d.id === state.bf.evidenceId)) state.bf.evidenceId = BF_THIS_FILE;
  const docOpts = `<option value="${BF_THIS_FILE}"${state.bf.evidenceId === BF_THIS_FILE ? ' selected' : ''}>The file I am importing</option>` + docs.map(d => `<option value="${Number(d.id)}"${d.id === state.bf.evidenceId ? ' selected' : ''}>${esc(d.name)}</option>`).join('');
  const csv = state.bf.csv;
  const sampleRows = (csv && csv.text) ? bfCsvRows(csv.text, 4).slice(1).map(row => row.slice(0, csv.headers.length)) : [];
  const sampleHtml = sampleRows.length
    ? `<div class="w-table-wrap section-gap"><table class="w-table"><thead><tr>${csv.headers.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${sampleRows.map(cols => `<tr>${cols.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
    : '';
  const preview = csv
    ? `<p class="muted">${esc(csv.name)}: ${Number(csv.rows)} row${csv.rows === 1 ? '' : 's'} after the header. Rows already brought in are skipped.</p>` +
      '<fieldset><legend>Match your statement columns</legend><p class="muted">Choose a date and either one signed amount column or separate money-in and money-out columns. Choices are remembered for this bank in this browser.</p>' +
      '<div class="g-form">' + BF_COLUMN_FIELDS.map(([key, label]) =>
        `<label class="g-field"><span>${esc(label)}</span><select class="form-input" data-bf-column="${key}"><option value="">${key === 'date' ? 'Choose a column' : 'Not used'}</option>` +
        csv.headers.map(header => `<option value="${esc(header)}"${csv.columns[key] === header ? ' selected' : ''}>${esc(header)}</option>`).join('') +
        '</select></label>'
      ).join('') + '</div>' + sampleHtml + '</fieldset>'
    : '';
  const why = !csv ? 'Choose the statement CSV first.' : bfColumnsReady(csv.columns) ? '' : 'Choose the date column and the amount columns first.';   // a grey button says what it waits for
  return `<section class="panel money-inline-panel section-gap"><div class="panel-head"><div><h2 class="panel-title">Import a bank statement</h2>` +
    `<p class="panel-sub">Choose the CSV from your bank. It is kept in Documents as the proof, or choose a statement already kept there. ` +
    `The rows become one change request; nothing is added to the books until it is approved.</p></div><button type="button" class="btn btn-secondary btn-sm" data-bf="toggle-import">Close</button></div>` +
    `<div class="panel-body"><div class="g-form">` +
    `<label class="g-field"><span>Statement CSV</span>` +
    `<input type="file" id="bfCsvFile" class="form-input" accept=".csv,text/csv">${fileChosenHtml('bfCsvFile')}</label>` +
    `<label class="g-field"><span>Proof (bank statement PDF, CSV or Excel)</span>` +
    `<select id="bfEvidence" class="form-input">${docOpts}</select></label>` +
    `</div>${preview}<div class="money-form-actions"><button type="button" class="btn btn-primary btn-sm" data-bf="import"${why ? ' disabled aria-describedby="bfImportWhy"' : ''}>Draft import for approval</button><button type="button" class="btn btn-secondary btn-sm" data-bf="toggle-import">Cancel</button></div>${why ? `<p class="muted" id="bfImportWhy">${why}</p>` : ''}` +
    `</div></section>`;
}

function bfColumnsReady(columns) {
  const values = Object.values(columns).filter(Boolean);
  const signed = Number(Boolean(columns.amount)) + Number(Boolean(columns.amount_paise));
  const split = Boolean(columns.debit || columns.credit);
  return Boolean(columns.date) && new Set(values).size === values.length && (split ? signed === 0 : signed === 1);
}

const bfMappingKey = bank => `studioos-bank-csv:${state.user?.username}:${Number(bank)}`;

function bfRememberedColumns(bank, inspection) {
  if (inspection.saved_columns && bfColumnsReady(inspection.saved_columns)) return inspection.saved_columns;   // shared, saved on the server
  try {
    const saved = JSON.parse(localStorage.getItem(bfMappingKey(bank)));
    if (saved && Object.values(saved).every(name => inspection.headers.includes(name)) && bfColumnsReady(saved)) return saved;
  } catch (error) { /* use the suggested columns when storage is unavailable */ }
  return inspection.suggested_columns;
}

function bfSuggestionHtml(line, s) {
  const exact = s.confidence === 'exact';
  const picked = String(state.bf.picked[line.id] || '') === String(s.journal_id);
  const why = exact
    ? `Same amount, ${Number(s.day_gap)} day${s.day_gap === 1 ? '' : 's'} apart`
    : `Differs by ${esc(bfRs(s.diff_paise))}. Only exact amounts can be matched; correct the entry first.`;
  return `<li><label class="bf-choice">` +
    `<input type="checkbox" data-bf="pick" data-line="${Number(line.id)}" data-journal="${Number(s.journal_id)}"${picked ? ' checked' : ''}${exact ? '' : ' disabled'}> ` +
    `${esc(bfEntry(s.memo, s))} <span class="muted">#${Number(s.journal_id)}</span> · ${esc(bfDay(s.posted_date) || '')} · ${bfAmountHtml(s.signed_amount_paise)} ` +
    `${pill(exact ? 'Exact' : 'Close', exact ? 'good' : 'warn')} <span class="muted">${why}</span></label></li>`;
}

/* Several entries one bank line paid: the line is matched to all of them in one go. */
const BF_TOGETHER_WHY = {request: 'sent in one request', party: 'with the same person on one day', sum: 'add up to this amount, so check they belong together'};
function bfTogetherHtml(line, s) {
  const picked = String(state.bf.picked[line.id] || '') === String(s.journal_ids);
  const sure = s.why !== 'sum';
  return `<li><label class="bf-choice"><input type="checkbox" data-bf="pick" data-line="${Number(line.id)}" data-journal="${esc(s.journal_ids.map(Number).join(','))}"${picked ? ' checked' : ''}> ` +
    `<strong>${s.parts.length} entries together</strong> · ${bfAmountHtml(s.signed_amount_paise)} ${pill(sure ? 'Exact' : 'Check it', sure ? 'good' : 'warn')} <span class="muted">${esc(BF_TOGETHER_WHY[s.why] || '')}</span>` +
    `<ul class="bf-parts">${s.parts.map(p => `<li>${esc(bfEntry(p.memo, p))} <span class="muted">#${Number(p.journal_id)} · ${esc(bfDay(p.posted_date) || '')}</span> ${bfAmountHtml(p.signed_amount_paise)}</li>`).join('')}</ul></label></li>`;
}

function bfProjects() {
  // Projects of this bank's company, so a rule never points at another company's project.
  return (state.projects || []).filter(p => Number(p.company_id) === Number(state.bf.entityId));
}

function bfRuleProjectText(rule) {
  if (!rule || !rule.suggested_project_id) return '';
  return ` on project ${esc(rule.suggested_project_name)}` + (rule.suggested_project_stage ? ` (${esc(rule.suggested_project_stage)})` : '');
}

// One box of the forms under a bank line, with its name over it.
const bfField = (label, control) => `<label class="g-field"><span>${esc(label)}</span>${control}</label>`;
function bfRuleFormHtml(line) {
  const accounts = bfAccounts().map(a => `<option value="${Number(a.id)}">${esc(accountName(a))}</option>`).join('');
  const direction = line.signed_amount_paise > 0 ? 'inflow' : 'outflow';
  const projects = '<option value="">No project (office cost)</option>' + bfProjects()
    .map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`).join('');
  return `<form class="g-form section-gap" data-bf="rule-form" data-line="${Number(line.id)}">` +
    `<label class="g-field"><span>When the bank's words or reference contain</span><input name="match_text" class="form-input" minlength="2" maxlength="120" required value="${esc(line.statement_reference)}"></label>` +
    `<label class="g-field"><span>For</span><select name="direction" class="form-input">` +
    `<option value="any">Money in or out</option><option value="inflow"${direction === 'inflow' ? ' selected' : ''}>Money in</option><option value="outflow"${direction === 'outflow' ? ' selected' : ''}>Money out</option></select></label>` +
    `<label class="g-field"><span>Suggest this account</span><select name="suggested_account_id" class="form-input" data-find required><option value="">Choose an account</option>${accounts}</select></label>` +
    bfField('Suggest this project (optional)', `<select name="suggested_project_id" class="form-input">${projects}</select>`) +
    bfField('Note (optional)', '<input name="note" class="form-input" maxlength="300">') +
    `<p class="muted">A rule only suggests. It never adds or matches anything by itself.</p>` +
    `<div class="money-form-actions"><button type="submit" class="btn btn-primary btn-sm">Draft rule for approval</button>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-bf="rule-cancel">Cancel</button></div></form>`;
}

/* A line that is neither an expense nor a client payment: cash taken out, a loan, the owner's own money. One request records it
   in the books and matches it to this line. Only accounts that fit the choice are offered. */
const BF_OTHER = {
  out: [['transfer', 'Cash taken out, or moved to another account', a => ['cash', 'bank', 'credit_card'].includes(a.kind)], ['drawing', 'Money the owner took', a => ['equity', 'liability', 'asset'].includes(a.kind)],
    ['loan', 'Loan given or paid back', a => ['liability', 'asset'].includes(a.kind)], ['charges', 'Bank charges', a => a.kind === 'expense'], ['interest', 'Interest paid', a => a.kind === 'expense']],
  in: [['transfer', 'Cash put in, or moved from another account', a => ['cash', 'bank', 'credit_card'].includes(a.kind)], ['contribution', 'Money the owner put in', a => ['equity', 'liability'].includes(a.kind)],
    ['loan', 'Loan received or given back', a => ['liability', 'asset'].includes(a.kind)], ['interest', 'Interest received', a => a.kind === 'income'], ['refund', 'Refund from a supplier', a => ['expense', 'asset'].includes(a.kind)]],
};
function bfOtherFormHtml(line) {
  const choices = BF_OTHER[Number(line.signed_amount_paise) < 0 ? 'out' : 'in'], chosen = choices.find(c => c[0] === state.bf.otherAs) || choices[0];
  const own = Number(bfBank()?.gl_account_id);
  const accounts = bfAccounts().filter(a => Number(a.id) !== own && chosen[2](a)).map(a => `<option value="${Number(a.id)}">${esc(accountName(a))}</option>`).join('');
  return `<form class="g-form section-gap" data-bf="other-form" data-line="${Number(line.id)}">` +
    bfField('What it was', `<select name="record_as" class="form-input" data-bf-other>${choices.map(c => `<option value="${c[0]}"${c === chosen ? ' selected' : ''}>${esc(c[1])}</option>`).join('')}</select>`) +
    `<label class="g-field"><span>${Number(line.signed_amount_paise) < 0 ? 'Goes to' : 'Comes from'}</span><select name="account_id" class="form-input" data-find required><option value="">Choose an account</option>${accounts}</select></label>` +
    bfField('Note (optional)', '<input name="note" class="form-input" maxlength="300">') +
    (accounts ? '' : '<p class="muted">No account of this kind yet. <button type="button" class="link-btn" data-view="chart">Add one in the chart of accounts</button></p>') +
    '<div class="money-form-actions"><button type="submit" class="btn btn-primary btn-sm">Send for approval</button>' +
    '<button type="button" class="btn btn-secondary btn-sm" data-bf="other-cancel">Cancel</button></div></form>';
}
document.addEventListener('submit', e => {
  const form = e.target.closest?.('form[data-bf="other-form"]');
  if (!form || state.view !== 'bankfeed') return;
  e.preventDefault();
  bfSwitch(async () => {
    const f = form.elements;
    const r = await api('/api/books/bank-lines/categorise', {method: 'POST', body: JSON.stringify({bank_id: Number(state.bf.bankId), statement_line_id: Number(form.dataset.line),
      account_id: Number(f.account_id.value), record_as: f.record_as.value, note: f.note.value.trim(), request_key: bfKey()})});
    state.bf.otherFor = null;
    bfReview(r.ticket_id, 'Bank line recorded');
    refresh();
    await bfLoadTab();
  });
});

/* The approved matching rules for this bank. Before, a rule could be drafted but never seen again unless a line
   happened to hit it, so people drafted the same rule twice or forgot what a rule suggested. */
function bfRulesHtml(f) {
  const rules = (f && f.rules) || [];
  if (!rules.length) return '';
  const dir = {inflow: 'Money in', outflow: 'Money out', any: 'Money in or out'};
  const rows = rules.map(r => {
    const account = bfAccounts().find(a => a.id === r.suggested_account_id);
    return `<tr><td>${esc(r.match_text)}</td><td>${esc(dir[r.direction] || r.direction)}</td>` +
      `<td>${esc(account ? account.code + ' ' + account.name : 'Account #' + r.suggested_account_id)}</td>` +
      `<td>${r.bank_id ? 'This bank' : 'Every bank of this company'}</td><td>${esc(r.note || '')}</td>` +
      `<td><button type="button" class="btn btn-secondary btn-sm" data-bf="rule-stop" data-id="${Number(r.id)}" data-text="${esc(r.match_text)}">Switch off</button></td></tr>`;
  }).join('');
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Matching rules (${rules.length})</div>` +
    `<div class="panel-sub">When a statement line's words or reference contain these words, the suggested account is shown. Rules never add or match anything by themselves.</div></div></div>` +
    `<div class="panel-body"><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Words</th><th>For</th><th>Suggests</th><th>Applies to</th><th>Note</th><th>Actions</th></tr></thead><tbody>${rows}</tbody></table></div></div></section>`;
}

function bfFeedHtml() {
  return bfFeedLinesHtml() + bfRulesHtml(state.bf.feed);
}

/* The bank's own words first (the description), then its reference. Many banks put only one of them in the file. */
function bfWordsHtml(line) {
  const words = String(line.description || '').trim();
  return `<span class="bf-line-ref">${esc(words || line.statement_reference)}</span>` + (words && line.statement_reference ? ` <span class="muted">${esc(line.statement_reference)}</span>` : '');
}

/* Which lines to show: words, a reference or an amount, and money in or out. */
function bfLineShown(line) {
  const q = String(state.bf.q || '').trim().toLowerCase(), amount = Number(line.signed_amount_paise || 0), way = state.bf.way || '';
  if ((way === 'in' && amount < 0) || (way === 'out' && amount > 0)) return false;
  if (!q) return true;
  const digits = q.replace(/[₹,\s]/g, '');
  return `${line.description || ''} ${line.statement_reference || ''}`.toLowerCase().includes(q) ||
    (/^\d+(\.\d{0,2})?$/.test(digits) && (Math.abs(amount) / 100).toFixed(2).startsWith(digits));
}
function bfFilterHtml() {
  const way = state.bf.way || '';
  return `<div class="sbar"><label class="sb-search">${icon('search', 14)}<input type="search" id="bfSearch" value="${esc(state.bf.q || '')}" placeholder="Search words, reference or amount" aria-label="Search statement lines" autocomplete="off"></label>` +
    `<div class="sb-seg" role="group" aria-label="Money in or out">` + [['', 'All'], ['in', 'Money in'], ['out', 'Money out']].map(([k, l]) =>
      `<button type="button" data-bf="way" data-way="${k}" aria-pressed="${way === k}">${l}</button>`).join('') + '</div></div>';
}

function bfFeedLinesHtml() {
  const f = state.bf.feed;
  if (!f) return '<div class="loading">Loading…</div>';
  const lines = f.uncategorised || [];
  if (!lines.length) {
    const hasHistory = Boolean((f.reconciliations || []).length || f.matched_count || f.total_statement_lines);
    return hasHistory
      ? '<p class="muted">Every statement line for this bank is matched. Import a newer statement to continue.</p>'
      : '<p class="muted">No bank statements imported yet for this account. Click “Import statement (CSV)” above to get started.</p>';
  }
  const count = Object.keys(state.bf.picked).length;
  const shown = lines.filter(bfLineShown);
  const rows = shown.map(line => {
    const suggestions = line.match_suggestions || [], together = line.together || [];
    const rule = line.rule_suggestion;
    const account = rule && bfAccounts().find(a => a.id === rule.suggested_account_id);
    const exact = suggestions.filter(s => s.confidence === 'exact').length + together.filter(s => s.why !== 'sum').length;
    const chip = state.bf.picked[line.id] ? pill('Ticked', 'good') : exact ? pill(exact === 1 ? '1 match found' : `${exact} matches found`, 'good') : suggestions.length || together.length ? pill('Close, check it', 'warn') : rule ? pill('Rule suggests', '') : pill('No match yet', '');
    return `<li><details class="bf-row" data-bf-line="${Number(line.id)}"${state.bf.openLine === line.id || state.bf.ruleFor === line.id ? ' open' : ''}>` +
      `<summary class="bf-line-head"><span class="bf-line-meta"><span class="code-mono">${esc(bfDay(line.booking_date))}</span>${bfWordsHtml(line)}</span><span class="bf-line-side">${chip} ${bfAmountHtml(line.signed_amount_paise)}</span></summary><div class="bf-line-body">` +
      (rule ? `<p class="muted">Rule “${esc(rule.match_text)}” suggests ${esc(account ? account.code + ' ' + account.name : 'account #' + rule.suggested_account_id)}${bfRuleProjectText(rule)}.</p>` : '') +
      (suggestions.length || together.length
        ? `<ul class="bf-list">${together.map(s => bfTogetherHtml(line, s)).join('')}${suggestions.map(s => bfSuggestionHtml(line, s)).join('')}</ul>`
        : '<p class="muted">No book entry has this amount yet. Record the payment or receipt first, then match it here.</p>') +
      (state.bf.ruleFor === line.id ? bfRuleFormHtml(line) : state.bf.otherFor === line.id ? bfOtherFormHtml(line)
        : `<div class="money-form-actions"><button type="button" class="btn btn-secondary btn-sm" data-bf="rule-open" data-line="${Number(line.id)}">Make a rule from this line</button>` +
          (Number(line.signed_amount_paise) < 0 ? `<button type="button" class="btn btn-secondary btn-sm" data-bf="record-expense" data-line="${Number(line.id)}">+ Record expense</button>`
            : `<button type="button" class="btn btn-secondary btn-sm" data-bf="record-receipt" data-line="${Number(line.id)}">+ Record client payment</button>`) +
          `<button type="button" class="btn btn-secondary btn-sm" data-bf="other-open" data-line="${Number(line.id)}">Something else…</button></div>`) +
      `</div></details></li>`;
  }).join('');
  return `<div class="money-summary-bar"><div><strong>${shown.length === lines.length ? '' : `${shown.length} of `}${lines.length} line${lines.length === 1 ? '' : 's'} to match</strong> <span class="muted">· Open a line and tick what it paid: one book entry, or a set of entries that were paid together.</span></div><button type="button" class="btn btn-primary btn-sm" data-bf="match"${count ? '' : ' disabled'}>` +
    `Draft ${count} match${count === 1 ? '' : 'es'} for approval</button></div>` +
    bfFilterHtml() + (rows ? `<ul class="bf-list bf-rows">${rows}</ul>` : '<p class="muted">No lines match your search.</p>');
}

// "Supplier bill payment · Modern Hardware · MH/77 · NEFT1": the kind of entry alone does not say which one it is.
function bfEntry(kind, row) { return [kind || 'Book entry', row.details].filter(Boolean).join(' · '); }

function bfMatchedHtml() {
  const m = state.bf.matched;
  if (!m) return '<div class="loading">Loading…</div>';
  const undone = new Set((state.bf.feed?.reconciliations || []).filter(r => r.unreconciled).map(r => r.id));
  if (!m.matches.length) return '<p class="muted">Nothing is matched for this bank yet.</p>';
  const rows = m.matches.map(r => `<tr><td>${esc(bfDay(r.booking_date || ''))}</td><td>${bfWordsHtml(r)}</td><td class="num">${bfAmountHtml(r.signed_amount_paise)}</td>` +
    `<td>${esc(bfEntry(r.what, r))} <span class="muted">${(r.journal_ids || [r.journal_id]).map(j => `#${Number(j)}`).join(', ')}</span></td>` +
    `<td>${r.unmatched || (!r.match_id && undone.has(r.id)) ? pill('Un-matched', 'warn')
      : r.match_id ? `<button type="button" class="btn btn-secondary btn-sm" data-bf="unmatch" data-match="${Number(r.match_id)}">Un-match</button>`
      : `<button type="button" class="btn btn-secondary btn-sm" data-bf="unmatch" data-id="${Number(r.id)}">Un-match</button>`}</td></tr>`).join('');
  return `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Statement line</th><th class="num">Amount</th><th>Matched to</th><th>Actions</th></tr></thead>` +
    `<tbody>${rows}</tbody></table></div>` + (m.has_more ? `<p class="muted">Showing the first ${m.matches.length} of ${Number(m.total)}.</p>` : '');
}

function bfStatementHtml() {
  const s = state.bf.statement;
  if (!s) return '<div class="loading">Loading…</div>';
  if (!s.lines.length) return '<p class="muted">No statement lines yet. Use “Import statement (CSV)”.</p>';
  const rows = s.lines.map(l => `<tr><td>${esc(bfDay(l.booking_date))}</td><td>${bfWordsHtml(l)}</td><td class="num">${bfAmountHtml(l.signed_amount_paise)}</td>` +
    `<td>${l.matched ? pill('Matched', 'good') : pill('To match', 'warn')}</td></tr>`).join('');
  return `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Reference</th><th class="num">Amount</th><th>Match</th></tr></thead>` +
    `<tbody>${rows}</tbody></table></div>` + (s.has_more ? `<p class="muted">Showing the first ${s.lines.length} of ${Number(s.total)}.</p>` : '');
}

function bfBookHtml() {
  const b = state.bf.book;
  if (!b) return '<div class="loading">Loading…</div>';
  const net = Number(b.book_net_paise || 0);
  const rows = b.movements.map(m => `<tr><td>${esc(bfDay(m.date || ''))}</td><td>${esc(bfEntry(m.what, m))} <span class="muted">#${Number(m.journal_id)}</span></td><td>${m.side === 'debit' ? 'In' : 'Out'}</td>` +
    `<td class="num">${esc(bfRs(m.amount_paise))}</td><td>${m.bank_reconciled ? pill('Matched', 'good') : pill('Not matched', 'warn')}</td></tr>`).join('');
  return `<div class="sense-kpi-grid"><div class="sense-kpi"><div class="sense-kpi-label">Balance in the books</div><div class="sense-kpi-val">${net < 0 ? '−' : ''}${esc(bfRs(net))}</div></div></div>` +
    (rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Entry</th><th>Direction</th><th class="num">Amount</th><th>Statement</th></tr></thead><tbody>${rows}</tbody></table></div>`
      : '<p class="muted">No book entries on this bank account yet.</p>');
}

function bfBrsHtml() {
  const r = state.bf.brs;
  if (!r) return '<div class="loading">Loading…</div>';
  const money = p => `${Number(p) < 0 ? '−' : ''}${esc(bfRs(p))}`;
  const kpi = (label, value) => `<div class="sense-kpi"><div class="sense-kpi-label">${esc(label)}</div><div class="sense-kpi-val">${money(value)}</div></div>`;
  const lines = [['Balance in the books', r.book_balance_paise], ['Balance on the statement', r.statement_balance_paise],
    ['Deposits not yet cleared', r.uncleared_deposits_paise], ['Payments not yet cleared', r.uncleared_payments_paise],
    ['Bank credits not in the books', r.unrecorded_bank_credits_paise], ['Bank debits not in the books', r.unrecorded_bank_debits_paise],
    ['Adjusted book balance', r.adjusted_book_balance_paise, true], ['Adjusted bank balance', r.adjusted_bank_balance_paise, true]];
  // The entries behind each total, so the person can see what makes the difference (as Zoho's reconciliation does).
  const items = [['Deposits not yet cleared', r.uncleared_deposits, 'In the books, not yet on the statement'],
    ['Payments not yet cleared', r.uncleared_payments, 'In the books, not yet on the statement'],
    ['Bank credits not in the books', r.unrecorded_bank_credits, 'On the statement, not yet in the books'],
    ['Bank debits not in the books', r.unrecorded_bank_debits, 'On the statement, not yet in the books']]
    .filter(([, list]) => Array.isArray(list) && list.length)
    .map(([label, list, sub]) => `<details class="section-gap"><summary>${esc(label)} (${list.length})</summary><p class="muted">${esc(sub)}</p>` +
      `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Entry</th><th class="num">Amount</th></tr></thead><tbody>` +
      list.map(x => `<tr><td>${esc(bfDay(x.date) || '')}</td><td>${x.journal_id ? `${esc(bfEntry(x.what, x))} <span class="muted">#${Number(x.journal_id)}</span>` : esc(x.reference || `Statement line #${Number(x.statement_line_id)}`)}</td>` +
        `<td class="num">${money(x.amount_paise)}</td></tr>`).join('') + '</tbody></table></div></details>').join('');
  const status = BF_BRS_STATUS[r.status] || BF_BRS_STATUS.difference;
  const left = r.lines_left ? `${r.lines_left} statement line${r.lines_left === 1 ? ' is' : 's are'} still to match. ` : '';
  const note = status[2] || left + (r.bank_closing
    ? `Checked against the bank's own closing balance of ${bfRs(r.bank_closing.balance_paise)} on ${bfDay(r.bank_closing.date)}.`
    : 'The statement gave no closing balance, so this only compares the lines. Check the balance on your bank statement too.');
  return `<div class="money-summary-bar"><label class="g-field"><span>As of</span><input type="date" id="bfBrsAsOf" class="form-input" value="${esc(state.bf.brsAsOf || '')}" aria-label="Reconcile as of this date"></label>` +
    `<span class="muted">${r.as_of ? `Showing ${esc(r.as_of)}` : 'Showing today'}</span>${pill(status[0], status[1])}</div>` +
    `<p class="${r.bank_closing ? 'muted' : 'notice warn'}">${esc(note)}</p>` +
    `<div class="sense-kpi-grid">${kpi('Difference', r.difference_paise)}</div>` +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Item</th><th class="num">Amount</th></tr></thead><tbody>${lines.map(([label, value, emph]) => `<tr${emph ? ' class="money-row-emphasis"' : ''}><td>${esc(label)}</td><td class="num">${money(value)}</td></tr>`).join('')}</tbody></table></div>` +
    items;
}

function bfView() {
  const title = 'Bank feed';
  const sub = 'Bring in your bank statement and match each line to the books. Every match is approved before it counts.';
  if (!BF_ROLES.includes(state.user?.role)) return head(title, 'The bank feed is for the owner and accounts.');
  if (!state.bf.home) {
    bfInit();
    return head(title, sub) + '<div class="loading">Loading…</div>';
  }
  if (!bfBanks().length) {
    return head(title, sub) + bfPickersHtml() + '<p class="muted">This company has no bank account yet. Add one in Books first.</p>';
  }
  const body = {feed: bfFeedHtml, matched: bfMatchedHtml, statement: bfStatementHtml, book: bfBookHtml, brs: bfBrsHtml}[state.bf.tab]();
  return head(title, sub) + bfPickersHtml() + bfImportHtml() + `<section class="panel section-gap"><div class="panel-body">${body}</div></section>`;
}

async function bfSwitch(fn) {
  try { await fn(); } catch (err) { notify(err.message, true); }
  render();
}

/* One choice per statement line (an entry, or entries paid together), and each book entry used once, as the server requires. */
function bfTogglePick(lineId, journals, on) {
  const picked = state.bf.picked, same = (a, b) => String(a) === String(b), ids = x => [].concat(x);      // one entry, or several paid together
  if (!on) { if (same(picked[lineId] || '', journals)) delete picked[lineId]; return; }
  for (const k of Object.keys(picked)) if (ids(picked[k]).some(id => ids(journals).includes(id))) delete picked[k];
  picked[lineId] = journals;
}

async function bfDraftMatches() {
  const matches = Object.entries(state.bf.picked).map(([line, journals]) => ({statement_line_id: Number(line),
    ...([].concat(journals).length > 1 ? {journal_ids: journals} : {journal_id: [].concat(journals)[0]})}));
  if (!matches.length) return;
  // Each pair becomes its own match in one request, so a wrong one can be undone and matched again later.
  const r = await api('/api/books/bank-matches/pairs', {method: 'POST', body: JSON.stringify({bank_id: Number(state.bf.bankId), matches, request_key: bfKey()})});
  notify(`${r.to_review} match${r.to_review === 1 ? '' : 'es'} sent for approval. Nothing is matched until it is approved. Find it in Inbox → Waiting.`);
  bfReview(r.ticket_id, 'Matches drafted');
  refresh();
  state.bf.picked = {};
  await bfLoadTab();
}

async function bfDraftImport() {
  const csv = state.bf.csv;
  const bank = state.bf.bankId;
  const sendFile = state.bf.evidenceId === BF_THIS_FILE;
  const evidence = sendFile ? null : Number(state.bf.evidenceId || 0);
  if (!csv || !(evidence || sendFile) || !bfColumnsReady(csv.columns)) { notify('Choose the statement columns and proof document first.', true); return; }
  const columns = Object.fromEntries(Object.entries(csv.columns).filter(([, value]) => value));
  // The upload hands back the same file when it is sent twice, so a retry never keeps two copies.
  const kept = sendFile ? await api('/api/intake/upload', {method: 'POST', body: JSON.stringify({filename: csv.name, base64: csv.base64, request_id: csv.requestId})}) : null;
  const r = await api(`/api/books/bank-feed/${Number(bank)}/import-csv`, {method: 'POST',
    body: JSON.stringify({csv_text: csv.text, columns, evidence_document_id: evidence, evidence_intake_id: kept?.id, request_key: bfKey()})});
  try { localStorage.setItem(bfMappingKey(bank), JSON.stringify(columns)); } catch (error) { /* storage is optional */ }
  notify(`${r.imported_count} new line${r.imported_count === 1 ? '' : 's'} sent for approval` +
    (r.skipped_count ? `; ${r.skipped_count} already brought in were skipped` : '') + '. Nothing is added until it is approved. Find it in Inbox → Waiting.');
  bfReview(r.ticket_id, 'Statement drafted');
  refresh();
  Object.assign(state.bf, {importOpen: false, csv: null});
}

async function bfDraftRule(form) {
  const data = new FormData(form);
  const body = {entity_id: state.bf.entityId, bank_id: state.bf.bankId, match_text: String(data.get('match_text') || '').trim(),
    direction: String(data.get('direction') || 'any'), suggested_account_id: Number(data.get('suggested_account_id') || 0),
    note: String(data.get('note') || '').trim(), request_key: bfKey()};
  const projectId = Number(data.get('suggested_project_id') || 0);
  if (projectId) body.suggested_project_id = projectId;
  if (body.match_text.length < 2 || !body.suggested_account_id) { notify('Give the words to look for and the account to suggest.', true); return; }
  const r = await api('/api/books/bank-rules', {method: 'POST', body: JSON.stringify(body)});
  notify('Rule sent for approval. It starts suggesting once approved. Find it in Inbox → Waiting.');
  state.bf.ruleFor = null;
  bfReview(r.ticket_id, 'Rule drafted');
  refresh();
}

// Zoho's "Mark as inactive" on a bank rule: once approved, the rule stops suggesting. It stays in the history.
async function bfStopRule(id, text) {
  const reason = await askText(`Switch off the rule for "${text || ''}"? Once approved it stops suggesting an account; lines it already helped with are not changed. Reason (optional):`, '', 'Draft switch off');
  if (reason === null || reason === undefined) return;
  const r = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: 'finance_stop_bank_rule',
    data: {rule_id: Number(id), reason: String(reason).trim()}, evidence: 'Switch off a bank matching rule from the bank feed'})});
  notify('Switch-off sent for approval. The rule keeps suggesting until it is approved. Find it in Inbox → Waiting.');
  bfReview(r.ticket_id, 'Rule switch-off drafted');
}

/* An old one-to-one match is undone by its id; a match made with the new matching by its match id. */
async function bfUnmatch(id, matchId) {
  const reason = await askText('Why should this match be undone? (at least 5 characters, kept in the history)', '', 'Draft un-match');
  if (reason === null || reason === undefined) return;
  if (String(reason).trim().length < 5) { notify('Give a reason of at least 5 characters.', true); return; }
  const r = matchId
    ? await api('/api/books/bank-matches/undo', {method: 'POST',
      body: JSON.stringify({match_id: Number(matchId), reason: String(reason).trim(), request_key: bfKey()})})
    : await api('/api/books/bank-unreconcile', {method: 'POST',
      body: JSON.stringify({reconciliation_id: Number(id), reason: String(reason).trim(), request_key: bfKey()})});
  notify('Un-match sent for approval. The match stays until it is approved. Find it in Inbox → Waiting.');
  bfReview(r.ticket_id, 'Un-match drafted');
  refresh();
}

document.addEventListener('click', e => {
  const t = e.target.closest('[data-bf]');
  if (!t || state.view !== 'bankfeed') return;
  const action = t.dataset.bf;
  if (action === 'record-expense') {
    const line = (state.bf.feed?.uncategorised || []).find(l => Number(l.id) === Number(t.dataset.line));
    if (line && typeof openMoneyEntry === 'function') {
      const bank = bfBank();
      if (!bank?.gl_account_id || !state.bf.entityId) { notify('Choose a company and bank account first.', true); return; }
      const projectId = Number(line.rule_suggestion?.suggested_project_id || 0) || null;
      openMoneyEntry(projectId, {
        ...(projectId ? {project_id: String(projectId)} : {}),
        date: line.booking_date || '',
        amount: (Math.abs(Number(line.signed_amount_paise || 0)) / 100).toFixed(2),
        // The bank's reference is not the supplier's invoice number: it goes in the note, with the bank's own words.
        note: [line.description, line.statement_reference].filter(Boolean).join(' · ').slice(0, 300),
        paid_through_id: String(bank.gl_account_id),
        expense_account_id: line.rule_suggestion?.suggested_account_id ? String(line.rule_suggestion.suggested_account_id) : '',
      }, {entityId: state.bf.entityId, bankId: bank.id});
    }
    return;
  }
  if (action === 'record-receipt') {
    // Money in: record it as a client payment on Receipts, with this deposit's details and this bank filled in.
    const line = (state.bf.feed?.uncategorised || []).find(l => Number(l.id) === Number(t.dataset.line));
    const bank = bfBank();
    if (line && typeof salesStartReceiptFromBank === 'function') {
      salesStartReceiptFromBank({
        companyId: state.bf.entityId,
        depositAccountId: bank?.gl_account_id ?? null,
        date: line.booking_date || '',
        amount: (Math.abs(Number(line.signed_amount_paise || 0)) / 100).toFixed(2),
        reference: String(line.statement_reference || '').slice(0, 120),
      });
    }
    return;
  }
  if (action === 'tab') { state.bf.tab = t.dataset.tab; bfSwitch(bfLoadTab); return; }
  if (action === 'way') { state.bf.way = t.dataset.way || ''; render(); return; }
  if (action === 'refresh') { bfReset(); bfSwitch(bfLoadTab); return; }
  if (action === 'toggle-import') {
    state.bf.importOpen = !state.bf.importOpen;
    if (state.bf.importOpen && !state.bf.docs) { bfSwitch(async () => { state.bf.docs = await api('/api/documents'); }); return; }
    render();
    return;
  }
  if (action === 'import') { bfSwitch(bfDraftImport); return; }
  if (action === 'match') { bfSwitch(bfDraftMatches); return; }
  if (action === 'rule-open') { state.bf.ruleFor = Number(t.dataset.line); state.bf.otherFor = null; render(); return; }
  if (action === 'other-open') { Object.assign(state.bf, {otherFor: Number(t.dataset.line), otherAs: null, ruleFor: null, openLine: Number(t.dataset.line)}); render(); return; }
  if (action === 'other-cancel') { state.bf.otherFor = null; render(); return; }
  if (action === 'rule-cancel') { state.bf.ruleFor = null; render(); return; }
  if (action === 'unmatch') { bfSwitch(() => bfUnmatch(t.dataset.id, t.dataset.match)); return; }
  if (action === 'rule-stop') { bfSwitch(() => bfStopRule(t.dataset.id, t.dataset.text)); }
});

document.addEventListener('change', e => {
  if (state.view !== 'bankfeed') return;
  const t = e.target;
  if (t.id === 'bfCompany') {
    state.bf.entityId = Number(t.value);
    state.bf.bankId = bfBanks()[0]?.id || null;
    bfReset();
    bfSwitch(bfLoadTab);
    return;
  }
  if (t.dataset?.bfOther !== undefined) { state.bf.otherAs = t.value; render(); return; }
  if (t.id === 'bfBrsAsOf') { state.bf.brsAsOf = String(t.value || ''); state.bf.brs = null; bfSwitch(bfLoadTab); return; }
  if (t.id === 'bfEvidence') { state.bf.evidenceId = t.value === BF_THIS_FILE ? BF_THIS_FILE : Number(t.value) || null; return; }
  if (t.id === 'bfBank') { state.bf.bankId = Number(t.value); bfReset(); bfSwitch(bfLoadTab); return; }
  if (t.dataset && t.dataset.bf === 'pick') {
    bfTogglePick(Number(t.dataset.line), String(t.dataset.journal).split(',').map(Number), t.checked);
    render();
    return;
  }
  if (t.dataset?.bfColumn && state.bf.csv) {
    state.bf.csv.columns[t.dataset.bfColumn] = t.value;
    const submit = document.querySelector('[data-bf="import"]');
    if (submit) submit.disabled = !state.bf.evidenceId || !bfColumnsReady(state.bf.csv.columns);
    return;
  }
  if (t.id === 'bfCsvFile' && t.files && t.files[0]) {
    const file = t.files[0];
    const session = state.session, bank = state.bf.bankId, selection = Symbol();
    Object.assign(state.bf, {csv: null, csvSelection: selection});
    render();
    const read = new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(',')[1] || ''); r.onerror = bad; r.readAsDataURL(file); });
    Promise.all([file.text(), read]).then(async ([text, base64]) => {
      const inspection = await api(`/api/books/bank-feed/${Number(bank)}/import-csv`, {
        method: 'POST', body: JSON.stringify({csv_text: text, inspect_only: true}),
      });
      if (state.session !== session || state.bf.bankId !== bank || state.bf.csvSelection !== selection) return;
      const columns = bfRememberedColumns(bank, inspection);
      const balance = inspection.suggested_columns.balance;    // choices saved before the balance could be read
      state.bf.csv = {name: file.name, text, base64, requestId: `form-${bfKey().replace(/[^0-9a-f]/g, '').padEnd(32, '0').slice(0, 32)}`, ...inspection,
        columns: balance && !Object.values(columns).includes(balance) ? {balance, ...columns} : columns};
      render();
    }).catch(error => {
      if (state.session === session && state.bf.bankId === bank && state.bf.csvSelection === selection) {
        notify(error.message || 'That file could not be read. Save it again as CSV and retry.', true);
      }
    });
  }
});

document.addEventListener('input', e => {
  if (e.target.id !== 'bfSearch') return;
  state.bf.q = e.target.value;
  const at = e.target.selectionStart;
  render();
  const box = document.getElementById('bfSearch');
  if (box) { box.focus(); box.setSelectionRange(at, at); }
});
/* One line open at a time, and it stays open when the list is drawn again. */
document.addEventListener('toggle', e => {
  const id = Number(e.target.dataset?.bfLine);
  if (!id || state.view !== 'bankfeed') return;
  if (!e.target.open) { if (state.bf.openLine === id) state.bf.openLine = null; return; }
  state.bf.openLine = id;
  document.querySelectorAll('details[data-bf-line][open]').forEach(d => { if (d !== e.target) d.open = false; });
}, true);

document.addEventListener('submit', e => {
  const form = e.target.closest('[data-bf="rule-form"]');
  if (!form) return;
  e.preventDefault();
  bfSwitch(() => bfDraftRule(form));
});

const _bfRender = render;
render = function () {
  if (state.view !== 'bankfeed') { _bfRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = bfView();
  $('breadcrumb').textContent = 'Bank feed';
  if (typeof gkHubBar === 'function') gkHubBar();
};

/* An approval anywhere reloads the app; the open bank list is then asked for again. */
const _bfRefresh = refresh;
refresh = function () {
  const done = _bfRefresh.apply(this, arguments);
  if (state.view === 'bankfeed' && state.bf.home) Promise.resolve(done).then(bfLoadTab).then(render).catch(() => {});
  return done;
};

const _bfSwitchView = switchView;
switchView = function (view) {
  if (view === 'bankfeed') { state.bf.home = null; bfReset(); }
  return _bfSwitchView(view);
};
