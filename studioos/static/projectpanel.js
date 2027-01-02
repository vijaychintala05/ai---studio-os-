'use strict';
/* StudioOS Progressive Project Creation, Invoice-Derived Budgets & Project Controls UI */

const ppFormState = {
  options: null,
  draft: null,
  budgetOpts: null,
  controls: null,
};

async function ppLoadFormOptions() {
  const data = await api('/api/projects/progressive-options');
  ppFormState.options = data;
  state.projectFormOptions = data;
  return data;
}

function ppResetProjectDraft(opts = {}) {
  const boxMoney = paise => inr(paise / 100).replace(/[^\d.,-]/g, '');     // saved money as it stands in a box: 15,00,000 without the sign
  const o = ppFormState.options || state.projectFormOptions || {};
  const pre = opts.prefill || {};
  const defaultStage = pre.stage || o.controls?.default_project_stage || 'Enquiry';
  const companies = o.companies || [];
  ppFormState.draft = {
    name: pre.name || '',
    client_id: pre.client_id ? String(pre.client_id) : '',
    client_new: pre.client && !pre.client_id ? pre.client : '',
    client_name: pre.client_name || '',
    client_phone: pre.client_phone || '',
    project_type: pre.project_type || 'Residential',
    service_type: pre.service_type || 'To be decided',
    stage: defaultStage,
    location: pre.location || '',
    description: pre.description || '',
    manager: pre.manager || '',
    planKey: '', planOwners: {}, milestones: [],
    start_date: pre.start_date || '',
    end_date: pre.end_date || '',
    contract_status: pre.contract_status || 'not_decided',
    contract_value: pre.contract_value_paise != null ? boxMoney(pre.contract_value_paise) : '',
    company_id: pre.company_id ? String(pre.company_id) : (companies.length === 1 ? String(companies[0].id) : (companies[0] ? String(companies[0].id) : '')),
    project_code: pre.project_code || '',
    cost_centre: pre.cost_centre || '',
    budget: pre.approved_budget_paise != null ? boxMoney(pre.approved_budget_paise) : '',
    // The owner's extra project fields: the project page sends [{name, value}], a chat draft sends {name: value}.
    custom: Array.isArray(pre.custom)
      ? Object.fromEntries(pre.custom.map(c => [c.name, String(c.value ?? '')]))
      : (pre.custom && typeof pre.custom === 'object' ? {...pre.custom} : {}),
  };
  // Editing: the same panel, filled with what is saved, so Edit shows every field New project asks for.
  ppFormState.editId = opts.editId || null;
  ppFormState.moneyShown = !opts.editId || 'contract_status' in pre;   // money fields only for those who may see money
  ppFormState.original = opts.editId ? {...ppFormState.draft, custom: {...ppFormState.draft.custom}} : null;
  ppFormState.editBudgetPaise = opts.editId ? (pre.approved_budget_paise ?? null) : null;
}

// A budget is typed by hand unless the owner's control asks for a quote or an approved invoice behind it.
// One rule for the New and Edit panels, so they never disagree about where the budget comes from.
function ppBudgetTyped() {
  const controls = ppFormState.options?.controls || {};
  return controls.budget_from_invoice_only === false;
}

// The owner's extra project fields (Settings → Forms), drawn the same way on New and Edit.
function ppExtraFields() {
  return typeof createFields === 'function' ? createFields('project').filter(f => f.custom) : [];
}
function ppExtraFieldHtml(f, d) {
  if (typeof regControl !== 'function') return '';
  return `<label class="sr-only" for="f-${esc(f.name)}">${esc(f.label)}${f.required ? ' <span class="req-star">*</span>' : ''}</label>${f.required ? '<span class="req-star" aria-hidden="true">*</span>' : ''}${regControl(f, 'f-' + f.name, (d.custom || {})[f.name] || '', 'custom.' + f.name) || ''}`;
}
function ppCustomValues(d) {
  return Object.fromEntries(ppExtraFields().map(f => [f.name, String((d.custom || {})[f.name] ?? '').trim()]));
}
function ppCheckRequiredExtras(d) {
  const values = ppCustomValues(d);
  const missing = ppExtraFields().filter(f => f.required && !values[f.name]).map(f => f.label);
  if (missing.length) throw new Error('Fill in the required fields: ' + missing.join(', ') + '.');
}

// The budget the chosen invoice and margin would give, worked out the way the server does (paise, rounded).
// The Set budget form starts from a typed amount, a quote, or an approved invoice. Only the boxes of the chosen way show.
function ppBudgetResult(form) {
  const out = form?.querySelector('#ppBudResult');
  if (!out) return;
  const way = form.elements.way.value;
  form.querySelectorAll('[data-bud-way]').forEach(box => {
    const on = box.dataset.budWay.split(' ').includes(way);
    box.hidden = !on;
    box.querySelectorAll('input, select').forEach(el => { el.disabled = !on; });
  });
  if (way === 'typed') { out.textContent = ''; return; }
  const opt = form.elements[way === 'quote' ? 'quote_id' : 'invoice_id']?.selectedOptions?.[0];
  const value = Number(opt?.dataset.pretax || 0);
  const full = form.elements.basis.value === 'full_invoice';
  const pct = Number(form.elements.margin_bps_pct.value);
  form.elements.margin_bps_pct.disabled = full;
  if (!full && (!Number.isFinite(pct) || pct < 0 || pct > 90)) { out.textContent = 'Give a target margin from 0 to 90%.'; return; }
  const part = way === 'invoice' && opt?.dataset.part ? `This invoice bills only a part of quote ${opt.dataset.part}, so the budget uses the whole quote, ${inr(value / 100)} before GST. ` : '';
  out.textContent = `${part}The project budget will be ${inr(ppBudgetPaise(form, value) / 100)}.`;
}

