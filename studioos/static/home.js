'use strict';
/* StudioOS Home, by role (App Flows map): the widgets this person's role gets, each a figure or a short list that opens its screen.
   Read-only. Money widgets exist only for roles that may see money. No inline styles (strict CSP). Loaded after app.js. */

Object.assign(state, {home: {data: null, request: null, failed: false}});

const HOME_TONE = {good: 'good', warn: 'warn', critical: 'critical'};
const homeRs = paiseText;

function homeDate(iso, options = {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'}) {   // 2026-11-25 -> Wednesday, 25 November 2026
  const d = new Date(String(iso || '') + 'T00:00:00');
  return Number.isNaN(d.getTime()) ? String(iso || '') : d.toLocaleDateString('en-IN', options);
}

const HOME_TABS = ['home'];   // screens that read /api/home
const HOME_SECTION_VIEWS = ['today', 'insights', 'mytime', 'myclaims', 'budget', 'tickets', 'approvals', 'inbox'];   // the other Home tabs, drawn in the same style

function homeLoad() {
  const session = state.session;
  if (state.home.request && state.home.request.session === session) return;
  const request = {session};
  state.home.request = request;
  state.home.failed = false;
  const brief = ['architect', 'site_engineer', 'accounts'].includes(state.user?.role)
    ? api('/api/my-work/brief').catch(() => null) : Promise.resolve(null);
  const agenda = navCanOpen('today') ? api('/api/rhythm/mine').catch(() => null) : null;
  Promise.all([api('/api/home'), brief, agenda]).then(([data, work, day]) => {
    if (state.session !== session) return;
    state.home.day = day;
    state.home.data = data;
    if (work) state.myworkBrief = work;
  }).catch(() => {
    if (state.session === session) state.home.failed = true;
  }).finally(() => {
    if (state.home.request === request) state.home.request = null;
    if (state.session === session && HOME_TABS.includes(state.view)) render();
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

// A figure the owner can scan: label and badge on top, the number and one plain line below, an optional small picture on the right.
const HOME_BADGE = {critical: 'Urgent', warn: 'Needs a look'};

function homeSegs(parts, label) {   // a thin stacked bar drawn from real counts: [[count, 'hm-ok'], ...]
  const total = parts.reduce((sum, [n]) => sum + n, 0);
  if (!total) return '';
  let x = 0;
  const rects = parts.filter(([n]) => n > 0).map(([n, cls]) => {
    const width = n / total * 68;
    const rect = `<rect class="${cls}" x="${x.toFixed(1)}" y="0" width="${width.toFixed(1)}" height="8"/>`;
    x += width;
    return rect;
  }).join('');
  return `<svg class="hm-segs" viewBox="0 0 68 8" preserveAspectRatio="none" role="img" aria-label="${esc(label)}">${rects}</svg>`;
}

function homeMetric({title, value, detail = '', glyph = '', tone = '', open = '', visual = ''}) {
  const badge = HOME_BADGE[tone] ? `<span class="sr-only">${HOME_BADGE[tone]}</span>` : '';   // the coloured edge and squares show it; this is for screen readers
  return `<section class="panel hub-metric kpi-tile${tone ? ` hub-tone-${esc(tone)}` : ''}">
    <div class="kpi-top"><div class="kpi-label">${glyph ? icon(glyph, 14) : ''}<h3>${esc(title)}</h3></div>${badge}</div>
    <div class="kpi-main"><div class="kpi-val"><strong class="hub-number${/[a-z]{3}/i.test(String(value)) ? ' is-words' : String(value).length > 11 ? ' is-long' : ''}">${typeof uiDigits === 'function' ? uiDigits(value, 'kpi:' + title) : esc(value)}</strong>
    ${detail ? `<p class="kpi-sub">${esc(detail)}</p>` : ''}</div>${visual}</div>${open}</section>`;
}

// The owner, managers and accounts see every project; everyone else only the projects they are on.
const seesAllProjects = () => roleIn('ALL_PROJECTS_ROLES');

function homeStudioMetrics(includeMoney = false, projects = {}, tasks = {}) {
  const summary = state.summary;
  if (!summary) return [];
  const figures = [
    {title: 'Active projects', value: summary.projects, glyph: 'projects', view: 'projects', link: 'View projects', ...projects},
    ...(navCanOpen('tasks') ? [{title: seesAllProjects() ? 'Open tasks, everyone' : 'Open tasks, your projects', value: summary.open_tasks, glyph: 'task', view: 'tasks', link: 'View tasks', ...tasks}] : []),
  ];
  if (includeMoney && hasFinance()) {
    figures.push(
      {title: 'Incurred costs', value: inr(summary.costs?.actual), glyph: 'books', view: 'budget', link: 'View costs',
        detail: summary.costs?.basis === 'posted_books' ? 'From approved books' : 'Approved entries'},
      {title: 'Budget alerts', value: summary.budget_alerts, glyph: 'attention', view: 'budget', link: 'Review budgets',
        tone: summary.budget_alerts ? 'warn' : '', detail: 'Expenses and orders over budget'},
    );
  }
  return figures.map(f => ({tone: f.tone || '', html: homeMetric({...f, open: navCanOpen(f.view) ? homeOpen(f.link, `data-view="${f.view}"`) : ''})}));
}

// Counts for the projects picture. Only when the list is complete, so the bar never shows a partial total.
function homeHealthCounts(health) {
  if (!health || !state.summary) return null;
  const rows = health.rows, all = rows.length + (health.more || 0);
  const late = health.critical ?? rows.filter(r => r.tone === 'critical').length;
  const risk = health.warn ?? rows.filter(r => r.tone === 'warn').length;
  const total = health.key === 'project_health' ? all : Math.max(Number(state.summary.projects) || 0, all);
  return {late, risk, ok: Math.max(0, total - late - risk), total};
}

const HOME_WIDGET_LINKS = {
  approvals: 'Review approvals', project_health: 'View projects', projects_at_risk: 'View projects',
  snags_urgent: 'Browse projects', money_waiting: 'Review money requests', cash_bank: 'Open Books',
  my_requests: 'View change requests', tasks_overdue: 'View tasks', my_tasks: 'Open Today',
  tasks_week: 'View tasks', site_today: 'View site reports', site_report_today: 'View site reports',
  vendor_balances: 'Open Books', unmatched_payments: 'Open Books',
};
const HOME_COUNTED = ['approvals', 'snags_urgent', 'money_waiting', 'unmatched_payments', 'site_today'];   // figures that count items
const HOME_WIDGET_ICONS = {
  approvals: 'inbox', cash_bank: 'books', money_waiting: 'bill', snags_urgent: 'attention', site_today: 'report',
  site_report_today: 'report', unmatched_payments: 'reconcile', owed: 'payment',
};

function homeWidget(w) {
  const open = w.screen && navCanOpen(w.screen) ? homeOpen(HOME_WIDGET_LINKS[w.key] || 'See details', `data-view="${esc(w.screen)}"`) : '';
  if (w.kind === 'metric') {
    const value = w.key === 'cash_bank' ? homeRs(w.value) : w.value;
    const counted = HOME_COUNTED.includes(w.key) && Number.isFinite(Number(w.value));
    return homeMetric({title: w.title, value, detail: counted ? '' : w.detail,
      glyph: HOME_WIDGET_ICONS[w.key], tone: HOME_TONE[w.tone], open, visual: counted ? homePips(w.value, w.title) : ''});
  }
  const rows = w.rows.map(r => {
    const status = r.status || ({critical: 'Needs attention', warn: 'Waiting', good: 'On track'})[r.tone];
    const label = r.ticket_id && navCanOpen('tickets') ? homeOpen(r.label, `data-action="open-ticket" data-id="${Number(r.ticket_id)}" data-open-inbox`)
      : r.task_id ? homeOpen(r.label, `data-action="open-task-detail" data-id="${Number(r.task_id)}"`)
      : r.project_id && !r.tab ? homeOpen(r.title || r.label, `data-home-project="${Number(r.project_id)}"`) : esc(r.label);
    const portal = r.project_id && r.tab ? homeOpen('Open client portal',
      `data-home="portal" data-id="${Number(r.project_id)}" data-tab="${esc(r.tab)}"`) : '';
    return `<li><div>${label}${r.detail ? `<p class="hub-empty">${esc(r.detail)}</p>` : ''}${portal ? ` ${portal}` : ''}</div>${status ? pill(status, r.tone) : ''}
      ${r.amount_paise !== undefined ? `<strong class="num">${esc(homeRs(r.amount_paise))}</strong>` : ''}</li>`;
  }).join('');
  return `<section class="panel hub-list${rows ? "" : " hub-quiet"}"><div class="panel-head"><h3 class="panel-title">${esc(w.title)}</h3></div>
    <div class="panel-body">${rows ? `<ul>${rows}</ul>` : `<p class="hub-empty">${esc(w.empty)}</p>`}
    ${w.more ? `<p class="muted">${Number(w.more)} more in the full list</p>` : ''}${open}</div></section>`;
}

function currentHomePhoto() {
  const pending = state.home.photo;
  return pending?.session === state.session ? pending : null;
}

function homePhotoControls() {
  const pending = currentHomePhoto(), busy = pending?.busy;
  if (busy) return '<span role="status">Uploading photo…</span>';
  if (pending?.error) return `<span role="alert">${esc(pending.error)}</span>
    <button type="button" class="btn btn-secondary" data-home="retry-photo">Retry photo</button>
    <button type="button" class="btn btn-secondary" data-home="photo-inbox">Check Inbox</button>
    <button type="button" class="btn btn-secondary" data-home="discard-photo">Discard selection</button>`;
  return '';
}

function siteQuickActions() {
  if (state.user?.role !== 'site_engineer') return '';
  if (!(state.projects || []).length) return '<p class="notice">Ask your manager to assign you to a project before logging site work.</p>';
  return `<section class="site-quick-actions" aria-label="Site actions">
    <button type="button" class="btn btn-primary" data-action="site">Log site report</button>
    <button type="button" class="btn btn-secondary" data-action="siteexpense">Record expense</button>
    ${currentHomePhoto() ? '' : '<button type="button" class="btn btn-secondary" data-home="photo">Take photo</button>'}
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

// Store only screen keys. Recheck access whenever the menu is built.
function studioPins() {
  try {
    const saved = JSON.parse(localStorage.getItem('home-pins:' + state.user.id));
    if (Array.isArray(saved)) return saved;
  } catch { /* Storage may be unavailable. */ }
  return state.home.pins || [];
}

function studioSavePins(pins) {
  state.home.pins = pins;
  try { localStorage.setItem('home-pins:' + state.user.id, JSON.stringify(pins)); } catch { /* Session only. */ }
  navPaintPins();
}

function homeShortcuts() {
  const destinations = [
    ['mywork', 'My work', 'task'], ['projects', 'Projects', 'projects'], ['tasks', 'Tasks', 'task'],
    ['inbox', 'Files to sort', 'attach'], ['people', 'People', 'gang'], ['mytime', 'My time', 'overdue'],
    ['insights', 'Dashboards', 'moodboard'], ['myclaims', 'My claims', 'payment'], ['site', 'Site reports', 'report'], ['sitework', 'Site work', 'snag'],
    ['tickets', 'Change requests', 'inbox'], ['books', 'Books', 'books'], ['today', 'Today', 'overdue'],
  ];
  const pins = studioPins();
  const links = destinations.filter(([view]) => navCanOpen(view))
    .sort(([a], [b]) => {
      const rank = key => pins.includes(key) ? pins.indexOf(key) : pins.length;
      return rank(a) - rank(b);
    })
    .map(([view, label, glyph]) => {
      const pinned = pins.includes(view);
      return `<div class="studio-destination">${homeLink(view, label, glyph)}
        <button type="button" class="studio-pin" aria-label="Pin ${label}" aria-pressed="${pinned}" data-pin="${view}">
          <span aria-hidden="true">${pinned ? '★' : '☆'}</span></button></div>`;
    }).join('');
  return links ? `<section class="studio-destinations" aria-label="Jump to">${links}</section>` : '';
}

function homeChip(label, attrs, draft = false) {
  return `<button type="button" class="hm-chip${draft ? ' hm-chip-draft' : ''}" ${attrs}>${icon(draft ? 'task' : 'arrowRight', 14)}<span>${esc(label)}</span></button>`;
}

function studioContinue() {
  const drafts = [
    state.nw?.statusText?.trim() && navCanOpen('today') ? homeChip('Finish evening update', 'data-view="today"', true) : '',
    typeof twTimeDraft === 'function' && twTimeDraft().values && navCanOpen('mytime')
      ? homeChip('Finish time entry', 'data-view="mytime"', true) : '',
  ].join('');
  const projects = navCanOpen('projects') ? state.home.recent || [] : [];
  const links = drafts + projects.map(id => (state.projects || []).find(p => Number(p.id) === id))
    .filter(Boolean).map(p => homeChip('Resume ' + p.name, `data-home-project="${Number(p.id)}"`)).join('');
  return links ? `<section class="hm-continue" aria-label="Continue working"><span class="hm-continue-label">Continue:</span>${links}</section>` : '';
}

function homeActionRail() {
  const quick = siteQuickActions() + senseHomeQuickStrip();
  const jump = homeShortcuts();
  const menu = (id, label, glyph, contents) => contents ? `
    <button type="button" class="btn ${id === 'quick' ? 'btn-primary' : 'btn-secondary'}" popovertarget="studio-${id}">
      ${icon(glyph, 16)} ${label} <span aria-hidden="true">⌄</span>
    </button>
    <div id="studio-${id}" class="studio-menu" popover>
      <div class="studio-menu-head"><strong>${label}</strong><button type="button" aria-label="Close ${label}" popovertarget="studio-${id}" popovertargetaction="hide">×</button></div>
      ${id === 'jump' ? '<input class="form-input" type="search" aria-label="Search destinations" placeholder="Find a screen or project" autofocus>' : ''}
      ${contents}
      <p role="status" hidden>No matches</p>
    </div>` : '';
  const projects = navCanOpen('projects') ? (state.projects || []).map(project =>
    homeOpen(project.name, `data-home-project="${Number(project.id)}"`)).join('') : '';
  return `<aside class="studio-tools" aria-label="Home actions">
    ${menu('quick', 'Quick actions', 'plus', quick)}
    ${menu('jump', 'Jump to', 'arrowRight', jump + (projects ? `<div class="studio-project-links">${projects}</div>` : ''))}
    <button type="button" class="btn btn-secondary" data-home="ask" aria-label="Ask Sensy">${icon('capture', 18)} <span>Ask Sensy</span></button>
  </aside>`;
}

const HOME_REASON_ICONS = {overdue: 'overdue', due_today: 'task', ready: 'done', snag: 'attention'};
function studioDay(day) {
  if (!navCanOpen('today')) return '';
  const items = day?.items || [];
  const rows = items.slice(0, 3).map(item => {
    const [reason, tone] = NW_REASON[item.reason] || [item.reason, ''];
    const title = item.task_id ? homeOpen(item.title, `data-action="open-task-detail" data-id="${Number(item.task_id)}"`) : esc(item.title);
    return `<li class="hm-row hm-rail-${tone || 'none'}"><span class="hm-ico hm-ico-${tone || 'none'}">${icon(HOME_REASON_ICONS[item.reason] || 'task', 16)}</span>
      <div class="hm-grow">${title}<p class="hub-empty">${esc(item.project || 'Personal')}</p></div>${pill(reason, tone)}</li>`;
  }).join('');
  return `<section class="panel hub-list studio-day"><div class="panel-head"><h2 class="panel-title">Your day</h2>
    ${homeOpen('Full agenda', 'data-view="today"')}</div><div class="panel-body">
    ${rows ? `<ul>${rows}</ul>` : `<p class="hub-empty">${day ? 'No tasks on your agenda today.' : 'Open Today to check your agenda.'}</p>`}
    </div></section>`;
}


// One small square per item, so a count reads at a glance. Zero shows a tick instead of an empty row.
function homePips(count, label) {
  const n = Math.max(0, Number(count) || 0);
  if (!n) return `<span class="hm-clear-mark" role="img" aria-label="${esc(label)}: none">${icon('done', 20)}</span>`;
  const shown = Math.min(n, 8);
  return `<span class="hm-pips" role="img" aria-label="${n} ${esc(label)}">${'<i></i>'.repeat(shown)}${n > shown ? `<b>+${n - shown}</b>` : ''}</span>`;
}

function homeAddDays(iso, n) {
  const d = new Date(iso + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

// Open tasks sorted into overdue, one slot per day for the next seven days, and later. Uses the task list the Tasks screen already holds.
function homeToday() { return state.home.data?.date || state.home.day?.date || state.nw?.today?.date || ''; }

function homeTaskWeek() {
  const today = homeToday();
  if (!today || !navCanOpen('tasks') || !Array.isArray(state.tasks)) return null;
  const closed = closedTaskStatuses();
  const open = state.tasks.filter(t => !closed.includes(t.status));
  const days = Array.from({length: 7}, (_, i) => homeAddDays(today, i));
  const week = days.map(day => open.filter(t => t.due_date === day).length);
  const overdue = open.filter(t => t.due_date && t.due_date < today).length;
  const soon = week.reduce((a, b) => a + b, 0);
  return {today, days, week, overdue, soon, later: Math.max(0, open.length - overdue - soon), total: open.length};
}

function homeRulerColumn(label, sub, count, cls, aria) {
  const shown = Math.min(count, 6);
  const squares = shown ? `${'<i></i>'.repeat(shown)}${count > shown ? `<b>+${count - shown}</b>` : ''}` : '';
  return `<div class="hm-day ${cls}" role="img" aria-label="${esc(aria)}">
    <span class="hm-day-stack">${squares}</span><span class="hm-day-label">${esc(label)}</span>${sub ? `<span class="hm-day-sub">${esc(sub)}</span>` : ''}</div>`;
}

// The week ruler: the page's one memorable picture. A scale bar of days with a square for every task due.
function homeWeekRuler(w) {
  if (!w || !w.total) return '';
  const cols = [homeRulerColumn('Overdue', '', w.overdue, 'hm-day-over', `${w.overdue} overdue tasks`)].concat(w.days.map((day, i) => {
    const name = i === 0 ? 'Today' : homeDate(day, {weekday: 'short'});
    const num = String(Number(day.slice(8)));
    return homeRulerColumn(name, num, w.week[i], i === 0 ? 'hm-day-today' : '', `${name} ${num}: ${w.week[i]} tasks due`);
  }));
  return `<section class="panel hm-week" aria-label="Tasks due in the next 7 days"><div class="panel-head"><h2 class="panel-title">Next 7 days</h2>
    <span class="hm-legend"><span class="hm-key hm-key-over">Overdue</span><span class="hm-key hm-key-due">Due</span><span class="hm-key hm-key-none">One square is one task</span></span>
    ${homeOpen('Tasks', 'data-view="tasks"')}</div><div class="hm-ruler">${cols.join('')}</div></section>`;
}

function homeStage(stage) {
  const stages = state.facts?.project_stages || [];
  const at = stages.indexOf(stage);
  if (!stage) return '';
  const line = at < 0 ? '' : `<span class="hm-stage" role="img" aria-label="Stage ${at + 1} of ${stages.length}: ${esc(stage)}">${
    stages.map((s, i) => `<i class="${i < at ? 'done' : i === at ? 'here' : ''}"></i>`).join('')}</span>`;
  return `${line}<span class="hm-stage-name">${esc(stage)}</span>`;
}

function homeAgo(iso) {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (Number.isNaN(minutes)) return '';
  return minutes < 60 ? `${Math.max(1, minutes)}m` : minutes < 1440 ? `${Math.round(minutes / 60)}h` : `${Math.round(minutes / 1440)}d`;
}

const HOME_FEED_ICONS = {cost: 'bill', task: 'task', project: 'projects'};
function homeFeed(limit = 3) {
  const list = (state.activity || []).filter(a => !ACTIVITY_BOOKKEEPING.has(a.action)).slice(0, limit);
  return `<ul class="hm-feed">${list.map(a => `<li><span class="hm-ico">${icon(HOME_FEED_ICONS[a.entity_type] || 'overdue', 16)}</span>
    <span class="hm-feed-text">${esc(a.plain || plainChangeCopy(a.description))}<small>${esc(a.who || a.actor)}</small></span><time datetime="${esc(a.created_at)}">${esc(homeAgo(a.created_at))}</time></li>`).join('')}</ul>`;
}

// Project health with stage and spend beside each name. Spend only shows when the person may see money.
function homeHealthPanel(health) {
  const budgets = new Map((hasFinance() ? state.budgets || [] : []).map(b => [Number(b.id), b]));
  const stages = new Map((state.projects || []).map(p => [Number(p.id), p.stage]));
  const rows = health.rows.map(r => {
    const budget = budgets.get(Number(r.project_id));
    const pct = budget && !budget.budget_undecided && Number(budget.budget) > 0
      ? Math.round(Number(budget.known_costs) / Number(budget.budget) * 100) : null;
    const spend = pct === null ? '' : `<div class="hm-spend"><strong class="${pct >= 100 ? 'hm-over' : pct >= 85 ? 'hm-near' : ''}">${pct}% <span class="muted">of budget</span></strong>
      <progress class="hm-bar${pct >= 100 ? ' hm-over' : pct >= 85 ? ' hm-near' : ''}" max="100" value="${Math.min(pct, 100)}" aria-label="Budget used"></progress></div>`;
    return `<li class="hm-row hm-matrix hm-rail-${esc(r.tone || 'none')}"><div>${homeOpen(r.title || r.label, `data-home-project="${Number(r.project_id)}"`)}
      ${r.detail ? `<p class="hub-empty">${esc(r.detail)}</p>` : ''}</div><div class="hm-stage-cell">${homeStage(stages.get(Number(r.project_id)))}</div>${r.status ? pill(r.status, r.tone) : ''}${spend}</li>`;
  }).join('');
  const all = navCanOpen('projects') ? homeOpen('All projects', 'data-view="projects"') : '';
  return `<section class="panel hub-list"><div class="panel-head"><h2 class="panel-title">Project health</h2>${all}</div>
    <div class="panel-body"><ul>${rows}</ul>${health.more ? `<p class="muted">${Number(health.more)} more in the full list</p>` : ''}</div></section>`;
}

// Budget used, biggest first. Real figures from the same budget list the money screens read.
function homeBudgetPanel() {
  if (!hasFinance() || !navCanOpen('budget')) return '';
  const rows = (state.budgets || []).filter(b => !b.budget_undecided && Number(b.budget) > 0)
    .map(b => ({b, pct: Math.round(Number(b.known_costs) / Number(b.budget) * 100)}))
    .sort((x, y) => y.pct - x.pct).slice(0, 4);
  if (!rows.length) return '';
  const items = rows.map(({b, pct}) => {
    const tone = pct >= 100 ? ' hm-over' : pct >= 85 ? ' hm-near' : '';
    return `<li class="hm-bullet"><div class="hm-bullet-top">${homeOpen(b.name, `data-home-project="${Number(b.id)}"`)}
      <span class="hm-nums"><strong class="${tone.trim()}">${esc(inr(b.known_costs))}</strong> of ${esc(inr(b.budget))} · ${pct}%</span></div>
      <progress class="hm-bar${tone}" max="100" value="${Math.min(pct, 100)}" aria-label="${esc(b.name)} budget used"></progress></li>`;
  }).join('');
  return `<section class="panel hub-list"><div class="panel-head"><h2 class="panel-title">Budget used</h2>${homeOpen('Budgets', 'data-view="budget"')}</div>
    <div class="panel-body"><ul>${items}</ul></div></section>`;
}

// A new studio: what to set up first, in order. It leaves Home when all three are done.
function homeFirstSteps(d) {
  const steps = d?.first_steps;
  if (!steps) return '';
  const waiting = companySetupWaiting();
  const row = (done, title, words, button) => `<li class="hm-row"><span class="hm-ico hm-ico-${done ? 'good' : 'none'}">${done ? icon('done', 16) : '<span aria-hidden="true">○</span>'}</span><div class="hm-grow"><strong>${esc(title)}</strong><p class="hub-empty">${esc(done ? 'Done' : words)}</p></div>${done ? '' : button}</li>`;
  // Folded to one line on a phone, so the day's figures stay in view.
  const done = [steps.company, steps.accounts, steps.people, steps.project].filter(Boolean).length, open = !window.matchMedia?.('(max-width: 740px)').matches;
  const next = !steps.company ? 'your company' : !steps.accounts ? 'your accounts' : !steps.people ? 'your team' : 'your first project';
  return `<section class="panel hub-list" id="homeFirstSteps"><details class="hm-setup"${open ? ' open' : ''}><summary><strong>Set up your studio</strong> <span class="muted">${done} of 4 done · next: ${next}</span></summary><ol class="hm-steps">` +
    row(steps.company, '1. Your company', waiting ? 'Your setup is waiting for approval.' : 'Its name, GST state and bank account. Money and projects need it.',
      waiting ? `<button type="button" class="btn btn-primary btn-sm" data-action="open-ticket" data-open-inbox data-id="${Number(waiting.id)}">Open the request</button>` : '<button type="button" class="btn btn-primary btn-sm" data-home="setup-company">Set up the company</button>') +
    row(steps.accounts, '2. Your accounts', steps.company ? 'The list of heads your money is kept under. The first invoice and bill need it.' : 'You can add them once the company is set up.', steps.company ? '<button type="button" class="btn btn-secondary btn-sm" data-view="chart">Set up the accounts</button>' : '') +
    row(steps.people, '3. Your team', 'Add the people who work with you, each with their own sign-in.', '<button type="button" class="btn btn-secondary btn-sm" data-view="team">Add people</button>') +
    row(steps.project, '4. Your first project', steps.company ? 'Its client, dates and budget.' : 'You can add it once the company is set up.', steps.company ? '<button type="button" class="btn btn-secondary btn-sm" data-sense-new="project-new">Add a project</button>' : '') +
    '</ol>' + (steps.accounts && !steps.opening ? '<p class="muted hm-opening">Was the firm running before StudioOS? Add what it had and owed on the day you start. <button type="button" class="link-btn" data-action="books-opening">Enter opening balances</button></p>' : '') + '</details></section>';
}

function homeView() {
  if (state.home.owner !== state.session) {
    state.home.owner = state.session;
    state.home.photo = null;
    state.home.recent = [];
    state.home.pins = [];
    state.home.day = null;
    state.home.data = null;
    state.home.failed = false;
  }
  const d = state.home.data;
  if (!d && !state.home.failed) homeLoad();
  const widgets = (d?.widgets || []).filter(w => w.key !== 'site_report_today' || (state.projects || []).length > 0);
  const homeBrief = ['architect', 'site_engineer', 'accounts'].includes(d?.role) && state.myworkBrief
    ? mwBriefCard(state.myworkBrief, {compact: true}) : '';
  // Money requests are part of Approvals waiting, so they are said there and not counted a second time.
  const both = widgets.some(w => w.key === 'approvals') && widgets.find(w => w.key === 'money_waiting');
  if (both) widgets.splice(widgets.indexOf(both), 1);
  const figures = widgets.filter(w => w.kind === 'metric');
  const lists = widgets.filter(w => w.kind === 'list');
  const health = lists.find(w => ['project_health', 'projects_at_risk'].includes(w.key));
  const counts = homeHealthCounts(health);
  const projectFigure = counts ? {
    detail: counts.late || counts.risk
      ? [counts.late && `${counts.late} late or off track`, counts.risk && `${counts.risk} at risk`].filter(Boolean).join(' · ') : counts.ok ? 'All on track' : 'No projects yet',
    tone: counts.late ? 'critical' : counts.risk ? 'warn' : '',
    visual: homeSegs([[counts.ok, 'hm-ok'], [counts.risk, 'hm-risk'], [counts.late, 'hm-late']],
      `${counts.ok} on track, ${counts.risk} at risk, ${counts.late} late or off track`),
  } : {};
  const week = homeTaskWeek();
  const taskFigure = week ? {
    detail: week.overdue ? `${week.overdue} overdue` : 'None overdue', tone: week.overdue ? 'warn' : '',
    visual: homeSegs([[week.overdue, 'hm-late'], [week.soon, 'hm-soon'], [week.later, 'hm-later']],
      `${week.overdue} overdue, ${week.soon} due in the next 7 days, ${week.later} later`),
  } : {};
  const featuredKeys = ['approvals', 'site_today', 'site_report_today', 'unmatched_payments'];
  if (!figures.some(w => w.key === 'approvals')) featuredKeys.push('money_waiting');
  const featured = figures.filter(w => featuredKeys.includes(w.key));
  const budget = state.summary && hasFinance() && navCanOpen('budget') && featured.length < 2
    ? [{tone: state.summary.budget_alerts ? 'warn' : '', html: homeMetric({title: 'Budget alerts', value: state.summary.budget_alerts, glyph: 'attention',
        tone: state.summary.budget_alerts ? 'warn' : '', open: homeOpen('Review budgets', 'data-view="budget"'),
        visual: homePips(state.summary.budget_alerts, 'budget alerts')})}] : [];
  const claims = d?.owed_to_you_paise ? [{tone: '', html: homeMetric({title: 'Owed to you', value: homeRs(d.owed_to_you_paise),
    glyph: 'payment', open: navCanOpen('myclaims') ? homeOpen('View claims', 'data-view="myclaims"') : ''})}] : [];
  // One strip. What needs a look comes first, then the rest in their usual order.
  const rank = {critical: 0, warn: 1};
  const tiles = [...homeStudioMetrics(false, projectFigure, taskFigure), ...figures.map(w => ({tone: w.tone, html: homeWidget(w)})), ...claims, ...budget]
    .map((tile, i) => ({...tile, i})).sort((a, z) => (rank[a.tone] ?? 2) - (rank[z.tone] ?? 2) || a.i - z.i);
  const metrics = tiles.map(tile => tile.html).join('');
  const updates = lists.filter(w => w.rows.length && w !== health && !(w.key === 'my_tasks' && state.home.day))
    .map(homeWidget).join('');
  const portfolio = health?.rows.length ? homeHealthPanel(health) : '';
  const budgetPanel = homeBudgetPanel();
  const stages = homeStageBars();
  const recent = navCanOpen('activity') && state.activity?.some(a => !ACTIVITY_BOOKKEEPING.has(a.action))
    ? `<section class="panel hub-list"><div class="panel-head"><h2 class="panel-title">Recent activity</h2>
        ${homeOpen('View all', 'data-view="activity"')}</div><div class="panel-body">${homeFeed(3)}</div></section>` : '';
  const quiet = lists.filter(w => !w.rows.length);
  const clear = quiet.length ? `<div class="hm-clear" aria-label="Nothing waiting">
    <span class="hm-clear-label">Nothing waiting:</span>${quiet.map(w => w.screen && navCanOpen(w.screen)
      ? `<button type="button" class="hm-clear-pill" data-view="${esc(w.screen)}">${icon('done', 14)}<span>${esc(w.empty)}</span></button>`
      : `<span class="hm-clear-pill">${icon('done', 14)}<span>${esc(w.empty)}</span></span>`).join('')}</div>` : '';
  const priority = ['snags_urgent', 'approvals', 'tasks_overdue', 'my_tasks', 'money_waiting', 'unmatched_payments']
    .map(key => widgets.find(w => w.key === key))
    .find(w => w && navCanOpen(w.screen) && (w.kind === 'metric' ? w.value > 0 : w.rows.length));
  const count = priority?.kind === 'list' ? priority.rows.length + (priority.more || 0) : priority?.value;
  // One next step. When the My work brief is shown, your own tasks are a step into My work (it holds today's tasks too), so
  // Home never offers "Open Today" and "Open My work" side by side. Something more urgent (approvals, snags, money) still leads.
  // "Full agenda" still opens Today.
  const mine = homeBrief && (!priority || priority.key === 'my_tasks');
  const next = mine ? homeLink('mywork', 'Open My work', 'task', 'btn-primary')
    : priority ? homeLink(priority.screen, HOME_WIDGET_LINKS[priority.key], HOME_WIDGET_ICONS[priority.key] || 'task', 'btn-primary')
    : homeLink('today', 'Open Today', 'overdue', 'btn-primary');
  const greeting = studioGreeting();   // the Studio's clock, as the My work brief and Ask use
  const first = state.user?.display_name?.trim().split(/\s+/)[0];
  const heading = homeHeading(first ? `${greeting}, ${first}` : greeting, '', '', d?.date);
  const overdue = state.home.day?.items?.filter(item => item.reason === 'overdue').length || 0;
  const reminder = overdue ? `${overdue} overdue ${overdue === 1 ? 'task' : 'tasks'} on your agenda.`
    : state.home.day?.items?.length ? 'Your agenda is ready. Choose a task to get started.' : state.user?.role === 'viewer' ? 'Nothing on your agenda today.' : 'Check your agenda and plan your next task.';
  const day = d && studioDay(state.home.day);
  const focus = widgets.filter(w => w.kind === 'metric' && ['critical', 'warn'].includes(w.tone) && w.screen && navCanOpen(w.screen));
  const attentionWidgets = focus.filter(w => w !== priority);
  const attention = attentionWidgets.map(w => `<li class="hm-row hm-rail-${esc(w.tone)}"><span class="hm-ico hm-ico-${esc(w.tone)}">${icon(HOME_WIDGET_ICONS[w.key] || 'attention', 16)}</span><div class="hm-grow"><strong>${esc(w.title)} · ${esc(w.value)}</strong>
    ${w.detail ? `<p class="hub-empty">${esc(w.detail)}</p>` : ''}</div>
    ${homeOpen(HOME_WIDGET_LINKS[w.key] || 'Review', `data-view="${esc(w.screen)}"`)}</li>`).join('');
  const allRisks = (health?.rows || []).filter(row => row.tone !== 'good'), riskRows = allRisks.slice(0, 3);
  const riskTotal = counts ? counts.late + counts.risk : allRisks.length;
  const risks = riskRows.map(row =>
    `<li class="hm-row hm-rail-${esc(row.tone || 'none')}"><span class="hm-ico hm-ico-${esc(row.tone || 'none')}">${icon('projects', 16)}</span><div class="hm-grow"><strong>${esc(row.title || row.label)}</strong><p class="hub-empty">${esc(row.status)}</p></div>
      ${homeOpen('View project', `data-home-project="${Number(row.project_id)}"`)}</li>`).join('');
  const riskHead = riskTotal ? `<p class="studio-lead">Projects · ${[counts?.late && `${counts.late} late`, counts?.risk && `${counts.risk} at risk`].filter(Boolean).join(', ') || riskTotal}</p>` : '';
  const riskMore = riskTotal > riskRows.length ? `<p class="hm-more">${homeOpen(`See all ${riskTotal} projects`, 'data-view="projects"')}</p>` : '';
  const severity = (() => {   // counted by how urgent they are: every late project counts, also those the short list below leaves out
    const tones = [priority && (priority.tone || 'warn'), ...attentionWidgets.map(w => w.tone)].filter(Boolean);
    const urgent = tones.filter(t => t === 'critical').length + (counts ? counts.late : allRisks.filter(r => r.tone === 'critical').length);
    const warn = tones.filter(t => t === 'warn').length + (counts ? counts.risk : allRisks.filter(r => r.tone === 'warn').length);
    if (!urgent && !warn) return '';
    return `<div class="hm-severity">${homeSegs([[urgent, 'hm-late'], [warn, 'hm-risk']], `${urgent} urgent, ${warn} to look at`)}
      <span class="hm-counts">${urgent ? `<span class="hm-count-bad">${urgent} urgent</span>` : ''}${warn ? `<span class="hm-count-warn">${warn} to look at</span>` : ''}</span></div>`;
  })();
  const status = state.home.failed
    ? '<div class="notice fail" role="alert">Home updates could not be loaded. <button type="button" class="btn btn-secondary btn-sm" data-home="retry">Try again</button></div>'
    : '<div class="loading" role="status">Loading studio updates…</div>';
  const grid = (budgetPanel || '') + updates;
  const phone = Boolean(window.matchMedia?.('(max-width: 740px)').matches);      // the figures and what needs attention come first there
  return `<div class="studio-home">
    <div class="studio-top">${heading}${homeActionRail()}</div>
    ${currentHomePhoto() ? `<section class="site-quick-actions" aria-label="Photo upload">${homePhotoControls()}</section>` : ''}
    ${state.user?.role === 'viewer' ? '<p class="hm-note">You can look at projects but not change anything. Ask the owner if you need more access.</p>' : ''}
    ${phone ? '' : homeFirstSteps(d)}
    ${studioContinue()}
    ${metrics ? `<section class="hub-home-snapshot" aria-label="Studio snapshot"><div class="hub-metrics kpi-n${Math.min(tiles.length, 9)}">${metrics}</div></section>` : ''}
    ${d ? homeWeekRuler(week) : ''}
    ${d ? `<div class="studio-pair">
      <section class="panel hub-list studio-focus">
        <div class="panel-head"><h2 class="panel-title">${priority || focus.length || overdue || risks ? 'Needs attention' : 'Your next step'}</h2>
        <div class="hub-heading-actions">${next}</div></div>
        ${severity}
        <div class="panel-body">
          ${priority ? homePriority(priority, count, homeBrief) : !focus.length && !risks && !homeBrief ? `<p class="hub-empty">${esc(reminder)}</p>` : ''}
          ${attention ? `<ul>${attention}</ul>` : ''}
          ${risks ? `${riskHead}<ul>${risks}</ul>${riskMore}` : ''}
          ${homeBrief}
        </div>
      </section>${day || ''}
    </div>` : status}
    ${phone ? homeFirstSteps(d) : ''}
    ${portfolio || stages ? `<div class="studio-pair">${portfolio}${stages}</div>` : ''}
    ${recent}
    ${grid ? `<div class="home-grid">${grid}</div>` : ''}
    ${clear}
  </div>`;
}

/* What comes first, with what it is about: a heading alone tells nobody what to do. */
function homePriority(w, count, brief) {
  if (w.key === 'my_tasks' && brief) return '';                     // the brief under it gives the one count of today's work
  const names = w.kind === 'list' ? w.rows.slice(0, 2).map(r => r.title || r.label).join('; ') : w.detail;
  return `<p class="studio-lead">${esc(w.title)} · ${esc(count)}</p>${names ? `<p class="hub-empty">${esc(names)}${Number(count) > 2 ? ' and more' : ''}</p>` : ''}`;
}

// Projects counted by stage, from the same project list and stage order the server sends.
function homeStageBars() {
  const stages = state.facts?.project_stages || [];
  const projects = state.projects || [];
  if (!stages.length || !projects.length || !navCanOpen('projects')) return '';
  const rows = stages.map(s => [s, projects.filter(p => p.stage === s).length]).filter(([, n]) => n);
  return `<section class="panel hub-list"><div class="panel-head"><h2 class="panel-title">Projects by stage</h2>
    ${navCanOpen('projects') ? homeOpen('All projects', 'data-view="projects"') : ''}</div>
    <div class="panel-body"><ul>${rows.map(([s, n]) => `<li class="hm-bullet"><div class="hm-bullet-top"><span>${esc(s)}</span><strong>${n}</strong></div>
      <progress class="hm-bar" max="${projects.length}" value="${n}" aria-label="${esc(s)}: ${n} of ${projects.length} projects"></progress></li>`).join('')}</ul></div></section>`;
}


const _homeRender = render;
render = function () {
  if (state.view === 'overview') state.view = 'home';   // Overview was folded into Home; old links and saved places land there
  if (HOME_SECTION_VIEWS.includes(state.view)) {   // the other Home tabs share Home's colours and spacing
    _homeRender();
    const main = $('mainContent');
    if (main && typeof main.querySelector === 'function' && !main.querySelector(':scope > .studio-home')) {   // (the test stand-ins for the page have no real elements)
      const wrap = document.createElement('div');
      wrap.className = 'studio-home';
      while (main.firstChild) wrap.appendChild(main.firstChild);
      main.appendChild(wrap);
    }
    return;
  }
  if (state.view !== 'home') { _homeRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = homeView();
  $('breadcrumb').textContent = 'Home';
  document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === 'home'));
};

document.addEventListener('click', e => {
  const pin = e.target.closest('[data-pin]');
  if (pin) {
    const key = pin.dataset.pin;
    const pins = studioPins();
    const active = !pins.includes(key);
    studioSavePins(active ? [...pins, key] : pins.filter(value => value !== key));
    pin.setAttribute('aria-pressed', String(active));
    pin.querySelector('span').textContent = active ? '★' : '☆';
    return;
  }
  const action = e.target.closest('.studio-menu button:not([popovertarget])');
  if (action) action.closest('.studio-menu').hidePopover();
  if (e.target.closest('[data-view="home"]')) { state.home.data = null; state.home.failed = false; }
}, true);

document.addEventListener('click', e => {
  if (e.target.closest('[data-home="retry"]')) { homeLoad(); render(); return; }
  if (e.target.closest('[data-home="setup-company"]')) { companyNeeded(); return; }
  if (e.target.closest('[data-home="ask"]')) { senseOpenAskDrawer(); return; }
  if (e.target.closest('[data-home="photo"]')) { $('homeCamera')?.click(); return; }
  if (e.target.closest('[data-home="retry-photo"]')) { void sendHomePhoto(currentHomePhoto()); return; }
  if (e.target.closest('[data-home="discard-photo"]')) { state.home.photo = null; render(); return; }
  if (e.target.closest('[data-home="photo-inbox"]')) {
    state.ib.open = null;
    state.ib.items = null;
    state.ib.table = null;
    switchView('inbox');
    return;
  }
  const portal = e.target.closest('[data-home="portal"]');
  if (portal) { paFocus(Number(portal.dataset.id), portal.dataset.tab); return; }      // opens that project's page, at its Client portal
  const project = e.target.closest('[data-home-project]');
  if (project) {
    const id = Number(project.dataset.homeProject);
    state.home.recent = [id, ...(state.home.recent || []).filter(value => value !== id)].slice(0, 3);
    openProject(id);
    return;
  }
});

async function sendHomePhoto(pending) {
  if (!pending || pending.busy || pending !== currentHomePhoto()) return;
  pending.busy = true;
  if (HOME_TABS.includes(state.view)) render();
  try {
    if (!pending.body) {
      const compressed = await ppShrink(pending.photo);
      const filename = pending.photo.name.replace(/\.[^.]+$/, '') + '.jpg';
      const base64 = await ppBase64(compressed);
      if (pending !== currentHomePhoto()) return;
      pending.body = JSON.stringify({filename, base64, request_id: pending.requestId});
      pending.photo = null;
    }
    const saved = await api('/api/intake/upload', {method: 'POST', body: pending.body});
    if (pending !== currentHomePhoto()) return;
    if (!saved?.id) throw new Error('No upload confirmation was returned.');
    state.home.photo = null;
    state.ib.items = null;
    if (HOME_TABS.includes(state.view)) {
      state.ib.open = saved;
      state.ib.table = null;
      switchView('inbox');
    }
    notify('Photo added to your inbox.');
  } catch (error) {
    if (pending !== currentHomePhoto()) return;
    pending.error = pending.body && (!error.status || error.status >= 500)
      ? 'The photo may already be in Inbox. Check Inbox, or retry this same upload.'
      : error.message || 'The photo could not be prepared.';
  } finally {
    pending.busy = false;
    if (pending === currentHomePhoto() && HOME_TABS.includes(state.view)) render();
  }
}

document.addEventListener('change', event => {
  const input = event.target;
  if (input.id !== 'homeCamera' || !input.files.length || currentHomePhoto()) return;
  state.home.photo = {session: state.session, requestId: formRequestKey(), photo: input.files[0]};
  input.value = '';
  void sendHomePhoto(state.home.photo);
});

document.addEventListener('input', event => {
  if (!event.target.matches('#studio-jump input')) return;
  const menu = event.target.closest('.studio-menu');
  const query = event.target.value.trim().toLowerCase();
  let matches = 0;
  menu.querySelectorAll('.studio-destination, .studio-project-links button').forEach(button => {
    button.hidden = !button.textContent.toLowerCase().includes(query);
    if (!button.hidden) matches++;
  });
  menu.querySelector('[role="status"]').hidden = matches > 0;
});

// Keep Escape inside the open menu so the shell does not move focus to the profile.
window.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || state.view !== 'home') return;
  const menu = document.querySelector('.studio-menu:popover-open');
  if (!menu) return;
  event.preventDefault();
  event.stopPropagation();
  menu.hidePopover();
  document.querySelector(`[popovertarget="${menu.id}"]`)?.focus({preventScroll: true});
}, true);

document.addEventListener('beforetoggle', event => {
  if (event.target.id !== 'studio-jump' || event.newState !== 'open') return;
  const destinations = event.target.querySelector('.studio-destinations');
  if (destinations) destinations.outerHTML = homeShortcuts();
  const input = event.target.querySelector('input');
  input.value = '';
  input.dispatchEvent(new Event('input', {bubbles: true}));
}, true);

document.addEventListener('keydown', event => {
  const menu = event.target.closest('#studio-jump');
  if (!menu || !['ArrowDown', 'ArrowUp', 'Enter'].includes(event.key)) return;
  const results = [...menu.querySelectorAll('.studio-destination:not([hidden]) [data-view], [data-home-project]:not([hidden])')];
  if (!results.length) return;
  if (event.key === 'Enter') {
    if (event.target.matches('input')) { event.preventDefault(); results[0].click(); }
    return;
  }
  event.preventDefault();
  const index = results.indexOf(event.target);
  const next = event.key === 'ArrowDown' ? index + 1 : (index < 0 ? results.length : index) - 1;
  results[(next + results.length) % results.length].focus();
});

// "Enter opening balances" on the first steps: the journal form, with its opening-balances box already ticked.
document.addEventListener('click', async e => {
  if (!e.target.closest('[data-action="books-opening"]')) return;
  await senseOpenAction('journal');
  const box = document.querySelector('#senseDrawerBody #bkJournalForm [name="opening"]');
  if (box && !box.checked) box.click();
});
