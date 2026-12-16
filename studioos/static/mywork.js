'use strict';
/* StudioOS Inbox › My work: personal execution workspace built over existing ERP records.
   Read-only view; every action opens the source record, starts the existing timer, or opens Ask StudioOS.
   Zero inline styles (strict CSP). Loaded after home.js and before nav.js. */

Object.assign(state, {
  mywork: {
    data: null,
    section: 'today',
    period: 'all',
    projectId: '',
    workType: '',
    view: 'list',
    assignedSub: 'all',
    loading: false,
    error: '',
    loadedQuery: null,
  },
  myworkBrief: null,
});

const MW_SECTIONS = [
  ['today', 'Today'],
  ['assigned', 'Assigned to me'],
  ['waiting_blocked', 'Waiting & blocked'],
  ['approvals', 'Reviews & approvals'],
  ['upcoming', 'Upcoming'],
  ['done_recently', 'Done recently'],
];

const MW_PERIODS = [
  ['all', 'Any time'],
  ['today', 'Due today'],
  ['week', 'This week'],
  ['overdue', 'Overdue'],
];

// Empty-state copy per section: say what belongs here and what to do next.
const MW_EMPTY = {
  today: ['Nothing due today', 'Pick something from Assigned to me, or ask AI what to do next.'],
  assigned: ['Nothing assigned to you', 'Work that others assign to you shows up here.'],
  waiting_blocked: ['Nothing is blocked', 'Items waiting on someone else, or held up by a dependency, show up here.'],
  approvals: ['No reviews waiting', 'Reviews and approvals sent to you show up here.'],
  upcoming: ['Nothing coming up', 'Work due after this week shows up here.'],
  done_recently: ['Nothing finished yet', 'Work you finish shows up here for a while.'],
};

const MW_TYPE_LABELS = {
  task: 'Task',
  review: 'Review',
  snag: 'Snag',
  approval: 'Change request',
  money_approval: 'Money approval',
  timesheet_approval: 'Timesheet',
  drawing_revision: 'Drawing revision',
  site_report: 'Site report',
};

const MW_PRIO_TONE = {critical: 'critical', high: 'warn', medium: '', low: 'gray'};
const MW_STATUS_LABEL = {
  open: 'Open',
  in_progress: 'In progress',
  in_review: 'In review',
  blocked: 'Blocked',
  waiting: 'Waiting',
  done: 'Done',
};

const MW_ASK_PROMPTS = [
  'What are the five most important things I should do today?',
  'Which of my tasks are holding up other people?',
  'Am I overloaded this week?',
];

let mwRequestSeq = 0;

function mwVisitKey() {
  return 'studioos-mywork-seen:' + (state.user?.username || 'user');
}

function mwLastVisit() {
  try { return localStorage.getItem(mwVisitKey()) || ''; } catch (_) { return ''; }
}

function mwMarkVisited() {
  try { localStorage.setItem(mwVisitKey(), new Date().toISOString()); } catch (_) {}
}

// '2026-12-07' -> '7 Dec'. Parsed as a local date so the day never shifts.
function mwShortDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ''));
  if (!m) return String(iso || '');
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
    .toLocaleDateString('en-IN', {day: 'numeric', month: 'short'});
}

// When a finished item was finished, as the person's own day. A stored time with no zone is UTC.
function mwDoneDay(stamp) {
  const raw = String(stamp || '').trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return mwShortDate(raw);
  const d = new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : raw.replace(' ', 'T') + 'Z');
  return Number.isNaN(d.getTime()) ? raw : d.toLocaleDateString('en-IN', {day: 'numeric', month: 'short'});
}

