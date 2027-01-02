'use strict';
/* StudioOS Projects list: one row per job, the ones that need attention first, with a search box and two filters.
   Health, open work and the stage list come from /api/projects/register; budget figures are the same state.budgets the money screens read.
   Also holds the small pieces the project page shares: the stage line and "how late" wording. No inline styles (strict CSP). */

Object.assign(state, {pl: {data: null, of: null, q: '', stage: '', attention: false, closed: false}});

function plDays(day, today) {
  const a = Date.parse(String(day || '').slice(0, 10)), b = Date.parse(today || '');
  return Number.isFinite(a) && Number.isFinite(b) ? Math.round((a - b) / 86400000) : null;
}

// "6 days late", "Due today", "Due in 3 days"; empty when there is no date.
function plDue(day, today) {
  const n = plDays(day, today);
  if (n === null) return '';
  if (n < 0) return `${-n} day${n === -1 ? '' : 's'} late`;
  if (n === 0) return 'Due today';
  if (n === 1) return 'Due tomorrow';
  return n <= 14 ? `Due in ${n} days` : `Due ${plDate(day)}`;
}

function plDate(day) {
  const d = new Date(String(day || '').slice(0, 10) + 'T00:00:00');
  return Number.isNaN(d.getTime()) ? String(day || '') : d.toLocaleDateString('en-IN', {day: 'numeric', month: 'short', year: 'numeric'}).replace('Sept','Sep');
}

/* The stage line: one segment per project stage, filled up to where the job is. A stage name that is not on the list shows as words only. */
function plStageLine(stage, stages) {
  const at = (stages || []).indexOf(stage);
  const name = `<span class="pl-stage-name">${esc(stage || 'No stage')}</span>`;
  if (at < 0) return `<div class="pl-stage">${name}</div>`;
  const cells = stages.map((s, i) => `<span class="pl-seg${i < at ? ' done' : i === at ? ' here' : ''}" title="${esc(s)}"></span>`).join('');
  return `<div class="pl-stage"><div class="pl-line" role="img" aria-label="Stage ${at + 1} of ${stages.length}: ${esc(stage)}">${cells}</div>${name}</div>`;
}

function plSpend(budget) {
  if (!budget) return '';
  if (budget.budget_undecided) return `<div class="pl-spend"><span class="muted">Budget not decided</span>${budget.known_costs ? `<span class="muted">Spent ${inr(budget.known_costs)}</span>` : ''}</div>`;
  const total = Number(budget.budget) || 0, spent = Number(budget.known_costs) || 0, over = Number(budget.remaining) < 0;
  const bar = total > 0 ? `<progress class="pl-bar${over ? ' over' : ''}" max="${total}" value="${Math.min(spent, total)}" aria-label="Budget used"></progress>` : '';
  return `<div class="pl-spend"><span><strong>${inr(spent)}</strong> of ${inr(total)}</span>${bar}${over ? `<span class="pl-over">Over by ${inr(-budget.remaining)}</span>` : ''}</div>`;
}

// "Site report today", "Site report 4 days ago"; empty when the project has none or the person cannot see site reports.
function plLastReport(day, today) {
  const n = plDays(day, today);
  if (n === null) return '';
  if (n >= 0) return 'Site report today';
  return n === -1 ? 'Site report yesterday' : `Site report ${-n} days ago`;
}

const PU_TONES = {on_track: 'good', at_risk: 'warn', off_track: 'critical'};

// One line under a project's health: what the last written update said, and how old it is.
function puListLine(update, today, said = '') {
  if (!update) return '';
  const days = plDays(update.day, today);
  const age = days === null || days >= 0 ? 'today' : days === -1 ? 'yesterday' : `${-days} days ago`;
  return `<div class="pl-counts">${update.health_words === said ? '' : pill(update.health_words, PU_TONES[update.health] || 'gray')}<span>Update ${esc(age)}</span></div>`;
}

function plNext(info, today) {
  if (!info || info.status === undefined) return '';
  if (!info.next) return `<div class="pl-next"><span class="muted">${info.tasks ? 'All tasks done' : 'No tasks yet'}</span></div>`;
  const when = plDue(info.next.due, today), late = (plDays(info.next.due, today) ?? 0) < 0;
  return `<div class="pl-next"><span class="pl-next-title">${esc(info.next.title)}</span>` +
    `<span class="pl-next-meta">${when ? `<span class="${late ? 'pl-late' : ''}">${esc(when)}</span>` : ''}<span>${esc(info.next.assignee || 'Unassigned')}</span></span></div>`;
}

