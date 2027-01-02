'use strict';

const opsApplyPendingRequests = new WeakMap();
const opsTemplateTeamRequests = new WeakMap();

const operationNames = {
  selection: 'Material selections', drawing_pin: 'Drawing pins', scope_change: 'Scope changes',
  handover: 'Handover', warranty: 'Warranties', service_case: 'Service cases'
};

const operationAdd = {selection: 'Add material selection', drawing_pin: 'Add drawing pin', scope_change: 'Add scope change',
  handover: 'Add handover check', warranty: 'Add warranty', service_case: 'Add service case'};
const operationEmpty = {selection: 'No materials recorded yet. Add each finish with its maker, shade and size.',
  drawing_pin: 'No pins yet. Add one to mark a point on an issued drawing.', scope_change: 'No changes recorded yet. Add one when the client asks for something new.',
  handover: 'No checks yet. Add what must be true before the client takes over.', warranty: 'No warranties yet. Add each covered item with its start and end dates.',
  service_case: 'No service cases yet. Log one from the warranty it belongs to.'};
const operationFields = {shade: 'Shade and finish', dimensions: 'Size', reference: 'Reference', material: 'Material', manufacturer: 'Maker', model: 'Model',
  alternatives: 'Other options', chosen: 'Chosen', page: 'Page', x: 'From left (%)', y: 'From top (%)', reason: 'Requested change', impact: 'Extra days', check: 'Must be true',
  exception: 'Deferral', product: 'Covered item', supplier: 'Service contact', basis: 'Terms', begins: 'Cover starts', expires: 'Cover ends',
  reported: 'Reported', symptom: 'Problem', channel: 'Reported by', severity: 'Severity', decision: 'Coverage decision', visit: 'Visit', confirmation: 'Client confirmation'};

function projectWorkspace(d, tabs, active, panel) {
  const link = key => {
    const tab = tabs.find(t => t.key === key);
    if (!tab) return '';
    const count = key === 'tasks' ? d.data.tasks.open : key === 'site' ? d.data.snags?.open : 0;
    return `<button type="button" role="tab" aria-selected="${active === key}" data-pp="tab" data-tab="${key}">${esc(tab.label)}${count ? `<span class="pp-tab-count">${Number(count)}</span>` : ''}</button>`;
  };
  const jump = (key, name) => !d.as_role && navCanOpen('workmgmt') ?
    `<button type="button" data-ops-work="${key}">${name}</button>` : '';
  const groups = [
    ['Plan', link('tasks') + link('schedule') + link('progress') + link('rules') + jump('milestones', 'Milestones'), ['tasks', 'schedule', 'progress', 'rules']],
    ['Design & files', link('files') + link('selection') + link('drawing_pin') + jump('drawings', 'Drawings'), ['files', 'selection', 'drawing_pin']],
    ['Site', link('site') + link('handover') + link('warranty') + link('service_case') + jump('rfiboq', 'Questions & quantities'), ['site', 'handover', 'warranty', 'service_case']],
    ['Costs', link('money') + link('scope_change'), ['money', 'scope_change']],
    ['People & client', link('team') + link('chat') +
      (!d.as_role && typeof PA_ROLES !== 'undefined' && PA_ROLES.includes(state.user?.role) ? '<button type="button" data-ops-portal="chat">Client portal</button>' : ''), ['team', 'chat']]
  ];
  // Wide screens: one row of groups, with the pages of the open group under it. Phones: one menu that lists every page.
  const menu = `<nav class="ops-nav" aria-label="Project sections"><div class="ops-groups" role="tablist" aria-label="Project pages">
    <div class="ops-group ops-home">${link('overview')}</div>${groups.map(([name, html, keys]) => html ?
      `<div class="ops-group${keys.includes(active) ? ' on' : ''}"><button type="button" class="ops-group-name" data-ops-group>${name}</button><div class="ops-pages">${html}</div></div>` : '').join('')}</div></nav>`;
  const narrow = typeof opsNarrow !== 'undefined' && opsNarrow.matches;
  return `<div class="ops-shell"><details class="ops-menu"${narrow ? '' : ' open'}><summary>Project pages: ${esc(tabs.find(t => t.key === active).label)}</summary>${menu}</details><div class="ops-body">${panel}</div></div>`;
}

const opsNarrow = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(max-width:960px)') : {matches: false};
opsNarrow.addEventListener?.('change', () => {   // turning a tablet must never leave the wide layout without its menu
  const menu = document.querySelector('.ops-menu');
  if (menu) menu.open = !opsNarrow.matches;
});

function projectWidgets(d) {
  const {tasks, snags, money} = d.data;
  const all = tasks?.completion?.overall?.All;
  const widgets = [];
  if (tasks) {
    widgets.push(['progress', 'Completion', all ? Math.round(100 * all.done / all.total) + '%' : '—', all ? `${all.done} of ${all.total} tasks` : 'No tasks yet', all]);
    widgets.push(['tasks', 'Open tasks', tasks.open, tasks.overdue + ' overdue']);
  }
  if (tasks?.milestone && !d.as_role && navCanOpen('workmgmt')) {
    widgets.push(['milestones', 'Next milestone', plDate(tasks.milestone.date), tasks.milestone.title]);
  }
  if (snags) widgets.push(['site', 'Open snags', snags.open, 'Inspect site work']);
  if (money) widgets.push(['money', 'Spent so far', ppRs(money.cost_to_date_paise), 'Open accounting']);
  if (!widgets.length) return '';
  const order = new Map(d.widgets.map((item, index) => [item.key, {...item, index}]));
  const selected = widgets.filter(([key]) => order.has(key)).sort(([a],[b]) => order.get(a).index - order.get(b).index);
  return `<div class="ops-grid">${selected.map(([key, title, value, sub, bar]) =>
      `<button type="button" ${key === 'milestones' ? 'data-ops-work="milestones"' : 'data-pp="tab"'} data-tab="${key}" class="${order.get(key).wide ? 'ops-wide' : ''}">${title}<strong>${esc(String(value))}</strong>
      ${bar ? `<progress value="${bar.done}" max="${bar.total}"></progress>` : ''}<span class="muted">${esc(sub)}</span></button>`).join('')}</div>${personalDashboard(d)}`;
}

