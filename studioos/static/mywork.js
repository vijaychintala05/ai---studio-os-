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
  ['today', 'Today'],
  ['week', 'This week'],
  ['overdue', 'Overdue'],
  ['all', 'All'],
];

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
  'What can I finish in the next 30 minutes?',
  'Prepare my end-of-day work summary.',
  'Am I overloaded this week?',
];

function mwVisitKey() {
  return 'studioos-mywork-seen:' + (state.user?.username || 'user');
}

function mwLastVisit() {
  try { return localStorage.getItem(mwVisitKey()) || ''; } catch (_) { return ''; }
}

function mwMarkVisited() {
  try { localStorage.setItem(mwVisitKey(), new Date().toISOString()); } catch (_) {}
}

async function mwLoad(forceRefresh = false) {
  const mw = state.mywork;
  mw.loading = true;
  const params = new URLSearchParams();
  params.set('section', mw.section);
  params.set('period', mw.period);
  params.set('view', mw.view);
  if (mw.projectId) params.set('project_id', mw.projectId);
  if (mw.workType) params.set('work_type', mw.workType);
  const since = mwLastVisit();
  if (since && !forceRefresh) params.set('since', since);
  try {
    const data = await api('/api/my-work?' + params.toString());
    mw.data = data;
    if (data && data.brief) state.myworkBrief = data.brief;
    if (data && data.counts) {
      state.inboxCounts = {...(state.inboxCounts || {}), mywork: data.counts.today || 0};
    }
    mwMarkVisited();
  } catch (err) {
    mw.data = {items: [], counts: {}, needs_attention: [], projects: [], work_types: [], brief: null};
    notify(err.message, true);
  } finally {
    mw.loading = false;
  }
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

function mwBriefCard(brief, opts = {}) {
  if (!brief) return '';
  // F23: each line already gets a dot from the stylesheet, so a leading bullet in the text would show two.
  const plain = text => String(text ?? '').replace(/^[\s\u2022\u00b7*\-\u2013\u2014]+/, '');
  const lines = (brief.lines || []).map(l =>
    `<li><span>${esc(plain(l.text))}</span>${l.item_id ? `<button type="button" class="cx-link" data-mw-open="${esc(l.item_id)}">Open</button>` : ''}</li>`
  ).join('');
  const planActive = state.mywork.view === 'plan';
  const actions = opts.compact
    ? `<button type="button" class="btn btn-primary btn-sm" data-mw-go="mywork">Open My work</button>`
    : `<button type="button" class="btn ${planActive ? 'btn-primary' : 'btn-secondary'} btn-sm" data-mw="toggle-plan">${planActive ? 'Back to list' : 'Plan my day'}</button>` +
      `<button type="button" class="btn btn-secondary btn-sm" data-mw="refresh">Refresh</button>`;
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

function mwRow(item) {
  const typeLabel = MW_TYPE_LABELS[item.work_type] || item.work_type;
  const statusLabel = MW_STATUS_LABEL[item.status] || item.status;
  const edge = item.overdue ? 'mw-row--overdue'
    : (item.status === 'blocked' || item.status === 'waiting') ? 'mw-row--blocked' : '';
  const badges = [
    pill(typeLabel, 'gray'),
    item.priority === 'critical' || item.priority === 'high' ? pill(item.priority, MW_PRIO_TONE[item.priority] || '') : '',
    item.status !== 'open' ? pill(statusLabel, item.status === 'blocked' || item.status === 'waiting' ? 'warn' : item.status === 'done' ? 'good' : '') : '',
  ].filter(Boolean).join(' ');
  const due = item.due_date ? `Due ${esc(item.due_date)}` : 'No due date';
  const overdue = item.overdue ? `<span class="mw-row-overdue">Overdue</span>` : '';
  const blocking = item.dependency?.blocking?.length
    ? `<span class="mw-row-impact">Blocking ${Number(item.dependency.blocking.length)}</span>` : '';
  const waiting = item.waiting_on ? `<span>Waiting on ${esc(item.waiting_on)}</span>` : '';
  return `<button type="button" class="mw-row ${edge}" data-mw-open="${esc(item.id)}">
    <div class="mw-row-top">
      <span class="mw-row-title">${esc(item.title)}</span>
      <span class="mw-row-meta">${badges}</span>
    </div>
    <div class="mw-row-foot">
      <span class="mw-row-meta">
        <span>${esc(item.project_name || 'Personal')}</span>
        <span>${due}</span>
        ${overdue}
        ${item.impact ? `<span class="mw-row-impact">${esc(item.impact)}</span>` : ''}
        ${blocking}
        ${waiting}
      </span>
      <span class="mw-row-next">${esc(item.next_action)}</span>
    </div>
  </button>`;
}

function mwPlanView(plan) {
  if (!plan || !plan.length) {
    return empty('☑', 'Nothing to plan', 'No open work items match your current filters.');
  }
  return plan.map(g => `<section class="panel mw-plan-group">
    <div class="panel-head"><div class="mw-plan-head"><div class="panel-title">${esc(g.title)} (${g.items.length})</div><div class="panel-sub">${esc(g.subtitle)}</div></div></div>
    <div class="panel-body">${g.items.length ? `<div class="mw-list">${g.items.map(mwRow).join('')}</div>` : '<p class="muted">Nothing in this group.</p>'}</div>
  </section>`).join('');
}

function mwNeedsAttention(list) {
  if (!list || !list.length) {
    return `<section class="panel"><div class="panel-head"><div class="panel-title">Needs attention</div></div><div class="panel-body"><p class="muted">No active blockers or downstream hold-ups.</p></div></section>`;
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
    <div class="panel-head"><div class="panel-title">Ask My work</div><div class="panel-sub">Opens Ask StudioOS with your question ready.</div></div>
    <div class="panel-body"><div class="mw-ask-chips">${chips}</div></div>
  </section>`;
}

function mwCycleLinks() {
  return `<section class="panel">
    <div class="panel-head"><div class="panel-title">Daily rhythm</div></div>
    <div class="panel-body"><div class="mw-ask-chips">
      <button type="button" class="btn btn-secondary btn-sm" data-mw-nav="mytime">Open My time &amp; timer</button>
      <button type="button" class="btn btn-secondary btn-sm" data-mw-nav="today">Evening status (Today)</button>
    </div></div>
  </section>`;
}

function myworkView() {
  const mw = state.mywork;
  if (!mw.data && !mw.loading) {
    mwLoad().then(render);
    return head('My work', 'What you are responsible for, what to do next, and what is stopping you.') + '<div class="loading">Loading your work…</div>';
  }
  if (!mw.data) {
    return head('My work', 'Loading your work…') + '<div class="loading">Loading…</div>';
  }
  const d = mw.data;
  const counts = d.counts || {};
  const sub = `${homeDate(d.date)} · ${d.role_label || d.role} view`;

  const kpis = `<div class="mw-kpis" role="group" aria-label="Work summary">${MW_SECTIONS.map(([key, label]) =>
    `<button type="button" class="mw-kpi" data-mw-section="${esc(key)}" aria-pressed="${mw.section === key && mw.view === 'list'}">
      <span class="mw-kpi-val">${Number(counts[key] || 0)}</span>
      <span class="mw-kpi-label">${esc(label)}</span>
    </button>`
  ).join('')}</div>`;

  const periodPills = MW_PERIODS.map(([key, label]) =>
    `<button type="button" class="mw-pill" data-mw-period="${esc(key)}" aria-pressed="${mw.period === key}">${esc(label)}</button>`
  ).join('');

  const projOpts = `<option value="">All projects</option>` + (d.projects || []).map(p =>
    `<option value="${Number(p.id)}"${String(mw.projectId) === String(p.id) ? ' selected' : ''}>${esc(p.name)}</option>`
  ).join('');
  const typeOpts = `<option value="">All types</option>` + (d.work_types || []).map(t =>
    `<option value="${esc(t)}"${mw.workType === t ? ' selected' : ''}>${esc(MW_TYPE_LABELS[t] || t)}</option>`
  ).join('');

  const changedBadge = d.changed_count > 0
    ? `<span class="tag ai">${Number(d.changed_count)} updated</span>`
    : '';
  const hasFilters = mw.period !== 'all' || Boolean(mw.projectId) || Boolean(mw.workType) || mw.assignedSub !== 'all';
  const clearBtn = hasFilters ? `<button type="button" class="mw-clear-btn" data-mw="clear-filters">Clear</button>` : '';

  const assignedSubSelect = mw.view === 'list' && mw.section === 'assigned'
    ? `<select class="mw-select" id="mwSubFilter" aria-label="Filter assigned status">` +
      [['all', 'All statuses'], ['in_progress', 'In progress'], ['in_review', 'In review']].map(([k, l]) =>
        `<option value="${esc(k)}"${mw.assignedSub === k ? ' selected' : ''}>${esc(l)}</option>`
      ).join('') + `</select>` : '';

  const toolbar = `<section class="mw-toolbar" aria-label="My work controls">
    <div class="mw-toolbar-left">
      <div class="mw-pills" role="group" aria-label="Time filter">${periodPills}</div>
      ${changedBadge}
    </div>
    <div class="mw-toolbar-right">
      ${assignedSubSelect}
      <select class="mw-select" id="mwProjectFilter" aria-label="Filter by project">${projOpts}</select>
      <select class="mw-select" id="mwTypeFilter" aria-label="Filter by work type">${typeOpts}</select>
      ${clearBtn}
    </div>
  </section>`;

  let items = d.items || [];
  if (mw.view === 'list' && mw.section === 'assigned' && mw.assignedSub !== 'all') {
    items = items.filter(i => i.status === mw.assignedSub);
  }

  const mainCol = mw.view === 'plan'
    ? mwPlanView(d.plan)
    : (items.length
        ? `<div class="mw-list">${items.map(mwRow).join('')}</div>`
        : empty('☑', 'No matching work', 'No work items match this section and filter.'));

  return head('My work', sub) +
    mwBriefCard(d.brief) +
    kpis +
    toolbar +
    `<div class="mw-grid"><div class="mw-main">${mainCol}</div><aside class="mw-rail">${mwNeedsAttention(d.needs_attention)}${mwAskPanel()}${mwCycleLinks()}</aside></div>`;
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
  try {
    const res = await api(`/api/my-work/item/${encodeURIComponent(kind)}/${numId}`);
    const it = res.item;
    const fields = [
      ['Work type', MW_TYPE_LABELS[it.work_type] || it.work_type],
      ['Status', (MW_STATUS_LABEL[it.status] || it.status) + (it.overdue ? ' (Overdue)' : '')],
      ['Priority', it.priority],
      ['Due date', it.due_date || 'None'],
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
          `<li><strong>${esc(h.actor)}</strong>: ${esc(h.description || h.action)}</li>`
        ).join('')}</ul></div>` : '';

    const footBtns = [];
    if (it.source?.screen) {
      const taskId = it.source.entity_type === 'task' ? Number(it.source.entity_id) : 0;
      const taskAttr = taskId ? ` data-mw-source-task="${taskId}"` : '';
      footBtns.push(`<button type="button" class="btn btn-primary btn-sm" data-mw-source-screen="${esc(it.source.screen)}" data-mw-source-project="${it.project_id ? Number(it.project_id) : ''}" data-mw-source-tab="${esc(it.source.tab || '')}"${taskAttr}>Open record</button>`);
    }
    if (it.work_type === 'task' && it.status !== 'done' && it.source?.entity_id) {
      footBtns.push(`<button type="button" class="btn btn-secondary btn-sm" data-mw-timer="${Number(it.source.entity_id)}">Start timer</button>`);
    }
    if (it.work_type === 'approval' && it.can_decide) {
      footBtns.push(`<button type="button" class="btn btn-accent btn-sm" data-mw-source-screen="tickets">Review</button>`);
    }
    footBtns.push(`<button type="button" class="btn btn-secondary btn-sm" data-mw-ask="${esc('Help me with ' + it.title + (it.project_name ? ' (' + it.project_name + ')' : ''))}">Ask about this</button>`);

    openSenseDrawer(it.title, `${it.source?.label || it.id} · ${it.project_name || 'Personal'}`, grid + deps + hist, footBtns.join(''), 'mywork');
  } catch (err) {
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
    await mwLoad();
    render();
    return;
  }
  const perBtn = e.target.closest('[data-mw-period]');
  if (perBtn) {
    state.mywork.period = perBtn.dataset.mwPeriod;
    await mwLoad();
    render();
    return;
  }
  const subBtn = e.target.closest('[data-mw-sub]');
  if (subBtn) {
    state.mywork.assignedSub = subBtn.dataset.mwSub;
    render();
    return;
  }
  const act = e.target.closest('[data-mw]');
  if (act) {
    const what = act.dataset.mw;
    if (what === 'toggle-plan') {
      state.mywork.view = state.mywork.view === 'plan' ? 'list' : 'plan';
      await mwLoad();
      render();
      return;
    }
    if (what === 'refresh') {
      await mwLoad(true);
      render();
      return;
    }
    if (what === 'clear-filters') {
      state.mywork.period = 'all';
      state.mywork.projectId = '';
      state.mywork.workType = '';
      state.mywork.assignedSub = 'all';
      await mwLoad();
      render();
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
    if (srcBtn.dataset.mwSourceTask) {
      await openTaskDetailDrawer(srcBtn.dataset.mwSourceTask);
    } else if (screen === 'projects' && pid) {
      openProject(pid, tab || undefined);
    } else {
      switchView(screen);
    }
    return;
  }
  const timerBtn = e.target.closest('[data-mw-timer]');
  if (timerBtn) {
    try {
      await api('/api/time/timer/start', {method: 'POST', body: JSON.stringify({task_id: Number(timerBtn.dataset.mwTimer)})});
      closeSenseDrawer();
      notify('Timer started. Stop it on My time when done to draft the entry.');
    } catch (err) {
      notify(err.message, true);
    }
  }
});

document.addEventListener('change', async e => {
  if (e.target.id === 'mwProjectFilter') {
    state.mywork.projectId = e.target.value;
    await mwLoad();
    render();
  } else if (e.target.id === 'mwTypeFilter') {
    state.mywork.workType = e.target.value;
    await mwLoad();
    render();
  } else if (e.target.id === 'mwSubFilter') {
    state.mywork.assignedSub = e.target.value;
    render();
  }
});
