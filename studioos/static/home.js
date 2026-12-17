'use strict';
/* StudioOS Home, by role (App Flows map): the widgets this person's role gets, each a figure or a short list that opens its screen.
   Read-only. Money widgets exist only for roles that may see money. No inline styles (strict CSP). Loaded after app.js. */

Object.assign(state, {home: {data: null, request: null, failed: false}});

const HOME_TONE = {good: 'good', warn: 'warn', critical: 'critical'};
const homeRs = paiseText;

function homeDate(iso) {   // 2026-11-25 -> Wednesday, 25 November 2026
  const d = new Date(String(iso || '') + 'T00:00:00');
  return Number.isNaN(d.getTime()) ? String(iso || '') : d.toLocaleDateString('en-IN', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
}

function homeLoad() {
  const session = state.session;
  if (state.home.request && state.home.request.session === session) return;
  const request = {session};
  state.home.request = request;
  state.home.failed = false;
  const brief = ['architect', 'site_engineer', 'accounts'].includes(state.user?.role)
    ? api('/api/my-work/brief').catch(() => null) : Promise.resolve(null);
  Promise.all([api('/api/home'), brief]).then(([data, work]) => {
    if (state.session !== session) return;
    state.home.data = data;
    if (work) state.myworkBrief = work;
  }).catch(() => {
    if (state.session === session) state.home.failed = true;
  }).finally(() => {
    if (state.home.request === request) state.home.request = null;
    if (state.session === session && state.view === 'home') render();
  });
}

function homeHeading(title, detail, actions = '', date = '') {
  return `<header class="headline hub-heading"><div>${date ? `<time datetime="${esc(date)}">${esc(homeDate(date))}</time>` : ''}
    <h1>${esc(title)}</h1><p>${esc(detail)}</p></div>${actions ? `<div class="hub-heading-actions">${actions}</div>` : ''}</header>`;
}

function homeLink(view, text, glyph = '', variant = 'btn-secondary') {
  if (!navCanOpen(view)) return '';
  return `<button type="button" class="btn ${variant}" data-view="${esc(view)}">${glyph ? icon(glyph, 16) : ''}${esc(text)}</button>`;
}

function homeOpen(label, attrs) {
  return `<button type="button" class="hub-open" ${attrs}><span>${esc(label)}</span>${icon('arrowRight', 16)}</button>`;
}

function homeMetric({title, value, detail = '', glyph = '', tone = '', open = ''}) {
  return `<section class="panel hub-metric${tone ? ` hub-tone-${esc(tone)}` : ''}">
    <div class="hub-metric-label">${glyph ? icon(glyph, 20) : ''}<h3>${esc(title)}</h3></div>
    <strong class="hub-number">${esc(value)}</strong>
    ${detail ? `<p>${esc(detail)}</p>` : ''}${open}</section>`;
}

function homeStudioMetrics(includeMoney = false) {
  const summary = state.summary;
  if (!summary) return '';
  const figures = [
    {title: 'Active projects', value: summary.projects, glyph: 'projects', view: 'projects', link: 'View projects'},
    {title: 'Open tasks', value: summary.open_tasks, glyph: 'task', view: 'tasks', link: 'View tasks'},
  ];
  if (includeMoney && hasFinance()) {
    figures.push(
      {title: 'Incurred costs', value: inr(summary.costs?.actual), glyph: 'books', view: 'budget', link: 'View costs',
        detail: summary.costs?.basis === 'posted_books' ? 'From approved books' : 'Approved entries'},
      {title: 'Budget alerts', value: summary.budget_alerts, glyph: 'attention', view: 'budget', link: 'Review budgets',
        tone: summary.budget_alerts ? 'warn' : '', detail: 'Expenses and orders over budget'},
    );
  }
  return figures.map(f => homeMetric({...f, open: navCanOpen(f.view) ? homeOpen(f.link, `data-view="${f.view}"`) : ''})).join('');
}

const HOME_WIDGET_LINKS = {
  approvals: 'Review approvals', project_health: 'View projects', projects_at_risk: 'View projects',
  snags_urgent: 'Browse projects', money_waiting: 'Review money requests', cash_bank: 'Open Books',
  my_requests: 'View change requests', tasks_overdue: 'View tasks', my_tasks: 'Open Today',
  tasks_week: 'View tasks', site_today: 'View site reports', site_report_today: 'View site reports',
  vendor_balances: 'Open Books', unmatched_payments: 'Open Books',
};
const HOME_WIDGET_ICONS = {
  approvals: 'inbox', cash_bank: 'books', money_waiting: 'bill', snags_urgent: 'attention', site_today: 'report',
  site_report_today: 'report', unmatched_payments: 'reconcile', owed: 'payment',
};

function homeWidget(w) {
  const open = w.screen && navCanOpen(w.screen) ? homeOpen(HOME_WIDGET_LINKS[w.key] || 'See details', `data-view="${esc(w.screen)}"`) : '';
  if (w.kind === 'metric') {
    const value = w.key === 'cash_bank' ? homeRs(w.value) : w.value;
    return homeMetric({title: w.title, value, detail: w.detail,
      glyph: HOME_WIDGET_ICONS[w.key], tone: HOME_TONE[w.tone], open});
  }
  const rows = w.rows.map(r => {
    const status = r.status || ({critical: 'Needs attention', warn: 'Waiting', good: 'On track'})[r.tone];
    const label = r.ticket_id && navCanOpen('tickets') ? homeOpen(r.label, `data-action="open-ticket" data-id="${Number(r.ticket_id)}" data-open-inbox`)
      : r.task_id ? homeOpen(r.label, `data-action="open-task-detail" data-id="${Number(r.task_id)}"`)
      : r.project_id && !r.tab ? homeOpen(r.title || r.label, `data-home-project="${Number(r.project_id)}"`) : esc(r.label);
    const portal = r.project_id && r.tab ? homeOpen('Open client portal',
      `data-home="portal" data-id="${Number(r.project_id)}" data-tab="${esc(r.tab)}"`) : '';
    return `<li><div>${label}${r.detail ? `<p class="hub-empty">${esc(r.detail)}</p>` : ''}${portal}</div>${status ? pill(status, r.tone) : ''}
      ${r.amount_paise !== undefined ? `<strong class="num">${esc(homeRs(r.amount_paise))}</strong>` : ''}</li>`;
  }).join('');
  return `<section class="panel hub-list${rows ? "" : " hub-quiet"}"><div class="panel-head"><h3 class="panel-title">${esc(w.title)}</h3></div>
    <div class="panel-body">${rows ? `<ul>${rows}</ul>` : `<p class="hub-empty">${esc(w.empty)}</p>`}
    ${w.more ? `<p class="muted">${Number(w.more)} more in the full list</p>` : ''}${open}</div></section>`;
}

function siteQuickActions() {
  if (state.user?.role !== 'site_engineer') return '';
  if (!(state.projects || []).length) return '<p class="notice">Ask your manager to assign you to a project before logging site work.</p>';
  return `<section class="site-quick-actions" aria-label="Site actions">
    <button type="button" class="btn btn-primary" data-action="site">Log site report</button>
    <button type="button" class="btn btn-secondary" data-action="siteexpense">Record expense</button>
    <button type="button" class="btn btn-secondary" data-home="photo">Take photo</button>
    <input type="file" id="homeCamera" accept="image/*" capture="environment" aria-label="Take photo" hidden>
  </section>`;
}

function senseHomeQuickStrip() {
  const role = state.user?.role;
  const actions = [];
  if (roleIn('VIEW_PROPOSER_ROLES', role)) {
    actions.push(`<button type="button" class="btn btn-secondary" data-action="task">${icon('plus', 16)} New task</button>`);
  }
  if (roleIn('APPROVER_ROLES', role)) {
    actions.push(`<button type="button" class="btn btn-secondary" data-action="project">${icon('projects', 16)} New project</button>`);
  }
  if (roleIn('BOOKS_ROLES', role)) {
    actions.push(`<button type="button" class="btn btn-secondary" data-sense-new="bill">${icon('bill', 16)} Supplier bill</button>`);
    actions.push(`<button type="button" class="btn btn-secondary" data-sense-new="vendor">${icon('vendor', 16)} New supplier</button>`);
    actions.push(`<button type="button" class="btn btn-secondary" data-sense-new="due">${icon('payment', 16)} Pay bills due</button>`);
  }
  if (roleIn('MONEY_READ_ROLES', role)) actions.push(homeLink('tickets', 'Review inbox', 'inbox'));
  if (roleIn('BOOKS_ROLES', role)) {
    actions.push(homeLink('books', 'Open Books', 'books'));
  }
  return actions.length ? `<section class="panel hub-rail-panel" aria-label="Quick studio actions"><h2>Quick actions</h2>
    <div class="hub-actions">${actions.join('')}</div></section>` : '';
}

function homeShortcuts() {
  const destinations = [
    ['mywork', 'My work', 'task'], ['projects', 'Projects', 'projects'], ['inbox', 'Files to sort', 'attach'],
    ['people', 'People', 'gang'], ['mytime', 'My time', 'overdue'], ['insights', 'Dashboards', 'moodboard'],
    ['myclaims', 'My claims', 'payment'], ['site', 'Site reports', 'report'],
  ];
  const links = destinations.map(([view, label, glyph]) => homeLink(view, label, glyph)).join('');
  return links ? `<section class="panel hub-rail-panel hub-jump-panel" aria-label="Jump to"><h2>Jump to</h2><div class="hub-actions">${links}</div></section>` : '';
}

function homeActionRail() {
  const quick = siteQuickActions() + senseHomeQuickStrip();
  const jump = homeShortcuts();
  const pane = quick && (state.home.railPane !== 'jump' || !jump) ? 'quick' : 'jump';
  const switcher = quick && jump ? `<div class="hub-rail-switch" role="group" aria-label="Home shortcuts">
    <button type="button" data-home-pane="quick" aria-controls="homeQuickPane" aria-pressed="${pane === 'quick'}">${icon('plus', 18)} Quick actions</button>
    <button type="button" data-home-pane="jump" aria-controls="homeJumpPane" aria-pressed="${pane === 'jump'}">${icon('arrowRight', 18)} Jump to</button>
    </div>` : '';
  return `<aside class="hub-rail" aria-label="Home actions" data-home-active-pane="${pane}">${switcher}
    ${quick ? `<div id="homeQuickPane" class="hub-rail-pane">${quick}</div>` : ''}
    ${jump ? `<div id="homeJumpPane" class="hub-rail-pane">${jump}</div>` : ''}</aside>`;
}

function homeView() {
  if (state.home.owner !== state.session) {
    state.home.owner = state.session;
    state.home.data = null;
    state.home.failed = false;
  }
  const d = state.home.data;
  if (!d && !state.home.failed) homeLoad();
  const widgets = (d?.widgets || []).filter(w => w.key !== 'site_report_today' || (state.projects || []).length > 0);
  const homeBrief = ['architect', 'site_engineer', 'accounts'].includes(d?.role) && state.myworkBrief
    ? mwBriefCard(state.myworkBrief, {compact: true}) : '';
  const metrics = widgets.filter(w => w.kind === 'metric').map(homeWidget).join('') + homeStudioMetrics();
  const claims = d?.owed_to_you_paise ? homeMetric({title: 'Owed to you', value: homeRs(d.owed_to_you_paise),
    glyph: 'payment', open: navCanOpen('myclaims') ? homeOpen('View claims', 'data-view="myclaims"') : ''}) : '';
  const lists = widgets.filter(w => w.kind === 'list');
  const updates = lists.filter(w => w.rows.length).map(homeWidget).join('');
  const quiet = lists.filter(w => !w.rows.length);
  const summary = quiet.length ? `<details class="hub-quiet-summary">
    <summary>${esc(quiet.map(w => w.empty).join(' '))}</summary>
    <div class="home-grid">${quiet.map(homeWidget).join('')}</div></details>` : '';
  const priority = ['snags_urgent', 'approvals', 'tasks_overdue', 'my_tasks', 'money_waiting', 'unmatched_payments']
    .map(key => widgets.find(w => w.key === key))
    .find(w => w && navCanOpen(w.screen) && (w.kind === 'metric' ? w.value > 0 : w.rows.length));
  const count = priority?.kind === 'list' ? priority.rows.length + (priority.more || 0) : priority?.value;
  const next = priority ? homeLink(priority.screen, HOME_WIDGET_LINKS[priority.key], HOME_WIDGET_ICONS[priority.key] || 'task', 'btn-primary')
    : homeLink('today', 'Open Today', 'overdue', 'btn-primary');
  const heading = homeHeading('Home', priority ? `${priority.title} · ${count}` : '',
    next + `<button type="button" class="btn btn-secondary" data-home="ask">${icon('capture', 18)} Ask StudioOS</button>`, d?.date);
  const status = state.home.failed
    ? '<div class="notice fail" role="alert">Home updates could not be loaded. <button type="button" class="btn btn-secondary btn-sm" data-home="retry">Try again</button></div>'
    : '<div class="loading" role="status">Loading studio updates…</div>';
  return heading + `<div class="hub-columns">
      ${homeActionRail()}
      <section class="hub-section hub-home-snapshot" aria-labelledby="home-snapshot"><h2 id="home-snapshot">Studio snapshot</h2>
        ${metrics || claims ? `<div class="hub-metrics">${metrics}${claims}</div>` : ''}${d ? '' : status}</section>
      <section class="hub-section hub-home-updates" aria-labelledby="home-updates"><h2 id="home-updates">Work and updates</h2>
        ${homeBrief}${updates ? `<div class="home-grid">${updates}</div>` : ''}${summary}
        ${d && !lists.length && !homeBrief ? '<p class="hub-empty">No updates to show.</p>' : ''}
      </section>
    </div>`;
}

const _homeRender = render;
render = function () {
  if (state.view !== 'home') { _homeRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = homeView();
  $('breadcrumb').textContent = 'Home';
  document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === 'home'));
};

