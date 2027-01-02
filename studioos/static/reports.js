'use strict';
const rpDay = typeof dayText === 'function' ? dayText : day => String(day ?? '');   // dates as people read them (app.js)
/* StudioOS M3 Financial Reports (Profit & Loss, Balance Sheet, Cash Flow, Budget vs. Actual)
   and Tax Helper, Recurring Templates (draft-only), and Account Budgets screens.
   Strict CSP: zero inline styles or handlers. Owner & accounts only. */

Object.assign(state, {
  rp: {
    opts: null, entityId: null, projectId: '', dateFrom: '', dateTo: '',
    month: (typeof localMonthIso === 'function' ? localMonthIso() : new Date().toISOString().slice(0, 7)),
    tab: 'pnl', data: null, loading: false, reportLoading: false, reportSeq: 0,
    taxPreview: null, recurring: [],
  },
});

const RP_ROLES = ['admin', 'accounts'];
const RP_EVENT_LABELS = {
  direct_expense: 'Direct expense',
  expense: 'Expense',
  vendor_payment: 'Supplier payment',
  supplier_payment: 'Supplier payment',
  supplier_advance: 'Supplier advance',
  client_receipt: 'Client payment received',
  client_advance: 'Client retainer received',
  bank_transfer: 'Bank / cash transfer',
  manual_journal: 'Manual journal adjustment',
  expense: 'Expense',
  petty_cash_topup: 'Petty cash top-up',
  staff_reimbursement: 'Staff reimbursement',
};

function rpEventLabel(raw) {
  const k = String(raw || '').trim().toLowerCase();
  if (RP_EVENT_LABELS[k]) return RP_EVENT_LABELS[k];
  const spaced = k.replace(/_/g, ' ');
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : 'Other activity';
}