function mwPriorityLabel(p) {
  const s = String(p || '');
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function mwWhen(item) {
  if (item.status === 'done' && item.completed_at) return `Done ${mwDoneDay(item.completed_at)}`;
  if (!item.due_date) return 'No due date';
  const today = state.mywork.data?.date;
  if (today && item.status !== 'done') {
    const days = Math.round((Date.parse(today) - Date.parse(item.due_date)) / 86400000);
    if (item.overdue && days > 0) return days === 1 ? '1 day late' : `${days} days late`;
    if (days === 0) return 'Due today';
  }
  return `Due ${mwShortDate(item.due_date)}`;
}

function mwElapsed(startedAt) {
  const mins = Math.max(0, Math.floor((Date.now() - Date.parse(startedAt)) / 60000));
  if (mins < 1) return 'less than a minute';
  return mins < 60 ? `${mins} min` : `${Math.floor(mins / 60)} h ${mins % 60} min`;
}

// The buttons for one item, most likely next step first. Rows, the top block and the details panel all use this,
// so a thing is always called the same and does the same. `primary` styles the first button as the main one.
function mwActions(item, primary = false) {
  const out = [];
  const add = (attrs, label) => out.push(`<button type="button" class="btn ${primary && !out.length ? 'btn-primary' : 'btn-secondary'} btn-sm" ${attrs}>${label}</button>`);
  const src = item.source || {};
  const id = Number(src.entity_id);
  if (src.entity_type === 'task' && id) {
    const timer = state.mywork.data?.timer;
    if (timer && timer.task_id === id) add('data-mw-stop', 'Stop timer');
    else if (!timer && item.can_time) add(`data-mw-timer="${id}"`, 'Start timer');
    if (item.pending_done) out.push('<span class="mw-waiting">Done, waiting for approval</span>');
    else if (item.can_complete && item.status !== 'in_review') {
      if (item.needs_review) add(`data-mw-task="${id}"`, 'Submit for review');
      else add(`data-mw-done="${id}"`, 'Mark done');
    }
    add(`data-mw-task="${id}"`, 'Open task');
  } else if (src.entity_type === 'ticket' && id) {
    add(`data-mw-ticket="${id}"`, item.can_decide ? 'Review' : 'Open request');
  } else if (src.screen) {
    add(`data-mw-source-screen="${esc(src.screen)}" data-mw-source-project="${item.project_id ? Number(item.project_id) : ''}" data-mw-source-tab="${esc(src.tab || '')}"`, 'Open record');
  }
  return out.join('');
}

// The top of the page: the one thing to do now, or the thing you are already timing.
function mwFocus(d) {
  const timer = d.timer;
  const item = timer ? timer.item : d.next_item;
  const brief = d.brief || {};
  const title = timer ? timer.title : item?.title;
  const hello = [brief.greeting, brief.headline].filter(Boolean).join(' ');
  const facts = timer
    ? `Timer running for <span data-mw-elapsed="${esc(timer.started_at)}">${esc(mwElapsed(timer.started_at))}</span>`
    : item ? `${esc(item.project_name || 'Personal')}, <span class="${item.overdue ? 'mw-late' : ''}">${esc(mwWhen(item).replace(/^(Due|No)/, w => w.toLowerCase()))}</span>` : '';
  const buttons = item ? mwActions(item, true) : (timer ? '<button type="button" class="btn btn-primary btn-sm" data-mw-stop>Stop timer</button>' : '');
  const more = (brief.lines || []).filter(l => !item || l.item_id !== item.id).map(l =>
    `<li><span>${esc(String(l.text ?? '').replace(/^[\s\u2022\u00b7*\-\u2013\u2014]+/, ''))}</span>${l.item_id ? `<button type="button" class="cx-link" data-mw-open="${esc(l.item_id)}">Open</button>` : ''}</li>`
  ).join('');
  const heading = !title ? 'Nothing waiting for you right now'
    : item ? `<button type="button" class="mw-focus-open" data-mw-open="${esc(item.id)}">${esc(title)}</button>` : esc(title);
  return `<section class="mw-focus${timer ? ' mw-focus-running' : ''}" aria-label="${timer ? 'Timer running' : 'Do this next'}">
    ${hello ? `<p class="mw-focus-hello">${esc(hello)}</p>` : ''}
    <h2 class="mw-focus-title">${heading}</h2>
    ${facts ? `<p class="mw-focus-facts">${facts}</p>` : ''}
    <div class="mw-focus-actions">${buttons}</div>
    ${more ? `<ul class="mw-focus-more">${more}</ul>` : ''}
    ${brief.written_by === 'ai' ? '<div class="mw-brief-ai-note">Written by AI from your work list</div>' : ''}
  </section>`;
}

function mwHasFilters() {
  const mw = state.mywork;
  return mw.period !== 'all' || Boolean(mw.projectId) || Boolean(mw.workType) || mw.assignedSub !== 'all';
}

function mwQuery(mw) {
  const params = new URLSearchParams();
  params.set('section', mw.section);
  params.set('period', mw.period);
  params.set('view', mw.view);
  if (mw.projectId) params.set('project_id', mw.projectId);
  if (mw.workType) params.set('work_type', mw.workType);
  return params;
}

async function mwLoad(forceRefresh = false) {
  const mw = state.mywork;
  const seq = ++mwRequestSeq;
  mw.loading = true;
  mw.error = '';
  const params = mwQuery(mw);
  const query = params.toString();
  const since = mwLastVisit();
  if (since && !forceRefresh) params.set('since', since);
  try {
    const data = await api('/api/my-work?' + params.toString());
    if (seq !== mwRequestSeq) return;   // a newer request has already answered; ignore this one
    mw.data = data;
    mw.error = '';
    mw.loadedQuery = query;
    if (data && data.brief) state.myworkBrief = data.brief;
    if (data && data.counts) {
      state.inboxCounts = {...(state.inboxCounts || {}), mywork: data.counts.today || 0};
    }
    mwMarkVisited();
  } catch (err) {
    if (seq !== mwRequestSeq) return;
    // The last successful response is usable only for its own query.
    mw.error = err.message || 'Could not load your work.';
  } finally {
    if (seq === mwRequestSeq) mw.loading = false;
  }
}

// Show the in-flight state on the current screen, then fetch and redraw.
async function mwRefetch(forceRefresh = false) {
  const request = mwLoad(forceRefresh);
  render();
  await request;
  render();
}

async function mwLoadBrief(refresh = false) {
  if (!state.user || state.user.role === 'viewer') return null;
  try {
    const b = await api('/api/my-work/brief' + (refresh ? '?refresh=1' : ''));
    state.myworkBrief = b;
    return b;
  } catch (_) {
    return null;
  }
}

// The short version shown on Home. My work itself leads with mwFocus instead.
function mwBriefCard(brief) {
  if (!brief) return '';
  // F23: each line already gets a dot from the stylesheet, so a leading bullet in the text would show two.
  const plain = text => String(text ?? '').replace(/^[\s\u2022\u00b7*\-\u2013\u2014]+/, '');
  const lines = (brief.lines || []).map(l =>
    `<li><span>${esc(plain(l.text))}</span>${l.item_id ? `<button type="button" class="cx-link" data-mw-open="${esc(l.item_id)}">Open</button>` : ''}</li>`
  ).join('');
  const actions = `<button type="button" class="btn btn-primary btn-sm" data-mw-go="mywork">Open My work</button>`;
  return `<section class="mw-brief" aria-label="Your daily brief">
    <div class="mw-brief-head">
      <div>
        <h2 class="mw-brief-title">${esc(brief.greeting || 'Your work briefing')}</h2>
        <p class="mw-brief-headline">${esc(brief.headline || '')}</p>
      </div>
      <div class="mw-brief-actions">${actions}</div>
    </div>
    ${lines ? `<ul class="mw-brief-lines">${lines}</ul>` : ''}
    ${brief.written_by === 'ai' ? '<div class="mw-brief-ai-note">Written by AI from your work list</div>' : ''}
  </section>`;
}

// One row = one item. The main area opens the details drawer; the buttons on the
// right do the item's most likely next step without a second click.
function mwRow(item) {
  const typeLabel = MW_TYPE_LABELS[item.work_type] || item.work_type;
  const statusLabel = MW_STATUS_LABEL[item.status] || item.status;
  const edge = item.overdue ? 'mw-row--overdue'
    : (item.status === 'blocked' || item.status === 'waiting') ? 'mw-row--blocked' : '';
  const badges = [
    pill(typeLabel, 'gray'),
    item.priority === 'critical' || item.priority === 'high' ? pill(mwPriorityLabel(item.priority), MW_PRIO_TONE[item.priority] || '') : '',
    item.status !== 'open' ? pill(statusLabel, item.status === 'blocked' || item.status === 'waiting' ? 'warn' : item.status === 'done' ? 'good' : '') : '',
  ].filter(Boolean).join(' ');
  const due = esc(mwWhen(item));
  const blocking = item.dependency?.blocking?.length
    ? `<span class="mw-row-impact">Blocking ${Number(item.dependency.blocking.length)}</span>` : '';
  const waiting = item.waiting_on ? `<span>Waiting on ${esc(item.waiting_on)}</span>` : '';
  const facts = [
    `<span>${esc(item.project_name || 'Personal')}</span>`,
    item.overdue ? `<span class="mw-row-overdue">${due}</span>` : `<span>${due}</span>`,
    item.impact ? `<span class="mw-row-impact">${esc(item.impact)}</span>` : '',
    blocking,
    waiting,
  ].filter(Boolean).join('');

  const actions = mwActions(item);

  return `<article class="mw-row ${edge}">
    <button type="button" class="mw-row-main" data-mw-open="${esc(item.id)}">
      <span class="mw-row-top">
        <span class="mw-row-title">${esc(item.title)}</span>
        <span class="mw-row-meta">${badges}</span>
      </span>
      <span class="mw-row-facts">${facts}</span>
      <span class="mw-row-next"><span class="mw-row-next-label">Next:</span> ${esc(item.next_action || 'Open to see details')}</span>
    </button>
    ${actions ? `<div class="mw-row-actions">${actions}</div>` : ''}
  </article>`;
}

function mwPlanView(plan) {
  const groups = (plan || []).filter(g => g.items.length);
  if (!groups.length) {
    return empty('☑', 'Nothing to plan', 'No open work matches your filters. Clear the filters to see everything.');
  }
  return groups.map(g => `<section class="panel mw-plan-group">
    <div class="panel-head"><div class="mw-plan-head"><div class="panel-title">${esc(g.title)} (${g.items.length})</div><div class="panel-sub">${esc(g.subtitle)}</div></div></div>
    <div class="panel-body"><div class="mw-list">${g.items.map(mwRow).join('')}</div></div>
  </section>`).join('');
}

function mwNeedsAttention(list) {
  if (!list || !list.length) {
    return `<section class="panel"><div class="panel-head"><div class="panel-title">Needs attention</div></div><div class="panel-body"><p class="muted">Nothing is blocked and no one is waiting on you.</p></div></section>`;
  }
  const rows = list.map(a => `<li class="mw-attn-item">
    <span>${pill(a.kind === 'blocking_others' ? 'Waiting on you' : 'Blocked', a.kind === 'blocking_others' ? 'critical' : 'warn')}</span>
    <button type="button" data-mw-open="${esc(a.item_id)}">${esc(a.title)}</button>
    <span class="muted">${esc(a.project_name ? a.project_name + ' · ' : '')}${esc(a.detail)}</span>
  </li>`).join('');
  return `<section class="panel"><div class="panel-head"><div class="panel-title">Needs attention</div></div><div class="panel-body"><ul class="mw-attn-list">${rows}</ul></div></section>`;
}

function mwAskPanel() {
  const chips = MW_ASK_PROMPTS.map(q => `<button type="button" class="mw-ask-chip" data-mw-ask="${esc(q)}">${esc(q)}</button>`).join('');
  return `<section class="panel">
    <div class="panel-head"><div class="panel-title">Ask AI about your work</div><div class="panel-sub">Opens Ask StudioOS with your question ready.</div></div>
    <div class="panel-body"><div class="mw-ask-chips">${chips}</div></div>
  </section>`;
}

function mwCycleLinks() {
  return `<section class="panel">
    <div class="panel-head"><div class="panel-title">Log your day</div><div class="panel-sub">Time you track and your end-of-day status.</div></div>
    <div class="panel-body"><div class="mw-ask-chips">
      <button type="button" class="btn btn-secondary btn-sm" data-mw-nav="mytime">My time &amp; timer</button>
      <button type="button" class="btn btn-secondary btn-sm" data-mw-nav="today">End-of-day status</button>
    </div></div>
  </section>`;
}

function mwEmptyState(section, filtered) {
  const [title, hint] = MW_EMPTY[section] || ['Nothing here', 'No work items match this section.'];
  const clear = filtered ? `<button type="button" class="btn btn-secondary btn-sm mw-empty-action" data-mw="clear-filters">Clear filters</button>` : '';
  return `<div class="mw-empty"><strong>${esc(title)}</strong><p class="muted">${esc(hint)}</p>${clear}</div>`;
}

function myworkView() {
  const mw = state.mywork;
  const alert = message => `<div class="mw-alert" role="alert"><span>${message} ${esc(mw.error)}</span><button type="button" class="btn btn-secondary btn-sm" data-mw="refresh">Try again</button></div>`;
  if (!mw.data && mw.error) {
    return head('My work', 'What you are responsible for and what to do next.') + alert('Could not load your work.');
  }
  if (!mw.data && !mw.loading) {
    mwLoad().then(render);
    return head('My work', 'What you are responsible for, what to do next, and what is stopping you.') + '<div class="loading">Loading your work…</div>';
  }
  if (!mw.data) {
    return head('My work', 'Loading your work…') + '<div class="loading">Loading…</div>';
  }
  const d = mw.data;
  const counts = d.counts || {};
  const inPlan = mw.view === 'plan';
  const sub = `${homeDate(d.date)} · ${d.role_label || d.role} view`;

  const matches = mw.loadedQuery === null || mw.loadedQuery === mwQuery(mw).toString();
  const refreshAlert = mw.error
    ? alert(matches ? 'Could not refresh your work. Showing the last list that loaded.' : 'Could not load work for these filters.')
    : '';

  const kpis = `<div class="mw-kpis" role="group" aria-label="Sections">${MW_SECTIONS.map(([key, label]) =>
    `<button type="button" class="mw-kpi" data-mw-section="${esc(key)}" aria-pressed="${!inPlan && mw.section === key}">
      <span class="mw-kpi-val">${Number(counts[key] || 0)}</span>
      <span class="mw-kpi-label">${esc(label)}</span>
    </button>`
  ).join('')}</div>`;

  const periodPills = MW_PERIODS.map(([key, label]) =>
    `<button type="button" class="mw-pill" data-mw-period="${esc(key)}" aria-pressed="${mw.period === key}">${esc(label)}</button>`
  ).join('');

  const viewSwitch = `<div class="mw-pills" role="group" aria-label="Layout">` +
    [['list', 'List'], ['plan', 'Day plan']].map(([key, label]) =>
      `<button type="button" class="mw-pill" data-mw-view="${key}" aria-pressed="${mw.view === key}">${label}</button>`
    ).join('') + `</div>`;

  const projOpts = `<option value="">All projects</option>` + (d.projects || []).map(p =>
    `<option value="${Number(p.id)}"${String(mw.projectId) === String(p.id) ? ' selected' : ''}>${esc(p.name)}</option>`
  ).join('');
  const typeOpts = `<option value="">All types</option>` + (d.work_types || []).map(t =>
    `<option value="${esc(t)}"${mw.workType === t ? ' selected' : ''}>${esc(MW_TYPE_LABELS[t] || t)}</option>`
  ).join('');

  const changedBadge = d.changed_count > 0
    ? `<span class="tag ai">${Number(d.changed_count)} updated since your last visit</span>`
    : '';
  const clearBtn = mwHasFilters() ? `<button type="button" class="mw-clear-btn" data-mw="clear-filters">Clear filters</button>` : '';

  const assignedSubSelect = !inPlan && mw.section === 'assigned'
    ? `<select class="mw-select" id="mwSubFilter" aria-label="Filter assigned status">` +
      [['all', 'All statuses'], ['open', 'Not started'], ['in_progress', 'In progress'], ['in_review', 'In review'], ['blocked', 'Blocked'], ['waiting', 'Waiting']].map(([k, l]) =>
        `<option value="${esc(k)}"${mw.assignedSub === k ? ' selected' : ''}>${esc(l)}</option>`
      ).join('') + `</select>` : '';

  const toolbar = `<section class="mw-toolbar" aria-label="My work controls">
    <div class="mw-toolbar-left">
      ${inPlan ? '<span class="mw-toolbar-hint">Day plan: all open work, most urgent first</span>' : `
      <span class="mw-toolbar-label" id="mwDueLabel">Due</span>
      <div class="mw-pills" role="group" aria-labelledby="mwDueLabel">${periodPills}</div>`}
      ${changedBadge}
    </div>
    <div class="mw-toolbar-right">
      ${viewSwitch}
      ${assignedSubSelect}
      <select class="mw-select" id="mwProjectFilter" aria-label="Filter by project">${projOpts}</select>
      <select class="mw-select" id="mwTypeFilter" aria-label="Filter by work type">${typeOpts}</select>
      ${clearBtn}
    </div>
  </section>`;

  if (!matches) {
    const status = mw.loading ? '<div class="loading" role="status">Loading work for these filters…</div>' : '';
    return head('My work', sub) + refreshAlert + toolbar + status;
  }

  let items = d.items || [];
  if (!inPlan && mw.section === 'assigned' && mw.assignedSub !== 'all') {
    items = items.filter(i => i.status === mw.assignedSub);
  }

  // On Today, the item in the top block is not listed a second time.
  const shownId = (d.timer ? d.timer.item : d.next_item)?.id;
  let aboveNote = '';
  if (!inPlan && mw.section === 'today' && items.some(i => i.id === shownId)) {
    items = items.filter(i => i.id !== shownId);
    aboveNote = `<p class="muted mw-above-note">${items.length ? 'Other work to review today.' : 'The one above is all there is for today.'}</p>`;
  }

  const mainCol = inPlan
    ? mwPlanView(d.plan)
    : items.length
        ? `${aboveNote}<div class="mw-list">${items.map(mwRow).join('')}</div>`
        : aboveNote || mwEmptyState(mw.section, mwHasFilters());

  const busy = mw.loading ? ' mw-busy' : '';
  return head('My work', sub) +
    refreshAlert +
    mwFocus(d) +
    kpis +
    toolbar +
    `<div class="mw-grid${busy}" aria-busy="${mw.loading ? 'true' : 'false'}"><div class="mw-main">${mainCol}</div><aside class="mw-rail">${mwNeedsAttention(d.needs_attention)}${mwAskPanel()}${mwCycleLinks()}</aside></div>`;
}

async function mwOpenDetail(itemId) {
  const parts = String(itemId || '').split(':');
  if (parts.length < 2) return;
  const kind = parts[0];
  const rawId = parts[1];
  if (kind === 'site_report' && rawId === 'today') {
    switchView('site');
    return;
  }
  const numId = Number(rawId);
  if (!Number.isFinite(numId)) return;
  openSenseDrawer('Work item', 'Loading details…', '<div class="loading">Loading…</div>', '', 'mywork');
  const generation = SENSE_DRAWER.generation;
  const initialView = state.view;
  const isCurrent = () => SENSE_DRAWER.open && SENSE_DRAWER.kind === 'mywork' &&
    SENSE_DRAWER.generation === generation && state.view === initialView;
  try {
    const res = await api(`/api/my-work/item/${encodeURIComponent(kind)}/${numId}`);
    if (!isCurrent()) return;
    const it = res.item;
    const fields = [
      ['Work type', MW_TYPE_LABELS[it.work_type] || it.work_type],
      ['Status', (MW_STATUS_LABEL[it.status] || it.status) + (it.overdue ? ' (overdue)' : '')],
      ['Priority', mwPriorityLabel(it.priority)],
      ['Due date', it.due_date ? mwShortDate(it.due_date) : 'None'],
      ['Project', it.project_name || 'Personal'],
      ['Responsible', it.responsible_person || '—'],
      ['Assigned by', it.assigned_by || '—'],
      ['Next action', it.next_action || '—'],
      ['Expected outcome', it.expected_outcome || '—'],
      ['Waiting on', it.waiting_on || 'None'],
      ['Impact', it.impact || '—'],
      ['Attachments', String(it.attachments_count || 0)],
    ];
    const grid = `<div class="mw-drawer-grid">${fields.map(([k, v]) =>
      `<div class="mw-drawer-field"><span class="mw-drawer-label">${esc(k)}</span><span class="mw-drawer-val">${esc(v)}</span></div>`
    ).join('')}</div>`;
    const deps = (it.blocked_by_labels?.length || it.blocking_labels?.length)
      ? `<div class="sense-review-box">
          ${it.blocked_by_labels?.length ? `<p><strong>Blocked by:</strong> ${esc(it.blocked_by_labels.join(', '))}</p>` : ''}
          ${it.blocking_labels?.length ? `<p><strong>Waiting on you:</strong> ${esc(it.blocking_labels.join(', '))}</p>` : ''}
        </div>` : '';
    const hist = (res.history || []).length
      ? `<div><div class="mw-drawer-label">Recent activity</div><ul class="mw-history">${res.history.map(h =>
          `<li><strong>${esc(h.actor)}</strong>: ${esc(h.description || h.action)}${h.created_at ? ` <small class="muted">${esc(time(h.created_at))}</small>` : ''}</li>`
        ).join('')}</ul></div>` : '';

    const footBtns = [mwActions(it, true)];
    footBtns.push(`<button type="button" class="btn btn-secondary btn-sm" data-mw-ask="${esc('Help me with ' + it.title + (it.project_name ? ' (' + it.project_name + ')' : ''))}">Ask AI about this</button>`);

    openSenseDrawer(it.title, `${it.source?.label || it.id} · ${it.project_name || 'Personal'}`, grid + deps + hist, footBtns.join(''), 'mywork');
  } catch (err) {
    if (!isCurrent()) return;
    closeSenseDrawer();
    notify(err.message, true);
  }
}

const _mwRender = render;
render = function () {
  if (state.view !== 'mywork') { _mwRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = myworkView().replace(/STUDIOOS \/ [A-Z]+/, 'STUDIOOS / MY WORK');
  $('breadcrumb').textContent = 'My work';
  document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.section === 'mywork'));
};

