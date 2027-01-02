'use strict';
/* StudioOS v0.10.0 "Work": one generic screen for every universal type (made at runtime or
   installed from a business pack). Lists, a form built from the type's fields (with pickers for
   staff, tasks, projects, files and other records), a record page with its links in both
   directions and its history, reports, notices and business packs.
   Every change opens an approval ticket; nothing here writes business data directly.
   Loaded after app.js, chat.js, waiting.js, connectors.js, universal.js, chart.js. */

Object.assign(state, {g: {tab: 'records', catalog: null, type: null, list: null, q: '', projectFilter: '', record: null, form: null,
  options: {}, report: null, reportKey: null, reportSeq: 0, searchSeq: 0, notices: null, pack: null, customType: null}});

const gApi = (path, body) => api(path, body ? {method: 'POST', body: JSON.stringify(body)} : undefined);
const gType = key => (state.g.catalog?.types || []).find(t => t.key === key);
const gTitle = key => gType(key)?.title || (state.g.catalog?.system_types || []).find(s => s.key === key)?.title || key;

// Leave, attendance and time each have one place of record (send_checks.OWN_PLACE); here they can only be read.
const G_OWN_PLACE = {leave_request: ['People, Leave', 'leave'], attendance_entry: ['People, Attendance', 'attendance'], timesheet_entry: ['My time', 'mytime'],
  employee_profile: ['People', 'people']};
// "SOP run" stays SOP run inside a sentence; other titles start small.
const gLower = title => String(title || '').split(' ').map(word => /^[A-Z0-9]{2,}$/.test(word) ? word : word.toLowerCase()).join(' ');

async function gLoad() {
  state.g.catalog = await gApi('/api/graph/catalog');
  // Types that are only read here come last, so the page opens on one that can be used.
  state.g.catalog.types.sort((a, b) => Number(Boolean(G_OWN_PLACE[a.key])) - Number(Boolean(G_OWN_PLACE[b.key])));
  if (!state.g.type && state.g.catalog.types.length) state.g.type = state.g.catalog.types[0].key;
  if (!state.g.catalog.types.length && isAdmin() && state.g.tab === 'records') state.g.tab = 'packs';
}

async function gPropose(kind, data, evidence) {
  const r = await gApi('/api/universal/proposals', {kind, data, evidence});
  notify(`Ticket #${r.ticket_id} opened. Nothing is saved until it is approved.`);
  if (typeof refresh === 'function') await refresh();
  if (typeof senseOfferImmediateReview === 'function' && r.ticket_id) {
    senseOfferImmediateReview(r.ticket_id, evidence || 'Review change request');
  }
  return r;
}

// ------------------------------------------------------------------ views

function gTabs() {
  const canWf = roleIn('APPROVER_ROLES');
  const tabs = [['records', 'Records']]
    .concat(canWf ? [['workflows', 'Workflows']] : [])
    .concat([['viewsdash', 'Views & Dashboards'], ['notices', 'Notices']])
    .concat(isAdmin() ? [['packs', 'Business packs']] : []);
  return `<div class="g-tabs" role="tablist">${tabs.map(([k, l]) => `<button class="g-tab ${state.g.tab === k ? 'active' : ''}" data-g="tab" data-key="${k}" role="tab" aria-selected="${state.g.tab === k}">${esc(l)}</button>`).join('')}</div>`;
}

function gTypeChips() {
  const groups = {};
  state.g.catalog.types.forEach(t => { (groups[t.pack || 'other'] = groups[t.pack || 'other'] || []).push(t); });
  const packTitle = k => (state.g.catalog.packs.find(p => p.key === k) || {}).title || 'Other types';
  return Object.entries(groups).map(([k, ts]) => `<div class="g-chip-group"><div class="g-chip-label">${esc(packTitle(k))}</div>${ts.map(t =>
    `<button class="g-chip ${state.g.type === t.key ? 'active' : ''}" data-g="type" data-key="${esc(t.key)}">${esc(t.title)}</button>`).join('')}</div>`).join('');
}

