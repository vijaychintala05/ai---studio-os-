'use strict';
/* StudioOS Custom Views & Custom Dashboards 3-Step Slide-Over Builders (zero JSON, strict CSP).
   - Unified "Views & Dashboards" tab inside Projects -> Work
   - Also callable from Projects -> Saved views (+ New custom view) and Home -> Dashboards (+ New / Edit dashboard)
   - Role boundaries:
     * Admin: personal & studio-wide views + create/edit role dashboards
     * Manager: personal & studio-wide views
     * Architect / Site engineer / Accounts: personal views only
     * Viewer: strictly read-only (no builder buttons) */

Object.assign(state, {
  cvd: {
    loaded: false,
    loading: false,
    views: [],
    templates: [],
    dashboards: [],
    builderCatalog: null,
    viewDraft: null,
    dashDraft: null,
    busy: false,
    error: '',
  },
});

const CVD_VIEW_PROPOSERS = ['admin', 'manager', 'architect', 'site_engineer', 'accounts'];
const CVD_DASH_ROLES = [
  ['admin', 'Owner / Admin'],
  ['manager', 'Managers'],
  ['architect', 'Architects'],
  ['site_engineer', 'Site engineers'],
  ['accounts', 'Accounts'],
];
const CVD_TILE_STYLES = [
  ['', 'Default style'],
  ['tiles', 'KPI Figures'],
  ['bar', 'Bar chart'],
  ['line', 'Line chart'],
  ['table', 'Table'],
  ['board', 'Board'],
  ['calendar', 'Calendar'],
];
const CVD_OPS = [
  ['eq', 'is'],
  ['neq', 'is not'],
  ['contains', 'contains'],
  ['before', 'is before'],
  ['after', 'is after'],
  ['empty', 'is empty'],
  ['not_empty', 'is filled in'],
];

function cvdCanBuildView() { return CVD_VIEW_PROPOSERS.includes(state.user?.role); }
function cvdCanShareView() { return roleIn('BROAD_SCOPE_ROLES'); }
function cvdSlug(text, fallback) {
  const s = String(text || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40);
  return /^[a-z]/.test(s) && s.length > 1 ? s : (fallback || 'item') + '_' + (s || Date.now().toString(36).slice(-4));
}

async function cvdLoadAll(force) {
  if (state.cvd.loading) return;
  if (state.cvd.loaded && !force) return;
  state.cvd.loading = true;
  try {
    const calls = [
      api('/api/viewspecs').catch(() => []),
      api('/api/viewspecs/templates').catch(() => []),
      api('/api/viewspecs/builder').catch(() => null),
      isAdmin() ? api('/api/views/dashboards').catch(() => ({ dashboards: [] })) : Promise.resolve({ dashboards: [] }),
    ];
    const [views, templates, builderCatalog, dashRes] = await Promise.all(calls);
    state.cvd.views = Array.isArray(views) ? views : [];
    state.cvd.templates = Array.isArray(templates) ? templates : [];
    state.cvd.builderCatalog = builderCatalog;
    state.cvd.dashboards = (dashRes && dashRes.dashboards) || [];
    state.cvd.loaded = true;
  } catch (err) {
    notify(err.message || 'Could not load views and dashboards.', true);
  } finally {
    state.cvd.loading = false;
    render();
  }
}

