'use strict';
/* StudioOS Visual Workflow Builder (zero JSON, strict CSP).
   Used inside Projects -> Work -> Workflows and Projects -> Templates and recycle bin.
   - Starter templates (Site Issue / Snag Approval, Drawing / Design Sign-off, Simple 3-Step Flow)
   - Plain-English visual stage & transition editor with role and proof checkboxes
   - Live version-edit guard: warns & requires confirmation if removing an existing live status
   - Dry-run check (POST /api/work/workflows/dry-run) before proposing
   - Proposes via POST /api/work/propose (work_workflow_publish / work_workflow_retire) and opens
     the immediate Review & Approve slide-over drawer. */

Object.assign(state, {
  wf: {
    list: null,
    loading: false,
    draft: null,
    dryResult: null,
    error: '',
    busy: false,
  },
});

const WF_ROLES = [
  ['admin', 'Admin'],
  ['manager', 'Manager'],
  ['architect', 'Architect'],
  ['site_engineer', 'Site engineer'],
  ['accounts', 'Accounts'],
];

const WF_EVIDENCE = [
  ['photo', 'Photo'],
  ['measurement', 'Measurement'],
  ['comment', 'Comment'],
  ['signoff', 'Sign-off'],
  ['different_person', 'Different person'],
];

const WF_STARTERS = {
  site_issue: {
    name: 'Site Issue / Snag Approval',
    key: 'site_issue_approval',
    applies_to_value: 'task',
    statuses: [
      { key: 'open', label: 'Open', class: 'open', start: true },
      { key: 'in_review', label: 'In review', class: 'open', start: false },
      { key: 'resolved', label: 'Resolved', class: 'open', start: false },
      { key: 'closed', label: 'Closed', class: 'closed', start: false },
    ],
    transitions: [
      { name: 'submit_for_review', from: 'open', to: 'in_review', roles: ['admin', 'manager', 'architect', 'site_engineer'], requires: ['photo'] },
      { name: 'mark_resolved', from: 'in_review', to: 'resolved', roles: ['admin', 'manager', 'architect'], requires: ['comment'] },
      { name: 'close_issue', from: 'resolved', to: 'closed', roles: ['admin', 'manager'], requires: ['signoff', 'different_person'] },
      { name: 'reopen_issue', from: 'in_review', to: 'open', roles: ['admin', 'manager'], requires: ['comment'] },
    ],
  },
  drawing_signoff: {
    name: 'Drawing / Design Sign-off',
    key: 'drawing_design_signoff',
    applies_to_value: 'task',
    statuses: [
      { key: 'draft', label: 'Draft', class: 'open', start: true },
      { key: 'internal_review', label: 'Internal review', class: 'open', start: false },
      { key: 'client_approval', label: 'Client approval', class: 'open', start: false },
      { key: 'issued', label: 'Issued', class: 'closed', start: false },
    ],
    transitions: [
      { name: 'send_internal_review', from: 'draft', to: 'internal_review', roles: ['admin', 'manager', 'architect'], requires: [] },
      { name: 'request_changes', from: 'internal_review', to: 'draft', roles: ['admin', 'manager'], requires: ['comment'] },
      { name: 'send_to_client', from: 'internal_review', to: 'client_approval', roles: ['admin', 'manager'], requires: ['signoff'] },
      { name: 'issue_for_site', from: 'client_approval', to: 'issued', roles: ['admin', 'manager'], requires: ['signoff'] },
    ],
  },
  simple_three_step: {
    name: 'Simple 3-Step Flow',
    key: 'simple_three_step',
    applies_to_value: 'task',
    statuses: [
      { key: 'open', label: 'Open', class: 'open', start: true },
      { key: 'in_progress', label: 'In progress', class: 'open', start: false },
      { key: 'done', label: 'Done', class: 'closed', start: false },
    ],
    transitions: [
      { name: 'start_work', from: 'open', to: 'in_progress', roles: ['admin', 'manager', 'architect', 'site_engineer'], requires: [] },
      { name: 'complete_work', from: 'in_progress', to: 'done', roles: ['admin', 'manager', 'architect', 'site_engineer'], requires: [] },
    ],
  },
};

