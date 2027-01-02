'use strict';
/* StudioOS Task Creation Panel & Task Detail Drawer
 * A title, a description and one line of chips; everything else is added when it is needed.
 * Task-type-specific fields, personal (non-project) task support, start dates, milestones, subtasks,
 * review workflow, dependencies, recurrence, reminders, and system metrics.
 */

const tpState = {
  options: null,
  projectCache: new Map(),
  draft: null,
  again: false,   // the "Create another" switch, kept until the page is reloaded
  detailTask: null,
  editTaskId: null,
  activeTaskId: null,
  controls: null,
  timeRefreshSequence: new Map(),
};
// Checklist saves are serialized per task so later full-list PATCHes cannot
// overwrite an earlier change while its request is still in flight.
const tpChecklistSaving = new Map();
const tpChecklistRevision = new Map();
const tpConfirmedChecklist = new Map();

function tpResetDraft(opts = {}) {
  const pre = opts.prefill || {};
  const me = state.user?.display_name || state.user?.username || '';
  const canProject = roleIn('TASK_CREATE_ROLES');
  const hasProjects = Array.isArray(state.projects) && state.projects.length > 0;
  const editing = Boolean(tpState.editTaskId);
  // A saved task keeps its own kind: a site engineer may edit a project task without it turning personal.
  const startPersonal = editing
    ? Boolean(opts.personal) || pre.task_type === 'personal' || pre.project_id == null
    : Boolean(opts.personal) || pre.task_type === 'personal' || !canProject || (!hasProjects && !opts.projectId && !pre.project_id);
  const defaultProject = startPersonal ? '' : String(opts.projectId || pre.project_id || tpOnlyProject());
  tpState.originalAssignee = editing ? pre.assignee : null;
  // The owner's extra fields, read as the server sends them: a list of {name, label, value} (or a plain map from a chat prefill).
  const custom = Array.isArray(pre.custom)
    ? Object.fromEntries(pre.custom.map(c => [c.name, String(c.value ?? '')]))
    : (pre.custom && typeof pre.custom === 'object' ? {...pre.custom} : {});
  tpState.originalCustom = editing ? {...custom} : {};
  const baseTags = Array.isArray(pre.tags) ? [...pre.tags] : [];
  if (startPersonal && !baseTags.some(t => String(t).toLowerCase() === 'personal')) baseTags.unshift('personal');
  tpState.draft = {
    mode: startPersonal ? 'personal' : 'project',
    title: pre.title || '',
    description: pre.description || '',
    task_type: startPersonal ? 'personal' : (pre.task_type || 'general'),
    project_id: defaultProject,
    stage_id: pre.stage_id ? String(pre.stage_id) : '',
    assignee: pre.assignee || (startPersonal ? me : ''),
    collaborators: Array.isArray(pre.collaborators) ? [...pre.collaborators] : [],
    start_date: pre.start_date || '',
    due_date: pre.due_date || '',
    estimated_hours: pre.estimated_minutes ? String(Math.round((pre.estimated_minutes / 60) * 10) / 10) : '',
    priority: pre.priority || 'Medium',
    status: pre.status || 'open',
    // A saved subtask is its own task (it has an id); only subtasks added in this panel can be taken off here.
    subtasks: Array.isArray(pre.subtasks) ? pre.subtasks.map(x => ({...x, saved: editing && x.id != null})) : [],
    checklist: Array.isArray(pre.checklist) ? [...pre.checklist] : [],
    dependencies: [],
    existing_dependencies: Array.isArray(pre.dependencies) ? pre.dependencies.map(x => ({predecessor_id: Number(x.predecessor_id), title: x.title || '', kind: x.kind})) : [],
    review_requirement: pre.review_requirement || 'none',
    reviewer: pre.reviewer || '',
    client_reviewer: pre.client_reviewer || '',
    attachments: Array.isArray(pre.attachments) ? [...pre.attachments] : [],
    links: Array.isArray(pre.links) ? [...pre.links] : [],
    room: pre.room || '', trade: pre.trade || '', automation: pre.automation, flow: '',
    tags: baseTags,
    recurring: Boolean(pre.recurrence),
    recurrence_frequency: pre.recurrence?.frequency || 'weekly',
    recurrence_interval: pre.recurrence?.interval || 1,
    recurrence_until: pre.recurrence?.until || '',
    reminders: Array.isArray(pre.reminders) ? [...pre.reminders] : [],
    visibility: pre.visibility || (startPersonal ? 'private' : 'project'),
    type_fields: pre.type_fields ? {...pre.type_fields} : {},
    suggested_due_date: '',
    custom,
  };
}

// The task form's fields as the owner set them (form_field_defs.py plus "make X required" rules), read from /api/form-fields.
function tpFormFields() {
  return typeof createFields === 'function' ? createFields('task') : [];
}
function tpField(name) {
  return tpFormFields().find(f => f.name === name) || {name, label: name.replaceAll('_', ' '), required: false};
}
function tpLabel(name, required = tpField(name).required) {
  return esc(tpField(name).label) + (required ? ' <span class="req-star">*</span>' : '');
}
function tpRequiredAttr(name) {
  return tpField(name).required ? ' required' : '';
}

async function tpLoadOptions(projectId = null) {
  const key = projectId ? String(projectId) : '_base';
  if (projectId && tpState.projectCache.has(key)) {
    const cached = tpState.projectCache.get(key);
    if (tpState.options) tpState.options.project_context = cached;
    return tpState.options;
  }
  const url = projectId ? `/api/tasks/form-options?project_id=${encodeURIComponent(projectId)}` : '/api/tasks/form-options';
  const data = await api(url);
  tpState.options = data;
  if (projectId && data.project_context) tpState.projectCache.set(key, data.project_context);
  return data;
}

function tpTypeMeta(typeKey) {
  const list = tpState.options?.task_types || [];
  return list.find(t => t.key === typeKey) || {key: 'general', label: 'General', requires_project: true, due_date_hint: '', fields: []};
}

// F11: role names for the Assignee suggestions. Defined here so this file does not depend on app.js.
const TP_ROLE_LABELS = {admin: 'Owner', manager: 'Manager', architect: 'Architect', accounts: 'Accounts', site_engineer: 'Site engineer', viewer: 'Viewer'};
// how two tasks are linked, in the words the picker uses
function tpDepKindLabel(kind) {
  return ({hard: 'Blocks', soft: 'Warning', related: 'Related'})[kind] || String(kind || '');
}

// tasks this one can wait for: never itself, and not one it already waits for
function tpDependencyChoices(tasks, d) {
  const taken = new Set([...(d.dependencies || []), ...(d.existing_dependencies || [])].map(x => Number(x.predecessor_id)));
  const self = Number(tpState.editTaskId || 0);
  return (tasks || []).filter(t => Number(t.id) !== self && !taken.has(Number(t.id)));
}

// Blocked needs its reason, wherever the status is changed from. Null if cancelled.
function tpAskBlocked() {
  return requestDialog('What is stopping this task?', {initial: '', type: 'textarea', required: true, maxLength: 300, action: 'Mark blocked',
    hint: 'Say what it waits for. It is added to the task’s discussion.', validate: value => (value.trim().length < 3 ? 'Say what is stopping it.' : '')})
    .then(value => (value === null ? null : value.trim()));
}

// {frequency: 'weekly', interval: 2, until: '2027-03-01'} -> "Every 2 weeks, until 1 Mar 2027"
function tpRepeatWords(r) {
  const [one, many, times] = {daily: ['day', 'days', 1], weekly: ['week', 'weeks', 1], biweekly: ['week', 'weeks', 2], monthly: ['month', 'months', 1], quarterly: ['month', 'months', 3]}[r.frequency] || [r.frequency, r.frequency, 1];
  const n = (Number(r.interval) || 1) * times;
  return `Every ${n === 1 ? one : `${n} ${many}`}${r.until ? `, until ${dayText(r.until)}` : ''}`;
}

// Saving a scope change says so: to the person it is no task.
const tpSavedWord = type => ({selection: 'Material selection', drawing_pin: 'Drawing pin', scope_change: 'Scope change', handover: 'Handover check', warranty: 'Warranty', service_case: 'Service case'})[type] || 'Task';

function tpIsMine(t) {
  const me = [state.user?.display_name, state.user?.username].filter(Boolean).map(n => n.trim().toLowerCase());
  return me.includes(String(t.assignee || '').trim().toLowerCase());
}

function tpRoleLabel(role) {
  return TP_ROLE_LABELS[role] || (role ? String(role).replaceAll('_', ' ') : 'Team member');
}
function tpPeopleList() {
  const ctx = tpState.options?.project_context;
  if (tpState.draft?.mode === 'project' && ctx?.members?.length) return ctx.members;
  return tpState.options?.people || [];
}

function tpAmbiguousOwnerNames() {
  const seen = new Set();
  const ambiguous = new Set();
  for (const p of tpState.options?.people || []) {
    const aliases = [p.display_name, p.username].map(name => name.trim().toLowerCase());
    for (const alias of new Set(aliases)) {
      if (seen.has(alias)) ambiguous.add(alias);
      seen.add(alias);
    }
  }
  return ambiguous;
}