function projectRegister(d, key) {
  const tasks = d.data.tasks;
  const open = t => `<button type="button" class="pp-back" data-ops-task="${Number(t.id)}">${esc(t.title)} · ${esc(t.workflow_step || statusWords(t.status))}</button>`;
  const bar = n => `<progress max="${n.total}" value="${n.done}" aria-hidden="true"></progress>`;
  if (key === 'progress') {
    const add = deliveryWriteAllowed(d) ? `<section class="panel panel-body" id="ppAreaAdd"><div class="panel-title">Add a room or trade</div><p class="muted">Add each room and each trade once. Tasks, snags and reports can then be put under them.</p>${deliveryAreaForm()}</section>` : '';
    return add + `<div class="ops-grid pp-progress">${['rooms','trades'].map(group =>
        `<section class="panel panel-body"><h3>${group === 'rooms' ? 'Rooms & areas' : 'Trades'}</h3>${Object.entries(tasks.completion[group]).map(([name, n]) =>
          `<details><summary><span>${esc(name === 'Unclassified' ? (group === 'rooms' ? 'No room yet' : 'No trade yet') : name)} · ${n.done}/${n.total}</span>${bar(n)}</summary>${tasks.all_items.filter(t => (t[group.slice(0,-1)] || 'Unclassified') === name && t.status !== 'cancelled').map(open).join('<br>')}</details>`).join('') || '<p class="muted">Add a task to this project to see progress here.</p>'}</section>`).join('')}</div>
          <p class="muted">Done tasks out of all tasks, leaving out cancelled ones.</p>
          ${tasks.quantities.length ? `<section class="panel panel-body"><h3>Installed quantities</h3>
            ${tasks.quantities.map(q => `<p>${esc(q.unit)} · ${wmQty(q.completed)} of ${wmQty(q.planned)}</p>`).join('')}</section>` : ''}
          ${tasks.open + tasks.done > tasks.all_items.length ? '<p>Counts include all tasks. Only the first page of tasks is listed here.</p>' : ''}${projectWeights(d)}${deliveryDirectory(d)}`;
  }
  const rows = tasks.register.filter(t => t.task_type === key);
  const notes = {
    handover: `Readiness check · ${tasks.open} open tasks${d.data.snags ? ' · ' + d.data.snags.open + ' open snags' : ''}. Completing a check does not close this project.`,
    scope_change: 'Write what the client asked for, add its price, then add it to the contract value once they agree.',
    selection: 'Use Files & Portal to share options and collect a client decision. Task completion records internal work only.',
    drawing_pin: 'Page and position are measured from the top left of the selected revision.',
    service_case: 'Internal service history. Confirm coverage with the supplier before making a commitment.',
    warranty: 'Record cover dates and set a task reminder for follow-up.'
  };
  const canAdd = !d.as_role && roleIn('TASK_CREATE_ROLES');
  const hidden = ['document_id', 'revision_id', 'original_pin', 'warranty_id', 'release_key', 'issue'];
  const facts = t => Object.entries(t.fields).filter(([name, v]) => v && !hidden.includes(name)).map(([name, v]) =>
    `<div><dt>${esc(operationFields[name] || statusWords(name))}</dt><dd>${esc(/^\d{4}-\d{2}-\d{2}$/.test(v) ? dayText(v) : v)}</dd></div>`).join('');
  const where = t => [t.room, t.trade, t.assignee || 'Unassigned'].filter(Boolean).map(x => `<span>${esc(x)}</span>`).join('');
  return `<section class="panel pp-register"><div class="panel-head"><div><div class="panel-title">${operationNames[key]}</div><p class="panel-sub">${esc(notes[key])}</p></div>
    <div class="row-actions">${key === 'selection' && !d.as_role && PA_ROLES.includes(state.user.role) ? '<button class="btn btn-secondary" type="button" data-ops-portal>Open client files and decisions</button>' : ''}
    ${canAdd ? `<button type="button" class="btn btn-primary" data-ops-new="${key}">${operationAdd[key]}</button>` : ''}</div></div>
    <div class="panel-body">
    ${key === 'handover' ? deliveryPack(d) : ''}
    ${key==='selection'?compareMaterials(rows):''}
    ${key === 'warranty' && rows.length ? `<label class="pp-filter">Coverage<select class="form-input" data-coverage><option value="">All</option>
      ${['Active','Upcoming','Expiring within 30 days','Expired','Unconfirmed'].map(x => '<option>' + x + '</option>').join('')}</select></label>` : ''}
    <div class="pp-entries">${rows.map(t =>
      `<article class="ops-row" ${key === 'warranty' ? `data-cover="${coverageLabel(d.today,t.fields)}"` : ''}><div class="pp-entry-head"><button type="button" class="pp-back" data-ops-task="${Number(t.id)}">${esc(t.title)}</button>${typeof tpDueChip === 'function' ? tpDueChip(t) : ''}</div>
        <p class="pp-where">${t.workflow_step ? pill(t.workflow_step, 'gray') : typeof tpStatusPillHtml === 'function' ? tpStatusPillHtml(t.status) : pill(statusWords(t.status), 'gray')}${where(t)}</p>${facts(t) ? `<dl class="pp-spec">${facts(t)}</dl>` : ''}
        ${key === 'drawing_pin' ? drawingPreview(t.fields, !t.pdf, false) : ''}<div class="pp-entry-state">${deliveryState(d,t)}</div></article>`).join('')}</div>
    ${rows.length ? '' : `<p class="pp-none">${operationEmpty[key]}</p>`}</div></section>`;
}