function wfSlug(text, fallback) {
  const s = String(text || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 56);
  if (/^[a-z][a-z0-9_]{1,59}$/.test(s)) return s;
  return (fallback || 'step') + (s ? '_' + s : '_1');
}

function wfCanManage() {
  return roleIn('APPROVER_ROLES');
}

async function wfLoadList(force) {
  if (state.wf.loading) return;
  if (state.wf.list && !force) return;
  state.wf.loading = true;
  try {
    if (state.view === 'automations' && !state.g.catalog) await gLoad();
    state.wf.list = await api('/api/work/workflows');
  } catch (err) {
    state.wf.list = [];
    notify(err.message || 'Could not load workflows.', true);
  } finally {
    state.wf.loading = false;
    render();
  }
}

function wfAppliesOptions() {
  const opts = [{ value: 'task', label: 'Tasks (project & personal tasks)' }];
  const types = (state.g && state.g.catalog && state.g.catalog.types) || [];
  types.forEach(t => {
    const statusFields = (t.fields || []).filter(f => f.type === 'enum' || /status|stage/i.test(f.name));
    statusFields.forEach(f => {
      opts.push({
        value: `record:${t.key}:${f.name}`,
        label: `${t.title} → ${f.meaning || f.name}`,
      });
    });
  });
  return opts;
}

function wfAppliesLabel(appliesTo) {
  if (!appliesTo || appliesTo.target === 'task') return 'Tasks';
  if (appliesTo.target === 'record') {
    const t = typeof gType === 'function' ? gType(appliesTo.type) : null;
    const title = t ? t.title : appliesTo.type;
    return `${title} (${appliesTo.status_field || 'status'})`;
  }
  return 'Work items';
}

function wfParseAppliesTo(val) {
  if (!val || val === 'task') return { target: 'task' };
  const parts = String(val).split(':');
  if (parts[0] === 'record' && parts[1] && parts[2]) {
    return { target: 'record', type: parts[1], status_field: parts[2] };
  }
  return { target: 'task' };
}

function wfChainHtml(def) {
  const statuses = (def && def.statuses) || [];
  if (!statuses.length) return '<span class="muted">No stages yet</span>';
  return `<div class="wf-chain">${statuses.map((s, i) =>
    `${i ? '<span class="wf-arrow" aria-hidden="true">→</span>' : ''}<span class="wf-node ${s.class === 'closed' ? 'wf-node-closed' : s.start ? 'wf-node-start' : ''}">${esc(s.label || s.key)}</span>`
  ).join('')}</div>`;
}