function tpRenderDynamicTypeFields(d) {
  const meta = tpTypeMeta(d.task_type);
  if (!meta.fields || !meta.fields.length) return '';
  if (d.task_type === 'personal') return '';   // its one setting, who can see it, is a chip
  const typed = [];      // a drawing pin's numbers: tapping the drawing fills them, so they wait behind a line of their own
  const controls = meta.fields.map(f => {
    if (d.task_type === 'drawing_pin' && ['x', 'y'].includes(f.key)) { typed.push(f); return ''; }
    return control(f);
  }).join('');
  return `<div class="fc-grid fc-type" role="group" aria-label="${esc(meta.label)} details">${controls}${typed.length && d.type_fields.document_id
    ? `<details class="tp-pin-typed"><summary>Type the position instead</summary><div class="fc-grid">${typed.map(control).join('')}</div></details>` : ''}</div>`;

  function control(f) {
    const val = d.type_fields[f.key] || '';
    const id = 'tp-tf-' + f.key;
    const star = f.required ? ' <span class="req-star">*</span>' : '', need = f.required ? ' required' : '';
    if (f.type === 'delivery') {
      const options = tpState.options?.project_context?.delivery?.[f.key] || [];
      if (f.key === 'release_key' && !roleIn('CLIENT_LINK_ROLES')) return '';
      const missing = val && !options.some(x => x.key === val);
      return `<label class="field"><span>${esc(f.label)}${star}</span><select class="form-input"${need} data-tp-tf="${esc(f.key)}" id="${id}">
        <option value="">Choose…</option>${missing ? '<option selected disabled>Previous link unavailable</option>' : ''}
        ${options.map(o => `<option value="${esc(o.key)}"${o.key === val ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}</select></label>`;
    }
    if (f.type === 'hidden') return '';
    if (f.type === 'drawing') {
      const revisions = tpState.options?.project_context?.revisions || [];
      const selected = revisions.find(r => String(r.id) === val);
      return `<div class="field tp-drawing"><label for="${id}">Drawing revision${star}</label><select class="form-input"${need} id="${id}" data-tp-tf="revision_id"><option value="">${revisions.length ? 'Choose a revision' : 'Add a drawing with a file first'}</option>${revisions.map(r => `<option value="${Number(r.id)}"${String(r.id) === val ? ' selected' : ''}>${esc(r.name)}</option>`).join('')}</select>
        ${selected ? drawingPreview(d.type_fields, selected.image) : ''}</div>`;
    }
    if (f.type === 'select') {
      return `<div class="field"><label for="${esc(id)}">${esc(f.label)}${star}</label><select class="form-input tp-select" id="${esc(id)}" data-tp-tf="${esc(f.key)}"${need}><option value="">Choose…</option>${(f.options || []).map(o => `<option value="${esc(o)}"${o === val ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select></div>`;
    }
    if (f.type === 'textarea') {
      return `<div class="field"><label for="${esc(id)}">${esc(f.label)}${star}</label><textarea class="form-input" id="${esc(id)}" rows="2" placeholder="${esc(f.placeholder || '')}" data-tp-tf="${esc(f.key)}"${need}>${esc(val)}</textarea></div>`;
    }
    return `<div class="field"><label for="${esc(id)}">${esc(f.label)}${star}</label><input class="form-input" id="${esc(id)}" type="${['date','number'].includes(f.type) ? f.type : 'text'}"${f.type === 'number' ? ' step="any"' : ''} placeholder="${esc(f.placeholder || '')}" value="${esc(val)}" data-tp-tf="${esc(f.key)}"${need}></div>`;
  }
}

// Two people can share a name. Each then keeps their own choice, by sign-in name, as the owner box does.
function tpReviewerOptions(people, chosen, roleOf) {
  const ambiguous = tpAmbiguousOwnerNames();
  let found = !chosen;
  const options = people.map(p => {
    const shared = ambiguous.has(p.display_name.trim().toLowerCase());
    if (shared && ambiguous.has(p.username.trim().toLowerCase())) return '';   // neither name picks one person
    const value = shared ? p.username : p.display_name;
    if (value === chosen) found = true;
    return `<option value="${esc(value)}"${value === chosen ? ' selected' : ''}>${esc(p.display_name)} (${shared ? esc(p.username) + ', ' : ''}${esc(roleOf(p))})</option>`;
  }).join('');
  // A reviewer saved before (by a shared name, or someone no longer listed) stays chosen until it is changed.
  return (found ? '' : `<option value="${esc(chosen)}" selected>${esc(chosen)} (as saved)</option>`) + options;
}

function tpRenderReviewSection(d) {
  const req = d.review_requirement || 'none';
  const people = tpPeopleList();
  const ctx = tpState.options?.project_context;
  const clients = ctx?.client_approvers || [];
  const needInternal = req === 'internal' || req === 'internal_and_client';
  const needClient = req === 'client' || req === 'internal_and_client';
  return `<div class="field">
      <label for="tpReviewReq">Review requirement</label>
      <select class="form-input tp-select ${tpReviewToneClass(req)}" id="tpReviewReq" data-tp-field="review_requirement">
        <option value="none"${req === 'none' ? ' selected' : ''}>No review required</option>
        <option value="internal"${req === 'internal' ? ' selected' : ''}>Internal review</option>
        ${d.mode === 'project' ? `<option value="client"${req === 'client' ? ' selected' : ''}>Client approval</option>` : ''}
        ${d.mode === 'project' ? `<option value="internal_and_client"${req === 'internal_and_client' ? ' selected' : ''}>Internal review + Client approval</option>` : ''}
      </select>
    </div>
    ${needInternal ? `<div class="field">
      <label for="tpReviewer">Internal reviewer <span class="req-star">*</span></label>
      <select class="form-input" id="tpReviewer" data-tp-field="reviewer" required>
        <option value="">Choose reviewer…</option>
        ${tpReviewerOptions(people, d.reviewer, p => TP_ROLE_LABELS[p.role] || String(p.role || '').replaceAll('_', ' '))}
      </select>
    </div>` : ''}
    ${needClient ? `<div class="field">
      <label for="tpClientReviewer">Authorized client approver</label>
      ${clients.length ? `<select class="form-input" id="tpClientReviewer" data-tp-field="client_reviewer">
        <option value="">Choose client approver…</option>
        ${clients.map(c => `<option value="${esc(c.name)}"${c.name === d.client_reviewer ? ' selected' : ''}>${esc(c.name)}${c.email ? ' · ' + esc(c.email) : ''}</option>`).join('')}
      </select>` : `<input class="form-input" id="tpClientReviewer" type="text" placeholder="Client approver name" value="${esc(d.client_reviewer)}" data-tp-field="client_reviewer">`}
    </div>` : ''}
    ${req === 'internal_and_client' ? `<div class="tp-warn-box">Internal review is enforced before client approval. Submitting for review will require an attachment or link as evidence.</div>` : ''}
    ${(needInternal || needClient) && req !== 'internal_and_client' ? `<div class="tp-hint">Submitting this task for review will require at least one attachment or link as evidence.</div>` : ''}`;
}

const TP_REMIND_WHEN = [['On the due date', 'On the due date'], ['1 day before', '1 day before'], ['2 days before', '2 days before'], ['3 days before', '3 days before'],
  ['1 week before', '1 week before'], ['day', 'On a day I choose']];   // the words reminder_core.py reads
const TP_REPEAT_WORDS = {daily: 'Daily', weekly: 'Weekly', biweekly: 'Every 2 weeks', monthly: 'Monthly', quarterly: 'Every 3 months'};
const TP_REVIEW_RULE_WORDS = {none: 'No review', internal: 'Internal review', client: 'Client approval', internal_and_client: 'Internal review, then client approval'};
const TP_VISIBILITY_WORDS = {project: 'Project team', team: 'Whole team', private: 'Only me'};
const TP_STAGE_WORDS = {internal_pending: 'Waiting for internal review', client_pending: 'Waiting for client approval',
  changes_requested: 'Changes requested', approved: 'Approved', internal: 'Internal review', client: 'Client approval'};

function tpStageWords(stage) {
  return TP_STAGE_WORDS[stage] || String(stage || '').replaceAll('_', ' ');
}

// 135 minutes reads as "2 h 15 min"; under an hour stays in minutes.
// The project a new task starts on: the one being worked in, or the only one there is. Otherwise it is asked.
function tpOnlyProject() {
  if (state.scope?.project_id) return state.scope.project_id;
  return state.projects?.length === 1 ? state.projects[0].id : '';
}

function tpHoursText(minutes) {
  const m = Math.max(0, Math.round(Number(minutes) || 0));
  const h = Math.floor(m / 60), rest = m % 60;
  if (!h) return `${rest} min`;
  return rest ? `${h} h ${rest} min` : `${h} h`;
}

const TP_DEP_CHOICES = [['hard', 'Must finish first'], ['soft', 'Should finish first'], ['related', 'Related only']];

// One subtask: what, who and by when. A saved one is its own task, so it is only shown.
function tpSubtaskRow(s, i, d, people) {
  const dot = `<span class="fchip-dot ${tpStatusToneClass(s.status || 'open')}" aria-hidden="true"></span>`;
  if (s.saved) return `<div class="tp-list-row fc-item">${dot}<span class="fc-item-name">${esc(s.title)}</span>${tpStatusPillHtml(s.status)}${s.due_date ? tpDueChip(s) : ''}<span class="muted">Saved</span></div>`;
  const names = people.map(p => p.display_name);
  if (s.assignee && !names.includes(s.assignee)) names.unshift(s.assignee);
  return `<div class="tp-list-row fc-item">${dot}
    <input class="form-input fc-item-text" id="tpSub${i}" type="text" maxlength="400" aria-label="Subtask ${i + 1}" value="${esc(s.title)}" data-tp-sub="${i}" data-k="title">
    ${fieldChip({id: 'tpSubWho' + i, label: 'Owner', icon: 'me', clear: true, control: `<select class="form-input" id="tpSubWho${i}" name="assignee" data-tp-sub="${i}" data-k="assignee">
      <option value="">Same as the task${d.assignee ? ` (${esc(d.assignee)})` : ''}</option>${names.map(n => `<option value="${esc(n)}"${n === s.assignee ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>`})}
    ${fieldChip({id: 'tpSubDue' + i, label: 'Due', icon: 'overdue', kind: 'date', due: true, clear: true, control: `<input class="form-input" id="tpSubDue${i}" type="date" value="${esc(s.due_date || '')}" data-tp-sub="${i}" data-k="due_date">`})}
    <button type="button" class="tp-chip-x" data-tp-action="rm-subtask" data-i="${i}" aria-label="Remove ${esc(s.title)}">×</button></div>`;
}

// One task this one waits for, with its stage and due date in the board's colours. i is -1 for a link already saved.
function tpDependencyRow(dep, i, tasks) {
  const t = tasks.find(x => Number(x.id) === Number(dep.predecessor_id)) || {status: dep.status || 'open'};
  const words = (TP_DEP_CHOICES.find(([k]) => k === dep.kind) || [, tpDepKindLabel(dep.kind)])[1];
  return `<div class="tp-list-row fc-item"><span class="fchip-dot ${tpStatusToneClass(t.status)}" title="${esc(tpStatusWord(t.status))}"></span>
    <span class="fc-item-name">${esc(dep.title || 'Task')}</span>${t.due_date ? tpDueChip(t) : ''}
    ${i < 0 ? `<span class="muted" title="Already linked">${esc(words)}</span>`
      : `<select class="form-input fc-item-kind" id="tpDepKind${i}" aria-label="How ${esc(dep.title || 'this task')} is linked" data-tp-dep="${i}">${TP_DEP_CHOICES.map(([k, w]) => `<option value="${k}"${k === dep.kind ? ' selected' : ''}>${w}</option>`).join('')}</select>
        <button type="button" class="tp-chip-x" data-tp-action="rm-dep" data-i="${i}" aria-label="Remove ${esc(dep.title || 'Task')}">×</button>`}</div>`;
}

// A task that must finish first cannot be due after this one starts.
function tpDependencyClash(d, kind, title, due) {
  return kind === 'hard' && d.start_date && due && d.start_date < due
    ? `This task starts on ${dayText(d.start_date)}, before "${title || 'that task'}" is due on ${dayText(due)}. Move the start date, or choose "Should finish first".` : '';
}

function tpRenderPanel() {
  const d = tpState.draft;
  if (!d) return '';
  const opts = tpState.options || {};
  const canProject = opts.can_create_project_task !== false;
  const ctx = opts.project_context;
  const people = tpPeopleList();
  const ambiguousOwners = tpAmbiguousOwnerNames();
  const ownerOptions = [];
  const ownerConflicts = [];
  for (const p of people) {
    // F11: each suggestion shows the name and role; the username is secondary text.
    const role = tpRoleLabel(p.role);
    if (!ambiguousOwners.has(p.display_name.trim().toLowerCase())) {
      ownerOptions.push(`<option value="${esc(p.display_name)}" label="${esc(role)} · ${esc(p.username)}"></option>`);
    } else if (!ambiguousOwners.has(p.username.trim().toLowerCase())) {
      ownerOptions.push(`<option value="${esc(p.username)}" label="${esc(p.display_name)} · ${esc(role)} · ${esc(p.username)}"></option>`);
    } else {
      ownerConflicts.push(`<small>Cannot select ${esc(p.display_name)} (${esc(p.username)}). Both the name and username match other people.</small>`);
    }
  }
  const milestones = d.mode === 'project' ? (ctx?.milestones || []) : [];
  const openTasks = d.mode === 'project' ? (ctx?.tasks || []) : [];
  const projectDocs = d.mode === 'project' ? (ctx?.documents || []) : [];
  const typeList = opts.task_types || [];
  const editing = Boolean(tpState.editTaskId);
  const project = d.mode === 'project';
  const priorities = opts.priorities || tpField('priority').options || taskPriorities();
  // An older priority (Urgent) is still a saved value: show it chosen rather than lighting nothing.
  const priorityChoices = d.priority && !priorities.includes(d.priority) ? [...priorities, d.priority] : priorities;
  const option = (value, label, chosen, tone = '') => `<option value="${esc(value)}"${tone ? ` class="fc-dot ${tone}"` : ''}${String(value) === String(chosen) ? ' selected' : ''}>${esc(label)}</option>`;
  const automated = Boolean(d.flow || d.automation);
  const text = (id, name, attrs = '') => `<input class="form-input" id="${id}" type="text" value="${esc(d[name])}" data-tp-field="${name}"${attrs}>`;
  const date = (id, name) => `<input class="form-input" id="${id}" name="${name}" type="date"${tpRequiredAttr(name)} value="${esc(d[name])}" data-tp-field="${name}">`;
  const removable = (label, action, i) => `<div class="tp-list-row"><span>${esc(label)}</span><button type="button" class="tp-chip-x" data-tp-action="${action}" data-i="${i}" aria-label="Remove ${esc(label)}">×</button></div>`;
  const listOf = rows => rows ? `<div class="tp-list-items">${rows}</div>` : '';
  const adder = (action, controls, word = 'Add') => `<div class="tp-inline-add">${controls}<button type="button" class="btn btn-secondary btn-sm" data-tp-action="${action}">${word}</button></div>`;

  const suggestion = project && !editing && !d.flow ? suggestedTaskFlow(opts, d.task_type) : '';
  const planned = d.recurring || d.review_requirement !== 'none';
  const flowUsed = Boolean(automated || suggestion);
  const statusChoices = [['open', 'Not started'], ['in_progress', 'In progress'], ['in_review', 'In review'], ['blocked', 'Blocked'], ['done', 'Done']];
  const deps = d.existing_dependencies || [];
  const startShown = Boolean(d.start_date || tpField('start_date').required);
  const customFields = typeof regControl === 'function' ? tpFormFields().filter(f => f.custom) : [];

  const chips = [
    project ? fieldChip({id: 'tpProject', label: tpLabel('project_id', true), icon: 'projects', control:
      `<select class="form-input" id="tpProject" name="project_id" required data-tp-field="project_id"${editing ? ' disabled title="A saved task stays in its project"' : ''}>
        ${option('', 'Choose project…', d.project_id)}${(state.projects || []).map(p => option(Number(p.id), p.name, d.project_id)).join('')}</select>`})
      : fieldChip({id: 'tpVisibilityTop', label: 'Visibility', icon: 'eye', control:
      `<select class="form-input" id="tpVisibilityTop" data-tp-field="visibility">${option('private', 'Only me', d.visibility)}${option('team', 'Whole team', d.visibility)}</select>`}),
    fieldChip({id: 'tpAssignee', label: tpLabel('assignee'), icon: 'me', kind: 'text', control:
      `<input class="form-input" id="tpAssignee" name="assignee" list="tpPeopleList"${tpRequiredAttr('assignee')} placeholder="${esc(tpField('assignee').label)}" value="${esc(d.assignee)}" data-tp-field="assignee">
       <datalist id="tpPeopleList">${ownerOptions.join('')}</datalist>`}),
    fieldChip({id: 'tpDueDate', label: tpLabel('due_date'), icon: 'overdue', kind: 'date', prefix: true, due: true, clear: true, control: date('tpDueDate', 'due_date')}),
    fieldChip({id: 'tpPriority', label: tpLabel('priority'), tone: tpPriorityToneClass(d.priority), mark: tpPriorityBars(d.priority), control:
      `<select class="form-input" id="tpPriority" name="priority"${tpRequiredAttr('priority')} data-tp-field="priority">${priorityChoices.map(p => option(p, p, d.priority, tpPriorityToneClass(p))).join('')}</select>`}),
    fieldChip({id: 'tpStatus', label: 'Status', tone: tpStatusToneClass(d.status), control:
      `<select class="form-input" id="tpStatus" name="status"${project && automated ? ' disabled' : ''} data-tp-field="status">${statusChoices.map(([k, w]) => option(k, w, d.status, tpStatusToneClass(k))).join('')}</select>`}),
    project ? fieldChip({id: 'tpType', label: 'Type', icon: 'swatch', prefix: true, control:
      `<select class="form-input" id="tpType" name="task_type" data-tp-field="task_type">${typeList.filter(t => t.key !== 'personal').map(t => option(t.key, t.label, d.task_type)).join('')}</select>`}) : '',
    fieldChip({id: 'tpStartDate', label: tpLabel('start_date'), icon: 'calendar', kind: 'date', prefix: true, detail: 'start', shown: startShown, control: date('tpStartDate', 'start_date')}),
    project ? fieldChip({id: 'tpMilestone', label: 'Milestone', icon: 'scope', prefix: true, clear: true, control:
      `<select class="form-input" id="tpMilestone" name="stage_id" data-tp-field="stage_id">${option('', 'No milestone', d.stage_id)}${milestones.map(m => option(Number(m.id), m.name, d.stage_id)).join('')}</select>`}) : '',
    fieldChip({id: 'tpEffort', label: 'Estimate in hours', icon: 'measure', kind: 'text', unit: 'hours', detail: 'effort', shown: Boolean(d.estimated_hours), control:
      `<input class="form-input" id="tpEffort" type="number" min="0" max="1500" step="0.5" placeholder="Estimate" value="${esc(d.estimated_hours)}" data-tp-field="estimated_hours">`}),
    project ? fieldChip({id: 'tpRoom', label: 'Room or area', icon: 'tile', kind: 'text', detail: 'place', shown: Boolean(d.room || d.trade), control: text('tpRoom', 'room', ' maxlength="80" placeholder="Room or area"')}) : '',
    project ? fieldChip({id: 'tpTrade', label: 'Trade', icon: 'hardware', kind: 'text', detail: 'place', shown: Boolean(d.room || d.trade), control: text('tpTrade', 'trade', ' maxlength="80" placeholder="Trade"')}) : '',
    project ? fieldChip({id: 'tpVisibilityAdv', label: 'Visibility', icon: 'eye', detail: 'visibility', shown: d.visibility !== 'project', control:
      `<select class="form-input" id="tpVisibilityAdv" data-tp-field="visibility">${option('project', 'Project team', d.visibility)}${option('team', 'Whole team', d.visibility)}${option('private', 'Only me', d.visibility)}</select>`}) : '',
  ].join('');

  // [key, name, icon, holds something, what it shows]
  const details = [
    ['collaborators', 'Collaborators', 'gang', d.collaborators.length > 0,
      `${d.collaborators.length ? `<div class="tp-chips">${d.collaborators.map((c, i) => `<span class="tp-chip">${esc(c)}<button type="button" class="tp-chip-x" data-tp-action="rm-collab" data-i="${i}" aria-label="Remove ${esc(c)}">×</button></span>`).join('')}</div>` : ''}
      <select class="form-input" id="tpCollabPick" data-tp-action="add-collab" aria-label="Collaborators">
        <option value="">Add a person…</option>${people.filter(p => p.display_name !== d.assignee && !d.collaborators.includes(p.display_name)).map(p => `<option value="${esc(p.display_name)}">${esc(p.display_name)}</option>`).join('')}</select>`],
    ['checklist', 'Checklist', 'task', d.checklist.length > 0,
      listOf(d.checklist.map((c, i) => removable(c.text, 'rm-check', i)).join(''))
      + adder('add-check', '<input class="form-input" id="tpCheckInput" type="text" aria-label="Checklist item" placeholder="Add checklist item…">')],
    ['subtasks', 'Subtasks', 'sheet', d.subtasks.length > 0,
      listOf(d.subtasks.map((s, i) => tpSubtaskRow(s, i, d, people)).join(''))
      + adder('add-subtask', '<input class="form-input" id="tpSubtaskInput" type="text" maxlength="400" enterkeyhint="done" autocomplete="off" aria-label="Subtask" placeholder="What is the next step? Press Enter to add it">')
      + (d.subtasks.some(s => !s.saved) ? '' : '<p class="tp-hint">Each subtask becomes its own task. It takes this task\'s owner and due date unless you choose others.</p>')],
    ['links', 'Links and files', 'attach', d.links.length + d.attachments.length > 0,
      listOf(d.links.map((l, i) => removable(l.label, 'rm-link', i)).join('') + d.attachments.map((f, i) => removable(f.name, 'rm-attach', i)).join(''))
      + adder('add-link', `<input class="form-input" id="tpLinkUrl" type="url" aria-label="Link" placeholder="https://…"><input class="form-input" id="tpLinkLabel" type="text" aria-label="Link name" placeholder="Name (optional)">`)
      + (projectDocs.length ? adder('add-doc', `<select class="form-input" id="tpDocSelect" aria-label="Project file"><option value="">Attach a project file…</option>${projectDocs.map(doc => `<option value="${Number(doc.id)}" data-name="${esc(doc.name)}">${esc(doc.name)}</option>`).join('')}</select>`, 'Attach') : '')],
    ['tags', 'Tags', 'pin', d.tags.some(t => t.toLowerCase() !== 'personal'),
      `${d.tags.length ? `<div class="tp-chips">${d.tags.map((t, i) => {
        const locked = !project && t.toLowerCase() === 'personal';
        return `<span class="tp-chip">#${esc(t)}${locked ? '' : `<button type="button" class="tp-chip-x" data-tp-action="rm-tag" data-i="${i}" aria-label="Remove ${esc(t)}">×</button>`}</span>`;
      }).join('')}</div>` : ''}` + adder('add-tag', '<input class="form-input" id="tpTagInput" type="text" aria-label="Tag" placeholder="e.g. client-visit">')],
    project && automated ? null : ['review', 'Review', 'done', d.review_requirement !== 'none', tpRenderReviewSection(d)],
    project ? ['deps', 'Dependencies', 'blocked', d.dependencies.length + deps.length > 0,
      listOf(deps.map(dep => tpDependencyRow(dep, -1, openTasks)).join('') + d.dependencies.map((dep, i) => tpDependencyRow(dep, i, openTasks)).join(''))
      + (openTasks.length || d.dependencies.length + deps.length ? '' : '<p class="tp-hint">This project has no other open task to wait for yet.</p>')
      + (!tpDependencyChoices(openTasks, d).length ? '' : adder('add-dep', `<select class="form-input" id="tpDepTask" aria-label="Task to wait for"><option value="">Choose a task…</option>${tpDependencyChoices(openTasks, d).map(t =>
          `<option value="${Number(t.id)}" data-title="${esc(t.title)}" data-due="${esc(t.due_date || '')}">${esc(t.title)}${t.due_date ? ' (due ' + esc(dayText(t.due_date)) + ')' : ''}</option>`).join('')}</select>
        <select class="form-input" id="tpDepKind" aria-label="How they are linked">${TP_DEP_CHOICES.map(([k, w]) => option(k, w, 'hard')).join('')}</select>`))] : null,
    ['repeat', 'Repeat', 'refresh', d.recurring,
      `<label class="fc-check"><input type="checkbox" id="tpRecurring"${automated ? ' disabled' : ''} data-tp-field="recurring"${d.recurring ? ' checked' : ''}> Repeat this task</label>
      ${d.recurring ? `<div class="fc-grid">
        <div class="field"><label for="tpRecFreq">Repeats</label><select class="form-input" id="tpRecFreq" data-tp-field="recurrence_frequency">${['daily', 'weekly', 'biweekly', 'monthly', 'quarterly'].map(f => option(f, TP_REPEAT_WORDS[f], d.recurrence_frequency)).join('')}</select></div>
        <div class="field"><label for="tpRecInt">Every</label><input class="form-input" id="tpRecInt" type="number" min="1" max="52" value="${Number(d.recurrence_interval || 1)}" data-tp-field="recurrence_interval"></div>
        <div class="field"><label for="tpRecUntil">Until (optional)</label><input class="form-input" id="tpRecUntil" type="date" value="${esc(d.recurrence_until)}" data-tp-field="recurrence_until"></div></div>` : ''}`],
    ['reminders', 'Reminders', 'inbox', d.reminders.length > 0,
      listOf(d.reminders.map((r, i) => removable(r.when + (r.note ? (r.when ? ', ' : '') + r.note : ''), 'rm-rem', i)).join(''))
      + adder('add-rem', '<select class="form-input" id="tpRemWhen" aria-label="When to remind">' + TP_REMIND_WHEN.map(([value, label]) => `<option value="${value}">${label}</option>`).join('')
        + '</select><input class="form-input" id="tpRemDay" type="date" aria-label="Reminder day" hidden><input class="form-input" id="tpRemTime" type="time" value="09:00" aria-label="Reminder time"><input class="form-input" id="tpRemNote" type="text" maxlength="200" aria-label="Reminder note" placeholder="Note (optional)">')],
    project && !(editing && !d.automation) ? ['flow', 'Task automation', 'capture', flowUsed, editing
      ? `<p class="tp-hint">${esc(d.automation.name)} v${Number(d.automation.version)}, now at ${esc(d.automation.label)}</p>`
      : `<select class="form-input" aria-label="Task automation" data-tp-field="flow"${planned ? ' disabled' : ''}><option value="">Standard task</option>${(opts.automations || []).map(w =>
          option(w.key, `${w.name} v${Number(w.version)}, starts at ${w.start}`, d.flow)).join('')}</select>
        ${d.flow ? taskAutomationPreview(opts, d.flow) : planned ? '<p class="tp-hint">Clear repeat and review to use an automation.</p>' : suggestion}`] : null,
    // The owner's extra fields, filled with the saved values when editing (typed values live in the draft, so a redraw keeps them).
    ...customFields.map(f => ['custom-' + f.name, f.label, 'draft', Boolean(f.required || d.custom[f.name]),
      `<label class="sr-only" for="f-${esc(f.name)}">${tpLabel(f.name)}</label>${f.required ? '<span class="req-star" aria-hidden="true">*</span>' : ''}${regControl(f, 'f-' + f.name, d.custom[f.name] || '', 'custom.' + f.name)}`]),
  ].filter(Boolean);
  const quick = ['subtasks', 'deps'];   // beside "Add detail", not inside it
  const count = (n, one, many = one + 's') => n ? `${n} ${n === 1 ? one : many}` : '';
  const sums = {collaborators: d.collaborators.join(', '), checklist: count(d.checklist.length, 'item'),
    subtasks: count(d.subtasks.length, 'subtask'), links: count(d.links.length + d.attachments.length, 'link or file', 'links and files'),
    tags: d.tags.map(t => '#' + t).join(' '), review: TP_REVIEW_RULE_WORDS[d.review_requirement],
    deps: [...deps, ...d.dependencies].map(x => x.title || 'Task').join(', '),
    repeat: d.recurring ? `Every ${Number(d.recurrence_interval) > 1 ? d.recurrence_interval + ' times ' : ''}${d.recurrence_frequency}` : '',
    reminders: count(d.reminders.length, 'reminder'), flow: d.flow || d.automation?.name || 'Suggested'};
  const tray = [
    ['start', tpField('start_date').label, 'calendar', startShown],
    ['effort', 'Estimate', 'measure', Boolean(d.estimated_hours)],
    project && ['place', 'Room and trade', 'tile', Boolean(d.room || d.trade)],
    ...details.filter(([key]) => !(key === 'flow' && editing) && !quick.includes(key)).map(([key, name, ic, used]) => [key, name, ic, used]),
    project && ['visibility', 'Visibility', 'eye', d.visibility !== 'project'],
  ].filter(Boolean);
  const projectOff = canProject && (state.projects || []).length ? '' : ' disabled title="No project available or role restricted"';

  return `<div class="tp-panel fc">
    <label class="sr-only" for="f-title">${tpLabel('title', true)}</label>
    <div class="fc-name"><input class="form-input fc-title" id="f-title" name="title" type="text" required maxlength="400" autocomplete="off" placeholder="${esc(tpField('title').label)}" value="${esc(d.title)}" data-tp-field="title"><span class="req-star" aria-hidden="true">*</span></div>
    <label class="sr-only" for="tpDesc">${tpLabel('description')}</label>
    <textarea class="form-input fc-brief" id="tpDesc" name="description" rows="1" maxlength="${Number(tpField('description').maxlength || 2000)}"${tpRequiredAttr('description')} placeholder="${tpField('description').required ? 'Add a description *' : 'Add a description'}" data-tp-field="description">${esc(d.description)}</textarea>
    <div class="fc-chips">${chips}</div>
    ${ownerConflicts.length ? `<div class="tp-hint">${ownerConflicts.join('')}</div>` : ''}
    ${d.suggested_due_date && d.suggested_due_date !== d.due_date ? `<div class="tp-hint">This milestone suggests ${esc(dayText(d.suggested_due_date))}. <button type="button" class="link-btn" data-tp-action="use-suggested-due">Use that due date</button></div>` : ''}
    ${tpRenderDynamicTypeFields(d)}
    ${details.map(([key, name, , used, html]) => fcFold(key, name, html, used, {sum: sums[key],
      keep: customFields.some(f => f.required && 'custom-' + f.name === key)})).join('')}
    <div class="fc-bar"><span class="fc-adds">${fcTrayButton()}${fcQuick(details.filter(([key]) => quick.includes(key)))}</span>
      ${editing ? `<span class="tp-hint">A saved task stays in its project${project ? '' : ' (this one is personal)'}. To move the work, add a new task there.</span>`
        : `<span class="fc-switches">${fcSwitch('Personal task', !project, `data-tp-action="mode" data-mode="${project ? 'personal' : 'project'}"${project ? '' : projectOff}`)}
          ${fcSwitch('Create another', tpState.again, 'data-tp-action="again"')}</span>`}
    </div>
    ${fcTray(tray)}
  </div>`;
}

