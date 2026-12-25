/* The Schedule page of a project (timeline, critical path, baselines, moving linked tasks, bringing in a task list,
   planned against actual) and the weekly workload. Every sum and rule comes from the server (schedule_core.py);
   this file only draws it. Nothing is saved except through a change request that a person approves. */
state.sc = {plan: null, source: null, loading: false, error: '', zoom: '', baseline: 0, perf: null, perfOpen: false, dialog: null};
state.wl = {data: null, loading: false, error: '', open: null, weeks: typeof window !== 'undefined' && window.matchMedia?.('(max-width: 740px)').matches ? 1 : 6};

const SC_ROW = 44, SC_HEAD = 44, SC_ZOOMS = [['day', 'Days', 26], ['week', 'Weeks', 11], ['month', 'Months', 4]];
const SC_LINKS = [['finish_to_start', 'Starts after the first one finishes'], ['start_to_start', 'Starts after the first one starts'],
  ['finish_to_finish', 'Finishes after the first one finishes'], ['start_to_finish', 'Finishes after the first one starts']];
const SC_LINK_KINDS = [['hard', 'Must follow (moves with it)'], ['soft', 'Should follow (only warns)'], ['related', 'Related (no effect)']];

const scDay = iso => Date.parse(String(iso).slice(0, 10) + 'T00:00:00Z') / 86400000;
const scIso = n => new Date(n * 86400000).toISOString().slice(0, 10);
const scPlural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const scSpan = t => t.due || t.start ? [scDay(t.start && t.start <= (t.due || t.start) ? t.start : t.due), scDay(t.due || t.start)] : null;
const scHours = m => `${Math.round(Number(m || 0) / 6) / 10} h`;
const scDates = (start, due) => start && due && start !== due ? `${dayText(start)} to ${dayText(due)}` : due || start ? dayText(due || start) : 'No dates';

async function scLoad(source) {
  const sc = state.sc, session = state.session, pid = Number(source.project.id);
  if (sc.loading === source) return;
  if (sc.plan && sc.plan.project.id !== pid) Object.assign(sc, {plan: null, baseline: 0, zoom: '', perf: null, perfOpen: false});
  sc.loading = source;
  try {
    const q = sc.baseline ? '?baseline_id=' + Number(sc.baseline) : '';
    const plan = await api(`/api/work/projects/${pid}/schedule` + q);
    const perf = sc.perfOpen ? await api(`/api/work/projects/${pid}/performance` + q) : null;
    if (session !== state.session || sc.loading !== source) return;
    Object.assign(sc, {plan, perf, source, error: ''});
  } catch (err) {
    if (session !== state.session || sc.loading !== source) return;
    Object.assign(sc, {plan: null, source, error: err.message || 'Could not load the schedule.'});
  } finally { if (sc.loading === source) sc.loading = false; }
  if (state.view === 'project' && state.pp.tab === 'schedule') render();
}

function scPanel(d) {
  const sc = state.sc;
  if (sc.source !== d) scLoad(d);
  if (sc.error && sc.source === d) return `<section class="panel panel-body"><p>${esc(sc.error)}</p><button type="button" class="btn btn-secondary" data-sc="retry">Try again</button></section>`;
  if (!sc.plan || sc.plan.project.id !== Number(d.project.id)) return `<section class="panel panel-body">${uiSkeleton(5, 'Loading the schedule…')}</section>`;
  const p = sc.plan, dated = p.tasks.filter(scSpan);
  const may = p.can, button = (label, act, cls = 'btn-secondary') => `<button type="button" class="btn ${cls}" data-sc="${act}">${label}</button>`;
  const tools = (may.plan && p.tasks.length > 1 ? button('Link two tasks', 'link') : '') + (may.plan ? button('Bring in tasks', 'import') : '') +
    (may.plan && dated.length ? button('Freeze a baseline', 'baseline') : '') +
    (p.tasks.length ? `<a class="btn btn-secondary" href="/api/work/projects/${Number(p.project.id)}/schedule.csv" download>Download for Excel</a>` : '');
  const main = !p.tasks.length ? empty('▤', 'No tasks yet', may.plan ? 'Add a task, or bring in a list from Excel, CSV or Microsoft Project.' : 'Tasks added to this project appear here on a timeline.')
    : !dated.length ? empty('▤', 'No dates yet', 'Give the tasks a due date and they appear here on a timeline.') : scFacts(p) + scProblems(p) + scControls(p) + scChart(p);
  return `<section class="panel sc-panel"><div class="panel-head sc-head"><div class="panel-title">Schedule</div><div class="sc-tools">${tools}</div></div>` +
    `<div class="panel-body">${main}</div></section>${scUndated(p)}${may.hours && p.tasks.length ? scPerf(p) : ''}${may.plan ? scClient(p) : ''}`;
}

function scFacts(p) {
  const f = p.finish, critical = p.tasks.filter(t => t.critical && !t.closed).length;
  const tile = (label, value, note, tone = '') => `<div class="sense-kpi"><div class="sense-kpi-label">${label}</div><div class="sense-kpi-val sc-date ${tone}">${esc(value)}</div><div class="sense-kpi-sub">${esc(note)}</div></div>`;
  // Unfinished work with dates that have passed: no honest finish date until those dates are set again.
  const behind = p.tasks.filter(t => t.late).length, unsure = behind && f.expected && f.expected <= p.today;
  const slip = f.planned && f.expected ? Math.round(scDay(f.expected) - scDay(f.planned)) : 0;
  return `<div class="sense-kpi-grid sc-facts">` +
    tile('Planned finish', f.planned ? dayText(f.planned) : 'Not set', p.project.end_date ? 'Project finish date ' + dayText(p.project.end_date) : 'No finish date on the project') +
    unsure ? tile('Expected finish', 'Needs new dates', `${scPlural(behind, 'unfinished task')} ${behind === 1 ? 'has a date that has' : 'have dates that have'} passed`, 'sc-bad') :
    tile('Expected finish', f.expected ? dayText(f.expected) : 'All done', f.late_days ? `${scPlural(f.late_days, 'working day')} past the project’s finish date` : slip > 0 ? `${scPlural(slip, 'day')} later than planned` : 'As planned', f.late_days || slip > 0 ? 'sc-bad' : 'sc-ok') +
    tile('Critical tasks', String(critical), 'A day lost here moves the finish') +
    (f.baseline ? tile('Baseline finish', dayText(f.baseline), (p.baselines.find(b => b.id === p.baseline_id) || {}).label || 'Baseline') : '') + `</div>`;
}

