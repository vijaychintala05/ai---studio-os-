'use strict';

const deliveryPendingRequests = new WeakMap();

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
    area.id ? 'Send the change for approval' : 'Send for approval', fixed);
}

function deliveryName(a) {
  return [a.zone, a.name].filter(Boolean).join(' / ') + (a.archived ? ' (archived)' : '');
}

function deliveryDirectory(d) {
  const {areas, sources} = d.data.tasks;
  const canEdit = deliveryWriteAllowed(d);
  const opts = kind => areas.filter(a => a.kind === kind).map(a =>
    `<option value="${a.id}">${esc(deliveryName(a))}</option>`).join('');
  return `<section class="panel panel-body"><div class="panel-title">Work by room and trade</div>
    <p>Find tasks, snags and reports by where they are and whose trade they belong to.</p>
    ${canEdit ? `<details><summary>Rename, archive or restore a room or trade</summary>${areas.map(a =>
        `<details class="ops-row"><summary>${esc(deliveryName(a))} · ${a.kind}</summary>${deliveryAreaForm(a)}</details>`).join('') || 'No entries yet.'}</details>` : ''}
    <div class="delivery-form" data-delivery-filter>
      <label>Find records<input class="form-input" name="search" type="search"></label>
      <label>Floor or zone<select class="form-input" name="zone"><option value="">All floors</option>
        ${Array.from(new Set(areas.map(a=>a.zone).filter(Boolean))).map(z=>`<option>${esc(z)}</option>`).join('')}</select></label>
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
    (!filters.zone || areas.some(a=>a.zone===filters.zone && s.rooms.includes(a.id))) &&
    (!filters.search || s.label.toLowerCase().includes(filters.search.trim().toLowerCase())) &&
    (!filters.source || filters.source === s.source) && (!filters.unresolved || s.unresolved) &&
    (!filters.trade || (filters.trade === 'none' ? !s.trade_id : s.trade_id === Number(filters.trade))) &&
    (!filters.room || (filters.room === 'whole' ? s.whole_project :
      filters.room === 'none' ? !s.rooms.length && !s.whole_project : s.rooms.includes(Number(filters.room)))));
  const names = new Map(areas.map(a => [a.id, deliveryName(a)]));
  return bulkPanel(d,rows)+`<button type="button" class="btn btn-secondary" data-directory-export>Export filtered list</button><p role="status">${rows.length} matching records · ${rows.filter(s => s.unresolved).length} open</p>` +
    rows.map(s => {
      const tag = [s.whole_project ? 'Whole project' : s.rooms.map(i => names.get(i)).join(', '), names.get(s.trade_id)].filter(Boolean);
      return `<details class="ops-row"><summary data-directory-row>${esc(s.label)} · ${s.source}${s.unresolved ? ' · Open' : ''}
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
    'Send for approval', `data-source="${s.source}" data-source-id="${s.id}" data-revision="${s.revision}"`);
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
      'Send for approval', `data-revision="${packs[0]?.version || 0}"`) : 'No eligible files. Review Files & Portal first.'}</details>
    ${packs.map(pack => `<details class="ops-row"><summary>Handover manifest v${pack.version}</summary>
      <ol>${pack.documents.map(file => `<li>${esc(file.title)} · ${esc(file.kind)} · v${file.version}
        ${released[file.reference] ? '' : ' · Check current release'}</li>`).join('')}</ol>
      ${pack===packs[0]?acceptancePanel(pack,'handover',pack.documents.map(v=>v.reference),released):''}
      <button type="button" class="btn btn-secondary" data-manifest="${pack.version}">Download manifest</button></details>`).join('')}` : ''}`;
}

