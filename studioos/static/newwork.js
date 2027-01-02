'use strict';
/* StudioOS v0.23.0: screens for the v0.17 to v0.21 work: "Today" (your morning list), "My time" (timer, entries,
   leave), "Plan and budget" (stages, links, baseline slip, budgets and the money view for one project).
   Read screens plus the timer; every change is still a ticket. No inline styles (strict CSP); reuses the existing
   panel, table, button and tag styles. Loaded after app.js. */

Object.assign(state, {nw: {today: null, time: null, plan: null, projectId: null, busy: false, views: null, openView: null, ran: null}});

const nwApi = (path, body) => api(path, body ? {method: 'POST', body: JSON.stringify(body)} : undefined);
const NW_REASON = {overdue: ['Overdue', 'critical'], due_today: ['Due today', 'warn'], ready: ['Ready to start', 'good'], snag: ['Open snag', 'warn']};
const NW_STATUS = {draft: 'Not submitted', submitted: 'Waiting for approval', approved: 'Approved', rejected: 'Rejected', sent_back: 'Sent back'};
const nwEntryState = e => e.status === 'draft' && e.decision_reason ? 'sent_back' : e.status;      // a manager sent it back: it was submitted once
const NW_HEALTH = {on_track: ['On track', 'good'], at_risk: ['At risk', 'warn'], overrun: ['Over budget', 'critical']};
const nwMins = m => { m = Number(m) || 0; return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`; };
const nwRs = p => paiseText(p, {empty: '—'});
function nwElapsedMinutes(startedAt) {
  if (!startedAt) return 0;
  const raw = String(startedAt).trim();
  const iso = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(raw) ? raw.replace(' ', 'T') + 'Z' : raw;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? 0 : Math.max(0, Math.floor((Date.now() - d.getTime()) / 60000));
}
setInterval(() => {
  const el = document.getElementById('nwTimerElapsed');
  if (el && el.dataset.started) el.textContent = nwMins(nwElapsedMinutes(el.dataset.started));
}, 15000);

// Task names for task numbers, so a person reads "Pour slab", not "task 12". A task this person cannot see keeps its number.
function nwTaskNames(ids) {
  return ids.map(id => (state.tasks || []).find(t => Number(t.id) === Number(id))?.title || `task ${Number(id)}`).join(', ');
}

// ------------------------------------------------------------------ Today
async function nwLoadToday() {
  const work = state.nw;
  const today = await nwApi('/api/rhythm/mine');
  if (state.nw === work) work.today = today;
}

function nwTodayView() {
  const actions = homeLink('mywork', 'Open My work', 'task') + homeLink('mytime', 'Log time', 'overdue');
  if (!state.nw.today) {
    const work = state.nw;
    if (!work.todayRequest && !work.todayFailed) {
      work.todayRequest = nwLoadToday().catch(() => { work.todayFailed = true; }).finally(() => {
        work.todayRequest = null;
        if (state.nw === work && state.view === 'today') render();
      });
    }
    return homeHeading('Today', 'Plan what to work on next.', actions) + (work.todayFailed
      ? '<div class="notice fail" role="alert">Today’s agenda could not load. <button type="button" class="btn btn-secondary btn-sm" data-today-retry>Try again</button></div>'
      : '<div class="loading" role="status">Loading your agenda…</div>');
  }
  const t = state.nw.today;
  const filters = [['all', 'All', t.items.length], ...Object.entries(NW_REASON).map(([key, [label]]) =>
    [key, label, t.items.filter(item => item.reason === key).length])];
  const active = state.nw.todayFilter || 'all';
  const rows = t.items.filter(i => active === 'all' || active === i.reason).map(i => {
    const [label, tone] = NW_REASON[i.reason] || [i.reason, ''];
    const title = i.task_id ? homeOpen(i.title, `data-action="open-task-detail" data-id="${Number(i.task_id)}"`) : esc(i.title);
    const due = [i.project, i.due ? dayText(i.due) : ''].filter(Boolean).join(' · ');
    const waiting = i.blocked_by.length ? nwTaskNames(i.blocked_by) : '';
    const rail = tone === 'critical' ? 'critical' : tone === 'warn' ? 'warn' : tone === 'good' ? 'good' : 'none';
    return `<li class="hm-row hm-rail-${rail}"><span class="hm-ico hm-ico-${rail}">${icon(HOME_REASON_ICONS[i.reason] || 'task', 16)}</span><div class="hm-grow">${title}${due ? `<p class="hub-empty">${esc(due)}</p>` : ''}
      ${waiting ? `<p class="hub-empty">Waiting on ${esc(waiting)}</p>` : ''}</div>${pill(label, tone)}</li>`;
  }).join('');
  return homeHeading('Today', (t.items.length ? `${t.items.length} ${t.items.length === 1 ? 'item' : 'items'} on your agenda. ` : '') + 'Everything still open is under My work.', actions, t.date) +
    `<div class="hub-panels"><section class="panel hub-list"><div class="panel-head"><h2 class="panel-title hub-panel-heading">Your agenda</h2></div>
      ${t.items.length ? `<div class="hm-severity">${homeSegs([[t.items.filter(i => i.reason === 'overdue').length, 'hm-late'], [t.items.filter(i => i.reason === 'due_today' || i.reason === 'snag').length, 'hm-risk'], [t.items.filter(i => i.reason === 'ready').length, 'hm-ok']], 'Agenda by urgency')}</div>` : ''}
      <div class="panel-body"><div class="hub-actions hub-agenda-filters" role="group" aria-label="Filter agenda">${filters.map(([key, label, count]) =>
        `<button type="button" class="btn btn-secondary" data-today-filter="${key}" aria-pressed="${key === active}">${esc(label)} <span>${count}</span></button>`).join('')}</div>
      ${rows ? `<ul aria-label="Agenda items">${rows}</ul>` : `<p class="hub-empty hub-notice">${active === 'all' ? 'You’re caught up for today.' : 'No items in this group.'}</p>`}
      </div></section>${nwStatusPanel()}</div>`;
}

// ------------------------------------------------------------------ Evening status (the 7 pm reply, sorted under the evening headings)
function nwStatusPanel() {
  if (state.user?.role === 'viewer') return '';
  const r = state.nw.status;
  const rows = !r ? '' : `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>You said</th><th>Filed under</th><th>What happened</th></tr></thead><tbody>${r.pieces.map(p =>
    `<tr><td>${esc(p.text)}</td><td>${p.needs_review ? pill('Not sure', 'warn') : pill(p.label, 'gray')}</td><td>${esc(p.detail || '')}${p.ticket_id ? ` <span class="muted">(change request #${Number(p.ticket_id)})</span>` : ''}</td></tr>`).join('')}</tbody></table></div>` +
    `<p class="muted">${Number(r.drafts)} draft${r.drafts === 1 ? '' : 's'} opened for approval. Nothing is saved until it is approved.</p>`;
  const busy = state.nw.statusBusy;
  return `<section class="panel hub-status"><div class="panel-head"><div><h2 class="panel-title hub-panel-heading">Evening status</h2><div class="panel-sub">Write an update. StudioOS sorts it and prepares any drafts for approval.</div></div></div><div class="panel-body">` +
    `<form id="nwStatusForm"><textarea class="form-input" name="text" rows="4" maxlength="4000" placeholder="e.g. Finished checking the tile layout. Site visit tomorrow." aria-label="Your evening status" required${busy ? ' readonly' : ''}>${esc(state.nw.statusText || '')}</textarea>` +
    `<button class="btn btn-primary" type="submit"${busy ? ' disabled' : ''}>${busy ? 'Sorting…' : 'Sort my reply'}</button></form>${rows}</div></section>`;
}

// ------------------------------------------------------------------ My time
async function nwLoadTime() {
  const work = state.nw;
  const userId = Number(state.user.id);
  const [timer, entries, cal, settings] = await Promise.all([nwApi('/api/time/timer'), nwApi(`/api/time/entries?user_id=${userId}`), nwApi('/api/time/calendar'), nwApi('/api/time/settings')]);
  const asked = navCanOpen('leave') ? await nwApi('/api/people/requests').catch(() => null) : null;      // leave asked for and not decided yet
  if (state.nw === work) work.time = {timer, entries, cal, settings, asked: (asked?.my_leave || []).filter(r => r.kind === 'leave' && r.status === 'waiting')};
}

function nwTimerPanel(tm) {
  if (tm.running) {
    const tObj = tm.task_id ? (state.tasks || []).find(t => Number(t.id) === Number(tm.task_id)) : null;
    const targetLabel = tm.task_id ? (tObj ? esc(tObj.title) : 'task ' + Number(tm.task_id)) : esc(tm.activity);
    return `<div class="panel-body"><p><strong>Timer running</strong> on ${targetLabel}, since ${esc(time(tm.started_at))} · Elapsed: <strong id="nwTimerElapsed" data-started="${esc(tm.started_at)}">${esc(nwMins(nwElapsedMinutes(tm.started_at)))}</strong>.</p>` +
      `<button class="btn btn-primary" data-nw="stop">Stop and draft the entry</button> <button class="btn btn-secondary" data-nw="discard">Discard</button>` +
      `<p class="muted">Stopping drafts a time entry. Nothing is recorded until it is approved.</p></div>`;
  }
  const openTasks = (state.tasks || []).filter(t => !(t.is_closed ?? t.status === 'done'));
  const taskGroup = (label, rows) => rows.length ? `<optgroup label="${label}">${rows.map(t => `<option value="${Number(t.id)}">${esc(t.title)}${t.project ? ' (' + esc(t.project) + ')' : ''}</option>`).join('')}</optgroup>` : '';
  const taskControl = openTasks.length
    ? `<select class="form-input" name="task_id" aria-label="Task"><option value="">Choose a task (optional)</option>${taskGroup('My tasks', openTasks.filter(tpIsMine))}${taskGroup('Everyone else’s', openTasks.filter(t => !tpIsMine(t)))}</select>`
    : `<input class="form-input" name="task_id" inputmode="numeric" placeholder="Task number" aria-label="Task number">`;
  return `<form class="panel-body" id="nwTimerForm"><div class="v-ask">${taskControl}` +
    `<input class="form-input" name="activity" maxlength="80" placeholder="Activity, e.g. site visit" aria-label="General activity">` +
    `<button class="btn btn-primary" type="submit">Start timer</button></div><p class="muted">Choose a task or enter an activity.</p></form>`;
}

// People to pick from: active staff, and anyone already assigned a task.
function nwPeopleNames() {
  const names = (state.users || []).filter(u => u.active !== false).map(u => String(u.display_name || u.username || '').trim())
    .concat((state.tasks || []).map(t => String(t.assignee || '').trim()));
  return [...new Set(names.filter(Boolean))].sort((a, b) => a.localeCompare(b));
}

function nwWorkloadPanel() {
  if (!roleIn('TASK_CREATE_ROLES')) return '';
  const r = state.nw.workload;
  const out = !r ? '' : `<div class="w-sub">Result</div>` + (r.warnings.length ? `<ul>${r.warnings.map(w => `<li>${esc(w)}</li>`).join('')}</ul>` : '<p>No load or leave problem found.</p>') +
    `<p class="muted">Busiest day: ${esc(nwMins(r.peak_minutes))}.${r.overloaded_days.length ? ' Over capacity on ' + r.overloaded_days.map(x => esc(dayText(x))).join(', ') + '.' : ''}${r.person_known ? '' : ' That person was not found, so leave is not considered.'}</p>`;
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Check workload before assigning</div><div class="panel-sub">Warns about load and leave. It never blocks.</div></div></div><div class="panel-body">` +
    `<form id="nwWorkloadForm" class="v-ask"><input class="form-input" name="assignee" maxlength="80" placeholder="Person" aria-label="Person" list="nwWorkloadPeople" autocomplete="off" required>` +
    `<datalist id="nwWorkloadPeople">${nwPeopleNames().map(n => `<option value="${esc(n)}"></option>`).join('')}</datalist>` +
    `<input class="form-input" name="hours" inputmode="decimal" placeholder="Estimate in hours" aria-label="Estimate in hours"><input class="form-input" name="start" type="date" aria-label="Start date (optional)">` +
    `<input class="form-input" name="due" type="date" aria-label="Due date" required><button class="btn btn-secondary" type="submit">Check</button></form>${out}</div></section>`;
}

const NW_LEAVE_WORDS = {leave: 'Leave', sick: 'Sick', comp_off: 'Comp off', casual: 'Casual', earned: 'Earned', holiday: 'Holiday', other: 'Other'};

function nwAskedLeave(asked) {
  return asked.length ? `<div class="w-sub">Waiting for approval</div><ul>${asked.map(r => `<li>${esc(r.from_date === r.to_date ? dayText(r.from_date) : `${dayText(r.from_date)} to ${dayText(r.to_date)}`)}${r.leave_type ? ' · ' + esc(r.leave_type) : ''}</li>`).join('')}</ul>` : '';
}

function nwTimeView(tools = null) {
  if (!state.nw.time) {
    const work = state.nw;
    if (!work.timeRequest && !work.timeFailed) {
      work.timeRequest = nwLoadTime().catch(() => { work.timeFailed = true; }).finally(() => {
        work.timeRequest = null;
        if (state.nw === work && state.view === 'mytime') render();
      });
    }
    return homeHeading('My time', 'Timer, entries and leave.') + (work.timeFailed
      ? '<div class="notice fail" role="alert">Time and leave could not load. <button type="button" class="btn btn-secondary btn-sm" data-time-retry>Try again</button></div>'
      : '<div class="loading" role="status">Loading time and leave…</div>');
  }
  const {timer, entries, cal, settings, asked = []} = state.nw.time;
  const money = entries.some(e => 'cost_paise' in e);
  const shownNote = entries.length > 40 ? `<p class="muted v-pad">Showing the latest 40 of ${entries.length} entries.</p>` : '';
  const rows = entries.slice(0, 40).map(e => `<tr><td data-label="Date">${esc(dayText(e.work_date))}</td><td data-label="On">${e.task_id ? esc(nwTaskNames([e.task_id])) : esc(e.activity)}</td><td class="num" data-label="Time">${esc(nwMins(e.minutes))}</td>` +
    `<td data-label="Status">${pill(NW_STATUS[nwEntryState(e)] || e.status, e.status === 'approved' ? 'good' : e.status === 'rejected' ? 'critical' : 'warn')}${e.decision_reason && ['draft', 'rejected'].includes(e.status) ? `<div class="muted">${esc(e.decision_reason)}</div>` : ''}</td>${money ? `<td class="num" data-label="Cost">${esc(nwRs(e.cost_paise))}</td>` : ''}</tr>`).join('');
  const approved = entries.filter(e => e.status === 'approved').reduce((t, e) => t + e.minutes, 0);
  const submitted = entries.filter(e => e.status === 'submitted').reduce((t, e) => t + e.minutes, 0);
  // The calendar holds everyone's leave; this list is your own.
  const leave = (cal.leave || []).filter(l => Number(l.user_id) === Number(state.user?.id)).map(l => `<li>${esc(dayText(l.start_date))} to ${esc(dayText(l.end_date))}${l.kind ? ' · ' + esc(NW_LEAVE_WORDS[l.kind] || String(l.kind).replaceAll('_', ' ')) : ''}${l.half_day&&PE_HALVES[l.half_day]?' · '+esc(PE_HALVES[l.half_day]):''}</li>`).join('');
  const hol = (cal.holidays || []).map(h => `<li>${esc(dayText(h.date))} · ${esc(h.name)}</li>`).join('');
  const controls = tools ? tools() : '';
  return homeHeading('My time', '',
    homeLink('leave', 'Open Leave', 'visit')) +
    `<section class="hub-section" aria-label="Time summary"><div class="hub-metrics">
      ${homeMetric({title: 'Approved time', value: nwMins(approved), glyph: 'done'})}
      ${homeMetric({title: 'Waiting for approval', value: nwMins(submitted), glyph: 'overdue', tone: submitted ? 'warn' : ''})}
      ${settings.can_log_time !== false ? homeMetric({title: 'Daily limit', value: nwMins(settings.time_daily_limit_minutes), glyph: 'info',
        detail: `Weekly limit: ${nwMins(settings.time_weekly_limit_minutes)}`}) : ''}
    </div></section>
    <div class="hub-panels"><div class="hub-time-primary">
    <section class="panel"><div class="panel-head"><div><h2 class="panel-title hub-panel-heading">Timer</h2><div class="panel-sub">Track work as you go.</div></div></div>${settings.can_log_time === false ? '<div class="panel-body"><p class="muted">Your role does not log time.</p></div>' : nwTimerPanel(timer)}</section>
    ${controls ? '<section aria-label="Manage time and leave">' + controls + '</section>' : ''}</div>
    <div class="hub-time-primary">` +
    `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Time entries</div><div class="panel-sub">Newest first. ${state.user?.role === 'admin' ? 'You can decide on your own time.' : 'Someone else decides on your own time.'}</div></div></div>` +
    (rows ? `<div class="w-table-wrap"><table class="w-table w-table-stack"><thead><tr><th>Date</th><th>On</th><th>Time</th><th>Status</th>${money ? '<th>Cost</th>' : ''}</tr></thead><tbody>${rows}</tbody></table></div>`
      : empty('◷', 'No time recorded yet', settings.can_log_time === false ? '' : 'Choose Start timer for work in progress or Add time for past work.')) + shownNote + '</section>' +
    `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Leave and holidays</div></div><div class="panel-body">` +
    (leave ? `<div class="w-sub">Your leave</div><ul>${leave}</ul>` : asked.length ? '' : '<p class="muted">No leave recorded for you.</p>') + nwAskedLeave(asked) +
    (hol ? `<div class="w-sub">Holidays</div><ul>${hol}</ul>` : '') + '</div></section>' + nwWorkloadPanel() + '</div></div>';
}

// ------------------------------------------------------------------ Plan and budget (one project)
async function nwLoadPlan(pid) {
  const calls = [nwApi(`/api/work/projects/${pid}/structure`), nwApi(`/api/budgets/project/${pid}`).catch(() => null), nwApi(`/api/budgets/project/${pid}/money`).catch(() => null), nwApi('/api/work/templates').catch(() => [])];
  const [structure, budgets, money, templates] = await Promise.all(calls);
  state.nw.plan = {structure, budgets, money, templates: templates || [], projectId: pid};
}

function nwPlanBody(p) {
  const s = p.structure, stageName = id => (s.stages.find(x => x.id === id) || {}).name || 'No stage';
  const byStage = {};
  s.tasks.forEach(t => { (byStage[t.stage_id ?? 'none'] = byStage[t.stage_id ?? 'none'] || []).push(t); });
  const order = s.stages.map(x => x.id).concat(byStage.none ? ['none'] : []);
  const titleOf = id => (s.tasks.find(x => Number(x.id) === Number(id)) || {}).title || nwTaskNames([id]);
  const stages = order.filter(k => byStage[k]).map(k => `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">${esc(k === 'none' ? 'No stage' : stageName(k))}</div></div><div class="w-table-wrap"><table class="w-table w-table-stack"><thead><tr><th>Task</th><th>Status</th><th>Due</th><th>Slipped</th><th>Blocked by</th></tr></thead><tbody>${byStage[k].map(t =>
    `<tr><td data-label="Task">${esc(t.title)}</td><td data-label="Status">${esc(statusWords(t.status))}</td><td data-label="Due">${esc(t.due_date ? dayText(t.due_date) : '—')}</td><td data-label="Slipped">${t.slipped_days ? pill(t.slipped_days + ' day' + (t.slipped_days === 1 ? '' : 's'), 'warn') : '—'}</td>` +
    `<td data-label="Blocked by">${t.blocked_by.length ? esc(t.blocked_by.map(titleOf).join(', ')) : '—'}</td></tr>`).join('')}</tbody></table></div></section>`).join('');
  const b = p.budgets, m = p.money;
  // a budget names what it covers: the whole project, a stage by its name, or a task by its title
  const budgetFor = x => x.scope === 'project' ? 'Whole project'
    : x.scope === 'stage' ? `Stage: ${stageName(x.ref_id)}`
      : x.scope === 'task' ? `Task: ${titleOf(x.ref_id)}` : String(x.scope || '');
  const budgetRows = b ? b.budgets.map(x => `<tr><td data-label="Budget">${esc(budgetFor(x))}</td><td class="num" data-label="Planned">${esc(nwRs(x.budget_paise))}</td><td class="num" data-label="Actual">${esc(nwRs(x.actual_paise))}${x.expense_basis==='posted_books'?'<div class="muted">Expenses from the books</div>':''}</td><td class="num" data-label="Forecast">${esc(nwRs(x.forecast_paise))}</td><td data-label="State">${pill(...(NW_HEALTH[x.tag] || [String(x.tag || '').replaceAll('_', ' '), 'gray']))}</td></tr>`).join('') : '';
  const open = b ? b.breaches.filter(x => x.open).length : 0;
  const manage = roleIn('MANAGE_ROLES');
  const overs = b ? b.breaches.map(x => { const bud = b.budgets.find(y => y.budget_id === x.budget_id);
    return `<li>${esc(bud ? budgetFor(bud) : 'A budget that was replaced')}: spent ${esc(nwRs(x.actual_paise))} against ${esc(nwRs(x.budget_paise))}. ${x.open ? (manage ? `<button type="button" class="btn btn-secondary btn-sm" data-nw="budget-ack" data-id="${Number(x.id)}">Explain it</button>` : 'Not explained yet.') : 'Explained: ' + esc(x.note || '')}</li>`; }).join('') : '';
  return (s.baseline ? `<p class="muted">Compared with baseline “${esc(s.baseline.label)}”, frozen ${esc(time(s.baseline.frozen_at))}.</p>` : '<p class="muted">No baseline frozen yet, so slip is not shown.</p>') +
    (stages || empty('◈', 'No tasks on this project', 'Add tasks and group them into stages.')) +
    (m ? `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Money view</div><div class="panel-sub">The same figures as the project page and Books.</div></div></div><div class="v-tiles"><div class="v-tile"><div class="v-tile-value">${m.contract_value_paise == null ? 'Not decided' : esc(nwRs(m.contract_value_paise))}</div><div class="v-tile-label">Client contract value</div></div><div class="v-tile"><div class="v-tile-value">${m.approved_budget_paise == null ? 'Not decided' : esc(nwRs(m.approved_budget_paise))}</div><div class="v-tile-label">Approved budget</div></div><div class="v-tile"><div class="v-tile-value">${esc(nwRs(m.invoiced_paise || 0))}</div><div class="v-tile-label">Invoiced to client</div></div><div class="v-tile"><div class="v-tile-value">${esc(nwRs(m.received_paise || 0))}</div><div class="v-tile-label">Received from client</div></div><div class="v-tile"><div class="v-tile-value">${esc(nwRs(m.cost_to_date_paise))}</div><div class="v-tile-label">Posted costs</div></div><div class="v-tile"><div class="v-tile-value">${esc(nwRs(m.approved_time_paise))}</div><div class="v-tile-label">Approved staff time</div></div></div></section>` : '') +
    (b ? `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Budgets</div><div class="panel-sub">${open ? `${open} budget${open === 1 ? ' is' : 's are'} over the limit. ` : 'No budget is over the limit. '}${b.breach_rule === 'block' ? 'Spending past a budget is stopped until it is raised.' : 'Spending past a budget shows a warning.'}</div></div></div>` +
      (budgetRows ? `<div class="w-table-wrap"><table class="w-table w-table-stack"><thead><tr><th>Budget</th><th>Planned</th><th>Actual</th><th>Forecast</th><th>State</th></tr></thead><tbody>${budgetRows}</tbody></table></div>` : empty('◫', 'No budgets set', 'Budgets are proposed as change requests.')) + (overs ? `<div class="panel-body"><div class="w-sub">Over budget</div><ul>${overs}</ul></div>` : '') + '</section>' : '');
}

// Set, change or remove a budget; and undo a link between two tasks.
function nwBudgetForms(plan, titleOf, stageName) {
  const s = plan.structure || {tasks: [], stages: []}, budgets = (plan.budgets || {}).budgets || [];
  const what = '<option value="project:0">Whole project</option>' + (s.stages || []).map(x => `<option value="stage:${Number(x.id)}">Stage: ${esc(x.name)}</option>`).join('') +
    (s.tasks || []).map(t => `<option value="task:${Number(t.id)}">Task: ${esc(t.title)}</option>`).join('');
  const nameOf = b => b.scope === 'project' ? 'Whole project' : b.scope === 'stage' ? 'Stage: ' + stageName(b.ref_id) : 'Task: ' + titleOf(b.ref_id);
  const links = (s.links || []).map(l => `<option value="${Number(l.id)}">${esc(titleOf(l.successor_id))} waits for ${esc(titleOf(l.predecessor_id))}</option>`).join('');
  return (plan.budgets ? `<form id="nwBudgetForm" class="v-ask"><select class="form-input" name="what" aria-label="What the budget covers" required>${what}</select><input class="form-input" name="amount" inputmode="decimal" placeholder="Budget in ₹" aria-label="Budget in rupees" required><button class="btn btn-secondary" type="submit">Propose budget</button></form>` +
      (budgets.length ? `<form id="nwBudgetOffForm" class="v-ask"><select class="form-input" name="budget" aria-label="Budget to remove" required><option value="">Budget to remove…</option>${budgets.map(b => `<option value="${Number(b.budget_id)}">${esc(nameOf(b))}</option>`).join('')}</select><button class="btn btn-secondary" type="submit">Propose removing it</button></form>` : '') : '') +
    (links ? `<form id="nwUnlinkForm" class="v-ask"><select class="form-input" name="link" aria-label="Link to remove" required><option value="">Link to remove…</option>${links}</select><button class="btn btn-secondary" type="submit">Propose removing the link</button></form>` : '');
}

function nwPlanForms(pid) {
  if (!roleIn('MANAGE_ROLES')) return '';
  const plan = state.nw.plan || {};
  const tasks = (plan.structure && plan.structure.tasks) || [];
  const stages = (plan.structure && plan.structure.stages) || [];
  const templates = plan.templates || [];
  const taskOpts = tasks.map(t => `<option value="${Number(t.id)}">#${Number(t.id)} · ${esc(t.title)}</option>`).join('');
  const predCtrl = tasks.length ? `<select class="form-input" name="pred" aria-label="Task that must come first" required><option value="">Task that must come first…</option>${taskOpts}</select>` : `<input class="form-input" name="pred" inputmode="numeric" placeholder="Task that must come first (number)" aria-label="Predecessor task number" required>`;
  const succCtrl = tasks.length ? `<select class="form-input" name="succ" aria-label="Task that depends on it" required><option value="">Task that depends on it…</option>${taskOpts}</select>` : `<input class="form-input" name="succ" inputmode="numeric" placeholder="Task that depends on it (number)" aria-label="Successor task number" required>`;
  const moveTaskCtrl = tasks.length ? `<select class="form-input" name="task" aria-label="Task" required><option value="">Choose a task…</option>${taskOpts}</select>` : `<input class="form-input" name="task" inputmode="numeric" placeholder="Task number" aria-label="Task number" required>`;
  const stageCtrl = stages.length ? `<select class="form-input" name="stage" aria-label="Stage" required><option value="">Choose a stage…</option>${stages.map(s => `<option value="${Number(s.id)}">${esc(s.name)}</option>`).join('')}</select>` : `<input class="form-input" name="stage" inputmode="numeric" placeholder="Stage number (see list above)" aria-label="Stage number" required>`;
  const tplCtrl = templates.length ? `<select class="form-input" name="template" aria-label="Project template" required><option value="">Choose a template…</option>${templates.map(t => `<option value="${esc(t.key)}">${esc(t.name)}</option>`).join('')}</select>` : `<input class="form-input" name="template" maxlength="60" placeholder="Template key (see Templates and recycle bin)" aria-label="Template key" required>`;
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Propose a change</div><div class="panel-sub">Each opens a change request. Nothing changes until it is approved.</div></div></div><div class="panel-body">` +
    `<form id="nwLinkForm" class="v-ask">${predCtrl}${succCtrl}` +
    `<select class="form-input" name="kind" aria-label="Kind of link"><option value="hard">Hard: must finish first</option><option value="soft">Soft: should finish first</option><option value="related">Related</option><option value="duplicate">Duplicate</option></select><select class="form-input" name="link_type" aria-label="How the second task follows">${scOptions(SC_LINKS)}</select><input class="form-input" name="lag_days" type="number" min="-365" max="365" step="1" value="0" aria-label="Then wait (working days)" title="Then wait (working days)">` +
    `<button class="btn btn-secondary" type="submit">Propose link</button></form>` +
    `<form id="nwStageForm" class="v-ask"><input class="form-input" name="name" maxlength="80" placeholder="New stage name" aria-label="Stage name" required><button class="btn btn-secondary" type="submit">Propose stage</button></form>` +
    `<form id="nwBaselineForm" class="v-ask"><input class="form-input" name="label" maxlength="80" placeholder="Baseline label, e.g. Approved plan" aria-label="Baseline label" required><button class="btn btn-secondary" type="submit">Propose baseline</button></form>` +
    `<form id="nwMoveForm" class="v-ask">${moveTaskCtrl}${stageCtrl}<button class="btn btn-secondary" type="submit">Propose move to stage</button></form>` +
    `<form id="nwTemplateForm" class="v-ask">${tplCtrl}` +
    `<input class="form-input" name="start" type="date" aria-label="Start date" required><button class="btn btn-secondary" type="submit">Propose applying the template</button></form>` +
    nwBudgetForms(plan, id => (tasks.find(x => Number(x.id) === Number(id)) || {}).title || 'a task', id => (stages.find(x => Number(x.id) === Number(id)) || {}).name || 'a stage') +
    `</div></section>`;
}

function nwPlanView() {
  const projects = state.projects || [];
  // open on the project last looked at, else the first, so the screen is never an empty box
  if (!state.nw.projectId && projects.length) state.nw.projectId = projects.some(x => x.id === state.pp?.id) ? state.pp.id : projects[0].id;
  const sel = `<select class="form-input" id="nwProject" aria-label="Project"><option value="">Choose a project</option>${projects.map(x => `<option value="${Number(x.id)}"${Number(state.nw.projectId) === Number(x.id) ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select>`;
  let body = '<p class="muted v-pad">Choose a project to see its stages, dependencies, budgets and money view.</p>';
  if (state.nw.projectId) {
    if (state.nw.plan && state.nw.plan.projectId === state.nw.projectId) body = nwPlanBody(state.nw.plan) + nwPlanForms(state.nw.projectId);
    else {
      const pid = state.nw.projectId;
      if (loadFailed.has('planbudget')) body = loadFailedBox();
      else {
        nwLoadPlan(pid).then(render).catch(err => { state.nw.plan = null; loadFailure('planbudget', err); });
        body = '<div class="loading">Loading…</div>';
      }
    }
  }
  return head('Plan and budget', 'Stages, task dependencies, slip against the baseline, budgets and the money view.') + `<section class="panel v-pad">${sel}</section>` + body;
}

// ------------------------------------------------------------------ Recycle list and templates (admin, manager)
async function nwLoadRecycle() {
  const session = state.session;
  const [recycle, templates, workflows, stageTasks, taskOptions] = await Promise.all([nwApi('/api/work/recycle'), nwApi('/api/work/templates'), nwApi('/api/work/workflows'),
    nwApi('/api/tasks/templates').catch(() => null), nwApi('/api/tasks/form-options').catch(() => null)]);
  if (session !== state.session) return;
  state.nw.recycle = {recycle, templates, workflows, stageTasks, taskTypes: ((taskOptions || {}).task_types || []).filter(t => t.key !== 'personal')};
}

const nwSwitchView = switchView;
switchView = function (view) {
  if (view === 'recycle') state.nw.recycle = null;
  return nwSwitchView.apply(this, arguments);
};

// The ready-made tasks offered when a project enters a stage. Everyone here can read them; the Admin changes them.
function nwStageTasks(d) {
  if (!d.stageTasks) return '';
  const {templates, can_edit: edit} = d.stageTasks, typeName = k => (d.taskTypes.find(t => t.key === k) || {}).label || String(k).replace(/_/g, ' ');
  const starter = templates.some(t => t.builtin);
  const rows = templates.map(t => `<tr><td>${esc(t.stage)}</td><td><strong>${esc(t.title)}</strong></td><td>${esc(typeName(t.task_type))}</td><td>${esc(t.priority)}</td><td>${t.due_offset_days == null ? '—' : Number(t.due_offset_days) + ' days'}</td>` +
    `<td>${edit && !t.builtin ? `<button type="button" class="btn btn-secondary btn-sm" data-nw="stage-template-delete" data-id="${Number(t.id)}">Propose removing</button>` : ''}</td></tr>`).join('');
  const row = (key, label, o = {}) => fieldRow('stage_task', key, {label, ...o});
  const form = edit ? '<form id="nwStageTemplateForm" class="g-form">' + row('title', 'Task', {required: true, maxlength: 200, attrs: 'minlength="2"'}) +
    row('stage', 'Project stage', {kind: 'select', required: true, options: state.facts?.project_stages || []}) +
    row('task_type', 'Kind of task', {kind: 'select', blank: false, value: 'general', options: d.taskTypes.map(t => [t.key, t.label])}) +
    row('priority', 'Priority', {kind: 'select', blank: false, value: 'Medium', options: taskPriorities()}) +
    row('days', 'Due this many days after the stage starts', {kind: 'number', attrs: 'min="0" max="365"'}) + row('description', 'Details', {maxlength: 2000}) +
    row('checklist', 'Checklist, one item per line', {kind: 'textarea'}) +
    `<div><button class="btn btn-primary btn-sm" type="submit">Send for approval</button></div></form>` : '';
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Ready-made tasks for each stage</div><div class="panel-sub">Offered when a project reaches the stage.${starter ? ' These are the starter tasks; once you add your own, yours take their place.' : ''}</div></div></div>` +
    (rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Stage</th><th>Task</th><th>Kind</th><th>Priority</th><th>Due after</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>` : '') + (form ? `<div class="panel-body">${form}</div>` : '') + '</section>';
}

function nwRecycleView() {
  if (!roleIn('MANAGE_ROLES')) return head('Templates and recycle bin', 'Only the Admin and managers can see this.');
  if (!state.nw.recycle) {
    nwLoadRecycle().then(render).catch(err => { state.nw.recycle = {recycle: {items: [], restore_days: 0}, templates: [], workflows: []}; notify(err.message, true); render(); });
    return head('Templates and recycle bin', 'Deleted tasks, project templates and workflows.') + '<div class="loading">Loading…</div>';
  }
  const {recycle, templates, workflows} = state.nw.recycle;
  const del = recycle.items.map(i => `<tr><td><strong>${esc(i.title)}</strong><br><small class="muted">${esc(i.project)}</small></td><td>${esc(i.deleted_by)}</td><td>${esc(time(i.deleted_at))}</td><td>${esc(time(i.restore_until))}</td><td>${esc(i.reason || '—')}</td>` +
    `<td><button class="btn btn-secondary btn-sm" data-nw="restore" data-id="${Number(i.task_id)}" data-title="${esc(i.title)}">Propose restore</button></td></tr>`).join('');
  const list = (rows, noun) => rows.length ? `<ul>${rows.map(r => `<li><strong>${esc(r.name)}</strong> <span class="muted">${esc(r.key)} · version ${Number(r.version)}</span></li>`).join('')}</ul>` : `<p class="muted">No ${noun} yet. They are proposed as change requests.</p>`;
  return head('Templates and recycle bin', `A deleted task can be restored for ${Number(recycle.restore_days)} days.`) +
    `<section class="panel"><div class="panel-head"><div><div class="panel-title">Deleted tasks</div><div class="panel-sub">Restoring opens a change request; the task returns when it is approved.</div></div></div>` +
    (del ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Task</th><th>Deleted by</th><th>When</th><th>Restorable until</th><th>Reason</th><th></th></tr></thead><tbody>${del}</tbody></table></div>`
      : empty('♻', 'Nothing in the recycle list', 'Deleted tasks appear here until the restore window ends.')) + '</section>' +
    nwStageTasks(state.nw.recycle) +
    `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Project templates</div></div><div class="panel-body">${list(templates, 'templates')}</div></section>` +
    `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Workflows</div><div class="panel-sub">Step-by-step approval and status flows for tasks and records.</div></div><button type="button" class="btn btn-primary btn-sm" data-wf="new">+ New workflow</button></div><div class="panel-body">${list(workflows, 'workflows')}</div></section>`;
}

// ------------------------------------------------------------------ Saved views (stored view specs, run through the report engine)
async function nwLoadViews() {
  state.nw.views = await nwApi('/api/viewspecs');
  try { state.nw.templates = await nwApi('/api/viewspecs/templates'); } catch (e) { state.nw.templates = []; }
}

function nwFeed(shown) {
  const res = (shown && shown.result) || {rows: [], column_labels: []};
  const rows = (res.rows || []).slice().reverse();                      // the report is oldest first; a feed shows the newest first
  if (!rows.length) return '<p class="muted">Nothing yet.</p>';
  return `<ul class="w-entries nw-feed">${rows.map(x => `<li><strong>${esc(x.cells[0])}</strong> ${x.cells.slice(1).map(c => esc(c)).join(' · ')}</li>`).join('')}</ul>`;
}

const NW_LOOKS = {table: 'Table', board: 'Board', calendar: 'Calendar', chart: 'Chart', feed: 'List of news', metric: 'Number', gallery: 'Cards', timeline: 'Timeline'};
function nwViewsView() {
  if (!state.nw.views) {
    nwLoadViews().then(render).catch(err => { state.nw.views = []; notify(err.message, true); render(); });
    return head('Saved views', 'Views people have set up.') + '<div class="loading">Loading…</div>';
  }
  const list = state.nw.views.map(v => `<button class="w-type${state.nw.openView === v.key ? ' current' : ''}" data-nw="run-view" data-key="${esc(v.key)}"><strong>${esc(v.name)}</strong>` +
    `<span class="muted">${esc(NW_LOOKS[v.primitive] || v.primitive)} · ${v.scope === 'user' ? 'only for you' : 'for everyone who may see it'}</span></button>`).join('');
  const r = state.nw.ran;
  const plain = r => `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">${esc(r.name)}</div><div class="panel-sub">Version ${Number(r.version)}. Only records you may see are shown.</div></div></div>` +
    `<div class="v-pad">${r.error ? `<p class="muted">${esc(r.error)}</p>` : r.primitive === 'feed' ? nwFeed(r.shown) : vRender(r.shown)}</div></section>`;
  // viewbar.js adds the filter bar, the look switcher and the builder; a feed, an error or a missing script keeps the plain panel
  const body = !r ? '' : (r.error || r.primitive === 'feed' || typeof fbRunPanel !== 'function') ? plain(r) : fbRunPanel(r);
  const tpl = (state.nw.templates || []).map(t => `<div class="approval-card ticket-list-row"><div><strong>${esc(t.title)}</strong> <span class="muted">${esc(NW_LOOKS[t.primitive] || t.primitive)}</span>${t.in_use ? ' ' + pill('In use', 'good') : ''}<p>${esc(t.about)}</p></div>` +
    `<div><button type="button" class="btn btn-secondary btn-sm" data-nw="use-template" data-key="${esc(t.key)}" data-scope="user">Add for me</button>` +
    `${roleIn('MANAGE_ROLES') && !t.in_use ? ` <button type="button" class="btn btn-primary btn-sm" data-nw="use-template" data-key="${esc(t.key)}" data-scope="system">Add for everyone</button>` : ''}</div></div>`).join('');
  const readyMade = tpl ? `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Ready-made views</div><div class="panel-sub">Adding one opens a change request; it appears once it is approved.</div></div></div><div class="panel-body">${tpl}</div></section>` : '';
  // One "New view" button: the builder of viewbar.js where it is on and this person may use it, else the three-step one.
  const fb = state.nw.fb, bar = typeof fbBuilderPanel === 'function';
  const oneStep = bar && (!fb?.catalog || (fb.catalog.enabled && FB_PROPOSERS.includes(state.user?.role)));
  const cvdNewBtn = !oneStep && typeof cvdCanBuildView === 'function' && cvdCanBuildView() ? '<div class="section-gap"><button type="button" class="btn btn-primary" data-cvd="new-view">+ New view</button></div>' : '';
  return head('Saved views', 'Views set up by your team, run for you with your own access. New views and changes go through a change request.') + cvdNewBtn + (typeof fbBuilderPanel === 'function' ? fbBuilderPanel() : '') +
    `<section class="panel"><div class="panel-head"><div class="panel-title">Views you can see</div></div><div class="w-types">${list || empty('◔', 'No saved views yet', 'A view is made by proposing it; an AI client can draft one for you to approve.', {label: 'Open dashboards', view: 'insights'})}</div></section>` + (body ? `<div id="nwOpened" tabindex="-1">${body}</div>` : '') + readyMade;
}

// ------------------------------------------------------------------ wiring
const NW_VIEWS = {today: ['Today', nwTodayView], mytime: ['My time', nwTimeView], planbudget: ['Plan and budget', nwPlanView], recycle: ['Templates and recycle bin', nwRecycleView], savedviews: ['Saved views', nwViewsView]};
const _nwRender = render;
render = function () {
  const v = NW_VIEWS[state.view];
  if (!v) { _nwRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = v[1]().replace(/STUDIOOS \/ [A-Z]+/, 'STUDIOOS / ' + v[0].toUpperCase());
  $('breadcrumb').textContent = v[0];
  document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === state.view));
};

document.addEventListener('change', e => {
  if (e.target.id !== 'nwProject') return;
  state.nw.projectId = Number(e.target.value) || null;
  state.nw.plan = null;
  render();
});

document.addEventListener('submit', async e => {
  if (e.target.id !== 'nwTimerForm') return;
  e.preventDefault();
  const button = e.target.querySelector('button[type="submit"]');
  if (button.disabled) return;
  const f = new FormData(e.target), tid = Number(f.get('task_id')) || 0, act = String(f.get('activity') || '').trim();
  if (Boolean(tid) === Boolean(act)) {
    notify('Choose one: a task or a general activity.', true);
    return; // leave both inputs visible and unchanged so the person can choose
  }
  const work = state.nw;
  button.disabled = true;
  button.textContent = 'Starting…';
  try {
    await nwApi('/api/time/timer/start', tid ? {task_id: tid} : {activity: act});
    work.time = null;
    if (state.nw === work && state.view === 'mytime') render();
  } catch (err) {
    if (state.nw === work) notify(err.message, true);
  } finally {
    button.disabled = false;
    button.textContent = 'Start timer';
  }
});

document.addEventListener('click', async e => {
  if (e.target.closest('[data-time-retry]')) {
    state.nw.timeFailed = false;
    render();
    return;
  }
  if (e.target.closest('[data-today-retry]')) {
    state.nw.todayFailed = false;
    render();
    return;
  }
  const filter = e.target.closest('[data-today-filter]');
  if (filter) {
    state.nw.todayFilter = filter.dataset.todayFilter;
    render();
    document.querySelector('[data-today-filter][aria-pressed="true"]')?.focus();
    return;
  }
  const nav = e.target.closest('[data-view="today"],[data-view="mytime"],[data-view="planbudget"],[data-view="recycle"],[data-view="savedviews"]');
  if (nav) { state.nw.views = null; state.nw.ran = null; state.nw.recycle = null; state.nw.today = null; state.nw.todayFailed = false; state.nw.time = null; state.nw.timeFailed = false; state.nw.plan = null; return; }
  const b = e.target.closest('[data-nw]');
  if (!b) return;
  e.preventDefault();
  try {
    b.disabled = true;
    if (b.dataset.nw === 'stop') {
      const r = await nwApi('/api/time/timer/stop', {});
      notify(`Drafted a ${nwMins(r.minutes)} entry (change request #${r.ticket_id}). It is recorded when approved.`);
    } else if (b.dataset.nw === 'delete-task') {
      const reason = (await askText('Why should this task be deleted?', '', 'Propose deletion'))?.trim();
      if (!reason) return;
      const r = await nwApi('/api/work/propose', {kind: 'work_task_delete', data: {task_id: Number(b.dataset.id), reason}});
      notify(`Change request #${r.ticket_id} sent for approval. The task moves to the recycle bin after approval.`);
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(r.ticket_id, 'Removal ready to check');
      await refresh();
      return;
    } else if (b.dataset.nw === 'restore') {
      const r = await nwApi('/api/work/propose', {kind: 'work_task_restore', data: {task_id: Number(b.dataset.id)}});
      notify(`Change request #${r.ticket_id} opened to restore "${b.dataset.title || 'the task'}". It returns when approved.`);
      await refresh();
      return;
    } else if (b.dataset.nw === 'budget-ack') {
      const note = (await askText('Why is this over budget, and what happens next? (at least 5 characters)', '', 'Send for approval'))?.trim();
      if (!note) return;
      if (note.length < 5) { notify('Write at least 5 characters.', true); return; }
      const r = await nwApi('/api/budgets/propose', {kind: 'budget_ack', data: {breach_id: Number(b.dataset.id), note}});
      notify(`Change request #${r.ticket_id} opened. The note is saved when it is approved.`);
      return;
    } else if (b.dataset.nw === 'stage-template-delete') {
      if (!await askConfirm('Ask to remove this ready-made task?', 'Send for approval')) return;
      await tpDeleteStageTemplate(b.dataset.id);
      return;
    } else if (b.dataset.nw === 'use-template') {
      const r = await nwApi(`/api/viewspecs/templates/${encodeURIComponent(b.dataset.key)}/propose`, {scope: b.dataset.scope});
      notify(r.already ? 'You have this view already, and it is the newest.' : r.auto_approved ? 'View added. It is in your list.' : `Change request #${r.ticket_id} opened. The view appears once it is approved.`);
      if (r.auto_approved) state.nw.views = null;
      render();
      return;
    } else if (b.dataset.nw === 'run-view') {
      state.nw.openView = b.dataset.key;
      if (typeof fbReset === 'function') fbReset();
      try { state.nw.ran = await nwApi(`/api/viewspecs/${encodeURIComponent(b.dataset.key)}/run`); }
      catch (err) { state.nw.ran = {name: b.dataset.key, version: '', error: err.message}; }
      render();
      $('nwOpened')?.scrollIntoView({block: 'start'});      // the view opens below the list: go to it
      return;
    } else if (b.dataset.nw === 'discard') {
      if (typeof askConfirm === 'function' && !await askConfirm('Discard this running timer? The tracked time will not be saved.', 'Discard')) { b.disabled = false; return; }
      await nwApi('/api/time/timer/discard', {});
      notify('Timer discarded.');
    }
    state.nw.time = null;
    render();
  } catch (err) { notify(err.message, true); }
  finally { b.disabled = false; }
});

document.addEventListener('submit', async e => {
  const id = e.target.id;
  if (!['nwLinkForm', 'nwStageForm', 'nwBaselineForm', 'nwMoveForm', 'nwTemplateForm'].includes(id)) return;
  e.preventDefault();
  const f = new FormData(e.target), pid = state.nw.projectId;
  const body = id === 'nwLinkForm' ? {kind: 'work_link', data: {predecessor_id: Number(f.get('pred')), successor_id: Number(f.get('succ')), kind: String(f.get('kind')), link_type: String(f.get('link_type')), lag_days: Number(f.get('lag_days') || 0)}}
    : id === 'nwStageForm' ? {kind: 'work_stage', data: {project_id: pid, name: String(f.get('name')).trim(), client_visible: false}}
    : id === 'nwMoveForm' ? {kind: 'work_task_structure', data: {task_id: Number(f.get('task')), stage_id: Number(f.get('stage'))}}
    : id === 'nwTemplateForm' ? {kind: 'work_apply_template', data: {template_key: String(f.get('template')).trim(), project_id: pid, start_date: String(f.get('start'))}}
    : {kind: 'work_baseline', data: {project_id: pid, label: String(f.get('label')).trim()}};
  try {
    const r = await nwApi('/api/work/propose', body);
    notify(`Change request #${r.ticket_id} opened. Nothing changes until it is approved.`);
    e.target.reset();
  } catch (err) { notify(err.message, true); }
});

document.addEventListener('submit', async e => {
  const id = e.target.id;
  if (!['nwBudgetForm', 'nwBudgetOffForm', 'nwUnlinkForm', 'nwStageTemplateForm'].includes(id)) return;
  e.preventDefault();
  const f = new FormData(e.target), pid = state.nw.projectId, btn = e.target.querySelector('button[type="submit"]');
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    if (id === 'nwStageTemplateForm') {
      const days = String(f.get('days') || '').trim();
      await tpAddStageTemplate({name: String(f.get('title')).trim(), title: String(f.get('title')).trim(), stage: String(f.get('stage')), task_type: String(f.get('task_type')), priority: String(f.get('priority')),
        description: String(f.get('description') || '').trim() || null, checklist: String(f.get('checklist') || '').split('\n').map(x => x.trim()).filter(Boolean), due_offset_days: days === '' ? null : Number(days)});
    } else {
      const [scope, ref] = String(f.get('what') || '').split(':'), paise = id === 'nwBudgetForm' ? gkPaise(f.get('amount')) : 0;
      if (paise === null || (id === 'nwBudgetForm' && paise <= 0)) throw new Error('Enter the budget in rupees, like 250000.');
      const r = id === 'nwUnlinkForm' ? await nwApi('/api/work/propose', {kind: 'work_unlink', data: {link_id: Number(f.get('link'))}})
        : await nwApi('/api/budgets/propose', id === 'nwBudgetForm' ? {kind: 'budget_set', data: {project_id: pid, scope, ref_id: Number(ref), amount_paise: paise}} : {kind: 'budget_retire', data: {budget_id: Number(f.get('budget'))}});
      notify(`Change request #${r.ticket_id} opened. Nothing changes until it is approved.`);
    }
    e.target.reset();
  } catch (err) { notify(err.message, true); }
  finally { btn.disabled = false; }
});

document.addEventListener('submit', async e => {
  if (e.target.id !== 'nwWorkloadForm') return;
  e.preventDefault();
  const f = new FormData(e.target);
  const q = new URLSearchParams({assignee: String(f.get('assignee')).trim(), due_date: String(f.get('due')), start_date: String(f.get('start') || ''),
    estimate_minutes: String(Math.round((Number(f.get('hours')) || 0) * 60))});
  try { state.nw.workload = await nwApi('/api/time/workload?' + q.toString()); } catch (err) { state.nw.workload = null; notify(err.message, true); }
  render();
});

// ------------------------------------------------------------------ view tickets: what the draft would show, and as another role (owner)
const _nwTicketDetail = ticketDetail;
ticketDetail = function (t) {
  const html = _nwTicketDetail(t);
  const views = (t.items || []).filter(i => String(i.item_type).startsWith('view_'));
  if (!views.length) return html;
  state.nw.vp = state.nw.vp || {};
  views.forEach(i => { state.nw.vp[i.id] = i.after; });
  return html + views.map(i => `<section class="panel section-gap vp-panel"><div class="panel-head"><div><div class="panel-title">Preview of item #${Number(i.id)}</div>` +
    `<div class="panel-sub">What this view would show, and what changes. ${state.user?.role === 'admin' ? 'Choose a role to see it as they would.' : ''}</div></div></div>` +
    `<div class="panel-body">${state.user?.role === 'admin' ? `<div class="ov-chips">${['', 'manager', 'architect', 'site_engineer', 'accounts'].map(r => `<button type="button" class="ov-chip" data-nw="vp-role" data-item="${Number(i.id)}" data-role="${r}" aria-pressed="${(state.nw.vpRole || '') === r}">${r ? esc(r.replace('_', ' ')) : 'Me'}</button>`).join('')}</div>` : ''}` +
    `<div class="vp-box" data-vp="${Number(i.id)}"><p class="muted">Loading the preview…</p></div></div></section>`).join('');
};

async function nwLoadPreviews() {
  for (const box of document.querySelectorAll('.vp-box[data-vp]')) {
    const id = box.dataset.vp, after = (state.nw.vp || {})[id];
    if (!after || box.dataset.loaded === (state.nw.vpRole || '') + '!') continue;
    box.dataset.loaded = (state.nw.vpRole || '') + '!';
    const body = after.spec ? {spec: after.spec} : {view_id: after.view_id, to_version: after.to_version};
    if (state.nw.vpRole) body.as_role = state.nw.vpRole;
    try {
      const r = await nwApi('/api/viewspecs/preview', body);
      box.innerHTML = (r.valid ? '' : `<div class="notice fail"><div><strong>Not valid</strong><ul>${r.errors.map(e => `<li>${esc(e.path)}: ${esc(e.message)}</li>`).join('')}</ul></div></div>`) +
        (r.diff.length ? `<div class="w-sub">Changes</div><ul>${r.diff.slice(0, 40).map(d => `<li><code>${esc(d)}</code></li>`).join('')}</ul>` : '') +
        (r.warnings.map(w => `<p class="preview-flag">⚑ ${esc(w)}</p>`).join('')) +
        (r.shown ? `<div class="w-sub">${r.as_role ? 'As ' + esc(r.as_role.replace('_', ' ')) + ' would see it' : 'What you would see'}</div>${vRender(r.shown)}` : '');
    } catch (err) { box.innerHTML = `<p class="muted">${esc(err.message)}</p>`; }
  }
}
onAfterRender(() => { setTimeout(nwLoadPreviews, 0); });
document.addEventListener('click', e => {
  const b = e.target.closest('[data-nw="vp-role"]');
  if (!b) return;
  state.nw.vpRole = b.dataset.role;
  document.querySelectorAll('.vp-box').forEach(x => { delete x.dataset.loaded; });
  document.querySelectorAll('[data-nw="vp-role"]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.role === (state.nw.vpRole || ''))));
  nwLoadPreviews();
});
document.addEventListener('submit', async e => {
  if (e.target.id !== 'nwStatusForm') return;
  e.preventDefault();
  const text = String(new FormData(e.target).get('text') || '').trim();
  const work = state.nw;
  if (!text || work.statusBusy) return;
  work.statusText = text;
  work.statusBusy = true;
  render();
  try {
    const result = await nwApi('/api/rhythm/status/reply', {text});
    if (state.nw !== work) return;
    work.status = result;
    work.statusText = '';
  } catch (err) {
    if (state.nw === work) notify(err.message, true);
  } finally {
    work.statusBusy = false;
    if (state.nw === work && state.view === 'today') render();
  }
});
document.addEventListener('input', e => {
  if (e.target.closest('#nwStatusForm') && e.target.name === 'text') state.nw.statusText = e.target.value;
});