function scProblems(p) {
  if (!p.broken.length && !p.problem) return '';
  const rows = p.broken.slice(0, 5).map(b => `<li><span>${esc(b.text)}</span>${p.can.move && !p.tasks.find(t => t.id === b.task_id)?.closed
    ? `<button type="button" class="btn btn-secondary btn-sm" data-sc="fix" data-id="${Number(b.before_id)}">Move linked tasks</button>` : ''}</li>`).join('');
  return `<div class="sc-warn" role="status"><strong>${p.problem ? esc(p.problem) : `${scPlural(p.broken.length, 'date')} no longer fit${p.broken.length === 1 ? 's' : ''} the links between tasks`}</strong><ul>${rows}</ul>` +
    `${p.broken.length > 5 ? `<p class="muted">And ${p.broken.length - 5} more, marked on the timeline.</p>` : ''}</div>`;
}

function scControls(p) {
  const zoom = scZoom(p);
  const base = p.baselines.length ? `<label class="sc-pick"><span>Compare with</span><select class="form-input" data-sc-baseline>${p.baselines.map(b =>
    `<option value="${Number(b.id)}"${b.id === p.baseline_id ? ' selected' : ''}>${esc(b.label)}, ${esc(dayText(b.frozen_at.slice(0, 10)))}</option>`).join('')}</select></label>` : '';
  const key = (cls, text) => `<li><svg width="26" height="12" aria-hidden="true">${cls === 'today' ? '<line class="sc-today" x1="13" x2="13" y1="0" y2="12"/>' : cls === 'spare' ? '<line class="sc-spare" x1="1" x2="25" y1="6" y2="6"/>'
    : `<rect class="sc-${cls}" x="1" y="${cls === 'base' ? 4 : 1}" width="24" height="${cls === 'base' ? 4 : 10}" rx="3"/>`}</svg>${text}</li>`;
  return `<div class="sc-controls"><div class="sc-zoom" role="group" aria-label="Timeline scale">${SC_ZOOMS.map(([k, label]) =>
    `<button type="button" class="ov-chip" data-sc-zoom="${k}" aria-pressed="${zoom[0] === k}">${label}</button>`).join('')}</div>${base}</div>` +
    `<ul class="sc-key" aria-label="What the colours mean">${key('bar', 'Planned')}${key('bar sc-critical', 'Critical')}${key('bar sc-done', 'Done')}${key('spare', 'Spare days')}` +
    `${key('expected', 'Expected finish')}${p.baselines.length ? key('base', 'Baseline') : ''}${key('today', 'Today')}</ul>`;
}

function scRange(p) {
  let from = scDay(p.today), to = from;
  const see = iso => { if (iso) { from = Math.min(from, scDay(iso)); to = Math.max(to, scDay(iso)); } };
  p.tasks.forEach(t => { const s = scSpan(t); if (s) { from = Math.min(from, s[0]); to = Math.max(to, s[1]); } see(t.expected); see(t.baseline?.start); see(t.baseline?.due); });
  see(p.project.end_date);
  return [from - 3, to + 10];
}

function scZoom(p) {
  const [a, b] = scRange(p), chosen = SC_ZOOMS.find(z => z[0] === state.sc.zoom);
  const zoom = chosen || SC_ZOOMS.find(z => (b - a) * z[2] <= 1500) || SC_ZOOMS[2];
  return [zoom[0], Math.min(zoom[2], 16000 / (b - a))];       // a date typed years away must not draw a mile-wide chart
}

// The chart opens with today in view; after that it keeps the place the person scrolled to.
let scSpot = null;
document.addEventListener('scroll', e => { if (e.target.classList?.contains('sc-chart')) scSpot = {at: scSpotKey(), x: e.target.scrollLeft, y: e.target.scrollTop}; }, true);
const scSpotKey = () => `${state.sc.plan?.project.id}-${scZoom(state.sc.plan)[0]}`;
function scPlace() {
  const chart = document.querySelector('.sc-chart');
  if (!chart || !state.sc.plan) return;
  if (scSpot?.at === scSpotKey()) { chart.scrollLeft = scSpot.x; chart.scrollTop = scSpot.y; return; }
  const today = Number(chart.querySelector('.sc-body .sc-today').getAttribute('x1')), names = chart.querySelector('.sc-names').offsetWidth;
  chart.scrollLeft = Math.max(0, today - (chart.clientWidth - names) / 3);
}
const _scRender = render;
render = function () { _scRender(); if (state.view === 'project' && state.pp.tab === 'schedule') scPlace(); };

// Rows in the order people read a plan: stage by stage, a subtask under its parent.
function scRows(p) {
  const rows = [], placed = new Set(), byId = new Map(p.tasks.map(t => [t.id, t]));
  const order = (a, b) => (scSpan(a)?.[0] ?? 1e9) - (scSpan(b)?.[0] ?? 1e9) || a.id - b.id;
  const add = (t, depth) => {
    if (placed.has(t.id)) return;
    placed.add(t.id);
    if (scSpan(t)) rows.push({task: t, depth});
    p.tasks.filter(x => x.parent_id === t.id).sort(order).forEach(x => add(x, Math.min(depth + 1, 3)));
  };
  const groups = [...p.stages, {id: null, name: p.stages.length ? 'No stage' : ''}];
  const known = new Set(p.stages.map(s => s.id));
  for (const g of groups) {
    const mine = p.tasks.filter(t => (known.has(t.stage_id) ? t.stage_id : null) === g.id && !byId.has(t.parent_id)).sort(order);
    const at = rows.length;
    mine.forEach(t => add(t, 0));
    if (g.name && rows.length > at) {
      const spans = rows.slice(at).map(r => scSpan(r.task));
      rows.splice(at, 0, {stage: g.name, span: [Math.min(...spans.map(s => s[0])), Math.max(...spans.map(s => s[1]))]});
    }
  }
  return rows;
}

function scSay(t) {   // the row in words, for anyone who cannot see the picture
  const slip = t.slip?.due;
  return [t.title, scDates(t.start, t.due), t.closed ? 'done' : t.late ? 'late' : '', t.critical && !t.closed ? 'critical' : t.spare > 0 ? `${scPlural(t.spare, 'spare day')}` : '',
    slip > 0 ? `${scPlural(slip, 'day')} later than the baseline` : slip < 0 ? `${scPlural(-slip, 'day')} earlier than the baseline` : ''].filter(Boolean).join(', ');
}

