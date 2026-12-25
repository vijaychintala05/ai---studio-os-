'use strict';
/* StudioOS v0.13.0 "Change a type" (Admin): say the change in words ("rename field severity to
   priority in work issue"), see everything it touches and anything that blocks it, then propose it
   as a ticket. Every applied change can be undone by another ticket. Business pack upgrades too.
   Loaded after app.js and graph.js. */

Object.assign(state, {rs: {draft: null, history: null, packs: null, upgrade: null, text: ''}});

const rsApi = (path, body) => api(path, body ? {method: 'POST', body: JSON.stringify(body)} : undefined);
const RS_OPS = {rename_field: 'Rename a field', retype_field: 'Change a field\'s kind', remove_field: 'Hide a field',
  rename_type: 'Rename a kind of record', merge_types: 'Merge two kinds of record', split_type: 'Split a kind of record', undo: 'Undo'};

async function rsLoad() {
  const [h, c, t] = await Promise.all([rsApi('/api/restructure/changes'), rsApi('/api/graph/catalog'), rsApi('/api/universal/types')]);
  state.rs.types = t.filter(x => x.status === 'active');
  state.rs.history = h.changes;
  state.rs.packs = (c.packs || []).filter(p => p.installed_version && p.installed_version < p.version);
}

const RS_LABELS = {
  op: 'Action', type_key: 'Record type', field: 'Field', from: 'Current name', to: 'New name',
  new_name: 'New name', new_title: 'New title', new_type: 'New field kind', target_type: 'Into record type',
  source_types: 'From record types', fields: 'Fields', keep_fields: 'Fields kept', move_fields: 'Fields moved',
};

function rsHumanChange(ch) {
  if (!ch || typeof ch !== 'object') return '';
  const items = Object.entries(ch).filter(([, v]) => v !== null && v !== undefined && v !== '').map(([k, v]) => {
    const label = RS_LABELS[k] || k.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
    let val = v;
    if (k === 'op') val = RS_OPS[v] || String(v).replace(/_/g, ' ');
    else if (Array.isArray(v)) val = v.join(', ');
    else if (typeof v === 'object') val = Object.entries(v).map(([a, b]) => `${a}: ${b}`).join(', ');
    return `<dt>${esc(label)}</dt><dd>${esc(String(val))}</dd>`;
  });
  return items.length ? `<dl class="change-values">${items.join('')}</dl>` : '';
}

/* Pick what to change from lists. Splitting and merging are rare, so those are still said in words. */
const RS_PICK = {rename_field: 'Rename a box', retype_field: 'Change what a box holds', remove_field: 'Hide a box', rename_type: 'Rename the record type'};
const RS_KINDS = [['text', 'Short text'], ['long_text', 'Long text'], ['integer', 'Whole number'], ['decimal', 'Number with decimals'], ['money', 'Amount in rupees'],
  ['date', 'Date'], ['datetime', 'Date and time'], ['boolean', 'Yes or no']];
function rsPickForm() {
  const p = state.rs.pick ||= {op: 'rename_field'}, types = state.rs.types || [];
  if (!types.length) return '<p class="muted">There are no record types to change yet.</p>';
  const type = types.find(t => t.key === p.type) || types[0], fields = type.fields || [];
  const select = (name, label, rows, value) => `<label class="g-field"><span>${esc(label)}</span><select class="form-input" name="${name}">${rows.map(([k, l]) => `<option value="${esc(k)}"${k === value ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select></label>`;
  return `<form id="rsPick" class="g-form">` + select('type', 'Record type', types.map(t => [t.key, t.title]), type.key) + select('op', 'What to do', Object.entries(RS_PICK), p.op) +
    (p.op === 'rename_type' ? '' : select('field', 'Which box', fields.map(f => [f.name, f.meaning || f.name.replaceAll('_', ' ')]), p.field)) +
    (p.op === 'rename_field' || p.op === 'rename_type' ? `<label class="g-field"><span>New name</span><input class="form-input" name="name" required minlength="2" maxlength="60" value="${esc(p.name || '')}"></label>` : '') +
    (p.op === 'retype_field' ? select('kind', 'It will hold', RS_KINDS, p.kind) : '') +
    '<div class="g-field"><button type="submit" class="btn btn-primary">See what changes</button></div></form>';
}
function rsPicked(p) {
  const change = {op: p.op, type_key: p.type};
  if (p.op === 'rename_type') change.new_title = p.name.trim();
  else change.field = p.field;
  if (p.op === 'rename_field') change.new_name = p.name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  if (p.op === 'retype_field') change.new_type = p.kind;
  return change;
}
document.addEventListener('change', e => {
  if (e.target.form?.id !== 'rsPick') return;
  state.rs.pick = Object.fromEntries(new FormData(e.target.form));
  if (['type', 'op'].includes(e.target.name)) { const name = e.target.name; render(); document.querySelector(`#rsPick [name="${name}"]`)?.focus(); }
});
document.addEventListener('submit', async e => {
  if (e.target.id !== 'rsPick') return;
  e.preventDefault();
  const p = state.rs.pick = Object.fromEntries(new FormData(e.target)), type = state.rs.types.find(t => t.key === p.type);
  state.rs.text = `${RS_PICK[p.op]} in ${type?.title || p.type}`;
  try { state.rs.draft = await rsApi('/api/restructure/preview', {change: rsPicked(p)}); } catch (err) { state.rs.draft = null; notify(err.message, true); }
  render();
  document.querySelector('.rs-draft')?.scrollIntoView({block: 'nearest'});
});