function cvdTabView() {
  if (!state.cvd.loaded && !state.cvd.loading) {
    cvdLoadAll(true);
    return '<div class="loading">Loading views, reports and dashboards…</div>';
  }
  const canView = cvdCanBuildView();
  const roleHint = isAdmin()
    ? 'Owner / Admin: build personal or studio-wide views and role dashboards.'
    : cvdCanShareView()
      ? 'Managers: build personal or studio-wide views and run reports.'
      : canView
        ? 'Save custom personal views for your own workflow and run shared reports.'
        : 'Read-only access to shared reports and views.';

  const roleBanner = `<div class="wh-role-banner">
    <div><strong>Views, Reports &amp; Dashboards</strong> <span class="wh-role-pill">${esc(isAdmin() ? 'Owner / Admin' : cvdCanShareView() ? 'Manager' : canView ? 'Personal views' : 'Read-only')}</span>
    <div class="muted">${esc(roleHint)}</div></div>
    <div class="row-actions">
      ${canView ? '<button type="button" class="btn btn-primary btn-sm" data-cvd="new-view">+ New custom view</button>' : ''}
      ${isAdmin() ? '<button type="button" class="btn btn-secondary btn-sm" data-cvd="new-dash">+ New dashboard</button>' : ''}
      <button type="button" class="btn btn-secondary btn-sm" data-view="insights">Open Dashboards</button>
    </div>
  </div>`;

  // 1. Dashboards section (Admin sees all role dashboards + edit; everyone sees shortcut)
  let dashSection = '';
  if (isAdmin()) {
    const dashes = state.cvd.dashboards || [];
    const dashCards = dashes.length ? dashes.map(d => `
      <article class="w-card">
        <div class="w-head">
          <div><strong>${esc(d.title)}</strong> ${pill((d.roles || []).map(roleDisplayLabel).join(', '), 'good')}</div>
          <button type="button" class="btn btn-secondary btn-sm" data-cvd="edit-dash" data-key="${esc(d.key)}">Edit tiles</button>
        </div>
        <p class="muted">${Number((d.tiles || []).length)} tile${(d.tiles || []).length === 1 ? '' : 's'}</p>
      </article>`).join('')
      : `<p class="muted">No custom dashboards set up yet. Click <strong>+ New dashboard</strong> above to pick report tiles for Admin, Managers, Architects, Site Engineers, or Accounts.</p>`;
    dashSection = `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Role Dashboards</div><div class="panel-sub">Shown on Home → Dashboards for each chosen role.</div></div></div><div class="panel-body w-list">${dashCards}</div></section>`;
  }

  // 2. Saved Views section
  const views = state.cvd.views || [];
  const viewCards = views.length ? views.map(v => `
    <article class="w-card">
      <div class="w-head">
        <div><strong>${esc(v.name)}</strong> ${pill(v.primitive || 'table')} ${pill(v.scope === 'system' ? 'Studio-wide' : 'Just for me', v.scope === 'system' ? 'good' : '')}</div>
        <button type="button" class="btn btn-secondary btn-sm" data-cvd="open-view" data-key="${esc(v.key)}">Open</button>
      </div>
    </article>`).join('')
    : `<p class="muted">No saved views yet.${canView ? ' Click <strong>+ New custom view</strong> above or add a ready-made starter below.' : ''}</p>`;

  const tpls = state.cvd.templates || [];
  const tplStrip = canView && tpls.length ? `<div class="cvd-tpl-strip"><div class="w-sub">Ready-made starter views</div><div class="w-list">${tpls.map(t => `
    <div class="approval-card ticket-list-row">
      <div><strong>${esc(t.title)}</strong> ${pill(t.primitive || 'table')}${t.in_use ? ' ' + pill('In use', 'good') : ''}<p class="muted">${esc(t.about || '')}</p></div>
      <div class="row-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-cvd="use-tpl" data-key="${esc(t.key)}" data-scope="user">Add for me</button>
        ${cvdCanShareView() && !t.in_use ? `<button type="button" class="btn btn-primary btn-sm" data-cvd="use-tpl" data-key="${esc(t.key)}" data-scope="system">Add for everyone</button>` : ''}
      </div>
    </div>`).join('')}</div></div>` : '';

  const viewsSection = `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Custom Saved Views</div><div class="panel-sub">Tables, Kanban boards, and calendars filtered to what you care about.</div></div></div><div class="panel-body w-list">${viewCards}${tplStrip}</div></section>`;

  // 3. Reports section (reuses gReportsView() from graph.js)
  const reportsHtml = typeof gReportsView === 'function' ? `<div class="section-gap">${gReportsView()}</div>` : '';

  return roleBanner + dashSection + viewsSection + reportsHtml;
}

// ------------------------------------------------------------------ 3-Step Custom View Builder Drawer

function cvdBuilderTypes() {
  const cat = state.cvd.builderCatalog;
  if (cat && Array.isArray(cat.types) && cat.types.length) return cat.types;
  const fallback = [{
    key: 'system.task',
    title: 'Tasks',
    fields: [
      { name: 'title', label: 'Title', kind: 'text' },
      { name: 'status', label: 'Status', kind: 'select', options: ['open', 'in_progress', 'in_review', 'done', 'blocked'] },
      { name: 'due_date', label: 'Due date', kind: 'date' },
      { name: 'assignee', label: 'Assignee', kind: 'text' },
    ],
  }];
  ((state.g && state.g.catalog && state.g.catalog.types) || []).forEach(t => {
    fallback.push({
      key: t.key,
      title: t.title,
      fields: (t.fields || []).map(f => ({
        name: f.name,
        label: f.meaning || f.name,
        kind: f.type === 'enum' ? 'select' : f.type === 'date' || f.type === 'datetime' ? 'date' : f.type === 'boolean' ? 'boolean' : f.type === 'integer' || f.type === 'decimal' || f.type === 'money' ? 'number' : 'text',
        options: f.options || [],
      })),
    });
  });
  return fallback;
}