function deliveryVariation(d, t) {
  if (!deliveryWriteAllowed(d) || !d.data.money) return '';
  const history = d.data.money.variations.filter(v => v.task_id === t.id);
  const amount = n => n == null ? 'not decided yet' : esc(ppRs(n));
  const last = history[0], contract = d.project.contract_value_paise, sign = n => (n < 0 ? 'less' : 'more');
  const said = last && d.data.money.scope_in_contract?.[`${t.id}:${last.version}`];
  const had = Number(d.data.money.scope_added?.[t.id] || 0), more = last ? last.delta_paise - had : 0;   // an earlier price already in the contract counts
  const earlier = Object.entries(d.data.money.scope_in_contract || {}).some(([key, state]) => state === 'waiting' && key.startsWith(t.id + ':'));
  // Before 0.40.0 a new price was added whole, on top of the earlier one. That contract value is too high, or too low, until it is put right.
  const wrong = said === 'added' && contract != null && more;
  const next = !last ? '' : wrong && !earlier ? `<p>${pill('Check the contract value', 'warn')}</p><p>This change added ${amount(had)} to the contract value, but its price is ${amount(last.delta_paise)}.
      If nobody has put the contract value right since, it should go from ${amount(contract)} to <strong>${amount(contract + more)}</strong>.</p>
      <button type="button" class="btn btn-primary btn-sm" data-scope-contract="${Number(t.id)}">Update the contract value</button>`
    : said === 'added' ? `<p>${pill('Added to the contract value', 'good')}</p>`
    : said === 'waiting' ? `<p>${pill('Contract change waiting for approval', 'warn')}</p>`
    : earlier ? '<p class="muted">An earlier price of this change is still waiting for approval. Approve or reject that request first.</p>'
    : contract == null ? '<p class="muted">Set the contract value in Edit project details first. Then this price can be added to it.</p>'
    : more ? `<p>Contract value now ${amount(contract)}${had ? `, with ${amount(had)} already added for this change` : ''}. With this price: <strong>${amount(contract + more)}</strong>.</p>
      <button type="button" class="btn btn-primary btn-sm" data-scope-contract="${Number(t.id)}">${had ? 'Update the contract value' : 'Add to the contract value'}</button>`
    : had ? `<p>${pill('In the contract value', 'good')}</p>` : '';
  return `${last ? `<p><strong>Price: ${amount(Math.abs(last.delta_paise))} ${sign(last.delta_paise)}</strong> · your cost ${amount(last.cost_paise)}</p>${next}` : ''}
    <details${last ? '' : ' open'}><summary>${last ? 'Change the price' : 'Add its price'}</summary>
    ${history.length > 1 ? history.slice(1).map(v => `<p class="muted">Earlier price ${v.version}: ${amount(Math.abs(v.delta_paise))} ${sign(v.delta_paise)}, your cost ${amount(v.cost_paise)}</p>`).join('') : ''}
    ${last?.reference?acceptancePanel(last,'variation',[last.reference],d.data.tasks.released):''}
    ${deliveryForm('work_variation', `<label>Price to the client (₹)<input class="form-input" name="delta" type="number" step=".01" required placeholder="Use a minus sign if the client pays less"></label>
       <label>What it costs you (₹)<input class="form-input" name="cost" type="number" step=".01" min="0" required></label>
       <label>The client file that shows this price (optional)<select class="form-input" name="reference"><option value="">None</option>
      ${Object.entries(d.data.tasks.released||{}).map(([key,v])=>`<option value="${esc(key)}">${esc(v.title)} v${v.version}</option>`).join('')}</select></label>`,
       'Send the price for approval', `data-task-id="${t.id}" data-revision="${last?.version || 0}"`)}
    <p class="muted">Only the owner and managers see prices here.</p></details>`;
}

// The agreed price of a scope change goes into the project's contract value, as one request of its own.
document.addEventListener('click', async e => {
  const b = e.target.closest?.('[data-scope-contract]');
  if (!b) return;
  const d = state.pp.data, task = d.data.tasks.register.find(t => t.id === Number(b.dataset.scopeContract));
  const last = d.data.money.variations.find(v => v.task_id === task.id);
  b.disabled = true;
  try {
    const sent = await api('/api/tickets/proposals', {method: 'POST', body: JSON.stringify({kind: 'update_project',
      data: {id: d.project.id, contract_value_paise: d.project.contract_value_paise + last.delta_paise - Number(d.data.money.scope_added?.[task.id] || 0)},
      evidence: `Scope change #${task.id} price ${last.version}: ${task.title}`})});
    if (await ppLoad(d.project.id)) render();
    await senseOfferImmediateReview(sent.ticket_id, 'Contract value change');
  } catch (err) { notify(err.message, true); b.disabled = false; }
});