// The studio's day (app.js); when this page runs alone, the browser's own local day, never the UTC day.
function rpToday() {
  if (typeof localTodayIso === 'function') return localTodayIso();
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function rpFiscalYear(isoDate) {
  const s = String(isoDate || '').trim();
  const m = /^(\d{4})-(\d{2})/.exec(s);
  const t = rpToday().split('-').map(Number);   // the studio's day when no date is given
  const y = m ? Number(m[1]) : t[0];
  const mo = m ? Number(m[2]) : t[1];
  const start = mo >= 4 ? y : y - 1;
  return `${start}-${String((start + 1) % 100).padStart(2, '0')}`;
}

function rpStateOptions(selectedCode) {
  // No state is assumed: with none saved the list opens on "Choose the state" (it used to pick Karnataka, 29).
  const states = typeof SALES_STATES !== 'undefined' ? SALES_STATES : {};
  const sel = String(selectedCode || '');
  return (sel ? '' : '<option value="" selected>Choose the state</option>') + Object.entries(states).sort((a, b) => a[1].localeCompare(b[1]))
    .map(([code, name]) => `<option value="${esc(code)}"${code === sel ? ' selected' : ''}>${esc(name)} (${esc(code)})</option>`).join('');
}

const RP_NAMES = [['pnl', 'Profit & Loss'], ['bs', 'Balance Sheet'], ['tb', 'Trial Balance'], ['proj', 'Project Profit'], ['cf', 'Cash Flow'], ['ar', 'Clients owe (ageing)'], ['ap', 'You owe (ageing)'], ['sbc', 'Sales by client'], ['pbs', 'Purchases by supplier'], ['gstr1', 'GSTR-1'], ['gstr3b', 'GSTR-3B'], ['tds', 'TDS Register'], ['bva', 'Budget vs. Actual']];
const RP_REPORT_PATHS = {
  pnl: '/api/books/reports/pnl',
  bs: '/api/books/reports/balance-sheet',
  tb: '/api/books/reports/trial-balance',
  proj: '/api/books/reports/project-profitability',
  cf: '/api/books/reports/cash-flow',
  ar: '/api/books/reports/ar-ageing',
  ap: '/api/books/reports/ap-ageing',
  sbc: '/api/books/reports/sales-by-client',
  pbs: '/api/books/reports/purchases-by-supplier',
  gstr1: '/api/books/reports/gstr1',
  gstr3b: '/api/books/reports/gstr3b',
  tds: '/api/books/reports/tds-register',
  bva: '/api/books/reports/budget-vs-actual',
};

function rpReportFilters(tab) {
  const {entityId, projectId, dateFrom, dateTo, month} = state.rp;
  const query = new URLSearchParams({entity_id: String(entityId)});
  if (tab === 'bva') {
    query.set('year_month', month || (typeof localMonthIso === 'function' ? localMonthIso() : new Date().toISOString().slice(0, 7)));
  } else if (tab === 'bs' || tab === 'ar' || tab === 'ap') {
    if (dateTo) query.set('as_of', dateTo);
  } else {
    if ((tab === 'pnl' || tab === 'cf') && projectId) query.set('project_id', projectId);
    if (dateFrom) query.set('date_from', dateFrom);
    if (dateTo) query.set('date_to', dateTo);
  }
  return query;
}

function rpDateRangePreset(preset, todayIso) {
  const base = /^\d{4}-\d{2}-\d{2}$/.test(String(todayIso || '')) ? todayIso : rpToday();
  const [y, m] = base.split('-').map(Number);
  const pad = n => String(n).padStart(2, '0');
  const lastDay = (yr, mo) => `${yr}-${pad(mo)}-${pad(new Date(Date.UTC(yr, mo, 0)).getUTCDate())}`;
  if (preset === 'this_month') return [`${y}-${pad(m)}-01`, base];
  if (preset === 'last_month') {
    const pm = m === 1 ? 12 : m - 1, py = m === 1 ? y - 1 : y;
    return [`${py}-${pad(pm)}-01`, lastDay(py, pm)];
  }
  if (preset === 'this_quarter') {
    const qStart = Math.floor((m - 1) / 3) * 3 + 1;
    return [`${y}-${pad(qStart)}-01`, base];
  }
  if (preset === 'this_fy') {
    const fyStart = m >= 4 ? y : y - 1;
    return [`${fyStart}-04-01`, base];
  }
  if (preset === 'last_fy') {
    const fyStart = (m >= 4 ? y : y - 1) - 1;
    return [`${fyStart}-04-01`, `${fyStart + 1}-03-31`];
  }
  return ['', ''];
}

function rpCanShare() {
  const report = state.rp;
  return Boolean(report.data && !report.reportLoading && !report.reportError);
}

function rpExportLink(tab) {
  const url = rpExportUrl(tab);
  if (!url || !rpCanShare()) return '<button type="button" class="btn btn-secondary btn-sm" disabled>Export CSV</button>';
  return `<a id="rpCsvLink" class="btn btn-secondary btn-sm" href="${esc(url)}" download>Export CSV</a>`;
}

function rpExportUrl(tab) {
  const path = RP_REPORT_PATHS[tab];
  if (!state.rp.entityId || typeof path !== 'string') return '';
  const query = rpReportFilters(tab);
  query.set('kind', path.slice(path.lastIndexOf('/') + 1));
  return '/api/books/reports/export.csv?' + query.toString();
}

async function rpInit() {
  if (state.rp.loading) return;
  state.rp.loading = true;
  try {
    const [opts, rec] = await Promise.all([api('/api/sales/options'), api('/api/books/recurring')]);
    state.rp.opts = opts;
    state.rp.recurring = rec.entries || [];
    if (!state.rp.entityId && opts.companies.length) state.rp.entityId = opts.companies[0].id;
    if (opts.today) {
      state.rp.month = opts.today.slice(0, 7);
      if (!state.rp.dateFrom && !state.rp.dateTo) {
        const [fyFrom, fyTo] = rpDateRangePreset('this_fy', opts.today);
        state.rp.dateFrom = fyFrom;
        state.rp.dateTo = fyTo;
      }
    }
    await rpFetchReport();
  } catch (err) {
    if (!state.rp.opts || !state.rp.recurring) { loadFailed.add('reports'); loadFailedWhy = err.message; }
    else notify(err.message, true);
  } finally {
    state.rp.loading = false;
    render();
  }
}

async function rpFetchReport() {
  const report = state.rp;
  const tab = report.tab;
  const path = RP_REPORT_PATHS[tab];
  if (!report.entityId) return;
  if (typeof path !== 'string') throw new Error('Choose a report.');
  const seq = report.reportSeq = (report.reportSeq || 0) + 1;
  const isCurrent = () => state.rp === report && report.reportSeq === seq;
  report.reportLoading = true;
  report.reportError = null;
  report.data = null;
  rpPaintReport();
  const query = rpReportFilters(tab);
  try {
    const res = await api(`${path}?${query.toString()}`);
    if (isCurrent()) report.data = res;
  } catch (error) {
    if (isCurrent()) report.reportError = error.message || 'The report could not be loaded.';
  } finally {
    if (isCurrent()) {
      report.reportLoading = false;
      rpPaintReport();
    }
  }
}

function rpPaintReport() {
  if (state.view !== 'reports') return;
  const body = $('rpReportBody');
  if (body) {
    body.setAttribute('aria-busy', String(Boolean(state.rp.reportLoading)));
    body.innerHTML = rpBodyHtml();
  }
  if (typeof cxRefreshScreen === 'function') cxRefreshScreen();       // the report or its dates changed next to an open chat
  const csv = $('rpCsvAction');
  if (csv) csv.innerHTML = rpExportLink(state.rp.tab);
  const print = $('rpPrint');
  if (print) print.disabled = !rpCanShare();
}

const RP_DATE_INPUTS = {rpFrom: 'dateFrom', rpTo: 'dateTo', rpMonth: 'month'};

function rpDateError(message) {
  const report = state.rp;
  report.reportSeq += 1;
  report.reportLoading = false;
  report.data = null;
  report.reportError = message;
  rpPaintReport();
}

function rpApplyDates(force = false) {
  const dates = {};
  for (const [id, key] of Object.entries(RP_DATE_INPUTS)) {
    const control = $(id);
    if (!control) continue;
    dates[key] = control.value;
  }
  if (dates.dateFrom && dates.dateTo && dates.dateFrom > dates.dateTo) {
    rpDateError('From date must be on or before To date.');
    return;
  }
  for (const [id, key] of Object.entries(RP_DATE_INPUTS)) {
    const control = $(id);
    if (!control) continue;
    const shape = key === 'month' ? /^\d{4}-\d{2}$/ : /^\d{4}-\d{2}-\d{2}$/;
    if (control.validity.badInput || (control.value && !shape.test(control.value))) {
      rpDateError('Enter a complete date with a four-digit year.');
      return;
    }
  }
  if (!force && !state.rp.reportError && Object.entries(dates).every(([key, value]) => state.rp[key] === value)) return;
  Object.assign(state.rp, dates);
  if (dates.dateFrom !== undefined && $('rpTo')) $('rpTo').min = dates.dateFrom;
  return rpFetchReport();
}

function rpHasData(tab, data) {
  switch (tab) {
    case 'pnl': return Boolean(data.income?.length || data.expenses?.length);
    case 'bs': return Boolean(data.assets?.length || data.liabilities?.length || data.equity?.length);
    case 'cf': return Boolean(data.by_event?.length);
    case 'ar': return Boolean(data.by_client?.length);
    case 'ap': return Boolean(data.by_supplier?.length);
    case 'gstr1': return Boolean(data.b2b?.length || data.b2c?.length || data.credit_notes?.length);
    case 'gstr3b': return Boolean(data.has_activity);
    default: return Boolean(data.rows?.length);
  }
}

// Receivables (ar) or payables (ap) ageing: what is owed, by days past the due date, one row per client or supplier.
const RP_AGE_COLS = [['not_due', 'Not due yet'], ['current', '1-30 days late'], ['days_31_60', '31-60 days late'], ['days_61_90', '61-90 days late'], ['over_90', '90+ days late']];

function rpAgeingHtml(d, tab) {
  const isAr = tab === 'ar';
  const a = d.ageing || {};
  const list = (isAr ? d.by_client : d.by_supplier) || [];
  const total = isAr ? d.total_receivable_paise : d.total_payable_paise;
  const late = RP_AGE_COLS.slice(1).reduce((sum, [k]) => sum + Number(a[k] || 0), 0);
  const sum = k => list.reduce((s, x) => s + Number(x[k] || 0), 0);
  const nameCell = x => isAr
    ? (x.client_id ? `<button type="button" class="cx-link" data-rp-client="${Number(x.client_id)}">${esc(x.client_name)}</button>` : esc(x.client_name))
    : `<button type="button" class="cx-link" data-bk="party" data-id="${Number(x.supplier_id)}">${esc(x.supplier_name)}</button>`;
  const cells = x => RP_AGE_COLS.map(([k]) => `<td class="num">${esc(bkRs(x[k]))}</td>`).join('');
  const rows = list.map(x => `<tr><td>${nameCell(x)}</td>${cells(x)}<td class="num">${esc(bkRs(x.total_paise))}</td></tr>`).join('');
  const foot = `<tfoot><tr><th>Totals</th>${RP_AGE_COLS.map(([k]) => `<th class="num">${esc(bkRs(sum(k)))}</th>`).join('')}<th class="num">${esc(bkRs(sum('total_paise')))}</th></tr></tfoot>`;
  const tile = (value, label, alert = false) => `<div class="v-tile${alert ? ' is-alert' : ''}"><div class="v-tile-value">${esc(bkRs(value || 0))}</div><div class="v-tile-label">${esc(label)}</div></div>`;
  const tiles = `<div class="v-tiles">${tile(total, isAr ? 'Clients owe you' : 'Open supplier bills')}${tile(a.not_due, 'Not due yet')}${tile(late, 'Overdue', late > 0)}${tile(a.over_90, '90+ days late', Number(a.over_90 || 0) > 0)}</div>`;
  const heads = RP_AGE_COLS.map(([, l]) => `<th class="num">${esc(l)}</th>`).join('');
  const who = isAr ? 'Client' : 'Supplier';
  return tiles + (isAr ? '' : bkCreditBalanceHtml(total, d.available_supplier_credit_paise)) +
    (d.paid_ahead_paise ? `<p class="muted">${esc(bkRs(d.paid_ahead_paise))} was ${isAr ? 'received from clients' : 'paid to suppliers'} beyond their bills, in typed entries. The Balance Sheet takes it off this total.</p>` : '') + `<p class="muted">Aged from each ${isAr ? 'invoice' : 'bill'}'s due date (including separate retention dates), as of ${esc(rpDay(d.as_of || ''))}.</p>` +
    (rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>${who}</th>${heads}<th class="num">Total</th></tr></thead><tbody>${rows}</tbody>${foot}</table></div>`
      : `<p class="muted">No open ${isAr ? 'client invoices' : 'supplier bills'}.</p>`);
}

// Sales by client (sbc) or purchases by supplier (pbs): one row per party for documents dated in the range.
function rpPartyTotalsHtml(d, tab) {
  const isSales = tab === 'sbc';
  const cols = isSales
    ? [['invoice_count', 'Invoices', false], ['before_tax_paise', 'Before tax', true], ['tax_paise', 'Tax', true], ['total_paise', 'Invoiced', true],
       ['credit_notes_paise', 'Credit notes', true], ['net_paise', 'Net sales', true], ['owed_paise', 'Still owed', true]]
    : [['bill_count', 'Bills', false], ['billed_paise', 'Billed', true], ['supplier_credits_paise', 'Supplier credits', true],
       ['net_paise', 'Net purchases', true], ['owed_paise', 'Still owed', true]];
  const t = d.totals || {};
  const cell = (x, [k, , money]) => `<td class="num">${esc(money ? bkRs(x[k]) : String(Number(x[k] || 0)))}</td>`;
  const name = x => isSales
    ? `<button type="button" class="cx-link" data-rp-client="${Number(x.client_id)}">${esc(x.client_name)}</button>`
    : `<button type="button" class="cx-link" data-bk="party" data-id="${Number(x.supplier_id)}">${esc(x.supplier_name)}</button>`;
  const rows = (d.rows || []).map(x => `<tr><td>${name(x)}</td>${cols.map(c => cell(x, c)).join('')}</tr>`).join('');
  const foot = `<tfoot><tr><th>Totals</th>${cols.map(([k, , money]) => `<th class="num">${esc(money ? bkRs(t[k]) : String(Number(t[k] || 0)))}</th>`).join('')}</tr></tfoot>`;
  const tile = (value, label) => `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(value || 0))}</div><div class="v-tile-label">${esc(label)}</div></div>`;
  const tiles = `<div class="v-tiles">${tile(t.net_paise, isSales ? 'Net sales' : 'Net purchases')}${tile(isSales ? t.credit_notes_paise : t.supplier_credits_paise, isSales ? 'Credit notes' : 'Supplier credits')}${tile(t.owed_paise, 'Still owed on these')}</div>`;
  const range = d.date_from || d.date_to ? `from ${esc(d.date_from ? rpDay(d.date_from) : 'the start')} to ${esc(d.date_to ? rpDay(d.date_to) : 'today')}` : 'for all dates';
  return tiles + `<p class="muted">${isSales ? 'Invoices' : 'Bills'} dated ${range}, less ${isSales ? 'credit notes' : 'supplier credits'} in the same dates. Reversed documents are left out.</p>` +
    `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>${isSales ? 'Client' : 'Supplier'}</th>${cols.map(([, l]) => `<th class="num">${esc(l)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody>${foot}</table></div>`;
}

function rpBodyHtml() {
  if (state.rp.reportLoading) return '<div class="loading" role="status">Loading report…</div>';
  if (state.rp.reportError) return `<p class="notice fail" role="alert">${esc(state.rp.reportError)}</p>`;
  const d = state.rp.data;
  if (!d) return '<p class="muted">Select a company to load this report.</p>';
  if (state.rp.tab !== 'bva' && !rpHasData(state.rp.tab, d)) {
    return '<p class="muted">No data for these dates.</p>';
  }
  const accLink = x => {
    const id = Number(x.account_id ?? x.id);
    const label = esc(accountName(x));
    return id ? `<button type="button" class="cx-link" data-rp-ledger="${id}">${label}</button>` : label;
  };
  if (state.rp.tab === 'pnl') {
    const mk = rows => (rows || []).map(x => `<tr><td>${accLink(x)}</td><td class="num">${esc(bkRs(x.amount_paise))}</td></tr>`).join('');
    const incRows = mk(d.income), cogsRows = mk(d.cogs), opexRows = mk(d.operating_expenses);
    return `<p class="muted">${pill('Basis: Accrual', '')}</p><div class="v-tiles">` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.total_income_paise))}</div><div class="v-tile-label">Total Income</div></div>` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.total_cogs_paise || 0))}</div><div class="v-tile-label">Cost of Goods Sold</div></div>` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.gross_profit_paise != null ? d.gross_profit_paise : d.total_income_paise))}</div><div class="v-tile-label">Gross Profit</div></div>` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.net_profit_paise))}</div><div class="v-tile-label">Net Profit</div></div></div>` +
      `<div class="w-sub">Income</div>${incRows ? `<div class="w-table-wrap"><table class="w-table"><tbody>${incRows}</tbody><tfoot><tr><th>Total Income</th><th class="num">${esc(bkRs(d.total_income_paise))}</th></tr></tfoot></table></div>` : '<p class="muted">No posted income.</p>'}` +
      `<div class="w-sub">Cost of Goods Sold</div>${cogsRows ? `<div class="w-table-wrap"><table class="w-table"><tbody>${cogsRows}</tbody><tfoot><tr><th>Total COGS</th><th class="num">${esc(bkRs(d.total_cogs_paise || 0))}</th></tr></tfoot></table></div>` : '<p class="muted">No posted COGS.</p>'}` +
      `<div class="w-sub">Operating Expenses</div>${opexRows ? `<div class="w-table-wrap"><table class="w-table"><tbody>${opexRows}</tbody><tfoot><tr><th>Total Operating Expenses</th><th class="num">${esc(bkRs((d.total_expense_paise || 0) - (d.total_cogs_paise || 0)))}</th></tr></tfoot></table></div>` : '<p class="muted">No posted operating expenses.</p>'}`;
  }
  if (state.rp.tab === 'bs') {
    const secGrouped = (title, groups, fallback) => {
      if (groups && groups.length) {
        return `<div class="w-sub">${esc(title)}</div>` + groups.map(g =>
          `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>${esc(g.label)}</th><th class="num">${esc(bkRs(g.total_paise))}</th></tr></thead><tbody>` +
          g.accounts.map(x => `<tr><td>${accLink(x)}</td><td class="num">${esc(bkRs(x.amount_paise))}</td></tr>`).join('') + `</tbody></table></div>`
        ).join('');
      }
      return `<div class="w-sub">${esc(title)}</div>` +
        (fallback.length ? `<div class="w-table-wrap"><table class="w-table"><tbody>${fallback.map(x => `<tr><td>${accLink(x)}</td><td class="num">${esc(bkRs(x.amount_paise))}</td></tr>`).join('')}</tbody></table></div>` : '<p class="muted">None.</p>');
    };
    const badge = d.balanced ? pill('Balanced', 'good') : pill('Out of balance', 'critical');
    return `<div class="money-summary-bar"><span>${badge} ${pill('Basis: Accrual', '')} <strong>Assets</strong> ${esc(bkRs(d.total_assets_paise))} · <strong>Liabilities</strong> ${esc(bkRs(d.total_liabilities_paise))} · <strong>Equity + Net Profit</strong> ${esc(bkRs((d.total_equity_paise || 0) + (d.retained_net_profit_paise || 0)))}</span></div>` +
      secGrouped('Assets', d.assets_grouped, d.assets || []) +
      secGrouped('Liabilities', d.liabilities_grouped, d.liabilities || []) +
      secGrouped('Equity', d.equity_grouped, d.equity || []) +
      `<div class="w-table-wrap"><table class="w-table"><tbody>` +
      `<tr><td>Retained earnings (profit before ${esc(d.financial_year_start ? rpDay(d.financial_year_start) : 'this financial year')})</td><td class="num">${esc(bkRs(d.retained_earnings_paise || 0))}</td></tr>` +
      `<tr><td>Current year earnings</td><td class="num">${esc(bkRs(d.current_year_earnings_paise || 0))}</td></tr>` +
      `<tr><th>Total equity and earnings</th><th class="num">${esc(bkRs((d.total_equity_paise || 0) + (d.retained_net_profit_paise || 0)))}</th></tr>` +
      `</tbody></table></div>`;
  }
  if (state.rp.tab === 'tb') {
    const columns = [
      ['opening_debit_paise', 'Open Dr'], ['opening_credit_paise', 'Open Cr'],
      ['period_debit_paise', 'Period Dr'], ['period_credit_paise', 'Period Cr'],
      ['closing_debit_paise', 'Close Dr'], ['closing_credit_paise', 'Close Cr'],
    ];
    const cells = row => columns.map(([key]) => `<td class="num">${esc(bkRs(row[key]))}</td>`).join('');
    const rows = d.rows.map(row => `<tr><th scope="row">${accLink(row)}</th>${cells(row)}</tr>`).join('');
    const headings = columns.map(([, label]) => `<th scope="col" class="num">${label}</th>`).join('');
    const totals = d.totals ? `<tfoot><tr><th scope="row">Totals</th>${cells(d.totals)}</tr></tfoot>` : '';
    const badge = d.balanced ? pill('Balanced', 'good') : pill('Out of balance', 'critical');
    return `<p>${badge} ${pill('Basis: Accrual', '')}</p><div class="w-table-wrap"><table class="w-table">
      <thead><tr><th scope="col">Account</th>${headings}</tr></thead><tbody>${rows}</tbody>${totals}</table></div>`;
  }
  if (state.rp.tab === 'proj') {
    const list = d.rows || [];
    const sum = k => list.reduce((s, x) => s + Number(x[k] || 0), 0);
    const rows = list.map(x => `<tr><td>${esc(x.project_name)}</td><td class="num">${esc(bkRs(x.income_paise))}</td><td class="num">${esc(bkRs(x.cogs_paise))}</td><td class="num">${esc(bkRs(x.gross_profit_paise))}</td><td class="num">${esc(bkRs(x.operating_expense_paise))}</td><td class="num">${esc(bkRs(x.staff_time_paise || 0))}</td><td class="num">${esc(bkRs(x.net_profit_paise))}</td></tr>`).join('');
    const foot = `<tfoot><tr><th>Totals</th><th class="num">${esc(bkRs(sum('income_paise')))}</th><th class="num">${esc(bkRs(sum('cogs_paise')))}</th><th class="num">${esc(bkRs(sum('gross_profit_paise')))}</th><th class="num">${esc(bkRs(sum('operating_expense_paise')))}</th><th class="num">${esc(bkRs(sum('staff_time_paise')))}</th><th class="num">${esc(bkRs(sum('net_profit_paise')))}</th></tr></tfoot>`;
    return rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Project</th><th class="num">Income</th><th class="num">COGS</th><th class="num">Gross Profit</th><th class="num">OpEx</th><th class="num">Staff time</th><th class="num">Net Profit</th></tr></thead><tbody>${rows}</tbody>${foot}</table></div><p class="muted">Staff time is approved hours at each person's cost rate. Office / Overhead gives the same amount back, so the total matches the ledger.</p>` : '<p class="muted">No project entries.</p>';
  }
  if (state.rp.tab === 'ar' || state.rp.tab === 'ap') return rpAgeingHtml(d, state.rp.tab);
  if (state.rp.tab === 'sbc' || state.rp.tab === 'pbs') return rpPartyTotalsHtml(d, state.rp.tab);
  if (state.rp.tab === 'gstr1') {
    const t = d.totals || {};
    const table = (title, list, number, date) => `<div class="w-sub">${esc(title)}</div>` + ((list || []).length
      ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Number</th><th>Date</th><th>Client</th><th>GSTIN</th><th class="num">Taxable</th><th class="num">Total</th></tr></thead><tbody>${list.map(x =>
        `<tr><td>${esc(x[number])}</td><td>${esc(rpDay(x[date]))}</td><td>${esc(x.client_name)}</td><td>${esc(x.gstin || '—')}</td><td class="num">${esc(bkRs(x.taxable_paise))}</td><td class="num">${esc(bkRs(x.total_paise))}</td></tr>`).join('')}</tbody></table></div>`
      : '<p class="muted">None in these dates.</p>');
    return `<div class="money-summary-bar"><span>Taxable <strong>${esc(bkRs(t.taxable_paise || 0))}</strong> · GST <strong>${esc(bkRs(t.total_tax_paise || 0))}</strong> <span class="muted">(CGST ${esc(bkRs(t.cgst_paise || 0))}, SGST ${esc(bkRs(t.sgst_paise || 0))}, IGST ${esc(bkRs(t.igst_paise || 0))})</span></span></div>` +
      (d.typed_sales ? `<p class="muted">${esc(String(d.typed_sales))} ${Number(d.typed_sales) === 1 ? 'sale was' : 'sales were'} typed as a sentence and ${Number(d.typed_sales) === 1 ? 'has' : 'have'} no invoice number, place of supply or HSN code of ${Number(d.typed_sales) === 1 ? 'its' : 'their'} own. Check ${Number(d.typed_sales) === 1 ? 'it' : 'them'} with your CA before you file.</p>` : '') +
      table('To registered clients (B2B)', d.b2b, 'invoice_number', 'invoice_date') +
      table('To unregistered clients, other state, over ₹1 lakh (B2C Large)', d.b2cl, 'invoice_number', 'invoice_date') +
      table('To unregistered clients, all others (B2C Small)', [...(d.b2cs || []), ...(d.b2cs_notes || []).map(n => ({...n, invoice_number: `${n.note_number} (credit note)`, invoice_date: n.note_date,
        taxable_paise: -n.taxable_paise, total_paise: -n.total_paise}))], 'invoice_number', 'invoice_date') +
      ((d.b2cs_notes || []).length ? '<p class="muted">B2C Small is filed as one total. A credit note to an unregistered client comes off it.</p>' : '') +
      table('Credit notes to registered clients (CDNR)', d.cdnr, 'note_number', 'note_date') +
      table('Credit notes to unregistered clients (CDNUR)', d.cdnur, 'note_number', 'note_date') +
      `<div class="w-sub">HSN / SAC summary</div>` + ((d.hsn_summary || []).length
        ? (d.lines_without_hsn ? `<p class="muted">Some invoice lines have no HSN or SAC code. Add it on those invoices before you file.</p>` : '') +
          (d.credit_notes_without_hsn ? `<p class="muted">${esc(String(d.credit_notes_without_hsn))} credit note(s) are not on an invoice with a single HSN or SAC code, so they are not taken off this summary. Take them off by hand before you file.</p>` : '') +
          `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>HSN / SAC</th><th class="num">Rate</th><th class="num">Quantity</th><th class="num">Taxable</th><th class="num">CGST</th><th class="num">SGST</th><th class="num">IGST</th></tr></thead><tbody>${d.hsn_summary.map(x =>
            `<tr><td>${esc(x.sac_hsn || 'Not given')}</td><td class="num">${esc(String(x.tax_rate_bps / 100))}%</td><td class="num">${esc(String(x.quantity_milli / 1000))}</td><td class="num">${esc(bkRs(x.taxable_paise))}</td><td class="num">${esc(bkRs(x.cgst_paise))}</td><td class="num">${esc(bkRs(x.sgst_paise))}</td><td class="num">${esc(bkRs(x.igst_paise))}</td></tr>`).join('')}</tbody></table></div>`
        : '<p class="muted">None in these dates.</p>');
  }
  if (state.rp.tab === 'gstr3b') {
    const o = d.outward_tax || {}, i = d.eligible_itc || {};
    return `<div class="v-tiles"><div class="v-tile"><div class="v-tile-value">${esc(bkRs(o.total_paise || 0))}</div><div class="v-tile-label">Output GST</div></div><div class="v-tile"><div class="v-tile-value">${esc(bkRs(i.total_paise || 0))}</div><div class="v-tile-label">Eligible ITC</div></div><div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.net_payable_paise || 0))}</div><div class="v-tile-label">Net GST Payable</div></div><div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.itc_carry_forward_paise || 0))}</div><div class="v-tile-label">ITC Carry Forward</div></div></div>` +
      `<div class="w-table-wrap"><table class="w-table"><thead><tr><th></th><th class="num">CGST</th><th class="num">SGST</th><th class="num">IGST</th><th class="num">Total</th></tr></thead><tbody>` +
      [['Output GST (3.1)', o], ['Eligible ITC (4)', i]].map(([label, x]) =>
        `<tr><td>${esc(label)}</td><td class="num">${esc(bkRs(x.cgst_paise || 0))}</td><td class="num">${esc(bkRs(x.sgst_paise || 0))}</td><td class="num">${esc(bkRs(x.igst_paise || 0))}</td><td class="num">${esc(bkRs(x.total_paise || 0))}</td></tr>`).join('') +
      `</tbody></table></div>` +
      (d.gst_paid_paise ? `<p class="muted">GST paid or set off by journal in these dates: ${esc(bkRs(d.gst_paid_paise))}. It is a payment of tax already counted, so it is not in the figures above.</p>` : '');
  }
  if (state.rp.tab === 'tds') {
    const rows = (d.rows || []).map(x => `<tr><td>${esc(rpDay(x.bill_date))}</td><td>${esc(x.invoice_number)}</td><td>${esc(x.supplier_name)}</td><td><span class="code-mono">${esc(x.pan || 'Missing')}</span></td><td>${esc(x.tds_words || x.tds_section)}</td><td class="num">${esc(bkRs(x.taxable_paise))}</td><td class="num">${esc(bkRs(x.tds_paise))}</td></tr>`).join('');
    const noPan = d.suppliers_without_pan || [];
    return `<div class="money-summary-bar"><span>Total TDS Payable: <strong>${esc(bkRs(d.total_tds_paise || 0))}</strong></span></div>` +
      (noPan.length ? `<p class="muted">Add the PAN for ${esc(noPan.join(', '))}. The TDS return (Form 26Q) needs each supplier's PAN to credit the TDS to them.</p>` : '') +
      (rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Date</th><th>Invoice</th><th>Supplier</th><th>PAN</th><th>Section</th><th class="num">Taxable</th><th class="num">TDS</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="muted">No TDS deducted in this period.</p>');
  }
  if (state.rp.tab === 'cf') {
    const rows = (d.by_event || []).map(x => `<tr><td>${esc(x.label || rpEventLabel(x.event_type))}</td><td class="num">${esc(bkRs(x.net_paise))}</td></tr>`).join('');
    // Money moved between the studio's own bank and cash accounts is not money in or out, so it is left out here.
    return `<div class="v-tiles">` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.opening_cash_paise || 0))}</div><div class="v-tile-label">Cash at start</div></div>` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.inflow_paise))}</div><div class="v-tile-label">Money In</div></div>` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.outflow_paise))}</div><div class="v-tile-label">Money Out</div></div>` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(d.closing_cash_paise ?? d.net_cash_change_paise))}</div><div class="v-tile-label">Cash at end</div></div></div>` +
      '<p class="muted">Transfers between your own bank and cash accounts, and entries undone within these dates, are not counted as money in or out.</p>' +
      (rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Activity</th><th class="num">Net</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="muted">No bank or cash activity.</p>');
  }
  const rows = (d.rows || []).map(x => `<tr><td>${esc(x.code + ' ' + x.name)}</td><td class="num">${esc(bkRs(x.budget_paise))}</td><td class="num">${esc(bkRs(x.actual_paise))}</td>` +
    `<td class="num">${esc(bkRs(x.variance_paise))}</td><td>${pill(x.status || (x.over_budget ? 'Over budget' : 'On track'), x.over_budget ? 'critical' : x.status === 'Below target' ? 'warn' : 'good')}</td>` +
    // v88: take a month's budget off (Zoho lets you delete one); it only drafts an approval request.
    `<td><button type="button" class="btn btn-secondary btn-sm" data-rp-clear-budget="${Number(x.account_id)}" data-rp-budget-month="${esc(d.year_month || '')}" data-rp-budget-name="${esc(x.name)}">Remove</button></td></tr>`).join('');
  return rows
    ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Account</th><th class="num">Budget</th><th class="num">Actual</th><th class="num">Variance</th><th>Status</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>${rows}</tbody></table></div>`
    : '<p class="muted">No monthly account budgets set for this month.</p>';
}

function rpReportsView() {
  if (!RP_ROLES.includes(state.user?.role)) return head('Reports and tax', 'Financial reports are for the owner and accounts.');
  if (!state.rp.opts) {
    if (loadFailed.has('reports')) return head('Reports and tax', 'Profit & Loss, Balance Sheet, Trial Balance, Cash Flow, and Tax Reports.') + loadFailedBox();
    rpInit();
    return head('Reports and tax', 'Profit & Loss, Balance Sheet, Trial Balance, Cash Flow, and Tax Reports.') + (typeof uiLoading === 'function' ? uiLoading(4) : '<div class="loading">Loading…</div>');
  }
  const opts = state.rp.opts;
  const tab = state.rp.tab;
  const compOpts = opts.companies.map(c => `<option value="${Number(c.id)}"${c.id === state.rp.entityId ? ' selected' : ''}>${esc(c.name)}</option>`).join('') || '<option value="">No company set up yet</option>';
  const companyProjects = opts.projects.filter(p => !state.rp.entityId || Number(p.company_id) === Number(state.rp.entityId));
  const projOpts = '<option value="">All projects</option>' + companyProjects.map(p => `<option value="${Number(p.id)}"${String(p.id) === state.rp.projectId ? ' selected' : ''}>${esc(p.name)}</option>`).join('');
  const reports = RP_NAMES;
  const picker = `<select class="form-input report-picker" aria-label="Choose report" id="reportPicker">${reports.map(([k,label]) =>
    `<option value="${k}"${tab === k ? ' selected' : ''}>${esc(label)}</option>`).join('')}</select>`;
  const tabs = reports.map(([k, lbl]) => `<button type="button" role="tab" aria-selected="${tab === k}" class="sense-filter-pill${tab === k ? ' active' : ''}" data-rp="tab" data-tab="${k}">${esc(lbl)}</button>`).join('');
  const csvAction = rpExportLink(tab);
  const projectFilter = ['pnl', 'cf'].includes(tab);
  const scope = state.scope?.project_id && (!projectFilter || !state.rp.projectId)
    ? '<p class="muted">Company-wide report. The current project selection does not narrow this report.</p>' : '';
  const needsFrom = !['bs', 'ar', 'ap', 'bva'].includes(tab);
  const needsTo = tab !== 'bva';
  const presets = needsTo
    ? `<div class="row-actions section-gap" aria-label="Quick date ranges">` +
      [['this_month', 'This month'], ['last_month', 'Last month'], ['this_quarter', 'This quarter'], ['this_fy', 'This FY'], ['last_fy', 'Last FY'], ['all', 'All time']]
        .map(([k, l]) => `<button type="button" class="btn btn-secondary btn-sm" data-rp-preset="${k}">${esc(l)}</button>`).join(' ') + `</div>`
    : '';
  const filters = `<label class="g-field"><span>Company</span><select id="rpCompany" class="form-input">${compOpts}</select></label>` +
    (tab === 'pnl' || tab === 'cf' ? `<label class="g-field"><span>Project</span><select id="rpProject" class="form-input">${projOpts}</select></label>` : '') +
    (needsFrom ? `<label class="g-field"><span>From date</span><input type="date" id="rpFrom" class="form-input" max="9999-12-31" value="${esc(state.rp.dateFrom)}"></label>` : '') +
    (needsTo ? `<label class="g-field"><span>${['bs', 'ar', 'ap'].includes(tab) ? 'As of date' : 'To date'}</span><input type="date" id="rpTo" class="form-input"${needsFrom && state.rp.dateFrom ? ` min="${esc(state.rp.dateFrom)}"` : ''} max="9999-12-31" value="${esc(state.rp.dateTo)}"></label>` : '') +
    (tab === 'bva' ? `<label class="g-field"><span>Budget month</span><input type="month" id="rpMonth" class="form-input" value="${esc(state.rp.month)}"></label>` : '');

  return head('Reports and tax', 'Choose a report and period to review or export.') + picker +
    `<section class="panel section-gap"><div class="panel-body"><div class="g-form">${filters}</div>${scope}${presets}` +
    `<div class="money-toolbar section-gap"><div class="sense-filter-bar" role="tablist" aria-label="Report type">${tabs}</div>` +
    `<div class="money-utility-actions"><button type="button" class="btn btn-secondary btn-sm" data-rp="refresh">Refresh</button><span id="rpCsvAction">${csvAction}</span>` +
    `<button type="button" class="btn btn-secondary btn-sm" id="rpPrint" data-rp="print"${rpCanShare() ? '' : ' disabled'}>Print</button></div></div></div></section>` +
    `<section class="panel section-gap"><div class="panel-body" id="rpReportBody" aria-live="polite" aria-busy="${Boolean(state.rp.reportLoading)}">${rpBodyHtml()}</div></section>`;
}

/* A panel that opens on a click: the setup forms people change rarely stay folded so the page opens on the calculator
   and the repeating entries (it was about 500 words of open forms). The form stays in the page, so its loaders still run. */
function rpFoldOpen(title, sub) {
  return `<details class="panel section-gap rp-fold"><summary class="panel-head"><div><div class="panel-title">${esc(title)}</div><div class="panel-sub">${esc(sub)}</div></div></summary><div class="panel-body">`;
}

function rpTaxToolsView() {
  if (!RP_ROLES.includes(state.user?.role)) return head('Tax and recurring', 'For owner and accounts.');
  if (!state.rp.opts) {
    if (loadFailed.has('reports')) return head('Tax and recurring', 'Work out GST and TDS, repeat entries and set budgets.') + loadFailedBox();
    rpInit();
    return head('Tax and recurring', 'Work out GST and TDS, repeat entries and set budgets.') + (typeof uiLoading === 'function' ? uiLoading(4) : '<div class="loading">Loading…</div>');
  }
  const opts = state.rp.opts;
  const entId = state.rp.entityId || opts.companies[0]?.id;
  const activeCompany = opts.companies.find(c => c.id === entId) || opts.companies[0];
  const defaultState = activeCompany?.state_code || '';
  const defaultFy = rpFiscalYear(opts.today || (state.rp.month ? state.rp.month + '-01' : ''));
  const compOpts = opts.companies.map(c => `<option value="${Number(c.id)}"${c.id === entId ? ' selected' : ''}>${esc(c.name)}</option>`).join('') || '<option value="">No company set up yet</option>';

  const tp = state.rp.taxPreview;
  const tpHtml = tp
    ? `<div class="money-result-box"><div class="v-tiles"><div class="v-tile"><div class="v-tile-value">${esc(bkRs(tp.invoice_total_paise))}</div><div class="v-tile-label">Invoice Total (rounded)</div></div>` +
      `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(tp.gst.total_tax_paise))}</div><div class="v-tile-label">${tp.place_of_supply.supply_type === 'intra' ? 'CGST + SGST' : 'IGST'}</div></div>` +
      (tp.tds ? `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(tp.tds.tds_paise))}</div><div class="v-tile-label">TDS (${esc(tp.tds.section)})</div></div>` : '') +
      (tp.net_cash_settlement_paise != null ? `<div class="v-tile"><div class="v-tile-value">${esc(bkRs(tp.net_cash_settlement_paise))}</div><div class="v-tile-label">Net Cash Settlement</div></div>` : '') +
      `</div><p class="muted">${esc(tp.place_of_supply.rule)}${tp.itc ? ' · ' + esc(tp.itc.reason) : ''}</p>${tp.tds && !tp.tds.tds_paise ? `<p>${esc(tp.tds.reason)}</p>` : ''}</div>`
    : '';

  const recRows = (state.rp.recurring || []).map(r => `<tr><td><strong>${esc(r.title)}</strong></td><td>${esc({direct_bill: 'Supplier bill', sales_invoice: 'Client invoice', manual_journal: 'Journal entry', expense: 'Expense'}[r.entry_kind] || rpEventLabel(r.entry_kind))}</td><td>${esc({monthly: 'Every month', quarterly: 'Every 3 months', yearly: 'Every year'}[r.cadence] || r.cadence)}</td><td>${esc(rpDay(r.next_run_date))}</td>` +
    `<td><div class="money-row-actions">${r.due === false ? `<span class="muted">Due on ${esc(rpDay(r.next_run_date))}</span>` : `<button type="button" class="btn btn-secondary btn-sm" data-rp="gen-rec" data-id="${Number(r.id)}">Generate Draft</button>`}` +
    `<button type="button" class="btn btn-secondary btn-sm" data-rp="stop-rec" data-id="${Number(r.id)}" data-title="${esc(r.title)}">Stop</button></div></td></tr>`).join('');

  const calc = state.rp.taxCalc || {};   // what was typed last: Calculate draws the screen again and must not put other numbers back
  return head('Tax and recurring', 'Work out GST and TDS, repeat entries and set budgets.') +
    `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">GST and TDS calculator</div><div class="panel-sub">A preview only; nothing is saved.</div></div></div><div class="panel-body">` +
    `<form id="rpTaxCalcForm"><fieldset class="form-section"><legend>Amount</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Amount before tax (₹)</span><input name="taxable" class="form-input" inputmode="decimal" required value="${esc(calc.taxable ?? '100000.00')}"></label>` +
    `<label class="g-field"><span>Service or goods code (SAC or HSN)</span><input name="sac_hsn" class="form-input" value="${esc(calc.sac_hsn ?? '998391')}"></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>Place of supply</legend><div class="form-section-body"><label class="g-field"><span>Your firm's state</span><select name="firm_state" class="form-input">${rpStateOptions(calc.firm_state || defaultState)}</select></label>` +
    `<label class="g-field"><span>State where the work is</span><select name="site_state" class="form-input">${rpStateOptions(calc.site_state || defaultState)}</select></label>` +
    `<label class="g-field"><span>GST rate</span><select name="gst_bps" class="form-input">${gstRateOptions(calc.gst_bps === undefined ? defaultGstRateBps() : Number(calc.gst_bps))}</select></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>Tax rules</legend><div class="form-section-body"><label class="g-field"><span>Kind of TDS (optional)</span><select name="tds_sec" class="form-input">${tdsSectionOptions(calc.tds_sec || '', true)}</select></label>` +
    `<label class="g-field"><span>Supplier type (contractor TDS)</span><select name="vendor_entity_type" class="form-input"><option value="company">Company / Firm (2%)</option><option value="individual"${calc.vendor_entity_type === 'individual' ? ' selected' : ''}>Individual / HUF (1%)</option></select></label>` +
    `</div></fieldset><div class="section-gap"><button type="submit" class="btn btn-primary">Calculate</button></div></form><div class="section-gap">${tpHtml}</div></div></section>` +
    rpFoldOpen('Company GST and TDS details', 'Set once; changes go for approval.') +
    `<form id="rpTaxSettingForm" data-request-key="${esc(formRequestKey())}"><div class="g-form">` +
    `<label class="g-field"><span>Company</span><select name="entity_id" class="form-input" required>${compOpts}</select></label>` +
    `<label class="g-field"><span>GSTIN</span><input name="gstin" class="form-input" maxlength="15" placeholder="29ABCDE1234F1ZW" value="${esc(activeCompany?.gstin || '')}"></label>` +
    `<label class="g-field"><span>State</span><select name="state_code" class="form-input" required>${rpStateOptions(defaultState)}</select></label>` +
    `<label class="g-field"><span>Do you deduct TDS?</span><select name="tds_active" class="form-input"><option value="false"${!activeCompany?.tds_deductor_active ? ' selected' : ''}>No (under threshold)</option><option value="true"${activeCompany?.tds_deductor_active ? ' selected' : ''}>Yes</option></select></label>` +
    `</div><div class="section-gap"><button type="submit" class="btn btn-primary">Send settings for approval</button></div></form></div></details>` +
    `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Repeating entries</div><div class="panel-sub">Each becomes a draft for approval on its date.</div></div></div><div class="panel-body">` +
    (recRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Title</th><th>Type</th><th>How often</th><th>Next run</th><th>Action</th></tr></thead><tbody>${recRows}</tbody></table></div>` : '<p class="muted">No repeating entries yet.</p>') +
    `<details class="rp-more money-form-divider"${recRows ? '' : ' open'}><summary>New repeating entry</summary>` +
    `<form id="rpRecurringForm" data-request-key="${esc(formRequestKey())}"><fieldset class="form-section"><legend>What to repeat</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Company</span><select name="entity_id" class="form-input" required>${compOpts}</select></label>` +
    `<label class="g-field"><span>Title</span><input name="title" class="form-input" required minlength="2" maxlength="120" placeholder="e.g. Monthly office rent"></label>` +
    `<label class="g-field"><span>Entry type</span><select name="entry_kind" class="form-input" required><option value="direct_bill">Supplier bill</option><option value="sales_invoice">Client invoice</option><option value="manual_journal">Manual journal</option><option value="expense">Expense</option></select></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>When</legend><div class="form-section-body"><label class="g-field"><span>How often</span><select name="cadence" class="form-input" required><option value="monthly">Monthly</option><option value="quarterly">Quarterly</option><option value="yearly">Yearly</option></select></label>` +
    `<label class="g-field"><span>First draft date</span><input type="date" name="next_run_date" class="form-input" required value="${esc(localTodayIso())}"></label>` +
    `<label class="g-field"><span>Repeat this saved entry</span><select name="copy_from_id" class="form-input" data-find required><option value="">Loading…</option></select></label>` +
    `</div></fieldset><p class="muted">Each draft copies that entry's lines and tax.</p>` +
    `<div class="section-gap"><button type="submit" class="btn btn-primary">Send repeating entry for approval</button></div></form></details>` +
    `</div></section>` +
    rpFoldOpen('Monthly account budget', 'A spending target for one account in one month.') +
    `<form id="rpBudgetForm" data-request-key="${esc(formRequestKey())}"><fieldset class="form-section"><legend>Which account</legend><div class="form-section-body">` +
    `<label class="g-field"><span>Company</span><select name="entity_id" class="form-input" required>${compOpts}</select></label>` +
    `<label class="g-field"><span>Account</span><select name="account_id" class="form-input" data-find required disabled><option value="">Loading accounts…</option></select></label>` +
    `</div></fieldset><fieldset class="form-section"><legend>Budget</legend><div class="form-section-body"><label class="g-field"><span>Financial year</span><input name="fiscal_year" class="form-input" required value="${esc(defaultFy)}"></label>` +
    `<label class="g-field"><span>Month</span><input type="month" name="year_month" class="form-input" required value="${esc(state.rp.month)}"></label>` +
    `<label class="g-field"><span>Monthly budget (₹)</span><input name="budget" class="form-input" inputmode="decimal" required placeholder="50000.00"></label>` +
    `<label class="g-field"><span>Note</span><input name="note" class="form-input" maxlength="250" placeholder="Optional note"></label>` +
    `</div></fieldset><div class="section-gap"><button type="submit" class="btn btn-primary" disabled>Send budget for approval</button></div></form></div></details>`;
}