function scChart(p) {
  const [from, to] = scRange(p), px = scZoom(p)[1], x = day => Math.round((day - from) * px * 10) / 10;
  const rows = scRows(p), width = Math.ceil(x(to + 1)), height = rows.length * SC_ROW, at = new Map(rows.map((r, i) => [r.task?.id, i]));
  const off = new Set(p.off_weekdays), holidays = new Set(p.holidays.map(scDay));
  const works = d => !off.has((new Date(d * 86400000).getUTCDay() + 6) % 7) && !holidays.has(d);
  const broken = new Set(p.broken.map(b => `${b.before_id}-${b.task_id}`));

  let shade = '', ticks = '', heads = '';
  if (px >= 8) for (let d = from; d <= to; d++) if (!works(d)) shade += `<rect class="sc-off" x="${x(d)}" y="0" width="${px}" height="${height}"/>`;
  for (let d = from; d <= to; d++) {
    const date = new Date(d * 86400000), first = date.getUTCDate() === 1;
    if (first || d === from) {
      const month = dayText(scIso(d)).replace(/^\d+ /, '');
      const next = scDay(new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 1)).toISOString());
      if ((Math.min(next, to + 1) - d) * px > 62) heads += `<text class="sc-month" x="${x(d) + 6}" y="17">${esc(month)}</text>`;
      if (first) ticks += `<line class="sc-line" x1="${x(d)}" x2="${x(d)}" y1="0" y2="${height}"/>`;
    }
    if (px >= 20 || (px >= 8 && date.getUTCDay() === 1)) heads += `<text class="sc-num" x="${x(d) + px / 2}" y="36" text-anchor="middle">${date.getUTCDate()}</text>`;
  }

  let bars = '';
  rows.forEach((r, i) => {
    const y = i * SC_ROW;
    bars += `<line class="sc-rule" x1="0" x2="${width}" y1="${y + SC_ROW}" y2="${y + SC_ROW}"/>`;
    if (r.stage) { bars += `<rect class="sc-stage" x="${x(r.span[0])}" y="${y + 18}" width="${(r.span[1] - r.span[0] + 1) * px}" height="8" rx="4"/>`; return; }
    const t = r.task, [s, e] = scSpan(t), w = Math.max(4, (e - s + 1) * px);
    if (t.baseline?.due) {
      const b0 = scDay(t.baseline.start && t.baseline.start <= t.baseline.due ? t.baseline.start : t.baseline.due), b1 = scDay(t.baseline.due);
      bars += `<rect class="sc-base" x="${x(b0)}" y="${y + 34}" width="${Math.max(4, (b1 - b0 + 1) * px)}" height="4" rx="2"/>`;
    }
    if (!t.closed && t.expected && scDay(t.expected) > e) bars += `<rect class="sc-expected" x="${x(s)}" y="${y + 11}" width="${(scDay(t.expected) - s + 1) * px}" height="20" rx="5"/>`;
    if (!t.closed && t.spare > 0) {
      let end = e;
      for (let left = Math.min(t.spare, 400); left > 0;) { end++; if (works(end)) left--; }
      bars += `<line class="sc-spare" x1="${x(e + 1)}" x2="${Math.min(width, x(end + 1))}" y1="${y + 21}" y2="${y + 21}"/>`;
    }
    const kind = t.closed ? ' sc-done' : t.critical ? ' sc-critical' : '';
    bars += `<g class="sc-task${p.can.move && !t.closed ? ' sc-movable' : ''}" data-sc-bar="${Number(t.id)}"><title>${esc(scSay(t))}</title><rect class="sc-bar${kind}" x="${x(s)}" y="${y + 11}" width="${w}" height="20" rx="5"/>` +
      (!t.closed && t.progress > 0 ? `<rect class="sc-progress" x="${x(s)}" y="${y + 27}" width="${w * Math.min(100, t.progress) / 100}" height="4" rx="2"/>` : '') + `</g>`;
  });

  let lines = '';
  for (const l of p.links) {
    const a = at.get(l.predecessor_id), b = at.get(l.successor_id);
    if (a === undefined || b === undefined || !['hard', 'soft'].includes(l.kind)) continue;
    const [as, ae] = scSpan(rows[a].task), [bs, be] = scSpan(rows[b].task);
    const fromEnd = l.link_type === 'finish_to_start' || l.link_type === 'finish_to_finish', toStart = l.link_type === 'finish_to_start' || l.link_type === 'start_to_start';
    const x1 = x(fromEnd ? ae + 1 : as), x2 = x(toStart ? bs : be + 1), y1 = a * SC_ROW + 21, y2 = b * SC_ROW + 21;
    const out = x1 + (fromEnd ? 8 : -8), into = x2 + (toStart ? -8 : 8), mid = y1 + (y2 > y1 ? 1 : -1) * SC_ROW / 2;
    const red = broken.has(`${l.predecessor_id}-${l.successor_id}`), hot = rows[a].task.critical && rows[b].task.critical && l.kind === 'hard';
    lines += `<path class="sc-link${l.kind === 'soft' ? ' sc-soft' : ''}${red ? ' sc-broken' : hot ? ' sc-hot' : ''}" d="M${x1} ${y1}H${out}V${mid}H${into}V${y2}H${x2}" marker-end="url(#scArrow${red ? 'Bad' : ''})"/>`;
  }
  const today = x(scDay(p.today) + .5), finish = p.project.end_date ? x(scDay(p.project.end_date) + 1) : null;
  const names = rows.map(r => r.stage ? `<div class="sc-name sc-name-stage">${esc(r.stage)}</div>`
    : `<button type="button" class="sc-name sc-depth-${r.depth}" data-sc="task" data-id="${Number(r.task.id)}" aria-label="${esc(scSay(r.task))}"><span class="sc-title">${esc(r.task.title)}</span>` +
      `<span class="sc-sub${r.task.late ? ' sc-bad' : ''}">${esc(r.task.closed ? 'Done' : r.task.late ? 'Late, due ' + dayText(r.task.due) : scDates(r.task.start, r.task.due))}${r.task.slip?.due ? ` · ${r.task.slip.due > 0 ? '+' : '−'}${Math.abs(r.task.slip.due)} d` : ''}</span></button>`).join('');
  return `<div class="sc-chart" tabindex="0" role="region" aria-label="Timeline. Scroll sideways to see other dates."><div class="sc-corner">Task</div>` +
    `<svg class="sc-top" width="${width}" height="${SC_HEAD}" aria-hidden="true">${heads}</svg><div class="sc-names">${names}</div>` +
    `<svg class="sc-body" width="${width}" height="${height}" aria-hidden="true" data-px="${px}"><defs><marker id="scArrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="sc-tip" d="M0 0L8 4L0 8z"/></marker>` +
    `<marker id="scArrowBad" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path class="sc-tip-bad" d="M0 0L8 4L0 8z"/></marker></defs>` +
    `${shade}${ticks}${lines}${bars}${finish === null ? '' : `<line class="sc-end" x1="${finish}" x2="${finish}" y1="0" y2="${height}"/>`}<line class="sc-today" x1="${today}" x2="${today}" y1="0" y2="${height}"/></svg></div>`;
}

