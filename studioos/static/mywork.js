'use strict';
/* StudioOS Inbox › My work: personal execution workspace built over existing ERP records.
   Read-only view; every action opens the source record, starts the existing timer, or opens Ask Sensy.
   Zero inline styles (strict CSP). Loaded after home.js and before nav.js. */

Object.assign(state, {
  mywork: {
    data: null,
    section: 'today',
    period: 'all',
    projectId: '',
    workType: '',
    view: 'plan',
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
    .toLocaleDateString('en-IN', {day: 'numeric', month: 'short'}).replace('Sept','Sep');
}

// When a finished item was finished, as the person's own day. A stored time with no zone is UTC.
function mwDoneDay(stamp) {
  const raw = String(stamp || '').trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return mwShortDate(raw);
  const d = new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : raw.replace(' ', 'T') + 'Z');
  return Number.isNaN(d.getTime()) ? raw : d.toLocaleDateString('en-IN', {day: 'numeric', month: 'short'}).replace('Sept','Sep');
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
  } else if (src.entity_type === 'drawing' && id && item.project_id) {
    if (src.sent_in) out.push('<span class="mw-waiting">Revised drawing sent, waiting for approval</span>');
    else add(`data-mw-drawing="${id}" data-project="${Number(item.project_id)}" data-revision="${esc(src.revision || '')}" data-label="${esc(src.label || 'this drawing')}"`, 'Add the revised drawing');
    add(`data-mw-source-screen="projects" data-mw-source-project="${Number(item.project_id)}" data-mw-source-tab="${esc(src.tab || '')}"`, 'Open project');
  } else if (src.screen) {
    add(`data-mw-source-screen="${esc(src.screen)}" data-mw-source-project="${item.project_id ? Number(item.project_id) : ''}" data-mw-source-tab="${esc(src.tab || '')}"`, 'Open record');
  }
  return out.join('');
}

// R0 is followed by R1, 2 by 3. A name without a number at its end is left for the person to type.
const mwNextRevision = now => /\d+$/.test(now) ? now.replace(/\d+$/, n => String(Number(n) + 1).padStart(n.length, '0')) : '';