function wfTabView() {
  if (!wfCanManage()) {
    return `<section class="panel"><div class="panel-body"><p class="muted">Workflows are managed by the Owner / Admin and Managers. When a workflow is active on Tasks or a Record type, your allowed next steps appear right on each item.</p></div></section>`;
  }
  if (state.wf.list === null && !state.wf.loading) {
    wfLoadList(true);
    return '<div class="loading">Loading workflows…</div>';
  }
  const rows = state.wf.list || [];
  const roleBanner = `<div class="wh-role-banner"><div><strong>Approval &amp; Status Workflows</strong> <span class="wh-role-pill">Owner / Admin &amp; Managers</span><div class="muted">Define step-by-step stages, who can move items forward, and what proof (photo, comment, sign-off) is required.</div></div><button type="button" class="btn btn-primary btn-sm" data-wf="new">+ New workflow</button></div>`;
  if (!rows.length) {
    return roleBanner + `<section class="panel section-gap"><div class="panel-body">
      <div class="empty"><div class="empty-big">⇄</div><h3>No workflows published yet</h3>
      <p class="muted">Start from a ready-made studio template (Site Issue Approval, Drawing Sign-off, or Simple 3-Step).</p>
      <div class="row-actions wh-center-actions">
        <button type="button" class="btn btn-primary btn-sm" data-wf="starter" data-starter="site_issue">Use Site Issue Approval</button>
        <button type="button" class="btn btn-secondary btn-sm" data-wf="starter" data-starter="drawing_signoff">Use Drawing Sign-off</button>
        <button type="button" class="btn btn-secondary btn-sm" data-wf="new">Build from scratch</button>
      </div></div></div></section>`;
  }
  const cards = rows.map(w => {
    const def = w.definition || { statuses: [], transitions: [] };
    const tCount = (def.transitions || []).length;
    return `<article class="w-card wf-card">
      <div class="w-head">
        <div><strong>${esc(w.name)}</strong> ${pill('Live v' + Number(w.version), 'good')} ${pill(wfAppliesLabel(w.applies_to))}</div>
        <div class="row-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-wf="edit" data-key="${esc(w.key)}">Edit (new version)</button>
          <button type="button" class="btn btn-secondary btn-sm" data-wf="retire" data-key="${esc(w.key)}">Retire</button>
        </div>
      </div>
      ${wfChainHtml(def)}
      <p class="muted">${Number((def.statuses || []).length)} stages · ${Number(tCount)} allowed move${tCount === 1 ? '' : 's'}</p>${(w.applies_to || {}).target === 'task' ? '<p class="muted">Used by tasks that are started with it: on New task, open Add detail and choose Task automation. Tasks made without it keep the usual steps.</p>' : ''}
    </article>`;
  }).join('');
  return roleBanner + `<section class="panel section-gap"><div class="panel-body w-list">${cards}</div></section>`;
}

// ------------------------------------------------------------------ Slide-over builder

function wfCloneStarter(id) {
  const base = WF_STARTERS[id] || WF_STARTERS.simple_three_step;
  return {
    editingKey: null,
    originalStatuses: [],
    confirmRemoved: false,
    name: base.name,
    key: base.key,
    keyTouched: false,
    applies_to_value: base.applies_to_value,
    statuses: base.statuses.map(s => ({ ...s })),
    transitions: base.transitions.map(t => ({ ...t, roles: [...t.roles], requires: [...t.requires] })),
  };
}

function wfOpenBuilder(existing, starterId) {
  if (!wfCanManage()) { notify('Only Admin and Managers can create or edit workflows.', true); return; }
  if (existing) {
    const def = existing.definition || { statuses: [], transitions: [] };
    const at = existing.applies_to || { target: 'task' };
    const atVal = at.target === 'record' ? `record:${at.type}:${at.status_field}` : 'task';
    state.wf.draft = {
      editingKey: existing.key,
      originalStatuses: (def.statuses || []).map(s => s.key),
      confirmRemoved: false,
      name: existing.name || existing.key,
      key: existing.key,
      keyTouched: true,
      applies_to_value: atVal,
      statuses: (def.statuses || []).map(s => ({ key: s.key, label: s.label, class: s.class, start: Boolean(s.start) })),
      transitions: (def.transitions || []).map(t => ({
        name: t.name, from: t.from, to: t.to,
        roles: [...(t.roles || [])], requires: [...(t.requires || [])],
      })),
    };
  } else {
    state.wf.draft = wfCloneStarter(starterId || 'simple_three_step');
  }
  state.wf.dryResult = null;
  state.wf.error = '';
  state.wf.busy = false;
  wfRenderDrawer();
}

function wfRemovedLiveStatuses(d) {
  if (!d || !d.editingKey || !d.originalStatuses.length) return [];
  const currentKeys = new Set(d.statuses.map(s => s.key));
  return d.originalStatuses.filter(k => !currentKeys.has(k));
}