function deliveryState(d, t) {
  const f = t.fields;
  if (t.task_type === 'scope_change') return deliveryVariation(d,t);
  if (t.task_type === 'selection' && f.release_key && d.data.tasks.released) {
    const r = d.data.tasks.released[f.release_key], decision = r?.decision;
    if (!r) return '<p>File version changed or was withdrawn. Recheck the selection before ordering.</p>';
    return `${materialMatch(d,t,r)}<p>${esc(r.title)} · v${r.version} · ${esc((decision?.state || 'No decision requested').replaceAll('_',' '))}</p>
      <p>${esc([decision?.by, decision?.comment].filter(Boolean).join(' · '))}</p>
      ${decision?.state === 'approved' && deliveryWriteAllowed(d) ? `<button type="button" class="btn btn-secondary" data-procure="${t.id}">Prepare procurement task</button>` : ''}`;
  }
  if (t.task_type === 'drawing_pin') {
    const origin=f.original_pin?`<button class="pp-back" data-ops-task="${Number(f.original_pin)}">Original pin</button>`:'';
    const revise=!d.as_role && roleIn('TASK_CREATE_ROLES')?`<button class="btn btn-secondary" data-repin="${t.id}">Place on later revision</button>`:'';
    if(!f.issue)return origin+revise;
    const issue = d.data.tasks.sources.find(s => s.source + ':' + s.id === f.issue);
    return origin+revise+(issue ? `<p>${esc(issue.label)} · ${issue.unresolved ? 'Open' : 'Resolved'}</p>` : '<p>Linked record unavailable</p>');
  }
  if(t.task_type==='service_case' && deliveryWriteAllowed(d)){
    const {steps,history}=d.data.tasks.service, events=history[t.id]||[], last=events.at(-1);
    const stage=last?.stage||'received';
    return `<details><summary>Service · ${esc(statusWords(stage))}</summary>
      <p>Service is tracked separately from task completion and warranty coverage.</p>
      ${events.map(event=>`<p>${esc(time(event.at))} · ${esc(statusWords(event.stage))} · ${esc(event.note)} · Ticket #${event.ticket}</p>`).join('')}
      ${deliveryForm('work_service',`<label>Next service step<select class="form-input" name="stage">
        ${steps[stage].map(s=>`<option value="${esc(s)}">${esc(statusWords(s))}</option>`).join('')}</select></label>
        <label>Reason, visit note or confirmation reference<textarea class="form-input" name="note" minlength="3" maxlength="500" required></textarea></label>`,
        'Send for approval',`data-task-id="${t.id}" data-revision="${last?.revision||0}"`)}</details>`;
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
  const b = e.target.closest('[data-service],[data-manifest],[data-procure],[data-repin]');
  if (!b) return;
  const d = state.pp.data;
  if(b.dataset.repin){
    const task=d.data.tasks.register.find(r=>r.id===Number(b.dataset.repin));
    openTaskPanel({projectId:d.project.id,prefill:{title:task.title,task_type:'drawing_pin',type_fields:{original_pin:b.dataset.repin}}});
  } else if (b.dataset.procure) {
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
    if(kind==='work_service'){
      Object.assign(data,{task_id:Number(entry.taskId),stage:f.get('stage'),note:f.get('note')});
    } else if (kind === 'work_match') {
      Object.assign(data,{task_id:Number(entry.taskId),line:Number(f.get('line')),reference:entry.reference});
    } else if (kind === 'work_accept') {
      delete data.revision;
      Object.assign(data,{kind:entry.kind,anchor:Number(entry.anchor),version:Number(entry.version),references:f.getAll('references')});
    } else if (kind === 'work_bulk') {
      delete data.revision;
      data.records=f.getAll('records').map(v=>{const [source,id,rev]=v.split(':');return {source,source_id:Number(id),revision:Number(rev)};});
      for(const field of ['room_id','trade_id'])if(f.get(field))data[field]=Number(f.get(field));
    } else if (kind === 'work_weights') {
      data.weights=Object.fromEntries(Array.from(f).filter(([,v])=>v).map(([id,v])=>[id,exactPaise(v)]));
    } else if (kind === 'work_rule') {
      data.action=entry.command;
      if(entry.rule)data.id=Number(entry.rule);
      else {
        data.automatic=f.has('automatic');data.title=f.get('title');data.days=Number(f.get('days'));
        for(const key of ['tasks','milestones','drawings'])data[key]=f.getAll(key).map(Number);
        data.decisions=f.getAll('decisions');
      }
    } else if (kind === 'work_area') {
      data.kind = form.elements.kind.value;
      Object.assign(data, {name:f.get('name'), zone:data.kind === 'room' ? f.get('zone') : '', archived:f.has('archived')});
      if (entry.areaId) data.id = Number(entry.areaId);
    } else if (kind === 'work_classify') {
      const rooms = f.getAll('rooms').filter(Boolean);
      Object.assign(data, {source:entry.source, source_id:Number(entry.sourceId), trade_id:Number(f.get('trade')) || null,
        rooms:rooms.filter(x => x !== 'whole').map(Number), whole_project:rooms.includes('whole')});
    } else if (kind === 'work_variation') {
      if(f.get('reference'))data.reference=f.get('reference');
      Object.assign(data, {task_id:Number(entry.taskId), base_paise:project.contract_value_paise,
        delta_paise:exactPaise(f.get('delta')), cost_paise:exactPaise(f.get('cost'))});
    } else data.documents = f.getAll('documents');
    const intent = kind === 'work_variation' ? JSON.stringify({kind, data}) : null;
    let pending = intent === null ? null : deliveryPendingRequests.get(form);
    if (intent !== null && pending?.intent !== intent) {
      pending = {intent, key: formRequestKey()};
      deliveryPendingRequests.set(form, pending);
    }
    const result = await api('/api/work/propose', {method: 'POST', body: JSON.stringify({
      kind, data, request_key: pending?.key || formRequestKey()
    })});
    if (intent !== null) deliveryPendingRequests.delete(form);
    delete form.dataset.edited;   // sent: closing the panel must not ask about it
    message.textContent = result.queued ? 'Saved on this device. Waiting to send.' : `Ticket #${result.ticket_id} sent to Inbox for approval.`;
  } catch (err) { message.textContent = err.message; submit.disabled = false; }
});

