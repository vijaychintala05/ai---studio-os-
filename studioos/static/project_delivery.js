'use strict';

function deliveryWriteAllowed(d) {
  return !d.as_role && roleIn('APPROVER_ROLES');
}

function deliveryForm(kind, body, label, extra = '') {
  return `<form data-delivery="${kind}" class="delivery-form" ${extra}>${body}
    <button type="submit" class="btn btn-secondary">${label}</button><p role="status"></p></form>`;
}

function deliveryAreaForm(area = {}) {
  const fixed = area.id ? `data-area-id="${area.id}" data-revision="${area.revision}"` : '';
  return deliveryForm('work_area', `<label>Category<select class="form-input" name="kind"${area.id ? ' disabled' : ''}>
    <option value="room">Room</option><option value="trade"${area.kind === 'trade' ? ' selected' : ''}>Trade</option></select></label>
    <label${area.kind === 'trade' ? ' hidden' : ''}>Floor or zone<input class="form-input" name="zone" maxlength="80" value="${esc(area.zone || '')}"></label>
    <label>Name<input class="form-input" name="name" maxlength="80" required value="${esc(area.name || '')}"></label>
    ${area.id ? `<label><input type="checkbox" name="archived"${area.archived ? ' checked' : ''}> Archived</label>` : ''}`,
    area.id ? 'Propose update' : 'Propose entry', fixed);
}

function deliveryName(a) {
  return [a.zone, a.name].filter(Boolean).join(' / ') + (a.archived ? ' (archived)' : '');
}

function deliveryDirectory(d) {
  const {areas, sources} = d.data.tasks;
  const canEdit = deliveryWriteAllowed(d);
  const opts = kind => areas.filter(a => a.kind === kind).map(a =>
    `<option value="${a.id}">${esc(deliveryName(a))}</option>`).join('');
  return `<section class="panel panel-body"><div class="panel-title">Room and trade directory</div>
    <p>Filter work by location and trade. Reports can cover several rooms. Each record appears once.</p>
    ${canEdit ? `<details><summary>Add a room or trade</summary>${deliveryAreaForm()}</details>
      <details><summary>Rename, archive or restore</summary>${areas.map(a =>
        `<details class="ops-row"><summary>${esc(deliveryName(a))} · ${a.kind}</summary>${deliveryAreaForm(a)}</details>`).join('') || 'No entries yet.'}</details>` : ''}
    <div class="delivery-form" data-delivery-filter>
      <label>Room<select class="form-input" name="room"><option value="">All rooms</option><option value="whole">Whole project</option>
        <option value="none">Not assigned</option>${opts('room')}</select></label>
      <label>Trade<select class="form-input" name="trade"><option value="">All trades</option><option value="none">Not assigned</option>${opts('trade')}</select></label>
      <label>Record<select class="form-input" name="source"><option value="">All records</option>
        ${[...new Set(sources.map(x => x.source))].map(k => `<option value="${k}">${k}</option>`).join('')}</select></label>
      <label><input type="checkbox" name="unresolved"> Open only</label>
    </div><div data-delivery-items>${deliveryRows(d, {})}</div></section>`;
}

function deliveryRows(d, filters) {
  const {areas, sources} = d.data.tasks;
  const rows = sources.filter(s =>
    (!filters.source || filters.source === s.source) && (!filters.unresolved || s.unresolved) &&
    (!filters.trade || (filters.trade === 'none' ? !s.trade_id : s.trade_id === Number(filters.trade))) &&
    (!filters.room || (filters.room === 'whole' ? s.whole_project :
      filters.room === 'none' ? !s.rooms.length && !s.whole_project : s.rooms.includes(Number(filters.room)))));
  const names = new Map(areas.map(a => [a.id, deliveryName(a)]));
  return `<p role="status">${rows.length} matching records · ${rows.filter(s => s.unresolved).length} open</p>` +
    rows.map(s => {
      const tag = [s.whole_project ? 'Whole project' : s.rooms.map(i => names.get(i)).join(', '), names.get(s.trade_id)].filter(Boolean);
      return `<details class="ops-row"><summary>${esc(s.label)} · ${s.source}${s.unresolved ? ' · Open' : ''}
          <span class="muted">${esc(tag.join(' · ') || 'Not assigned')}</span></summary>
        ${s.source === 'task' ? `<button type="button" class="pp-back" data-ops-task="${s.id}">Open task</button>` : ''}
        ${deliveryWriteAllowed(d) ? `<div data-classify="${s.source}:${s.id}"></div>` : ''}</details>`;
    }).join('');
}