function scUndated(p) {
  const rows = p.tasks.filter(t => !scSpan(t) && !t.closed);
  if (!rows.length || rows.length === p.tasks.filter(t => !t.closed).length && !p.tasks.some(scSpan)) return '';
  return `<details class="panel sc-more"><summary>${scPlural(rows.length, 'task')} without dates</summary><div class="panel-body sc-list">${rows.slice(0, 100).map(t =>
    `<button type="button" class="sc-row" data-sc="task" data-id="${Number(t.id)}"><strong>${esc(t.title)}</strong><span class="muted">${esc(t.assignee || 'Nobody assigned')}</span></button>`).join('')}</div></details>`;
}

/* ---------- planned against actual ---------- */
function scPerf(p) {
  const sc = state.sc, r = sc.perf;
  let body = uiSkeleton(3, 'Adding up the hours…');
  if (r) {
    const pct = bps => Math.round(bps / 100), v = r.value;
    const bar = (label, bps, cls) => `<div class="sc-share"><span>${label}</span><svg viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true"><rect class="sc-share-bg" width="100" height="8"/><rect class="${cls}" width="${pct(bps)}" height="8"/></svg><strong>${pct(bps)}%</strong></div>`;
    const good = n => n >= 100 ? 'sc-ok' : 'sc-bad';
    const rupees = v ? `<dl class="pp-money">` +
      (v.schedule_per_100 === null ? '' : `<dt>For every ₹100 of work planned by today</dt><dd class="${good(v.schedule_per_100)}">₹${Number(v.schedule_per_100)} is done</dd>`) +
      (v.cost_per_100 === null ? '' : `<dt>For every ₹100 spent so far</dt><dd class="${good(v.cost_per_100)}">₹${Number(v.cost_per_100)} of work is done</dd>`) +
      `<dt>Value of the work done</dt><dd>${esc(ppRs(v.earned_paise))}</dd><dt>Value planned by today</dt><dd>${esc(ppRs(v.planned_paise))}</dd><dt>Spent so far</dt><dd>${esc(ppRs(v.spent_paise))}</dd></dl>` +
      `<p class="muted">Worked out from the approved spending budget of ${esc(ppRs(v.budget_paise))} and how far the tasks have got.</p>`
      : r.shares ? '<p class="muted">Approve a spending budget to see the work done in rupees.</p>' : '';
    const table = r.tasks.length ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Task</th><th class="num">Planned</th><th class="num">Logged</th><th class="num">Over</th></tr></thead><tbody>${r.tasks.slice(0, 50).map(t =>
      `<tr><td><strong>${esc(t.title)}</strong><div class="muted">${esc([t.assignee || 'Nobody assigned', t.stage].filter(Boolean).join(' · '))}</div></td><td class="num">${t.planned_minutes ? scHours(t.planned_minutes) : '—'}</td>` +
      `<td class="num">${scHours(t.actual_minutes)}${t.waiting_minutes ? `<div class="muted">+ ${scHours(t.waiting_minutes)} to approve</div>` : ''}</td><td class="num${t.over_minutes ? ' sc-bad' : ''}">${t.over_minutes ? scHours(t.over_minutes) : '—'}</td></tr>`).join('')}</tbody>` +
      `<tfoot><tr><th>All tasks</th><th class="num">${scHours(r.planned_minutes)}</th><th class="num">${scHours(r.actual_minutes)}</th><th></th></tr></tfoot></table></div>` : '<p class="muted">No planned or logged hours yet.</p>';
    body = (r.shares ? `<div class="sc-shares">${bar('Planned by today', r.shares.planned_bps, 'sc-share-plan')}${bar('Done', r.shares.done_bps, 'sc-share-done')}</div>` : '') + rupees + table +
      (r.unestimated ? `<p class="muted">${scPlural(r.unestimated, 'task')} ha${r.unestimated === 1 ? 's' : 've'} no estimated hours${r.shares?.basis === 'days' ? ', so the shares above count working days instead' : ''}.</p>` : '') +
      (r.baseline ? `<p class="muted">Planned dates are from the baseline “${esc(r.baseline.label)}”.</p>` : '');
  }
  return `<details class="panel sc-more" data-sc-perf${sc.perfOpen ? ' open' : ''}><summary>Planned and actual</summary><div class="panel-body">${body}</div></details>`;
}

function scClient(p) {
  const on = p.client_schedule, marked = p.tasks.filter(t => t.client_visible).length + p.stages.filter(s => s.client_visible).length;
  return `<section class="panel panel-body sc-client"><div><strong>Client portal: schedule ${on ? 'shown' : 'hidden'}</strong><p class="muted">The client sees only stages and tasks marked “visible to the client”, their dates and whether they are done. ` +
    `${marked ? `${marked} marked now.` : 'Nothing is marked yet.'}</p></div><button type="button" class="btn btn-secondary" data-sc="client">${on ? 'Hide from the client' : 'Show to the client'}</button></section>`;
}

/* ---------- saving: a change request, approved in the same tap when this person may approve it ---------- */
async function scPropose(kind, data, words) {
  const key = (state.sc.dialog && state.sc.dialog.key) || formRequestKey();
  const mayApprove = state.sc.dialog?.canApprove ?? state.sc.plan?.can.approve.includes(kind);
  const drafted = await api('/api/work/propose', {method: 'POST', body: JSON.stringify({kind, data, request_key: key})});
  if (drafted.queued) return false;
  if (mayApprove) await api(`/api/tickets/${Number(drafted.ticket_id)}/approve-and-save`, {method: 'POST', body: JSON.stringify({confirmed: [], note: 'Approved on the schedule'})});
  notify(mayApprove ? words : `Change request #${drafted.ticket_id} sent. Nothing changes until it is approved.`);
  return true;
}

async function scRefresh() {
  await refresh();
  if (state.view === 'project' && state.pp.id && await ppLoad(state.pp.id)) render();
}

function scDialog(title, body, extra = {}) {
  let box = document.getElementById('scDialog');
  if (!box) {
    box = document.createElement('dialog');
    box.id = 'scDialog';
    box.className = 'modal sc-dialog';
    box.setAttribute('aria-labelledby', 'scDialogTitle');
    document.body.appendChild(box);
    box.addEventListener('close', () => { const d = state.sc.dialog; state.sc.dialog = null; d?.closed?.(); });
  }
  state.sc.dialog = {key: formRequestKey(), ...extra};
  box.innerHTML = `<div class="modal-head"><h3 id="scDialogTitle">${esc(title)}</h3><button type="button" class="icon-btn" data-sc="close" aria-label="Close">✕</button></div>${body}`;
  if (!box.open) box.showModal();
  return box;
}
const scCloseDialog = () => document.getElementById('scDialog')?.close();
const scActions = (submit, disabled = false) => `<div class="modal-actions"><button type="button" class="btn btn-secondary" data-sc="close">Cancel</button><button type="submit" class="btn btn-primary" id="scGo"${disabled ? ' disabled' : ''}>${submit}</button></div>`;
const scOptions = (list, chosen) => list.map(([v, label]) => `<option value="${esc(v)}"${String(v) === String(chosen) ? ' selected' : ''}>${esc(label)}</option>`).join('');

/* ---------- one task: its dates and its links ---------- */
function scTaskDialog(id, dates) {
  const p = state.sc.plan, t = p.tasks.find(x => x.id === Number(id));
  if (!t) return;
  const name = i => p.tasks.find(x => x.id === i)?.title || 'A task';
  const links = p.links.filter(l => l.predecessor_id === t.id || l.successor_id === t.id);
  const linkRows = links.map(l => {
    const before = l.successor_id === t.id, other = name(before ? l.predecessor_id : l.successor_id), wait = l.lag_days;
    const how = l.kind === 'hard' || l.kind === 'soft' ? (SC_LINKS.find(x => x[0] === l.link_type) || SC_LINKS[0])[1].replace('the first one', before ? `“${other}”` : `“${t.title}”`) : 'Related';
    return `<li><span><strong>${esc(before ? 'This task' : other)}</strong> ${esc(how.charAt(0).toLowerCase() + how.slice(1))}${wait ? `, ${wait > 0 ? 'then waits ' + scPlural(wait, 'working day') : 'overlapping by ' + scPlural(-wait, 'working day')}` : ''}${l.kind === 'soft' ? ' (only warns)' : ''}</span>` +
      `${p.can.plan ? `<button type="button" class="btn btn-secondary btn-sm" data-sc="unlink" data-id="${Number(l.id)}">Remove link</button>` : ''}</li>`;
  }).join('');
  const facts = [t.assignee || 'Nobody assigned', t.closed ? 'Done' : t.critical ? 'Critical: a day lost here moves the finish' : t.spare > 0 ? `${scPlural(t.spare, 'spare working day')} before it delays the finish` : '',
    t.slip?.start ? `Starts ${scPlural(Math.abs(t.slip.start), 'day')} ${t.slip.start > 0 ? 'later' : 'earlier'} than the baseline` : '', t.slip?.due ? `Due ${scPlural(Math.abs(t.slip.due), 'day')} ${t.slip.due > 0 ? 'later' : 'earlier'} than the baseline` : ''].filter(Boolean);
  const canMove = p.can.move && !t.closed;
  const form = canMove ? `<div class="sc-dates"><div class="field"><label for="sc-start">Start date</label><input id="sc-start" class="form-input" type="date" name="start" value="${esc(dates?.start ?? t.start)}"></div>` +
    `<div class="field"><label for="sc-due">Due date</label><input id="sc-due" class="form-input" type="date" name="due" value="${esc(dates?.due ?? t.due)}" required></div></div>` +
    `<label class="sc-check"><input type="checkbox" name="keep"> <span>Keep the gaps between linked tasks</span></label><div id="scPreview" aria-live="polite"></div>` +
    `<div class="field"><label for="sc-reason">Reason (optional)</label><input id="sc-reason" class="form-input" name="reason" maxlength="500"></div>` : `<p>${esc(scDates(t.start, t.due))}</p>`;
  scDialog(t.title, `<form id="scMoveForm" data-id="${Number(t.id)}" class="sc-form"><ul class="sc-meta">${facts.map(f => `<li>${esc(f)}</li>`).join('')}</ul>${form}` +
    (links.length ? `<h4>Linked tasks</h4><ul class="sc-links">${linkRows}</ul>` : '<p class="muted">Not linked to another task.</p>') +
    `<div class="modal-actions"><button type="button" class="btn btn-secondary" data-sc="open" data-id="${Number(t.id)}">Open task</button>${canMove ? '<button type="submit" class="btn btn-primary" id="scGo" disabled>Move</button>' : ''}</div></form>`, {task: t});
  if (canMove && dates) scPreview();
}

const scMoved = r => r.moves.filter(m => m.start !== m.from_start || m.due !== m.from_due);

function scMovesHtml(r) {
  const moves = scMoved(r);
  const row = m => `<li><strong>${esc(m.title)}</strong><span>${esc(scDates(m.from_start, m.from_due))} → <b>${esc(scDates(m.start, m.due))}</b></span></li>`;
  const later = r.finish_before && r.finish_after ? Math.round(scDay(r.finish_after) - scDay(r.finish_before)) : 0;
  return `<p><strong>${scPlural(moves.length, 'task')} move${moves.length === 1 ? 's' : ''}.</strong> ${later ? `The planned finish goes from ${esc(dayText(r.finish_before))} to <span class="${later > 0 ? 'sc-bad' : 'sc-ok'}">${esc(dayText(r.finish_after))}</span>.` : 'The planned finish stays the same.'}</p>` +
    `<ul class="sc-moves">${moves.map(row).join('')}</ul>` +
    [...r.warnings, ...r.left.map(l => `“${l.title}” stays where it is: ${l.reason}`)].map(w => `<p class="sc-warn">${esc(w)}</p>`).join('');
}

let scTimer = 0, scTurn = 0;
async function scPreview() {
  const form = document.getElementById('scMoveForm'), box = document.getElementById('scPreview'), d = state.sc.dialog;
  if (!form || !box || !d) return;
  const go = document.getElementById('scGo'), turn = ++scTurn, start = form.elements.start.value, due = form.elements.due.value;
  go.disabled = true;
  d.result = null;
  if (!due || (start === d.task.start && due === d.task.due && !d.fix)) { box.innerHTML = ''; return; }
  box.innerHTML = '<p class="muted">Checking what else moves…</p>';
  try {
    const keep = form.elements.keep.checked;
    const r = await api(`/api/work/projects/${Number(state.sc.plan.project.id)}/reschedule/preview`, {method: 'POST', body: JSON.stringify({changes: [{id: d.task.id, start, due}], keep_gaps: keep})});
    if (turn !== scTurn || state.sc.dialog !== d) return;
    box.innerHTML = r.moves.length ? scMovesHtml(r) : '<p class="muted">Nothing needs to move.</p>';
    Object.assign(d, {result: r, keep, canApprove: r.can_approve, key: formRequestKey()});
    go.disabled = !r.moves.length;
    go.textContent = r.can_approve ? `Approve and move ${scPlural(scMoved(r).length, 'task')}` : 'Send for approval';
  } catch (err) { if (turn === scTurn) box.innerHTML = `<p class="sc-warn" role="alert">${esc(err.message)}</p>`; }
}

/* Changing a task's dates in the task panel: when other tasks are linked behind it, ask before saving.
   Returns 'moved' (dates saved with everything linked), 'alone' (save as usual) or 'stop' (nothing is saved). */
async function scBeforeDates(projectId, taskId, start, due) {
  if (!projectId || !due || !roleIn('TASK_CREATE_ROLES')) return 'alone';
  let r;
  try { r = await api(`/api/work/projects/${Number(projectId)}/reschedule/preview`, {method: 'POST', body: JSON.stringify({changes: [{id: Number(taskId), start: start || '', due}]})}); }
  catch (err) { return 'alone'; }       // the usual save says what is wrong
  if (!r.moves.some(m => m.id !== Number(taskId))) return 'alone';
  return new Promise(resolve => {
    let answer = 'stop';
    const box = scDialog('Other tasks are linked to this one', `<div class="sc-form">${scMovesHtml(r)}<div class="modal-actions"><button type="button" class="btn btn-secondary" id="scAlone">Only this task</button>` +
      `<button type="button" class="btn btn-primary" id="scTogether">${r.can_approve ? 'Approve and move all' : 'Send the move for approval'}</button></div></div>`, {canApprove: r.can_approve, closed: () => resolve(answer)});
    box.querySelector('#scAlone').addEventListener('click', () => { answer = 'alone'; box.close(); });
    box.querySelector('#scTogether').addEventListener('click', async e => {
      e.target.disabled = true;
      try { answer = await scPropose('work_reschedule', {project_id: Number(projectId), moves: r.moves, keep_gaps: false}, `${scPlural(scMoved(r).length, 'task')} moved.`) ? 'moved' : 'stop'; box.close(); }
      catch (err) { notify(err.message, true); e.target.disabled = false; }
    });
  });
}

/* ---------- linking, baselines and the client's view ---------- */
function scLinkDialog() {
  const open = state.sc.plan.tasks.map(t => [t.id, t.title]);
  scDialog('Link two tasks', `<form id="scLinkForm" class="sc-form"><div class="field"><label for="sc-pred">First task</label><select id="sc-pred" class="form-input" name="pred" required><option value="">Choose a task</option>${scOptions(open)}</select></div>` +
    `<div class="field"><label for="sc-succ">Task that follows</label><select id="sc-succ" class="form-input" name="succ" required><option value="">Choose a task</option>${scOptions(open)}</select></div>` +
    `<div class="field"><label for="sc-link_type">How it follows</label><select id="sc-link_type" class="form-input" name="link_type">${scOptions(SC_LINKS)}</select></div>` +
    `<div class="field"><label for="sc-lag_days">Then wait (working days)</label><input id="sc-lag_days" class="form-input" name="lag_days" type="number" min="-365" max="365" step="1" value="0"><small class="muted">Use a minus number to overlap, like -2.</small></div>` +
    `<div class="field"><label for="sc-kind">How firm</label><select id="sc-kind" class="form-input" name="kind">${scOptions(SC_LINK_KINDS)}</select></div>${scActions(state.sc.plan.can.approve.includes('work_link') ? 'Approve and link' : 'Send for approval')}</form>`);
}

async function scBaseline() {
  const label = await askText('Name this baseline. It keeps today’s plan, so later changes show against it.', 'Approved plan', 'Freeze');
  if (!label?.trim()) return;
  try { if (await scPropose('work_baseline', {project_id: state.sc.plan.project.id, label: label.trim().slice(0, 80)}, 'Baseline frozen.')) { state.sc.baseline = 0; await scRefresh(); } }
  catch (err) { notify(err.message, true); }
}

/* ---------- bringing in a task list ---------- */
function scImportDialog() {
  scDialog('Bring in tasks', `<div class="sc-form"><p>Choose an Excel (.xlsx) or CSV file, or an XML file saved by Microsoft Project. Lists saved from Zoho Projects and Jira as CSV also work.</p>` +
    `<div class="field"><label for="scFile">File</label><input class="form-input" type="file" id="scFile" accept=".xlsx,.csv,.xml,.mpp"></div><p class="muted">The first row needs a column called Task, Title or Name. Useful others: Start date, Due date, Owner, Stage, Estimated hours, % complete, Predecessors.</p><div id="scRows" aria-live="polite"></div></div>`);
}

async function scReadFile(input) {
  const file = input.files[0], box = document.getElementById('scRows'), d = state.sc.dialog;
  if (!file || !box || !d) return;
  if (file.size > 5 * 1024 * 1024) { box.innerHTML = '<p class="sc-warn" role="alert">This file is larger than 5 MB. Remove the columns you do not need and try again.</p>'; return; }
  box.innerHTML = '<p class="muted">Reading the file…</p>';
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let raw = '';
    for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
    if (!raw) throw new Error('This file is empty.');
    const r = await api(`/api/work/projects/${Number(state.sc.plan.project.id)}/import/preview`, {method: 'POST', body: JSON.stringify({filename: file.name.slice(-200), file_b64: btoa(raw)})});
    if (state.sc.dialog !== d) return;
    Object.assign(d, {rows: r.rows, source: file.name.slice(-200), canApprove: r.can_approve, key: formRequestKey()});
    const notes = r.rows.filter(x => x.notes.length).length;
    box.innerHTML = `<form id="scImportForm"><p><strong>${scPlural(r.rows.length, 'task')} found.</strong> ${notes ? `${notes} need${notes === 1 ? 's' : ''} a look.` : ''} Untick any you do not want.${r.month_first ? ' Dates in this file are read month first.' : ''}</p><div class="sc-found">${r.rows.map(x =>
      `<label class="sc-found-row"><input type="checkbox" name="row" value="${Number(x.row)}"${x.exists ? '' : ' checked'}><span><strong>${esc(x.title)}</strong><span class="muted">${esc([x.stage, scDates(x.start, x.due), x.assignee || 'Nobody assigned', x.minutes ? scHours(x.minutes) : '', x.after.length ? `follows ${scPlural(x.after.length, 'task')}` : ''].filter(Boolean).join(' · '))}</span>` +
      `${x.notes.map(n => `<span class="sc-note">${esc(n)}</span>`).join('')}</span></label>`).join('')}</div>${scActions('')}</form>`;
    scCountRows();
  } catch (err) { if (state.sc.dialog === d) box.innerHTML = `<p class="sc-warn" role="alert">${esc(err.message)}</p>`; }
}