function tpSyncMount() {
  const host = $('modalFields');
  const dlg = $('entryDialog');
  if (!host || dlg?.dataset.type !== 'task') return;
  const trayOpen = host.querySelector('#fcTray')?.classList.contains('is-open');
  const prevScroll = host.scrollTop;
  const activeId = document.activeElement && dlg.contains(document.activeElement) ? document.activeElement.id : '';
  const putBack = fcKeepTyped(host);
  host.innerHTML = tpRenderPanel();
  fcMount(host);
  putBack();
  host.querySelector('[data-ops-preview][data-editable="true"]')?.click();      // the drawing shows by itself, ready to be tapped
  if (trayOpen) fcToggleTray(host, true);
  host.scrollTop = prevScroll;
  if (activeId) {
    const focusEl = document.getElementById(activeId);
    if (focusEl && typeof focusEl.focus === 'function') {
      try { focusEl.focus({preventScroll: true}); } catch (_) {}
    }
  }
}

async function openTaskPanel(opts = {}) {
  const d = $('entryDialog');
  d.dataset.type = 'task';
  d.dataset.requestKey = formRequestKey();
  d.classList.remove('pp-dialog');
  d.classList.add('tp-dialog');
  $('saveEntry').disabled = false;
  if (opts.editTask) {
    tpState.editTaskId = Number(opts.editTask.id);
    d.dataset.editTaskId = String(opts.editTask.id);
    $('modalTitle').textContent = `Edit task · ${opts.editTask.task_code || ('#' + opts.editTask.id)}`;
    $('saveEntry').textContent = 'Save changes';
    tpResetDraft({prefill: opts.editTask, projectId: opts.editTask.project_id, personal: opts.editTask.is_personal});
  } else {
    tpState.editTaskId = null;
    delete d.dataset.editTaskId;
    // A scope change, a drawing pin or a handover check has its own form, so it is named for what it makes.
    const special = typeof operationAdd === 'object' ? operationAdd[opts.prefill?.task_type] : '';
    $('modalTitle').textContent = special || 'Create task';
    $('saveEntry').textContent = special ? special.replace('Add ', 'Save ') : 'Save task';
    tpResetDraft(opts);
  }
  try {
    // The owner's labels, required rules and extra fields, read fresh every time the panel opens.
    if (typeof loadCreateFormOptions === 'function') await loadCreateFormOptions(true);
    await tpLoadOptions(tpState.draft.project_id || null);
  } catch (err) {
    notify(err.message || 'Could not load task options.', true);
    return;
  }
  fcStart();
  $('modalFields').innerHTML = tpRenderPanel();
  fcMount($('modalFields'));
  tpState.openedTask = opts.editTask || null;
  tpState.openedPayload = null;
  if (opts.editTask) try { tpState.openedPayload = structuredClone(tpBuildPayload()); } catch (_) { /* a saved task that breaks a newer rule: every box is sent, as before */ }
  if (!d.open) d.showModal();
  $('f-title').focus();
  $('modalFields').querySelector('[data-ops-preview][data-editable="true"]')?.click();
}

// "Create another": after a save the form stays, keeping where the work belongs and clearing what it is.
function tpStartAnother() {
  const d = tpState.draft;
  const {mode, project_id, task_type, priority, assignee, stage_id, room, trade, due_date, start_date} = d;
  tpResetDraft({projectId: project_id, personal: mode === 'personal',
    prefill: {task_type, priority, assignee, stage_id, room, trade, due_date, start_date}});
  $('entryDialog').dataset.requestKey = formRequestKey();
  delete $('entryDialog').dataset.edited;
  fcStart();
  $('modalFields').innerHTML = '';   // nothing typed for the last task is carried over
  tpSyncMount();
  $('f-title').focus();
}

// The reminder being written in the "add" boxes. Its words say it is wanted, whether or not Add was pressed.
function tpTypedReminder(d, needed = false) {
  const choice = $('tpRemWhen')?.value || '', day = choice === 'day' ? $('tpRemDay')?.value : choice, note = ($('tpRemNote')?.value || '').trim();
  if (!needed && !note && !(choice === 'day' && day)) return [];
  if (!day) throw new Error('Choose the day for this reminder.');
  if (choice !== 'day' && !d.due_date) throw new Error('Add a due date first, or choose a fixed day: this reminder counts back from the due date.');
  return [{when: `${day}${choice === 'day' ? ' ' : ', '}${$('tpRemTime')?.value || '09:00'}`, note}];
}

