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
  const list = updates.updates.slice(0, 3).map(u => `<li><div>${pill(u.health_words, PU_TONES[u.health] || 'gray')} <span class="muted">${esc(u.by)}, ${esc(time(u.at))}${u.corrected ? ', corrected' : ''}</span></div>` +
    `<p>${esc(u.done)}</p>${u.next_step ? `<p class="muted">Next: ${esc(u.next_step)}</p>` : ''}${u.can_correct ? `<div class="row-actions"><button type="button" class="btn btn-secondary btn-sm" data-pu="correct" data-id="${Number(u.id)}">Correct</button><button type="button" class="btn btn-secondary btn-sm" data-pu="remove" data-id="${Number(u.id)}">Remove</button></div>` : ''}</li>`).join('');
  const fixing = updates.updates.find(u => u.id === state.pu.correct);      // the update being corrected, if any
  const box = (name, label, required) => `<div class="field"><label for="pu-${name}">${label}</label><textarea class="form-input" id="pu-${name}" name="${name}" rows="3" maxlength="3000"${required ? ' required' : ''}>${esc(fixing?.[name] || '')}</textarea></div>`;
  const form = !updates.can_post ? '' : `<details class="section-gap"${fixing ? ' open' : ''}><summary class="btn btn-secondary btn-sm">${fixing ? 'Correct the update' : "Write this week's update"}</summary><form id="puForm" class="pp-stack" data-project="${Number(projectId)}"${fixing ? ` data-replaces="${Number(fixing.id)}"` : ''}>` +
    `<div class="field"><label for="pu-health">How is it going?</label><select class="form-input" id="pu-health" name="health">${Object.entries({on_track: 'On track', at_risk: 'At risk', off_track: 'Off track'}).map(([k, v]) => `<option value="${k}"${fixing?.health === k ? ' selected' : ''}>${v}</option>`).join('')}</select></div>` +
    box('done', 'What happened', true) + box('next_step', 'What is next', false) +
    `<div><button type="submit" class="btn btn-primary">${fixing ? 'Save the correction' : 'Post update'}</button>${fixing ? ' <button type="button" class="btn btn-secondary" data-pu="keep">Cancel</button>' : ''}</div></form></details>`;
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
    await api(`/api/projects/${Number(form.dataset.project)}/updates`, {method: 'POST', body: JSON.stringify({...Object.fromEntries(new FormData(form)), ...(form.dataset.replaces ? {replaces_id: Number(form.dataset.replaces)} : {})})});
    state.pl.of = null;                       // the Projects list shows the newest update
    puLoad(form.dataset.project);
    notify(form.dataset.replaces ? 'Update corrected' : 'Update posted');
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

document.addEventListener('click', async e => {
  const b = e.target.closest?.('[data-pu="correct"],[data-pu="remove"],[data-pu="keep"]');
  if (!b) return;
  if (b.dataset.pu !== 'remove') {
    state.pu.correct = b.dataset.pu === 'correct' ? Number(b.dataset.id) : null;
    render();
    if (state.pu.correct) document.getElementById('pu-done')?.focus();
    return;
  }
  if (!await askConfirm('Remove this weekly update? Nobody will see it on the project any more. The activity log keeps that it was removed.', 'Remove it')) return;
  const project = Number(state.pp.data.project.id);
  b.disabled = true;
  try {
    await api(`/api/projects/${project}/updates`, {method: 'POST', body: JSON.stringify({removes_id: Number(b.dataset.id)})});
    state.pl.of = null;
    puLoad(project);
    notify('Update removed');
  } catch (err) {
    notify(err.message, true);
    if (b.isConnected) b.disabled = false;
  }
});