async function cvdOpenViewBuilder() {
  if (!cvdCanBuildView()) { notify('Viewers have read-only access and cannot create saved views.', true); return; }
  if (!state.cvd.builderCatalog) {
    try { state.cvd.builderCatalog = await api('/api/viewspecs/builder'); } catch (_) { state.cvd.builderCatalog = null; }
  }
  const types = cvdBuilderTypes();
  const first = types[0] || null;
  state.cvd.viewDraft = {
    name: '',
    type: first ? first.key : '',
    fields: first ? first.fields.slice(0, 4).map(f => f.name) : [],
    look: 'table',
    conds: [],
    preview: null,
  };
  state.cvd.error = '';
  state.cvd.busy = false;
  cvdRenderViewDrawer();
}

function cvdCompileViewSpec(d) {
  const types = cvdBuilderTypes();
  const t = types.find(x => x.key === d.type);
  if (!t) throw new Error('Choose what this view should show.');
  const name = String(d.name || '').trim();
  if (name.length < 2) throw new Error('Give the view a short name (at least 2 characters).');
  if (!d.fields.length) throw new Error('Tick at least one column to show.');
  const chosen = t.fields.filter(f => d.fields.includes(f.name));
  const item = { record_type: t.key, fields: chosen.map(f => ({ field: f.name })) };
  const readyConds = (d.conds || []).filter(c => c.field && (['empty', 'not_empty'].includes(c.op) || String(c.value || '').trim() !== ''));
  if (readyConds.length) {
    item.filter = {
      and: readyConds.map(c => ['empty', 'not_empty'].includes(c.op) ? { field: c.field, op: c.op } : { field: c.field, op: c.op, value: String(c.value).trim() }),
    };
  }
  const spec = {
    spec_version: 1,
    id: `mine.u${Number(state.user?.id || 0)}.${cvdSlug(name, 'view').slice(0, 26)}.${Date.now().toString(36).slice(-4)}`,
    name: name.slice(0, 80),
    primitive: d.look,
    source: { items: [item] },
    actions: ['open'],
  };
  if (d.look === 'board') {
    const col = chosen.find(f => f.kind === 'select') || chosen.find(f => /(status|stage)$/i.test(f.name));
    if (!col) throw new Error('A Board needs a status or stage column. Tick one, or switch to Table.');
    spec.group = { columns: { field: col.name } };
  }
  if (d.look === 'calendar') {
    const col = chosen.find(f => f.kind === 'date');
    if (!col) throw new Error('A Calendar needs a date column. Tick one, or switch to Table.');
    spec.layout = { date_field: col.name };
  }
  return spec;
}