function ppBudgetPaise(form, value) {
  const bps = form.elements.basis.value === 'full_invoice' ? 0 : Math.round(Number(form.elements.margin_bps_pct.value) * 100);
  return Math.floor((value * (10000 - bps) + 5000) / 10000);
}

// A choice list that always holds the saved value, so editing never quietly changes it to the first choice.
function ppOptions(list, value) {
  const all = value && !list.includes(value) ? [value, ...list] : list;
  return all.map(t => `<option value="${esc(t)}"${t === value ? ' selected' : ''}>${esc(t)}</option>`).join('');
}

function ppSelectedPlan(d) {
  return ppFormState.options?.templates?.find(t => t.key === d.planKey);
}

function ppPlanPreview(d, expanded = false) {
  const template = ppSelectedPlan(d);
  if (!template) return '';
  const {tasks, stages, links = []} = template.definition;
  const owners = ppFormState.options.plan_owners || [];
  const ownerLabel = u => owners.some(v => v.id !== u.id && v.name === u.name) ? u.name + ' (@' + u.username + ')' : u.name;
  const titles = new Map(tasks.map(t => [t.key, t.title]));
  const lastDay = Math.max(...tasks.map(t => (t.offset_days || 0) + (t.duration_days || 0)));
  const end = addDaysIso(d.start_date, lastDay);
  const count = (n, word) => n + ' ' + word + (n === 1 ? '' : 's');
  const taskRow = task => {
    const start = addDaysIso(d.start_date, task.offset_days || 0);
    const due = addDaysIso(start, task.duration_days || 0);
    const before = links.filter(l => l.succ === task.key).map(l => (l.kind === 'hard' ? 'After ' : 'Preferably after ') + titles.get(l.pred));
    const details = [
      start && dayText(start) + (due === start ? '' : ' – ' + dayText(due)),
      ...before, task.workflow_key && 'Workflow ' + task.workflow_key + ' v' + task.workflow_version,
      task.followup && 'Follow-up · ' + task.followup.title + ' after ' + task.followup.days + ' days',
      task.client_visible && 'Visible to client'
    ].filter(Boolean);
    return `<div class="pp-plan-row"><div><strong>${esc(task.title)}</strong>
      <div class="muted">${esc(details.join(' · '))}</div></div>
      <label class="field">Task owner<select class="form-input" aria-label="Owner for ${esc(task.title)}" data-plan-owner="${esc(task.key)}">
        <option value="">Assign later</option>${owners.map(u => `<option value="${u.id}"${d.planOwners[task.key] === u.id ? ' selected' : ''}>${esc(ownerLabel(u))}</option>`).join('')}
      </select></label></div>`;
  };
  return `<p><strong>${count(stages.length, 'stage')} · ${count(tasks.length, 'task')} · ${count(lastDay + 1, 'calendar day')}</strong></p>
    ${end ? `<p>Planned finish · ${esc(dayText(end))}</p>` : '<p role="alert">Choose a start date to schedule this plan.</p>'}
    ${end && d.end_date && end > d.end_date ? '<p role="alert">The plan finishes after the target completion date.</p>' : ''}
    <details class="pp-plan" ${expanded ? 'open' : ''}><summary>Preview plan and assign tasks</summary>
      <p class="muted">Only people who already have access to all projects are listed. Assign other staff after adding them to the project.</p>
      ${stages.map(s => `<h4>${esc(s.name)}${s.client_visible ? ' · Visible to client' : ''}</h4>${tasks.filter(t => t.stage === s.key).map(taskRow).join('')}`).join('')}
    </details><p class="muted">The project and plan will be saved together after approval.</p>`;
}

function ppPlanPicker(d, options) {
  const templates = options.templates || [];
  return `<select aria-label="Project template" class="form-input" data-pp-f="planKey">
    <option value="">Start from scratch</option>${templates.map(t => `<option value="${esc(t.key)}"${d.planKey === t.key ? ' selected' : ''}>${esc(t.name)} · v${t.version}</option>`).join('')}
    </select>
    ${templates.length ? '' : '<span class="muted">No published templates yet. Create one in Settings → Automations → Project automation.</span>'}
    <div id="ppPlanPreview">${ppPlanPreview(d)}</div>`;
}

