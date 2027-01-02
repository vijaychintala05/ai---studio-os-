'use strict';
/* The project page's written update, what is waiting on the client, and the pin. Data: project_updates.py. No inline styles. */

Object.assign(state, {pu: {of: null, updates: null, waiting: null}});

function puLoad(projectId) {
  const of = state.pp.data;
  state.pu = {of, updates: null, waiting: null};
  Promise.all([api(`/api/projects/${Number(projectId)}/updates`), api(`/api/projects/${Number(projectId)}/waiting`)])
    .then(([updates, waiting]) => { if (state.pu.of === of) { Object.assign(state.pu, {updates, waiting}); if (state.view === 'project') render(); } })
    .catch(err => notify(err.message, true));
}

function puWaiting(waiting) {
  const approvals = waiting.approvals || [], payments = waiting.payments || [];
  if (!approvals.length && !payments.length) return '<p class="muted">Nothing is waiting on the client.</p>';
  const row = (what, when) => `<li><strong>${what}</strong> <span class="muted">${when}</span></li>`;
  return '<ul class="pp-snags">' +
    approvals.map(a => row(`Approval: ${esc(a.title)}`, `asked ${esc(dayText(a.since))}`)).join('') +
    payments.map(p => row(`Payment: ${esc(p.number)}, ${esc(ppRs(p.owed_paise))}`, `due ${esc(dayText(p.due))}`)).join('') + '</ul>';
}

function puPanels(projectId, panel) {
  if (state.pu.of !== state.pp.data) puLoad(projectId);
  const {updates, waiting} = state.pu;
  if (!updates) return panel('Weekly update', '<p class="muted">Loading…</p>');
  const list = updates.updates.slice(0, 3).map(u => `<li><div>${pill(u.health_words, PU_TONES[u.health] || 'gray')} <span class="muted">${esc(u.by)}, ${esc(time(u.at))}</span></div>` +
    `<p>${esc(u.done)}</p>${u.next_step ? `<p class="muted">Next: ${esc(u.next_step)}</p>` : ''}</li>`).join('');
  const box = (name, label, required) => `<div class="field"><label for="pu-${name}">${label}</label><textarea class="form-input" id="pu-${name}" name="${name}" rows="3" maxlength="3000"${required ? ' required' : ''}></textarea></div>`;
  const form = !updates.can_post ? '' : `<details><summary class="btn btn-secondary btn-sm">Write this week's update</summary><form id="puForm" class="pp-stack" data-project="${Number(projectId)}">` +
    `<div class="field"><label for="pu-health">How is it going?</label><select class="form-input" id="pu-health" name="health"><option value="on_track">On track</option><option value="at_risk">At risk</option><option value="off_track">Off track</option></select></div>` +
    box('done', 'What happened', true) + box('next_step', 'What is next', false) +
    `<div><button type="submit" class="btn btn-primary">Post update</button></div></form></details>`;
  const pin = `<button type="button" class="btn btn-secondary btn-sm" data-pu="pin" data-project="${Number(projectId)}" aria-pressed="${updates.pinned}">${updates.pinned ? 'Unpin project' : 'Pin project'}</button>`;
  const asked = waiting.approvals || waiting.payments;   // a role that deals with neither is sent neither
  const body = !updates.can_read ? '' : (list ? `<ul class="pp-snags">${list}</ul>` : '<p class="muted">No update written yet.</p>') + form;
  return panel('Your list', `<p class="muted">${updates.pinned ? 'Pinned: this project is listed first for you.' : 'Pin it to list this project first for you.'}</p>`, pin) +
    (updates.can_read ? panel('Weekly update', body) : '') +
    (asked ? panel('Waiting on client', puWaiting(waiting), '', true) : '');
}

document.addEventListener('submit', async e => {
  if (e.target.id !== 'puForm') return;
  e.preventDefault();
  const form = e.target, button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await api(`/api/projects/${Number(form.dataset.project)}/updates`, {method: 'POST', body: JSON.stringify(Object.fromEntries(new FormData(form)))});
    state.pl.of = null;                       // the Projects list shows the newest update
    puLoad(form.dataset.project);
    notify('Update posted');
  } catch (err) {
    button.disabled = false;
    notify(err.message, true);
  }
});

document.addEventListener('click', async e => {
  const b = e.target.closest && e.target.closest('[data-pu="pin"]');
  if (!b) return;
  b.disabled = true;
  try {
    const out = await api(`/api/projects/${Number(b.dataset.project)}/pin`, {method: 'PUT', body: JSON.stringify({pinned: b.getAttribute('aria-pressed') !== 'true'})});
    if (state.pu.updates && Number(state.pp?.id) === Number(b.dataset.project)) state.pu.updates.pinned = out.pinned;
    state.pl.of = null;
    notify(out.pinned ? 'Pinned. It is listed first for you.' : 'Unpinned.');
    render();
  } catch (err) {
    b.disabled = false;
    notify(err.message, true);
  }
});