const rpBudgetRequests = new WeakMap();

async function rpLoadBudgetAccounts(form) {
  const entityId = Number(form.elements.entity_id.value);
  const picker = form.elements.account_id;
  const submit = form.querySelector('button[type="submit"]');
  const request = Symbol();
  rpBudgetRequests.set(form, request);
  const isCurrent = () => form.isConnected && rpBudgetRequests.get(form) === request;
  picker.disabled = true;
  submit.disabled = true;
  picker.innerHTML = entityId
    ? '<option value="">Loading accounts…</option>'
    : '<option value="">Set up a company first</option>';
  if (!entityId) return;
  try {
    const chart = await api(`/api/finance-ledger/chart/${entityId}`);
    if (!isCurrent()) return;
    const accounts = chart.accounts.filter(account => account.active && account.postable);
    const choices = accounts.map(account => `<option value="${Number(account.id)}">${esc(accountName(account))}</option>`);
    picker.innerHTML = accounts.length
      ? '<option value="">Choose an account</option>' + choices.join('')
      : '<option value="">No active posting accounts</option>';
    picker.disabled = submit.disabled = !accounts.length;
  } catch (error) {
    if (!isCurrent()) return;
    picker.innerHTML = '<option value="">Accounts could not be loaded</option>';
    notify(error.message, true);
  }
}

