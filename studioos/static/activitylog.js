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

function acView() {
  const f = acState(), q = new URLSearchParams(Object.entries(f).filter(([, v]) => v !== '').map(([k, v]) => [k, String(v)])).toString();
  const people = gkGet('ac:people', () => api('/api/activity/people')), list = gkGet('ac:' + q, () => api('/api/activity?' + q));
  const pills = AC_KINDS.map(([k, label]) => `<button type="button" class="sense-filter-pill${f.kind === k ? ' active' : ''}" data-gk-click="acKind" data-id="${k}" aria-pressed="${f.kind === k}">${label}</button>`).join('');
  const filters = `<div class="activity-filters"><div class="sense-filter-bar" role="group" aria-label="Show">${pills}</div><div class="g-form">` +
    gkInput('Find words', 'q', 'data-gk-change="acSet" maxlength="80" autocomplete="off"', 'search', f.q) +
    gkSelect('Person', 'actor', [['', 'Anyone'], ...(Array.isArray(people) ? people : []).map(p => [p, p])], f.actor, 'data-gk-change="acSet"') +
    gkInput('From', 'day_from', 'data-gk-change="acSet"', 'date', f.day_from) + gkInput('To', 'day_to', 'data-gk-change="acSet"', 'date', f.day_to) + '</div></div>';
  const filtered = ['actor', 'q', 'day_from', 'day_to'].some(k => f[k]);
  const body = !Array.isArray(list) ? gkWait(list) : list.length
    ? activityList(list.length, false, acFold(list)) + (list.length >= f.limit && f.limit < 500 ? `<div class="row-actions section-gap">${gkButton('acMore', 'Show older')}</div>` : '')
    : `<div class="ml-none"><p>${filtered || f.kind !== 'all' ? 'Nothing matches these filters.' : 'Saved actions will be recorded here.'}</p>${filtered ? gkButton('acClear', 'Clear filters') : ''}</div>`;
  return head('Activity log', 'Who saved each change, and when.') + `<section class="panel"><div class="panel-body">${filters}${body}</div></section>`;
}

gkScreen('activity', {
  title: 'Activity log', view: acView,
  click: {acKind: el => { Object.assign(acState(), {kind: el.dataset.id, limit: 80}); }, acMore: () => { acState().limit = Math.min(500, acState().limit + 120); },
    acClear: () => { Object.assign(acState(), {...AC_START, kind: acState().kind}); }},
  change: {acSet: el => { Object.assign(acState(), {[el.name]: el.value.trim(), limit: 80}); }},
});