function rsDraftPanel() {
  const d = state.rs.draft;
  if (!d) return '';
  const imp = d.impact || {};
  const rows = Object.entries(imp).filter(([k, v]) => (Array.isArray(v) ? v.length : v)).map(([k, v]) =>
    `<li><strong>${esc(Array.isArray(v) ? new Set(v).size : v)}</strong> ${esc(k.replace(/_/g, ' '))}${Array.isArray(v) ? ': ' + esc([...new Set(v)].slice(0, 6).join(', ')) : ''}</li>`).join('');
  return `<section class="panel rs-draft"><div class="panel-head"><div><div class="panel-title">${esc(RS_OPS[d.change.op] || d.change.op)}</div>
    <div class="panel-sub" id="rsSummary">${esc(d.summary)}</div></div></div><div class="v-pad">
    ${rsHumanChange(d.change)}
    <details class="tech-details mb-14"><summary>Technical details</summary><pre class="rs-change">${esc(JSON.stringify(d.change, null, 2))}</pre></details>
    ${rows ? `<ul class="rs-impact">${rows}</ul>` : ''}
    ${d.blockers.length ? `<div class="notice fail"><div><strong>Cannot be approved yet</strong><ul class="rs-blockers">${d.blockers.map(b => `<li>${esc(b)}</li>`).join('')}</ul></div></div>` : ''}
    ${d.unconvertible_total ? `<details class="rs-bad"><summary>${Number(d.unconvertible_total)} record(s) that cannot be converted</summary><ul>${d.unconvertible.map(u => `<li>Record #${Number(u.record_id)}: “${esc(u.value)}”</li>`).join('')}</ul></details>` : ''}
    <p class="muted">A backup is taken just before the change is applied. It can be undone later with another change request.</p>
    <button class="btn btn-primary btn-sm" data-rs="propose" ${d.blockers.length ? 'disabled' : ''}>Propose this change</button></div></section>`;
}

