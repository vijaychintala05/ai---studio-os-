'use strict';
/* Money -> Accounting -> Activity log: who saved what and when, with filters. Reading only; the log itself never changes.
   Sign-ins stay out of the way until asked for. Loaded after gapkit.js. */

const AC_KINDS = [['changes', 'All changes'], ['money', 'Money'], ['sign_in', 'Sign-ins'], ['all', 'Everything']];
const AC_START = {kind: 'changes', actor: '', q: '', day_from: '', day_to: '', limit: 80};
const acState = () => (state.gk.ui.activity ||= {...AC_START});

/* One approval can save many alike lines (18 bank lines, say). They read as one entry with a count. */
function acFold(list) {
  const out = [];
  for (const a of list) {
    const last = out[out.length - 1], words = activitySummary(a);
    if (last && last.words === words && last.actor === a.actor && last.entity_type !== 'task') last.count += 1;
    else out.push({...a, words, count: 1});
  }
  return out.map(a => (a.count > 1 ? {...a, plain: `${a.words} × ${a.count}`} : a));
}

/* The studio's day and time for an entry, so late evening work is not filed under the next day. */
function acWhen(iso) {
  const d = new Date(iso), zone = typeof studioZone === 'function' ? studioZone() : undefined;
  if (Number.isNaN(d.getTime())) return {day: '', time: ''};
  return {day: new Intl.DateTimeFormat('en-CA', {timeZone: zone, year: 'numeric', month: '2-digit', day: '2-digit'}).format(d),
    time: new Intl.DateTimeFormat('en-IN', {timeZone: zone, hour: 'numeric', minute: '2-digit'}).format(d)};
}
function acDayName(day) {
  if (!day) return 'No date';
  const today = localTodayIso(), before = new Date(Date.parse(today + 'T12:00:00Z') - 864e5).toISOString().slice(0, 10);
  return (day === today ? 'Today, ' : day === before ? 'Yesterday, ' : '') + dayText(day);
}
/* A day book: one heading for each day, then the time, what happened and who did it, in line down the page. */
function acDays(list) {
  const days = [];
  for (const a of list) {
    const when = acWhen(a.created_at), last = days[days.length - 1];
    if (last && last.day === when.day) last.rows.push([a, when.time]); else days.push({day: when.day, rows: [[a, when.time]]});
  }
  return days.map(d => `<section class="ac-day"><h2>${esc(acDayName(d.day))}</h2><ol>` + d.rows.map(([a, at]) => {
    const words = a.words.charAt(0).toUpperCase() + a.words.slice(1) + (a.count > 1 ? ` × ${a.count}` : '');
    return `<li class="activity-row ac-row"><time datetime="${esc(a.created_at)}">${esc(at)}</time><div class="ac-what"><span>${esc(words)}</span>${a.words !== a.description ? `<details><summary>Audit details</summary><p>${esc(a.description)}</p></details>` : ''}</div><span class="ac-who">${esc(a.who || a.actor)}</span></li>`;
  }).join('') + '</ol></section>').join('');
}

function acView() {
  const f = acState(), q = new URLSearchParams(Object.entries(f).filter(([, v]) => v !== '').map(([k, v]) => [k, String(v)])).toString();
  const people = gkGet('ac:people', () => api('/api/activity/people')), list = gkGet('ac:' + q, () => api('/api/activity?' + q));
  const pills = AC_KINDS.map(([k, label]) => `<button type="button" class="sense-filter-pill${f.kind === k ? ' active' : ''}" data-gk-click="acKind" data-id="${k}" aria-pressed="${f.kind === k}">${label}</button>`).join('');
  const filters = `<div class="activity-filters"><div class="sense-filter-bar" role="group" aria-label="Show">${pills}</div><div class="ac-find">` +
    gkInput('Find words', 'q', 'data-gk-change="acSet" maxlength="80" autocomplete="off"', 'search', f.q) +
    gkSelect('Person', 'actor', [['', 'Anyone'], ...(Array.isArray(people) ? people : []).map(p => [p.actor, p.name])], f.actor, 'data-gk-change="acSet"') +
    gkInput('From', 'day_from', 'data-gk-change="acSet"', 'date', f.day_from) + gkInput('To', 'day_to', 'data-gk-change="acSet"', 'date', f.day_to) + (['actor', 'q', 'day_from', 'day_to'].some(k => f[k]) ? gkButton('acClear', 'Clear filters') : '') + '</div></div>';
  const filtered = ['actor', 'q', 'day_from', 'day_to'].some(k => f[k]);
  const body = !Array.isArray(list) ? gkWait(list) : list.length
    ? acDays(acFold(list)) + (list.length >= f.limit && f.limit < 500 ? `<div class="row-actions section-gap">${gkButton('acMore', 'Show older')}</div>` : '')
    : `<div class="ml-none"><p>${filtered || f.kind !== 'all' ? 'Nothing matches these filters.' : 'Saved actions will be recorded here.'}</p></div>`;
  return head('Activity log', 'Who saved each change, and when.') + `<section class="panel ac-log">${filters}<div class="ac-body">${body}</div></section>`;
}

gkScreen('activity', {
  title: 'Activity log', view: acView,
  click: {acKind: el => { Object.assign(acState(), {kind: el.dataset.id, limit: 80}); }, acMore: () => { acState().limit = Math.min(500, acState().limit + 120); },
    acClear: () => { Object.assign(acState(), {...AC_START, kind: acState().kind}); }},
  change: {acSet: el => { Object.assign(acState(), {[el.name]: el.value.trim(), limit: 80}); }},
});