function projectRulePanel(d) {
  const t=d.data.tasks;
  if (!deliveryWriteAllowed(d) || !t.conditions) return '';
  const labels={tasks:'Completed tasks',drawings:'Issued drawings',milestones:'Completed milestones',decisions:'Approved client files'};
  return `<section class="panel panel-body"><h3>Project rules</h3>
    <p>All selected conditions must hold when Inbox approves the new task. Each rule runs once.</p>${t.rules.length ? '' : '<p class="muted">No rules yet.</p>'}
    <details><summary>Create a rule</summary>${deliveryForm('work_rule',
      Object.entries(t.conditions).map(([kind,rows])=>Object.keys(rows).length?`<fieldset><legend>${labels[kind]}</legend>
      ${Object.entries(rows).map(([id,[name,met]])=>`<label><input type="checkbox" name="${kind}" value="${esc(id)}"> ${esc(name)} · ${met?'Ready':'Waiting'}</label>`).join('')}</fieldset>`:'').join('')+
      '<label><input type="checkbox" name="automatic"> Create automatically when an approved workflow completion clears the last condition. Other events require a reviewed run.</label><label>Task to create<input class="form-input" name="title" required maxlength="200"></label><label>Days until due<input class="form-input" type="number" min="0" max="365" value="1" required name="days"></label>',
      'Propose rule','data-command="create"')}</details>
    ${t.rules.map(r=>`<article class="ops-row"><strong>${esc(r.title)}</strong> · ${r.automatic?'On approved task completion':'Manual run'}
      <p>${r.child?`<button class="pp-back" data-ops-task="${r.child}">Open task #${r.child}</button>`:r.state==='paused'?'Paused':r.waiting.length?'Waiting':'Ready for review'}
      ${r.waiting.length?(r.child?' · Recheck handoff · ':' · ')+esc(r.waiting.join(', ')):''}</p>
      <details><summary>Run history</summary>${r.history.map(h=>`<p>${esc(time(h.at))} · ${esc(h.state)} · Ticket #${h.ticket}</p>`).join('')}</details>
      ${(r.child?[]:r.state==='paused'?['resume']:r.waiting.length?['pause']:['run','pause']).map(action=>deliveryForm('work_rule','',action==='run'?'Propose task':statusWords(action),
        `data-command="${action}" data-rule="${r.id}" data-revision="${r.revision}"`)).join('')}</article>`).join('')}</section>`;
}