const rpRecurringRequests = new WeakMap();
async function rpLoadRecurringSources(form) {
  const entityId = Number(form.elements.entity_id.value);
  const kind = form.elements.entry_kind.value;
  const picker = form.elements.copy_from_id;
  const submit = form.querySelector('button[type="submit"]');
  const request = Symbol();
  rpRecurringRequests.set(form, request);
  const isCurrent = () => form.isConnected && rpRecurringRequests.get(form) === request;
  picker.disabled = true;
  submit.disabled = true;
  picker.innerHTML = entityId
    ? '<option value="">Loading saved entries…</option>'
    : '<option value="">Set up a company first</option>';
  if (!entityId) return;
  try {
    const res = await api(`/api/books/recurring/sources?entity_id=${entityId}&entry_kind=${encodeURIComponent(kind)}`);
    if (!isCurrent()) return;
    const sources = res.sources || [];
    picker.innerHTML = sources.length
      ? '<option value="">Choose the entry to repeat</option>' + sources.map(src => `<option value="${Number(src.id)}">${esc(src.label)}</option>`).join('')
      : '<option value="">Save one of these first, then repeat it here</option>';
    picker.disabled = submit.disabled = !sources.length;
  } catch (error) {
    if (!isCurrent()) return;
    picker.innerHTML = '<option value="">Saved entries could not be loaded</option>';
    notify(error.message, true);
  }
}