function scCountRows() {
  const go = document.getElementById('scGo'), n = document.querySelectorAll('#scImportForm input[name=row]:checked').length;
  if (go) { go.disabled = !n; go.textContent = state.sc.dialog?.canApprove ? `Approve and add ${scPlural(n, 'task')}` : `Send ${scPlural(n, 'task')} for approval`; }
}

function scChosenRows(rows, chosen) {     // a task left out takes its links with it
  return rows.filter(r => chosen.has(r.row)).map(({notes, exists, ...r}) => ({...r, parent: chosen.has(r.parent) ? r.parent : null, after: r.after.filter(a => chosen.has(a.row))}));
}

/* ---------- events ---------- */
document.addEventListener('click', async e => {
  const zoom = e.target.closest?.('[data-sc-zoom]');
  if (zoom) { state.sc.zoom = zoom.dataset.scZoom; render(); document.querySelector(`[data-sc-zoom="${state.sc.zoom}"]`)?.focus(); return; }
  const b = e.target.closest?.('[data-sc]');
  if (!b) return;
  const act = b.dataset.sc, plan = state.sc.plan;
  if (act === 'close') scCloseDialog();
  else if (act === 'retry') { state.sc.source = null; state.sc.error = ''; render(); }
  else if (act === 'task') scTaskDialog(b.dataset.id);
  else if (act === 'open') { scCloseDialog(); openTaskDetailDrawer(Number(b.dataset.id)); }
  else if (act === 'link') scLinkDialog();
  else if (act === 'import') scImportDialog();
  else if (act === 'baseline') scBaseline();
  else if (act === 'fix') {
    const t = plan.tasks.find(x => x.id === Number(b.dataset.id));
    scTaskDialog(t.id);
    state.sc.dialog.fix = true;
    scPreview();
  } else if (act === 'unlink' || act === 'client') {
    b.disabled = true;
    try {
      const saved = act === 'unlink' ? await scPropose('work_unlink', {link_id: Number(b.dataset.id)}, 'Link removed.')
        : await scPropose('work_client_schedule', {project_id: plan.project.id, shown: !plan.client_schedule}, plan.client_schedule ? 'The client no longer sees the schedule.' : 'The client can now see the schedule.');
      if (saved) { scCloseDialog(); await scRefresh(); }
    } catch (err) { notify(err.message, true); } finally { b.disabled = false; }
  }
});