function rsView() {
  if (!isAdmin()) return head('Edit a record type', 'Only the Admin can change kinds of record.');
  if (!state.rs.history) {
    if (loadFailed.has('restructure')) return head('Edit a record type', 'Rename, retype, hide, merge or split fields and kinds of record.') + loadFailedBox();
    rsLoad().then(render).catch(err => loadFailure('restructure', err));
    return head('Edit a record type', 'Loading…') + '<div class="loading">Loading…</div>';
  }
  const h = state.rs.history;
  const packs = state.rs.packs || [];
  return head('Edit a record type', 'Rename, retype, hide, merge or split fields and kinds of record, with every report, rule and layout updated in the same change request.') +
    `<section class="panel v-pad">${rsPickForm()}<details class="section-gap"><summary>Say it in words instead</summary><form id="rsForm" class="v-ask"><input class="form-input" name="text" id="rsText" maxlength="300" value="${esc(state.rs.text)}"
      placeholder="e.g. rename field severity to priority in work issue" aria-label="The change in words"><button class="btn btn-primary" type="submit">Preview</button></form>
      <p class="muted">Also: “remove resolution from work issue”, “make hours in timesheet entry a whole number”, “rename type work issue to Snag”.</p></details></section>` +
    rsDraftPanel() +
    (packs.length ? `<section class="panel"><div class="panel-head"><div class="panel-title">Business pack upgrades</div></div><div class="v-pad">${packs.map(p =>
      `<div class="rs-pack"><span>${esc(p.title)}: version ${Number(p.installed_version)} → ${Number(p.version)}</span> <button class="btn btn-secondary btn-sm" data-rs="upgrade" data-key="${esc(p.key)}">Review upgrade</button></div>`).join('')}
      ${state.rs.upgrade ? `<ul class="rs-impact">${state.rs.upgrade.items.map(i => `<li>${esc(i.kind)}: ${esc(i.data.type_key || i.data.key || '')}${i.data.op ? ' (' + esc(i.data.op) + ')' : ''}</li>`).join('')}</ul>
        <button class="btn btn-primary btn-sm" data-rs="propose-upgrade">Propose the upgrade</button>` : ''}</div></section>` : '') +
    `<section class="panel"><div class="panel-head"><div><div class="panel-title">Changes made</div><div class="panel-sub">Newest first. Undo opens a change request that puts everything back exactly.</div></div></div>
    ${h.length ? `<ul class="rs-history">${h.map(c => `<li><span><strong>${esc(RS_OPS[c.op] || c.op)}</strong> · ${esc(c.type_key)} · ticket #${Number(c.ticket_id)}${c.undone ? ' · <em>undone</em>' : ''}</span>
      ${!c.undone && !c.undo_of ? `<button class="btn btn-secondary btn-sm" data-rs="undo" data-id="${Number(c.id)}">Undo</button>` : ''}</li>`).join('')}</ul>` : '<p class="muted v-pad">No changes yet.</p>'}</section>`;
}

const _rsRender = render;
render = function () {
  if (state.view === 'restructure') {
    document.body.classList.remove('chat-mode');
    updateIdentity();
    $('mainContent').innerHTML = rsView();
    $('breadcrumb').textContent = 'Edit a record type';
    document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === state.view));
    return;
  }
  _rsRender();
};

document.addEventListener('submit', async e => {
  if (e.target.id !== 'rsForm') return;
  e.preventDefault();
  const text = String(new FormData(e.target).get('text') || '').trim();
  const btn = e.target.querySelector('[type="submit"]');
  if (btn) { btn.disabled = true; btn.textContent = 'Checking…'; }
  state.rs.text = text;
  try { state.rs.draft = await rsApi('/api/restructure/draft', {text}); } catch (err) { state.rs.draft = null; notify(err.message, true); }
  render();
});

document.addEventListener('click', async e => {
  if (e.target.closest('[data-view="restructure"]')) { state.rs.history = null; return; }
  const b = e.target.closest('[data-rs]');
  if (!b) return;
  e.preventDefault();
  const rs = state.rs;
  try {
    if (b.dataset.rs === 'undo' && !await askConfirm('Open a change request to undo this change and put everything back?')) return;
    b.disabled = true;
    if (b.dataset.rs === 'propose') {
      const r = await rsApi('/api/universal/proposals', {kind: 'metadata_type_change', data: rs.draft.change, evidence: 'Asked: ' + rs.text});
      notify(`Ticket #${r.ticket_id} opened. Nothing changes until the Admin approves it.`); rs.draft = null;
    } else if (b.dataset.rs === 'undo') {
      const r = await rsApi('/api/universal/proposals', {kind: 'metadata_type_change_undo', data: {change_id: Number(b.dataset.id)}, evidence: 'Undo change #' + b.dataset.id});
      notify(`Ticket #${r.ticket_id} opened to undo change #${b.dataset.id}.`);
    } else if (b.dataset.rs === 'upgrade') {
      rs.upgrade = await rsApi('/api/restructure/pack-upgrade/' + encodeURIComponent(b.dataset.key));
    } else if (b.dataset.rs === 'propose-upgrade') {
      const u = rs.upgrade;
      const r = await rsApi('/api/universal/proposals', {kind: 'metadata_pack_upgrade', data: {pack: u.pack, version: u.version, sha256: u.sha256}, evidence: `Upgrade ${u.pack} to version ${u.version}`});
      notify(`Ticket #${r.ticket_id} opened for the pack upgrade.`); rs.upgrade = null;
    }
    render();
  } catch (err) { b.disabled = false; notify(err.message, true); }
});