function projectWeights(d) {
  const t=d.data.tasks, plan=t.weighted;
  const score=plan ? `<p>Baseline v${plan.revision} · ${plan.percent==null?'Source unavailable. Review the baseline.':plan.percent+'% complete'}</p>`:'';
  return `<section class="panel panel-body"><h3>Weighted progress</h3>${score}
    ${deliveryWriteAllowed(d)?`<details><summary>Set task weights</summary><p>Leave excluded tasks blank. Selected tasks must total 100%.</p>
    ${deliveryForm('work_weights',t.all_items.filter(a=>a.status!=='cancelled').map(a=>
      `<label>${esc(a.title)} (%)<input type="number" class="form-input" min=".01" max="100" step=".01" name="${a.id}" value="${plan?.weights[a.id]?plan.weights[a.id]/100:''}"></label>`).join('')+
      '<output data-total>Check the total before submitting</output>','Propose baseline',`data-revision="${plan?.revision||0}"`)}</details>`:''}</section>`;
}

function bulkPanel(d,rows) {
  if(!deliveryWriteAllowed(d)||!rows.length)return '';
  return `<details><summary>Assign matching records</summary>
    ${deliveryForm('work_bulk',['room','trade'].map(kind=>`<label>${statusWords(kind)}<select name="${kind}_id" class="form-input"><option value="">Keep existing</option>
    ${d.data.tasks.areas.filter(a=>a.kind===kind&&!a.archived).map(a=>`<option value="${a.id}">${esc(deliveryName(a))}</option>`).join('')}</select></label>`).join('')+
    rows.map(s=>`<label><input type="checkbox" name="records" value="${s.source}:${s.id}:${s.revision}"> ${esc(s.label)} · ${s.source}</label>`).join('')+
    '<output data-total>0 selected</output>','Propose assignment')}</details>`;
}

document.addEventListener('input',e=>{
  const form=e.target.form;
  if(!form?.dataset.delivery)return;
  const out=form.querySelector('[data-total]');
  if(!out)return;
  const f=new FormData(form);
  out.textContent=form.dataset.delivery==='work_bulk'?f.getAll('records').length+' selected':
    (Array.from(f.values()).reduce((sum,v)=>sum+Number(v),0)).toFixed(2)+'% of 100%';
});

document.addEventListener('click',e=>{
  const button=e.target.closest('[data-directory-export]');
  if(!button)return;
  const rows=Array.from(button.parentElement.querySelectorAll('[data-directory-row]'),el=>el.innerText);
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([rows.join('\n')],{type:'text/plain;charset=utf-8'}));
  a.download='project-'+state.pp.id+'-directory.txt';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
});