const RP_VIEWS = {reports: ['Reports and tax', rpReportsView], taxtools: ['Tax and recurring', rpTaxToolsView]};
const _rpRender = render;
render = function () {
  const v = RP_VIEWS[state.view];
  if (!v) { _rpRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = v[1]().replace(/STUDIOOS \/ [A-Z]+/, 'STUDIOOS / ' + v[0].toUpperCase());
  // Item list, Fixed assets and the other Books tools open on this screen but are pages of their own.
  $('breadcrumb').textContent = (state.view === 'reports' && typeof BM_PAGES === 'object' && BM_PAGES[state.bm?.page]?.[0]) || v[0];
  const budgetForm = $('rpBudgetForm');
  if (budgetForm) rpLoadBudgetAccounts(budgetForm);
  const recurringForm = $('rpRecurringForm');
  if (recurringForm) rpLoadRecurringSources(recurringForm);
};

document.addEventListener('click', async e => {
  const ledgerBtn = e.target.closest('[data-rp-ledger]');
  if (ledgerBtn && state.rp.entityId) {
    const accId = Number(ledgerBtn.dataset.rpLedger);
    try {
      const r = await api(`/api/finance-ledger/general-ledger/${Number(state.rp.entityId)}/${accId}`);
      state.coaEntity = Number(state.rp.entityId);
      state.coaLedger = r;
      state.coaLedgerFrom = state.rp.dateFrom || '';
      state.coaLedgerTo = state.rp.dateTo || '';
      switchView('chart');
    } catch (err) { notify(err.message, true); }
    return;
  }
  const clientBtn = e.target.closest('[data-rp-client]');
  if (clientBtn && typeof salesBook === 'function') {
    const sb = salesBook();
    sb.companyId = Number(state.rp.entityId) || sb.companyId;
    sb.clientId = Number(clientBtn.dataset.rpClient);
    sb.statement = null;
    switchView('receipts');
    return;
  }
  const clearBudget = e.target.closest('[data-rp-clear-budget]');
  if (clearBudget && state.rp.entityId) {
    const name = clearBudget.dataset.rpBudgetName;
    const month = clearBudget.dataset.rpBudgetMonth;
    const reason = `Removed the ${month} budget for ${name} from the budget report`;
    clearBudget.disabled = true;
    try {
      const res = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: 'finance_clear_account_budget',
        evidence: 'Budget removed from the budget report', data: {entity_id: Number(state.rp.entityId),
          account_id: Number(clearBudget.dataset.rpClearBudget), year_month: month, reason}})});
      notify(`Budget removal sent for approval (change request #${res.ticket_id}).`);
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(res.ticket_id, 'Budget removal ready to check');
    } catch (err) { notify(err.message, true); clearBudget.disabled = false; }
    return;
  }
  const presetBtn = e.target.closest('[data-rp-preset]');
  if (presetBtn) {
    const [from, to] = rpDateRangePreset(presetBtn.dataset.rpPreset, state.rp.opts?.today);
    state.rp.dateFrom = from;
    state.rp.dateTo = to;
    render();
    await rpFetchReport();
    return;
  }
  const tabBtn = e.target.closest('[data-rp="tab"]');
  if (tabBtn) {
    state.rp.tab = tabBtn.dataset.tab;
    render();
    await rpFetchReport();
    return;
  }
  if (e.target.closest('[data-rp="refresh"]')) {
    await rpApplyDates(true);
    return;
  }
  if (e.target.closest('[data-rp="print"]')) {
    if (rpCanShare()) window.print();
    return;
  }
  // Zoho's "Stop" on a recurring profile: once approved the template makes no more drafts. Drafts already made stay.
  const stopRec = e.target.closest('[data-rp="stop-rec"]');
  if (stopRec) {
    const reason = await askText(`Stop recurring template "${stopRec.dataset.title || ''}"? Once approved it makes no new drafts; drafts it already made are not touched. Reason (optional):`, '', 'Draft stop');
    if (reason === null || reason === undefined) return;
    stopRec.disabled = true;
    try {
      const res = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: 'finance_stop_recurring_entry',
        data: {recurring_entry_id: Number(stopRec.dataset.id), reason: String(reason).trim()}, evidence: 'Stop a recurring template from Tax and recurring'})});
      notify(`Stop sent for approval as change request #${res.ticket_id}. The template keeps running until it is approved.`);
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(res.ticket_id, 'Stop ready to check');
    } catch (err) {
      notify(err.message, true);
      if (stopRec.isConnected) stopRec.disabled = false;
    }
    return;
  }
  const genRec = e.target.closest('[data-rp="gen-rec"]');
  if (genRec) {
    if (genRec.disabled) return;
    const template = (state.rp.recurring || []).find(r => Number(r.id) === Number(genRec.dataset.id));
    let number;
    if (template?.entry_kind === 'direct_bill') {   // the supplier's own number, off this month's bill: nothing here can know it
      number = await askText(`What is the number on this bill from the supplier? (${template.title})`, '', 'Make the draft');
      if (number === null) return;
      number = number.trim();
      if (!number) { notify('Type the number printed on the supplier’s bill. If the bill has not come yet, make the draft when it does.', true); return; }
    }
    genRec.disabled = true;
    try {
      const res = await api(`/api/books/recurring/${Number(genRec.dataset.id)}/generate-draft`, {method: 'POST', body: JSON.stringify(number ? {invoice_number: number} : {})});
      notify(`Draft change request #${res.ticket_id} generated and sent to Inbox for approval.`);
      const rec = await api('/api/books/recurring').catch(() => null);   // the template moves on to its next period
      if (rec) { state.rp.recurring = rec.entries || []; render(); }
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (genRec.isConnected) genRec.disabled = false;
    }
  }
});