// What was chosen or typed in an "add" box when Save is pressed. It is still wanted, whether or not Add was pressed first.
function tpNotYetAdded(d) {
  const kept = {reminders: [...d.reminders, ...tpTypedReminder(d)], dependencies: [...d.dependencies], links: [...d.links], attachments: [...d.attachments], tags: [...d.tags]};
  const wait = $('tpDepTask'), opt = wait?.selectedOptions?.[0];
  if (wait?.value && !d.dependencies.some(x => x.predecessor_id === Number(wait.value))) {
    const kind = $('tpDepKind')?.value || 'hard', clash = tpDependencyClash(d, kind, opt?.dataset.title, opt?.dataset.due || '');
    if (clash) throw new Error(clash);
    kept.dependencies.push({predecessor_id: Number(wait.value), title: opt?.dataset.title || '', kind});
  }
  const url = $('tpLinkUrl')?.value.trim() || '';
  if (url) {
    if (!/^https?:\/\//i.test(url)) throw new Error('Enter a link starting with http:// or https://');
    kept.links.push({label: $('tpLinkLabel')?.value.trim() || url, url});
  }
  const doc = $('tpDocSelect');
  if (doc?.value) kept.attachments.push({document_id: Number(doc.value), name: doc.selectedOptions[0]?.dataset.name || 'File'});
  const tag = ($('tpTagInput')?.value || '').trim().replace(/^#/, '');
  if (tag && !d.tags.some(t => t.toLowerCase() === tag.toLowerCase())) kept.tags.push(tag);
  return kept;
}

function tpBuildPayload() {
  const pendingCheck = $('tpCheckInput')?.value.trim();
  const pendingSubtask = $('tpSubtaskInput')?.value.trim() || '';   // typed but not yet added: still wanted
  const d = tpState.draft;
  if (!d) return null;
  const editing = Boolean(tpState.editTaskId);
  if (!d.title || d.title.trim().length < 2) throw new Error(`Enter a ${tpField('title').label.toLowerCase()} (at least 2 characters).`);
  if (d.mode === 'project' && !d.project_id) throw new Error('Select a project, or switch to Personal task.');
  // The owner's "make X required" rules, the same list the server checks (a personal task needs no project).
  const values = {title: d.title, assignee: d.assignee, due_date: d.due_date, priority: d.priority,
    start_date: d.start_date, description: d.description, project_id: d.project_id};
  const missing = tpFormFields().filter(f => f.required && !(f.name === 'project_id' && d.mode === 'personal'))
    .filter(f => !String((f.custom ? d.custom[f.name] : values[f.name]) ?? '').trim()).map(f => f.label);
  if (missing.length) throw new Error('Fill in the required fields: ' + missing.join(', ') + '.');
  if (d.start_date && d.due_date && d.due_date < d.start_date) throw new Error('Due date cannot be before start date.');
  if ((d.review_requirement === 'internal' || d.review_requirement === 'internal_and_client') && !d.reviewer) {
    throw new Error('Select an internal reviewer when internal review is enabled.');
  }
  if (d.assignee !== tpState.originalAssignee && tpAmbiguousOwnerNames().has(d.assignee.trim().toLowerCase())) {
    throw new Error('More than one person matches this owner. Choose a listed name or username that identifies one person.');
  }
  const estHrs = parseFloat(d.estimated_hours);
  if (String(d.estimated_hours ?? '').trim() && !(estHrs > 0 && estHrs <= 1500)) throw new Error('The estimate is hours above zero, like 4 or 1.5. Leave it empty when you do not know.');
  if (d.recurring && !d.due_date) throw new Error('Choose a due date. The next task of the series is counted from it.');
  const typed = tpNotYetAdded(d);
  const estMins = Number.isFinite(estHrs) && estHrs > 0 ? Math.round(estHrs * 60) : null;
  const payload = {
    project_id: d.mode === 'personal' ? null : Number(d.project_id),
    title: d.title.trim(),
    description: d.description.trim() || null,
    task_type: d.mode === 'personal' ? 'personal' : d.task_type,
    visibility: d.visibility,
    stage_id: d.mode === 'project' && d.stage_id ? Number(d.stage_id) : null,
    assignee: d.assignee.trim(),
    collaborators: d.collaborators,
    start_date: d.start_date || null,
    due_date: d.due_date || '',
    estimated_minutes: estMins,
    priority: d.priority || 'Medium',
    status: d.status || 'open',
    subtasks: [...d.subtasks.filter(x => !x.saved && x.title.trim()).map(({title, assignee, due_date}) => ({title: title.trim(), ...(assignee ? {assignee} : {}), ...(due_date ? {due_date} : {})})),
      ...(pendingSubtask.length >= 2 ? [{title: pendingSubtask}] : [])],   // saved subtasks are already their own tasks
    checklist: pendingCheck ? [...d.checklist, {text: pendingCheck, done: false}] : d.checklist,
    dependencies: typed.dependencies.map(x => ({predecessor_id: x.predecessor_id, kind: x.kind})),
    review_requirement: d.review_requirement || 'none',
    reviewer: d.reviewer || '',
    client_reviewer: d.client_reviewer || '',
    attachments: typed.attachments,
    links: typed.links,
    tags: typed.tags,
    recurrence: d.recurring ? {frequency: d.recurrence_frequency, interval: Number(d.recurrence_interval || 1), until: d.recurrence_until || ''} : null,
    reminders: typed.reminders,
    type_fields: d.type_fields,
  };
  if (d.mode === 'project') {
    payload.room = d.room.trim();
    payload.trade = d.trade.trim();
    if (d.flow && !editing) {
      const flow = tpState.options.automations.find(w => w.key === d.flow);
      if (!flow) throw new Error('Choose a published workflow again.');
      payload.workflow_key = flow.key;
      payload.workflow_version = flow.version;
    }
  }
  // Extra fields: a new task sends what was filled in; an edit sends only what changed (a blank clears a saved value).
  const custom = {};
  for (const f of tpFormFields().filter(x => x.custom)) {
    const value = String(d.custom[f.name] ?? '').trim();
    if (editing ? value !== String(tpState.originalCustom?.[f.name] ?? '').trim() : value) custom[f.name] = value;
  }
  if (Object.keys(custom).length) payload.custom = custom;
  return payload;
}

// An edit sends only the boxes that were changed, with what each one said when the form opened, so a change somebody
// else saved meanwhile is never wiped (the server compares, and asks before it replaces anything).
function tpEditPayload() {
  const payload = tpBuildPayload(), opened = tpState.openedPayload, task = tpState.openedTask;
  if (!payload || !opened) return payload;
  const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
  const changed = {}, seen = {};
  for (const [key, value] of Object.entries(payload)) {
    if (key === 'project_id' || (key === 'subtasks' && !value.length) || same(value, opened[key])) continue;
    changed[key] = value;
    if (key in task) seen[key] = task[key];
  }
  if (!Object.keys(changed).length) throw new Error('Nothing was changed.');
  return {...changed, seen};
}

const tpUploadedNames = new Map();   // link of a file uploaded here -> the name it was chosen under

function tpReviewEvidence() {
  const url = ($('tpRevEvidenceUrl')?.value || '').trim();
  // F8: an uploaded drawing or photo goes to the reviewer under its own file name.
  const evidence = url ? {links: [{label: tpUploadedNames.get(url) || 'Review evidence', url}]} : {};
  const uploaded = tpState.uploadedEvidence;                  // a file sent up from here is named beside the button, not pasted as an address
  if (uploaded && uploaded.taskId === Number(tpState.activeTaskId)) evidence.links = [...(evidence.links || []), uploaded.link];
  const option = $('tpExistingEvidence')?.selectedOptions[0];
  if (option?.value) {
    const kind = option.dataset.kind;
    const item = tpState.detailTask[kind][Number(option.value)];
    evidence[kind] = [...(evidence[kind] || []), item];
  }
  return evidence;
}

async function openTaskDetailDrawer(taskId) {
  try {
    const requestedTaskId = Number(taskId);
    const revisionAtRead = tpChecklistRevision.get(requestedTaskId) || 0;
    const t = await api(`/api/tasks/${requestedTaskId}`);
    const confirmedRevision = tpChecklistRevision.get(requestedTaskId) || 0;
    if (confirmedRevision !== revisionAtRead && tpConfirmedChecklist.has(requestedTaskId)) {
      t.checklist = tpConfirmedChecklist.get(requestedTaskId).map(item => item && typeof item === 'object' ? {...item} : item);
    }
    tpState.detailTask = t;
    tpState.activeTaskId = t.id;
    const body = $('senseDrawerBody');
    const foot = $('senseDrawerFoot');
    $('senseDrawerTitle').textContent = `${t.task_code} · ${t.title}`;
    $('senseDrawerSub').textContent = `${t.is_personal ? 'Personal task' : t.project} · ${t.task_type_label} · ${t.priority}`;
    const tfRows = Object.entries(t.type_fields || {}).map(([k, v]) => `<div class="tp-meta-card"><small>${esc(k.replaceAll('_', ' '))}</small><strong>${esc(v)}</strong></div>`).join('');
    const subRows = (t.subtasks || []).map(s => `<div class="tp-list-row" data-person="${esc(s.assignee || '')}"><span>${esc(s.title)} (${esc(s.assignee || 'Unassigned')})</span>${tpStatusPillHtml(s.status)}</div>`).join('');
    const checklistItems = Array.isArray(t.checklist) ? t.checklist : [];
    const checklistSaving = tpChecklistSaving.has(Number(t.id));
    const checklistRows = checklistItems.map((c, idx) => {
      const txt = typeof c === 'string' ? c : (c?.text || c?.label || '');
      const done = Boolean(typeof c === 'object' && c?.done);
      return `<label class="tp-check-item${done ? ' done' : ''}"><input type="checkbox" data-tp-check-idx="${idx}" data-task-id="${Number(t.id)}"${done ? ' checked' : ''}${checklistSaving ? ' disabled' : ''}><span>${esc(txt)}</span></label>`;
    }).join('');
    const comments = Array.isArray(t.comments) ? t.comments : [];
    const commentRows = comments.map(c => `<div class="tp-comment">
      <div class="tp-comment-head"><strong>${esc(c.author_name || 'Team member')}</strong><span>${esc(time(c.created_at))}</span></div>
      <div class="tp-comment-body">${esc(c.body)}</div>
    </div>`).join('');
    // F9: the person who sent the work for review does not get the decision buttons.
    const lastSubmission = (t.review_history || []).findLast(entry => entry.action === 'submitted');
    const submittedByMe = !!lastSubmission && (lastSubmission.actor_id != null
      ? Number(lastSubmission.actor_id) === Number(state.user?.id)
      : lastSubmission.actor === (state.user?.display_name || state.user?.username));
    const canDecideReview = t.status === 'in_review' && !submittedByMe && roleIn('TASK_CREATE_ROLES');
    const reviewLabels = {submitted: 'Submitted for review', request_changes: 'Changes requested', approve: 'Review approved'};
    const revRows = (t.review_history || []).slice().reverse().map(r => `<div class="tp-comment">
      <strong>${esc(reviewLabels[r.action] || r.action)}</strong>
      <small class="muted">${String(r.stage || '').startsWith('client') ? 'Client approval' : 'Internal review'} · ${esc(r.actor || '')} · ${esc(time(r.at))}</small>
      ${r.note ? `<div class="tp-comment-body">${esc(r.note)}</div>` : ''}
      ${r.action === 'submitted' && !(canDecideReview && r === lastSubmission) ? submissionEvidence(r, 'Evidence sent') : ''}
    </div>`).join('');
    const needsReview = (t.review_requirement || 'none') !== 'none';
    const canSubmitReview = !t.automation && !(t.is_closed ?? t.status === 'done') && t.status !== 'in_review' && !t.review_waiting_for_registration;   // nothing to review on finished or cancelled work
    const canEdit = t.is_personal || roleIn('WORK_ROLES');
    const canMove = canEdit || tpIsMine(t);                                  // somebody in accounts still starts and finishes their own task
    const canDeleteTask = roleIn('APPROVER_ROLES') || (t.is_personal && t.created_by_id === state.user?.id);

    const dateRange = (t.start_date && t.due_date) ? `${dayText(t.start_date)} → ${dayText(t.due_date)}` : (t.due_date || t.start_date ? dayText(t.due_date || t.start_date) : 'Not set');
    const createdFmt = time(t.created_at);                    // local time, not the stored UTC clock
    const completedFmt = t.completed_at ? time(t.completed_at) : '—';
    const drawerHtml = `<div class="tp-detail">
      <div class="tp-drawer-hero">
        <div class="tp-drawer-bar">
          <div class="row-actions">
            ${tpStatusPillHtml(t.status)}
            ${tpWaitingTag(t)}
            ${tpPriorityChip(t.priority)}
            ${t.due_date ? tpDueChip(t) : ''}
          </div>
          <div class="row-actions">
            ${canEdit ? `<button type="button" class="btn btn-secondary btn-sm" data-tp-action="edit-detail-task" data-id="${Number(t.id)}">Edit task</button>` : ''}
            ${canDeleteTask ? `<button type="button" class="tp-act-btn tp-act-del" data-nw="delete-task" data-id="${Number(t.id)}" title="Delete task" aria-label="Delete task">Delete</button>` : ''}
          </div>
        </div>
        ${t.description ? `<p class="tp-drawer-desc">${esc(t.description)}</p>` : ''}
        ${(t.is_personal || (t.tags || []).length) ? `<div class="tp-chips">
          ${t.is_personal ? '<span class="tp-chip tp-chip-personal">#personal</span>' : ''}
          ${(t.tags || []).filter(x => x.toLowerCase() !== 'personal').map(x => `<span class="tp-chip">#${esc(x)}</span>`).join('')}
        </div>` : ''}
      </div>

      
      ${t.automation ? taskFlowPanel(t) : canMove ? `<div class="tp-stage-stepper"  role="group" aria-label="Task workflow stage">
        ${[['open', 'Not started'], ['in_progress', 'In progress'], ['in_review', 'In review'], ['done', 'Done']].map(([k, lbl], idx) => {
          const cur = tpNormStatus(t.status);
          const order = {open: 0, in_progress: 1, in_review: 2, done: 3, blocked: -1};
          const active = cur === k;
          const passed = order[cur] > idx;
          return `<button type="button" class="tp-step-btn ${tpStatusToneClass(k)}${active ? ' active' : ''}${passed ? ' passed' : ''}" data-tp-transition="${k}" data-id="${Number(t.id)}" aria-pressed="${active}">${passed ? '✓ ' : ''}${lbl}</button>`;
        }).join('')}
        <button type="button" class="tp-step-btn tp-tone-blocked tp-step-blocked${tpNormStatus(t.status) === 'blocked' ? ' active' : ''}" data-tp-transition="blocked" data-id="${Number(t.id)}" aria-pressed="${tpNormStatus(t.status) === 'blocked'}">Blocked</button>
      </div>` : ''}

      <div class="tp-prop-grid">
        <div class="tp-prop-row"><span class="tp-prop-k">Assignee</span><strong class="tp-prop-v" data-person="${esc(t.assignee || '')}">${esc(t.assignee || 'Unassigned')}</strong></div>
        <div class="tp-prop-row"><span class="tp-prop-k">Schedule</span><strong class="tp-prop-v">${esc(dateRange)}</strong></div>
        ${t.room ? `<div class="tp-prop-row"><span class="tp-prop-k">Room or area</span><strong class="tp-prop-v">${esc(t.room)}</strong></div>` : ''}
        ${t.trade ? `<div class="tp-prop-row"><span class="tp-prop-k">Trade</span><strong class="tp-prop-v">${esc(t.trade)}</strong></div>` : ''}
        <div class="tp-prop-row"><span class="tp-prop-k">Progress</span><strong class="tp-prop-v">${Number(t.progress || 0)}%</strong></div>
        <div class="tp-prop-row"><span class="tp-prop-k">Review rule</span><strong class="tp-prop-v">${esc(TP_REVIEW_RULE_WORDS[t.review_requirement || 'none'] || String(t.review_requirement).replaceAll('_', ' '))}${t.reviewer ? ' · ' + esc(t.reviewer) : ''}</strong></div>
        <div class="tp-prop-row"><span class="tp-prop-k">Visibility</span><strong class="tp-prop-v">${esc(TP_VISIBILITY_WORDS[t.visibility || 'project'] || t.visibility)}</strong></div>
        ${t.recurrence?.frequency ? `<div class="tp-prop-row"><span class="tp-prop-k">Repeats</span><strong class="tp-prop-v">${esc(tpRepeatWords(t.recurrence))}</strong></div>` : ''}
        <div class="tp-prop-row"><span class="tp-prop-k">Time logged</span><strong class="tp-prop-v" data-tp-time-total>${esc(tpHoursText(t.time_spent_minutes))}${t.estimated_minutes ? ' of ' + esc(tpHoursText(t.estimated_minutes)) + ' estimated' : ''}</strong></div>
      </div>

      ${revRows ? `<div class="tp-section"><div class="tp-section-title">Review history</div>
        <div class="tp-list-items">${revRows}</div></div>` : ''}
      ${tfRows ? `<div class="tp-section"><div class="tp-section-title">${esc(t.task_type_label)} details</div><div class="tp-meta-grid">${tfRows}</div></div>` : ''}
      ${checklistRows ? `<div class="tp-section"><div class="tp-section-title" data-tp-check-summary="${Number(t.id)}">Checklist (${checklistItems.filter(c => c && c.done).length}/${checklistItems.length})</div><div class="tp-list-items">${checklistRows}</div></div>` : ''}
      ${subRows ? `<div class="tp-section"><div class="tp-section-title">Subtasks (${t.subtasks.length})</div><div class="tp-list-items">${subRows}</div></div>` : ''}
      ${(!t.is_personal && canEdit && !taskIsClosed(t)) ? `<div class="tp-section tp-section-inline"><span class="tp-section-title">Quick time log</span>
        <div class="row-actions">
          <button type="button" class="tp-act-btn" data-tp-log-time="30" data-id="${Number(t.id)}">+30 min</button>
          <button type="button" class="tp-act-btn" data-tp-log-time="60" data-id="${Number(t.id)}">+1 hr</button>
          <button type="button" class="tp-act-btn" data-tp-log-time="120" data-id="${Number(t.id)}">+2 hrs</button>
        </div>
      </div>` : ''}
      ${canSubmitReview ? `${needsReview ? '<div class="tp-section"><div class="tp-section-title">Submit for review</div>' : '<details class="tp-sys-details"><summary>Add a file, or ask someone to review this anyway</summary>'}
        <div class="tp-review-box">
          <div class="tp-inline-add">
            <input class="form-input" id="tpRevEvidenceUrl" type="url" placeholder="Paste evidence link (https://…) or upload a file below">
            <button type="button" class="btn btn-primary btn-sm" data-tp-action="submit-review" data-id="${Number(t.id)}">Submit for review</button>
          </div>
          ${(t.links?.length || t.attachments?.length) ? `<label>Use existing evidence
            <select class="form-input" id="tpExistingEvidence">
              <option value="">Choose a file or link for this submission</option>
              ${(t.links || []).map((link, i) => `<option data-kind="links" value="${i}">${esc(linkName(link) || link.url || link)}</option>`).join('')}
              ${(t.attachments || []).map((file, i) => `<option data-kind="attachments" value="${i}">${esc(file.name || file.url || file)}</option>`).join('')}
            </select></label>` : ''}
          <div class="tp-evidence-row">
            <label class="tp-file-label" for="tpEvidenceFile">📎 Choose photo / PDF / drawing</label>
            <input class="tp-file-hidden" type="file" id="tpEvidenceFile" accept=".png,.jpg,.jpeg,.webp,.pdf,.dwg,.dxf" aria-label="Upload review evidence file">
            <span class="muted tp-file-name" id="tpEvidenceFileName">No file selected</span>
            <button type="button" class="btn btn-secondary btn-sm" data-tp-action="upload-evidence" data-id="${Number(t.id)}">Upload file</button>
          </div>
        </div>
      ${needsReview ? '</div>' : '</details>'}` : ''}
      ${t.review_waiting_for_registration ? '<p class="notice" role="status">Submitted. Waiting for someone to review the change request in Inbox.</p>' : ''}
      ${canDecideReview ? submissionEvidence(lastSubmission) : ''}
      ${canDecideReview ? `<div class="tp-section"><div class="tp-section-title">Review decision (${esc(tpStageWords(t.review_stage || 'internal_pending'))})</div>
        <div class="row-actions">
          <button type="button" class="btn btn-primary btn-sm" data-tp-action="review-approve" data-id="${Number(t.id)}">Approve review</button>
          <button type="button" class="btn btn-secondary btn-sm" data-tp-action="review-changes" data-id="${Number(t.id)}">Request changes</button>
        </div>
      </div>` : ''}
      <div class="tp-section">
        <div class="tp-section-title">Task discussion (${comments.length})</div>
        ${commentRows ? `<div class="tp-comment-list">${commentRows}</div>` : '<p class="muted tp-empty-note">No comments yet. Type @ to pick a teammate.</p>'}
        <div class="tp-comment-composer">
          <textarea class="form-input" id="tpCommentInput" rows="2" placeholder="Write a comment. Type @ to tell a teammate."></textarea>
          <div class="tp-comment-foot">
            <span class="muted">A comment can’t be changed or removed</span>
            <button type="button" class="btn btn-primary btn-sm" data-tp-action="post-comment" data-id="${Number(t.id)}">Post</button>
          </div>
        </div>
      </div>
      ${(t.audit_history || []).length ? `<details class="tp-sys-details">
        <summary>What happened <span class="muted">${t.audit_history.length}</span></summary>
        <ul class="mw-history">${t.audit_history.map(h => `<li><strong>${esc(h.actor)}</strong>: ${esc(h.description)} <small class="muted">${esc(time(h.created_at))}</small></li>`).join('')}</ul>
      </details>` : ''}
      <details class="tp-sys-details">
        <summary>System information <span class="muted">${esc(t.task_code)} · R${Number(t.revision_no || 1)} · Created ${esc(createdFmt)}</span></summary>
        <div class="tp-prop-grid tp-sys-grid">
          <div class="tp-prop-row"><span class="tp-prop-k">Task ID</span><strong class="tp-prop-v">${esc(t.task_code)}</strong></div>
          <div class="tp-prop-row"><span class="tp-prop-k">Created by</span><strong class="tp-prop-v">${esc(t.created_by || '—')}</strong></div>
          <div class="tp-prop-row"><span class="tp-prop-k">Revision</span><strong class="tp-prop-v">R${Number(t.revision_no || 1)}</strong></div>
          <div class="tp-prop-row"><span class="tp-prop-k">Created</span><strong class="tp-prop-v">${esc(createdFmt)}</strong></div>
          <div class="tp-prop-row"><span class="tp-prop-k">Completed</span><strong class="tp-prop-v">${esc(completedFmt)}</strong></div>
        </div>
      </details>
    </div>`;
    const drawerTitle = `${t.task_code} · ${t.title}`;
    const drawerSub = `${t.is_personal ? 'Personal task' : t.project} · ${t.task_type_label} · ${t.priority}`;
    if (typeof openSenseDrawer === 'function') {
      openSenseDrawer(drawerTitle, drawerSub, drawerHtml, '', 'task-detail');
    } else {
      $('senseDrawerTitle').textContent = drawerTitle;
      $('senseDrawerSub').textContent = drawerSub;
      body.innerHTML = drawerHtml;
      foot.hidden = true;
      $('senseDrawerScrim').hidden = false;
      $('senseDrawer').hidden = false;
      $('senseDrawerScrim').classList.add('open');
      $('senseDrawer').classList.add('open');
    }
  } catch (err) {
    notify(err.message || 'Could not load task details.', true);
  }
}

function tpReconcileChecklist(taskId, checklist = null, directSaved = false) {
  const id = Number(taskId);
  if (directSaved) {
    const confirmedCopy = checklist.map(item => item && typeof item === 'object' ? {...item} : item);
    tpConfirmedChecklist.set(id, confirmedCopy);
    tpChecklistRevision.set(id, (tpChecklistRevision.get(id) || 0) + 1);
  }
  if (!tpState.detailTask || Number(tpState.detailTask.id) !== id) return false;
  if (directSaved) tpState.detailTask.checklist = tpConfirmedChecklist.get(id);
  const confirmed = Array.isArray(tpState.detailTask.checklist) ? tpState.detailTask.checklist : [];
  confirmed.forEach((item, idx) => {
    const input = document.querySelector(`[data-tp-check-idx="${idx}"][data-task-id="${Number(taskId)}"]`);
    if (!input) return;
    const done = Boolean(item && typeof item === 'object' && item.done);
    input.checked = done;
    input.closest('.tp-check-item')?.classList.toggle('done', done);
  });
  const summary = document.querySelector(`[data-tp-check-summary="${Number(taskId)}"]`);
  if (summary) {
    const done = confirmed.filter(item => item && typeof item === 'object' && item.done).length;
    summary.textContent = `Checklist (${done}/${confirmed.length})`;
  }
  return true;
}

function tpSetChecklistSaveLock(taskId, activeCheckbox, restoreFocus = false) {
  const inputs = [...document.querySelectorAll(`[data-tp-check-idx][data-task-id="${Number(taskId)}"]`)];
  inputs.forEach(input => { input.disabled = input !== activeCheckbox; });
  if (restoreFocus && activeCheckbox?.isConnected) activeCheckbox.focus({preventScroll: true});
}

async function tpRefreshOpenTaskTimeTotal(taskId) {
  const id = Number(taskId);
  const detail = tpState.detailTask;
  const session = state.session;
  const sequence = (tpState.timeRefreshSequence.get(id) || 0) + 1;
  tpState.timeRefreshSequence.set(id, sequence);
  let savedTask;
  try {
    savedTask = await api(`/api/tasks/${id}`);
  } catch (err) {
    if (tpState.timeRefreshSequence.get(id) === sequence) throw err;
    return;
  }
  if (tpState.timeRefreshSequence.get(id) !== sequence) return;
  const drawer = $('senseDrawer');
  if (state.session !== session || tpState.detailTask !== detail || Number(detail?.id) !== id
      || !drawer || drawer.hidden || !drawer.classList.contains('open') || SENSE_DRAWER.kind !== 'task-detail') return;
  detail.time_spent_minutes = savedTask.time_spent_minutes;
  const value = drawer.querySelector('[data-tp-time-total]');
  if (value) {
    value.textContent = `${tpHoursText(detail.time_spent_minutes)}${detail.estimated_minutes ? ' of ' + tpHoursText(detail.estimated_minutes) + ' estimated' : ''}`;
  }
}

document.addEventListener('input', e => {
  const el = e.target;
  if (!tpState.draft || !el.closest || !el.closest('.tp-panel')) return;
  if (el.dataset.tpSub) {
    tpState.draft.subtasks[Number(el.dataset.tpSub)][el.dataset.k] = el.value;
  } else if (el.dataset.tpField) {
    const k = el.dataset.tpField;
    tpState.draft[k] = el.type === 'checkbox' ? el.checked : el.value;
  } else if (el.dataset.tpTf) {
    tpState.draft.type_fields[el.dataset.tpTf] = el.value;
  } else if (String(el.name || '').startsWith('custom.')) {
    tpState.draft.custom[el.name.slice('custom.'.length)] = el.value;
  }
});

document.addEventListener('change', e => {
  if (e.target.id === 'tpRemWhen' && $('tpRemDay')) $('tpRemDay').hidden = e.target.value !== 'day';
});

document.addEventListener('change', async e => {
  const el = e.target;
  if (!tpState.draft || !el.closest || !el.closest('.tp-panel')) return;
  const d = tpState.draft;
  if (el.dataset.tpTf === 'page' && d.task_type === 'drawing_pin') {
    delete d.type_fields.x;
    delete d.type_fields.y;
    d.type_fields.page = el.value;
    tpSyncMount();
    return;
  }
  if (el.dataset.tpTf === 'revision_id') {
    const revision = tpState.options.project_context.revisions.find(r => String(r.id) === el.value);
    const source=d.type_fields.original_pin;
    d.type_fields = revision ? {revision_id: el.value, document_id: String(revision.document_id), page: '1'} : {};
    if(source)d.type_fields.original_pin=source;
    tpSyncMount();
    return;
  }
  if (el.dataset.tpAction === 'add-collab') {
    if (el.value && !d.collaborators.includes(el.value)) {
      d.collaborators.push(el.value);
      tpSyncMount();
    }
    return;
  }
  if (el.dataset.tpSub) { d.subtasks[Number(el.dataset.tpSub)][el.dataset.k] = el.value; return; }
  if (el.dataset.tpDep) {
    const dep = d.dependencies[Number(el.dataset.tpDep)];
    const clash = tpDependencyClash(d, el.value, dep.title, tpState.options?.project_context?.tasks?.find(t => Number(t.id) === dep.predecessor_id)?.due_date);
    if (clash) { el.value = dep.kind; notify(clash, true); return; }
    dep.kind = el.value;
    return;
  }
  if (!el.dataset.tpField) return;
  const k = el.dataset.tpField;
  d[k] = el.type === 'checkbox' ? el.checked : el.value;
  if (k === 'flow') {
    if (d.flow) d.status = "open";
    tpSyncMount();
  } else if (k === 'project_id') {
    if (d.task_type === 'drawing_pin') d.type_fields = {};
    delete d.type_fields.warranty_id;
    delete d.type_fields.release_key;
    d.stage_id = '';
    d.suggested_due_date = '';
    d.client_reviewer = '';
    d.dependencies = [];
    if (d.project_id) {
      try { await tpLoadOptions(d.project_id); } catch (_) {}
    }
    tpSyncMount();
  } else if (k === 'stage_id') {
    const ms = (tpState.options?.project_context?.milestones || []).find(m => String(m.id) === String(d.stage_id));
    d.suggested_due_date = ms?.suggested_due_date || '';
    if (d.suggested_due_date && !d.due_date) d.due_date = d.suggested_due_date;
    tpSyncMount();
  } else if (k === 'task_type' || k === 'review_requirement' || k === 'recurring' || k === 'visibility' || k === 'status' || k === 'priority') {
    if (k === 'task_type') d.type_fields = {};
    tpSyncMount();
  }
});

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-tp-action]');
  if (!b) return;
  const act = b.dataset.tpAction;
  if (act === 'submit-review') {
    if (b.disabled) return;
    b.disabled = true;
    const taskId = Number(b.dataset.id);
    const body = {note: 'Submitted for review', ...tpReviewEvidence()};
    try {
      const res = await api(`/api/tasks/${taskId}/submit-review`, {method: 'POST', body: JSON.stringify(body)});
      tpState.uploadedEvidence = null;
      notify(`Sent for review. Track it in Inbox under Change requests (#${res.ticket_id}).`);
      if (SENSE_DRAWER.open && SENSE_DRAWER.kind === 'task-detail' &&
          tpState.activeTaskId === taskId && b.isConnected) await openTaskDetailDrawer(taskId);
      await refresh();
    } catch (err) { notify(err.message, true); }
    finally { if (b.isConnected) b.disabled = false; }
    return;
  }
  if (act === 'review-approve' || act === 'review-changes') {
    if (b.disabled) return;
    const taskId = Number(b.dataset.id);
    const actions = [...b.parentElement.querySelectorAll('[data-tp-action]')];
    actions.forEach(button => { button.disabled = true; });
    try {
      const decision = act === 'review-approve' ? 'approve' : 'request_changes';
      const body = {decision};
      if (decision === 'request_changes') {
        const note = await requestDialog('What needs fixing? (optional)', {initial: '', action: 'Request changes', maxLength: 300});
        if (note === null) return;
        body.note = note.trim();
      }
      const res = await api(`/api/tasks/${taskId}/review-decision`, {method: 'POST', body: JSON.stringify(body)});
      notify(res.applied ? (decision === 'request_changes' ? 'Changes requested. The task was returned.' : 'Review approved. The task is updated.') : `Decision sent for approval. Track it in Inbox under Change requests (#${res.ticket_id}).`);
      if (res.applied && SENSE_DRAWER.open && SENSE_DRAWER.kind === 'task-detail' &&
          tpState.activeTaskId === taskId && b.isConnected) await openTaskDetailDrawer(taskId);
      await refresh();
    } catch (err) { notify(err.message, true); }
    finally { actions.forEach(button => { button.disabled = false; }); }
    return;
  }
  const d = tpState.draft;
  if (!d) return;
  if (act === 'mode') {
    const nextMode = b.dataset.mode;
    if (nextMode === d.mode) return;
    d.mode = nextMode;
    if (nextMode === 'personal') {
      d.task_type = 'personal';
      d.project_id = '';
      d.stage_id = '';
      d.visibility = 'private';
      d.review_requirement = d.review_requirement === 'client' || d.review_requirement === 'internal_and_client' ? 'none' : d.review_requirement;
      if (!d.assignee) d.assignee = state.user?.display_name || state.user?.username || '';
      if (!d.tags.some(t => t.toLowerCase() === 'personal')) d.tags.unshift('personal');
    } else {
      d.task_type = 'general';
      d.visibility = 'project';
      d.project_id = String(tpOnlyProject());
      d.tags = d.tags.filter(t => t.toLowerCase() !== 'personal');
      if (d.project_id) {
        try { await tpLoadOptions(d.project_id); } catch (_) {}
      }
    }
    tpSyncMount();
  } else if (act === 'again') {
    tpState.again = !tpState.again;
    b.setAttribute('aria-checked', String(tpState.again));   // in place, so the switch slides
  } else if (act === 'use-suggested-due') {
    if (d.suggested_due_date) { d.due_date = d.suggested_due_date; tpSyncMount(); }
  } else if (act === 'add-subtask') {
    const v = ($('tpSubtaskInput')?.value || '').trim();
    if (v.length >= 2) { d.subtasks.push({title: v}); tpSyncMount(); }
    else if (v) notify('Use at least 2 characters for a subtask.', true);
  } else if (act === 'rm-subtask') {
    d.subtasks.splice(Number(b.dataset.i), 1); tpSyncMount();
  } else if (act === 'add-check') {
    const v = ($('tpCheckInput')?.value || '').trim();
    if (v) { d.checklist.push({text: v, done: false}); tpSyncMount(); }
  } else if (act === 'rm-check') {
    d.checklist.splice(Number(b.dataset.i), 1); tpSyncMount();
  } else if (act === 'rm-collab') {
    d.collaborators.splice(Number(b.dataset.i), 1); tpSyncMount();
  } else if (act === 'add-link') {
    const url = ($('tpLinkUrl')?.value || '').trim();
    const label = ($('tpLinkLabel')?.value || '').trim() || url;
    if (!/^https?:\/\//i.test(url)) { notify('Enter a link starting with http:// or https://', true); return; }
    d.links.push({label, url}); tpSyncMount();
  } else if (act === 'rm-link') {
    d.links.splice(Number(b.dataset.i), 1); tpSyncMount();
  } else if (act === 'add-doc') {
    const sel = $('tpDocSelect');
    if (sel && sel.value) {
      const opt = sel.selectedOptions[0];
      d.attachments.push({document_id: Number(sel.value), name: opt?.dataset.name || opt?.textContent || 'File'});
      tpSyncMount();
    }
  } else if (act === 'rm-attach') {
    d.attachments.splice(Number(b.dataset.i), 1); tpSyncMount();
  } else if (act === 'add-tag') {
    const v = ($('tpTagInput')?.value || '').trim().replace(/^#/, '');
    if (v && !d.tags.some(t => t.toLowerCase() === v.toLowerCase())) { d.tags.push(v); tpSyncMount(); }
  } else if (act === 'rm-tag') {
    d.tags.splice(Number(b.dataset.i), 1); tpSyncMount();
  } else if (act === 'add-dep') {
    const sel = $('tpDepTask');
    const kind = $('tpDepKind')?.value || 'hard';
    if (!sel || !sel.value) return;
    const opt = sel.selectedOptions[0];
    const predId = Number(sel.value);
    const predDue = opt?.dataset.due || '';
    const clash = tpDependencyClash(d, kind, opt?.dataset.title, predDue);
    if (clash) { notify(clash, true); return; }
    if (!d.dependencies.some(x => x.predecessor_id === predId)) {
      d.dependencies.push({predecessor_id: predId, title: opt?.dataset.title || '', kind});
      tpSyncMount();
    }
  } else if (act === 'rm-dep') {
    d.dependencies.splice(Number(b.dataset.i), 1); tpSyncMount();
  } else if (act === 'add-rem') {
    try { d.reminders.push(...tpTypedReminder(d, true)); } catch (error) { notify(error.message, true); return; }
    tpSyncMount();
  } else if (act === 'rm-rem') {
    d.reminders.splice(Number(b.dataset.i), 1); tpSyncMount();
  }
  // After adding or removing a line, the box for the next one is ready.
  const next = {subtask: 'tpSubtaskInput', check: 'tpCheckInput', link: 'tpLinkUrl', tag: 'tpTagInput', dep: 'tpDepTask', rem: 'tpRemWhen'}[act.replace(/^(add|rm)-/, '')];
  if (next && /^(add|rm)-/.test(act)) $(next)?.focus();
});

// Enter in an "add" box adds the line; it never saves the task. A pasted list becomes one line each.
document.addEventListener('keydown', e => {
  if (e.key !== 'Enter' || e.ctrlKey || e.metaKey || e.isComposing) return;
  const box = e.target.closest?.('.tp-panel input');
  const add = box?.closest('.tp-inline-add')?.querySelector('[data-tp-action]');
  if (add) { e.preventDefault(); add.click(); return; }
  if (box?.dataset.tpSub) { e.preventDefault(); $('tpSubtaskInput')?.focus(); }
});
document.addEventListener('paste', e => {
  const list = {tpSubtaskInput: 'subtasks', tpCheckInput: 'checklist'}[e.target.id];
  const lines = list ? String(e.clipboardData?.getData('text') || '').split(/\r?\n/).map(x => x.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, '').trim()).filter(x => x.length > 1) : [];
  if (lines.length < 2) return;
  e.preventDefault();
  const id = e.target.id;
  tpState.draft[list].push(...lines.slice(0, 30).map(text => list === 'subtasks' ? {title: text.slice(0, 400)} : {text, done: false}));
  tpSyncMount();
  $(id)?.focus();
});