function personalDashboard(d) {
  if(d.as_role || d.widgets.length<2)return '';
  return `<details><summary>My widget order</summary><p>Applies to all my projects on every device.</p>
    <form data-widget-order>${d.widgets.map((w,i)=>`<label>${esc(projectWidgetTitles[w.key])}
    <input class="form-input" name="${esc(w.key)}" type="number" min="1" max="${d.widgets.length}" required value="${i+1}"></label>`).join('')}
    <button class="btn btn-primary">Save order</button><button class="btn btn-secondary" value="reset">Use studio order</button>
    <p role="status"></p></form></details>`;
}

document.addEventListener('submit',async e=>{
  const form=e.target;
  if(!form.matches('[data-widget-order]'))return;
  e.preventDefault();
  const values=Array.from(new FormData(form)).sort((a,b)=>Number(a[1])-Number(b[1]));
  const keys=e.submitter?.value==='reset'?[]:values.map(v=>v[0]);
  const status=form.querySelector('[role=status]');
  if(keys.length && new Set(values.map(v=>Number(v[1]))).size!==keys.length){
    status.textContent='Give each widget a different position.';return;
  }
  try {
    await api('/api/projects/preferences/widget-order',{method:'PUT',body:JSON.stringify(keys)});
    if(form.isConnected && await ppLoad(state.pp.id)){const section=form.closest('details');if(section)section.open=false;render();notify('Widget order saved.');}
  } catch(err){status.textContent=err.message;}
});

function acceptancePanel(row,kind,refs,files) {
  const a=row.acceptance;
  if(a?.current)return `<p>Client evidence confirmed · Ticket #${a.ticket} · ${esc(Object.values(a.evidence).map(v=>v.by).join(', '))}</p>`;
  const warning=a?'<p>Client evidence changed. Recheck before proceeding.</p>':'';
  if(!refs.length || refs.some(k=>files[k]?.decision?.state!=='approved'))return warning+'<p>Current client approval required for every linked file.</p>';
  return warning+deliveryForm('work_accept',refs.map(ref=>`<p>${esc(files[ref].title)} v${files[ref].version} · ${esc(files[ref].decision.by)}</p><input type="hidden" name="references" value="${esc(ref)}">`).join(''),
    'Record client evidence',`data-anchor="${row.task_id||0}" data-version="${row.version}" data-kind="${kind}"`);
}

function compareMaterials(rows) {
  if(rows.length<2)return '';
  return `<details><summary>Compare options</summary><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Option</th>
    ${rows.map(r=>`<th>${esc(r.title)}</th>`).join('')}</tr></thead><tbody>
    ${['material','manufacturer','model','shade','dimensions','reference'].map(key=>`<tr><th>${esc(statusWords(key))}</th>
    ${rows.map(r=>`<td>${esc(r.fields[key]||'—')}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>`;
}

function materialMatch(d,t,r) {
  const {orders,matches}=d.data.tasks;
  if(!orders || !deliveryWriteAllowed(d))return '';
  const m=matches[t.id], order=orders[m?.line];
  const stateText=m && (m.reference!==t.fields.release_key || m.decision.at!==r.decision?.at || order?.status!=='approved')?
    '<p>Recheck this match. The client decision or order changed.</p>':'';
  const options=Object.entries(orders).filter(([,o])=>o.status==='approved');
  return stateText+(order?`<p>${esc(order.number)} · ${esc(order.item)} · ${order.qty} ordered · ${order.receipts} receipts for this order</p>`:'')+
    (options.length && r.decision?.state==='approved'?deliveryForm('work_match',
      `<label>Verify approved option against order line<select required name="line" class="form-input"><option value="">Select order</option>
      ${options.map(([id,o])=>`<option value="${Number(id)}">${esc(o.number)} · ${esc(o.item)} · ${o.qty}</option>`).join('')}</select></label>`,
      'Propose match',`data-task-id="${t.id}" data-revision="${m?.revision||0}" data-reference="${esc(t.fields.release_key)}"`):'');
}