document.addEventListener('input', e => {
  if (state.view === 'reports' && Object.hasOwn(RP_DATE_INPUTS, e.target.id)) rpApplyDates();
});

document.addEventListener('focusout', e => {
  if (state.view === 'reports' && Object.hasOwn(RP_DATE_INPUTS, e.target.id)) rpApplyDates();
});
document.addEventListener('keydown', e => {
  if (state.view !== 'reports' || e.key !== 'Enter' || !Object.hasOwn(RP_DATE_INPUTS, e.target.id)) return;
  e.preventDefault();
  rpApplyDates();
});

document.addEventListener('change', async e => {
  if (state.view === 'reports' && e.target.id === 'reportPicker') {
    state.rp.tab = e.target.value;
    render();
    await rpFetchReport();
    return;
  }
  if (state.view === 'reports' && Object.hasOwn(RP_DATE_INPUTS, e.target.id)) {
    await rpApplyDates();
    return;
  }
  if (['rpCompany', 'rpProject'].includes(e.target.id)) {
    if (e.target.id === 'rpCompany') {
      state.rp.entityId = Number(e.target.value);
      state.rp.projectId = '';
      render();
    }
    if (e.target.id === 'rpProject') state.rp.projectId = e.target.value;
    await rpFetchReport();
    return;
  }
  const tsf = e.target.closest('#rpTaxSettingForm');
  if (tsf && e.target.name === 'entity_id' && state.rp.opts) {
    const co = state.rp.opts.companies.find(c => Number(c.id) === Number(e.target.value));
    if (co) {
      tsf.gstin.value = co.gstin || '';
      tsf.state_code.value = co.state_code || '';
      tsf.tds_active.value = co.tds_deductor_active ? 'true' : 'false';
    }
    return;
  }
  const rcf = e.target.closest('#rpRecurringForm');
  if (rcf && ['entity_id', 'entry_kind'].includes(e.target.name)) {
    await rpLoadRecurringSources(rcf);
    return;
  }
  const bf = e.target.closest('#rpBudgetForm');
  if (bf && state.rp.opts) {
    if (e.target.name === 'entity_id') {
      await rpLoadBudgetAccounts(bf);
    } else if (e.target.name === 'year_month' && bf.fiscal_year) {
      bf.fiscal_year.value = rpFiscalYear(e.target.value + '-01');
    }
  }
});