document.addEventListener('change', e => {
  if (e.target.matches('[data-ops-switch]')) openProject(Number(e.target.value), state.pp.tab);
});

document.addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (!btn) return;
  const data = btn.dataset;
  if (btn.matches('[data-ops-group]')) {   // a group opens its first page
    btn.parentElement.querySelector('.ops-pages button')?.click();
    return;
  }
  if (btn.matches('[data-ops-portal]')) {
    state.pp.tab = 'files';
    state.pa.tab = data.opsPortal || 'files';
    state.pa.focus = true;
    paLoad(state.pp.id);
  }
  if (data.opsTask) openTaskDetailDrawer(Number(data.opsTask));
  if (data.opsNew) openTaskPanel({projectId: state.pp.id, prefill: {task_type: data.opsNew}});
  if (data.opsWork) {
    ovSetScope(state.pp.data.project);
    state.wm.tab = data.opsWork;
    state.wm.loaded = false;
    switchView('workmgmt');
  }
  if (data.opsAutomations && navCanOpen('automations')) {
    state.opsMode = data.opsAutomations;
    state.wf.list = null;
    state.opsTemplates = null;
    switchView('automations');
  }
  if (data.opsMode) {
    if (data.opsMode === 'projects') state.opsTemplates = null;
    state.opsMode = data.opsMode;
    render();
  }
});

/* A step's stored name as a button: "send_internal_review" reads "Send internal review". */
const opsStepName = name => { const said = String(name || '').replaceAll('_', ' ').trim(); return said.charAt(0).toUpperCase() + said.slice(1); };

function runSummary(run) {
  if (!run) return '';
  const spent=m=>m<60?`${m} min`:m<1440?`${Math.round(m/60)} h`:paCount(Math.round(m/1440),'day','days');
  const elapsed=run.review_minutes?`<p>Waited ${spent(Number(run.review_minutes))} for approvals so far.</p>`:'';
  if (run.pending) return elapsed+'<p role="status">Sent. It moves on after approval in Inbox.</p>';
  return elapsed+`<p>${[run.working_days?`At this step for ${paCount(run.working_days,'working day','working days')}`:'At this step since today',run.repeat_steps?`sent back ${paCount(run.repeat_steps,'time','times')}`:'',run.handoff?'next: '+esc(run.handoff):''].filter(Boolean).join(' · ')}</p>
    ${run.working_days>=5?'<strong>Manager review due</strong>':run.working_days>=2?'<strong>Follow-up due</strong>':''}
    ${run.followup ? `<p>${run.spawned ? 'Created task #' + Number(run.spawned.task_id) : 'On first approved completion'} · ${esc(run.followup.title)} · due ${run.followup.days} days after completion</p>` : ''}
    ${run.waiting_on.length ? `<p>Waiting for · ${esc(run.waiting_on.join(', '))}</p>` : ''}
    ${run.next.map(a => `<div>${esc(a.action.replaceAll('_',' '))} · ${esc(a.people.join(', ') || 'No eligible person. Check project membership.')}
      ${a.proof.length ? ' · ' + esc(a.proof.map(k => k.replaceAll('_',' ')).join(', ')) : ''}</div>`).join('')}
    <small class="muted">${run.last_action ? esc(run.last_action.replaceAll('_',' ') + ' · ' + run.last_actor) : 'Started'} · ${esc(time(run.entered_at))}</small>`;
}

function taskFlowPanel(task) {
  const w = task.automation;   // the server lists only the steps, and the upgrade, that this person's role may ask for
  const proof = key => {
    if (key === 'different_person') return '<p class="muted">Somebody else has to do this step, not the person who did the last one.</p>';
    if (key === 'photo') return `<label>Project photo<select class="form-input" name="photo_document_id" required>
      <option value="">${w.photos.length ? 'Choose a photo' : 'No photo in this project yet'}</option>
      ${w.photos.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select></label>
      <button type="button" class="btn btn-secondary btn-sm" data-project-file="${Number(task.project_id)}" data-photo-only="1">Add a photo</button>`;
    return `<label>${esc(key === 'signoff' ? 'Sign-off reference (internal only)' : key)}
      <input class="form-input" name="${key === 'signoff' ? 'signoff_by' : esc(key)}" minlength="${key === 'comment' ? 3 : 1}" maxlength="500" required></label>`;
  };
  return `<section class="tp-section"><strong>${esc(w.name)} v${w.version} · ${esc(w.label)}</strong>
    ${runSummary(w)}
    ${w.actions.length ? w.actions.map(a => `<form class="ops-row" data-ops-propose="work_transition">
      <input type="hidden" name="expected_revision" value="${Number(task.revision_no)}"><input type="hidden" name="target_id" value="${Number(task.id)}"><input type="hidden" name="workflow_key" value="${esc(w.key)}">
      <input type="hidden" name="transition" value="${esc(a.name)}">${(a.requires || []).map(proof).join('')}
      <button class="btn btn-primary btn-sm">${esc(opsStepName(a.name))}</button><p role="status"></p></form>`).join('') :
      '<p class="muted">No further action for you at this step.</p>'}
    ${w.upgrade?`<details><summary>Review upgrade to v${w.upgrade.version}</summary>
      <p>Keep ${esc(w.label)} and previous evidence. New actions apply after approval.</p>
      ${w.upgrade.actions.map(a=>`<p>${esc(a.name)} · ${esc(a.roles.join(', '))} · ${esc((a.requires||[]).join(', ')||'No proof required')}</p>`).join('')}
      <form data-ops-propose="work_upgrade"><input type="hidden" name="task_id" value="${task.id}"><input type="hidden" name="step" value="${esc(w.step)}">
      <input type="hidden" name="revision" value="${task.revision_no}"><input type="hidden" name="version" value="${w.upgrade.version}">
      <button class="btn btn-secondary">Propose upgrade</button><p role="status"></p></form></details>`:''}
    ${w.history.map(r => `<div>${esc(r.action)} · ${esc(r.actor)}</div>`).join('')}</section>`;
}