// The revised drawing goes in where it was asked for: the file and its new revision, kept once a manager approves it.
async function mwReviseDrawing(d) {
  const form = await askFields(`Revised file for ${d.label}`,
    `<div class="field"><label for="mwRevFile">Drawing file (PDF or picture, up to 8 MB)</label><input class="form-input" id="mwRevFile" name="file" type="file" accept="application/pdf,image/jpeg,image/png" required></div>
     <div class="field"><label for="mwRevName">New revision</label><input class="form-input" id="mwRevName" name="revision" maxlength="30" required value="${esc(mwNextRevision(d.revision || ''))}"></div>`,
    'Send for review', v => !v.file?.size ? 'Choose the drawing file.' : v.file.size > 8 * 1024 * 1024 ? 'Choose a file smaller than 8 MB.' : String(v.revision || '').trim() ? '' : 'Give the new revision, like R1.');
  if (!form) return;
  try {
    const asked = await sendProjectFile(form.file, Number(d.project), {drawing_id: Number(d.mwDrawing), revision: String(form.revision).trim()}, `Revised file for ${d.label}`);
    closeSenseDrawer();
    notify('The revised drawing is sent for review.');
    if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(asked.ticket_id, `Revised file for ${d.label}`);
    await mwRefetch(true);
  } catch (err) { notify(err.message || 'That file could not be sent.', true); }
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


// The short version shown on Home. My work itself leads with mwFocus instead.
function mwBriefCard(brief, opts = {}) {
  if (!brief) return '';
  // On Home (compact) the page already greets you and has one "next step" button, so the card says neither again.
  const compact = Boolean(opts.compact);
  // F23: each line already gets a dot from the stylesheet, so a leading bullet in the text would show two.
  const plain = text => String(text ?? '').replace(/^[\s\u2022\u00b7*\-\u2013\u2014]+/, '');
  const lines = (brief.lines || []).map(l =>
    `<li><span>${esc(plain(l.text))}</span>${l.item_id ? `<button type="button" class="cx-link" data-mw-open="${esc(l.item_id)}">Open</button>` : ''}</li>`
  ).join('');
  const actions = compact ? '' : `<button type="button" class="btn btn-primary btn-sm" data-mw-go="mywork">Open My work</button>`;
  return `<section class="mw-brief" aria-label="Your daily brief">
    <div class="mw-brief-head">
      <div>
        ${compact ? '' : `<h2 class="mw-brief-title">${esc(brief.greeting || 'Your work briefing')}</h2>`}
        <p class="mw-brief-headline">${esc(brief.headline || '')}</p>
      </div>
      ${actions ? `<div class="mw-brief-actions">${actions}</div>` : ''}
    </div>
    ${lines ? `<ul class="mw-brief-lines">${lines}</ul>` : ''}
    ${brief.written_by === 'ai' ? '<div class="mw-brief-ai-note">Written by AI from your work list</div>' : ''}
  </section>`;
}

// Small pictures instead of badges: a circle that fills as work moves on, and three bars for priority.
const MW_STATUS_ICON = {
  open: ['todo', '<circle cx="8" cy="8" r="6"/>'],
  in_progress: ['prog', '<circle cx="8" cy="8" r="6"/><path d="M8 4a4 4 0 010 8z"/>'],
  in_review: ['rev', '<circle cx="8" cy="8" r="6"/><path d="M8 4a4 4 0 010 8 4 4 0 010-8z"/>'],
  blocked: ['blk', '<circle cx="8" cy="8" r="6"/><path class="mw-st-bar" d="M5 8h6"/>'],
  waiting: ['wait', '<circle class="mw-st-dash" cx="8" cy="8" r="6"/>'],
  done: ['done', '<circle cx="8" cy="8" r="6"/><path class="mw-st-tick" d="M5.2 8.2l2 2 3.6-4"/>'],
};
const MW_PRIO_BARS = {critical: 3, high: 3, medium: 2, low: 1};

function mwStatusIcon(item) {
  const [cls, shape] = MW_STATUS_ICON[item.status] || MW_STATUS_ICON.open;
  const label = MW_STATUS_LABEL[item.status] || item.status || 'Open';
  return `<svg class="mw-st mw-st-${cls}" viewBox="0 0 16 16" role="img" aria-label="${esc(label)}">${shape}</svg>`;
}

function mwPrioBars(priority) {
  const n = MW_PRIO_BARS[priority] || 0;
  if (!n) return '<span class="mw-prio" aria-hidden="true"></span>';
  return `<span class="mw-prio mw-prio-${esc(priority)}" role="img" aria-label="${esc(mwPriorityLabel(priority))} priority">${[1, 2, 3].map(b => `<i class="${b <= n ? 'on' : ''}"></i>`).join('')}</span>`;
}

// One row = one item, one line. The main area opens the details drawer; the buttons on the
// right do the item's most likely next step without a second click (shown on hover or focus on a large screen).
function mwRow(item) {
  const typeLabel = MW_TYPE_LABELS[item.work_type] || item.work_type;
  const edge = item.overdue ? 'mw-row--overdue'
    : (item.status === 'blocked' || item.status === 'waiting') ? 'mw-row--blocked' : '';
  const due = esc(mwWhen(item));
  const blocking = item.dependency?.blocking?.length
    ? `<span class="mw-row-impact">Blocking ${Number(item.dependency.blocking.length)}</span>` : '';
  const waiting = item.waiting_on ? `<span class="mw-row-waiting">Waiting on ${esc(item.waiting_on)}</span>` : '';
  const actions = mwActions(item);
  return `<article class="mw-row ${edge}">
    <button type="button" class="mw-row-main" data-mw-open="${esc(item.id)}">
      ${mwStatusIcon(item)}${mwPrioBars(item.priority)}
      <span class="mw-row-labels"><span class="mw-row-title">${esc(item.title)}</span>
        <span class="mw-row-context">${esc(item.project_name || 'Personal')}</span></span>
      <span class="mw-row-tags">${blocking}${waiting}${item.work_type && item.work_type !== 'task' ? `<span class="mw-row-type">${esc(typeLabel)}</span>` : ''}
        <span class="mw-row-proj">${esc(item.project_name || 'Personal')}</span></span>
      <span class="mw-row-due tk tk-due-${typeof tpDueInfo === 'function' ? tpDueInfo(item).tone : 'none'}">${due}</span>
    </button>
    ${actions ? `<div class="mw-row-actions">${actions}</div>` : ''}
  </article>`;
}

function mwPlanView(plan) {
  const groups = (plan || []).filter(g => g.items.length);
  if (!groups.length) {
    return typeof mwHasFilters === 'function' && mwHasFilters()
      ? empty('☑', 'Nothing to plan', 'No open work matches your filters. Clear the filters to see everything.')
      : empty('☑', 'Nothing to plan', 'No open work is in your name.');
  }
  return `<div class="mw-groups">${groups.map(g => {
    const late = g.items.filter(i => i.overdue).length;
    const bar = typeof homeSegs === 'function' ? homeSegs([[late, 'hm-late'], [g.items.length - late, 'hm-ok']], `${late} overdue of ${g.items.length}`) : '';
    return `<section class="mw-group" aria-label="${esc(g.title)}">
    <header class="mw-group-head"><h2>${esc(g.title)}</h2><span class="mw-group-count">${g.items.length}</span><span class="mw-group-sub">${esc(g.subtitle)}</span>${bar}</header>
    <div class="mw-list">${g.items.map(mwRow).join('')}</div></section>`;
  }).join('')}</div>`;
}

function mwNeedsAttention(list, waiting = 0) {
  const asks = Number(state.workQueue?.to_review) || 0;      // requests in the Inbox are people waiting too
  const inbox = asks && navCanOpen('approvals') ? `<p><button type="button" class="cx-link" data-view="approvals">${asks} ${asks === 1 ? 'request waits' : 'requests wait'} for your decision in the Inbox</button></p>` : '';
  if (!list || !list.length) {
    return `<section class="panel"><div class="panel-head"><div class="panel-title">Needs attention</div></div><div class="panel-body">${inbox}<p class="muted">${inbox ? (waiting ? 'What you are waiting for is under Blocked: chase.' : 'No task is blocked.') : waiting ? 'No one is waiting on you. What you are waiting for is under Blocked: chase.' : 'Nothing is blocked and no one is waiting on you.'}</p></div></section>`;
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
    <div class="panel-head"><div class="panel-title">Ask Sensy about your work</div><div class="panel-sub">Opens the chat with your question ready.</div></div>
    <div class="panel-body"><div class="mw-ask-chips">${chips}</div></div>
  </section>`;
}

function mwCycleLinks() {
  return `<section class="panel">
    <div class="panel-head"><div class="panel-title">Log your day</div><div class="panel-sub">Time you track and your end-of-day status.</div></div>
    <div class="panel-body"><div class="mw-ask-chips">
      <button type="button" class="btn btn-secondary btn-sm" data-mw-nav="mytime">My time &amp; timer</button>
      <button type="button" class="btn btn-secondary btn-sm" data-mw-nav="today">Today’s agenda and end-of-day status</button>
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
  // A role with no My work (a viewer) can still arrive here from a bookmark, Back or a link: say why, and where to go, without asking the server.
  if (typeof navCanOpen === 'function' && !navCanOpen('mywork')) {
    return head('My work', 'Work assigned to you appears here.') +
      empty(icon('task', 22), 'Your role has no assigned work', 'You can look at projects and their tasks. Ask the owner if you need to be given work.', {label: 'Open Projects', view: 'projects'});
  }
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
  const inPlan = mw.view === 'plan' && Boolean(d.plan);
  const sub = `${homeDate(d.date)} · ${d.role_label || d.role} view`;

  const matches = mw.loadedQuery === null || mw.loadedQuery === mwQuery(mw).toString();
  const refreshAlert = mw.error
    ? alert(matches ? 'Could not refresh your work. Showing the last list that loaded.' : 'Could not load work for these filters.')
    : '';

  const kpis = `<div class="mw-kpis" role="group" aria-label="Sections"><button type="button" class="mw-kpi" data-mw-view="plan" aria-pressed="${inPlan}">
      <span class="mw-kpi-label">All open</span></button>${MW_SECTIONS.map(([key, label]) =>
    `<button type="button" class="mw-kpi" data-mw-section="${esc(key)}" aria-pressed="${!inPlan && mw.section === key}">
      <span class="mw-kpi-val">${Number(counts[key] || 0)}</span>
      <span class="mw-kpi-label">${esc(label)}</span>
    </button>`
  ).join('')}</div>`;

  const periodPills = MW_PERIODS.map(([key, label]) =>
    `<button type="button" data-mw-period="${esc(key)}" aria-pressed="${mw.period === key}">${esc(label)}</button>`
  ).join('');

  const projOpts = `<option value="">All projects</option>` + (d.projects || []).map(p =>
    `<option value="${Number(p.id)}"${String(mw.projectId) === String(p.id) ? ' selected' : ''}>${esc(p.name)}</option>`
  ).join('');
  const typeOpts = `<option value="">All types</option>` + (d.work_types || []).map(t =>
    `<option value="${esc(t)}"${mw.workType === t ? ' selected' : ''}>${esc(MW_TYPE_LABELS[t] || t)}</option>`
  ).join('');

  const changedBadge = d.changed_count > 0
    ? `<span class="tag ai">${Number(d.changed_count)} updated since your last visit</span>`
    : '';
  const subOpts = [['all', 'All statuses'], ['open', 'Not started'], ['in_progress', 'In progress'], ['in_review', 'In review'], ['blocked', 'Blocked'], ['waiting', 'Waiting']];
  const byStatus = !inPlan && mw.section === 'assigned';
  const menu = '<div class="sb-fields">' +
    (byStatus ? uiFilterField('Status', `<select class="form-input" id="mwSubFilter" aria-label="Filter assigned status">${subOpts.map(([k, l]) => `<option value="${esc(k)}"${mw.assignedSub === k ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`) : '') +
    uiFilterField('Project', `<select class="form-input" id="mwProjectFilter" aria-label="Filter by project">${projOpts}</select>`) +
    uiFilterField('Work type', `<select class="form-input" id="mwTypeFilter" aria-label="Filter by work type">${typeOpts}</select>`) + '</div>';
  const chips = [
    ...(byStatus && mw.assignedSub !== 'all' ? [{label: 'Status', value: subOpts.find(([k]) => k === mw.assignedSub)?.[1] || mw.assignedSub, attrs: 'data-mw-off="assignedSub"'}] : []),
    ...(mw.projectId ? [{label: 'Project', value: (d.projects || []).find(p => String(p.id) === String(mw.projectId))?.name || 'Chosen project', attrs: 'data-mw-off="projectId"'}] : []),
    ...(mw.workType ? [{label: 'Type', value: MW_TYPE_LABELS[mw.workType] || mw.workType, attrs: 'data-mw-off="workType"'}] : []),
  ];
  if (!inPlan && mw.period !== 'all') chips.unshift({label: 'Due', value: (MW_PERIODS.find(([k]) => k === mw.period) || [])[1] || mw.period, attrs: 'data-mw-period="all"'});

  const toolbar = `<section class="sbar" aria-label="My work controls">
    ${inPlan ? '<span class="sb-note">All open work, most urgent first</span>' : `<div class="sb-seg sb-seg-scroll" role="group" aria-label="Due">${periodPills}</div>`}
    ${uiFilterMenu('mywork', chips.filter(c => c.label !== 'Due').length, menu)}
    ${changedBadge}
  </section>${uiFilterChips(chips, 'data-mw="clear-filters"')}`;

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

  // The item in the top strip is not listed a second time in the groups either.
  const planned = inPlan ? d.plan.map(g => ({...g, items: g.items.filter(i => i.id !== shownId)})) : null;
  const mainCol = inPlan
    ? mwPlanView(planned)
    : items.length
        ? `${aboveNote}<div class="mw-list">${items.map(mwRow).join('')}</div>`
        : aboveNote || mwEmptyState(mw.section, mwHasFilters());

  const busy = mw.loading ? ' mw-busy' : '';
  return '<div class="studio-home mw-page">' + head('My work', sub) +
    refreshAlert +
    mwFocus(d) +
    kpis +
    toolbar +
    `<div class="mw-grid${busy}" aria-busy="${mw.loading ? 'true' : 'false'}"><div class="mw-main">${mainCol}</div><aside class="mw-rail">${mwNeedsAttention(d.needs_attention, d.counts?.waiting_blocked)}${mwAskPanel()}${mwCycleLinks()}</aside></div>` +
    `<p class="mw-keys"><kbd>J</kbd> <kbd>K</kbd> move · <kbd>Enter</kbd> open${mainCol.includes('data-mw-done=') ? ' · <kbd>X</kbd> mark done' : ''}</p></div>`;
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
  // A task has one panel, the same one the Tasks list and the project page open: everything about it, with its buttons.
  if (kind === 'task') { await openTaskDetailDrawer(numId); return; }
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
  const offBtn = e.target.closest('[data-mw-off]');
  if (offBtn) {
    const key = offBtn.dataset.mwOff;
    state.mywork[key] = key === 'assignedSub' ? 'all' : '';
    if (key === 'assignedSub') render(); else await mwRefetch();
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
  const drawingBtn = e.target.closest('[data-mw-drawing]');
  if (drawingBtn) {
    await mwReviseDrawing(drawingBtn.dataset);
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
      // The row ticks itself off at once (the tick draws in, the words strike out) while the save goes through.
      const row = doneBtn.closest('.mw-row');
      row?.classList.add('is-completing');
      const st = row?.querySelector('.mw-st');
      if (st) st.outerHTML = mwStatusIcon({status: 'done'});
      try {
        const res = await api(`/api/tasks/${Number(doneBtn.dataset.mwDone)}/transition`, {method: 'POST', body: JSON.stringify({status: 'done'})});
        notify(res.applied ? 'Marked done.' : `Done is waiting for approval in Change requests (change request #${res.ticket_id}).`, false, null,
          res.applied || !res.ticket_id ? null : {label: 'Review', run: () => openTicketReview(res.ticket_id)});
      } catch (err) { row?.classList.remove('is-completing'); throw err; }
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

// Keyboard: J and K move down and up the list, Enter opens (the row is a button), X marks done when the row offers it.
document.addEventListener('keydown', e => {
  if (state.view !== 'mywork' || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest('input, textarea, select, [contenteditable], dialog, [role="dialog"]')) return;
  const key = e.key.toLowerCase();
  if (!['j', 'k', 'x'].includes(key)) return;
  const rows = [...document.querySelectorAll('#mainContent .mw-row-main')];
  if (!rows.length) return;
  const at = rows.indexOf(document.activeElement?.closest('.mw-row-main'));
  if (key === 'x') {
    const done = at >= 0 && rows[at].closest('.mw-row')?.querySelector('[data-mw-done]');
    if (done) { e.preventDefault(); done.click(); }
    else if (at >= 0) notify('This one can’t be marked done from here. Press Enter to open it.');
    return;
  }
  e.preventDefault();
  rows[Math.max(0, Math.min(rows.length - 1, at < 0 ? 0 : at + (key === 'j' ? 1 : -1)))].focus();
});