function wfBuildDefinition(d) {
  const statuses = d.statuses.map(s => {
    const out = { key: wfSlug(s.key || s.label, 'stage'), label: String(s.label || s.key || '').trim() || 'Stage', class: s.class === 'closed' ? 'closed' : 'open' };
    if (s.start) out.start = true;
    return out;
  });
  const transitions = d.transitions.map(t => {
    const out = {
      name: wfSlug(t.name, 'move'),
      from: t.from,
      to: t.to,
      roles: t.roles.length ? t.roles : ['admin', 'manager'],
    };
    if (t.requires && t.requires.length) out.requires = [...t.requires];
    return out;
  });
  return { statuses, transitions };
}

function wfRenderDrawer() {
  const d = state.wf.draft;
  if (!d || typeof openSenseDrawer !== 'function') return;
  const appliesOpts = wfAppliesOptions();
  const statusOpts = d.statuses.map(s => `<option value="${esc(s.key)}">${esc(s.label || s.key)}</option>`).join('');
  const removed = wfRemovedLiveStatuses(d);

  const starterStrip = !d.editingKey ? `
    <div class="wf-section">
      <div class="wf-section-title">Step 1 · Pick a starter template (optional)</div>
      <div class="row-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-wf="load-starter" data-starter="site_issue">Site Issue Approval</button>
        <button type="button" class="btn btn-secondary btn-sm" data-wf="load-starter" data-starter="drawing_signoff">Drawing Sign-off</button>
        <button type="button" class="btn btn-secondary btn-sm" data-wf="load-starter" data-starter="simple_three_step">Simple 3-Step</button>
      </div>
    </div>` : '';

  const stageRows = d.statuses.map((s, idx) => `
    <div class="wf-row" data-wf-stage="${idx}">
      <input class="form-input" data-wf-f="stage-label" data-i="${idx}" value="${esc(s.label)}" placeholder="Stage name (e.g. In review)" aria-label="Stage label">
      <label class="wf-check"><input type="radio" name="wfStartStage" data-wf-f="stage-start" data-i="${idx}" ${s.start ? 'checked' : ''}> Start</label>
      <label class="wf-check"><input type="checkbox" data-wf-f="stage-closed" data-i="${idx}" ${s.class === 'closed' ? 'checked' : ''}> Closed</label>
      ${d.statuses.length > 2 ? `<button type="button" class="btn btn-secondary btn-sm" data-wf="del-stage" data-i="${idx}" aria-label="Remove stage">×</button>` : ''}
    </div>`).join('');

  const transRows = d.transitions.map((t, idx) => `
    <div class="wf-trans-card" data-wf-trans="${idx}">
      <div class="wf-trans-top">
        <input class="form-input" data-wf-f="t-name" data-i="${idx}" value="${esc(t.name.replace(/_/g, ' '))}" placeholder="Action name (e.g. Send for review)" aria-label="Move name">
        ${d.transitions.length > 1 ? `<button type="button" class="btn btn-secondary btn-sm" data-wf="del-trans" data-i="${idx}" aria-label="Remove move">Remove</button>` : ''}
      </div>
      <div class="wf-trans-fromto">
        <label><span>From</span><select class="form-input" data-wf-f="t-from" data-i="${idx}">${d.statuses.map(s => `<option value="${esc(s.key)}"${s.key === t.from ? ' selected' : ''}>${esc(s.label || s.key)}</option>`).join('')}</select></label>
        <span class="wf-arrow" aria-hidden="true">→</span>
        <label><span>To</span><select class="form-input" data-wf-f="t-to" data-i="${idx}">${d.statuses.map(s => `<option value="${esc(s.key)}"${s.key === t.to ? ' selected' : ''}>${esc(s.label || s.key)}</option>`).join('')}</select></label>
      </div>
      <div class="wf-checks-group">
        <span class="muted">Who can do it:</span>
        ${WF_ROLES.map(([rk, rl]) => `<label class="wf-check"><input type="checkbox" data-wf-f="t-role" data-i="${idx}" value="${rk}" ${t.roles.includes(rk) ? 'checked' : ''}> ${esc(rl)}</label>`).join('')}
      </div>
      <div class="wf-checks-group">
        <span class="muted">Required proof:</span>
        ${WF_EVIDENCE.map(([ek, el]) => `<label class="wf-check"><input type="checkbox" data-wf-f="t-req" data-i="${idx}" value="${ek}" ${t.requires.includes(ek) ? 'checked' : ''}> ${esc(el)}</label>`).join('')}
      </div>
    </div>`).join('');

  const removedWarning = removed.length ? `
    <div class="wf-warn-box" role="alert">
      <strong>Heads up — you removed existing live stage${removed.length === 1 ? '' : 's'}:</strong> ${esc(removed.join(', '))}.
      Existing records currently in ${removed.length === 1 ? 'that stage' : 'those stages'} will keep their status, and will have no next step unless you keep the stage or add a transition out of it.
      <label class="wf-check wf-confirm-check"><input type="checkbox" data-wf-f="confirm-removed" ${d.confirmRemoved ? 'checked' : ''}> I understand and want to publish this new version</label>
    </div>` : '';

  const dryBox = state.wf.dryResult ? (state.wf.dryResult.ok
    ? `<div class="wf-ok-box" role="status"><strong>Flow check passed.</strong> All moves tested with sample people and proof.
        <details><summary>Show simulated paths</summary>${state.wf.dryResult.paths.map(path => `<p>${esc(path)}</p>`).join('')}</details></div>`
    : `<div class="wf-err-box" role="alert"><strong>Fix this first:</strong> ${esc(state.wf.dryResult.error)}</div>`) : '';

  const html = `
    <div class="wf-builder">
      ${starterStrip}
      <div class="wf-section">
        <div class="wf-section-title">Step 2 · Basics</div>
        <label class="g-field"><span>Workflow name *</span><input class="form-input" data-wf-f="name" value="${esc(d.name)}" maxlength="120" placeholder="e.g. Site Issue Approval"></label>
        <label class="g-field"><span>Applies to</span><select class="form-input" data-wf-f="applies" ${d.editingKey ? 'disabled' : ''}>${appliesOpts.map(o => `<option value="${esc(o.value)}"${o.value === d.applies_to_value ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}</select></label>
        <div class="wf-preview-strip"><span class="muted">Flow preview:</span> ${wfChainHtml(d)}</div>
      </div>

      <div class="wf-section">
        <div class="wf-section-head"><div class="wf-section-title">Stages</div><button type="button" class="btn btn-secondary btn-sm" data-wf="add-stage">+ Add stage</button></div>
        <div class="wf-rows">${stageRows}</div>
      </div>

      <div class="wf-section">
        <div class="wf-section-head"><div class="wf-section-title">Allowed moves</div><button type="button" class="btn btn-secondary btn-sm" data-wf="add-trans">+ Add move</button></div>
        <div class="wf-trans-list">${transRows}</div>
      </div>

      ${removedWarning}
      ${state.wf.error ? `<div class="wf-err-box" role="alert">${esc(state.wf.error)}</div>` : ''}
      ${dryBox}

      <div class="wf-section">
        <div class="wf-section-title">Step 3 · Test &amp; Propose</div>
        <p class="muted">Nothing goes live until the change request is approved.</p>
        <div class="row-actions">
          <button type="button" class="btn btn-secondary" data-wf="dry-run" ${state.wf.busy ? 'disabled' : ''}>Test this flow</button>
          <button type="button" class="btn btn-primary" data-wf="propose" ${state.wf.busy ? 'disabled' : ''}>${d.editingKey ? 'Propose new version' : 'Propose workflow'}</button>
        </div>
      </div>
    </div>`;

  openSenseDrawer(
    d.editingKey ? `Edit workflow: ${d.name}` : 'New workflow',
    'Name the steps, then say who may move work from one to the next.',
    html
  );
}

// ------------------------------------------------------------------ Events

document.addEventListener('input', e => {
  const el = e.target.closest?.('[data-wf-f]');
  if (!el || !state.wf.draft) return;
  const d = state.wf.draft, f = el.dataset.wfF, i = Number(el.dataset.i);
  if (f === 'name') {
    d.name = el.value;
    if (!d.keyTouched && !d.editingKey) d.key = wfSlug(el.value, 'workflow');
  } else if (f === 'stage-label' && d.statuses[i]) {
    const oldKey = d.statuses[i].key;
    d.statuses[i].label = el.value;
    if (!d.editingKey) {
      const newKey = wfSlug(el.value, 'stage_' + (i + 1));
      d.statuses[i].key = newKey;
      d.transitions.forEach(t => {
        if (t.from === oldKey) t.from = newKey;
        if (t.to === oldKey) t.to = newKey;
      });
    }
  } else if (f === 't-name' && d.transitions[i]) {
    d.transitions[i].name = wfSlug(el.value, 'move_' + (i + 1));
  }
  state.wf.dryResult = null;
  state.wf.error = '';
});

document.addEventListener('change', e => {
  const el = e.target.closest?.('[data-wf-f]');
  if (!el || !state.wf.draft) return;
  const d = state.wf.draft, f = el.dataset.wfF, i = Number(el.dataset.i);
  if (f === 'applies') d.applies_to_value = el.value;
  else if (f === 'stage-start' && d.statuses[i]) {
    d.statuses.forEach((s, idx) => { s.start = idx === i; if (idx === i) s.class = 'open'; });
    wfRenderDrawer();
  } else if (f === 'stage-closed' && d.statuses[i]) {
    d.statuses[i].class = el.checked ? 'closed' : 'open';
    if (el.checked) d.statuses[i].start = false;
    wfRenderDrawer();
  } else if (f === 't-from' && d.transitions[i]) d.transitions[i].from = el.value;
  else if (f === 't-to' && d.transitions[i]) d.transitions[i].to = el.value;
  else if (f === 't-role' && d.transitions[i]) {
    const set = new Set(d.transitions[i].roles);
    if (el.checked) set.add(el.value); else set.delete(el.value);
    d.transitions[i].roles = [...set];
  } else if (f === 't-req' && d.transitions[i]) {
    const set = new Set(d.transitions[i].requires);
    if (el.checked) set.add(el.value); else set.delete(el.value);
    d.transitions[i].requires = [...set];
  } else if (f === 'confirm-removed') {
    d.confirmRemoved = Boolean(el.checked);
  }
});

document.addEventListener('click', async e => {
  const b = e.target.closest?.('[data-wf]');
  if (!b) return;
  e.preventDefault();
  const act = b.dataset.wf;
  const d = state.wf.draft;
  try {
    if (act === 'new') { wfOpenBuilder(null, 'simple_three_step'); return; }
    if (act === 'starter') { wfOpenBuilder(null, b.dataset.starter); return; }
    if (act === 'load-starter') { state.wf.draft = wfCloneStarter(b.dataset.starter); state.wf.dryResult = null; state.wf.error = ''; wfRenderDrawer(); return; }
    if (act === 'edit') {
      const existing = (state.wf.list || []).find(w => w.key === b.dataset.key);
      if (existing) wfOpenBuilder(existing);
      return;
    }
    if (act === 'retire') {
      const key = b.dataset.key;
      const r = await api('/api/work/propose', { method: 'POST', body: JSON.stringify({ kind: 'work_workflow_retire', data: { key } }) });
      notify(`Ticket #${r.ticket_id} opened to retire workflow "${key}".`);
      if (typeof refresh === 'function') await refresh();
      if (typeof senseOfferImmediateReview === 'function' && r.ticket_id) {
        senseOfferImmediateReview(r.ticket_id, `Retire workflow: ${key}`);
      }
      return;
    }
    if (!d) return;
    if (act === 'add-stage') {
      const n = d.statuses.length + 1;
      d.statuses.push({ key: `stage_${n}`, label: `Stage ${n}`, class: 'open', start: false });
      wfRenderDrawer(); return;
    }
    if (act === 'del-stage') {
      const idx = Number(b.dataset.i);
      const removedKey = d.statuses[idx]?.key;
      d.statuses.splice(idx, 1);
      if (!d.statuses.some(s => s.start) && d.statuses.length) d.statuses[0].start = true;
      const fallback = d.statuses[0]?.key || '';
      d.transitions.forEach(t => {
        if (t.from === removedKey) t.from = fallback;
        if (t.to === removedKey) t.to = fallback;
      });
      wfRenderDrawer(); return;
    }
    if (act === 'add-trans') {
      const first = d.statuses[0]?.key || 'open';
      const last = d.statuses[d.statuses.length - 1]?.key || first;
      d.transitions.push({ name: `step_${d.transitions.length + 1}`, from: first, to: last, roles: ['admin', 'manager'], requires: [] });
      wfRenderDrawer(); return;
    }
    if (act === 'del-trans') {
      d.transitions.splice(Number(b.dataset.i), 1);
      wfRenderDrawer(); return;
    }
    if (act === 'dry-run') {
      state.wf.busy = true; state.wf.error = ''; wfRenderDrawer();
      try {
        const definition = wfBuildDefinition(d);
        const simulation = await api('/api/work/workflows/dry-run', { method: 'POST', body: JSON.stringify({ definition, path: [], simulate_branches: true }) });
        const labels = new Map(definition.statuses.map(s => [s.key, s.label]));
        state.wf.dryResult = { ok: true, paths: simulation.branches.map(b =>
          b.action.replaceAll('_', ' ') + ' · ' + b.visited.map(k => labels.get(k)).join(' → ')) };
      } catch (err) {
        state.wf.dryResult = { ok: false, error: err.message || 'Check failed.' };
      } finally {
        state.wf.busy = false; wfRenderDrawer();
      }
      return;
    }
    if (act === 'propose') {
      const name = String(d.name || '').trim();
      if (name.length < 2) { state.wf.error = 'Give this workflow a short name first.'; wfRenderDrawer(); return; }
      const removed = wfRemovedLiveStatuses(d);
      if (removed.length && !d.confirmRemoved) {
        state.wf.error = 'Confirm that records in removed stages keep their current status.';
        wfRenderDrawer(); return;
      }
      state.wf.busy = true; state.wf.error = ''; wfRenderDrawer();
      try {
        const definition = wfBuildDefinition(d);
        await api('/api/work/workflows/dry-run', { method: 'POST', body: JSON.stringify({ definition, path: [], simulate_branches: true }) });
        const key = d.editingKey || wfSlug(d.key || name, 'workflow');
        const payload = { key, name, applies_to: wfParseAppliesTo(d.applies_to_value), definition };
        const r = await api('/api/work/propose', { method: 'POST', body: JSON.stringify({ kind: 'work_workflow_publish', data: payload }) });
        state.wf.busy = false;
        if (r.queued) {
          notify('Workflow saved on this device. Waiting to send it to Inbox.');
          closeSenseDrawer();
          return;
        }
        notify(`Ticket #${r.ticket_id} opened for workflow "${name}".`);
        if (typeof refresh === 'function') await refresh();
        if (typeof senseOfferImmediateReview === 'function' && r.ticket_id) {
          senseOfferImmediateReview(r.ticket_id, `Publish workflow: ${name}`);
        } else if (typeof closeSenseDrawer === 'function') {
          closeSenseDrawer();
        }
      } catch (err) {
        state.wf.busy = false;
        state.wf.error = err.message || 'Could not propose workflow.';
        wfRenderDrawer();
      }
      return;
    }
  } catch (err) {
    notify(err.message || 'Action failed.', true);
  }
});