document.addEventListener('input', e => {
  if (e.target.closest?.('#scMoveForm') && ['start', 'due', 'keep'].includes(e.target.name)) { clearTimeout(scTimer); document.getElementById('scGo').disabled = true; scTimer = setTimeout(scPreview, 250); }
  if (e.target.closest?.('#scImportForm')) scCountRows();
});
document.addEventListener('change', e => {
  if (e.target.id === 'scFile') scReadFile(e.target);
  if (e.target.matches?.('[data-sc-baseline]')) { state.sc.baseline = Number(e.target.value); state.sc.source = null; render(); }
});
document.addEventListener('toggle', e => {
  if (!e.target.matches?.('[data-sc-perf]') || e.target.open === state.sc.perfOpen) return;
  state.sc.perfOpen = e.target.open;
  if (e.target.open && !state.sc.perf) { state.sc.source = null; scLoad(state.pp.data); }
}, true);
document.addEventListener('submit', async e => {
  const id = e.target.id, d = state.sc.dialog;
  if (!['scMoveForm', 'scLinkForm', 'scImportForm'].includes(id)) return;
  e.preventDefault();
  const go = document.getElementById('scGo'), pid = state.sc.plan.project.id;
  if (!go || go.disabled || !d) return;
  const f = new FormData(e.target);
  let kind, data, words;
  if (id === 'scMoveForm') {
    if (!d.result) return;
    [kind, data, words] = ['work_reschedule', {project_id: pid, moves: d.result.moves, keep_gaps: d.keep, reason: String(f.get('reason') || '').trim()}, `${scPlural(scMoved(d.result).length, 'task')} moved.`];
  } else if (id === 'scLinkForm') {
    if (!f.get('pred') || !f.get('succ')) { notify('Choose both tasks.', true); return; }
    [kind, data, words] = ['work_link', {predecessor_id: Number(f.get('pred')), successor_id: Number(f.get('succ')), kind: String(f.get('kind')), link_type: String(f.get('link_type')), lag_days: Number(f.get('lag_days') || 0)}, 'Tasks linked.'];
  } else {
    const rows = scChosenRows(d.rows, new Set(f.getAll('row').map(Number)));
    [kind, data, words] = ['work_import', {project_id: pid, source: d.source, rows}, `${scPlural(rows.length, 'task')} added.`];
  }
  go.disabled = true;
  try { if (await scPropose(kind, data, words)) { scCloseDialog(); await scRefresh(); } }
  catch (err) { notify(err.message, true); go.disabled = false; d.key = formRequestKey(); }
});