function ppRenderProjectPanel() {
  const d = ppFormState.draft;
  const o = ppFormState.options || {};
  if (!d) return '';
  const stages = o.stages || (state.facts && state.facts.project_stages) || ['Enquiry', 'Proposal', 'Design and planning', 'Commercial finalisation', 'Execution', 'Handover and closure'];
  const services = o.service_types || ['To be decided', 'Architecture', 'Interior design', 'Turnkey', 'Design only', 'PMC', 'Landscape', 'Renovation'];
  const ptypes = o.project_types || studioProjectTypes();
  const clients = o.clients || [];
  const managers = o.managers || [];
  const companies = o.companies || [];
  const editing = Boolean(ppFormState.editId);
  const clientList = d.client_id && d.client_id !== '__new__' && !clients.some(c => String(c.id) === String(d.client_id))
    ? [{id: d.client_id, name: d.client_name || 'Saved client'}, ...clients] : clients;
  const companyList = d.company_id && !companies.some(c => String(c.id) === String(d.company_id))
    ? [{id: d.company_id, name: 'Saved company'}, ...companies] : companies;
  const company = `<select class="form-input" id="ppCompany" data-pp-f="company_id">${companyList.map(c =>
    `<option value="${Number(c.id)}"${String(c.id) === String(d.company_id) ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}</select>`;
  const pick = (id, label, key, list, icon) => fieldChip({id, label, icon, prefix: true,
    control: `<select class="form-input" id="${id}" data-pp-f="${key}">${ppOptions(list, d[key])}</select>`});
  const newClient = d.client_id === '__new__';
  const contractUsed = d.contract_status !== 'not_decided';
  const contractOpen = editing || contractUsed;

  // One line of chips: who it is for, where, what, how far along, who runs it and when.
  const chips = [
    fieldChip({id: 'ppClient', label: 'Client', icon: 'me', control: `<select class="form-input" id="ppClient" name="client_id" data-pp-f="client_id">
      <option value="">Assign later</option>
      ${clientList.map(c => `<option value="${Number(c.id)}"${String(c.id) === String(d.client_id) ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}
      ${newClient ? `<option value="__new__" selected>${esc(d.client_new)}</option>` : ''}
    </select>`}),
    fieldRow('project', 'location', {id: 'ppLocation', maxlength: 200, placeholder: fieldLabel('project', 'location'), value: d.location, attrs: 'data-pp-f="location"', chip: {icon: 'pin', kind: 'text'}}),
    fieldRow('project', 'project_type', {id: 'ppPType', kind: 'select', options: ptypes, blank: false, value: d.project_type, label: 'Type', attrs: 'data-pp-f="project_type"', chip: {icon: 'home', prefix: true}}),
    pick('ppService', 'Service', 'service_type', services, 'swatch'),
    pick('ppStage', 'Stage', 'stage', stages, 'scope'),
    fieldRow('project', 'manager', {id: 'ppManager', maxlength: 150, placeholder: fieldLabel('project', 'manager'), value: d.manager, attrs: 'list="ppMgrList" data-pp-f="manager"', chip: {icon: 'gang', kind: 'text'},
      after: `<datalist id="ppMgrList">${managers.map(m => `<option value="${esc(m.display_name)}">`).join('')}</datalist>`}),
    fieldRow('project', 'start_date', {id: 'ppStart', value: d.start_date, required: Boolean(d.planKey) || fieldMeta('project', 'start_date')?.required, attrs: 'data-pp-f="start_date"', chip: {icon: 'calendar', kind: 'date', prefix: true, clear: true}}),
    fieldRow('project', 'end_date', {id: 'ppEnd', value: d.end_date, attrs: 'data-pp-f="end_date"', chip: {icon: 'overdue', kind: 'date', prefix: true, clear: true}}),
    companies.length > 1 ? fieldChip({id: 'ppCompany', label: 'Company', icon: 'books', prefix: true, control: company}) : '',
  ].join('');

  const budget = !editing ? '<p class="tp-hint">Set the budget after the project is approved: type it, or take it from a quote or an invoice.</p>'
    : ppBudgetTyped() ? `<div class="field"><label for="ppBudget">Approved budget (₹)</label>
        <input class="form-input" id="ppBudget" type="text" inputmode="decimal" placeholder="Not decided yet" value="${esc(d.budget)}" data-pp-f="budget"></div>`
    : `<p class="tp-hint">Project budget: ${esc(ppFormState.editBudgetPaise != null ? inr(Number(ppFormState.editBudgetPaise) / 100) : 'Not decided yet')}.
        <button type="button" class="link-btn" data-pp-derive-budget="${Number(ppFormState.editId)}">Set it from a quote or an invoice</button></p>`;

  // [key, name, icon, holds something, what it shows]
  const details = [
    editing ? null : ['plan', 'Template', 'sheet', Boolean(d.planKey), ppPlanPicker(d, o)],
    ppFormState.moneyShown ? ['contract', 'Contract value', 'payment', contractOpen, `
      <div class="pp-choice-row" role="group" aria-label="Client contract value status">
        ${[['not_decided', 'Not decided yet'], ['estimated', 'Estimated value'], ['finalised', 'Finalised contract value']].map(([k, lbl]) =>
          `<button type="button" class="pp-choice-btn${d.contract_status === k ? ' active' : ''}" aria-pressed="${d.contract_status === k}" data-pp-form="contract" data-val="${k}">${lbl}</button>`).join('')}
      </div>
      ${contractUsed ? `<input class="form-input" id="ppContractVal" type="text" inputmode="decimal" aria-label="Contract value (₹)" placeholder="₹ e.g. 25,00,000" value="${esc(d.contract_value)}" data-pp-f="contract_value">` : ''}
      ${budget}`] : null,
    editing ? null : ['milestones', 'Milestones', 'scope', d.milestones.length > 0, `${d.milestones.length ? `<div class="tp-list-items">${d.milestones.map((m, i) => `<div class="tp-list-row fc-item"><span class="fc-step" aria-hidden="true">${i + 1}</span>
        <input class="form-input fc-item-text" type="text" maxlength="200" id="ppMs${i}" aria-label="Milestone ${i + 1}" value="${esc(m)}" data-pp-ms="${i}">
        <button type="button" class="tp-chip-x" data-pp-ms-remove="${i}" aria-label="Remove ${esc(m)}">×</button></div>`).join('')}</div>` : ''}
      <div class="tp-inline-add"><input class="form-input" id="ppMsNew" type="text" maxlength="200" enterkeyhint="done" autocomplete="off" aria-label="Milestone" placeholder="e.g. Design sign-off. Press Enter to add it"><button type="button" class="btn btn-secondary btn-sm" data-pp-ms-add>Add</button></div>
      ${d.milestones.length ? '' : `<p class="tp-hint">In the order they happen. Tasks can then be placed under them.${d.planKey ? ' They follow the ones in the template.' : ''}</p>`}`],
    ['codes', companies.length > 1 ? 'Codes' : 'Company and codes', 'books', editing, `<div class="fc-grid">
      ${companies.length > 1 ? '' : `<div class="field"><label for="ppCompany">Company</label>${company}</div>`}
      <div class="field"><label for="ppCode">Project ID</label>
        <input class="form-input" id="ppCode" type="text" maxlength="40" placeholder="${esc(o.next_project_code || 'PRJ-2026-001')}" value="${esc(d.project_code)}" data-pp-f="project_code"${editing ? ' readonly title="A project ID stays the same once it is made."' : ''}></div>
      <div class="field"><label for="ppCC">Cost centre</label>
        <input class="form-input" id="ppCC" type="text" maxlength="40" placeholder="${esc(o.next_cost_centre || 'CC-PRJ-2026-001')}" value="${esc(d.cost_centre)}" data-pp-f="cost_centre"></div></div>
      ${editing ? '' : '<p class="tp-hint">Left blank, these are numbered for you.</p>'}`],
    ...ppExtraFields().map(f => ['custom-' + f.name, f.label, 'draft', Boolean(f.required || (d.custom || {})[f.name]), ppExtraFieldHtml(f, d)]),
  ].filter(Boolean);

  return `<div class="pp-panel fc">
    <label class="sr-only" for="f-name">${esc(fieldLabel('project', 'name'))} <span class="req-star">*</span></label>
    <div class="fc-name">${fieldControl('project', 'name', {maxlength: 200, required: true, placeholder: fieldLabel('project', 'name'), value: d.name, ctrlClass: 'fc-title', attrs: 'autocomplete="off" data-pp-f="name"'})}<span class="req-star" aria-hidden="true">*</span></div>
    <label class="sr-only" for="ppDesc">Project description</label>
    <textarea class="form-input fc-brief" id="ppDesc" rows="1" maxlength="2000" placeholder="Add the brief or scope notes" data-pp-f="description">${esc(d.description)}</textarea>
    <div class="fc-chips">${chips}</div>
    ${details.map(([key, name, , used, html]) => fcFold(key, name, html, used, {sum: key === 'milestones' ? d.milestones.join(', ') : '',
      keep: ppExtraFields().some(f => f.required && 'custom-' + f.name === key)})).join('')}
    <div class="fc-bar"><span class="fc-adds">${fcTrayButton()}${fcQuick(details.filter(([key]) => key === 'milestones'))}</span>${editing ? '<span class="tp-hint">Only what you change is sent for approval.</span>' : ''}</div>
    ${fcTray(details.filter(([key]) => key !== 'milestones'))}
  </div>`;
}