function plRow(p, info, budget, data) {
  const over = Boolean(budget && !budget.budget_undecided && Number(budget.remaining) < 0);
  const closed = Boolean(info?.closed);
  const status = closed ? ['Closed', 'gray'] : info && (info.tasks || info.status !== 'on_track') ? PL_STATUS[info.status] || null : null;
  // A finished or cancelled job no longer needs attention, even with old tasks or spend left on it.
  const attention = !closed && Boolean((status && status[2] < 2) || over);
  const counts = info && info.tasks !== undefined && (info.tasks || info.snags)
    ? [`${info.open} open`, info.overdue ? `<span class="pl-late">${info.overdue} late</span>` : '', info.snags ? `${info.snags} snag${info.snags === 1 ? '' : 's'}` : ''].filter(Boolean) : [];
  const report = plLastReport(info?.last_report, data?.today);
  if (report && !closed) counts.push(report);
  const code = p.project_code || budget?.project_code || '';
  const who = [p.client || 'No client', p.location, code].filter(Boolean);
  return `<li class="project-card pl-row" data-pl-stage="${esc(p.stage || '')}" data-pl-attention="${attention ? 1 : 0}" data-pl-closed="${closed ? 1 : 0}" data-pl-text="${esc([p.name, p.client, p.location, code, p.stage].filter(Boolean).join(' ').toLowerCase())}" data-pl-manager="${esc(String(p.manager || '').toLowerCase())}">` +
    `<div class="pl-id"><button type="button" class="project-name" data-project-open="${Number(p.id)}">${esc(p.name)}</button>${info?.pinned ? pill('Pinned', 'gray') : ''}` +
    `<div class="pl-who">${who.map(x => `<span>${esc(x)}</span>`).join('')}</div>${customLines(p.custom)}</div>` +
    plStageLine(p.stage, data?.stages) +
    `<div class="pl-health">${status ? pill(status[0], status[1]) : ''}<div class="pl-counts">${counts.map(c => `<span>${c}</span>`).join('')}</div>${puListLine(info?.update, data?.today, status?.[0])}</div>` +
    (plNext(info, data?.today) || '<div class="pl-next"></div>') +
    (plSpend(budget) || '<div class="pl-spend"></div>') +
    `<div class="pl-act"><button type="button" class="btn btn-secondary btn-sm" data-pu="pin" data-project="${Number(p.id)}" aria-pressed="${Boolean(info?.pinned)}" aria-label="${info?.pinned ? 'Unpin' : 'Pin'} ${esc(p.name)}">${info?.pinned ? 'Unpin' : 'Pin'}</button>${peopleButton(p)}</div></li>`;
}

function plLoad() {
  const of = state.projects;
  state.pl.of = of;
  api('/api/projects/register').then(data => { if (state.pl.of === of) { state.pl.data = data; if (state.view === 'projects') render(); } })
    .catch(err => notify(err.message, true));
}

