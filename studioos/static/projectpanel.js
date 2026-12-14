'use strict';
/* StudioOS Progressive Project Creation, Invoice-Derived Budgets & Project Controls UI */

const ppFormState = {
  options: null,
  draft: null,
  previewOpen: false,
  budgetOpts: null,
  controls: null,
  editProject: null,   // the saved project while the project page's edit panel is open
  original: null,      // that panel's starting values, so only changes are sent
};

async function ppLoadFormOptions() {
  const data = await api('/api/projects/progressive-options');
  ppFormState.options = data;
  state.projectFormOptions = data;
  return data;
}

// The project form's fields as the owner set them (form_field_defs.py plus "make X required" rules and extra fields),
// read from /api/form-fields. The create panel and the project page's edit panel both draw from this one list.
function ppFormFields() {
  return typeof createFields === 'function' ? createFields('project') : [];
}
function ppField(name) {
  return ppFormFields().find(f => f.name === name) || {name, label: name.replaceAll('_', ' '), required: false};
}
function ppLabel(name, required = ppField(name).required) {
  return esc(ppField(name).label) + (required ? ' <span class="req-star">*</span>' : '');
}
function ppLimits(name) {
  const f = ppField(name);
  return (f.maxlength ? ` maxlength="${Number(f.maxlength)}"` : '') + (f.required ? ' required' : '');
}

// Rupees as a person types them ("25,00,000") from paise, for an edit's starting value.
function ppPaiseText(paise) {
  return paise == null ? '' : String(Number(paise) / 100);
}

function ppResetProjectDraft(opts = {}) {
  const o = ppFormState.options || state.projectFormOptions || {};
  const pre = opts.prefill || {};
  const editing = Boolean(opts.editing);
  const defaultStage = pre.stage || (editing ? '' : o.controls?.default_project_stage || 'Enquiry');
  const companies = o.companies || [];
  const custom = Array.isArray(pre.custom)
    ? Object.fromEntries(pre.custom.map(c => [c.name, String(c.value ?? '')]))
    : (pre.custom && typeof pre.custom === 'object' ? {...pre.custom} : {});
  ppFormState.previewOpen = false;
  ppFormState.draft = {
    name: pre.name || '',
    client_id: pre.client_id ? String(pre.client_id) : '',
    client_new: pre.client && !pre.client_id ? pre.client : '',
    client_phone: editing ? '' : (pre.client_phone || ''),
    // An edit shows what is saved, even when it is blank; a new project starts from the usual choices.
    project_type: pre.project_type || (editing ? '' : 'Residential'),
    service_type: pre.service_type || (editing ? '' : 'To be decided'),
    stage: defaultStage,
    location: pre.location || '',
    description: pre.description || '',
    manager: pre.manager || '',
    start_date: pre.start_date || '',
    end_date: pre.end_date || '',
    contract_status: pre.contract_status || 'not_decided',
    contract_value: pre.contract_value_paise ? ppPaiseText(pre.contract_value_paise) : '',
    budget: editing ? ppPaiseText(pre.approved_budget_paise) : '',
    company_id: pre.company_id ? String(pre.company_id) : (editing ? '' : (companies[0] ? String(companies[0].id) : '')),
    project_code: pre.project_code || '',
    cost_centre: pre.cost_centre || '',
    custom,
  };
}

// The project page's "Edit project details": the same panel as a new project, filled with what is saved.
function ppStartProjectEdit(project) {
  ppFormState.editProject = project;
  ppResetProjectDraft({prefill: project, editing: true});
  ppFormState.original = JSON.parse(JSON.stringify(ppFormState.draft));
}

// '25,00,000' or '2500000' -> '₹25,00,000' for reading; anything else is shown as typed.
function ppRupees(raw) {
  const text = String(raw ?? '').trim();
  const n = Number(text.replace(/[₹,\s]/g, ''));
  return text && Number.isFinite(n) ? inr(n) : text;
}