function ppSyncProjectPanel() {
  const host = ppFormState.host || ($('entryDialog')?.dataset.type === 'project' ? $('modalFields') : null);
  if (!host) return;
  const active = host.contains(document.activeElement) ? document.activeElement : null;
  const back = active?.id ? '#' + active.id : active?.dataset.val ? `[data-pp-form="contract"][data-val="${active.dataset.val}"]` : '';
  const scroll = host.scrollTop;
  const putBack = fcKeepTyped(host);
  host.innerHTML = ppRenderProjectPanel();
  fcMount(host);
  putBack();
  host.scrollTop = scroll;
  if (back) host.querySelector(back)?.focus({preventScroll: true});
}

function ppAddMilestones(names) {
  ppFormState.draft.milestones.push(...names);
  ppSyncProjectPanel();
  $('ppMsNew')?.focus();
}
document.addEventListener('click', e => {
  const b = e.target.closest?.('.pp-panel [data-pp-ms-add], .pp-panel [data-pp-ms-remove]');
  if (!b) return;
  if (b.dataset.ppMsRemove !== undefined) { ppFormState.draft.milestones.splice(Number(b.dataset.ppMsRemove), 1); ppAddMilestones([]); return; }
  const name = $('ppMsNew').value.trim();
  if (name) ppAddMilestones([name]); else $('ppMsNew').focus();
});
document.addEventListener('keydown', e => {   // Enter adds the line; it never sends the project
  if (e.key !== 'Enter' || e.ctrlKey || e.metaKey || e.isComposing) return;
  if (e.target.id === 'ppMsNew') { e.preventDefault(); document.querySelector('[data-pp-ms-add]').click(); }
  else if (e.target.dataset?.ppMs) { e.preventDefault(); $('ppMsNew').focus(); }
});
document.addEventListener('paste', e => {
  if (e.target.id !== 'ppMsNew') return;
  const lines = String(e.clipboardData?.getData('text') || '').split(/\r?\n/).map(x => x.trim()).filter(Boolean);
  if (lines.length > 1) { e.preventDefault(); ppAddMilestones(lines.slice(0, 30).map(x => x.slice(0, 200))); }
});

// The same New project form inside another form's "Add new project" (quickadd.js).
async function ppMountIn(host) {
  await ppLoadFormOptions();
  await loadCreateFormOptions().catch(() => null);
  if (!ppFormState.options.companies?.length) throw new Error(isAdmin() ? 'Set up your company in Books first.' : 'Ask the owner to set up the company first.');
  if (!$('entryDialog').open) $('modalFields').textContent = '';   // no second copy of these boxes
  ppFormState.host = host;
  ppResetProjectDraft();
  fcStart();
  host.innerHTML = ppRenderProjectPanel();
  fcMount(host);
}