document.addEventListener('toggle', e => {
  const details = e.target;
  if (!details.open) return;
  const target = details.querySelector(':scope > [data-classify]');
  if (!target || target.childElementCount) return;
  const {areas,sources} = state.pp.data.data.tasks;
  const s = sources.find(x => x.source + ':' + x.id === target.dataset.classify);
  if (!s) return;
  const options = (kind, ids) => areas.filter(a => a.kind === kind && !a.archived).map(a =>
    `<option value="${a.id}"${ids.includes(a.id) ? ' selected' : ''}>${esc(deliveryName(a))}</option>`).join('');
  target.innerHTML = deliveryForm('work_classify', `
    <label>Room<select class="form-input" name="rooms"${s.source === 'report' ? ' multiple' : ''}>
      <option value="">Not assigned</option><option value="whole"${s.whole_project ? ' selected' : ''}>Whole project</option>
      ${options('room',s.rooms)}</select></label>
    <label>Trade<select class="form-input" name="trade"><option value="">Not assigned</option>${options('trade',[s.trade_id])}</select></label>`,
    'Propose classification', `data-source="${s.source}" data-source-id="${s.id}" data-revision="${s.revision}"`);
}, true);

function deliveryPack(d) {
  const tasks = d.data.tasks;
  const attention = tasks.sources.filter(s => s.unresolved);
  const released = tasks.released || {};
  const packs = tasks.packs || [];
  const include = Object.entries(released).filter(([,r]) => !r.decision || r.decision.state === 'approved');
  return `<details class="ops-row"><summary>Outstanding work · ${attention.length}</summary>
    ${attention.map(s => `<p>${s.source} · ${esc(s.label)}</p>`).join('') || 'No open records.'}</details>
    ${deliveryWriteAllowed(d) ? `<details class="ops-row"><summary>Prepare handover pack</summary>
    <p>Choose final client files. Files awaiting a decision stay out. An approved manifest does not release files or close the project.</p>
    ${include.length ? deliveryForm('work_handover', include.map(([ref,r]) =>
      `<label><input type="checkbox" name="documents" value="${esc(ref)}"> ${esc(r.title)} · v${r.version}</label>`).join(''),
      'Propose manifest', `data-revision="${packs[0]?.version || 0}"`) : 'No eligible files. Review Files & Portal first.'}</details>
    ${packs.map(pack => `<details class="ops-row"><summary>Handover manifest v${pack.version}</summary>
      <ol>${pack.documents.map(file => `<li>${esc(file.title)} · ${esc(file.kind)} · v${file.version}
        ${released[file.reference] ? '' : ' · Check current release'}</li>`).join('')}</ol>
      <button type="button" class="btn btn-secondary" data-manifest="${pack.version}">Download manifest</button></details>`).join('')}` : ''}`;
}

function deliveryVariation(d, t) {
  if (!deliveryWriteAllowed(d) || !d.data.money) return '';
  const history = d.data.money.variations.filter(v => v.task_id === t.id);
  const amount = n => n == null ? 'Undecided' : esc(ppRs(n));
  return `<details><summary>Commercial review · ${history.length} versions</summary>
    <p>Current contract · ${amount(d.project.contract_value_paise)}. For review only. No billing or contract change.</p>
    ${history.map(v => `<p>v${v.version} · Difference ${amount(v.delta_paise)} · Proposed total ${amount(v.proposed_paise)}
      · Estimated cost ${amount(v.cost_paise)}</p>`).join('')}
    ${deliveryForm('work_variation', `<label>Signed difference (₹)<input class="form-input" name="delta" type="number" step=".01" required></label>
       <label>Private estimated cost (₹)<input class="form-input" name="cost" type="number" step=".01" min="0" required></label>`,
       'Propose estimate', `data-task-id="${t.id}" data-revision="${history[0]?.version || 0}"`)}</details>`;
}

function deliveryState(d, t) {
  const f = t.fields;
  if (t.task_type === 'scope_change') return deliveryVariation(d,t);
  if (t.task_type === 'selection' && f.release_key && d.data.tasks.released) {
    const r = d.data.tasks.released[f.release_key], decision = r?.decision;
    if (!r) return '<p>File version changed or was withdrawn. Recheck the selection before ordering.</p>';
    return `<p>${esc(r.title)} · v${r.version} · ${esc((decision?.state || 'No decision requested').replaceAll('_',' '))}</p>
      <p>${esc([decision?.by, decision?.comment].filter(Boolean).join(' · '))}</p>
      ${decision?.state === 'approved' && deliveryWriteAllowed(d) ? `<button type="button" class="btn btn-secondary" data-procure="${t.id}">Prepare procurement task</button>` : ''}`;
  }
  if (t.task_type === 'drawing_pin' && f.issue) {
    const issue = d.data.tasks.sources.find(s => s.source + ':' + s.id === f.issue);
    return issue ? `<p>${esc(issue.label)} · ${issue.unresolved ? 'Open' : 'Resolved'}</p>` : '<p>Linked record unavailable</p>';
  }
  if (t.task_type !== 'warranty') return '';
  const cases = d.data.tasks.register.filter(x => x.task_type === 'service_case' && x.fields.warranty_id === String(t.id));
  return `<strong>${coverageLabel(d.today, f)}</strong>
    ${cases.map(c => `<p><button class="pp-back" data-ops-task="${c.id}">${esc(c.title)} · ${esc(statusWords(c.status))}</button></p>`).join('')}
    ${!d.as_role && roleIn('TASK_CREATE_ROLES') ? `<button class="btn btn-secondary" data-service="${t.id}">Log service case</button>` : ''}`;
}