// Dragging a bar with a mouse or pen moves the task by whole days; the same dialog then shows what else moves. On a phone the
// row's button does the same with two date boxes, so a finger can always scroll the timeline.
document.addEventListener('pointerdown', e => {
  const bar = e.target.closest?.('[data-sc-bar]');
  if (!bar || e.button) return;
  const id = Number(bar.dataset.scBar), px = Number(bar.closest('svg').dataset.px), x0 = e.clientX, movable = bar.classList.contains('sc-movable') && e.pointerType !== 'touch';
  let days = 0, far = false;
  const move = ev => { far = far || Math.abs(ev.clientX - x0) > 4; if (movable && far) { days = Math.round((ev.clientX - x0) / px); bar.setAttribute('transform', `translate(${days * px} 0)`); } };
  const stop = ev => {
    ['pointermove', 'pointerup', 'pointercancel'].forEach(n => document.removeEventListener(n, n === 'pointermove' ? move : stop));
    bar.removeAttribute('transform');
    if (ev.type !== 'pointerup') return;
    const t = state.sc.plan?.tasks.find(x => x.id === id);
    if (t && days) scTaskDialog(id, {start: t.start ? scIso(scDay(t.start) + days) : '', due: t.due ? scIso(scDay(t.due) + days) : ''});
    else if (t && !far) scTaskDialog(id);
  };
  if (movable) e.preventDefault();
  document.addEventListener('pointermove', move);
  document.addEventListener('pointerup', stop);
  document.addEventListener('pointercancel', stop);
});