/* ---------------- Reusable Task Views (List · Kanban · Card) ---------------- */
const TP_VIEW_KEY = 'studioos-task-view';
const TP_PP_VIEW_KEY = 'studioos-pp-task-view';
const TP_KANBAN_COLUMNS = [
  {key: 'open', label: 'Not started'},
  {key: 'in_progress', label: 'In progress'},
  {key: 'in_review', label: 'In review'},
  {key: 'blocked', label: 'Blocked'},
  {key: 'done', label: 'Done'},
];

const tpViewPrefs = {
  globalView: (typeof localStorage !== 'undefined' && localStorage.getItem(TP_VIEW_KEY)) || 'list',
  folded: new Set(), // stages folded away on a narrow board
  globalScope: 'all', // 'all' | 'project' | 'personal'
  projectView: (typeof localStorage !== 'undefined' && localStorage.getItem(TP_PP_VIEW_KEY)) || 'list',
  filters: {
    global: {q: '', projectId: 'all', assignee: 'all', status: 'all', priority: 'all', taskType: 'all', mine: false, overdue: false, waitingReview: false, sort: 'due'},
    project: {q: '', projectId: 'all', assignee: 'all', status: 'all', priority: 'all', taskType: 'all', mine: false, overdue: false, waitingReview: false, sort: 'due'},
  },
};

const TP_VIEW_ICONS = {
  list: '<svg class="tp-view-icon" viewBox="0 0 16 16" aria-hidden="true"><line x1="5" y1="4" x2="14" y2="4"/><line x1="5" y1="8" x2="14" y2="8"/><line x1="5" y1="12" x2="14" y2="12"/><circle cx="2.5" cy="4" r="0.8"/><circle cx="2.5" cy="8" r="0.8"/><circle cx="2.5" cy="12" r="0.8"/></svg>',
  kanban: '<svg class="tp-view-icon" viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="2" width="3.5" height="12" rx="1"/><rect x="6.25" y="2" width="3.5" height="8.5" rx="1"/><rect x="11" y="2" width="3.5" height="10.5" rx="1"/></svg>',
  card: '<svg class="tp-view-icon" viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="2" width="5.5" height="5" rx="1"/><rect x="9" y="2" width="5.5" height="5" rx="1"/><rect x="1.5" y="9" width="5.5" height="5" rx="1"/><rect x="9" y="9" width="5.5" height="5" rx="1"/></svg>',
  timeline: '<svg class="tp-view-icon" viewBox="0 0 16 16" aria-hidden="true"><line x1="2" y1="4" x2="9" y2="4"/><line x1="5" y1="8" x2="14" y2="8"/><line x1="3" y1="12" x2="11" y2="12"/></svg>',
};

// These are real statuses for filtering and display, not available status transitions.
const TP_NON_COMPLETION = [{key: 'closed', label: 'Closed'}, {key: 'cancelled', label: 'Cancelled'}];
const TP_STATUS_FILTERS = [...TP_KANBAN_COLUMNS, ...TP_NON_COMPLETION];
const TP_PRIO_RANK = {critical: 0, high: 1, medium: 2, low: 3};
function tpFilterPriority(raw) {
  const value = String(raw || 'Medium').toLowerCase();
  return value === 'urgent' ? 'critical' : value; // old name for Critical, still present in saved records
}
function tpFilterStatus(raw) {
  const value = String(raw || '').toLowerCase();
  return TP_NON_COMPLETION.some(s => s.key === value) ? value : tpNormStatus(value);
}

function tpIsFinished(t) {
  return ['done', 'closed', 'cancelled'].includes(tpFilterStatus(t.status));
}

function tpApplyInlineFilters(list, f, context) {
  const me = new Set([state.user?.display_name, state.user?.username].filter(Boolean).map(s => String(s).toLowerCase()));
  let out = list.slice();
  if (f.q && f.q.trim()) {
    const q = f.q.trim().toLowerCase();
    out = out.filter(t => {
      const hay = [t.title, t.room, t.trade, t.project, t.assignee, t.description, t.task_type_label, ...(t.tags || []), ...(t.collaborators || [])]
        .filter(Boolean).join(' ').toLowerCase();
      return hay.includes(q);
    });
  }
  if (f.projectId && f.projectId !== 'all') {
    if (f.projectId === 'personal') {
      out = out.filter(t => t.is_personal || t.project_id === null);
    } else {
      out = out.filter(t => String(t.project_id) === String(f.projectId));
    }
  }
  if (f.assignee && f.assignee !== 'all') {
    if (f.assignee === 'unassigned') {
      out = out.filter(t => !String(t.assignee || '').trim());
    } else {
      const target = String(f.assignee).trim().toLowerCase();
      out = out.filter(t => String(t.assignee || '').trim().toLowerCase() === target);
    }
  }
  if (f.status && f.status !== 'all') {
    out = out.filter(t => tpFilterStatus(t.status) === f.status);
  }
  if (f.priority && f.priority !== 'all') {
    out = out.filter(t => tpFilterPriority(t.priority) === tpFilterPriority(f.priority));
  }
  if (f.taskType && f.taskType !== 'all') {
    out = out.filter(t => String(t.task_type || 'general').toLowerCase() === f.taskType.toLowerCase());
  }
  if (f.mine && me.size) {
    out = out.filter(t => {
      const a = String(t.assignee || '').toLowerCase();
      const collabs = (t.collaborators || []).map(c => String(c || '').toLowerCase());
      return me.has(a) || collabs.some(c => me.has(c));
    });
  }
  if (f.overdue) {
    out = out.filter(t => Boolean(t.is_overdue || t.overdue));
  }
  if (f.waitingReview) {
    out = out.filter(t => tpNormStatus(t.status) === 'in_review');
  }
  if (f.sort === 'start') {
    out.sort((a, b) => (a.start_date || '9999-99-99').localeCompare(b.start_date || '9999-99-99'));
  } else if (f.sort === 'priority') {
    out.sort((a, b) => (TP_PRIO_RANK[tpFilterPriority(a.priority)] ?? 2) - (TP_PRIO_RANK[tpFilterPriority(b.priority)] ?? 2));
  } else if (f.sort === 'newest') {
    out.sort((a, b) => Number(b.id || 0) - Number(a.id || 0));
  } else {
    out.sort((a, b) => (a.due_date || a.due || '9999-99-99').localeCompare(b.due_date || b.due || '9999-99-99'));
  }
  // finished work sinks below open work, keeping the chosen order inside each group
  out.sort((x, y) => Number(tpNormStatus(x.status) === 'done') - Number(tpNormStatus(y.status) === 'done'));
  return out;
}