async function openProjectPanel(opts = {}) {
  try {
    await ppLoadFormOptions();
    if (typeof loadCreateFormOptions === 'function') await loadCreateFormOptions().catch(() => null);   // the owner's extra fields
  } catch (err) {
    notify(err.message || 'Could not load project options.', true);
    return;
  }
  const companies = ppFormState.options?.companies || [];
  if (!companies.length) {
    companyNeeded();
    return;
  }
  const dlg = $('entryDialog');
  dlg.dataset.type = 'project';
  dlg.dataset.requestKey = formRequestKey();
  dlg.classList.remove('tp-dialog');
  dlg.classList.add('pp-dialog');
  $('saveEntry').disabled = false;
  if (opts.edit) {
    dlg.dataset.editProjectId = String(Number(opts.edit.id));
    $('modalTitle').textContent = `Edit project · ${opts.edit.name || ''}`;
  } else {
    delete dlg.dataset.editProjectId;
    $('modalTitle').textContent = 'New project';
  }
  $('saveEntry').textContent = 'Send for approval';
  ppResetProjectDraft(opts.edit ? {prefill: opts.edit, editId: Number(opts.edit.id)} : opts);
  fcStart();
  $('modalFields').innerHTML = ppRenderProjectPanel();
  fcMount($('modalFields'));
  dlg.showModal();
  $('f-name').focus();
}

function ppBuildProjectPayload() {
  const d = ppFormState.draft;
  if (!d) return null;
  if (!d.name || d.name.trim().length < 2) throw new Error('Enter a project name (at least 2 characters).');
  if (d.client_id === '__new__' && !d.client_new.trim()) throw new Error('Enter the new client\'s name, or choose Assign later.');
  if (d.client_id === '__new__' && d.client_phone.trim() && !phoneDigits(d.client_phone)) throw new Error('Enter the client phone as a 10-digit mobile number, or leave it blank.');
  if (d.start_date && d.end_date && d.end_date < d.start_date) throw new Error('The target end date cannot be before the start date.');
  ppCheckRequiredExtras(d);
  const payload = {
    name: d.name.trim(),
    stage: d.stage || 'Enquiry',
    project_type: d.project_type || null,
    service_type: d.service_type || null,
    location: d.location.trim(),
    description: d.description.trim() || null,
    manager: d.manager.trim() || null,
    start_date: d.start_date || null,
    end_date: d.end_date || null,
    budget: null,
    budget_status: 'not_decided',
    contract_status: d.contract_status || 'not_decided',
    contract_value: d.contract_status !== 'not_decided' && d.contract_value.trim() ? d.contract_value.trim() : null,
    company_id: d.company_id ? Number(d.company_id) : null,
    project_code: d.project_code.trim() || null,
    cost_centre: d.cost_centre.trim() || null,
  };
  if (d.planKey) {
    const template = ppSelectedPlan(d);
    if (!template) throw new Error('Select a published template again.');
    if (!d.start_date) throw new Error('Choose a start date for the project plan.');
    payload.project_plan = {template_key: template.key, template_version: template.version, owners: d.planOwners};
  }
  if (d.client_id && d.client_id !== '__new__') {
    payload.client_id = Number(d.client_id);
  } else if (d.client_id === '__new__' && d.client_new.trim()) {
    payload.client = d.client_new.trim();
    payload.client_phone = d.client_phone.trim();
    if (d.client_details) payload.client_details = d.client_details;
  }
  const milestones = [...d.milestones, $('ppMsNew')?.value || ''].map(m => m.trim()).filter(Boolean);
  if (milestones.length) payload.milestones = milestones;
  const custom = Object.fromEntries(Object.entries(ppCustomValues(d)).filter(([, v]) => v));
  if (Object.keys(custom).length) payload.custom = custom;
  return payload;
}

// The change an Edit project panel asks for: only the fields that differ from what is saved, as an update_project draft.
function ppRupeesToPaise(raw, words) {
  const text = String(raw ?? '').replace(/[₹,\s]/g, '');
  if (!text) return null;
  const n = Number(text);
  if (!Number.isFinite(n) || n < 0) throw new Error(`Enter a valid ${words} in rupees.`);
  return Math.round(n * 100);
}

function ppBuildProjectUpdate() {
  const d = ppFormState.draft, was = ppFormState.original;
  if (!d || !was || !ppFormState.editId) return null;
  if (!d.name || d.name.trim().length < 2) throw new Error('Enter a project name (at least 2 characters).');
  if (d.start_date && d.end_date && d.end_date < d.start_date) throw new Error('The target end date cannot be before the start date.');
  const data = {id: ppFormState.editId};
  const text = key => String(d[key] ?? '').trim();
  for (const key of ['name', 'stage', 'project_type', 'service_type', 'location', 'description', 'manager', 'start_date', 'end_date', 'cost_centre']) {
    if (text(key) !== String(was[key] ?? '').trim()) data[key] = text(key);
  }
  if (String(d.company_id || '') !== String(was.company_id || '') && d.company_id) data.company_id = Number(d.company_id);
  if (String(d.client_id || '') !== String(was.client_id || '')) data.client_id = d.client_id ? Number(d.client_id) : null;
  if (ppFormState.moneyShown) {
    const contract = d.contract_status === 'not_decided' ? null : ppRupeesToPaise(d.contract_value, 'client contract value');
    const wasContract = was.contract_status === 'not_decided' ? null : ppRupeesToPaise(was.contract_value, 'client contract value');
    if (d.contract_status !== was.contract_status) data.contract_status = d.contract_status;
    if (contract !== wasContract) data.contract_value_paise = contract;
    const budget = ppRupeesToPaise(d.budget, 'approved budget');
    if (ppBudgetTyped() && budget !== ppRupeesToPaise(was.budget, 'approved budget')) data.amount_paise = budget;
  }
  ppCheckRequiredExtras(d);
  const now = ppCustomValues(d), before = ppCustomValues(was);
  const custom = Object.fromEntries(Object.entries(now).filter(([k, v]) => v !== before[k]));
  if (Object.keys(custom).length) data.custom = custom;
  return data;
}