document.addEventListener('click', e => {
  const pane = e.target.closest('[data-home-pane]');
  if (pane) {
    const rail = pane.closest('.hub-rail');
    const key = pane.dataset.homePane;
    state.home.railPane = key;
    rail.dataset.homeActivePane = key;
    rail.querySelectorAll('[data-home-pane]').forEach(button =>
      button.setAttribute('aria-pressed', String(button.dataset.homePane === key)));
    return;
  }
  if (e.target.closest('[data-view="home"]')) { state.home.data = null; state.home.failed = false; }
}, true);

document.addEventListener('click', e => {
  if (e.target.closest('[data-home="retry"]')) { homeLoad(); render(); return; }
  if (e.target.closest('[data-home="ask"]')) { senseOpenAskDrawer(); return; }
  if (e.target.closest('[data-home="photo"]')) { $('homeCamera')?.click(); return; }
  const portal = e.target.closest('[data-home="portal"]');
  if (portal) { paFocus(Number(portal.dataset.id), portal.dataset.tab); return; }      // opens that project's page, at its Client portal
  const project = e.target.closest('[data-home-project]');
  if (project) { openProject(Number(project.dataset.homeProject)); return; }
});

document.addEventListener('change', async event => {
  const input = event.target;
  if (input.id !== 'homeCamera' || !input.files.length) return;
  const photo = input.files[0];
  const session = state.session;
  const btn = document.querySelector('[data-home="photo"]');
  const prevText = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); btn.textContent = 'Uploading photo…'; }
  try {
    const compressed = await ppShrink(photo);
    const filename = photo.name.replace(/\.[^.]+$/, '') + '.jpg';
    const base64 = await ppBase64(compressed);
    if (session !== state.session) return;
    const saved = await api('/api/intake/upload', {method: 'POST', body: JSON.stringify({filename, base64})});
    if (session !== state.session) return;
    state.ib.open = saved;
    state.ib.items = null;
    state.ib.table = null;
    switchView('inbox');
    notify('Photo added to your inbox.');
  } catch (error) { if (session === state.session) notify(error.message, true); }
  finally {
    input.value = '';
    if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute('aria-busy'); btn.textContent = prevText; }
  }
});