function tpHasActiveFilters(f) {
  return Boolean((f.q && f.q.trim()) || (f.projectId && f.projectId !== 'all') || (f.assignee && f.assignee !== 'all') || f.status !== 'all' || f.priority !== 'all' || f.taskType !== 'all' || f.mine || f.overdue || f.waitingReview);
}

function tpNormStatus(status) {
  const s = String(status || 'open').toLowerCase();
  if (s === 'closed' || s === 'cancelled') return 'done';
  if (TP_KANBAN_COLUMNS.some(c => c.key === s)) return s;
  return 'open';
}

function tpStatusToneClass(status) {
  const s = tpNormStatus(status);
  return 'tp-tone-' + s;
}

function tpPriorityToneClass(prio) {
  const p = String(prio || '').toLowerCase();
  if (p === 'critical' || p === 'urgent') return 'tp-tone-critical';   // 'Urgent' is the old word for Critical, as My Work ranks it
  if (p === 'high') return 'tp-tone-high';
  if (p === 'medium') return 'tp-tone-medium';
  if (p === 'low') return 'tp-tone-low';
  return '';
}

function tpTypeToneClass(ttype) {
  const k = String(ttype || '').toLowerCase();
  if (k === 'personal') return 'tp-tone-teal';
  if (k === 'design' || k === 'visualization_3d') return 'tp-tone-terracotta';
  if (k === 'working_drawing' || k === 'client_coordination') return 'tp-tone-blue';
  if (k === 'site_execution' || k === 'site_inspection') return 'tp-tone-olive';
  if (k === 'procurement') return 'tp-tone-amber';
  if (k === 'site_snag') return 'tp-tone-critical';
  if (k === 'administrative') return 'tp-tone-open';
  return '';
}

function tpReviewToneClass(req) {
  const r = String(req || 'none').toLowerCase();
  if (r === 'internal') return 'tp-tone-blue';
  if (r === 'client') return 'tp-tone-amber';
  if (r === 'internal_and_client') return 'tp-tone-terracotta';
  return '';
}

function tpVisibilityToneClass(vis) {
  const v = String(vis || '').toLowerCase();
  if (v === 'private') return 'tp-tone-teal';
  if (v === 'team') return 'tp-tone-green';
  if (v === 'project') return 'tp-tone-blue';
  return '';
}

function tpStatusWord(status) {
  const s = String(status || 'open').toLowerCase();
  if (s === 'cancelled') return 'Cancelled';
  if (s === 'closed') return 'Closed';
  return (TP_KANBAN_COLUMNS.find(c => c.key === tpNormStatus(s)) || TP_KANBAN_COLUMNS[0]).label;   // the same words as the status menu
}

/* A status somebody asked for that nobody has approved yet: said beside the present one, so a task sent as Done does not look untouched. */
function tpWaitingTag(t) {
  return t.waiting_status ? `<span class="tp-tag-mini tp-tag-mini-type">${esc(t.waiting_status === 'in_review' ? 'Sent for review' : tpStatusWord(t.waiting_status))}, waiting for approval</span>` : '';
}

function tpStatusPillHtml(status) {
  const norm = tpNormStatus(status);
  return `<span class="tp-status-pill ${tpStatusToneClass(norm)}"><span class="tp-status-dot" aria-hidden="true"></span>${esc(tpStatusWord(status))}</span>`;
}

/* One look for priority and due date in every task view. The colours are --stage-*, --prio-* and --due-* in tokens.css:
   cool colours say where the work is, warm colours say how pressing it is. Words or bars always say the same thing. */
function tpPriorityBars(raw) {
  const level = {critical: 3, high: 3, medium: 2, low: 1}[tpFilterPriority(raw)] || 2;
  return `<svg class="tk-bars" viewBox="0 0 12 12" aria-hidden="true">${[1, 2, 3].map(n =>
    `<rect${n <= level ? '' : ' class="off"'} x="${(n - 1) * 4 + 0.5}" y="${12 - n * 4}" width="3" height="${n * 4}" rx="1"/>`).join('')}</svg>`;
}
function tpPriorityChip(raw) {
  const key = tpFilterPriority(raw);
  const word = key.charAt(0).toUpperCase() + key.slice(1);
  return `<span class="tk tk-prio ${tpPriorityToneClass(key)}" title="Priority: ${esc(word)}">${tpPriorityBars(key)}${esc(word)}</span>`;
}

const TP_DUE_SOON_DAYS = 7;   // the same week Home counts as "due soon"
function tpDueInfo(t) {
  const due = t.due_date || t.due || '';
  const day = due ? dayText(due) : '';
  if (!due) return {tone: 'none', text: 'No due date', day};
  if (tpNormStatus(t.status) === 'done') return {tone: 'none', text: day, day};
  const n = Math.round((Date.parse(due) - Date.parse(localTodayIso())) / 86400000);
  if (n < 0) return {tone: 'over', text: `${-n} day${n === -1 ? '' : 's'} late`, day};
  if (n === 0) return {tone: 'today', text: 'Due today', day};
  if (n === 1) return {tone: 'soon', text: 'Due tomorrow', day};
  return n <= TP_DUE_SOON_DAYS ? {tone: 'soon', text: `Due in ${n} days`, day} : {tone: 'later', text: day, day};
}
function tpDueChip(t) {
  const d = tpDueInfo(t);
  return `<span class="tk tk-due tk-due-${d.tone}" title="${esc(d.day ? 'Due ' + d.day : d.text)}"><svg class="tk-clock" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5"/><path d="M6 3.2V6l1.9 1.2"/></svg>${esc(d.text)}</span>`;
}

function tpPeople(t) {
  const names = [t.assignee, ...(t.collaborators || [])].map(n => String(n || '').trim()).filter(Boolean);
  if (!names.length) return '<span class="tp-av-none">Unassigned</span>';
  const letters = n => n.split(/\s+/).slice(0, 2).map(w => w[0].toUpperCase()).join('');
  return `<span class="tp-avs" role="img" aria-label="${esc(names.join(', '))}" title="${esc(names.join(', '))}">${names.slice(0, 3).map(n =>
    `<span class="tp-av" data-person="${esc(n)}">${esc(letters(n))}</span>`).join('')}${names.length > 3 ? `<span class="tp-av">+${names.length - 3}</span>` : ''}</span>`;
}

function tpTaskBadgesHtml(t) {
  const tags = (t.tags || []).slice(0, 4).map(tag =>
    `<span class="tp-tag-mini ${tag.toLowerCase() === 'personal' ? 'tp-tag-mini-personal' : 'tp-tag-mini-plain'}">#${esc(tag)}</span>`
  ).join('');
  const typeTag = t.task_type && t.task_type !== 'general' && t.task_type !== 'personal'
    ? `<span class="tp-tag-mini tp-tag-mini-type">${esc(t.task_type_label || t.task_type)}</span>` : '';
  const subTag = t.subtask_count
    ? `<span class="tp-tag-mini tp-tag-mini-plain">${Number(t.subtask_count)} subtask${t.subtask_count === 1 ? '' : 's'}</span>` : '';
  const step = t.workflow_step ? `<span class="tp-tag-mini tp-tag-mini-type">${esc(t.run?.label || t.workflow_step.replaceAll('_', ' '))}</span>` : '';
  const waiting = tpWaitingTag(t);
  return (waiting || step || typeTag || tags || subTag) ? `<div class="tp-badge-row">${waiting}${step}${typeTag}${tags}${subTag}</div>` : '';
}

function tpTaskCardHtml(t, {showProject, canAct, showMove}) {
  const curStatus = tpNormStatus(t.status);
  // a cancelled or closed task is not "Done": it shows its own word and is not offered the status menu, whose
  // choices would only reopen or mislabel it
  const finishedOtherwise = ['cancelled', 'closed'].includes(String(t.status || '').toLowerCase());
  const moveControl = canAct && !t.workflow_step && !finishedOtherwise
    ? `<select class="tp-move-select ${tpStatusToneClass(curStatus)}" data-tp-move-id="${Number(t.id)}" aria-label="Change status for ${esc(t.title)}">${TP_KANBAN_COLUMNS.map(c => `<option value="${c.key}"${c.key === curStatus ? ' selected' : ''}>${esc(c.label)}</option>`).join('')}</select>`
    : tpStatusPillHtml(t.status);
  const canDrag = showMove && canAct && !t.workflow_step && !finishedOtherwise;
  const canFinish = canAct && !t.workflow_step && curStatus !== 'done' && !showMove;
  return `<article class="tp-task-card tp-card-${curStatus}" tabindex="0" role="button" aria-label="Open task ${esc(t.title)}" data-record-type="task" data-record-id="${Number(t.id)}"${canDrag ? ' data-tp-drag="1"' : ''}>
    <div class="tp-task-card-head">${tpPriorityChip(t.priority)}${tpDueChip(t)}</div>
    <div class="tp-task-card-title">${esc(t.title)}</div>
    ${t.description ? `<p class="tp-task-card-desc">${esc(t.description)}</p>` : ''}
    ${showProject ? `<div class="tp-task-card-meta">${t.is_personal ? 'Personal' : esc(t.project || '—')}</div>` : ''}
    ${tpTaskBadgesHtml(t)}
    <div class="tp-task-card-foot">
      ${moveControl}
      ${canFinish ? `<button type="button" class="btn btn-secondary btn-sm" data-action="complete" data-id="${Number(t.id)}">Mark complete</button>` : ''}
      ${tpPeople(t)}
    </div>
  </article>`;
}