function coverageLabel(today, fields) {
  if (!fields.begins || !fields.expires) return 'Unconfirmed';
  if (fields.begins > today) return 'Upcoming';
  if (fields.expires < today) return 'Expired';
  return fields.expires <= addDaysIso(today, 30) ? 'Expiring within 30 days' : 'Active';
}

document.addEventListener('click', e => {
  const b = e.target.closest('[data-service],[data-manifest],[data-procure]');
  if (!b) return;
  const d = state.pp.data;
  if (b.dataset.procure) {
    const t = d.data.tasks.register.find(row => row.id === Number(b.dataset.procure));
    const release = d.data.tasks.released[t.fields.release_key];
    openTaskPanel({projectId: d.project.id, prefill:{task_type:'procurement',
      title:('Procure ' + t.title).slice(0, 200), type_fields:{material:release.title},
      description:'Selection #' + t.id + ' · ' + release.title + ' v' + release.version}});
  } else if (b.dataset.service) {
    openTaskPanel({projectId: d.project.id, prefill:{task_type:'service_case',
      type_fields:{warranty_id:b.dataset.service, reported:d.today}}});
  } else {
    const pack = d.data.tasks.packs.find(p => p.version === Number(b.dataset.manifest));
    const text = [d.project.name, 'Handover manifest v' + pack.version, '',
      ...pack.documents.map((r,i) => (i+1) + '. ' + r.title + ' · ' + r.kind + ' · v' + r.version)].join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], {type:'text/plain'}));
    a.download = 'handover-v' + pack.version + '.txt';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
});

document.addEventListener('change', e => {
  const filter = e.target.closest('[data-delivery-filter]');
  if (filter) {
    const values = {};
    filter.querySelectorAll('[name]').forEach(el => { values[el.name] = el.type === 'checkbox' ? el.checked : el.value; });
    filter.nextElementSibling.innerHTML = deliveryRows(state.pp.data, values);
  }
  if (e.target.matches('[data-delivery=work_area] [name=kind]')) {
    e.target.form.elements.zone.parentElement.hidden = e.target.value !== 'room';
  }
  if (e.target.matches('[data-coverage]')) {
    document.querySelectorAll('[data-cover]').forEach(row => { row.hidden = !!e.target.value && row.dataset.cover !== e.target.value; });
  }
});

function exactPaise(input) {
  if (!/^-?\d+(\.\d{1,2})?$/.test(input)) throw new Error('Use rupees with at most two decimal places.');
  const [whole, fraction = ''] = input.replace('-', '').split('.');
  const amount = Number(whole + fraction.padEnd(2,'0'));
  if (!Number.isSafeInteger(amount)) throw new Error('Choose a smaller amount.');
  return input.startsWith('-') ? -amount : amount;
}

document.addEventListener('submit', async e => {
  const form = e.target, kind = form.dataset.delivery;
  if (!kind) return;
  e.preventDefault();
  const submit = form.querySelector('button'), message = form.querySelector('[role=status]');
  if (submit.disabled) return;
  submit.disabled = true;
  try {
    const f = new FormData(form), entry = form.dataset, project = state.pp.data.project;
    const data = {project_id:project.id, revision:Number(entry.revision || 0)};
    if (kind === 'work_area') {
      data.kind = form.elements.kind.value;
      Object.assign(data, {name:f.get('name'), zone:data.kind === 'room' ? f.get('zone') : '', archived:f.has('archived')});
      if (entry.areaId) data.id = Number(entry.areaId);
    } else if (kind === 'work_classify') {
      const rooms = f.getAll('rooms').filter(Boolean);
      Object.assign(data, {source:entry.source, source_id:Number(entry.sourceId), trade_id:Number(f.get('trade')) || null,
        rooms:rooms.filter(x => x !== 'whole').map(Number), whole_project:rooms.includes('whole')});
    } else if (kind === 'work_variation') {
      Object.assign(data, {task_id:Number(entry.taskId), base_paise:project.contract_value_paise,
        delta_paise:exactPaise(f.get('delta')), cost_paise:exactPaise(f.get('cost'))});
    } else data.documents = f.getAll('documents');
    const result = await api('/api/work/propose', {method:'POST', body:JSON.stringify({kind, data, request_key:formRequestKey()})});
    message.textContent = result.queued ? 'Saved on this device. Waiting to send.' : `Ticket #${result.ticket_id} sent to Inbox for approval.`;
  } catch (err) { message.textContent = err.message; submit.disabled = false; }
});