document.addEventListener('submit', async e => {
  const rf = e.target.closest('#rpRecurringForm');
  if (rf) {
    e.preventDefault();
    const btn = rf.querySelector('button[type="submit"]');
    if (btn?.disabled) return;
    const copyFromId = Number(rf.copy_from_id.value);
    if (!copyFromId) { notify('Choose the saved entry to repeat.', true); return; }
    if (btn) btn.disabled = true;
    try {
      const entityId = Number(rf.entity_id.value);
      const res = await api('/api/books/recurring', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: entityId,
          entry_kind: rf.entry_kind.value,
          title: rf.title.value.trim(),
          cadence: rf.cadence.value,
          next_run_date: rf.next_run_date.value,
          copy_from_id: copyFromId,
          request_key: rf.dataset.requestKey,
        }),
      });
      notify(typeof draftSentMessage === 'function' ? draftSentMessage() : `Recurring template #${res.ticket_id} sent for approval.`);
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(res.ticket_id, 'Repeating entry ready to check');
      state.rp.opts = null;
      await rpInit();
      render();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn && btn.isConnected) btn.disabled = false;
    }
    return;
  }
  const tc = e.target.closest('#rpTaxCalcForm');
  if (tc) {
    e.preventDefault();
    const btn = tc.querySelector('button[type="submit"]');
    if (btn?.disabled) return;
    if (btn) btn.disabled = true;
    state.rp.taxCalc = Object.fromEntries(new FormData(tc).entries());
    try {
      state.rp.taxPreview = await api('/api/books/tax/preview', {
        method: 'POST',
        body: JSON.stringify({
          firm_state_code: tc.firm_state.value.trim(),
          counterparty_state_code: tc.site_state.value.trim(),
          site_state_code: tc.site_state.value.trim(),
          sac_hsn: tc.sac_hsn.value.trim(),
          taxable_paise: bkParsePaise(tc.taxable.value),
          gst_rate_bps: Number(tc.gst_bps.value),
          tds_section: tc.tds_sec.value || null,
          tds_deductor_active: Boolean(tc.tds_sec.value),
          vendor_entity_type: tc.vendor_entity_type?.value || 'company',
        }),
      });
      render();
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn && btn.isConnected) btn.disabled = false;
    }
    return;
  }
  const ts = e.target.closest('#rpTaxSettingForm');
  if (ts) {
    e.preventDefault();
    const btn = ts.querySelector('button[type="submit"]');
    if (btn?.disabled) return;
    if (btn) btn.disabled = true;
    try {
      const res = await api('/api/books/tax/settings', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: Number(ts.entity_id.value), gstin: ts.gstin.value.trim(),
          state_code: ts.state_code.value.trim(), tds_deductor_active: ts.tds_active.value === 'true',
          composition_scheme: false, request_key: ts.dataset.requestKey || formRequestKey(),
        }),
      });
      ts.dataset.requestKey = formRequestKey();
      notify('Tax settings sent for approval. They are not saved yet. Find them in Inbox → Waiting.');
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(res.ticket_id, 'Tax settings ready to check');
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn && btn.isConnected) btn.disabled = false;
    }
    return;
  }
  const bf = e.target.closest('#rpBudgetForm');
  if (bf) {
    e.preventDefault();
    const btn = bf.querySelector('button[type="submit"]');
    if (btn?.disabled) return;
    if (btn) btn.disabled = true;
    try {
      const res = await api('/api/books/account-budgets', {
        method: 'POST',
        body: JSON.stringify({
          entity_id: Number(bf.entity_id.value), account_id: Number(bf.account_id.value),
          fiscal_year: bf.fiscal_year.value.trim(), year_month: bf.year_month.value,
          budget_paise: bkParsePaise(bf.budget.value), note: bf.note.value.trim(),
          request_key: bf.dataset.requestKey || formRequestKey(),
        }),
      });
      bf.dataset.requestKey = formRequestKey();
      notify('Monthly budget sent for approval. It is not saved yet. Find it in Inbox → Waiting.');
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(res.ticket_id, 'Monthly budget ready to check');
    } catch (err) {
      notify(err.message, true);
    } finally {
      if (btn && btn.isConnected) btn.disabled = false;
    }
  }
});