function tpRenderTaskViewBar({context, view, scope, projectId, counts, totalInScope, shownCount, filter}) {
  const canCreateProject = roleIn('TASK_CREATE_ROLES');
  const f = filter || tpViewPrefs.filters[context] || {q: '', assignee: 'all', status: 'all', priority: 'all', taskType: 'all', mine: false, sort: 'due'};
  const assigneeNames = [...new Set([
    ...(state.tasks || []).map(t => String(t.assignee || '').trim()),
    ...(state.team || []).map(u => String(u.display_name || u.username || '').trim()),
    ...(f.assignee && !['all', 'unassigned'].includes(f.assignee) ? [String(f.assignee).trim()] : []),
  ].filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const typeChoices = [
    ['general', 'General'], ['design', 'Design'], ['working_drawing', 'Working drawing'],
    ['visualization_3d', '3D visualization'], ['site_execution', 'Site execution'], ['site_inspection', 'Site inspection'],
    ['procurement', 'Procurement'], ['client_coordination', 'Client coordination'], ['site_snag', 'Site snag'],
    ['administrative', 'Administrative'], ...(context === 'global' ? [['personal', 'Personal']] : []),
  ];

  const scopes = [['all', 'All', counts.all], ['project', 'Projects', counts.project], ['personal', 'Personal', counts.personal]];
  const scopeTabs = context !== 'global' ? '' : `<div class="sb-seg" role="tablist" aria-label="Task scope">` + scopes.map(([k, label, n]) =>
    `<button type="button" role="tab" aria-selected="${scope === k}" data-tp-scope="${k}">${label} <span class="sb-count">${Number(n)}</span></button>`).join('') + '</div>';
  const pick = (key, label, options, tone = '') => uiFilterField(label.replace('Filter by ', '').replace(/^./, c => c.toUpperCase()),
    `<select class="form-input ${tone}" aria-label="${label}" data-tp-flt="${key}" data-tp-ctx="${context}">${options}</select>`);
  const option = (value, label, now, cls = '') => `<option${cls ? ` class="${cls}"` : ''} value="${esc(value)}"${String(now ?? '').toLowerCase() === String(value).toLowerCase() ? ' selected' : ''}>${esc(label)}</option>`;
  const quick = [['mine', 'My tasks'], ['overdue', 'Overdue'], ['waitingReview', 'Waiting review']];
  const sorts = [['due', 'Due date'], ['start', 'Start date'], ['priority', 'Priority'], ['newest', 'Newest']];
  const menu = `<div class="sb-quick" role="group" aria-label="Quick filters">${quick.map(([k, label]) =>
      `<button type="button" class="sb-toggle" aria-pressed="${Boolean(f[k])}" data-tp-flt-preset="${k}" data-tp-ctx="${context}">${label}</button>`).join('')}</div>` +
    `<div class="sb-fields">` +
    (context === 'global' ? pick('projectId', 'Filter by project', option('all', 'All projects', f.projectId || 'all') + option('personal', 'Personal (no project)', f.projectId) +
      (state.projects || []).map(p => option(Number(p.id), p.name, f.projectId)).join('')) : '') +
    pick('assignee', 'Filter by assignee', option('all', 'All assignees', f.assignee || 'all') + option('unassigned', 'Unassigned', f.assignee) + assigneeNames.map(n => option(n, n, f.assignee)).join('')) +
    pick('status', 'Filter by status', option('all', 'All statuses', f.status) + TP_STATUS_FILTERS.map(c => option(c.key, `● ${c.label}`, f.status, `tp-opt-${c.key}`)).join(''), f.status !== 'all' ? tpStatusToneClass(f.status) : '') +
    pick('priority', 'Filter by priority', option('all', 'All priorities', f.priority) + [...taskPriorities()].reverse().map(p => option(p, `● ${p}`, f.priority, `tp-opt-${p.toLowerCase()}`)).join(''), f.priority !== 'all' ? tpPriorityToneClass(f.priority) : '') +
    pick('taskType', 'Filter by task type', option('all', 'All types', f.taskType) + typeChoices.map(([k, label]) => option(k, label, f.taskType)).join('')) +
    uiFilterField('Sort by', `<select class="form-input" aria-label="Sort tasks" data-tp-flt="sort" data-tp-ctx="${context}">${sorts.map(([k, label]) => option(k, label, f.sort || 'due')).join('')}</select>`) +
    '</div>';
  // What is on, as chips. A status or priority chip keeps the colour it has on the cards.
  const off = key => `data-tp-flt-off="${key}" data-tp-ctx="${context}"`;
  const chips = [
    ...quick.filter(([k]) => f[k]).map(([k, label]) => ({value: label, attrs: off(k)})),
    ...(f.projectId && f.projectId !== 'all' ? [{label: 'Project', value: f.projectId === 'personal' ? 'Personal' : (state.projects || []).find(p => String(p.id) === String(f.projectId))?.name || 'Project', attrs: off('projectId')}] : []),
    ...(f.assignee && f.assignee !== 'all' ? [{label: 'Assignee', value: f.assignee === 'unassigned' ? 'Unassigned' : f.assignee, attrs: off('assignee')}] : []),
    ...(f.status !== 'all' ? [{label: 'Status', value: TP_STATUS_FILTERS.find(c => c.key === f.status)?.label || f.status, attrs: off('status'), tone: tpStatusToneClass(f.status)}] : []),
    ...(f.priority !== 'all' ? [{label: 'Priority', value: f.priority, attrs: off('priority'), tone: tpPriorityToneClass(f.priority)}] : []),
    ...(f.taskType !== 'all' ? [{label: 'Type', value: typeChoices.find(([k]) => k === f.taskType)?.[1] || f.taskType, attrs: off('taskType')}] : []),
    ...(f.q && f.q.trim() ? [{label: 'Search', value: f.q.trim(), attrs: off('q')}] : []),
  ];
  const views = [['list', 'List'], ['kanban', 'Kanban'], ['card', 'Cards'], ['timeline', 'Timeline']];

  return `<div class="sbar sbar-in" role="region" aria-label="Task filters and views">
    ${scopeTabs}
    <label class="sb-search">${icon('search', 14)}<input type="search" placeholder="Search tasks, people, #tag" aria-label="Search tasks" value="${esc(f.q || '')}" data-tp-flt="q" data-tp-ctx="${context}"></label>
    ${uiFilterMenu(`tasks-${context}`, chips.filter(c => c.label !== 'Search').length, menu)}
    <div class="sb-end">
      <div class="sb-seg sb-views" role="group" aria-label="Task view mode">${views.map(([k, label]) =>
        `<button type="button" aria-pressed="${view === k}" title="${label}" data-tp-view="${k}" data-tp-ctx="${context}">${TP_VIEW_ICONS[k]}<span>${label}</span></button>`).join('')}</div>
      ${(context === 'project' && canCreateProject && projectId)
        ? `<button type="button" class="btn btn-secondary btn-sm" data-tp-load-stage-tpl="${Number(projectId)}">Load stage tasks</button><button type="button" class="btn btn-primary btn-sm" data-tp-new-for-project="${Number(projectId)}">+ New task</button>` : ''}
    </div>
  </div>${uiFilterChips(chips, `data-tp-flt-clear="${context}"`, `${Number(shownCount)} of ${Number(totalInScope)}`)}`;
}

function tpParseDayMs(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  const ms = Date.parse(iso + 'T00:00:00Z');
  return Number.isNaN(ms) ? null : ms;
}

function tpFmtDayIso(ms) {
  return dayText(new Date(ms).toISOString().slice(0, 10));   // "5 Dec 2026" on the timeline scale, never a machine date
}

function tpRenderTimeline(list, {showProject}) {
  const DAY = 86400000;
  const scheduled = [];
  const unscheduled = [];
  for (const t of list) {
    const sStr = t.start_date || '';
    const dStr = t.due_date || t.due || '';
    const sMs = tpParseDayMs(sStr);
    const dMs = tpParseDayMs(dStr);
    if (sMs === null && dMs === null) {
      unscheduled.push(t);
    } else {
      const startMs = sMs !== null ? sMs : dMs;
      const endMs = dMs !== null ? Math.max(dMs, startMs) : startMs;
      scheduled.push({task: t, startMs, endMs, sStr, dStr});
    }
  }
  scheduled.sort((a, b) => a.startMs - b.startMs || a.endMs - b.endMs);

  const todayIso = localTodayIso();
  const todayMs = tpParseDayMs(todayIso);

  let html = '<div class="tp-timeline-wrap">';
  if (!scheduled.length) {
    html += empty('◷', 'No scheduled tasks yet', 'Add a start date or due date to tasks to see them on the timeline.');
  } else {
    let minMs = Math.min(...scheduled.map(x => x.startMs), todayMs);
    let maxMs = Math.max(...scheduled.map(x => x.endMs), todayMs);
    // Add 1 day padding on each side and ensure at least a 7-day window.
    minMs -= DAY;
    maxMs += DAY;
    if (maxMs - minMs < 7 * DAY) maxMs = minMs + 7 * DAY;
    const span = maxMs - minMs;
    const xOf = ms => Math.max(0, Math.min(1000, Math.round(((ms - minMs) / span) * 1000)));
    const todayX = xOf(todayMs);

    const ticks = [0, 0.25, 0.5, 0.75, 1].map(f => tpFmtDayIso(minMs + Math.round(span * f)));

    const rows = scheduled.map(({task: t, startMs, endMs, sStr, dStr}) => {
      const x1 = xOf(startMs);
      const x2 = xOf(endMs + DAY);
      const width = Math.max(14, Math.min(1000 - x1, x2 - x1));
      const curStatus = tpNormStatus(t.status);
      const overdue = Boolean(t.is_overdue || t.overdue);
      const cancelled = String(t.status || '').toLowerCase() === 'cancelled';
      const barCls = cancelled ? 'tp-tl-bar tp-tl-bar-cancelled'
        : overdue ? 'tp-tl-bar tp-tl-bar-overdue'
        : `tp-tl-bar tp-tl-bar-${curStatus}`;
      const dateLabel = (sStr && dStr ? `${dayText(sStr)} to ${dayText(dStr)}` : (sStr ? `Starts ${dayText(sStr)}` : `Due ${dayText(dStr)}`))
        + (cancelled ? ' · Cancelled' : '');
      return `<tr tabindex="0" data-record-type="task" data-record-id="${Number(t.id)}">
        <td class="tp-tl-info-col">
          <div><button type="button" class="link-btn" data-action="open-task-detail" data-id="${Number(t.id)}"><strong>${overdue ? '⚠ ' : (curStatus === 'done' && !cancelled ? '✓ ' : '')}${esc(t.title)}</strong></button></div>
          <div class="muted">${showProject ? (t.is_personal ? 'Personal' : esc(t.project || '')) + ' · ' : ''}<span data-person="${esc(t.assignee || '')}">${esc(t.assignee || 'Unassigned')}</span> · ${esc(dateLabel)}</div>
          ${tpTaskBadgesHtml(t)}
        </td>
        <td class="tp-tl-track-col">
          <svg class="tp-tl-svg" viewBox="0 0 1000 28" preserveAspectRatio="none" role="img" aria-label="${esc(t.title)}: ${esc(dateLabel)}">
            <rect class="tp-tl-bg" x="0" y="2" width="1000" height="24" rx="4"></rect>
            <line class="tp-tl-grid" x1="250" y1="0" x2="250" y2="28"></line>
            <line class="tp-tl-grid" x1="500" y1="0" x2="500" y2="28"></line>
            <line class="tp-tl-grid" x1="750" y1="0" x2="750" y2="28"></line>
            <rect class="${barCls}" x="${x1}" y="6" width="${width}" height="16" rx="4" data-action="open-task-detail" data-id="${Number(t.id)}"><title>${esc(t.title)} (${esc(dateLabel)})</title></rect>
            <line class="tp-tl-today" x1="${todayX}" y1="0" x2="${todayX}" y2="28"><title>Today (${esc(dayText(todayIso))})</title></line>
          </svg>
        </td>
      </tr>`;
    }).join('');

    html += `<div class="tp-timeline-header">
      <span>Showing ${scheduled.length} scheduled task${scheduled.length === 1 ? '' : 's'} (${esc(ticks[0])} to ${esc(ticks[4])})</span>
      <div class="tp-timeline-legend">
        ${TP_KANBAN_COLUMNS.map(c => `<span><span class="tp-tl-swatch tp-tl-swatch-${c.key}"></span>${esc(c.label)}</span>`).join('')}
        <span><span class="tp-tl-swatch tp-tl-swatch-cancelled"></span>Cancelled</span>
        <span><span class="tp-tl-swatch tp-tl-swatch-overdue"></span>Overdue</span>
        <span><span class="tp-tl-swatch tp-tl-swatch-today"></span>Today</span>
      </div>
    </div>
    <table class="tp-timeline-table">
      <thead><tr>
        <th class="tp-tl-info-col">Task</th>
        <th class="tp-tl-track-col"><div class="tp-tl-ticks">${ticks.map(d => `<span>${esc(d)}</span>`).join('')}</div></th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
  }

  if (unscheduled.length) {
    html += `<div class="tp-tl-unscheduled">
      <div class="tp-tl-unscheduled-title">Unscheduled tasks (no start or due date) · ${unscheduled.length}</div>
      <div class="tp-list-items">
        ${unscheduled.map(t => `<div class="tp-list-row">
          <span><strong>${esc(t.title)}</strong> <span class="muted">${showProject ? (t.is_personal ? 'Personal' : esc(t.project || '')) + ' · ' : ''}<span data-person="${esc(t.assignee || '')}">${esc(t.assignee || 'Unassigned')}</span></span></span>
          <button type="button" class="btn btn-secondary btn-sm" data-action="open-task-detail" data-id="${Number(t.id)}">Details</button>
        </div>`).join('')}
      </div>
    </div>`;
  }
  html += '</div>';
  return html;
}

// On a narrow screen the stages are bands down the page, and this folds one away. On a wide screen it is hidden.
function tpLaneFoldHtml(col, folded) {
  return `<button type="button" class="tp-kanban-fold" data-tp-fold="${col.key}" aria-expanded="${!folded}" aria-label="Show ${esc(col.label)} tasks"><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M3 5l4 4 4-4"/></svg></button>`;
}

function tpFoldLane(key, folded) {
  if (folded) tpViewPrefs.folded.add(key); else tpViewPrefs.folded.delete(key);
  const col = document.querySelector(`#mainContent .tp-kanban-col[data-kanban-col="${key}"]`);
  col?.classList.toggle('tp-lane-folded', folded);
  col?.querySelector('.tp-kanban-fold')?.setAttribute('aria-expanded', String(!folded));
}

function tpRenderTaskViews(rawList, {context = 'global', projectId = null, canAct = false, canDelete = false, view: viewOverride = null, scope: scopeOverride = null} = {}) {
  const view = viewOverride || (context === 'project' ? tpViewPrefs.projectView : tpViewPrefs.globalView);
  const scope = scopeOverride || (context === 'global' ? tpViewPrefs.globalScope : 'all');
  const allRows = Array.isArray(rawList) ? rawList : [];
  const personalRows = allRows.filter(t => t.is_personal || t.project_id === null);
  const projectRows = allRows.filter(t => !t.is_personal && t.project_id !== null);
  const counts = {all: allRows.length, project: projectRows.length, personal: personalRows.length};

  const scoped = context === 'global'
    ? (scope === 'personal' ? personalRows : scope === 'project' ? projectRows : allRows)
    : allRows;
  const f = tpViewPrefs.filters[context] || {q: '', status: 'all', priority: 'all', taskType: 'all', mine: false, sort: 'due'};
  let list = tpApplyInlineFilters(scoped, f, context);
  // A task list opens on what is still to do. Finished work comes back on asking: the button under the list, a status
  // chosen in Filters, or a search. The board keeps all of it, because it shows every stage.
  const tidy = view !== 'kanban' && f.status === 'all' && !(f.q || '').trim();
  const foundDone = !tidy && view !== 'kanban' && f.status === 'all' ? list.filter(tpIsFinished).length : 0;      // a search looks in finished work too: say so
  const finishedCount = tidy ? list.filter(tpIsFinished).length : 0;
  if (finishedCount && !f.showDone) {
    list = list.filter(t => !tpIsFinished(t));
    for (const [key, rows] of [['all', allRows], ['project', projectRows], ['personal', personalRows]]) counts[key] = rows.filter(t => !tpIsFinished(t)).length;
  }
  const doneButton = finishedCount ? `<p class="actions"><button type="button" class="btn btn-secondary btn-sm" data-tp-done="${context}">${f.showDone ? 'Hide completed' : `Show completed (${finishedCount})`}</button></p>` : '';
  const totalInScope = tidy && !f.showDone ? scoped.filter(t => !tpIsFinished(t)).length : scoped.length;

  const bar = tpRenderTaskViewBar({context, view, scope, projectId, counts, totalInScope, shownCount: list.length, filter: f}) +
    (foundDone ? `<p class="muted">${foundDone === list.length ? 'All of them are' : `${foundDone} of them ${foundDone === 1 ? 'is' : 'are'}`} finished. A search looks in finished tasks too.</p>` : '') +
    (finishedCount && f.showDone ? doneButton : '');      // the way back is at the top, not under hundreds of rows
  if (!list.length) {
    if (finishedCount) return bar + empty('☑', 'Nothing pending', 'Every task here is finished.') + doneButton;
    const readOnly = state.user?.role === 'viewer';
    const emptyMsg = tpHasActiveFilters(f)
      ? empty('☑', 'No tasks match your filters', 'Try clearing one or more filters above.')
      : (context === 'global' && scope === 'personal'
        ? empty('☑', 'No personal tasks yet', readOnly ? 'Personal tasks are unavailable with read-only access.' : 'Create a personal non-project task with "+ New task".')
        : (context === 'project'
          ? empty('☑', 'No tasks yet', 'Tasks added to this project appear here.')
          : (state.ovFilterActive && state.ovTotalTasks > 0
            ? empty('☑', 'No tasks match your current filters', 'Clear or adjust your filters to see all tasks.')
            : state.scope?.project_id
              ? empty('☑', `No tasks in ${state.scope.name}`, 'You are looking at one project. Other projects may have tasks.') +
                '<p class="actions"><button type="button" class="btn btn-secondary btn-sm" data-ov="widen">Show every project</button></p>'
              : empty('☑', 'No tasks yet', readOnly ? 'Tasks from projects you can view will appear here.' : 'Create a project task or personal task manually, or by talking to AI.'))));
    return bar + emptyMsg;
  }

  if (view === 'kanban') {
    const statuses = new Set(list.map(t => tpFilterStatus(t.status)));
    const folded = tpViewPrefs.folded;
    const finished = key => TP_NON_COMPLETION.some(s => s.key === key);
    const cols = [...TP_KANBAN_COLUMNS, ...TP_NON_COMPLETION.filter(s => statuses.has(s.key))].map(col => {
      const items = list.filter(t => tpFilterStatus(t.status) === col.key);
      return `<section class="tp-kanban-col ${folded.has(col.key) ? 'tp-lane-folded ' : ''}${finished(col.key) ? '' : tpStatusToneClass(col.key)}" data-kanban-col="${col.key}"${finished(col.key) ? '' : ' data-tp-drop="1"'} aria-label="${esc(col.label)}">
        <div class="tp-kanban-head"><span class="tp-status-dot" aria-hidden="true"></span><span class="tp-kanban-name">${esc(col.label)}</span><span class="tp-kanban-count">${items.length}</span>${tpLaneFoldHtml(col, folded.has(col.key))}</div>
        ${items.map(t => tpTaskCardHtml(t, {showProject: context === 'global', canAct, showMove: true})).join('')}
        <div class="tp-kanban-empty"${items.length ? ' hidden' : ''}>No tasks</div>
      </section>`;
    }).join('');
    return bar + `<div class="tp-board-fit"><div class="tp-kanban">${cols}</div></div>`;
  }

  if (view === 'card') {
    const cards = list.map(t => tpTaskCardHtml(t, {showProject: context === 'global', canAct, showMove: false})).join('');
    return bar + `<div class="tp-card-grid">${cards}</div>` + doneButton;
  }

  if (view === 'timeline') {
    return bar + tpRenderTimeline(list, {showProject: context === 'global'}) + doneButton;
  }

  // Default: List view
  const showProject = context === 'global';
  const rows = list.map(t => {
    const start = t.start_date || '';
    const due = tpDueInfo(t);
    const collabNote = (t.collaborators || []).length ? ` <span class="muted">+${t.collaborators.length}</span>` : '';
    return `<tr tabindex="0" data-record-type="task" data-record-id="${Number(t.id)}">
      <td class="tp-col-task"><span class="tp-list-title">${esc(t.title)}</span>${tpTaskBadgesHtml(t)}</td>
      ${showProject ? `<td class="tp-col-project" data-label="Project / Scope">${t.is_personal ? pill('Personal', 'ok') : esc(t.project || '—')}${t.stage_name ? `<div class="muted">${esc(t.stage_name)}</div>` : ''}</td>` : ''}
      <td class="tp-col-compact" data-label="Assignee" data-person="${esc(t.assignee || '')}">${esc(t.assignee || 'Unassigned')}${collabNote}</td>
      <td class="tp-col-compact" data-label="Start date">${start ? esc(dayText(start)) : '—'}</td>
      <td class="tp-col-compact" data-label="Due date">${due.day ? tpDueChip(t) + (due.text === due.day ? '' : `<div class="muted">${esc(due.day)}</div>`) : '—'}</td>
      <td class="tp-col-compact" data-label="Priority">${tpPriorityChip(t.priority)}</td>
      <td class="tp-col-compact" data-label="Status">${canAct && !t.workflow_step && !['cancelled', 'closed'].includes(String(t.status || '').toLowerCase())
        ? `<select class="tp-move-select ${tpStatusToneClass(tpNormStatus(t.status))}" data-tp-move-id="${Number(t.id)}" aria-label="Status for ${esc(t.title)}">${TP_KANBAN_COLUMNS.map(c => `<option value="${c.key}"${c.key === tpNormStatus(t.status) ? ' selected' : ''}>${esc(c.label)}</option>`).join('')}</select>`
        : tpStatusPillHtml(t.status)}</td>
    </tr>`;
  }).join('');

  return bar + `<div class="table-wrap tp-list-wrap"><table class="data-table"><thead><tr>
    <th class="tp-col-task">Task</th>${showProject ? '<th class="tp-col-project">Project / Scope</th>' : ''}<th class="tp-col-compact">Assignee</th><th class="tp-col-compact">Start date</th><th class="tp-col-compact">Due date</th><th class="tp-col-compact">Priority</th><th class="tp-col-compact">Status</th>
  </tr></thead><tbody>${rows}</tbody></table></div>` + doneButton;
}

document.addEventListener('click', e => {
  const fold = e.target.closest && e.target.closest('[data-tp-fold]');
  if (fold) { tpFoldLane(fold.dataset.tpFold, fold.getAttribute('aria-expanded') === 'true'); return; }
  const vb = e.target.closest && e.target.closest('[data-tp-view]');
  if (vb) {
    const v = vb.dataset.tpView;
    const ctx = vb.dataset.tpCtx;
    if (ctx === 'project') {
      tpViewPrefs.projectView = v;
      try { localStorage.setItem(TP_PP_VIEW_KEY, v); } catch (_) {}
    } else {
      tpViewPrefs.globalView = v;
      try { localStorage.setItem(TP_VIEW_KEY, v); } catch (_) {}
    }
    if (typeof render === 'function') render();
    return;
  }
  const sb = e.target.closest && e.target.closest('[data-tp-scope]');
  if (sb) {
    tpViewPrefs.globalScope = sb.dataset.tpScope;
    if (typeof render === 'function') render();
    return;
  }
  const np = e.target.closest && e.target.closest('[data-tp-new-for-project]');
  if (np && typeof modal === 'function') {
    modal('task', {projectId: Number(np.dataset.tpNewForProject)});
    return;
  }
  const doneBtn = e.target.closest && e.target.closest('[data-tp-done]');
  if (doneBtn) {
    const filters = tpViewPrefs.filters[doneBtn.dataset.tpDone];
    filters.showDone = !filters.showDone;
    if (typeof render === 'function') render();
    return;
  }
  const presetBtn = e.target.closest && e.target.closest('[data-tp-flt-preset]');
  if (presetBtn) {
    const ctx = presetBtn.dataset.tpCtx;
    const key = presetBtn.dataset.tpFltPreset;
    tpViewPrefs.filters[ctx][key] = !tpViewPrefs.filters[ctx][key];
    if (typeof render === 'function') render();
    return;
  }
  const offBtn = e.target.closest && e.target.closest('[data-tp-flt-off]');
  if (offBtn) {
    const key = offBtn.dataset.tpFltOff;
    tpViewPrefs.filters[offBtn.dataset.tpCtx][key] = key === 'q' ? '' : ['mine', 'overdue', 'waitingReview'].includes(key) ? false : 'all';
    if (typeof render === 'function') render();
    return;
  }
  const clrBtn = e.target.closest && e.target.closest('[data-tp-flt-clear]');
  if (clrBtn) {
    const ctx = clrBtn.dataset.tpFltClear;
    tpViewPrefs.filters[ctx] = {q: '', projectId: 'all', assignee: 'all', status: 'all', priority: 'all', taskType: 'all', mine: false, overdue: false, waitingReview: false, sort: tpViewPrefs.filters[ctx].sort || 'due'};
    if (typeof render === 'function') render();
    return;
  }
  // Clicking anywhere on a task row or task card opens its details drawer (ignoring nested interactive controls).
  if (e.target.closest && e.target.closest('button, a, select, input, textarea, label, option')) return;
  const taskEl = e.target.closest && e.target.closest('[data-record-type="task"][data-record-id]');
  if (taskEl && typeof openTaskDetailDrawer === 'function') {
    openTaskDetailDrawer(Number(taskEl.dataset.recordId));
  }
});

document.addEventListener('input', e => {
  const inp = e.target.closest && e.target.closest('[data-tp-flt="q"]');
  if (!inp) return;
  const ctx = inp.dataset.tpCtx;
  const pos = inp.selectionStart;
  tpViewPrefs.filters[ctx].q = inp.value;
  if (typeof render === 'function') {
    render();
    const fresh = document.querySelector(`[data-tp-flt="q"][data-tp-ctx="${ctx}"]`);
    if (fresh) {
      fresh.focus();
      try { fresh.setSelectionRange(pos, pos); } catch (_) {}
    }
  }
});

document.addEventListener('change', e => {
  const flt = e.target.closest && e.target.closest('[data-tp-flt]');
  if (!flt || flt.dataset.tpFlt === 'q') return;
  const ctx = flt.dataset.tpCtx;
  tpViewPrefs.filters[ctx][flt.dataset.tpFlt] = flt.value;
  if (typeof render === 'function') render();
});

document.addEventListener('click', async e => {
  const stepBtn = e.target.closest && e.target.closest('[data-tp-transition]');
  if (!stepBtn) return;
  const id = Number(stepBtn.dataset.id);
  const nextStatus = stepBtn.dataset.tpTransition;
  const evidence = nextStatus === 'in_review' ? tpReviewEvidence() : {};
  if (nextStatus === 'blocked') {
    const why = await tpAskBlocked();
    if (why === null) return;
    evidence.note = why;
  }
  stepBtn.disabled = true;
  try {
    const res = await api(`/api/tasks/${id}/transition`, {
      method: 'POST',
      body: JSON.stringify({status: nextStatus, ...evidence}),
    });
    if (res.applied) {
      notify(`Task moved to ${tpStatusWord(nextStatus)}.`);
    } else {
      notify(res.repeat ? `This is already waiting for approval (change request #${res.ticket_id}).`
        : `Change request #${res.ticket_id} sent for approval. Track it in Inbox under Change requests.`);
    }
    await refresh();
    await openTaskDetailDrawer(id);
  } catch (err) {
    notify(err.message || 'Could not update task status.', true);
    if (nextStatus === 'in_review') {
      const evInp = $('tpRevEvidenceUrl');
      if (evInp) evInp.focus();
    }
  } finally {
    stepBtn.disabled = false;
  }
});


/* Keyboard accessibility: Enter / Space opens focused task row or card */
document.addEventListener('keydown', e => {
  if (e.key !== 'Enter' && e.key !== ' ') return;
  const target = e.target;
  if (!target || !target.matches || !target.matches('[data-record-type="task"][data-record-id]')) return;
  if (target.closest('button, a, select, input, textarea')) return;
  e.preventDefault();
  openTaskDetailDrawer(Number(target.dataset.recordId));
});

/* F1 (phone audit): Enter in the owner box picks a suggestion but must not submit the task form.
   The browser submits the form on Enter, so the keydown marks the press and the submit it causes
   is stopped. The suggestion still gets picked, and Save task still works. */
let tpOwnerEnterPending = false;
document.addEventListener('keydown', e => {
  if (e.key !== 'Enter' || !e.target || e.target.id !== 'tpAssignee') return;
  tpOwnerEnterPending = true;
  setTimeout(() => { tpOwnerEnterPending = false; }, 0);
}, true);
document.addEventListener('submit', e => {
  if (!tpOwnerEnterPending) return;
  tpOwnerEnterPending = false;
  e.preventDefault();
  e.stopImmediatePropagation();
}, true);

/* Phase 1-3 interactive drawer actions: Edit, Checklist toggle, Time log, Comment, Evidence upload, Ask Sensy, Load stage templates */
document.addEventListener('click', async e => {
  const actEl = e.target.closest && e.target.closest('[data-tp-action]');
  if (actEl) {
    const act = actEl.dataset.tpAction;
    const id = Number(actEl.dataset.id || 0);
    if (act === 'edit-detail-task' && tpState.detailTask) {
      if (typeof closeSenseDrawer === 'function') closeSenseDrawer();
      openTaskPanel({editTask: tpState.detailTask});
      return;
    }
    if (act === 'ask-about-task' && tpState.detailTask) {
      state.cxTask = {id: tpState.detailTask.id, view: state.view};
      if (typeof senseOpenAskDrawer === 'function') senseOpenAskDrawer();
      return;
    }
    if (act === 'post-comment' && id) {
      const inp = $('tpCommentInput');
      const body = (inp?.value || '').trim();
      if (!body) { notify('Write a comment first.', true); return; }
      actEl.disabled = true;
      try {
        await api(`/api/tasks/${id}/comments`, {method: 'POST', body: JSON.stringify({body})});
        notify('Comment posted.');
        await openTaskDetailDrawer(id);
      } catch (err) {
        notify(err.message || 'Could not post comment.', true);
      } finally {
        actEl.disabled = false;
      }
      return;
    }
    if (act === 'upload-evidence' && id) {
      const fileInp = $('tpEvidenceFile');
      const f = fileInp?.files?.[0];
      if (!f) { notify('Choose a photo, PDF, or drawing file first.', true); return; }
      actEl.disabled = true;
      try {
        const b64 = await new Promise((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve(String(r.result || '').split(',')[1] || '');
          r.onerror = () => reject(new Error('Could not read file'));
          r.readAsDataURL(f);
        });
        const data = await api(`/api/tasks/${id}/evidence-upload`, {
          method: 'POST',
          body: JSON.stringify({filename: f.name, base64: b64}),
        });
        tpUploadedNames.set(window.location.origin + data.url, data.name);
        tpState.uploadedEvidence = {taskId: Number(id), link: {label: data.name, url: window.location.origin + data.url}};
        $('tpUploadedName')?.remove();
        actEl.insertAdjacentHTML('afterend', ` <span class="muted" id="tpUploadedName">${esc(data.name)} is ready to send.</span>`);
        notify(`Uploaded "${data.name}". Press Submit for review when you are ready to send it.`);
      } catch (err) {
        notify(err.message || 'Could not upload evidence file.', true);
      } finally {
        actEl.disabled = false;
      }
      return;
    }
  }

  const timeBtn = e.target.closest && e.target.closest('[data-tp-log-time]');
  if (timeBtn) {
    const mins = Number(timeBtn.dataset.tpLogTime);
    const id = Number(timeBtn.dataset.id);
    timeBtn.disabled = true;
    try {
      const res = await api(`/api/tasks/${id}`, {method: 'PATCH', body: JSON.stringify({add_time_minutes: mins, direct_save: true})});
      if (res.direct_saved) {
        try {
          await tpRefreshOpenTaskTimeTotal(id);
          notify(`Added ${tpHoursText(mins)} to My time for today as a draft. Submit it there for approval.`);
        } catch (_refreshError) {
          notify(`Added ${tpHoursText(mins)} to My time as a draft. The task total could not be refreshed; reopen the task to see it.`);
        }
      } else {
        notify(`${tpHoursText(mins)} will be added to My time as a draft once change request #${res.ticket_id} is approved.`);
      }
      // The write is already confirmed; a background refresh is not a save failure.
      await refresh().catch(() => {});
    } catch (err) {
      notify(err.message || 'Could not log time.', true);
    } finally {
      timeBtn.disabled = false;
    }
    return;
  }

  const tplBtn = e.target.closest && e.target.closest('[data-tp-load-stage-tpl]');
  if (tplBtn) {
    const projectId = Number(tplBtn.dataset.tpLoadStageTpl);
    tplBtn.disabled = true;
    try {
      const res = await api(`/api/projects/${projectId}/apply-stage-templates`, {method: 'POST', body: JSON.stringify({})});
      notify(`Loaded ${res.count} stage task${res.count === 1 ? '' : 's'} into change request #${res.ticket_id}. Approve it in Change requests to add them.`);
      await refresh();
    } catch (err) {
      notify(err.message || 'Could not load stage templates.', true);
    } finally {
      tplBtn.disabled = false;
    }
    return;
  }

  const saveCtlBtn = e.target.closest && e.target.closest('[data-action="save-task-controls"]');
  if (saveCtlBtn) {
    saveCtlBtn.disabled = true;
    try {
      const days = [...document.querySelectorAll('input[name="tcWorkingDay"]:checked')].map(x => x.value);
      const payload = {
        task_code_prefix: ($('tcPrefix')?.value || 'TSK').trim(),
        default_view: $('tcDefaultView')?.value || 'list',
        working_days: days.length ? days : ['mon', 'tue', 'wed', 'thu', 'fri', 'sat'],
        personal_task_auto_approve: $('tcPersonalPolicy')?.value || 'all_staff',
        evidence_required_for_review: Boolean($('tcEvidenceReq')?.checked),
        allow_direct_progress_move: Boolean($('tcDirectMove')?.checked),
      };
      const res = await api('/api/tasks/controls', {method: 'POST', body: JSON.stringify(payload)});
      notify(`Change request #${res.ticket_id} opened for the task settings. Approve it in Change requests to apply.`);
      await refresh();
    } catch (err) {
      notify(err.message || 'Could not save task settings.', true);
    } finally {
      saveCtlBtn.disabled = false;
    }
    return;
  }
});

document.addEventListener('change', async e => {
  const chk = e.target.closest && e.target.closest('[data-tp-check-idx]');
  if (!chk || !tpState.detailTask) return;
  const idx = Number(chk.dataset.tpCheckIdx);
  const id = Number(chk.dataset.taskId);
  if (Number(tpState.detailTask.id) !== id) return;
  const pending = tpChecklistSaving.get(id);
  if (pending) {
    // A second same-task change cannot be sent as a competing full-list PATCH.
    const done = chk === pending.checkbox ? pending.checked : Boolean(tpState.detailTask.checklist?.[idx]?.done);
    chk.checked = done;
    chk.closest('.tp-check-item')?.classList.toggle('done', done);
    return;
  }
  const restoreFocus = document.activeElement === chk;
  const nextList = (tpState.detailTask.checklist || []).map((item, i) => {
    const obj = typeof item === 'string' ? {text: item, done: false} : {...item};
    if (i === idx) obj.done = chk.checked;
    return obj;
  });
  tpChecklistSaving.set(id, {checkbox: chk, checked: chk.checked});
  tpSetChecklistSaveLock(id, chk, restoreFocus);
  try {
    const res = await api(`/api/tasks/${id}`, {method: 'PATCH', body: JSON.stringify({checklist: nextList, direct_save: true})});
    tpReconcileChecklist(id, res.direct_saved === true ? nextList : null, res.direct_saved === true);
    notify(res.direct_saved ? 'Checklist updated.' : `Change request #${res.ticket_id} opened for the checklist. Approve it in Change requests to apply.`);
  } catch (err) {
    tpReconcileChecklist(id);
    notify(err.message || 'Could not update checklist.', true);
  } finally {
    tpChecklistSaving.delete(id);
    if (Number(tpState.detailTask?.id) === id) {
      document.querySelectorAll(`[data-tp-check-idx][data-task-id="${id}"]`).forEach(input => { input.disabled = false; });
    }
  }
});

/* Phase 2: Owner-only Studio Task & Workflow Controls in Settings */
async function loadTaskControls() {
  try {
    const res = await api('/api/tasks/controls');
    tpState.controls = res.controls || null;
  } catch (_) {}
}

function taskControlsPanelHtml() {
  if (state.user?.role !== 'admin') return '';
  if (!tpState.controls && !tpState._controlsLoaded) {
    tpState._controlsLoaded = true;
    loadTaskControls().then(() => { if (typeof render === 'function') render(); });
  }
  const c = tpState.controls || {
    task_code_prefix: 'TSK',
    default_view: 'list',
    working_days: ['mon', 'tue', 'wed', 'thu', 'fri', 'sat'],
    personal_task_auto_approve: 'all_staff',
    evidence_required_for_review: true,
    allow_direct_progress_move: true,
  };
  const days = [['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri'], ['sat', 'Sat'], ['sun', 'Sun']];
  return `<section class="card tp-settings-card"><div class="card-head">
    <div><h2>Task &amp; workflow controls</h2><p class="muted">Configure studio-wide task numbering, working week, personal task self-approval, and review evidence rules.</p></div>
  </div><div class="card-body">
    <div class="tp-grid-3">
      <div class="field"><label for="tcPrefix">Task code prefix</label><input class="form-input" id="tcPrefix" value="${esc(c.task_code_prefix || 'TSK')}" maxlength="12"></div>
      <div class="field"><label for="tcDefaultView">Default task view</label><select class="form-input" id="tcDefaultView">
        ${[['list', 'List'], ['kanban', 'Kanban'], ['card', 'Cards'], ['timeline', 'Timeline']].map(([k, l]) => `<option value="${k}"${c.default_view === k ? ' selected' : ''}>${l}</option>`).join('')}
      </select></div>
      <div class="field"><label for="tcPersonalPolicy">Personal task approval</label><select class="form-input" id="tcPersonalPolicy">
        <option value="all_staff"${c.personal_task_auto_approve === 'all_staff' ? ' selected' : ''}>Allow all staff to self-approve</option>
        <option value="managers_architects"${c.personal_task_auto_approve === 'managers_architects' ? ' selected' : ''}>Managers &amp; architects only</option>
        <option value="require_approval"${c.personal_task_auto_approve === 'require_approval' ? ' selected' : ''}>Require admin approval</option>
      </select></div>
    </div>
    <div class="field"><label>Studio working days</label><div class="tp-days-row">
      ${days.map(([k, l]) => `<label class="tp-day-chip"><input type="checkbox" name="tcWorkingDay" value="${k}"${(c.working_days || []).includes(k) ? ' checked' : ''}><span>${l}</span></label>`).join('')}
    </div></div>
    <div class="tp-list-items">
      <label class="tp-check-item"><input type="checkbox" id="tcEvidenceReq"${c.evidence_required_for_review ? ' checked' : ''}><span>Require a photo, file, or link as evidence before submitting tasks for review</span></label>
      <label class="tp-check-item"><input type="checkbox" id="tcDirectMove"${c.allow_direct_progress_move ? ' checked' : ''}><span>Allow assignees to move Open → In progress directly while keeping Done behind review</span></label>
    </div>
    <div class="row-actions"><button type="button" class="btn btn-primary btn-sm" data-action="save-task-controls">Save task settings via approval</button></div>
  </div></section>`;
}


document.addEventListener('change', e => {
  if (e.target && e.target.id === 'tpEvidenceFile') {
    const lbl = $('tpEvidenceFileName');
    const f = e.target.files?.[0];
    if (lbl) lbl.textContent = f ? `${f.name} (${Math.max(1, Math.round(f.size / 1024))} KB)` : 'No file selected';
  }
});


/* Close the Details drawer before delete confirmation opens so only one dialog is active */
document.addEventListener('click', e => {
  const delBtn = e.target.closest && e.target.closest('#senseDrawer [data-nw="delete-task"]');
  if (delBtn && typeof closeSenseDrawer === 'function') {
    closeSenseDrawer();
  }
}, true);

/* Stage task template management (add & remove via approval tickets) */
async function tpAddStageTemplate(payload) {
  const res = await api('/api/tasks/templates', {method: 'POST', body: JSON.stringify(payload)});
  notify(`Change request #${res.ticket_id} opened for the stage task template. Approve it in Change requests to save.`);
  return res;
}

async function tpDeleteStageTemplate(templateId) {
  const res = await api(`/api/tasks/templates/${Number(templateId)}`, {method: 'DELETE'});
  notify(`Change request #${res.ticket_id} opened to remove the template. Approve it in Change requests to remove it.`);
  return res;
}


function suggestedTaskFlow(opts,kind) {
  const suggestion=opts.project_context?.suggestions?.[kind];
  const flow=opts.automations?.find(w=>w.key===suggestion?.key);
  if(!flow)return '';
  return `<p>Suggested · ${esc(flow.name)} v${Number(flow.version)} was used for ${suggestion.count} similar tasks on this project.</p>`;
}

/* @ in a task comment offers the people of the studio, so nobody has to know a username. */
function tpMentionTyped(box) {
  const before = box.value.slice(0, box.selectionStart), m = /(?:^|\s)@([^@\n]{0,40})$/.exec(before);
  return m ? {text: m[1].toLowerCase(), start: before.length - m[1].length - 1} : null;
}
function tpMentionPaint(box) {
  const at = tpMentionTyped(box), people = tpState.options?.people;
  if (at && !people && !tpState.optionsAsked) {                          // only the owner has the team list already loaded
    tpState.optionsAsked = true;
    tpLoadOptions().then(() => { if (box.isConnected) tpMentionPaint(box); }).catch(() => { tpState.optionsAsked = false; });
  }
  const found = at ? (people || []).map(p => p.display_name).filter(name => name.toLowerCase().includes(at.text) && name.toLowerCase() !== at.text.trim()).slice(0, 6) : [];
  let list = $('tpMentionList');
  if (!found.length) { list?.remove(); return; }
  if (!list) {
    list = document.createElement('div');
    list.id = 'tpMentionList';
    list.className = 'tp-mention-list';
    list.setAttribute('role', 'group');
    list.setAttribute('aria-label', 'People to mention');
    box.insertAdjacentElement('afterend', list);
  }
  list.innerHTML = found.map(name => `<button type="button" class="btn btn-secondary btn-sm" data-tp-mention="${esc(name)}">@${esc(name)}</button>`).join('');
}
document.addEventListener('input', e => { if (e.target.id === 'tpCommentInput') tpMentionPaint(e.target); });
document.addEventListener('click', e => {
  const pick = e.target.closest?.('[data-tp-mention]'), box = $('tpCommentInput');
  if (!pick || !box) return;
  const at = tpMentionTyped(box) || {start: box.value.length};
  const after = box.value.slice(box.selectionStart), text = box.value.slice(0, at.start) + '@' + pick.dataset.tpMention + ' ';
  box.value = text + after;
  box.focus();
  box.setSelectionRange(text.length, text.length);
  tpMentionPaint(box);
});