function gRecordsTableHtml(t, l) {
  if (!l) return '<div class="loading">Loading…</div>';
  if (!l.records.length) return `<p class="muted g-pad">No ${esc(gLower(t.title))} records you can see${state.g.q ? ' match the search' : ''}.</p>`;
  return `<div class="w-table-wrap"><table class="w-table g-table"><thead><tr><th>${esc(t.title)}</th>${l.columns.slice(1).map(x => `<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${l.records.map(r =>
    `<tr><td><button class="cx-link" data-g="open" data-id="${Number(r.id)}">${esc(r.label)}</button></td>${r.cells.slice(1).map(x => `<td>${esc(dayText(x))}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` +
    (l.total > l.records.length ? `<div class="row-actions g-pad"><span class="muted">${Number(l.records.length)} of ${Number(l.total)} shown</span> <button type="button" class="btn btn-secondary btn-sm" data-g="more">Show more</button></div>` : '');
}

function gRecordsView() {
  const c = state.g.catalog;
  if (!c.types.length) {
    return `<section class="panel"><div class="panel-body"><div class="empty"><div class="empty-big">▦</div><h3>No record trackers set up yet</h3>
      <p class="muted">${isAdmin() ? 'Install a ready-made Business Pack (like Work management or People) or create a custom record type to start tracking work.' : 'Ask your Owner / Admin to install a Business Pack to start logging records here.'}</p>
      ${isAdmin() ? '<div class="row-actions wh-center-actions"><button type="button" class="btn btn-primary btn-sm" data-g="tab" data-key="packs">Open business packs</button><button type="button" class="btn btn-secondary btn-sm" data-g="new-custom-type">+ New custom record type</button></div>' : ''}
      </div></div></section>`;
  }
  const t = gType(state.g.type) || c.types[0];
  if (state.g.type !== t.key) state.g.type = t.key;
  if (state.g.record) return gRecordView();
  const l = state.g.list;
  const filteredList = l;
  const countText = filteredList ? `${Number(filteredList.total)} record${filteredList.total === 1 ? '' : 's'}` : '';
  const canWrite = state.user?.role !== 'viewer';
  const projOpts = `<option value="">All projects</option>` + (state.projects || []).map(p =>
    `<option value="${Number(p.id)}"${String(p.id) === String(state.g.projectFilter) ? ' selected' : ''}>${esc(p.name)}</option>`
  ).join('');
  return gChips() + `<section class="panel"><div class="panel-head"><div><div class="panel-title">${esc(t.title)}</div><div class="panel-sub">${esc(t.description || '')} <span id="gRecordsCount">${esc(countText)}</span></div></div>
    <div class="row-actions">${G_OWN_PLACE[t.key] ? `<span class="muted">Older entries only. New ones are made in ${esc(G_OWN_PLACE[t.key][0])}.</span> <button type="button" class="btn btn-primary btn-sm" data-view="${G_OWN_PLACE[t.key][1]}">Open ${esc(G_OWN_PLACE[t.key][0])}</button>` : canWrite ? `<button class="btn btn-primary btn-sm" data-g="new">+ New ${esc(gLower(t.title))}</button>` : pill('Read-only')}</div></div>
    <div class="g-search wh-filter-bar"><input class="form-input" id="gSearch" placeholder="Search ${esc(gLower(t.title))}…" value="${esc(state.g.q)}" aria-label="Search"><select class="form-input wh-proj-select" id="gProjFilter" aria-label="Filter by project">${projOpts}</select></div>
    <div id="gRecordsBody">${gRecordsTableHtml(t, filteredList)}</div>
    <p class="muted g-pad">Reviewed by: ${esc(t.approver_roles.map(roleDisplayLabel).join(', '))}. Tip: you can also log one in Ask Sensy, e.g. “${esc(gExample(t))}”.</p></section>`;
}
function gChips() { return `<div class="g-chips">${gTypeChips()}</div>`; }
function gExample(t) {
  const ex = {timesheet_entry: 'Timesheet: Ravi 6 hours on drawings yesterday', work_issue: 'Issue: glass partition delayed; owner: Asha; severity: high',
    attendance_entry: 'Attendance: Asha present today', leave_request: 'Leave request: Ravi casual leave 20 Nov to 21 Nov',
    sop: 'SOP: site handover checklist', meeting_note: 'Meeting note: client approved the kitchen layout'}[t.key];
  return ex || `${t.title}: …`;
}

function gValueCell(v) {
  if (v.type === 'reference' && v.raw && v.target === 'system.document') return `<a class="cx-link" href="/api/documents/${Number(v.raw)}/file" download>${esc(v.display || 'Download document')}</a>`;
  if (v.type === 'reference' && v.raw && v.target && !v.target.startsWith('system.')) return `<button class="cx-link" data-g="open" data-id="${Number(v.raw)}">${esc(v.display)}</button>`;
  return esc(v.type === 'date' ? dayText(v.display) || '—' : v.display || '—');
}

function gRecordView() {
  const r = state.g.record;
  const vals = r.values.map(v => `<div class="g-kv"><div class="g-k">${esc(v.label)}</div><div class="g-v">${gValueCell(v)}</div></div>`).join('');
  const formulas = (r.formulas || []).map(f => `<div class="g-kv"><div class="g-k">${esc(f.title)} <small class="muted">formula</small></div><div class="g-v">${f.amount === null ? '<span class="muted">Cannot be worked out yet</span>' : (f.output === 'money' ? esc(f.currency || 'INR') + ' ' : '') + esc(f.amount.includes('.') && f.output !== 'money' ? f.amount.replace(/\.?0+$/, '') : f.amount)}</div></div>`).join('');
  const canWrite = state.user?.role !== 'viewer';
  const out = r.outgoing.map(g => `<div class="g-links"><div class="g-links-head"><strong>${esc(g.label)}</strong> <small class="muted">→ ${esc(g.target_title)}</small>
      ${canWrite && (g.cardinality === 'many' || !g.items.length) ? `<button class="btn btn-secondary btn-sm" data-g="link-add" data-rel="${esc(g.relation)}" data-target="${esc(g.target_type)}">Link</button>` : ''}</div>
      ${g.items.length ? `<ul class="g-link-list">${g.items.map(i => `<li>${i.is_record ? `<button class="cx-link" data-g="open" data-id="${Number(i.id)}">${esc(i.label)}</button>` : esc(i.label)}${canWrite ? ` <button class="g-x" data-g="link-remove" data-edge="${Number(i.edge_id)}" aria-label="Remove link to ${esc(i.label)}">Remove</button>` : ''}</li>`).join('')}</ul>` : '<p class="muted">None yet.</p>'}
      <div class="g-picker" id="gPick-${esc(g.relation)}"></div></div>`).join('');
  const inc = r.incoming.map(g => `<div class="g-links"><div class="g-links-head"><strong>${esc(g.label)}</strong> <small class="muted">${esc(g.source_title)}</small>
      ${canWrite ? `<button class="btn btn-secondary btn-sm" data-g="new-linked" data-type="${esc(g.source_type)}" data-rel="${esc(g.relation)}">+ Add</button>` : ''}</div>
      ${g.items.length ? `<ol class="g-link-list">${g.items.map(i => `<li><button class="cx-link" data-g="open" data-id="${Number(i.id)}">${esc(i.label)}</button></li>`).join('')}</ol>` : '<p class="muted">None yet.</p>'}</div>`).join('');
  const hist = r.history.slice().reverse().map(h => `<li><strong>${Number(h.version) === 1 ? 'Made' : 'Changed'}</strong> by ${esc(h.actor || 'StudioOS')}${h.at ? ' · ' + esc(time(h.at)) : ''} · request <button class="cx-link" data-action="open-ticket" data-id="${Number(h.ticket_id)}">#${Number(h.ticket_id)}</button>${
    Number(h.version) > 1 && h.changes?.length ? `<ul>${h.changes.map(c => `<li>${esc(c.label)}: ${esc(c.from || 'empty')} → ${esc(c.to || 'empty')}</li>`).join('')}</ul>` : ''}</li>`).join('');
  const act = (u, words) => `<button type="button" class="btn btn-secondary btn-sm" data-u="${u}" data-id="${Number(r.id)}">${words}</button>`;
  return `<section class="panel"><div class="panel-head"><div><button class="cx-link" data-g="back">← ${esc(r.type_title)}</button><div class="panel-title">${esc(r.label)}</div>
      <div class="panel-sub">${esc(r.type_title)}${r.project ? ' · ' + esc(r.project) : ' · company-wide'} · version ${Number(r.current_version)}</div></div>
      <div class="row-actions">${r.locked ? pill('Locked', 'warn') : ''}${r.can_change ? '<button class="btn btn-secondary btn-sm" data-g="edit">Edit</button>' : ''}${canWrite ? '<button class="btn btn-secondary btn-sm" data-g="copy">Copy</button>' : ''}${r.can_change ? act('merge-record', 'Merge with another') + act('delete-record', 'Remove') : ''}</div></div>
    ${canWrite && r.why_not ? `<p class="muted g-pad">${esc(r.why_not)}</p>` : ''}<div class="panel-body g-values">${vals}${formulas}</div></section>
    <section class="panel section-gap"><div class="panel-head"><div class="panel-title">Comments, follow and private note</div></div><div class="panel-body" id="uTalk-${Number(r.id)}" data-type="${esc(r.type_key)}"><p class="muted">Loading…</p></div></section>
    ${out || inc ? `<section class="panel section-gap"><div class="panel-head"><div class="panel-title">Links</div></div><div class="panel-body">${out}${inc}</div></section>` : ''}
    <section class="panel section-gap"><div class="panel-head"><div class="panel-title">History</div><div class="panel-sub">Every change was an approved change request.</div></div><div class="panel-body"><ul class="cx-notes">${hist}</ul></div></section>`;
}

function gToDateTimeLocal(v) {
  if (!v) return '';
  const s = String(v).trim();
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(s)) return s;
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s.slice(0, 16);
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function gInput(f, value) {
  const name = `g-${esc(f.name)}`, req = f.required ? ' required' : '', label = `${esc(f.meaning || f.name)}${f.required ? ' *' : ''}`;
  const v = value ?? '';
  let input;
  if (f.type === 'enum') {
    const retired = v && !f.options.includes(v) && (f.retired_options || []).includes(v);
    const retiredOpt = retired ? `<option value="${esc(v)}" selected>${esc(v)} (retired)</option>` : '';
    input = `<select class="form-input" name="${name}"${req}><option value="">Choose…</option>${retiredOpt}${f.options.map(o => `<option value="${esc(o)}" ${o === v ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  }
  else if (f.type === 'boolean') input = `<select class="form-input" name="${name}"${req}><option value="">—</option><option value="true" ${v === true ? 'selected' : ''}>Yes</option><option value="false" ${v === false ? 'selected' : ''}>No</option></select>`;
  else if (f.type === 'reference') input = `<select class="form-input" name="${name}" data-target="${esc(f.target)}" data-value="${esc(v)}"${req}><option value="">Loading ${esc(f.target_title || '')}…</option></select>`;
  else if (f.type === 'date') input = `<input class="form-input" type="date" name="${name}" value="${esc(v)}"${req}>`;
  else if (f.type === 'integer') input = `<input class="form-input" inputmode="numeric" pattern="-?[0-9]*" name="${name}" value="${esc(v)}"${req}>`;
  else if (f.type === 'decimal') input = `<input class="form-input" inputmode="decimal" name="${name}" value="${esc(v)}"${req}>`;
  else if (f.type === 'money') input = `<input class="form-input" inputmode="decimal" name="${name}" placeholder="₹" value="${esc(v?.amount ?? '')}"${req}>`;
  else if (f.type === 'quantity') input = `<span class="g-qty"><input class="form-input" inputmode="decimal" name="${name}" value="${esc(v?.value ?? '')}"${req}><select class="form-input" name="${name}-unit">${f.units.map(u => `<option ${u === v?.unit ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select></span>`;
  else if (f.type === 'datetime') input = `<input class="form-input" type="datetime-local" name="${name}" value="${esc(gToDateTimeLocal(v))}"${req}>`;
  else input = `<textarea class="form-input" rows="2" name="${name}"${req}>${esc(v)}</textarea>`;
  return `<label class="g-field"><span>${label}</span>${input}</label>`;
}

function gFormBodyHtml() {
  const f = state.g.form, t = gType(f.type);
  const projects = (state.projects || []).map(p => `<option value="${Number(p.id)}" ${Number(p.id) === f.project_id ? 'selected' : ''}>${esc(p.name)}</option>`).join('');
  return `<form class="g-form" id="gForm"><label class="g-field"><span>Project</span><select class="form-input" name="g-project" ${f.record ? 'disabled' : ''}><option value="">Not project-related (company-wide)</option>${projects}</select></label>
    ${t.fields.map(x => gInput(x, f.values[x.name])).join('')}
    <div class="g-actions row-actions"><button class="btn btn-primary" type="submit">${f.record ? 'Propose changes' : 'Propose ' + esc(gLower(t.title))}</button><button class="btn btn-secondary" type="button" data-g="cancel">Cancel</button></div></form>`;
}

function gOpenFormDrawer() {
  const f = state.g.form, t = f ? gType(f.type) : null;
  if (!f || !t) return;
  if (typeof openSenseDrawer === 'function') {
    openSenseDrawer(
      `${f.record ? 'Edit' : 'New'} ${gLower(t.title)}`,
      `${f.link ? 'Linked to ' + f.link.label + ' · ' : ''}Opens a change request; saved after approval.`,
      gFormBodyHtml()
    );
    gFillPickers();
  } else {
    render();
  }
}


function gReportsView() {
  const reps = state.g.catalog.reports;
  if (!reps.length) return '<div class="empty"><div class="empty-big">▤</div>No reports yet. Business packs bring their own.</div>';
  const list = `<div class="g-chips">${reps.map(r => `<button class="g-chip ${state.g.reportKey === r.key ? 'active' : ''}" data-g="report" data-key="${esc(r.key)}">${esc(r.title)}</button>`).join('')}</div>`;
  const r = state.g.report;
  if (!r) return list + (state.g.reportKey ? '<div class="loading" role="status">Loading report…</div>' : '<p class="muted g-pad">Choose a report. Figures include only records you are allowed to see.</p>');
  const body = r.mode === 'grouped'
    ? `<table class="w-table"><thead><tr>${r.group_labels.map(x => `<th>${esc(x)}</th>`).join('')}${r.measure_labels.map(x => `<th class="b-num">${esc(x)}</th>`).join('')}</tr></thead><tbody>${r.rows.map(x =>
      `<tr>${x.group.map(g => `<td>${esc(g)}</td>`).join('')}${x.values.map(v => `<td class="b-num">${esc(v)}</td>`).join('')}</tr>`).join('') || `<tr><td colspan="${r.group_labels.length + r.measure_labels.length}">Nothing matches.</td></tr>`}</tbody></table>`
    : `<table class="w-table"><thead><tr>${r.column_labels.map(x => `<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${r.rows.map(x =>
      `<tr>${x.cells.map((c, i) => `<td>${i === 0 && x.record_id ? `<button class="cx-link" data-g="open" data-id="${Number(x.record_id)}">${esc(c)}</button>` : esc(c)}</td>`).join('')}</tr>`).join('') || `<tr><td colspan="${r.column_labels.length}">Nothing matches.</td></tr>`}</tbody></table>`;
  return list + `<section class="panel"><div class="panel-head"><div><div class="panel-title">${esc(r.title)}</div><div class="panel-sub">${Number(r.matched)} of ${Number(r.scanned)} records · as of ${esc(r.as_of)}</div></div>
    <a class="btn btn-secondary btn-sm" href="/api/graph/reports/${encodeURIComponent(r.key)}/export.csv">CSV</a></div><div class="w-table-wrap">${body}</div></section>`;
}

function gNoticesView() {
  const n = state.g.notices;
  if (!n) return '<div class="loading">Loading…</div>';
  if (!n.length) return '<div class="empty"><div class="empty-big">✓</div>No notices from your own kinds of records. Everything else that needs you is under the bell at the top.</div>';
  return `<p class="muted">Notices from your own kinds of records. Everything else that needs you is under the bell at the top.</p><section class="panel"><div class="panel-body w-list">${n.map(x => `<article class="w-card"><div class="w-head"><strong>${esc(x.message)}</strong> ${x.for_me ? pill('For you', 'warn') : ''}</div>
    <small class="muted">${esc(x.type_title)} · <button class="cx-link" data-g="open" data-id="${Number(x.record_id)}">${esc(x.record)}</button> · ${esc((x.at || '').slice(0, 10))}</small></article>`).join('')}</div></section>`;
}

function gPacksView() {
  const c = state.g.catalog;
  const guide = `<div class="wh-role-banner">
    <div><strong>Add a kind of record</strong>
    <div class="muted">Install a ready-made pack, or make your own record type.</div></div>
    <button type="button" class="btn btn-primary btn-sm" data-g="new-custom-type">+ New custom record type</button>
  </div>`;
  const packs = c.packs.map(p => {
    const firstType = (c.types || []).find(t => t.pack === p.key);
    const pills = (p.type_titles || []).map(title => `<span class="wh-content-pill">${esc(title)}</span>`).join('');
    return `<article class="w-card g-pack">
      <div class="w-head">
        <div><strong>${esc(p.title)}</strong> ${p.installed_version ? pill('Installed v' + p.installed_version, 'good') : pill('Available')}</div>
        <div class="row-actions">
          ${p.installed_version && firstType ? `<button type="button" class="btn btn-secondary btn-sm" data-g="open-pack-records" data-type="${esc(firstType.key)}">Open records</button>` : ''}
          ${p.installed_version ? '' : p.pending_ticket_id
    ? `<button type="button" class="btn btn-secondary btn-sm" data-g="review-pack" data-ticket="${Number(p.pending_ticket_id)}">Pending approval (#${Number(p.pending_ticket_id)})</button>`
    : `<button type="button" class="btn btn-primary btn-sm" data-g="install" data-key="${esc(p.key)}" data-version="${Number(p.version)}" data-sha="${esc(p.sha256)}">Propose install</button>`}
        </div>
      </div>
      <div class="wh-pill-row">${pills}</div>
      <details class="wh-pack-preview">
        <summary>More about this pack</summary>
        <p class="muted">${esc(p.description)}</p>
        <p class="muted">${Number(p.type_titles.length)} record types, ${Number(p.contents.relations)} links, ${Number(p.contents.reports)} reports and ${Number(p.contents.workflows)} automatic alerts. Nothing is added until the change request is approved.</p>
      </details>
    </article>`;
  }).join('');
  const legacy = c.legacy_types.length ? `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Types made in chat</div><div class="panel-sub">Bring them here so they can be linked and reported on. Their records are not changed.</div></div></div><div class="panel-body">${c.legacy_types.map(t =>
    `<div class="ck-row"><span>${esc(t.title)}</span><button class="btn btn-secondary btn-sm" data-g="adopt" data-key="${esc(t.key)}">Propose</button></div>`).join('')}</div></section>` : '';
  return guide + `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">Ready-made packs</div><div class="panel-sub">Each install is one change request.</div></div></div><div class="panel-body w-list">${packs}</div></section>${legacy}`;
}

function gOpenCustomTypeDrawer() {
  if (!isAdmin()) { notify('Only the Owner / Admin can create custom record types.', true); return; }
  state.g.customType = {
    title: '',
    description: '',
    approver_roles: ['manager'],
    fields: [
      { label: 'Title', type: 'text', required: true, options: '' },
      { label: 'Stage', type: 'enum', required: true, options: 'Open, In review, Approved, Closed' },
    ],
    error: '',
    busy: false,
  };
  gRenderCustomTypeDrawer();
}

function gRenderCustomTypeDrawer() {
  const ct = state.g.customType;
  if (!ct || typeof openSenseDrawer !== 'function') return;
  const typeOpts = [
    ['text', 'Text'],
    ['date', 'Date'],
    ['integer', 'Whole number'],
    ['decimal', 'Decimal'],
    ['money', 'Money (₹)'],
    ['enum', 'Dropdown'],
    ['boolean', 'Yes / No'],
    ['reference', 'Staff member'],
  ];
  const rows = ct.fields.map((f, idx) => `
    <div class="wf-trans-card">
      <div class="wf-row">
        <input class="form-input" data-gct-f="label" data-i="${idx}" value="${esc(f.label)}" placeholder="Field name (e.g. Sample code)" aria-label="Field name">
        <select class="form-input" data-gct-f="type" data-i="${idx}" aria-label="Field type">${typeOpts.map(([k, l]) => `<option value="${k}"${k === f.type ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>
        <label class="wf-check"><input type="checkbox" data-gct-f="req" data-i="${idx}" ${f.required ? 'checked' : ''}> Required</label>
        ${ct.fields.length > 1 ? `<button type="button" class="btn btn-secondary btn-sm" data-g="ct-del" data-i="${idx}" aria-label="Remove field">×</button>` : ''}
      </div>
      ${f.type === 'enum' ? `<input class="form-input" data-gct-f="options" data-i="${idx}" value="${esc(f.options || '')}" placeholder="Dropdown choices, comma-separated (e.g. Pending, Approved, Rejected)" aria-label="Dropdown choices">` : ''}
    </div>`).join('');

  const html = `<div class="wf-builder">
    <div class="wf-section">
      <div class="wf-section-title">Step 1 · Tracker name</div>
      <label class="g-field"><span>Name *</span><input class="form-input" data-gct-f="title" value="${esc(ct.title)}" maxlength="80" placeholder="e.g. Material Sample"></label>
      <label class="g-field"><span>Short description</span><input class="form-input" data-gct-f="desc" value="${esc(ct.description)}" maxlength="200" placeholder="What does your team track here?"></label>
    </div>
    <div class="wf-section">
      <div class="wf-section-head"><div class="wf-section-title">Step 2 · Fields</div><button type="button" class="btn btn-secondary btn-sm" data-g="ct-add">+ Add field</button></div>
      <div class="wf-trans-list">${rows}</div>
    </div>
    ${ct.error ? `<div class="wf-err-box" role="alert">${esc(ct.error)}</div>` : ''}
    <div class="wf-section">
      <div class="wf-section-title">Step 3 · Propose custom tracker</div>
      <p class="muted">Saved as metadata in StudioOS once approved — no database migration needed.</p>
      <button type="button" class="btn btn-primary" data-g="ct-propose" ${ct.busy ? 'disabled' : ''}>Propose record type</button>
    </div>
  </div>`;
  openSenseDrawer('New custom record type', 'Owner or Admin · saved after a change request is approved', html);
}

function workView() {
  const intro = 'Studio records, their approval steps and dashboards.';
  if (!state.g.catalog) {
    if (loadFailed.has('work')) return head('Records and workflows', intro) + loadFailedBox();
    gLoad().then(() => gRefresh()).catch(err => loadFailure('work', err));
    return head('Records and workflows', intro) + '<div class="loading">Loading…</div>';
  }
  const tab = state.g.tab;
  const body = tab === 'viewsdash' && typeof cvdTabView === 'function' ? cvdTabView()
    : tab === 'reports' ? gReportsView()
    : tab === 'notices' ? gNoticesView()
    : tab === 'packs' && isAdmin() ? gPacksView()
    : gRecordsView();
  return head('Records and workflows', intro) + gTabs() + body;
}

// ------------------------------------------------------------------ data

const gListPath = () => `/api/graph/records/${encodeURIComponent(state.g.type)}?q=${encodeURIComponent(state.g.q)}${state.g.projectFilter ? '&project_id=' + Number(state.g.projectFilter) : ''}`;
async function gRefresh() {
  const g = state.g;
  if (g.tab === 'records' && g.type && !g.record && !g.form) {
    g.list = await gApi(gListPath());
  }
  if (g.tab === 'notices') g.notices = (await gApi('/api/graph/notices')).notices;
  render();
  if (g.form) gFillPickers();
}

async function gFillPickers() {
  const form = document.querySelector('#gForm');
  if (!form) return;
  const pid = Number(form.querySelector('[name="g-project"]')?.value || 0) || '';
  const generation = state.g.pickerGeneration = (state.g.pickerGeneration || 0) + 1;
  for (const sel of form.querySelectorAll('select[data-target]')) {
    const key = sel.dataset.target + '|' + pid;
    let options;
    try {
      options = state.g.options[key] || await gApi(`/api/graph/targets/${encodeURIComponent(sel.dataset.target)}${pid ? '?project_id=' + pid : ''}`);
      state.g.options[key] = options;
    } catch (err) { options = []; }
    // A response for an older form/project must never replace current choices.
    if (!form.isConnected || document.querySelector('#gForm') !== form ||
        (Number(form.querySelector('[name="g-project"]')?.value || 0) || '') !== pid) return;
    if (generation < Number(sel.dataset.pickerApplied || 0)) continue;
    // The person may have chosen while another picker was loading. Keep that
    // choice only if it is still among the authorized options for this project.
    const want = sel.value || sel.dataset.value;
    sel.innerHTML = `<option value="">Choose…</option>` + options.map(o => `<option value="${Number(o.id)}" ${String(o.id) === want ? 'selected' : ''}>${esc(o.label)}${o.detail ? ' · ' + esc(o.detail) : ''}</option>`).join('');
    sel.dataset.pickerApplied = String(generation);
  }
}

async function gOpen(id) {
  state.g.record = await gApi('/api/graph/record/' + Number(id));
  state.g.type = state.g.record.type_key; state.g.form = null; state.g.tab = 'records';
  render(); window.scrollTo(0, 0);
}

/* The record to keep, its empty boxes filled from the other one, in the ordinary edit form. */
async function gMerge(key, from, into) {
  const [other, keep] = await Promise.all([from, into].map(id => api(`/api/universal/records/${encodeURIComponent(key)}/${id}`)));
  await gOpen(into);
  state.g.form = {type: key, record: state.g.record, project_id: keep.project_id, values: uMergedValues(keep.values, other.values)};
  gOpenFormDrawer();
  notify(`“${keep.label}” with its empty boxes filled from “${other.label}”. Check it and send it. After approval, remove “${other.label}” yourself.`);
}

function gReadForm(form, t) {
  const fd = new FormData(form), values = {};
  for (const f of t.fields) {
    const raw = String(fd.get('g-' + f.name) ?? '').trim();
    if (!raw) { if (f.required) throw new Error(`${f.meaning || f.name} is required`); continue; }
    if (f.type === 'integer') { if (!/^-?\d+$/.test(raw)) throw new Error(`${f.meaning || f.name}: whole number`); values[f.name] = Number(raw); }
    else if (f.type === 'reference') values[f.name] = Number(raw);
    else if (f.type === 'boolean') values[f.name] = raw === 'true';
    else if (f.type === 'money') values[f.name] = {amount: raw.replace(/[₹,\s]/g, ''), currency: 'INR'};
    else if (f.type === 'quantity') values[f.name] = {value: raw, unit: fd.get('g-' + f.name + '-unit')};
    else if (f.type === 'datetime') values[f.name] = new Date(raw).toISOString();
    else values[f.name] = raw;
  }
  return values;
}

// ------------------------------------------------------------------ events

const _gRender = render;
render = function () {
  if (state.view === 'automations' && navCanOpen('automations') && wfCanManage()) {
    updateIdentity();
    $('mainContent').innerHTML = (state.opsFromRecords ? '<button type="button" class="btn btn-secondary btn-sm" data-view="work">← Records and workflows</button>' : '') +
      head('Automations', 'Set up repeatable work and review running tasks.') + operationsHub();
    $('breadcrumb').textContent = 'Automations';
    return;
  }
  if (state.view === 'work') {
    document.body.classList.remove('chat-mode');   // v0.11.0: coming from the chat, the page must scroll again
    updateIdentity();
    $('mainContent').innerHTML = workView();
    $('breadcrumb').textContent = 'Records and workflows';
    document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === state.view));
    if (state.g.form) gFillPickers();
    if (state.g.record && state.g.tab === 'records' && typeof uShowComments === 'function') uShowComments(Number(state.g.record.id)).catch(err => notify(err.message, true));
    return;
  }
  _gRender();
};

let gSearchTimer = null;
function gKeepForm() {
  const draft=state.g.form,form=document.querySelector('#gForm');
  if(!draft||!form)return;
  draft.project_id=Number(form.querySelector('[name="g-project"]')?.value||0)||null;
  for(const field of gType(draft.type).fields){
    const input=form.elements.namedItem('g-'+field.name);if(!input)continue;
    const value=input.value;
    if(input.dataset.target&&!input.dataset.pickerApplied&&value==='')continue;
    draft.values[field.name]=field.type==='boolean'?(value===''?null:value==='true'):
      field.type==='money'?{amount:value}:field.type==='quantity'?{value,unit:form.elements.namedItem('g-'+field.name+'-unit')?.value}:value;
  }
}

document.addEventListener('input', e => {
  const gct = e.target.closest?.('[data-gct-f]');
  if (gct && state.g.customType) {
    const f = gct.dataset.gctF, i = Number(gct.dataset.i);
    if (f === 'title') state.g.customType.title = gct.value;
    else if (f === 'desc') state.g.customType.description = gct.value;
    else if (f === 'label' && state.g.customType.fields[i]) state.g.customType.fields[i].label = gct.value;
    else if (f === 'options' && state.g.customType.fields[i]) state.g.customType.fields[i].options = gct.value;
    state.g.customType.error = '';
    return;
  }
  if(e.target.closest('#gForm')){gKeepForm();return;}
  if (e.target.id !== 'gSearch') return;
  state.g.q = e.target.value;
  clearTimeout(gSearchTimer);
  const seq = state.g.searchSeq = (state.g.searchSeq || 0) + 1;
  gSearchTimer = setTimeout(async () => {
    const g = state.g;
    if (g.tab !== 'records' || !g.type || g.record || g.form) return;
    try {
      const res = await gApi(gListPath());
      if (g.searchSeq !== seq || state.view !== 'work') return;
      g.list = res;
      const body = document.getElementById('gRecordsBody');
      const cnt = document.getElementById('gRecordsCount');
      const t = gType(g.type);
      if (body && t) {
        body.innerHTML = gRecordsTableHtml(t, res);
        if (cnt) cnt.textContent = `${Number(res.total)} record${res.total === 1 ? '' : 's'}`;
      } else {
        render();
      }
    } catch (err) {
      if (g.searchSeq === seq) notify(err.message, true);
    }
  }, 300);
});
document.addEventListener('change', e => {
  if (e.target.id === 'gProjFilter') { state.g.projectFilter = e.target.value; gRefresh().catch(err => notify(err.message, true)); return; }
  const gct = e.target.closest?.('[data-gct-f]');
  if (gct && state.g.customType) {
    const f = gct.dataset.gctF, i = Number(gct.dataset.i);
    if (f === 'type' && state.g.customType.fields[i]) { state.g.customType.fields[i].type = gct.value; gRenderCustomTypeDrawer(); }
    else if (f === 'req' && state.g.customType.fields[i]) state.g.customType.fields[i].required = Boolean(gct.checked);
    return;
  }
  if(e.target.closest('#gForm'))gKeepForm();
  if (e.target.name === 'g-project' && e.target.closest('#gForm')) gFillPickers();
});

document.addEventListener('click', async e => {
  if (e.target.closest('[data-view="work"]')) { state.g.catalog = null; state.g.record = null; state.g.form = null; state.g.list = null; state.wf && (state.wf.list = null); state.cvd && (state.cvd.loaded = false); return; }
  const b = e.target.closest('[data-g]');
  if (!b) return;
  e.preventDefault();
  const g = state.g, a = b.dataset.g;
  try {
    if (a === 'tab' && b.dataset.key === 'workflows' && navCanOpen('automations')) {
      state.opsMode = 'tasks';
      state.opsFromRecords = true;
      switchView('automations');
      return;
    }
    if (a === 'tab') { g.tab = b.dataset.key; g.record = null; g.form = null; await gRefresh(); return; }
    if (a === 'type') { g.type = b.dataset.key; g.record = null; g.form = null; g.q = ''; g.list = null; render(); await gRefresh(); return; }
    if (a === 'open-pack-records') { g.tab = 'records'; g.type = b.dataset.type; g.record = null; g.form = null; g.list = null; await gRefresh(); return; }
    if (a === 'open') { await gOpen(b.dataset.id); return; }
    if (a === 'back') { g.record = null; g.list = null; render(); await gRefresh(); return; }
    if (a === 'cancel') { g.form = null; if (typeof closeSenseDrawer === 'function') closeSenseDrawer(); render(); if (!g.record) await gRefresh(); return; }
    if (a === 'new') { g.form = {type: g.type, values: {}, project_id: g.projectFilter ? Number(g.projectFilter) : null}; gOpenFormDrawer(); return; }
    if (a === 'edit') {
      const r = g.record;
      g.form = {type: r.type_key, record: r, project_id: r.project_id, values: Object.fromEntries(r.values.filter(v => v.raw !== null && v.raw !== undefined).map(v => [v.name, v.raw]))};
      gOpenFormDrawer(); return;
    }
    if (a === 'copy') {
      const r = g.record;
      g.form = {type: r.type_key, project_id: r.project_id, values: Object.fromEntries(r.values.filter(v => v.raw !== null && v.raw !== undefined).map(v => [v.name, v.raw]))};
      gOpenFormDrawer(); return;
    }
    if (a === 'more') {
      const next = await gApi(`/api/graph/records/${encodeURIComponent(g.type)}?q=${encodeURIComponent(g.q)}&offset=${g.list.records.length}${g.projectFilter ? '&project_id=' + Number(g.projectFilter) : ''}`);
      g.list = {...next, records: g.list.records.concat(next.records)}; render(); return;
    }
    if (a === 'new-linked') {
      const r = g.record;
      g.form = {type: b.dataset.type, values: {}, project_id: r.project_id, link: {relation: b.dataset.rel, target_id: r.id, label: r.label}};
      gOpenFormDrawer(); return;
    }
    if (a === 'new-custom-type') { gOpenCustomTypeDrawer(); return; }
    if (a === 'ct-add' && g.customType) { g.customType.fields.push({label: '', type: 'text', required: false, options: ''}); gRenderCustomTypeDrawer(); return; }
    if (a === 'ct-del' && g.customType) { g.customType.fields.splice(Number(b.dataset.i), 1); gRenderCustomTypeDrawer(); return; }
    if (a === 'ct-propose' && g.customType) {
      const ct = g.customType;
      const title = String(ct.title || '').trim();
      if (title.length < 2) { ct.error = 'Give your custom record type a short name.'; gRenderCustomTypeDrawer(); return; }
      const slug = s => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 48);
      const key = /^[a-z]/.test(slug(title)) && slug(title).length > 1 ? slug(title) : 'custom_' + (slug(title) || Date.now().toString(36).slice(-4));
      const fields = [];
      for (let i = 0; i < ct.fields.length; i++) {
        const f = ct.fields[i], lbl = String(f.label || '').trim();
        if (!lbl) { ct.error = `Field #${i + 1} needs a name.`; gRenderCustomTypeDrawer(); return; }
        const fname = /^[a-z]/.test(slug(lbl)) ? slug(lbl) : 'field_' + (i + 1);
        const def = { name: fname, type: f.type, required: Boolean(f.required), meaning: lbl };
        if (f.type === 'reference') def.target = 'system.user';
        if (f.type === 'enum') {
          const opts = String(f.options || '').split(',').map(x => x.trim()).filter(Boolean);
          if (opts.length < 2) { ct.error = `Dropdown field "${lbl}" needs at least 2 comma-separated choices.`; gRenderCustomTypeDrawer(); return; }
          def.options = opts;
        }
        fields.push(def);
      }
      ct.busy = true; ct.error = ''; gRenderCustomTypeDrawer();
      try {
        await gPropose('metadata_type', {
          key,
          title,
          description: String(ct.description || '').trim() || `Custom tracker for ${title}`,
          fields,
          approver_roles: ct.approver_roles,
          label_field: fields[0].name,
        }, `Create custom record type: ${title}`);
        ct.busy = false;
      } catch (err) {
        ct.busy = false; ct.error = err.message || 'Could not propose record type.'; gRenderCustomTypeDrawer();
      }
      return;
    }
    if (a === 'link-add') {
      const box = document.getElementById('gPick-' + b.dataset.rel);
      if (!box) return;
      box.innerHTML = '<p class="muted">Loading…</p>';
      const opts = await gApi(`/api/graph/targets/${encodeURIComponent(b.dataset.target)}${g.record.project_id ? '?project_id=' + g.record.project_id : ''}`);
      if (!box.isConnected) return;
      const cancelBtn = `<button class="btn btn-secondary btn-sm" type="button" data-g="link-cancel" data-rel="${esc(b.dataset.rel)}">Cancel</button>`;
      box.innerHTML = opts.length ? `<select class="form-input" id="gPickSel-${esc(b.dataset.rel)}">${opts.map(o => `<option value="${Number(o.id)}">${esc(o.label)}${o.detail ? ' · ' + esc(o.detail) : ''}</option>`).join('')}</select> <button class="btn btn-primary btn-sm" type="button" data-g="link-save" data-rel="${esc(b.dataset.rel)}">Propose link</button> ${cancelBtn}` : `<p class="muted">Nothing you can link here yet. ${cancelBtn}</p>`;
      return;
    }
    if (a === 'link-cancel') {
      const box = document.getElementById('gPick-' + b.dataset.rel);
      if (box) box.innerHTML = '';
      return;
    }
    if (a === 'link-save') {
      const sel = document.getElementById('gPickSel-' + b.dataset.rel);
      if (!sel || b.disabled) return;
      b.disabled = true;
      b.textContent = 'Proposing…';
      try {
        await gPropose('metadata_edge', {relation_key: b.dataset.rel, source_id: g.record.id, target_id: Number(sel.value)},
          `Link ${g.record.label} (${b.dataset.rel})`);
        const box = document.getElementById('gPick-' + b.dataset.rel);
        if (box) box.innerHTML = '';
      } catch (err) {
        b.disabled = false;
        b.textContent = 'Propose link';
        throw err;
      }
      return;
    }
    if (a === 'link-remove') {
      const reason = await askText('Why remove this link? (kept in the history)');
      if (!reason) return;
      await gPropose('metadata_edge_remove', {edge_id: Number(b.dataset.edge), reason}, 'Remove a link: ' + reason);
      return;
    }
    if (a === 'report') {
      const seq = g.reportSeq = (g.reportSeq || 0) + 1;
      g.reportKey = b.dataset.key; g.report = null; render();
      const rep = await gApi('/api/graph/reports/' + encodeURIComponent(b.dataset.key) + '/run');
      if (g.reportSeq !== seq) return;
      g.report = rep; render(); return;
    }
    if (a === 'install') {
      b.disabled = true;
      b.textContent = 'Proposing…';
      await gPropose('metadata_pack_install', {pack: b.dataset.key, version: Number(b.dataset.version), sha256: b.dataset.sha},
        'Install the business pack ' + b.dataset.key);
      await gLoad(); render();   // the card now comes from the server as waiting for approval
      return;
    }
    if (a === 'review-pack') { await senseOfferImmediateReview(Number(b.dataset.ticket), 'Business pack waiting for approval'); return; }
    if (a === 'adopt') {
      await gPropose('metadata_type_adopt', {type_key: b.dataset.key}, 'Bring the chat-built type ' + b.dataset.key + ' into the universal engine');
      return;
    }
  } catch (err) { b.disabled = false; notify(err.message, true); }
}, true);

document.addEventListener('submit', async e => {
  if (e.target.id !== 'gForm') return;
  e.preventDefault();
  const btn = e.target.querySelector('button[type="submit"]');
  if (btn?.disabled) return;
  const g = state.g, f = g.form, t = gType(f.type);
  const idleLabel = f.record ? 'Propose changes' : 'Propose';
  if (btn) { btn.disabled = true; btn.textContent = 'Proposing…'; }
  try {
    const values = gReadForm(e.target, t);
    const pid = Number(new FormData(e.target).get('g-project') || 0) || null;
    if (f.record) {
      await gPropose('metadata_record_update', {type_key: t.key, record_id: f.record.id, expected_version: f.record.current_version,
        project_id: f.record.project_id, values}, `Edit ${t.title} ${f.record.label}`);
    } else {
      const data = {type_key: t.key, project_id: pid, values};
      if (f.link) data.links = [{relation_key: f.link.relation, target_id: f.link.target_id}];
      await gPropose('metadata_record', data, `New ${t.title}` + (f.link ? ' for ' + f.link.label : ''));
    }
    g.form = null; render(); if (!g.record) await gRefresh();
  } catch (err) {
    notify(err.message, true);
  } finally {
    if (btn && btn.isConnected) { btn.disabled = false; btn.textContent = idleLabel; }
  }
});