// The budget the chosen invoice and margin would give, worked out the way the server does (paise, rounded).
function ppBudgetResult(form) {
  const out = form?.querySelector('#ppBudResult');
  if (!out) return;
  const opt = form.elements.invoice_id?.selectedOptions?.[0];
  const pretax = Number(opt?.dataset.pretax || 0);
  const full = form.elements.basis.value === 'full_invoice';
  const pct = Number(form.elements.margin_bps_pct.value);
  form.elements.margin_bps_pct.disabled = full;
  if (!full && (!Number.isFinite(pct) || pct < 0 || pct > 90)) { out.textContent = 'Give a target margin from 0 to 90%.'; return; }
  const bps = full ? 0 : Math.round(pct * 100);
  const paise = Math.floor((pretax * (10000 - bps) + 5000) / 10000);
  out.textContent = `The project budget will be ${inr(paise / 100)}.`;
}

// A budget is typed by hand only when the owner's control allows it; otherwise it comes from an approved invoice.
// One rule for both panels, so a new project and an edit never disagree about where the budget comes from.
function ppBudgetTyped() {
  const controls = ppFormState.options?.controls || {};
  return controls.budget_from_invoice_only === false;
}

function ppBudgetBlock(d) {
  const p = ppFormState.editProject;
  if (ppBudgetTyped()) {
    return `<div class="field">
        <label for="ppBudget">Approved budget (₹)</label>
        <input class="form-input" id="ppBudget" type="text" inputmode="decimal" placeholder="Not decided yet" value="${esc(d.budget || '')}" data-pp-f="budget">
      </div>`;
  }
  const current = p && p.approved_budget_paise != null ? inr(Number(p.approved_budget_paise) / 100) : 'Not decided yet';
  return `<div class="pp-info-banner">
        <strong>Internal project budget: ${esc(current)}</strong><br>
        ${p ? `Budgets come from an approved Client Sales Invoice. <button type="button" class="link-btn" data-pp-derive-budget="${Number(p.id)}">Derive budget from invoice</button>`
    : 'You can immediately log site measurements, design costs, and expenses—StudioOS will show a gentle reminder until you derive the project budget from an approved Client Sales Invoice.'}
      </div>`;
}

// A drop-down of fixed choices that still shows a saved value outside the list (and "Not set yet" for a blank one).
function ppChoiceOptions(choices, current) {
  const list = [...choices];
  if (current && !list.includes(current)) list.unshift(current);
  return (current ? '' : '<option value="" selected>Not set yet</option>') +
    list.map(t => `<option value="${esc(t)}"${t === current ? ' selected' : ''}>${esc(t)}</option>`).join('');
}