/* ---------------- Derive Budget from Approved Invoice Drawer ---------------- */
async function openDeriveBudgetDrawer(projectId) {
  try {
    const data = await api(`/api/projects/${Number(projectId)}/budget-options`);
    ppFormState.budgetOpts = data;
    const invs = data.eligible_invoices || [], quotes = data.eligible_quotes || [];
    const typed = data.controls?.budget_from_invoice_only !== true;   // the owner can require a quote or an invoice
    const ways = [...(typed ? [['typed', 'Type the amount']] : []), ...(quotes.length ? [['quote', 'From a quote']] : []),
      ...(invs.length ? [['invoice', 'From an approved invoice']] : [])];
    const defaultMarginPct = Math.round((data.controls?.default_margin_bps ?? 2000) / 100);
    const known = Number(data.costs?.known_costs_paise || 0);
    const revising = data.project.approved_budget_paise !== null && data.project.approved_budget_paise !== undefined;
    const body = ways.length
      ? `<form id="ppDeriveBudgetForm" data-project-id="${Number(projectId)}">
          <div class="pp-info-banner">The budget is what you plan to spend on this project. Costs so far (<strong>${inr(known / 100)}</strong>) count toward it.</div>
          <div class="field">
            <label for="ppBudWay">Set the budget</label>
            <select class="form-input tp-select" id="ppBudWay" name="way">${ways.map(([k, t]) => `<option value="${k}">${t}</option>`).join('')}</select>
          </div>
          <div class="field" data-bud-way="typed">
            <label for="ppBudAmount">Budget (₹) <span class="req-star">*</span></label>
            <input class="form-input" id="ppBudAmount" name="amount" type="text" inputmode="decimal" required>
          </div>
          <div class="field" data-bud-way="quote">
            <label for="ppBudQuote">Quote <span class="req-star">*</span></label>
            <select class="form-input tp-select" id="ppBudQuote" name="quote_id" required>
              ${quotes.map(q => `<option value="${Number(q.id)}" data-pretax="${Number(q.subtotal_paise)}">${esc(q.quote_number)} · ${q.accepted ? 'accepted' : 'not accepted yet'} · ${inr(q.subtotal_paise / 100)} before GST</option>`).join('')}
            </select>
          </div>
          <div class="field" data-bud-way="invoice">
            <label for="ppBudInv">Approved client invoice <span class="req-star">*</span></label>
            <select class="form-input tp-select" id="ppBudInv" name="invoice_id" required>
              ${invs.map(inv => `<option value="${Number(inv.id)}" data-pretax="${Number(inv.job_value_paise ?? inv.subtotal_paise)}" data-part="${esc(inv.part_of_quote || '')}">${esc(inv.invoice_number)} · ${esc(dayText(inv.invoice_date))} · ${inr(inv.subtotal_paise / 100)} before GST (total ${inr(inv.total_paise / 100)})</option>`).join('')}
            </select>
          </div>
          <div class="tp-grid-2" data-bud-way="quote invoice">
            <div class="field">
              <label for="ppBudBasis">How much of it to spend</label>
              <select class="form-input tp-select" id="ppBudBasis" name="basis">
                <option value="after_target_margin" selected>Value before GST, less your margin</option>
                <option value="full_invoice">All of the value before GST</option>
              </select>
            </div>
            <div class="field">
              <label for="ppBudMargin">Your margin (%)</label>
              <input class="form-input" id="ppBudMargin" name="margin_bps_pct" type="number" min="0" max="90" step="1" value="${defaultMarginPct}">
            </div>
          </div>
          <p class="muted" id="ppBudResult" aria-live="polite"></p>
          <div class="field" data-bud-way="invoice">
            <label for="ppBudReason">Why${revising ? ' *' : ' (optional)'}</label>
            <input class="form-input" id="ppBudReason" name="reason" type="text" maxlength="300" placeholder="First budget for this job" ${revising ? 'required' : ''}>
          </div>
          ${typed ? '' : `<p class="muted">The owner has set budgets to come from a quote or an invoice only.</p>`}
          <div class="row-actions">
            <button type="submit" class="btn btn-primary">Send budget for approval</button>
          </div>
        </form>`
      : `<div class="pp-reminder-banner">
          <strong>${esc(data.project.name)} has no quote or approved invoice yet.</strong><br>
          The owner has set budgets to come from a quote or an invoice only. Make one in <strong>Money → Sales</strong> first, or ask the owner to allow typed budgets in Settings.
        </div>`;
    if (typeof openSenseDrawer === 'function') {
      openSenseDrawer(revising ? 'Change the budget' : 'Set the budget', data.project.name, body, '', 'derive-budget');
      ppBudgetResult(document.getElementById('ppDeriveBudgetForm'));
    }
  } catch (err) {
    notify(err.message || 'Could not load the budget choices.', true);
  }
}

