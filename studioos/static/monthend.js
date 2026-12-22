'use strict';
/* Books -> Month-end checklist (owner, Managers, Accounts): what to look at before a month is closed. Read-only: every line says
   what was found and opens the screen where it is handled. Closing a month stays a separate approved step. Loaded after gapkit.js. */

function meMonth() { return state.gk.ui.meMonth || (typeof localMonthIso === 'function' ? localMonthIso() : new Date().toISOString().slice(0, 7)); }

function meView() {
  const title = 'Month-end checklist';
  const sub = 'What to look at before closing a month. Nothing here changes your books.';
  const options = gkGet('me:companies', () => api('/api/books/bill-options'));
  if (!options || options.gkError) return head(title, sub) + gkWait(options);
  const companies = options.companies || [];
  if (!companies.length) return head(title, sub) + '<section class="panel section-gap"><div class="panel-body">' + empty('₹', 'Set up your company first', 'Then this screen fills in.', {label: 'Open Accounting & setup', view: 'ledger'}) + '</div></section>';
  const company = Number(state.gk.ui.meCompany || companies[0].id);
  const month = meMonth();
  const picker = `<div class="g-form">${gkSelect('Company', 'company', companies.map(c => [c.id, c.name]), company, 'data-gk-change="company"')}` +
    gkInput('Month', 'month', 'data-gk-change="month"', 'month', month) + '</div>';
  const result = gkGet(`me:${company}:${month}`, () => api(`/api/books/month-end?entity_id=${company}&year_month=${encodeURIComponent(month)}`));
  if (!result || result.gkError) return head(title, sub) + gkPanel('Choose a month', '', picker + gkWait(result));
  const tone = {attention: 'warn', ok: 'good', info: ''};
  const words = {attention: 'Check', ok: 'Fine', info: 'For your information'};
  const rows = result.items.map(i => [`<strong>${esc(i.label)}</strong>`, pill(words[i.status] || i.status, tone[i.status] || ''), esc(i.detail),
    i.view ? `<button type="button" class="btn btn-secondary btn-sm" data-gk-click="open-check" data-target-view="${esc(i.view)}" data-company="${company}" data-month="${esc(month)}">Open →</button>` : '']);
  const summary = result.attention ? `${result.attention} thing${result.attention === 1 ? '' : 's'} to look at.` : 'Nothing needs attention.';
  const statusBar = `<div class="money-summary-bar"><span><strong>${esc(meWords(month))}</strong> · ${esc(summary)}</span>${result.attention ? pill(`${result.attention} to check`, 'warn') : pill('Ready to close', 'good')}</div>`;
  const closeCta = `<div class="money-form-actions"><button type="button" class="btn btn-primary btn-sm" data-gk-click="lock-month" data-company="${company}" data-month="${esc(month)}">Lock ${esc(meWords(month))} →</button></div>`;
  return head(title, sub) + gkPanel(meWords(month), '', picker + statusBar + gkTable(['Check', 'Status', 'What was found', 'Action'], rows, 'No checks.', {stack: true}) + closeCta);
}

/* "2026-12" read as "Dec 2026" (the month box and the server keep the ISO month). */
const meWords = month => String(dayText(`${month}-01`)).replace(/^\d+\s+/, '');

gkScreen('monthend', {
  title: 'Month-end checklist', roles: ['admin', 'manager', 'accounts'], view: meView,
  change: {company: el => { state.gk.ui.meCompany = el.value; }, month: el => { if (/^\d{4}-\d{2}$/.test(el.value)) state.gk.ui.meMonth = el.value; }},
  click: {
    'open-check': el => {
      const target = el.dataset.targetView;
      const co = Number(el.dataset.company) || null;
      const mo = el.dataset.month || '';
      if (target === 'bankfeed' && state.bf && co) { state.bf.entityId = co; state.bf.home = null; }
      if (target === 'periodclose') { state.gk.ui.pcEntity = co; state.gk.ui.pcMonth = mo; }
      if (target === 'reports' && state.rp && co) { state.rp.entityId = co; state.rp.month = mo; }
      if (target) switchView(target);
    },
    'lock-month': el => {
      state.gk.ui.pcEntity = Number(el.dataset.company) || null;
      state.gk.ui.pcMonth = el.dataset.month || '';
      switchView('periodclose');
    },
  },
});