function cvdRenderViewDrawer() {
  const d = state.cvd.viewDraft;
  if (!d || typeof openSenseDrawer !== 'function') return;
  const types = cvdBuilderTypes();
  const t = types.find(x => x.key === d.type) || null;
  const fieldsHtml = t ? t.fields.map(f =>
    `<label class="wf-check"><input type="checkbox" data-cvd-vf="field" value="${esc(f.name)}" ${d.fields.includes(f.name) ? 'checked' : ''}> ${esc(f.label || f.name)}</label>`
  ).join('') : '<p class="muted">Choose a record type above.</p>';

  const condRows = t ? (d.conds || []).map((c, idx) => `
    <div class="wf-row">
      <select class="form-input" data-cvd-vf="c-field" data-i="${idx}" aria-label="Filter field">${t.fields.map(f => `<option value="${esc(f.name)}"${f.name === c.field ? ' selected' : ''}>${esc(f.label || f.name)}</option>`).join('')}</select>
      <select class="form-input" data-cvd-vf="c-op" data-i="${idx}" aria-label="Condition">${CVD_OPS.map(([k, l]) => `<option value="${k}"${k === c.op ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>
      ${['empty', 'not_empty'].includes(c.op) ? '' : `<input class="form-input" data-cvd-vf="c-val" data-i="${idx}" value="${esc(c.value || '')}" placeholder="Value" aria-label="Filter value">`}
      <button type="button" class="btn btn-secondary btn-sm" data-cvd="v-del-cond" data-i="${idx}" aria-label="Remove filter">×</button>
    </div>`).join('') : '';

  const prevHtml = d.preview ? (d.preview.valid
    ? `<div class="wf-ok-box"><strong>Live preview on your data:</strong></div><div class="cvd-preview-box">${d.preview.shown && typeof vRender === 'function' ? vRender(d.preview.shown) : '<p class="muted">No matching records yet, but the view is valid.</p>'}</div>`
    : `<div class="wf-err-box">${(d.preview.errors || []).map(x => esc(x.message || x)).join('; ') || 'Could not preview view.'}</div>`) : '';

  const html = `<div class="wf-builder">
    <div class="wf-section">
      <div class="wf-section-title">Step 1 · What should this view show?</div>
      <label class="g-field"><span>View name *</span><input class="form-input" data-cvd-vf="name" value="${esc(d.name)}" maxlength="80" placeholder="e.g. Open High-Priority Site Issues"></label>
      <label class="g-field"><span>Record type</span><select class="form-input" data-cvd-vf="type">${types.map(x => `<option value="${esc(x.key)}"${x.key === d.type ? ' selected' : ''}>${esc(x.title)}</option>`).join('')}</select></label>
    </div>

    <div class="wf-section">
      <div class="wf-section-title">Step 2 · Columns, Filters &amp; Look</div>
      <div class="wf-checks-group">${fieldsHtml}</div>
      <div class="wf-section-head section-gap"><span class="muted">Optional filters</span><button type="button" class="btn btn-secondary btn-sm" data-cvd="v-add-cond">+ Add filter</button></div>
      <div class="wf-rows">${condRows}</div>
      <label class="g-field section-gap"><span>Show as</span>
        <select class="form-input" data-cvd-vf="look">
          <option value="table"${d.look === 'table' ? ' selected' : ''}>Table</option>
          <option value="board"${d.look === 'board' ? ' selected' : ''}>Board (Kanban)</option>
          <option value="calendar"${d.look === 'calendar' ? ' selected' : ''}>Calendar</option>
        </select>
      </label>
    </div>

    ${state.cvd.error ? `<div class="wf-err-box" role="alert">${esc(state.cvd.error)}</div>` : ''}
    ${prevHtml}

    <div class="wf-section">
      <div class="wf-section-title">Step 3 · Preview &amp; Save</div>
      <div class="row-actions">
        <button type="button" class="btn btn-secondary" data-cvd="v-preview" ${state.cvd.busy ? 'disabled' : ''}>Preview live</button>
        <button type="button" class="btn btn-primary" data-cvd="v-save" data-scope="user" ${state.cvd.busy ? 'disabled' : ''}>Save just for me</button>
        ${cvdCanShareView() ? `<button type="button" class="btn btn-primary" data-cvd="v-save" data-scope="system" ${state.cvd.busy ? 'disabled' : ''}>Propose for everyone</button>` : ''}
      </div>
    </div>
  </div>`;

  openSenseDrawer('New custom view', '3-step visual builder · Table, Board, or Calendar', html);
}

// ------------------------------------------------------------------ 3-Step Custom Dashboard Builder Drawer (Admin only)

async function cvdOpenDashboardBuilder(existingKey) {
  if (!isAdmin()) { notify('Only the Owner / Admin can create or edit studio dashboards.', true); return; }
  if (!state.g.catalog && typeof gLoad === 'function') {
    try { await gLoad(); } catch (_) {}
  }
  if (!state.cvd.loaded) {
    try { await cvdLoadAll(true); } catch (_) {}
  }
  const existing = existingKey ? (state.cvd.dashboards || []).find(d => d.key === existingKey) : null;
  state.cvd.dashDraft = existing ? {
    editingKey: existing.key,
    title: existing.title || existing.key,
    roles: [...(existing.roles || ['admin'])],
    tiles: (existing.tiles || []).map(t => ({ report: t.report, display: t.display?.kind || '' })),
  } : {
    editingKey: null,
    title: '',
    roles: ['admin'],
    tiles: [],
  };
  state.cvd.error = '';
  state.cvd.busy = false;
  cvdRenderDashDrawer();
}

function cvdRenderDashDrawer() {
  const d = state.cvd.dashDraft;
  if (!d || typeof openSenseDrawer !== 'function') return;
  const reports = (state.g && state.g.catalog && state.g.catalog.reports) || [];
  const repMap = Object.fromEntries(reports.map(r => [r.key, r.title]));

  const tileRows = d.tiles.length ? d.tiles.map((t, idx) => `
    <div class="wf-row">
      <div class="cvd-tile-name"><strong>${esc(repMap[t.report] || t.report)}</strong></div>
      <select class="form-input" data-cvd-df="tile-style" data-i="${idx}" aria-label="Tile display style">
        ${CVD_TILE_STYLES.map(([k, l]) => `<option value="${k}"${k === t.display ? ' selected' : ''}>${esc(l)}</option>`).join('')}
      </select>
      ${idx > 0 ? `<button type="button" class="btn btn-secondary btn-sm" data-cvd="d-up" data-i="${idx}" aria-label="Move tile up">↑</button>` : ''}
      ${idx < d.tiles.length - 1 ? `<button type="button" class="btn btn-secondary btn-sm" data-cvd="d-down" data-i="${idx}" aria-label="Move tile down">↓</button>` : ''}
      <button type="button" class="btn btn-secondary btn-sm" data-cvd="d-del" data-i="${idx}" aria-label="Remove tile">×</button>
    </div>`).join('')
    : '<p class="muted">No tiles selected yet. Pick one or more reports below.</p>';

  const addable = reports.filter(r => !d.tiles.some(t => t.report === r.key));
  const addPicker = reports.length
    ? (addable.length
      ? `<div class="row-actions">${addable.map(r => `<button type="button" class="btn btn-secondary btn-sm" data-cvd="d-add" data-report="${esc(r.key)}">+ ${esc(r.title)}</button>`).join('')}</div>`
      : '<p class="muted">All available reports are already on this dashboard.</p>')
    : `<p class="muted">No reports available yet. Install a Business Pack under <strong>Work → Business packs</strong> (or ask a question on <strong>Home → Dashboards</strong> and save it as a report).</p>`;

  const html = `<div class="wf-builder">
    <div class="wf-section">
      <div class="wf-section-title">Step 1 · Dashboard name &amp; who sees it</div>
      <label class="g-field"><span>Dashboard title *</span><input class="form-input" data-cvd-df="title" value="${esc(d.title)}" maxlength="120" placeholder="e.g. Studio Owner Dashboard"></label>
      <div class="wf-checks-group">
        <span class="muted">Audience roles:</span>
        ${CVD_DASH_ROLES.map(([rk, rl]) => `<label class="wf-check"><input type="checkbox" data-cvd-df="role" value="${rk}" ${d.roles.includes(rk) ? 'checked' : ''}> ${esc(rl)}</label>`).join('')}
      </div>
    </div>

    <div class="wf-section">
      <div class="wf-section-title">Step 2 · Pick &amp; order tiles (${d.tiles.length}/12)</div>
      <div class="wf-rows">${tileRows}</div>
      <div class="w-sub section-gap">Add a report tile</div>
      ${addPicker}
    </div>

    ${state.cvd.error ? `<div class="wf-err-box" role="alert">${esc(state.cvd.error)}</div>` : ''}

    <div class="wf-section">
      <div class="wf-section-title">Step 3 · Propose dashboard</div>
      <p class="muted">Once approved, this dashboard appears automatically on <strong>Home → Dashboards</strong> for the selected roles.</p>
      <div class="row-actions">
        <button type="button" class="btn btn-primary" data-cvd="d-propose" ${state.cvd.busy ? 'disabled' : ''}>${d.editingKey ? 'Propose dashboard update' : 'Propose dashboard'}</button>
        <button type="button" class="btn btn-secondary" data-view="insights">Or ask a new chart question</button>
      </div>
    </div>
  </div>`;

  openSenseDrawer(
    d.editingKey ? `Edit dashboard: ${d.title}` : 'New custom dashboard',
    'Owner / Admin · choose audience roles and report tiles',
    html
  );
}

// ------------------------------------------------------------------ Events

document.addEventListener('input', e => {
  const vf = e.target.closest?.('[data-cvd-vf]');
  if (vf && state.cvd.viewDraft) {
    const f = vf.dataset.cvdVf, i = Number(vf.dataset.i);
    if (f === 'name') state.cvd.viewDraft.name = vf.value;
    else if (f === 'c-val' && state.cvd.viewDraft.conds[i]) state.cvd.viewDraft.conds[i].value = vf.value;
    state.cvd.error = '';
    return;
  }
  const df = e.target.closest?.('[data-cvd-df]');
  if (df && state.cvd.dashDraft && df.dataset.cvdDf === 'title') {
    state.cvd.dashDraft.title = df.value;
    state.cvd.error = '';
  }
});

document.addEventListener('change', e => {
  const vf = e.target.closest?.('[data-cvd-vf]');
  if (vf && state.cvd.viewDraft) {
    const d = state.cvd.viewDraft, f = vf.dataset.cvdVf, i = Number(vf.dataset.i);
    if (f === 'type') {
      d.type = vf.value;
      const t = cvdBuilderTypes().find(x => x.key === d.type);
      d.fields = t ? t.fields.slice(0, 4).map(x => x.name) : [];
      d.conds = []; d.preview = null;
      cvdRenderViewDrawer();
    } else if (f === 'field') {
      const set = new Set(d.fields);
      if (vf.checked) set.add(vf.value); else set.delete(vf.value);
      d.fields = [...set];
      d.preview = null;
    } else if (f === 'look') {
      d.look = vf.value; d.preview = null;
    } else if (f === 'c-field' && d.conds[i]) {
      d.conds[i].field = vf.value;
    } else if (f === 'c-op' && d.conds[i]) {
      d.conds[i].op = vf.value; cvdRenderViewDrawer();
    }
    return;
  }
  const df = e.target.closest?.('[data-cvd-df]');
  if (df && state.cvd.dashDraft) {
    const d = state.cvd.dashDraft, f = df.dataset.cvdDf, i = Number(df.dataset.i);
    if (f === 'role') {
      const set = new Set(d.roles);
      if (df.checked) set.add(df.value); else set.delete(df.value);
      d.roles = [...set];
    } else if (f === 'tile-style' && d.tiles[i]) {
      d.tiles[i].display = df.value;
    }
  }
});

document.addEventListener('click', async e => {
  const b = e.target.closest?.('[data-cvd]');
  if (!b) return;
  e.preventDefault();
  const act = b.dataset.cvd;
  try {
    if (act === 'new-view') { await cvdOpenViewBuilder(); return; }
    if (act === 'new-dash') { await cvdOpenDashboardBuilder(null); return; }
    if (act === 'edit-dash') { await cvdOpenDashboardBuilder(b.dataset.key); return; }
    if (act === 'open-view') {
      state.nw.openView = b.dataset.key;
      state.nw.views = null;
      switchView('savedviews');
      if (typeof fbRun === 'function') { await fbRun(b.dataset.key); $('nwOpened')?.scrollIntoView({block: 'start'}); }
      return;
    }
    if (act === 'use-tpl') {
      b.disabled = true;
      const r = await api(`/api/viewspecs/templates/${encodeURIComponent(b.dataset.key)}/propose`, {
        method: 'POST',
        body: JSON.stringify({ scope: b.dataset.scope || 'user' }),
      });
      if (r.auto_approved) {
        notify('View added.');
        state.cvd.loaded = false; state.nw.views = null;
        await cvdLoadAll(true);
      } else {
        notify(`Ticket #${r.ticket_id} opened for this view.`);
        if (typeof refresh === 'function') await refresh();
        if (typeof senseOfferImmediateReview === 'function' && r.ticket_id) {
          senseOfferImmediateReview(r.ticket_id, `Add view: ${b.dataset.key}`);
        }
      }
      return;
    }
    // View drawer actions
    const vd = state.cvd.viewDraft;
    if (act === 'v-add-cond' && vd) {
      const t = cvdBuilderTypes().find(x => x.key === vd.type);
      vd.conds.push({ field: t?.fields?.[0]?.name || '', op: 'eq', value: '' });
      cvdRenderViewDrawer(); return;
    }
    if (act === 'v-del-cond' && vd) {
      vd.conds.splice(Number(b.dataset.i), 1);
      cvdRenderViewDrawer(); return;
    }
    if (act === 'v-preview' && vd) {
      state.cvd.busy = true; state.cvd.error = ''; cvdRenderViewDrawer();
      try {
        const spec = cvdCompileViewSpec(vd);
        vd.preview = await api('/api/viewspecs/preview', { method: 'POST', body: JSON.stringify({ spec }) });
      } catch (err) {
        state.cvd.error = err.message || 'Could not preview view.';
      } finally {
        state.cvd.busy = false; cvdRenderViewDrawer();
      }
      return;
    }
    if (act === 'v-save' && vd) {
      const scope = b.dataset.scope || 'user';
      state.cvd.busy = true; state.cvd.error = ''; cvdRenderViewDrawer();
      try {
        const spec = cvdCompileViewSpec(vd);
        const r = await api('/api/viewspecs/propose', { method: 'POST', body: JSON.stringify({ kind: 'view_create', data: { spec, scope } }) });
        state.cvd.busy = false;
        if (r.auto_approved) {
          notify(`View "${spec.name}" saved for you.`);
          if (typeof closeSenseDrawer === 'function') closeSenseDrawer();
          state.cvd.loaded = false; state.nw.views = null;
          if (state.view === 'work') await cvdLoadAll(true);
          else if (typeof nwLoadViews === 'function') { await nwLoadViews(); render(); }
        } else {
          notify(`Ticket #${r.ticket_id} opened for view "${spec.name}".`);
          if (typeof refresh === 'function') await refresh();
          if (typeof senseOfferImmediateReview === 'function' && r.ticket_id) {
            senseOfferImmediateReview(r.ticket_id, `Create view: ${spec.name}`);
          }
        }
      } catch (err) {
        state.cvd.busy = false; state.cvd.error = err.message || 'Could not save view.';
        cvdRenderViewDrawer();
      }
      return;
    }
    // Dashboard drawer actions
    const dd = state.cvd.dashDraft;
    if (act === 'd-add' && dd) {
      if (dd.tiles.length >= 12) { state.cvd.error = 'A dashboard can hold up to 12 tiles.'; cvdRenderDashDrawer(); return; }
      dd.tiles.push({ report: b.dataset.report, display: '' });
      state.cvd.error = ''; cvdRenderDashDrawer(); return;
    }
    if (act === 'd-del' && dd) { dd.tiles.splice(Number(b.dataset.i), 1); cvdRenderDashDrawer(); return; }
    if (act === 'd-up' && dd) {
      const i = Number(b.dataset.i);
      if (i > 0) { const tmp = dd.tiles[i - 1]; dd.tiles[i - 1] = dd.tiles[i]; dd.tiles[i] = tmp; }
      cvdRenderDashDrawer(); return;
    }
    if (act === 'd-down' && dd) {
      const i = Number(b.dataset.i);
      if (i < dd.tiles.length - 1) { const tmp = dd.tiles[i + 1]; dd.tiles[i + 1] = dd.tiles[i]; dd.tiles[i] = tmp; }
      cvdRenderDashDrawer(); return;
    }
    if (act === 'd-propose' && dd) {
      const title = String(dd.title || '').trim();
      if (title.length < 2) { state.cvd.error = 'Give the dashboard a title.'; cvdRenderDashDrawer(); return; }
      if (!dd.roles.length) { state.cvd.error = 'Pick at least one audience role.'; cvdRenderDashDrawer(); return; }
      if (!dd.tiles.length) { state.cvd.error = 'Add at least one report tile.'; cvdRenderDashDrawer(); return; }
      state.cvd.busy = true; state.cvd.error = ''; cvdRenderDashDrawer();
      try {
        const key = dd.editingKey || cvdSlug(title, 'dash');
        const tiles = dd.tiles.map(t => t.display ? { report: t.report, display: { kind: t.display } } : { report: t.report });
        const data = { key, title, roles: dd.roles, tiles };
        const r = await api('/api/universal/proposals', {
          method: 'POST',
          body: JSON.stringify({ kind: 'metadata_dashboard', data, evidence: `Dashboard: ${title}` }),
        });
        state.cvd.busy = false;
        notify(`Ticket #${r.ticket_id} opened for dashboard "${title}".`);
        if (typeof refresh === 'function') await refresh();
        if (typeof senseOfferImmediateReview === 'function' && r.ticket_id) {
          senseOfferImmediateReview(r.ticket_id, `Dashboard: ${title}`);
        }
      } catch (err) {
        state.cvd.busy = false; state.cvd.error = err.message || 'Could not propose dashboard.';
        cvdRenderDashDrawer();
      }
      return;
    }
  } catch (err) {
    notify(err.message || 'Action failed.', true);
  }
});