function automationShortcut(mode) {
  if (!navCanOpen('automations')) return '';
  const label = mode === 'runs' ? 'View automations' : 'Manage automations';
  return `<button type="button" class="${mode === 'runs' ? 'pp-back' : 'btn btn-secondary'}" data-ops-automations="${mode}">${label}</button>`;
}

function operationsHub() {
  const mode = state.opsMode || 'tasks';
  const tabs = [['tasks','Task automation'],['projects','Project automation'],['rules','Project rules'],['runs','Monitor']];
  const bar = `<div class="ov-chips section-gap">${tabs.map(([k,label]) =>
    `<button type="button" class="ov-chip" aria-pressed="${mode === k}" data-ops-mode="${k}">${label}</button>`).join('')}</div>`;
  if (mode === 'tasks') return bar + wfTabView();
  if(mode==='rules'){
    const projects=state.projects.filter(p=>!state.scope || p.id===state.scope.project_id);
    return bar+`<section class="panel panel-body"><h3>Project rules</h3>
      <p>Choose a project to review conditions, pause a rule or prepare a follow-up task.</p>
      ${projects.map(p=>`<button class="btn btn-secondary" data-project-rules="${p.id}">${esc(p.name)}</button>`).join(' ')||'No matching projects.'}</section>`;
  }
  if (mode === 'runs') {
    const rows = (state.tasks || []).filter(t => t.workflow_step && (!state.scope || t.project_id === state.scope.project_id));
    return bar + `<section class="panel panel-body"><h3>${esc(state.scope?.name || 'All projects')} · Automated tasks</h3>
      <p>${rows.filter(t=>t.run?.pending).length} in Inbox · ${rows.filter(t=>t.run?.waiting_on.length).length} blocked ·
      ${rows.filter(t=>t.run?.working_days>=5).length} due for manager review · ${rows.reduce((sum,t)=>sum+(t.run?.repeat_steps||0),0)} repeated steps</p>
      <p class="muted">Follow up after 2 working days in a step. Review with the manager after 5.</p>
      ${rows.map(t => `<div class="ops-row"><button class="pp-back" data-ops-task="${t.id}">${esc(t.title)}</button>
        · ${esc(t.run?.label || t.workflow_step)} · ${esc(t.assignee || 'Unassigned')} · ${esc(t.project)}${runSummary(t.run)}</div>`).join('') || '<p>No automated tasks in this view yet.</p>'}</section>`;
  }
  if (!state.opsTemplates || state.opsTemplates.session !== state.session) {
    const load = state.opsTemplates = {session: state.session};
    Promise.all([api('/api/work/templates'), api('/api/work/workflows')]).then(([rows,flows]) => {
      load.rows = rows;
      load.flows = flows.filter(w => w.applies_to.target === 'task');
    }).catch(err => { load.error = err.message; })
      .finally(() => { if (state.view === 'automations' && load.session === state.session) render(); });
  }
  const {rows,error} = state.opsTemplates;
  if (!rows) return bar + (error ? `<p role="alert">${esc(error)}</p><button class="btn" data-ops-retry>Retry</button>` : '<p>Loading templates…</p>');
  return bar + `<section class="panel panel-body">
    <h3>Project templates</h3><p>Preview the stages and tasks before sending a project plan to Inbox. Each template applies once per project.</p>
    <details><summary>Create a project automation</summary>
      <form data-ops-propose="work_template_publish">
        <label>Template name<input class="form-input" name="name" required maxlength="100"></label>
        <label>Unique key (lowercase letters and underscores)<input class="form-input" name="key" required pattern="[a-z][a-z_]{1,39}"></label>
        <label>Stages and tasks, one pair per line. Move to the next field to set dates, dependencies and automation. Editing the list resets these settings.
        <textarea class="form-input" required name="steps" rows="5" placeholder="Design | Prepare concept&#10;Design | Review drawings&#10;Site | Check measurements"></textarea></label>
        <div data-ops-planner></div>
        <button class="btn btn-primary">Propose template</button><p role="status"></p>
      </form></details>
    ${rows.map(t => `<details class="ops-row"><summary>${esc(t.name)} v${t.version} · ${t.definition.tasks.length} tasks</summary>
      ${t.definition.stages.map(s => `<strong>${esc(s.name)}</strong><ul>${t.definition.tasks.filter(a => a.stage === s.key).map(a =>
        `<li>${esc(a.title)} · Day ${1 + (a.offset_days || 0)} · ${a.duration_days || 0} days${a.workflow_key ? ' · ' + esc(a.workflow_key) + ' v' + a.workflow_version : ''}
        ${a.followup ? ` · Creates “${esc(a.followup.title)}” once on completion, due in ${a.followup.days} days` : ''}
        ${(t.definition.links || []).filter(l => l.succ === a.key).map(l => ' · After ' + esc(t.definition.tasks.find(task => task.key === l.pred)?.title || '')).join('')}</li>`).join('')}</ul>`).join('')}
      <form data-ops-propose="work_apply_template"><input type="hidden" name="template_key" value="${esc(t.key)}">
        <input type="hidden" name="template_version" value="${t.version}">
        <label>Project<select class="form-input" required name="project_id"><option value="">Choose project</option>
          ${state.projects.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select></label>
        <div data-owners></div>
        <label>Start date<input type="date" class="form-input" required name="start_date"></label>
        <div data-template-dates></div><button type="submit" class="btn btn-primary" data-template-submit>Propose plan</button><p role="status"></p>
      </form></details>`).join('') || '<p>No published templates yet.</p>'}</section>`;
}

// site_issue_approval -> Site issue approval
const senseWords = key => { const words = String(key || '').replaceAll('_', ' ').trim(); return words.charAt(0).toUpperCase() + words.slice(1); };

function taskAutomationPreview(opts, key) {
  const flow = opts.automations.find(w => w.key === key);
  if (!flow) return '<p>Refresh the automation list.</p>';
  const members = opts.project_context?.members || [];
  const step = key => (flow.statuses || flow.definition?.statuses || []).find(s => s.key === key)?.label || senseWords(key);
  const proof = {photo: 'a photo', measurement: 'a measurement', comment: 'a comment', signoff: 'a sign-off', different_person: 'a different person from the last step'};
  return `<details open><summary>Review steps and required proof</summary>
    ${flow.transitions.map(a => {
      const names = members.filter(m => a.roles.includes(m.role)).map(m => m.display_name);
      return `<p><strong>${esc(senseWords(a.name))}</strong>: from ${esc(step(a.from))} to ${esc(step(a.to))}
        <br>${esc(names.join(', ') || 'No matching team member. Check project membership.')}
        <br>Needs ${esc((a.requires || []).map(k => proof[k] || senseWords(k)).join(', ') || 'nothing else')}</p>`;
    }).join('')}</details>`;
}

document.addEventListener('input', e => {
  if (!e.target.matches('[data-ops-propose=work_template_publish] textarea')) return;
  const planner = e.target.form.querySelector('[data-ops-planner]');
  try {
    const plan = projectSteps(e.target.value);
    planner.innerHTML = plan.tasks.map((t, i) => `<fieldset class="ops-row"><legend>${i + 1}. ${esc(t.title)}</legend>
      <label>Days from start<input class="form-input" type="number" name="start_${i}" min="0" max="3650" value="${i}" required></label>
      <label>Duration in days<input class="form-input" type="number" name="duration_${i}" min="0" max="3650" value="1" required></label>
      <label>Task automation<select class="form-input" name="flow_${i}"><option value="">Standard task</option>
        ${state.opsTemplates.flows.map(w => `<option value="${esc(w.key)}">${esc(w.name)} v${w.version}</option>`).join('')}</select></label>
      <label>On first approved completion, create a task (optional)<input class="form-input" maxlength="400" name="after_${i}" placeholder="Requires a task automation"></label>
      <label>Days until follow-up is due<input class="form-input" name="days_${i}" type="number" min="0" max="3650" value="0" required></label>
      ${i ? 'Wait for completion of' : ''}${plan.tasks.slice(0,i).map(pre =>
        `<label><input type="checkbox" name="wait_${i}" value="${pre.key}"> ${esc(pre.title)}</label>`).join('')}
    </fieldset>`).join('');
  } catch (err) { planner.textContent = err.message; }
});

function projectSteps(steps, form) {
  const stages = [], tasks = [];
  for (const line of steps.trim().split('\n').filter(s => s.trim())) {
    const [name,title,extra] = line.split('|').map(s => s.trim());
    if (!name || !title || extra !== undefined) throw new Error('Enter one stage and task per line, separated by |.');
    let stage = stages.find(s => s.name === name);
    if (!stage) {
      stage = {key: 'stage_' + stages.length, name};
      stages.push(stage);
    }
    tasks.push({key: 'task_' + tasks.length, stage: stage.key, title, offset_days: tasks.length, duration_days: 1});
  }
  const links = [];
  if (form) tasks.forEach((t, i) => {
    if (!form.has('start_' + i)) throw new Error('Review the dates for each step first.');
    t.offset_days = Number(form.get('start_' + i));
    t.duration_days = Number(form.get('duration_' + i));
    const flow = state.opsTemplates.flows.find(w => w.key === form.get('flow_' + i));
    if (flow) Object.assign(t, {workflow_key: flow.key, workflow_version: flow.version});
    const after = form.get('after_' + i)?.trim();
    if (after && !flow) throw new Error('Choose a task automation for ' + t.title + ' before adding a follow-up.');
    if (after) t.followup = {title: after, days: Number(form.get('days_' + i))};
    for (const pred of form.getAll('wait_' + i)) links.push({pred, succ: t.key, kind:'hard'});
  });
  return {stages,tasks,links};
}

document.addEventListener('click', e => {
  if (e.target.closest('[data-ops-retry]')) {
    state.opsTemplates = null;
    render();
  }
});

document.addEventListener('submit', async e => {
  const form = e.target;
  const kind = form.dataset.opsPropose;
  if (!kind) return;
  e.preventDefault();
  const submit = form.querySelector(kind === 'work_apply_template' ? '[data-template-submit]' : 'button');
  const message = form.querySelector('[role=status]');
  if (submit.disabled) return;
  submit.disabled = true;
  try {
    const values = Object.fromEntries(new FormData(form));
    let data;
    if(kind==='work_upgrade') {
      data={step:values.step,task_id:Number(values.task_id),revision:Number(values.revision),version:Number(values.version)};
    } else if (kind === 'work_transition') {
      const {workflow_key, expected_revision, target_id, transition, ...evidence} = values;
      if (evidence.photo_document_id) evidence.photo_document_id = Number(evidence.photo_document_id);
      data = {workflow_key, expected_revision: Number(expected_revision), target: 'task', target_id: Number(target_id), transition, evidence};
    } else if (kind === 'work_template_publish') {
      if (state.opsTemplates.rows.some(t => t.key === values.key)) throw new Error('Choose a new key. This one is already published.');
      data = {key: values.key, name: values.name, definition: projectSteps(values.steps, new FormData(form))};
    } else {
      const {template_key, start_date, project_id, template_version} = values;
      const owners = Object.fromEntries([...form.querySelectorAll('[data-owner]')].filter(el => el.value)
        .map(el => [el.dataset.owner, Number(el.value)]));
      data = {template_key, start_date, owners, project_id:Number(project_id), template_version:Number(template_version)};
    }
    const intent = kind === 'work_apply_template' ? JSON.stringify({kind, data}) : null;
    let pending = intent === null ? null : opsApplyPendingRequests.get(form);
    if (intent !== null && pending?.intent !== intent) {
      pending = {intent, key: formRequestKey()};
      opsApplyPendingRequests.set(form, pending);
    }
    const result = await api('/api/work/propose', {method: 'POST', body: JSON.stringify({
      kind, data, request_key: pending?.key || formRequestKey()
    })});
    if (intent !== null) opsApplyPendingRequests.delete(form);
    if (kind === 'work_transition') {
      form.parentElement.querySelectorAll('button').forEach(button => { button.disabled = true; });
      const task = state.tasks?.find(row => row.id === data.target_id);
      if (task?.run && !result.queued) task.run.pending = true;
    }
    delete form.dataset.edited;   // sent: closing the panel must not ask about it
    message.textContent = result.queued ? 'Saved on this device. Waiting to send.' : `Ticket #${result.ticket_id} sent to Inbox for approval.`;
  } catch (err) {
    message.textContent = err.message;
    submit.disabled = false;
  }
});

function drawingPreview(fields, image, editable = true) {
  const id = Number(fields.document_id);
  if (!id) return '';
  return `<div class="ops-drawing"><a href="/api/documents/${id}/file" target="_blank" rel="noopener">Download tagged drawing</a>
    <button type="button" class="btn btn-secondary" data-pdf="${!image}" data-sheet="${Number(fields.page || 1)}" data-ops-preview="${id}" data-editable="${editable}"
      data-x="${Number(fields.x)}" data-y="${Number(fields.y)}">${image ? (editable ? 'Place pin on image' : 'Show image pin') : (editable ? 'Load PDF page' : 'Show PDF pin')}</button>
    <div class="pin-window"><canvas hidden></canvas></div><span role="status"></span></div>`;
}

document.addEventListener('click', async e => {
  const btn = e.target.closest('[data-ops-preview]');
  if (!btn) return;
  const canvas = btn.parentElement.querySelector('canvas'), message = btn.parentElement.querySelector('span');
  btn.disabled = true;
  try {
    const sheet = btn.dataset.editable === 'true' ? Number(document.getElementById('tp-tf-page').value) : Number(btn.dataset.sheet);
    if (!Number.isInteger(sheet) || sheet < 1) throw new Error('Choose a valid page.');
    const url = '/api/documents/' + Number(btn.dataset.opsPreview) + '/file';
    const response = await fetch(url + (btn.dataset.pdf === 'true' ? '?drawing_page=' + sheet : ''));
    if (!response.ok) throw new Error('File unavailable.');
    const image = await createImageBitmap(await response.blob());
    if (!canvas.isConnected) { image.close(); return; }
    const ratio = Math.min(1, 1600 / Math.max(image.width, image.height));
    const width=Math.max(1,Math.round(image.width*ratio)),height=Math.max(1,Math.round(image.height*ratio));
    let angle=0, crop=false, px=Number(btn.dataset.x),py=Number(btn.dataset.y), inverse;
    const ctx=canvas.getContext('2d');
    const draw=(x,y)=>{
      px=x;py=y;
      const factor=crop?0.5:1;
      canvas.width=Math.round((angle%180?height:width)*factor);
      canvas.height=Math.round((angle%180?width:height)*factor);
      ctx.translate(canvas.width/2,canvas.height/2);
      ctx.rotate(angle*Math.PI/180);
      ctx.translate(-width/2,-height/2);
      inverse=ctx.getTransform().inverse();
      ctx.drawImage(image,0,0,width,height);
      if (!Number.isFinite(x) || !Number.isFinite(y)) return;
      ctx.beginPath();
      ctx.arc(width * x / 100, height * y / 100, width / 45, 0, 2 * Math.PI);
      ctx.fillStyle = getComputedStyle(canvas).getPropertyValue('--sense-amber');
      ctx.fill();
      ctx.lineWidth = canvas.width / 200;
      ctx.strokeStyle = getComputedStyle(canvas).getPropertyValue('--text-primary');
      ctx.stroke();
    };
    canvas.hidden = false;
    draw(px,py);
    const tools=document.createElement('div');
    tools.className='row-actions';
    for(const label of ['Rotate 90°','Zoom 2×','Crop centre']){
      const control=document.createElement('button');
      control.type='button';control.className='btn btn-secondary';control.textContent=label;
      control.onclick=()=>{
        if(label.startsWith('Rotate'))angle=(angle+90)%360;
        else if(label.startsWith('Zoom'))control.textContent=canvas.classList.toggle('zoom-in')?'Fit page':label;
        else {crop=!crop;control.textContent=crop?'Full drawing':label;}
        draw(px,py);
      };
      tools.append(control);
    }
    canvas.parentElement.before(tools);
    btn.hidden = true;
    if (btn.dataset.editable === 'true') {
      message.textContent = Number.isFinite(px) && Number.isFinite(py) ? 'Pin placed. Tap another spot to move it.' : 'Tap the spot on the drawing where the pin goes.';
      canvas.addEventListener('click', event => {
        const box = canvas.getBoundingClientRect();
        const pos=inverse.transformPoint({x:(event.clientX-box.left)*canvas.width/box.width,y:(event.clientY-box.top)*canvas.height/box.height});
        const x=Math.max(0,Math.min(100,Math.round(10000*pos.x/width)/100));
        const y=Math.max(0,Math.min(100,Math.round(10000*pos.y/height)/100));
        for (const [key,value] of Object.entries({x,y})) {
          tpState.draft.type_fields[key] = String(value);
          document.getElementById('tp-tf-' + key).value = String(value);
        }
        draw(x,y);
        message.textContent = 'Pin placed. Tap another spot to move it.';
      });
    }
  } catch (_) {
    message.textContent = 'Check the page number or download the drawing to inspect the position.';
    btn.disabled = false;
  }
});

const projectWidgetTitles = {progress:'Completion', tasks:'Open tasks', milestones:'Next milestone', site:'Open snags', money:'Spent so far'};

function projectLayoutEditor() {
  const roles = Object.keys(state.widgetOptions);
  if (!roles.length) return '';
  return `<form id="opsLayoutEditor" class="panel-body"><h3>Project dashboard layouts</h3>
    <p>Choose the widgets each role sees. Project warnings stay visible. Changes go to Inbox for approval.</p>
    <label>Dashboard role<select class="form-input" name="audience">${roles.map(r =>
      `<option value="${esc(r)}">${esc(r === 'admin' ? 'Owner' : r.replaceAll('_',' '))}</option>`).join('')}</select></label>
    <div data-layout-rows>${projectWidgetRows(roles[0])}</div>
    <details class="ops-layout"><summary>Preview desktop and phone layouts</summary><div data-layout-preview></div></details>
    <div class="row-actions"><button type="button" class="btn btn-secondary" data-layout-move="reset">Reset to approved</button>
    <button class="btn btn-primary">Propose dashboard layout</button></div><p role="status"></p></form>`;
}

function projectWidgetRows(role) {
  const options = state.widgetOptions[role];
  const approved = state.projectControls.dashboard_layouts?.[role] || options.map(key => ({key}));
  const rows = [...approved, ...options.filter(key => !approved.some(r => r.key === key)).map(key => ({key, hidden:true}))];
  return rows.filter(r => options.includes(r.key)).map(r =>
    `<div class="ops-row row-actions" data-layout-key="${esc(r.key)}">
      <label><input type="checkbox" name="visible"${r.hidden ? '' : ' checked'}> ${projectWidgetTitles[r.key]}</label>
      <label><input type="checkbox" name="wide"${r.wide ? ' checked' : ''}> Full width</label>
      <button type="button" class="btn btn-secondary btn-sm" data-layout-move="up" aria-label="Move ${projectWidgetTitles[r.key]} up">↑</button>
      <button type="button" class="btn btn-secondary btn-sm" data-layout-move="down" aria-label="Move ${projectWidgetTitles[r.key]} down">↓</button>
    </div>`).join('');
}

function readLayout(form) {
  return Array.from(form.querySelectorAll('[data-layout-key]')).filter(row => row.querySelector('[name=visible]').checked)
    .map(row => ({key:row.dataset.layoutKey, wide:row.querySelector('[name=wide]').checked}));
}

function previewLayout(form) {
  const preview = form.querySelector('[data-layout-preview]');
  const cards = readLayout(form).map(item =>
    `<span class="${item.wide ? 'ops-wide' : ''}">${projectWidgetTitles[item.key]}</span>`).join('');
  preview.innerHTML = cards ? `<p>Desktop</p><div class="ops-grid ops-preview">${cards}</div>
    <p>Phone</p><div class="ops-grid ops-preview ops-phone">${cards}</div>` : 'Select a widget to preview the dashboard.';
}

document.addEventListener('toggle', e => {
  if (e.target.matches?.('#opsLayoutEditor details') && e.target.open) previewLayout(e.target.closest('form'));
}, true);

document.addEventListener('click', e => {
  const btn = e.target.closest('[data-layout-move]');
  if (!btn) return;
  const form = btn.form, row = btn.closest('[data-layout-key]');
  if (!row) {
    form.querySelector('[data-layout-rows]').innerHTML = projectWidgetRows(form.elements.audience.value);
    previewLayout(form);
    return;
  }
  if (btn.dataset.layoutMove === 'up') row.previousElementSibling?.before(row);
  else row.nextElementSibling?.after(row);
  btn.focus();
  previewLayout(form);
});

document.addEventListener('change', e => {
  const form = e.target.form;
  if (form?.id !== 'opsLayoutEditor') return;
  if (e.target.name === 'audience') form.querySelector('[data-layout-rows]').innerHTML = projectWidgetRows(e.target.value);
  previewLayout(form);
});

document.addEventListener('submit', async e => {
  const form = e.target;
  if (form.id !== 'opsLayoutEditor') return;
  e.preventDefault();
  const button = form.querySelector('.btn-primary'), message = form.querySelector('[role=status]');
  if (button.disabled) return;
  const widgets = readLayout(form);
  if (!widgets.length) { message.textContent = 'Choose at least one widget.'; return; }
  button.disabled = true;
  try {
    const dashboard_layouts = {[form.elements.audience.value]: widgets};
    const r = await api('/api/projects/controls', {method:'POST', body:JSON.stringify({dashboard_layouts})});
    delete form.dataset.edited;
    message.textContent = `Dashboard layout sent to Inbox. Ticket #${r.ticket_id}.`;
    state.projectControls = null;
    state.widgetOptions = null;
    form.querySelectorAll('button, select, input').forEach(el => { el.disabled = true; });
  } catch (err) { message.textContent = err.message; button.disabled = false; }
});

async function loadTemplateProjectTeam(form) {
  const project = form.elements.project_id;
  const pid = project.value, mount = form.querySelector('[data-owners]');
  const button = form.querySelector('[data-template-submit]');
  const request = {};
  opsTemplateTeamRequests.set(form, request);
  button.disabled = true;
  form.querySelector('[data-template-dates]').replaceChildren();
  mount.textContent = pid ? 'Loading team…' : '';
  if (!pid) return;
  const current = () => opsTemplateTeamRequests.get(form) === request && project.value === pid && mount.isConnected;
  try {
    const data = await api('/api/tasks/form-options?project_id=' + encodeURIComponent(pid));
    if (!current()) return;
    const tpl = state.opsTemplates.rows.find(t => t.key === form.elements.template_key.value);
    const choices = data.project_context.members.map(u =>
      `<option value="${u.id}">${esc(u.display_name)} (@${esc(u.username)})</option>`).join('');
    mount.innerHTML = tpl.definition.tasks.map(t =>
      `<label>${esc(t.title)} · Owner<select class="form-input" data-owner="${esc(t.key)}"><option value="">Unassigned</option>${choices}</select></label>`).join('');
    templateDates(form);
    button.disabled = false;
  } catch (err) {
    if (current()) mount.innerHTML = `<p role="alert">${esc(err.message)}</p>
      <button type="button" class="btn btn-secondary btn-sm" data-template-team-retry>Retry</button>`;
  }
}

document.addEventListener('change', e => {
  if (e.target.matches('[data-ops-propose=work_apply_template] select[name=project_id]')) loadTemplateProjectTeam(e.target.form);
});

document.addEventListener('click',e=>{
  const retry = e.target.closest('[data-template-team-retry]');
  if (retry) {
    loadTemplateProjectTeam(retry.closest('[data-ops-propose=work_apply_template]'));
    return;
  }
  const project=e.target.closest('[data-project-rules]');
  if(project)openProject(Number(project.dataset.projectRules),'rules');
});

function templateDates(form) {
  const preview=form.querySelector('[data-template-dates]');
  const start=form.elements.start_date.value;
  if(!preview || !start)return;
  const rows=state.opsTemplates.rows.find(t=>t.key===form.elements.template_key.value).definition.tasks;
  const owners=new Map(Array.from(form.querySelectorAll('[data-owner]'),el=>[el.dataset.owner,el.value?el.selectedOptions[0].textContent:'']));
  preview.innerHTML=`<strong>${rows.length} tasks · ${rows.filter(t=>!owners.get(t.key)).length} unassigned</strong>`+
    rows.map(t=>{const begin=addDaysIso(start,t.offset_days||0);
      return `<p>${esc(t.title)} · ${esc(dayText(begin))} – ${esc(dayText(addDaysIso(begin,t.duration_days||0)))} · ${esc(owners.get(t.key)||'Unassigned')}</p>`;
    }).join('');
}

document.addEventListener('change',e=>{
  if(e.target.matches('[data-ops-propose=work_apply_template] :is([data-owner],[name=start_date])'))templateDates(e.target.form);
});

/* One file, sent in with an approval to keep it in the project. ``more`` says what else it is, like the revision of a drawing. */
async function sendProjectFile(file, projectId, more = {}, evidence = '') {
  notify('Sending ' + file.name + '…');
  const base64 = await new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(',')[1] || ''); r.onerror = bad; r.readAsDataURL(file); });
  const kept = await api('/api/intake/upload', {method: 'POST', body: JSON.stringify({filename: file.name, base64})});
  return api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: 'intake_file_accept',
    data: {intake_id: kept.id, name: file.name, project_id: projectId, ...more}, evidence: evidence || 'Add ' + file.name + ' to the project'})});
}

/* Add a photo or file to a project: it goes through the same door as Files to sort, already marked with this project, and is
   kept once it is approved. Whoever may approve sees the approval box straight away. */
function pickProjectFile(projectId, photoOnly) {
  const box = document.createElement('input');
  box.type = 'file';
  box.accept = photoOnly ? 'image/jpeg,image/png' : 'image/jpeg,image/png,application/pdf,.csv,.xlsx';
  box.onchange = async () => {
    const file = box.files?.[0];
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) { notify('Choose a file smaller than 8 MB.', true); return; }
    try {
      const asked = await sendProjectFile(file, projectId);
      (state.pp.sentFiles = state.pp.sentFiles || []).push({project: projectId, name: file.name, ticket: asked.ticket_id});
      notify(file.name + ' waits for approval in the Inbox. It is listed here after that.');
      if (state.view === 'project') render();
      if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(asked.ticket_id, 'Add ' + file.name);
    } catch (err) { notify(err.message || 'That file could not be added.', true); }
  };
  box.click();
}
document.addEventListener('click', e => {
  const button = e.target.closest('[data-project-file]');
  if (button) pickProjectFile(Number(button.dataset.projectFile), button.dataset.photoOnly === '1');
});