function ppRenderProjectPanel() {
  const d = ppFormState.draft;
  const o = ppFormState.options || {};
  if (!d) return '';
  const editing = Boolean(ppFormState.editProject);
  const showMoney = !editing || 'contract_status' in ppFormState.editProject;
  const stages = o.stages || (state.facts && state.facts.project_stages) || ['Enquiry', 'Proposal', 'Design and planning', 'Commercial finalisation', 'Execution', 'Handover and closure'];
  const services = o.service_types || ['To be decided', 'Architecture', 'Interior design', 'Turnkey', 'Design only', 'PMC', 'Landscape', 'Renovation'];
  const ptypes = o.project_types || ppField('project_type').options || ['Residential', 'Commercial', 'Interior', 'Hospitality', 'Institutional', 'Landscape', 'Other'];
  const clients = o.clients || [];
  const managers = o.managers || [];
  const companies = o.companies || [];
  const extras = typeof regControl === 'function'
    ? ppFormFields().filter(f => f.custom).map(f => `<div class="field"><label for="f-${esc(f.name)}">${ppLabel(f.name)}</label>${regControl(f, 'f-' + f.name, (d.custom || {})[f.name] || '', 'custom.' + f.name)}</div>`).join('')
    : '';
  const preview = ppFormState.previewOpen ? `<div class="tp-preview-box">
    <strong>Project workspace preview</strong>
    <div class="tp-meta-grid">
      <div class="tp-meta-card"><small>Project</small><strong>${esc(d.name || 'Untitled project')}</strong></div>
      <div class="tp-meta-card"><small>Code · Cost centre</small><strong>${esc(d.project_code || o.next_project_code || 'Auto')} · ${esc(d.cost_centre || o.next_cost_centre || 'Auto')}</strong></div>
      <div class="tp-meta-card"><small>Stage · Type</small><strong>${esc(d.stage)} · ${esc(d.project_type)}</strong></div>
      ${showMoney ? `<div class="tp-meta-card"><small>Client contract</small><strong>${d.contract_status === 'not_decided' ? 'Not decided' : esc(ppRupees(d.contract_value) || 'Not entered')}</strong></div>
      <div class="tp-meta-card"><small>Internal budget</small><strong>${ppBudgetTyped() ? esc(ppRupees(d.budget) || 'Not decided') : 'Set from an approved invoice'}</strong></div>` : ''}
    </div>
  </div>` : '';

  return `<div class="pp-panel">
    <div class="tp-mode-bar">
      <span class="muted">${editing ? 'Change any detail below. Only what you change is sent for approval.' : 'Start with just a project name. Scope, timeline, contract value, and invoice-derived budget can be added as the project evolves.'}</span>
      <button type="button" class="btn btn-secondary btn-sm" data-pp-form="toggle-preview">${ppFormState.previewOpen ? 'Hide preview' : 'Preview'}</button>
    </div>
    ${preview}

    <!-- 01 · Project details -->
    <div class="pp-step-card">
      <div class="pp-step-head">
        <span class="pp-step-badge">01 · Project details</span>
        <span class="muted">Only Project name is mandatory</span>
      </div>
      <div class="field">
        <label for="f-name">${ppLabel('name', true)}</label>
        <input class="form-input" id="f-name" name="name" type="text" required maxlength="200" placeholder="e.g. Sharma Residence" value="${esc(d.name)}" data-pp-f="name">
      </div>
      <div class="tp-grid-2">
        <div class="field">
          <label for="ppClient">Client (optional)</label>
          <select class="form-input tp-select" id="ppClient" name="client_id" data-pp-f="client_id">
            <option value="">Assign later</option>
            ${clients.map(c => `<option value="${Number(c.id)}"${String(c.id) === String(d.client_id) ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}
            <option value="__new__"${d.client_id === '__new__' ? ' selected' : ''}>+ New client</option>
          </select>
        </div>
        ${d.client_id === '__new__' ? `<div class="field">
          <label for="ppClientNew">New client name</label>
          <input class="form-input" id="ppClientNew" type="text" maxlength="200" placeholder="e.g. Meera Rao" value="${esc(d.client_new)}" data-pp-f="client_new">
        </div>
        <div class="field">
          <label for="ppClientPhone">${ppLabel('client_phone')}</label>
          <input class="form-input" id="ppClientPhone" type="tel" inputmode="numeric" maxlength="10"${ppField('client_phone').required ? ' required' : ''} placeholder="10-digit mobile" value="${esc(d.client_phone)}" data-pp-f="client_phone">
        </div>` : ''}
        <div class="field">
          <label for="ppLocation">${ppLabel('location')}</label>
          <input class="form-input" id="ppLocation" type="text" maxlength="200"${ppField('location').required ? ' required' : ''} placeholder="e.g. Guntur, Hyderabad" value="${esc(d.location)}" data-pp-f="location">
        </div>
      </div>
      <div class="tp-grid-3">
        <div class="field">
          <label for="ppPType">${ppLabel('project_type')}</label>
          <select class="form-input tp-select" id="ppPType" data-pp-f="project_type"${ppField('project_type').required ? ' required' : ''}>
            ${ppChoiceOptions(ptypes, d.project_type)}
          </select>
        </div>
        <div class="field">
          <label for="ppService">Service type</label>
          <select class="form-input tp-select" id="ppService" data-pp-f="service_type">
            ${ppChoiceOptions(services, d.service_type)}
          </select>
        </div>
        <div class="field">
          <label for="ppStage">Project stage</label>
          <select class="form-input tp-select" id="ppStage" data-pp-f="stage">
            ${ppChoiceOptions(stages, d.stage)}
          </select>
        </div>
      </div>
      <div class="field">
        <label for="ppDesc">${ppLabel('description')}</label>
        <textarea class="form-input" id="ppDesc" rows="2"${ppLimits('description')} placeholder="Initial requirements, scope notes, or brief${ppField('description').required ? '' : ' (optional)'}" data-pp-f="description">${esc(d.description)}</textarea>
      </div>
      ${extras ? `<div class="tp-grid-2">${extras}</div>` : ''}
    </div>

    <!-- 02 · Team and timeline -->
    <div class="pp-step-card pp-step-team">
      <div class="pp-step-head">
        <span class="pp-step-badge">02 · Team and timeline</span>
        <span class="muted">Optional — can be decided later</span>
      </div>
      <div class="tp-grid-3">
        <div class="field">
          <label for="ppManager">${ppLabel('manager')}</label>
          <input class="form-input" id="ppManager" list="ppMgrList"${ppLimits('manager')} placeholder="Assign later" value="${esc(d.manager)}" data-pp-f="manager">
          <datalist id="ppMgrList">${managers.map(m => `<option value="${esc(m.display_name)}">`).join('')}</datalist>
        </div>
        <div class="field">
          <label for="ppStart">${ppLabel('start_date')}</label>
          <input class="form-input" id="ppStart" type="date"${ppField('start_date').required ? ' required' : ''} value="${esc(d.start_date)}" data-pp-f="start_date">
        </div>
        <div class="field">
          <label for="ppEnd">${ppLabel('end_date')}</label>
          <input class="form-input" id="ppEnd" type="date"${ppField('end_date').required ? ' required' : ''} value="${esc(d.end_date)}" data-pp-f="end_date">
        </div>
      </div>
    </div>

    ${showMoney ? `<!-- 03 · Financial setup -->
    <div class="pp-step-card pp-step-finance">
      <div class="pp-step-head">
        <span class="pp-step-badge">03 · Financial setup</span>
        <span class="muted">${ppBudgetTyped() ? 'Contract value and approved budget' : 'Budgets are derived from approved invoices'}</span>
      </div>
      <div class="field">
        <label>Client contract value</label>
        <div class="pp-choice-row" role="group" aria-label="Client contract value status">
          ${[['not_decided', 'Not decided yet'], ['estimated', 'Estimated value'], ['finalised', 'Finalised contract value']].map(([k, lbl]) =>
            `<button type="button" class="pp-choice-btn${d.contract_status === k ? ' active' : ''}" data-pp-form="contract" data-val="${k}">${lbl}</button>`
          ).join('')}
        </div>
      </div>
      ${d.contract_status !== 'not_decided' ? `<div class="field">
        <label for="ppContractVal">Contract value (₹)</label>
        <input class="form-input" id="ppContractVal" type="text" inputmode="decimal" placeholder="e.g. 25,00,000" value="${esc(d.contract_value)}" data-pp-f="contract_value">
      </div>` : ''}
      ${ppBudgetBlock(d)}
    </div>` : ''}

    <!-- Additional settings (collapsed) -->
    <details class="tp-advanced">
      <summary>Additional settings <span class="muted">Company · ${esc(ppField('project_code').label)} (${esc(editing ? (d.project_code || 'none') : (o.next_project_code || 'Auto'))}) · Cost centre</span></summary>
      <div class="tp-advanced-body">
        <div class="tp-grid-3">
          <div class="field">
            <label for="ppCompany">Company</label>
            <select class="form-input tp-select" id="ppCompany" data-pp-f="company_id">
              ${d.company_id ? '' : '<option value="" selected>Not set yet</option>'}
              ${companies.map(c => `<option value="${Number(c.id)}"${String(c.id) === String(d.company_id) ? ' selected' : ''}>${esc(c.name)}</option>`).join('')}
            </select>
          </div>
          <div class="field">
            <label for="ppCode">${ppLabel('project_code')}</label>
            ${editing
              ? `<input class="form-input" id="ppCode" type="text"${ppLimits('project_code')} readonly value="${esc(d.project_code)}"><div class="tp-hint">Set when the project was made; it can't be changed.</div>`
              : `<input class="form-input" id="ppCode" type="text"${ppLimits('project_code')} placeholder="${esc(o.next_project_code || 'PRJ-2026-001')}" value="${esc(d.project_code)}" data-pp-f="project_code">${ppField('project_code').required ? '' : '<div class="tp-hint">Made for you if left blank.</div>'}`}
          </div>
          <div class="field">
            <label for="ppCC">Cost centre</label>
            <input class="form-input" id="ppCC" type="text" maxlength="40" placeholder="${esc(editing ? '' : (o.next_cost_centre || 'CC-PRJ-2026-001'))}" value="${esc(d.cost_centre)}" data-pp-f="cost_centre">
            ${editing ? '' : '<div class="tp-hint">Made for you if left blank.</div>'}
          </div>
        </div>
      </div>
    </details>
  </div>`;
}

function ppSyncProjectPanel() {
  // The edit panel sits on the project page; a new project's panel sits in the entry dialog.
  const host = ppFormState.editProject ? document.getElementById('ppDetailsBody')
    : ($('entryDialog')?.dataset.type === 'project' ? $('modalFields') : null);
  if (!host) return;
  const openAdv = host.querySelector('.tp-advanced')?.open;
  host.innerHTML = ppRenderProjectPanel();
  if (openAdv) {
    const adv = host.querySelector('.tp-advanced');
    if (adv) adv.open = true;
  }
}

async function openProjectPanel(opts = {}) {
  try {
    await ppLoadFormOptions();
    // The owner's labels, required rules and extra fields, read fresh every time the panel opens.
    if (typeof loadCreateFormOptions === 'function') await loadCreateFormOptions(true);
  } catch (err) {
    notify(err.message || 'Could not load project options.', true);
    return;
  }
  const companies = ppFormState.options?.companies || [];
  if (!companies.length) {
    notify(isAdmin() ? 'Set up your company first.' : 'Ask the owner to set up the company first.', true);
    if (isAdmin()) { switchView('ledger'); document.querySelector('[data-u="setup-finance"]')?.click(); }
    return;
  }
  const dlg = $('entryDialog');
  dlg.dataset.type = 'project';
  dlg.dataset.requestKey = formRequestKey();
  dlg.classList.remove('tp-dialog');
  dlg.classList.add('pp-dialog');
  $('saveEntry').disabled = false;
  $('modalTitle').textContent = 'New project';
  $('saveEntry').textContent = 'Send for approval';
  ppFormState.editProject = null;
  ppResetProjectDraft(opts);
  $('modalFields').innerHTML = ppRenderProjectPanel();
  dlg.showModal();
}

// The checks both panels make before anything is sent: the same words for a new project and an edit.
function ppCheckProjectDraft(d) {
  if (!d.name || d.name.trim().length < 2) throw new Error('Enter a project name (at least 2 characters).');
  if (d.client_id === '__new__' && !d.client_new.trim()) throw new Error('Enter the new client\'s name, or choose Assign later.');
  if (d.client_id === '__new__' && d.client_phone.trim() && !/^[6-9]\d{9}$/.test(d.client_phone.trim())) throw new Error('Enter the client phone as a 10-digit mobile number, or leave it blank.');
  if (d.start_date && d.end_date && d.end_date < d.start_date) throw new Error('Target completion cannot be before expected start date.');
  const values = {name: d.name, location: d.location, client_phone: d.client_id === '__new__' ? d.client_phone : 'n/a',
    start_date: d.start_date, end_date: d.end_date, project_code: ppFormState.editProject ? 'n/a' : d.project_code,
    project_type: d.project_type, manager: d.manager, description: d.description};
  const missing = ppFormFields().filter(f => f.required)
    .filter(f => !String((f.custom ? (d.custom || {})[f.name] : values[f.name]) ?? '').trim()).map(f => f.label);
  if (missing.length) throw new Error('Fill in the required fields: ' + missing.join(', ') + '.');
}

function ppBuildProjectPayload() {
  const d = ppFormState.draft;
  if (!d) return null;
  ppCheckProjectDraft(d);
  const typedBudget = ppBudgetTyped() && String(d.budget || '').trim();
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
    budget: typedBudget || null,
    budget_status: typedBudget ? null : 'not_decided',
    contract_status: d.contract_status || 'not_decided',
    contract_value: d.contract_status !== 'not_decided' && d.contract_value.trim() ? d.contract_value.trim() : null,
    company_id: d.company_id ? Number(d.company_id) : null,
    project_code: d.project_code.trim() || null,
    cost_centre: d.cost_centre.trim() || null,
  };
  if (d.client_id && d.client_id !== '__new__') {
    payload.client_id = Number(d.client_id);
  } else if (d.client_id === '__new__' && d.client_new.trim()) {
    payload.client = d.client_new.trim();
    payload.client_phone = d.client_phone.trim();
  }
  const custom = {};
  for (const f of ppFormFields().filter(x => x.custom)) {
    const value = String((d.custom || {})[f.name] ?? '').trim();
    if (value) custom[f.name] = value;
  }
  if (Object.keys(custom).length) payload.custom = custom;
  return payload;
}

/* ---------------- Derive Budget from Approved Invoice Drawer ---------------- */
async function openDeriveBudgetDrawer(projectId) {
  try {
    const data = await api(`/api/projects/${Number(projectId)}/budget-options`);
    ppFormState.budgetOpts = data;
    const invs = data.eligible_invoices || [];
    const defaultMarginPct = Math.round((data.controls?.default_margin_bps ?? 2000) / 100);
    const known = Number(data.costs?.known_costs_paise || 0);
    const body = invs.length
      ? `<form id="ppDeriveBudgetForm" data-project-id="${Number(projectId)}">
          <div class="pp-info-banner">
            Project budgets are derived strictly from an approved Client Sales Invoice. Previously incurred costs (<strong>${inr(known / 100)}</strong>) will automatically count toward budget utilisation.
          </div>
          <div class="field">
            <label for="ppBudInv">Approved client invoice <span class="req-star">*</span></label>
            <select class="form-input tp-select" id="ppBudInv" name="invoice_id" required>
              ${invs.map(inv => `<option value="${Number(inv.id)}" data-pretax="${Number(inv.subtotal_paise)}">${esc(inv.invoice_number)} · ${esc(dayText(inv.invoice_date))} · Pre-tax ${inr(inv.subtotal_paise / 100)} (Total ${inr(inv.total_paise / 100)})</option>`).join('')}
            </select>
          </div>
          <div class="tp-grid-2">
            <div class="field">
              <label for="ppBudBasis">Derivation method</label>
              <select class="form-input tp-select" id="ppBudBasis" name="basis">
                <option value="after_target_margin" selected>Invoice pre-tax minus target margin (%)</option>
                <option value="full_invoice">100% of invoice pre-tax value</option>
              </select>
            </div>
            <div class="field">
              <label for="ppBudMargin">Target margin (%)</label>
              <input class="form-input" id="ppBudMargin" name="margin_bps_pct" type="number" min="0" max="90" step="1" value="${defaultMarginPct}">
            </div>
          </div>
          <p class="muted" id="ppBudResult" aria-live="polite"></p>
          <div class="field">
            <label for="ppBudReason">Reason / note${data.project.approved_budget_paise !== null ? ' *' : ''}</label>
            <input class="form-input" id="ppBudReason" name="reason" type="text" maxlength="300" placeholder="e.g. Initial execution budget from approved tax invoice" ${data.project.approved_budget_paise !== null ? 'required' : ''}>
          </div>
          <div class="row-actions">
            <button type="submit" class="btn btn-primary">Send budget for approval</button>
          </div>
        </form>`
      : `<div class="pp-reminder-banner">
          <strong>No approved client sales invoices for ${esc(data.project.name)} yet.</strong><br>
          Project budgets can only be derived from an approved invoice. Create and approve a Sales Invoice for this project first (under <strong>Money → Sales</strong>), then return here to derive the budget.
        </div>`;
    if (typeof openSenseDrawer === 'function') {
      openSenseDrawer('Derive budget from invoice', data.project.name, body, '', 'derive-budget');
      ppBudgetResult(document.getElementById('ppDeriveBudgetForm'));
    }
  } catch (err) {
    notify(err.message || 'Could not load invoice budget options.', true);
  }
}

/* ---------------- Settings: Project & Invoice Controls Panel ---------------- */
function projectControlsPanelHtml() {
  if (!isAdmin()) return '';
  const c = state.projectControls || {
    budget_from_invoice_only: true,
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
      <label class="pp-control-row"><span><strong>Budget must be derived from an approved invoice</strong><br><small class="muted">Prevents unbacked manual project budgets; budgets link directly to Sales Invoices.</small></span><input type="checkbox" name="budget_from_invoice_only"${c.budget_from_invoice_only ? ' checked' : ''}></label>
      <label class="pp-control-row"><span><strong>Payments must be linked to an approved invoice/bill</strong><br><small class="muted">Requires every client receipt and supplier payment to reference a posted invoice/bill.</small></span><input type="checkbox" name="payments_require_invoice"${c.payments_require_invoice ? ' checked' : ''}></label>
      <label class="pp-control-row"><span><strong>Remind when logging expenses without a project budget</strong><br><small class="muted">Allows early site/design expenses while showing a clear reminder that budget is undecided.</small></span><input type="checkbox" name="remind_no_project_budget"${c.remind_no_project_budget ? ' checked' : ''}></label>
      <div class="tp-grid-3">
        <div class="field"><label for="ppCtlMargin">Default target margin (%)</label><input class="form-input" id="ppCtlMargin" name="margin_pct" type="number" min="0" max="90" value="${Math.round((c.default_margin_bps ?? 2000) / 100)}"></div>
        <div class="field"><label for="ppCtlStage">Default new project stage</label><select class="form-input tp-select" id="ppCtlStage" name="default_project_stage">${stages.map(s => `<option value="${esc(s)}"${s === c.default_project_stage ? ' selected' : ''}>${esc(s)}</option>`).join('')}</select></div>
        <div class="field"><label for="ppCtlPrefix">Project ID prefix</label><input class="form-input" id="ppCtlPrefix" name="project_code_prefix" type="text" maxlength="12" value="${esc(c.project_code_prefix || 'PRJ')}"></div>
      </div>
      <div><button type="submit" class="btn btn-primary btn-sm">Save controls (via approval)</button></div>
    </form>
  </section>`;
}