/* ---------------- Settings: Project & Invoice Controls Panel ---------------- */
function ppEnsureControls() {
  // Working time draws this panel inside a section, so it asks for its own data the first time it is drawn.
  if (!isAdmin() || ppFormState.controlsLoading || state.projectControls) return;
  ppFormState.controlsLoading = true;
  api('/api/projects/controls').then(res => {
    state.projectControls = res.controls || {};
    state.widgetOptions = res.widget_options;
    ppFormState.controlsLoading = false;
    render();
  }).catch(() => { ppFormState.controlsLoading = false; });
}

function projectControlsPanelHtml() {
  if (!isAdmin()) return '';
  ppEnsureControls();
  const c = state.projectControls || {
    budget_from_invoice_only: false,
    payments_require_invoice: false,
    remind_no_project_budget: true,
    default_margin_bps: 2000,
    default_project_stage: 'Enquiry',
    project_code_prefix: 'PRJ',
  };
  const stages = (state.facts && state.facts.project_stages) || ['Enquiry', 'Proposal', 'Design and planning', 'Commercial finalisation', 'Execution', 'Handover and closure'];   // the server's PROJECT_STAGES
  return `<section class="panel section-gap">
    <div class="panel-head"><div><div class="panel-title">Project &amp; invoice budget controls</div><div class="panel-sub">Owner policy for progressive projects, invoice-derived budgets, and invoice-only payments. Changes go through approval.</div></div></div>
    <form id="ppControlsForm" class="panel-body pp-controls-grid">
      <label class="pp-control-row"><span><strong>A budget must come from a quote or an approved invoice</strong><br><small class="muted">When this is on, nobody can type a budget by hand.</small></span><input type="checkbox" name="budget_from_invoice_only"${c.budget_from_invoice_only ? ' checked' : ''}></label>
      <label class="pp-control-row"><span><strong>Payments must be linked to an approved invoice/bill</strong><br><small class="muted">Requires every client receipt and supplier payment to reference a posted invoice/bill.</small></span><input type="checkbox" name="payments_require_invoice"${c.payments_require_invoice ? ' checked' : ''}></label>
      <label class="pp-control-row"><span><strong>Remind when logging expenses without a project budget</strong><br><small class="muted">Allows early site/design expenses while showing a clear reminder that budget is undecided.</small></span><input type="checkbox" name="remind_no_project_budget"${c.remind_no_project_budget ? ' checked' : ''}></label>
      <div class="tp-grid-3">
        <div class="field"><label for="ppCtlMargin">Default target margin (%)</label><input class="form-input" id="ppCtlMargin" name="margin_pct" type="number" min="0" max="90" value="${Math.round((c.default_margin_bps ?? 2000) / 100)}"></div>
        <div class="field"><label for="ppCtlStage">Default new project stage</label><select class="form-input tp-select" id="ppCtlStage" name="default_project_stage">${stages.map(s => `<option value="${esc(s)}"${s === c.default_project_stage ? ' selected' : ''}>${esc(s)}</option>`).join('')}</select></div>
        <div class="field"><label for="ppCtlPrefix">Project ID prefix</label><input class="form-input" id="ppCtlPrefix" name="project_code_prefix" type="text" maxlength="12" value="${esc(c.project_code_prefix || 'PRJ')}"></div>
      </div>
      <div><button type="submit" class="btn btn-primary btn-sm">Save controls (via approval)</button></div>
    </form>
    ${typeof projectLayoutEditor === 'function' && state.widgetOptions ? projectLayoutEditor() : ''}
  </section>`;
}

document.addEventListener('input', e => {
  const budgetForm = e.target.closest && e.target.closest('#ppDeriveBudgetForm');
  if (budgetForm) { ppBudgetResult(budgetForm); return; }
  const el = e.target;
  if (!ppFormState.draft || !el.closest || !el.closest('.pp-panel')) return;
  if (el.dataset.ppMs) ppFormState.draft.milestones[Number(el.dataset.ppMs)] = el.value;
  else if (el.dataset.ppF) ppFormState.draft[el.dataset.ppF] = el.value;
  else if (String(el.name || '').startsWith('custom.')) ppFormState.draft.custom[el.name.slice('custom.'.length)] = el.value;
});

document.addEventListener('change', e => {
  const budgetForm = e.target.closest && e.target.closest('#ppDeriveBudgetForm');
  if (budgetForm) { ppBudgetResult(budgetForm); return; }
  const el = e.target;
  if (!ppFormState.draft || !el.closest || !el.closest('.pp-panel')) return;
  if (el.dataset.ppF) {
    ppFormState.draft[el.dataset.ppF] = el.value;
    const preview = $('ppPlanPreview');
    if (preview && ['planKey', 'start_date', 'end_date'].includes(el.dataset.ppF)) {
      if (el.dataset.ppF === 'planKey') ppFormState.draft.planOwners = {};
      const start = $('ppStart');
      start.required = Boolean(ppFormState.draft.planKey || fieldMeta('project', 'start_date')?.required);
      const label = start.labels[0];
      if (start.required && !label.querySelector('.req-star')) label.insertAdjacentHTML('beforeend', ' <span class="req-star">*</span>');
      if (!start.required) label.querySelector('.req-star')?.remove();
      preview.innerHTML = ppPlanPreview(ppFormState.draft, preview.querySelector('details')?.open);
    }
  } else if (el.dataset.planOwner) {
    const owners = ppFormState.draft.planOwners;
    if (el.value) owners[el.dataset.planOwner] = Number(el.value);
    else delete owners[el.dataset.planOwner];
  } else if (String(el.name || '').startsWith('custom.')) ppFormState.draft.custom[el.name.slice('custom.'.length)] = el.value;
});