/* ---------- who is busy, week by week, over every project ---------- */
async function wlLoad() {
  const wl = state.wl, session = state.session;
  if (wl.loading) return;
  wl.loading = true;
  try { const data = await api(`/api/work/workload?weeks=${Number(wl.weeks)}`); if (session === state.session) Object.assign(wl, {data, error: '', session}); }
  catch (err) { if (session === state.session) Object.assign(wl, {data: null, error: err.message || 'Could not load the workload.', session}); }
  finally { wl.loading = false; }
  if (state.view === 'workmgmt') render();
}

function wlView() {
  const wl = state.wl;
  if (wl.session !== state.session) Object.assign(wl, {data: null, error: '', open: null, session: state.session});
  if (!wl.data && !wl.error) wlLoad();
  if (wl.error) return `<section class="panel panel-body"><p>${esc(wl.error)}</p><button type="button" class="btn btn-secondary" data-wl="retry">Try again</button></section>`;
  if (!wl.data) return `<section class="panel panel-body">${uiSkeleton(4, 'Adding up everyone’s hours…')}</section>`;
  const r = wl.data;
  if (!r.people.length) return empty('▤', 'Nobody to show yet', 'People who work on projects appear here.');
  const cell = (person, w, i) => {
    const pct = w.capacity ? Math.round(100 * w.planned / w.capacity) : w.planned ? 999 : 0, open = wl.open?.person === person.id && wl.open.week === i;
    const tone = ['over', 'away_work'].includes(w.load) ? 'wl-over' : ['full', 'unknown'].includes(w.load) ? 'wl-full' : 'wl-ok', words = w.words;
    return `<td><button type="button" class="wl-cell ${tone}" data-wl="cell" data-person="${Number(person.id)}" data-week="${i}" aria-expanded="${open}" aria-label="${esc(`${person.name}, week of ${dayText(w.week)}: ${scHours(w.planned)} planned of ${scHours(w.capacity)}. ${words}`)}">` +
      `<svg viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><rect class="sc-share-bg" width="100" height="6"/><rect class="wl-fill" width="${Math.min(100, pct)}" height="6"/></svg><span>${scHours(w.planned)}</span><small>${words}</small></button></td>`;
  };
  const extra = person => [['late', 'late'], ['undated', 'without a date'], ['unestimated', 'without hours']].filter(([k]) => person[k].length).map(([k, label]) =>
    `<button type="button" class="cx-link${k === 'late' ? ' sc-bad' : ''}" data-wl="cell" data-person="${Number(person.id)}" data-week="${k}">${person[k].length} ${label}</button>`).join(' ');
  const rows = r.people.map(person => `<tr><th scope="row"><strong>${esc(person.name)}</strong><div class="muted">${scPlural(person.open_tasks, 'open task')}</div><div class="wl-extra">${extra(person)}</div></th>${person.weeks.map((w, i) => cell(person, w, i)).join('')}</tr>` +
    (wl.open?.person === person.id ? `<tr class="wl-open"><td colspan="${r.weeks.length + 1}">${wlTasks(r, person)}</td></tr>` : '')).join('');
  return `<section class="panel section-gap wl-panel"><div class="panel-head"><div><div class="panel-title">Weekly workload</div><div class="panel-sub">Estimated hours of open tasks, spread over their working days, against the hours each person can work. Leave and holidays are taken off.</div></div>` +
    `<label class="sc-pick"><span>Show</span><select class="form-input" data-wl-weeks>${scOptions([[1, 'This week'], [4, '4 weeks'], [6, '6 weeks'], [12, '12 weeks']], wl.weeks)}</select></label></div>` +
    `<div class="panel-body"><div class="w-table-wrap wl-wrap"><table class="w-table wl-table"><thead><tr><th>Person</th>${r.weeks.map(w => `<th>${esc(dayText(w).replace(/ \d{4}$/, ''))}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div></div></section>` +
    (r.unassigned_count ? `<details class="panel sc-more"><summary>${scPlural(r.unassigned_count, 'task')} with nobody assigned</summary><div class="panel-body sc-list">${r.unassigned.map(t => wlTask(r, t)).join('')}</div></details>` : '');
}

function wlTask(r, t, minutes) {
  return `<div class="wl-task"><div><strong>${esc(t.title)}</strong><span class="muted">${esc([t.project, scDates(t.start, t.due), minutes ? scHours(minutes) + ' this week' : t.minutes ? scHours(t.minutes) : 'no hours'].join(' · '))}</span></div>` +
    `<label><span class="sr-only">Give “${esc(t.title)}” to</span><select class="form-input" data-wl-give="${Number(t.id)}"><option value="">Give to…</option>${r.people.map(p => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join('')}</select></label></div>`;
}

function wlTasks(r, person) {
  const w = state.wl.open.week, list = typeof w === 'number' ? person.weeks[w].tasks.map(x => [r.tasks[x.id], x.minutes]) : person[w].map(i => [r.tasks[i], 0]);
  return list.length ? `<div class="sc-list">${list.map(([t, m]) => wlTask(r, t, m)).join('')}</div>` : '<p class="muted">No tasks with hours in this week.</p>';
}

document.addEventListener('click', e => {
  const b = e.target.closest?.('[data-wl]');
  if (!b) return;
  if (b.dataset.wl === 'retry') { state.wl.error = ''; wlLoad(); render(); return; }
  const week = /^\d+$/.test(b.dataset.week) ? Number(b.dataset.week) : b.dataset.week, person = Number(b.dataset.person), was = state.wl.open;
  state.wl.open = was && was.person === person && was.week === week ? null : {person, week};
  render();
  document.querySelector(`[data-wl="cell"][data-person="${person}"][data-week="${week}"]`)?.focus();
});
document.addEventListener('change', async e => {
  if (e.target.matches?.('[data-wl-weeks]')) { state.wl.weeks = Number(e.target.value); state.wl.open = null; wlLoad(); return; }
  if (!e.target.matches?.('[data-wl-give]') || !e.target.value) return;
  const select = e.target, name = select.value;
  select.disabled = true;
  try {
    const r = await api(`/api/tasks/${Number(select.dataset.wlGive)}`, {method: 'PATCH', body: JSON.stringify({assignee: name, direct_save: true})});
    notify(r.direct_saved ? `Given to ${name}.` : `Change request #${r.ticket_id} sent. Nothing changes until it is approved.`);
    await wlLoad();
  } catch (err) { notify(err.message, true); select.disabled = false; select.value = ''; }
});