document.addEventListener('input', e => {
  const budgetForm = e.target.closest && e.target.closest('#ppDeriveBudgetForm');
  if (budgetForm) { ppBudgetResult(budgetForm); return; }
  const el = e.target;
  if (!ppFormState.draft || !el.closest || !el.closest('.pp-panel')) return;
  if (el.dataset.ppF) ppFormState.draft[el.dataset.ppF] = el.value;
  else if (String(el.name || '').startsWith('custom.')) ppFormState.draft.custom[el.name.slice('custom.'.length)] = el.value;
});

document.addEventListener('change', e => {
  const budgetForm = e.target.closest && e.target.closest('#ppDeriveBudgetForm');
  if (budgetForm) { ppBudgetResult(budgetForm); return; }
  const el = e.target;
  if (!ppFormState.draft || !el.closest || !el.closest('.pp-panel')) return;
  if (el.dataset.ppF) {
    ppFormState.draft[el.dataset.ppF] = el.value;
    if (el.dataset.ppF === 'client_id') ppSyncProjectPanel();
  }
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
    if (act === 'toggle-preview') { ppFormState.previewOpen = !ppFormState.previewOpen; ppSyncProjectPanel(); return; }
    if (act === 'contract') { ppFormState.draft.contract_status = b.dataset.val; ppSyncProjectPanel(); return; }
  }
  if (e.target.closest && e.target.closest('[data-pp-books-setup]')) { openBooksCompanySetup(); return; }
  const db = e.target.closest && e.target.closest('[data-pp-derive-budget]');
  if (db) { openDeriveBudgetDrawer(Number(db.dataset.ppDeriveBudget)); return; }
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
    const basis = form.elements.basis.value;
    const marginPct = Number(form.elements.margin_bps_pct.value || 0);
    const body = {
      invoice_id: Number(form.elements.invoice_id.value),
      basis,
      margin_bps: basis === 'full_invoice' ? 0 : Math.round(marginPct * 100),
      reason: form.elements.reason.value.trim(),
    };
    try {
      const res = await api(`/api/projects/${pid}/budget-from-invoice`, {method: 'POST', body: JSON.stringify(body)});
      if (typeof closeSenseDrawer === 'function') closeSenseDrawer();
      notify(`Change request #${res.ticket_id} for the project budget sent for approval. Track it in Inbox under Change requests.`);
      await refresh();
    } catch (err) { notify(err.message, true); }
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
      await refresh();
    } catch (err) { notify(err.message, true); }
  }
});

if (typeof onAfterRender === 'function') {
  onAfterRender(() => {
    if (state.view === 'settings' && isAdmin() && !ppFormState.controlsLoading && !state.projectControls) {
      ppFormState.controlsLoading = true;
      api('/api/projects/controls').then(res => {
        state.projectControls = res.controls;
        ppFormState.controlsLoading = false;
        if (state.view === 'settings') render();
      }).catch(() => { ppFormState.controlsLoading = false; });
    }
  });
}