function projects() {
  const title = head('Projects', 'The jobs that need you are listed first.', 'New project', 'project');
  const list = state.projects.length ? state.projects : state.budgets;
  if (!list.length) return title + empty('▤', 'No projects yet', isApprover() ? 'Create your first project to begin.' : 'Ask your manager to check your project access.');
  if (state.pl.of !== state.projects) plLoad();                    // refreshed data means the list asks again
  const data = state.pl.data;
  const info = new Map((data?.projects || []).map(r => [r.id, r]));
  const money = new Map((state.budgets || []).map(b => [b.id, b]));
  const rank = p => { const i = info.get(p.id); return i?.closed ? 3 : i && (i.tasks || i.status !== 'on_track') ? PL_STATUS[i.status]?.[2] ?? 2 : 2; };
  const sorted = [...list].sort((a, b) => Boolean(info.get(b.id)?.pinned) - Boolean(info.get(a.id)?.pinned) || rank(a) - rank(b) || (info.get(b.id)?.overdue || 0) - (info.get(a.id)?.overdue || 0) || String(a.name).localeCompare(String(b.name)));
  const rows = sorted.map(p => plRow(p, info.get(p.id), money.get(p.id), data)).join('');
  const stages = [...new Set([...(data?.stages || []), ...list.map(p => p.stage)])].filter(s => s && list.some(p => p.stage === s));
  const bar = `<div class="sbar">` +
    `<label class="sb-search">${icon('search', 14)}<input type="search" id="plSearch" placeholder="Name, client, place or code" aria-label="Find a project by its name, client, place or code" value="${esc(state.pl.q)}"></label>` +
    `<select class="sb-select" id="plStage" aria-label="Stage"><option value="">All stages</option>${stages.map(s => `<option value="${esc(s)}"${state.pl.stage === s ? ' selected' : ''}>${esc(s)}</option>`).join('')}</select>` +
    `<button type="button" class="sb-toggle" data-pl="attention" aria-pressed="${state.pl.attention}">Needs attention <span id="plAttentionCount"></span></button>` +
    `<button type="button" class="sb-toggle" data-pl="closed" aria-pressed="${state.pl.closed}" hidden>Show closed <span id="plClosedCount"></span></button>` +
    `<span class="sb-note" id="plCount" aria-live="polite"></span></div>`;
  return title + bar + `<ul class="pl-list">${rows}</ul><div class="pl-none" id="plNone" hidden>${empty('▤', 'No project matches', 'Clear the search or the filters to see them all.')}</div>`;
}

// The name, client, place, code and stage are searched together. A manager is found only by typing their name, so "Site 09" never
// brings Site 08 because somebody called "User 09" runs it.
function plFinds(row, typed, words) {
  // A number has to start there: 09 is not the 009 of another project's code.
  const has = w => /^\d+$/.test(w) ? new RegExp(`(^|[^0-9a-z])${w}`).test(row.plText) : row.plText.includes(w);
  return words.every(has) || (words.length > 0 && row.plManager.startsWith(typed.trim().toLowerCase()));
}

// Filtering hides rows in place, so the search box keeps the cursor while you type. Closed projects stay out of the
// way unless asked for with the button or found by a search.
function plApply() {
  const rows = [...document.querySelectorAll('.pl-row')];
  if (!rows.length) return;
  const words = state.pl.q.toLowerCase().split(/\s+/).filter(Boolean);
  const current = rows.filter(r => r.dataset.plClosed !== '1').length;
  let shown = 0;
  rows.forEach(r => {
    const ok = (r.dataset.plClosed !== '1' || state.pl.closed || words.length > 0 || state.pl.stage !== '') && plFinds(r.dataset, state.pl.q, words) &&
      (!state.pl.stage || r.dataset.plStage === state.pl.stage) && (!state.pl.attention || r.dataset.plAttention === '1');
    r.hidden = !ok;
    if (ok) shown++;
  });
  const count = document.getElementById('plCount'), waiting = document.getElementById('plAttentionCount'), none = document.getElementById('plNone');
  const total = state.pl.closed || words.length || state.pl.stage ? rows.length : current;
  if (count) count.textContent = shown === total ? `${total} project${total === 1 ? '' : 's'}` : `${shown} of ${total}`;
  if (waiting) waiting.textContent = String(rows.filter(r => r.dataset.plAttention === '1').length);
  const closedButton = document.querySelector('[data-pl="closed"]'), closedCount = document.getElementById('plClosedCount');
  if (closedButton) closedButton.hidden = current === rows.length;
  if (closedCount) closedCount.textContent = String(rows.length - current);
  if (none) none.hidden = shown > 0;
}

onAfterRender(plApply);
document.addEventListener('input', e => { if (e.target.id === 'plSearch') { state.pl.q = e.target.value; plApply(); } });
document.addEventListener('change', e => { if (e.target.id === 'plStage') { state.pl.stage = e.target.value; plApply(); } });
document.addEventListener('click', e => {
  const b = e.target.closest('[data-pl="attention"], [data-pl="closed"]');
  if (!b) return;
  const key = b.dataset.pl;
  state.pl[key] = !state.pl[key];
  b.setAttribute('aria-pressed', String(state.pl[key]));
  plApply();
});