/* F5 (phone audit): from a project with no company, take the owner to the Books company setup form. */
async function openBooksCompanySetup() {
  // switchView reloads the ledger, and the page can redraw a little after that. Click only once the
  // page has been quiet for half a second, so the form is not thrown away by a late redraw.
  await switchView('ledger');
  const quietFor = 500, deadline = Date.now() + 8000;
  let quietSince = Date.now();
  const observer = new MutationObserver(() => { quietSince = Date.now(); });
  observer.observe(document.body, {childList: true, subtree: true});
  try {
    while (Date.now() < deadline) {
      const setup = document.querySelector('[data-u="setup-finance"]');
      if (setup && Date.now() - quietSince >= quietFor) {
        const details = setup.closest('details');
        if (details) details.open = true;
        setup.click();
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 100));
    }
  } finally {
    observer.disconnect();
  }
}

document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-pp-form]');
  if (b && ppFormState.draft) {
    const act = b.dataset.ppForm;
    if (act === 'contract') {
      fcOpen.add('contract');   // "Not decided yet" keeps the row open while the person is choosing
      ppFormState.draft.contract_status = b.dataset.val;
      ppSyncProjectPanel();
      $('ppContractVal')?.focus();
      return;
    }
  }
  if (e.target.closest && e.target.closest('[data-pp-books-setup]')) { openBooksCompanySetup(); return; }
  const db = e.target.closest && e.target.closest('[data-pp-derive-budget]');
  if (db) {
    if (db.closest('.pp-panel')) $('entryDialog')?.close?.();   // the edit panel steps aside for the budget drawer
    openDeriveBudgetDrawer(Number(db.dataset.ppDeriveBudget)); return;
  }
  const openProjFromChat = e.target.closest && e.target.closest('[data-action="cx-open-project-panel"]');
  if (openProjFromChat) {
    try { openProjectPanel({prefill: JSON.parse(openProjFromChat.dataset.prefill || '{}')}); }
    catch (_) { openProjectPanel(); }
  }
});

document.addEventListener('submit', async e => {
  if (e.target.id === 'ppDeriveBudgetForm') {
    e.preventDefault();
    const form = e.target;
    const pid = Number(form.dataset.projectId);
    const way = form.elements.way.value;
    const basis = form.elements.basis.value;
    const paise = way === 'typed' ? rupeesToPaise(form.elements.amount.value)
      : way === 'quote' ? ppBudgetPaise(form, Number(form.elements.quote_id.selectedOptions[0]?.dataset.pretax || 0)) : 0;
    if (way !== 'invoice' && !(paise > 0)) { notify('Enter a budget above zero, in rupees.', true); return; }
    const send = form.querySelector('[type="submit"]');
    if (send.disabled) return;
    send.disabled = true;
    try {
      const res = way === 'invoice'
        ? await api(`/api/projects/${pid}/budget-from-invoice`, {method: 'POST', body: JSON.stringify({
          invoice_id: Number(form.elements.invoice_id.value), basis,
          margin_bps: basis === 'full_invoice' ? 0 : Math.round(Number(form.elements.margin_bps_pct.value || 0) * 100),
          reason: form.elements.reason.value.trim()})})
        : await api('/api/budgets/propose', {method: 'POST', body: JSON.stringify({kind: 'budget_set', data: {project_id: pid, scope: 'project', amount_paise: paise}})});
      if (typeof closeSenseDrawer === 'function') closeSenseDrawer();
      notify(`Change request #${res.ticket_id} for the project budget sent for approval. Track it in Inbox under Change requests.`);
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(res.ticket_id, 'Project budget ready to check');
      await refresh();
    } catch (err) { send.disabled = false; notify(err.message, true); }
    return;
  }
  if (e.target.id === 'ppControlsForm') {
    e.preventDefault();
    const f = e.target;
    const payload = {
      budget_from_invoice_only: Boolean(f.elements.budget_from_invoice_only.checked),
      payments_require_invoice: Boolean(f.elements.payments_require_invoice.checked),
      remind_no_project_budget: Boolean(f.elements.remind_no_project_budget.checked),
      default_margin_bps: Math.round(Number(f.elements.margin_pct.value || 0) * 100),
      default_project_stage: f.elements.default_project_stage.value,
      project_code_prefix: f.elements.project_code_prefix.value.trim().toUpperCase() || 'PRJ',
    };
    try {
      const res = await api('/api/projects/controls', {method: 'POST', body: JSON.stringify(payload)});
      notify(`Change request #${res.ticket_id} for the project controls sent for approval. Track it in Inbox under Change requests.`);
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(res.ticket_id, 'Project settings ready to check');
      await refresh();
    } catch (err) { notify(err.message, true); }
  }
});

if (typeof onAfterRender === 'function') {
  onAfterRender(() => {
    if (state.view === 'worktime' && isAdmin() && !ppFormState.controlsLoading && !state.projectControls) {
      ppFormState.controlsLoading = true;
      api('/api/projects/controls').then(res => {
        state.projectControls = res.controls;
        state.widgetOptions = res.widget_options;
        ppFormState.controlsLoading = false;
        if (state.view === 'worktime') render();
      }).catch(() => { ppFormState.controlsLoading = false; });
    }
  });
}