document.addEventListener('click', async e => {
  const navTab = e.target.closest('[data-view="mywork"]');
  if (navTab) { state.mywork.data = null; return; }

  const secBtn = e.target.closest('[data-mw-section]');
  if (secBtn) {
    state.mywork.section = secBtn.dataset.mwSection;
    state.mywork.view = 'list';
    state.mywork.assignedSub = 'all';
    await mwRefetch();
    return;
  }
  const viewBtn = e.target.closest('[data-mw-view]');
  if (viewBtn) {
    state.mywork.view = viewBtn.dataset.mwView;
    await mwRefetch();
    return;
  }
  const perBtn = e.target.closest('[data-mw-period]');
  if (perBtn) {
    state.mywork.period = perBtn.dataset.mwPeriod;
    await mwRefetch();
    return;
  }
  const act = e.target.closest('[data-mw]');
  if (act) {
    const what = act.dataset.mw;
    if (what === 'refresh') {
      await mwRefetch(true);
      return;
    }
    if (what === 'clear-filters') {
      state.mywork.period = 'all';
      state.mywork.projectId = '';
      state.mywork.workType = '';
      state.mywork.assignedSub = 'all';
      await mwRefetch();
      return;
    }
  }
  const openBtn = e.target.closest('[data-mw-open]');
  if (openBtn) {
    await mwOpenDetail(openBtn.dataset.mwOpen);
    return;
  }
  const askBtn = e.target.closest('[data-mw-ask]');
  if (askBtn) {
    closeSenseDrawer();
    state.draftText = askBtn.dataset.mwAsk;
    switchView('assistant');
    const inp = $('chatInput');
    if (inp) { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
    return;
  }
  const goBtn = e.target.closest('[data-mw-go]');
  if (goBtn) {
    state.mywork.data = null;
    switchView(goBtn.dataset.mwGo);
    return;
  }
  const navBtn = e.target.closest('[data-mw-nav]');
  if (navBtn) {
    switchView(navBtn.dataset.mwNav);
    return;
  }
  const srcBtn = e.target.closest('[data-mw-source-screen]');
  if (srcBtn) {
    closeSenseDrawer();
    const screen = srcBtn.dataset.mwSourceScreen;
    const pid = Number(srcBtn.dataset.mwSourceProject);
    const tab = srcBtn.dataset.mwSourceTab || '';
    if (screen === 'projects' && pid) {
      openProject(pid, tab || undefined);
    } else {
      switchView(screen);
    }
    return;
  }
  const taskBtn = e.target.closest('[data-mw-task]');
  if (taskBtn) {
    closeSenseDrawer();
    await openTaskDetailDrawer(Number(taskBtn.dataset.mwTask));
    return;
  }
  const ticketBtn = e.target.closest('[data-mw-ticket]');
  if (ticketBtn) {
    closeSenseDrawer();
    try {
      const ticket = await api('/api/tickets/' + Number(ticketBtn.dataset.mwTicket));
      switchView('tickets');
      state.ticketDetail = ticket;
      render();
      document.getElementById('ticketReview')?.scrollIntoView();
    } catch (err) {
      notify(err.message, true);
    }
    return;
  }
  const doneBtn = e.target.closest('[data-mw-done]');
  if (doneBtn) {
    await mwDoOnce(doneBtn, async () => {
      // Same call as the task's own "Completed" step: saved now if you may approve it, otherwise sent for approval.
      const res = await api(`/api/tasks/${Number(doneBtn.dataset.mwDone)}/transition`, {method: 'POST', body: JSON.stringify({status: 'done'})});
      notify(res.applied ? 'Marked done.' : `Done is waiting for approval in Change requests (change request #${res.ticket_id}).`);
    });
    return;
  }
  const stopBtn = e.target.closest('[data-mw-stop]');
  if (stopBtn) {
    await mwDoOnce(stopBtn, async () => {
      const res = await api('/api/time/timer/stop', {method: 'POST', body: '{}'});
      notify(`Timer stopped. ${Math.floor(Number(res.minutes || 0) / 60)} h ${String(Number(res.minutes || 0) % 60).padStart(2, '0')} min is waiting for approval in Change requests (change request #${res.ticket_id}).`);
    });
    return;
  }
  const timerBtn = e.target.closest('[data-mw-timer]');
  if (timerBtn) {
    await mwDoOnce(timerBtn, async () => {
      await api('/api/time/timer/start', {method: 'POST', body: JSON.stringify({task_id: Number(timerBtn.dataset.mwTimer)})});
      notify('Timer started.');
    });
  }
});

// Run one action from a button: no double taps, say what went wrong, then show the new state.
async function mwDoOnce(button, action) {
  button.disabled = true;
  try {
    await action();
    closeSenseDrawer();
    if (state.nw) state.nw.time = null;   // My time reloads with the new timer state
    await refresh();
  } catch (err) {
    button.disabled = false;
    notify(err.message, true);
  }
}

// Anything that refreshes the app (the top button, saving in the task panel) also reloads this page.
if (typeof refresh === 'function') {
  const _mwRefresh = refresh;
  refresh = async function () {
    await _mwRefresh();
    if (state.view === 'mywork' && state.mywork.data) {
      await mwLoad(true);
      render();
    }
  };
}

if (typeof window !== 'undefined') {
  window.setInterval(() => {
    document.querySelectorAll('[data-mw-elapsed]').forEach(el => { el.textContent = mwElapsed(el.dataset.mwElapsed); });
  }, 30000);
}

document.addEventListener('change', async e => {
  if (e.target.id === 'mwProjectFilter') {
    state.mywork.projectId = e.target.value;
    await mwRefetch();
  } else if (e.target.id === 'mwTypeFilter') {
    state.mywork.workType = e.target.value;
    await mwRefetch();
  } else if (e.target.id === 'mwSubFilter') {
    state.mywork.assignedSub = e.target.value;
    render();
  }
});
