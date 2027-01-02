/* Work Management Hub: Milestones & Team Capacity, Drawing Revision Register (with Send for Revision
   checkbox + dynamic person selector dropdown), RFIs & Submittals, BOQ Quantity Progress,
   Task Due-in-7-days filter & CSV export, and Leave/Holiday requests. Strict CSP: no inline scripts/styles. */

state.wm = state.wm || {
  tab: 'drawings',
  loaded: false,
  loading: false,
  options: { projects: [], people: [], taxonomy: {} },
  milestones: [],
  capacity: [],
  drawings: [],
  rfis: [],
  boq: [],
  tasks: [],
  dueFilter: '',
  leave: [],
  other: null,
  otherMonth: '',
  otherLoading: false,
  otherError: false,
  rfiDraft: null,
  rfiSaving: false,
  rfiDraftClearPending: false,
};

function wmCaptureRfiDraft() {
  if (state.wm.rfiSaving) return;
  if (state.wm.rfiDraftClearPending) {
    state.wm.rfiDraftClearPending = false;
    return;
  }
  const form = $('wmRfiForm');
  if (!form) return;
  state.wm.rfiDraft = Object.fromEntries(Array.from(form.elements)
    .filter(field => field.name)
    .map(field => [field.name, field.value]));
}

function wmRestoreRfiDraft() {
  const draft = state.wm.rfiDraft;
  const form = $('wmRfiForm');
  if (!draft || !form || (state.scope && Number(draft.project_id) !== state.scope.project_id)) return;
  for (const [name, value] of Object.entries(draft)) {
    const field = form.elements.namedItem(name);
    if (field && (field.tagName !== 'SELECT' || Array.from(field.options).some(option => option.value === value))) {
      field.value = value;
    }
  }
}

function wmSetRfiFormDisabled(disabled) {
  $('wmRfiForm')?.querySelectorAll('input, select, textarea, button').forEach(field => { field.disabled = disabled; });
}

function wmQuery(tasks = false) {
  const params = [];
  if (state.scope?.project_id) params.push('project_id=' + Number(state.scope.project_id));
  if (tasks && state.wm.dueFilter) params.push('due_within_days=' + encodeURIComponent(state.wm.dueFilter));
  return params.length ? '?' + params.join('&') : '';
}

async function wmLoadAll() {
  if (state.wm.loading) return;
  state.wm.loading = true;
  const pid = state.scope?.project_id, session = state.session;
  try {
    const qs = wmQuery(true);
    const [opts, ms, cap, drw, rfi, boq, tsk, lv] = await Promise.all([
      api('/api/work-mgmt/options'),
      api('/api/work-mgmt/milestones' + wmQuery()),
      api('/api/work-mgmt/capacity').catch(() => ({capacity: []})),   // the capacity board is for the working team only
      api('/api/work-mgmt/drawings' + wmQuery()),
      api('/api/work-mgmt/rfis' + wmQuery()),
      api('/api/work-mgmt/boq' + wmQuery()),
      api('/api/work-mgmt/tasks' + qs),
      api('/api/work-mgmt/leave'),
    ]);
    if (session !== state.session || pid !== state.scope?.project_id) return;
    if (pid) opts.projects = (opts.projects || []).filter(p => Number(p.id) === Number(pid));
    state.wm.options = opts;
    state.wm.milestones = ms.milestones || [];
    state.wm.stages = ms.stages || [];
    state.wm.capacity = cap.capacity || [];
    state.wm.drawings = drw.drawings || [];
    state.wm.rfis = rfi.rfis || [];
    state.wm.boq = boq.boq || [];
    state.wm.tasks = tsk.tasks || [];
    state.wm.leave = lv.leave || [];
    state.wm.loaded = true;
    state.wm.failed = false;
  } catch (err) {
    if (session !== state.session || pid !== state.scope?.project_id) return;
    state.wm.failed = true;
    state.wm.loaded = true;
    notify(err.message || 'Could not load Work Management data.', true);
  } finally {
    state.wm.loading = false;
    render();
  }
}

// A milestone may follow one of its project's stages: its progress and expected finish then come from that stage's tasks.
const wmStageChoices = projectId => [['0', 'None: I update it myself'], ...(state.wm.stages || []).filter(s => Number(s.project_id) === Number(projectId)).map(s => [String(s.id), s.name])];
const wmStageOpts = projectId => wmStageChoices(projectId).map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join('');
document.addEventListener('change', e => {
  if (e.target.id !== 'wmMsProj' || !$('wmMsStage')) return;
  $('wmMsStage').innerHTML = wmStageOpts(e.target.value);
  $('wmMsStage').dispatchEvent(new Event('change', {bubbles: true}));
});

function wmProjectOpts() {
  return (state.wm.options.projects || [])
    .map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`)
    .join('');
}

const WM_CAN_WRITE = () => roleIn('WORK_ROLES');

// status and role words people read; the stored codes stay as they are
const WM_WORDS = {draft: 'Draft', in_review: 'In review', revision_requested: 'Revision requested', approved: 'Approved', issued_gfc: 'Issued for construction',
  planned: 'Planned', in_progress: 'In progress', done: 'Done', delayed: 'Delayed', open: 'Open', answered: 'Answered', closed: 'Closed',
  pending: 'Waiting for approval', rejected: 'Rejected', cancelled: 'Cancelled', leave: 'Leave', sick: 'Sick leave', holiday: 'Holiday', other: 'Other'};
const wmWord = v => WM_WORDS[v] || String(v || '').replaceAll('_', ' ');
const wmRole = r => typeof tpRoleLabel === 'function' ? tpRoleLabel(r) : String(r || '').replaceAll('_', ' ');
const wmDay = v => v ? dayText(v) : '—';

function wmStatusSelect(kind, id, current, choices) {
  const opts = choices.map(c => `<option value="${esc(c)}"${c === current ? ' selected' : ''}>${esc(wmWord(c))}</option>`).join('');
  return `<select class="form-input" data-wm-status="${esc(kind)}:${Number(id)}" aria-label="Change status">${opts}</select>`;
}

function wmDocOpts(projectId) {
  const docs = (state.wm.options.documents || []).filter(d => Number(d.project_id) === Number(projectId));
  return '<option value="">No project document</option>' + docs
    .map(d => `<option value="${Number(d.id)}">${esc(d.name)}${d.category ? ' (' + esc(d.category) + ')' : ''}</option>`).join('');
}

/* New drawing, milestone, RFI and quantity item: the compact form (fields.js, compactform.js) in its own box, opened from its list.
   The fields, names and limits are the ones the change panels below use. */
const wmAddButton = (kind, words) => `<button type="button" class="btn btn-primary btn-sm" data-wm-new="${kind}">+ ${words}</button>`;
const wmProjectChip = id => fieldChip({id, label: 'Project', icon: 'projects', control: `<select class="form-input" id="${id}" name="project_id" required>${wmProjectOpts()}</select>`});
const wmTextChip = (id, label, ic, attrs, o = {}) => fieldChip({id, label, icon: ic, kind: 'text', unit: o.unit, control: `<input class="form-input" id="${id}" ${attrs} type="${o.type || 'text'}">`});
const wmPickChip = (id, label, ic, name, options) => fieldChip({id, label, icon: ic, prefix: true, control: `<select class="form-input" id="${id}" name="${name}">${options}</select>`});
const wmDateChip = (id, label, name, o = {}) => fieldChip({id, label, icon: o.due ? 'overdue' : 'calendar', kind: 'date', prefix: true, clear: true, due: o.due, control: `<input class="form-input" id="${id}" name="${name}" type="date">`});
const wmOptions = (rows, chosen) => (rows || []).map(x => `<option value="${esc(x)}"${x === chosen ? ' selected' : ''}>${esc(x)}</option>`).join('');

const wmAnswerers = () => (state.wm.options.people || []).filter(p => p.role !== 'viewer').map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`).join('');

const WM_NEW = {
  drawing: {id: 'wmDrawingForm', title: 'New drawing', save: 'Save drawing', body: tax => `
    ${fcLead('wmDrwTitle', 'Title', 'name="title" required maxlength="240"', {placeholder: 'Drawing title'})}
    <div class="fc-chips">${wmProjectChip('wmDrwProj')}
      ${wmTextChip('wmDrwNo', 'Drawing no.', 'sheet', 'name="drawing_no" placeholder="Drawing no." required maxlength="80"')}
      ${wmPickChip('wmDrwDisc', 'Discipline', 'swatch', 'discipline', wmOptions(tax.drawing_disciplines, 'Architecture'))}
      ${wmTextChip('wmDrwRev', 'Revision', 'refresh', 'name="revision" value="R0" maxlength="30" placeholder="Revision"')}</div>
    <div class="fc-part" id="wmRevisionFields" hidden>
      <div class="field" id="wmRevisionAssigneeWrap"><label for="wmRevisionAssignee">Assign revision to <span class="req-star">*</span></label>
        <select class="form-input" id="wmRevisionAssignee" name="revision_assignee_id">${wmPeopleOpts()}</select></div></div>
    <div class="fc-part"><div class="field" id="wmRevisionFileWrap"><label for="wmRevisionDoc">Drawing file <span class="req-star" id="wmRevisionFileStar" hidden>*</span></label>
        <div class="fc-grid"><select class="form-input" id="wmRevisionDoc" name="document_id">${wmDocOpts((state.wm.options.projects || [])[0]?.id)}</select>
        <input class="form-input" id="wmRevisionLink" name="file_link" type="url" maxlength="500" placeholder="or paste a link, https://…" aria-label="Link to the drawing file"></div>
        <label for="wmRevisionNew">Or add a new file from this computer</label><input class="form-input" id="wmRevisionNew" type="file" accept="image/jpeg,image/png,application/pdf">
        <small class="muted">A new file is saved with the drawing and waits for approval in the Inbox. The site screen needs a file kept in the project, not a link.</small></div></div>
    ${fcFold('wm-notes', 'Notes', '<input class="form-input" id="wmDrwNotes" name="notes" placeholder="Revision notes" aria-label="Notes" maxlength="2000">')}
    <div class="fc-bar"><span class="fc-adds">${fcQuick([['wm-notes', 'Notes', 'draft']])}</span>
      <label class="fc-switch"><span>Send for revision</span><span class="fc-track" aria-hidden="true"></span><input type="checkbox" role="switch" id="wmSendForRevision" name="send_for_revision"></label></div>`},
  milestone: {id: 'wmMilestoneForm', title: 'New milestone', save: 'Add milestone', body: tax => `
    ${fcLead('wmMsTitle', 'Milestone', 'name="title" required maxlength="200"', {placeholder: 'Milestone, e.g. Design sign-off'})}
    <div class="fc-chips">${wmProjectChip('wmMsProj')}${wmPickChip('wmMsPhase', 'Phase', 'scope', 'phase', wmOptions(tax.milestone_phases, 'Design'))}
      ${wmDateChip('wmMsStart', 'Start date', 'start_date')}${wmDateChip('wmMsTarget', 'Target date', 'target_date', {due: true})}
      ${wmPickChip('wmMsStage', 'Follows stage', 'done', 'stage_id', wmStageOpts((state.wm.options.projects || [])[0]?.id))}</div>`},
  rfi: {id: 'wmRfiForm', title: 'New RFI or submittal', save: 'Save RFI', body: () => `
    ${fcLead('wmRfiTitle', 'Subject', 'name="title" required maxlength="240"')}
    <label class="field" for="wmRfiQuestion"><span>Question</span><textarea class="form-input" id="wmRfiQuestion" name="question" rows="3" maxlength="4000" placeholder="What do you need to know?"></textarea></label>
    <div class="fc-chips">${wmProjectChip('wmRfiProj')}
      ${wmTextChip('wmRfiNo', 'Ref no.', 'sheet', 'name="rfi_no" placeholder="Ref no." required maxlength="80"')}
      ${wmPickChip('wmRfiKind', 'Type', 'swatch', 'kind', '<option value="rfi">RFI</option><option value="submittal">Submittal</option>')}
      ${wmPickChip('wmRfiWho', 'Who answers', 'person', 'answer_by_id', '<option value="">Nobody yet</option>' + wmAnswerers())}
      ${wmDateChip('wmRfiDue', 'Due date', 'due_date', {due: true})}</div>`},
  boq: {id: 'wmBoqForm', title: 'New quantity item', save: 'Add BOQ item', body: tax => `
    ${fcLead('wmBoqDesc', 'Description', 'name="description" required maxlength="240"', {placeholder: 'Item, e.g. Marble flooring'})}
    <div class="fc-chips">${wmProjectChip('wmBoqProj')}
      ${wmTextChip('wmBoqCode', 'Code', 'sheet', 'name="item_code" placeholder="Code" required maxlength="80"')}
      ${wmTextChip('wmBoqPlan', 'Planned qty', 'measure', 'name="planned_qty" placeholder="Planned qty" step="0.1" min="0.1" required inputmode="decimal"', {type: 'number', unit: 'planned'})}
      ${wmPickChip('wmBoqUnit', 'Unit', 'measure', 'unit', wmOptions(tax.boq_units))}
      ${wmTextChip('wmBoqRate', 'Rate (₹)', 'payment', 'name="rate_rupees" placeholder="Rate (₹)" step="1" min="0" inputmode="numeric"', {type: 'number', unit: '₹ each'})}</div>`},
};
// A file approved a minute ago is offered without reloading the page.
async function wmFreshFiles() {
  try {
    const fresh = (await api('/api/work-mgmt/options')).documents || [];
    state.wm.options.documents = fresh;
  } catch (e) { return; }                       // the list it had still works
  const box = $('wmRevisionDoc'), edit = $('wmEdit-document_id');
  if (box) { const kept = box.value; box.innerHTML = wmDocOpts($('wmDrwProj')?.value); box.value = kept; }
  if (edit) { const kept = edit.value; edit.innerHTML = wmDrawingFiles(wmEditRecord()).map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join(''); edit.value = kept; }
}
function wmOpenNew(kind) {
  const form = WM_NEW[kind];
  if (!form || !roleIn('WORK_ROLES') || document.getElementById(form.id)) return;
  fcDialog({id: form.id, title: form.title, save: form.save, body: form.body(state.wm.options.taxonomy || {}), onClose: kind === 'rfi' ? wmCaptureRfiDraft : null});
  if (kind === 'drawing') wmFreshFiles();
  if (kind === 'rfi') { wmRestoreRfiDraft(); fcMount($(form.id)); if (state.wm.rfiSaving) wmSetRfiFormDisabled(true); }
}
document.addEventListener('click', e => {
  const b = e.target.closest?.('[data-wm-new]');
  if (b) wmOpenNew(b.dataset.wmNew);
});

function wmPeopleOpts() {
  return '<option value="">Choose person…</option>' + (state.wm.options.people || [])
    .map(u => `<option value="${Number(u.id)}">${esc(u.name)} (${esc(wmRole(u.role))})</option>`)
    .join('');
}

function wmDrawingsTab() {
  const tax = state.wm.options.taxonomy || {};
  const canWrite = roleIn('WORK_ROLES');
  const rows = (state.wm.drawings || []).map(d => `
    <tr>
      <td><strong>${esc(d.drawing_no)}</strong></td>
      <td>${esc(d.title)}<div class="muted">${esc(d.project_name)} · ${esc(d.discipline)}</div></td>
      <td>${esc(d.revision)}</td>
      <td>${WM_CAN_WRITE()
        ? wmStatusSelect('drawings', d.id, d.status, (tax.drawing_statuses || []).filter(s => !['revision_requested', 'issued_gfc'].includes(s) || s === d.status))   // a revision is asked for with its own switch; one asked for can be ended here
        : `<span class="badge">${esc(wmWord(d.status))}</span>`}</td>
      <td>${d.send_for_revision ? `<strong>Yes</strong> → ${esc(d.revision_assignee_name || 'Assigned')}` : 'No'}
        ${d.file_href ? `<div><a href="${esc(d.file_href)}" target="_blank" rel="noopener noreferrer">Open tagged file</a></div>` : ''}</td>
      <td>${wmEditButton('drawings', d)}</td>
    </tr>`).join('');

  return wmEditPanel(['drawings']) + `
    <section class="panel section-gap">
      <div class="panel-head"><h2>Drawing register</h2>${canWrite ? wmAddButton('drawing', 'New drawing') : ''}</div>
      <div class="panel-body">
        ${rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>No.</th><th>Drawing</th><th>Rev</th><th>Status</th><th>Sent for revision</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="muted">No drawings logged yet.</p>'}
      </div>
    </section>`;
}

function wmMilestonesTab() {
  const tax = state.wm.options.taxonomy || {};
  const canWrite = roleIn('WORK_ROLES');
  const mRows = (state.wm.milestones || []).map(m => `
    <tr>
      <td><strong>${esc(m.title)}</strong><div class="muted">${esc(m.project_name)} · ${esc(m.phase)}</div></td>
      <td>${esc(wmDay(m.start_date))} → ${esc(wmDay(m.target_date))}${m.expected_finish && m.status !== 'done' ? `<div class="${m.days_late ? 'pl-late' : 'muted'}">Expected ${esc(wmDay(m.expected_finish))}${m.days_late ? `, ${Number(m.days_late)} day${m.days_late === 1 ? '' : 's'} late` : ''}</div>` : ''}</td>
      <td>${m.stage_name ? `<span class="badge">${esc(wmWord(m.status))}</span><div class="muted">Follows ${esc(m.stage_name)}</div>` : WM_CAN_WRITE() ? wmStatusSelect('milestones', m.id, m.status, (state.wm.options.taxonomy || {}).milestone_statuses || [])
        : `<span class="badge">${esc(wmWord(m.status))}</span>`}</td>
      <td>${Number(m.progress_pct)}%</td>
      <td>${wmEditButton('milestones', m)}</td>
    </tr>`).join('');
  const cRows = (state.wm.capacity || []).map(c => `
    <tr>
      <td><button type="button" class="link-btn" data-wm-person-tasks="${esc(c.name)}"><strong>${esc(c.name)}</strong></button> <span class="muted">(${esc(wmRole(c.role))})</span></td>
      <td>${Number(c.open_tasks)}</td>
      <td>${Number(c.completed_tasks || 0)}</td>
      <td>${Number(c.overdue_tasks)}</td>
      <td>${!c.load ? '<span class="muted">Does not take project work</span>' : `${pill(c.load_words, {over: 'critical', away_work: 'critical', full: 'warn', unknown: 'warn'}[c.load] || 'good')}${c.planned_minutes ? `<div class="muted">${esc(scHours(c.planned_minutes))} planned of ${esc(scHours(c.capacity_minutes))}</div>` : ''}`}</td>
    </tr>`).join('');

  return wmEditPanel(['milestones']) + `
    <section class="panel section-gap">
      <div class="panel-head"><h2>Milestones</h2>${canWrite ? wmAddButton('milestone', 'New milestone') : ''}</div>
      <div class="panel-body">
        ${mRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Milestone</th><th>Dates</th><th>Status</th><th>Progress</th><th></th></tr></thead><tbody>${mRows}</tbody></table></div>` : '<p class="muted">No milestones yet.</p>'}
      </div>
    </section>
    <section class="panel section-gap">
      <div class="panel-head"><h2>Team this week</h2><span class="muted">The same hours as Weekly workload. Open a person to see their tasks</span></div>
      <div class="panel-body">
        <div class="w-table-wrap"><table class="w-table"><thead><tr><th>Person</th><th>Open tasks</th><th>Completed</th><th>Overdue</th><th>This week</th></tr></thead><tbody>${cRows}</tbody></table></div>
      </div>
    </section>`;
}

// An RFI or submittal still open after its due day is overdue.
function wmRfiLate(r) {
  return Boolean(r.due_date) && r.status === 'open' && String(r.due_date) < localTodayIso();
}

// Quantities read as people write them: 12.3, not 12.299999999999999.
function wmQty(n) {
  return String(Math.round(Number(n || 0) * 100) / 100);
}

function wmRfiBoqTab() {
  const canWrite = roleIn('WORK_ROLES');
  const rRows = (state.wm.rfis || []).map(r => `
    <tr><td><strong>${esc(r.rfi_no)}</strong> (${r.kind === 'rfi' ? 'RFI' : 'Submittal'})</td><td>${esc(r.title)}${r.question ? `<div>${esc(r.question)}</div>` : ''}${r.response ? `<div><strong>Answer:</strong> ${esc(r.response)}</div>` : ''}<div class="muted">${esc([r.project_name, r.answer_by ? 'To be answered by ' + r.answer_by : ''].filter(Boolean).join(' · '))}</div></td><td>${WM_CAN_WRITE() ? wmStatusSelect('rfis', r.id, r.status, (state.wm.options.taxonomy || {}).rfi_statuses || []) : `<span class="badge">${esc(wmWord(r.status))}</span>`}</td><td>${wmRfiLate(r) ? pill(wmDay(r.due_date), 'critical') + ' <span class="muted">Overdue</span>' : esc(wmDay(r.due_date))}</td><td>${wmEditButton('rfis', r)}</td></tr>`).join('');
  const bRows = (state.wm.boq || []).map(b => `
    <tr><td><strong>${esc(b.item_code)}</strong></td><td>${esc(b.description)}<div class="muted">${esc(b.project_name)}</div></td><td>${esc(wmQty(b.completed_qty))} / ${esc(wmQty(b.planned_qty))} ${esc(b.unit)} (${Number(b.pct)}%)${WM_CAN_WRITE() ? `<div class="wm-inline"><input class="form-input" type="number" min="0" step="0.1" value="${Number(b.completed_qty)}" data-wm-qty="${Number(b.id)}" aria-label="Completed quantity for ${esc(b.item_code)}"> <button type="button" class="btn btn-secondary btn-sm" data-wm-qty-save="${Number(b.id)}">Save</button></div>` : ''}</td><td>${esc(inr(b.rate_paise / 100))}</td><td>${wmEditButton('boq', b)}</td></tr>`).join('');
  return wmEditPanel(['rfis', 'boq']) + `
    <section class="panel section-gap"><div class="panel-head"><h2>RFIs & Submittals</h2>${canWrite ? wmAddButton('rfi', 'New RFI or submittal') : ''}</div><div class="panel-body">${rRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Ref</th><th>Subject</th><th>Status</th><th>Due</th><th></th></tr></thead><tbody>${rRows}</tbody></table></div>` : '<p class="muted">No RFIs or submittals yet.</p>'}</div></section>
    <section class="panel section-gap"><div class="panel-head"><h2>BOQ Quantity Progress</h2>${canWrite ? wmAddButton('boq', 'New quantity item') : ''}</div><div class="panel-body">${bRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Code</th><th>Item</th><th>Progress</th><th>Rate</th><th></th></tr></thead><tbody>${bRows}</tbody></table></div>` : '<p class="muted">No BOQ items yet.</p>'}</div></section>`;
}

function wmTasksLeaveTab() {
  const tRows = (state.wm.tasks || []).map(t => `
    <tr><td><strong>${esc(t.title)}</strong><div class="muted">${esc(t.project_name)}</div></td><td>${esc(t.assignee || 'Unassigned')}</td><td>${esc(t.due_date ? dayText(t.due_date) : '—')}</td><td><span class="badge">${esc(statusWords(t.status))}</span></td></tr>`).join('');
  // Leave is asked for and decided under People, Leave, where balances, the monthly limit and the approver apply.
  const lRows = (state.wm.leave || []).map(l => `
    <tr><td><strong>${esc(l.user_name)}</strong> (${esc(wmWord(l.kind))})</td><td>${esc(wmDay(l.from_date))}${l.to_date && l.to_date !== l.from_date ? ' → ' + esc(wmDay(l.to_date)) : ''}</td><td>${esc(l.reason || '—')}</td><td><span class="badge">${esc(wmWord(l.status))}</span></td></tr>`).join('');
  const csvHref = '/api/work-mgmt/tasks/export.csv' + wmQuery(true);
  return `
    <section class="panel section-gap">
      <div class="panel-head">
        <div><h2>Tasks (Due-date filter & CSV export)</h2></div>
        <div>
          <button type="button" class="btn btn-secondary btn-sm" data-wm-due="">All tasks</button>
          <button type="button" class="btn btn-secondary btn-sm" data-wm-due="7">Due in the next 7 days or late</button>
          <a class="btn btn-primary btn-sm" href="${csvHref}" target="_blank" rel="noopener">Export CSV</a>
        </div>
      </div>
      <div class="panel-body">
        ${tRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Task</th><th>Assignee</th><th>Due</th><th>Status</th></tr></thead><tbody>${tRows}</tbody></table></div>` : '<p class="muted">No matching tasks.</p>'}
      </div>
    </section>
    <section class="panel section-gap">
      <div class="panel-head"><h2>Leave</h2><button type="button" class="btn btn-primary btn-sm" data-wm-open-leave>Open People, Leave</button></div>
      <div class="panel-body">
        <p class="muted">Ask for leave and decide on it under People, Leave, so balances, the monthly limit and the approver are checked.</p>
        ${lRows ? `<div class="w-table-wrap section-gap"><table class="w-table"><thead><tr><th>Person</th><th>Dates</th><th>Reason</th><th>Status</th></tr></thead><tbody>${lRows}</tbody></table></div>` : '<p class="muted section-gap">No leave requests yet.</p>'}
      </div>
    </section>`;
}

let wmOtherSeq = 0;

async function wmLoadOther(month = state.wm.otherMonth || localMonthIso()) {
  if (!roleIn('APPROVER_ROLES') || !/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) return;
  const wm = state.wm;
  const seq = ++wmOtherSeq;
  wm.otherMonth = month;
  wm.otherLoading = true;
  wm.otherError = false;
  wm.other = null;
  render();
  try {
    const data = await api('/api/work-mgmt/other-review?month=' + encodeURIComponent(month));
    if (seq === wmOtherSeq) wm.other = data;
  } catch (_) {
    if (seq === wmOtherSeq) wm.otherError = true;
  } finally {
    if (seq === wmOtherSeq) {
      wm.otherLoading = false;
      if (state.view === 'workmgmt' && wm.tab === 'otherreview') render();
    }
  }
}

function wmOtherReviewTab() {
  const wm = state.wm;
  const month = wm.otherMonth || localMonthIso();
  const controls = `<section class="panel section-gap"><div class="panel-body">
    <p class="muted">When nothing in a list fits, people choose “Other”: a kind of task, cost or snag. This page shows what was filed that way in a month, so you can add the missing choice.</p>
    <label>Review month <input type="month" class="form-input" id="wmOtherMonth" value="${esc(month)}" required></label>
    </div></section>`;
  if (wm.otherLoading) return controls + '<p class="loading" role="status">Loading Other records…</p>';
  if (wm.otherError) return controls + '<div class="sense-review-box" role="alert"><p>Could not load Other records for this month.</p><button type="button" class="btn btn-secondary" data-wm-other-retry>Try again</button></div>';
  const r = wm.other;
  if (!r) return controls;
  const lists = (r.lists || []).map(l => `
    <section class="panel section-gap"><div class="panel-head"><h2>${esc(l.list)} (${Number(l.count)})</h2></div>
    <div class="panel-body"><table class="w-table"><thead><tr><th>What it was filed as</th><th>Project</th></tr></thead><tbody>
    ${l.items.map(i => `<tr><td>${esc(i.text || '(no description)')}</td><td>${esc(i.project)}</td></tr>`).join('')}
    </tbody></table></div></section>`).join('');
  const words = (r.words || []).map(w => `<span class="badge">${esc(w.word)} · ${Number(w.count)}</span>`).join(' ');
  const hints = (r.suggestions || []).map(t => `<p>${esc(t)}</p>`).join('');
  return controls + `<section class="panel section-gap"><div class="panel-head"><h2>Filed under Other, ${esc(dayText(r.month + '-01').replace(/^\d+ /, ''))}</h2></div>
    <div class="panel-body"><p class="muted">${esc(r.note)}</p>
    <p>${r.total ? `${Number(r.total)} record${r.total === 1 ? '' : 's'} this month.` : 'No records were filed under Other this month.'}</p>${r.total ? `<p>${words || 'No repeated terms yet. You can still review the records below.'}</p>` : ''}${hints}</div></section>` + lists;
}

function workMgmtView() {
  const scope = state.scope?.project_id || null;
  if (state.wm.scope !== scope || state.wm.session !== state.session) {
    if (state.wm.session !== state.session) {
      state.wm.rfiDraft = null;
      state.wm.other = null;
    }
    Object.assign(state.wm, {scope, session: state.session, edit: null, loaded: false, failed: false});
  }
  if (!state.wm.loaded && !state.wm.loading) wmLoadAll();
  if (!state.wm.loaded) return '<div class="loading">Loading project work…</div>';
  if (state.wm.failed) return '<button type="button" class="btn btn-secondary" data-wm-retry>Could not load work. Try again</button>';
  const tabs = [
    ['drawings', 'Drawings'],
    ['milestones', 'Milestones & Capacity'],
    ...(roleIn('PEOPLE_INSIGHT_ROLES') ? [['workload', 'Weekly workload']] : []),
    ['rfiboq', 'RFIs & BOQ'],
    ['tasksleave', 'Tasks & Leave'],
    ...(roleIn('APPROVER_ROLES') ? [['otherreview', 'Other review']] : []),
  ];
  const bar = `<div class="ov-chips section-gap">${tabs.map(([k, lbl]) =>
    `<button type="button" class="ov-chip" data-wm-tab="${k}" aria-pressed="${state.wm.tab === k}">${esc(lbl)}</button>`
  ).join('')}</div>`;
  let body = '';
  if (state.wm.tab === 'drawings') body = wmDrawingsTab();
  else if (state.wm.tab === 'milestones') body = wmMilestonesTab();
  else if (state.wm.tab === 'workload' && roleIn('PEOPLE_INSIGHT_ROLES')) body = wlView();
  else if (state.wm.tab === 'rfiboq') body = wmRfiBoqTab();
  else if (state.wm.tab === 'otherreview') body = wmOtherReviewTab();
  else body = wmTasksLeaveTab();
  return head('Drawings and milestones', 'Capacity, leave and other reviews are company-wide.') +
    (state.scope && !(typeof flowReturn !== 'undefined' && flowReturn && flowReturn.view === state.view) ? `<button type="button" class="pp-back" data-project-open="${Number(scope)}">← ${esc(state.scope.name)}</button>` : '') + bar + body;
}

const _wmPrevRender = render;
render = function () {
  if (state.view !== 'workmgmt') { _wmPrevRender(); return; }
  wmCaptureRfiDraft();
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = workMgmtView();
  wmRestoreRfiDraft();
  wmSetRfiFormDisabled(state.wm.rfiSaving);
  $('breadcrumb').textContent = 'Drawings and milestones';
  navRefresh();
};

document.addEventListener('change', e => {
  if (e.target.id === 'wmOtherMonth') {
    if (e.target.value) wmLoadOther(e.target.value);
    else e.target.value = state.wm.otherMonth || localMonthIso();
    return;
  }
  const st = e.target.closest?.('[data-wm-status]');
  if (st) {
    const [kind, id] = st.dataset.wmStatus.split(':');
    const body = {status: st.value};
    if (kind === 'milestones' && st.value === 'done') body.progress_pct = 100;
    const n = Number(id);
    const url = kind === 'milestones' ? `/api/work-mgmt/milestones/${n}` : kind === 'drawings' ? `/api/work-mgmt/drawings/${n}` : `/api/work-mgmt/rfis/${n}`;
    api(url, {method: 'PATCH', body: JSON.stringify(body)})
      .then(() => { notify('Status updated.'); wmLoadAll(); })
      .catch(err => { notify(err.message, true); wmLoadAll(); });
    return;
  }
  if (e.target.id === 'wmSendForRevision') {
    $('wmRevisionFields').hidden = !e.target.checked;
    $('wmRevisionFileStar').hidden = !e.target.checked;
    $('wmRevisionAssignee').required = e.target.checked;
  }
  if (e.target.id === 'wmDrwProj') {                       // the documents offered are those of the chosen project
    const docSel = $('wmRevisionDoc');
    if (docSel) docSel.innerHTML = wmDocOpts(e.target.value);
  }
});

document.addEventListener('click', e => {
  if (e.target.closest('[data-wm-retry]')) { wmLoadAll(); return; }
  const tab = e.target.closest('[data-wm-tab]');
  if (tab) {
    state.wm.tab = tab.dataset.wmTab;
    state.wm.edit = null;
    if (state.wm.tab === 'otherreview' && !state.wm.other && !state.wm.otherLoading && !state.wm.otherError) wmLoadOther();
    else render();
    return;
  }
  if (e.target.closest('[data-wm-other-retry]')) { wmLoadOther(); return; }
  const due = e.target.closest('[data-wm-due]');
  if (due) { state.wm.dueFilter = due.dataset.wmDue; wmLoadAll(); return; }
  const qtyBtn = e.target.closest('[data-wm-qty-save]');
  if (qtyBtn) {
    const id = Number(qtyBtn.dataset.wmQtySave);
    const input = document.querySelector(`[data-wm-qty="${id}"]`);
    const raw = String(input?.value ?? '').trim();
    const qty = Number(raw);
    if (!raw || !Number.isFinite(qty) || qty < 0) { notify('Enter the quantity done so far, 0 or more.', true); input?.focus(); return; }
    const item = (state.wm.boq || []).find(x => Number(x.id) === id), over = item && qty > Number(item.planned_qty);
    Promise.resolve(over ? askConfirm(`${wmQty(qty)} ${item.unit} is more than the ${wmQty(item.planned_qty)} planned for ${item.description}. Save it?`, 'Save it') : true)
      .then(go => go ? api(`/api/work-mgmt/boq/${id}`, {method: 'PATCH', body: JSON.stringify({completed_qty: qty})}) : Promise.reject(null))
      .then(() => { notify('Progress saved.'); wmLoadAll(); })
      .catch(err => { if (err) notify(err.message, true); });
    return;
  }
  if (e.target.closest('[data-wm-open-leave]')) {
    switchView('leave');
    return;
  }
});

document.addEventListener('submit', async e => {
  if (e.target.id === 'wmDrawingForm') {
    e.preventDefault();
    const f = new FormData(e.target);
    const sendRev = Boolean($('wmSendForRevision')?.checked);
    const added = $('wmRevisionNew')?.files?.[0];
    if (added && added.size > 8 * 1024 * 1024) { notify('Choose a file smaller than 8 MB.', true); return; }
    if (added && (f.get('document_id') || String(f.get('file_link') || '').trim())) { notify('Choose one file for the drawing: the new one, or the one already in the project.', true); return; }
    if (added && sendRev) { notify('Save the drawing with its new file first. Once the file is approved, send it for revision with Change.', true); return; }
    if (sendRev && !f.get('document_id') && !String(f.get('file_link') || '').trim()) {
      notify('Tag the drawing file for the revision: pick a project document or paste a link.', true);
      return;
    }
    try {
      const saved = await api('/api/work-mgmt/drawings', {
        method: 'POST',
        body: JSON.stringify({
          project_id: Number(f.get('project_id')),
          drawing_no: String(f.get('drawing_no') || '').trim(),
          title: String(f.get('title') || '').trim(),
          discipline: String(f.get('discipline') || 'Architecture'),
          revision: String(f.get('revision') || 'R0').trim(),
          send_for_revision: sendRev,
          revision_assignee_id: sendRev && f.get('revision_assignee_id') ? Number(f.get('revision_assignee_id')) : null,
          document_id: f.get('document_id') ? Number(f.get('document_id')) : null,
          file_link: String(f.get('file_link') || '').trim() || null,
          notes: String(f.get('notes') || '').trim(),
        }),
      });
      e.target.closest('dialog')?.close();
      notify('Drawing saved.');
      wmLoadAll();
      if (added) {
        const asked = await sendProjectFile(added, Number(f.get('project_id')), {drawing_id: Number(saved.drawing.id), revision: saved.drawing.revision}, `File for drawing ${saved.drawing.drawing_no}`);
        notify(`${added.name} waits for approval in the Inbox. The drawing shows it after that.`);
        if (typeof senseOfferImmediateReview === 'function') await senseOfferImmediateReview(asked.ticket_id, 'Add ' + added.name);
        wmLoadAll();
      }
    } catch (err) { notify(err.message, true); }
  } else if (e.target.id === 'wmMilestoneForm') {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      await api('/api/work-mgmt/milestones', {
        method: 'POST',
        body: JSON.stringify({
          project_id: Number(f.get('project_id')),
          title: String(f.get('title') || '').trim(),
          phase: String(f.get('phase') || 'Design').trim(),
          start_date: String(f.get('start_date') || '') || null,
          target_date: String(f.get('target_date') || '') || null,
          stage_id: Number(f.get('stage_id') || 0) || null,
        }),
      });
      e.target.closest('dialog')?.close();
      notify('Milestone added.');
      wmLoadAll();
    } catch (err) { notify(err.message, true); }
  } else if (e.target.id === 'wmRfiForm') {
    e.preventDefault();
    if (state.wm.rfiSaving) return;
    const wm = state.wm, session = state.session;
    const f = new FormData(e.target);
    wm.rfiDraft = Object.fromEntries(Array.from(e.target.elements)
      .filter(field => field.name)
      .map(field => [field.name, field.value]));
    wm.rfiSaving = true;
    wmSetRfiFormDisabled(true);
    try {
      await api('/api/work-mgmt/rfis', {
        method: 'POST',
        body: JSON.stringify({
          project_id: Number(f.get('project_id')),
          rfi_no: String(f.get('rfi_no') || '').trim(),
          kind: String(f.get('kind') || 'rfi'),
          title: String(f.get('title') || '').trim(),
          question: String(f.get('question') || '').trim(),
          answer_by_id: Number(f.get('answer_by_id')) || null,
          due_date: String(f.get('due_date') || '') || null,
        }),
      });
      if (session !== state.session || state.wm !== wm) return;
      wm.rfiDraft = null;
      wm.rfiSaving = false;
      wm.rfiDraftClearPending = true;
      const box = e.target.closest('dialog');
      if (box?.open) box.close(); else wm.rfiDraftClearPending = false;
      notify('RFI / Submittal saved.');
      wmLoadAll();
    } catch (err) {
      if (session !== state.session || state.wm !== wm) return;
      wm.rfiSaving = false;
      wmSetRfiFormDisabled(false);
      notify(err.message, true);
    }
  } else if (e.target.id === 'wmBoqForm') {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      await api('/api/work-mgmt/boq', {
        method: 'POST',
        body: JSON.stringify({
          project_id: Number(f.get('project_id')),
          item_code: String(f.get('item_code') || '').trim(),
          description: String(f.get('description') || '').trim(),
          unit: String(f.get('unit') || 'sqft'),
          planned_qty: Number(f.get('planned_qty') || 0),
          rate_paise: Math.round(Number(f.get('rate_rupees') || 0) * 100),
        }),
      });
      e.target.closest('dialog')?.close();
      notify('BOQ item added.');
      wmLoadAll();
    } catch (err) { notify(err.message, true); }
  }
});

document.addEventListener('click', e => {
  const personBtn = e.target.closest && e.target.closest('[data-wm-person-tasks]');
  if (!personBtn) return;
  const person = personBtn.dataset.wmPersonTasks || '';
  if (typeof tpViewPrefs !== 'undefined' && tpViewPrefs.filters?.global) {
    tpViewPrefs.filters.global.assignee = person || 'all';
    tpViewPrefs.filters.global.mine = false;
  }
  switchView('tasks');
});

/* Changing a milestone, drawing, RFI or BOQ item: the fields its Add form asks for, filled with what was saved, with the
   same labels and limits. The project stays (move the work by adding it on the other project). Only what changed is
   sent. WM_EDIT lists each form's fields; a test holds it to the Add forms above so the two can't drift apart. */
const wmTax = key => (state.wm.options.taxonomy || {})[key] || [];
const WM_EDIT = {
  milestones: {list: 'milestones', what: m => `milestone ${m.title}`, url: id => `/api/work-mgmt/milestones/${id}`, fields: [
    ['title', 'Milestone', 'text', 'required maxlength="200"'],
    ['phase', 'Phase', 'select', '', () => wmTax('milestone_phases').map(p => [p, p])],
    ['start_date', 'Start date', 'date', ''],
    ['target_date', 'Target date', 'date', ''],
    ['stage_id', 'Follows stage', 'select', '', () => wmStageChoices(wmEditRecord()?.project_id)],
    ['progress_pct', 'Progress (%)', 'number', 'min="0" max="100" step="1"'],
  ]},
  drawings: {list: 'drawings', what: d => `drawing ${d.drawing_no}`, url: id => `/api/work-mgmt/drawings/${id}`, fields: [
    ['drawing_no', 'Drawing no.', 'text', 'required maxlength="80"'],
    ['title', 'Title', 'text', 'required maxlength="240"'],
    ['discipline', 'Discipline', 'select', '', () => wmTax('drawing_disciplines').map(d => [d, d])],
    ['revision', 'Revision', 'text', 'maxlength="30"'],
    ['document_id', 'Drawing file', 'select', '', () => wmDrawingFiles(wmEditRecord())],
    ['notes', 'Notes', 'text', 'maxlength="2000"'],
  ]},
  rfis: {list: 'rfis', what: r => `${r.kind === 'rfi' ? 'RFI' : 'submittal'} ${r.rfi_no}`, url: id => `/api/work-mgmt/rfis/${id}`, fields: [
    ['rfi_no', 'Ref no.', 'text', 'required maxlength="80"'],
    ['kind', 'Type', 'select', '', () => [['rfi', 'RFI'], ['submittal', 'Submittal']]],
    ['title', 'Subject', 'text', 'required maxlength="240"'],
    ['question', 'Question', 'textarea', 'rows="3" maxlength="4000"'],
    ['answer_by_id', 'Who answers', 'select', '', () => [['0', 'Nobody yet'], ...(state.wm.options.people || []).filter(p => p.role !== 'viewer').map(p => [String(p.id), p.name])]],
    ['due_date', 'Due date', 'date', ''],
    ['response', 'Response', 'textarea', 'rows="3" maxlength="2000"'],
  ]},
  boq: {list: 'boq', what: b => `BOQ item ${b.item_code}`, url: id => `/api/work-mgmt/boq/${id}`, fields: [
    ['item_code', 'Code', 'text', 'required maxlength="80"'],
    ['description', 'Description', 'text', 'required maxlength="240"'],
    ['unit', 'Unit', 'select', '', () => wmTax('boq_units').map(u => [u, u])],
    ['planned_qty', 'Planned qty', 'number', 'step="0.1" min="0.1" required'],
    ['rate_rupees', 'Rate (₹)', 'number', 'step="1" min="0"'],
  ]},
};

// The project's files for a drawing. The one it has now is always offered, even when it is too old for the list.
function wmDrawingFiles(d) {
  const files = (state.wm.options.documents || []).filter(x => Number(x.project_id) === Number(d?.project_id)).map(x => [String(x.id), x.name]);
  if (d?.document_id && !files.some(([id]) => id === String(d.document_id))) files.unshift([String(d.document_id), 'The file it has now']);
  return [['', d?.file_link ? 'The link it has now' : 'No file yet'], ...files];
}

// What the form shows for a saved field: rupees for the BOQ rate, the stored value otherwise.
function wmEditValue(kind, rec, name) {
  if (kind === 'boq' && name === 'rate_rupees') return String(Number(rec.rate_paise || 0) / 100);
  if (name === 'stage_id' || name === 'answer_by_id') return String(Number(rec[name] || 0));
  if (name === 'progress_pct') return String(Number(rec.progress_pct || 0));
  const v = rec[name];
  return v === null || v === undefined ? '' : String(v);
}

function wmEditRecord() {
  const ed = state.wm.edit;
  if (!ed || !WM_EDIT[ed.kind]) return null;
  return (state.wm[WM_EDIT[ed.kind].list] || []).find(x => Number(x.id) === Number(ed.id)) || null;
}

function wmEditButton(kind, rec) {
  return WM_CAN_WRITE() ? ` <button type="button" class="btn btn-secondary btn-sm" data-wm-edit="${esc(kind)}:${Number(rec.id)}">Change</button>` : '';
}

function wmEditPanel(kinds) {
  const ed = state.wm.edit;
  if (!ed || !kinds.includes(ed.kind)) return '';
  const rec = wmEditRecord();
  if (!rec) return '';
  const spec = WM_EDIT[ed.kind];
  const fields = spec.fields.map(([name, label, type, attrs, opts]) => {
    const id = `wmEdit-${name}`;
    const value = wmEditValue(ed.kind, rec, name);
    const control = type === 'select'
      ? `<select class="form-input" id="${id}" name="${name}">${(opts ? opts() : []).map(([v, t]) => `<option value="${esc(v)}"${v === value ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select>`
      : type === 'textarea' ? `<textarea class="form-input" id="${id}" name="${name}" ${attrs}>${esc(value)}</textarea>`
      : `<input class="form-input" id="${id}" name="${name}" type="${type}" value="${esc(value)}" ${attrs}>`;
    return `<div class="field"><label for="${id}">${esc(label)}</label>${control}</div>`;
  }).join('');
  return `<section class="panel section-gap">
      <div class="panel-head"><h2>Change ${esc(spec.what(rec))}</h2><span class="muted">${esc(rec.project_name || '')}</span></div>
      <div class="panel-body">
        <form id="wmEditForm" class="form-grid" data-kind="${esc(ed.kind)}" data-id="${Number(rec.id)}">${fields}
          <div class="field"><button class="btn btn-primary" type="submit">Save changes</button>
            <button class="btn btn-secondary" type="button" data-wm-edit-cancel>Cancel</button></div>
        </form>
      </div>
    </section>`;
}

/* The changed fields of the edit form, in the shape the server takes; throws a plain message when nothing changed. */
function wmEditChanges(kind, rec, values) {
  const body = {};
  for (const [name, , type] of WM_EDIT[kind].fields) {
    if (!(name in values)) continue;
    const raw = String(values[name] ?? '').trim();
    if (raw === wmEditValue(kind, rec, name)) continue;
    if (name === 'rate_rupees') {
      const rupees = Number(raw || 0);
      if (!Number.isFinite(rupees) || rupees < 0) throw new Error('Enter the rate in rupees, 0 or more.');
      body.rate_paise = Math.round(rupees * 100);
    } else if (type === 'number') {
      const n = Number(raw);
      if (!raw || !Number.isFinite(n)) throw new Error('Enter a number.');
      body[name] = name === 'progress_pct' ? Math.round(n) : n;
    } else if (name === 'document_id') Object.assign(body, raw ? {document_id: Number(raw)} : {file_link: ''});
    else if (type === 'date') body[name] = raw;   // "" clears the date
    else body[name] = raw;
  }
  if (!Object.keys(body).length) throw new Error('Nothing is changed yet. Change a field first.');
  return body;
}

document.addEventListener('click', e => {
  const open = e.target.closest?.('[data-wm-edit]');
  if (open) {
    const [kind, id] = open.dataset.wmEdit.split(':');
    state.wm.edit = {kind, id: Number(id)};
    render();
    document.getElementById('wmEditForm')?.scrollIntoView?.({block: 'start'});
    if (kind === 'drawings') wmFreshFiles();
    return;
  }
  if (e.target.closest?.('[data-wm-edit-cancel]')) { state.wm.edit = null; render(); }
});

document.addEventListener('submit', async e => {
  if (e.target.id !== 'wmEditForm') return;
  e.preventDefault();
  const kind = e.target.dataset.kind;
  const rec = wmEditRecord();
  if (!rec || !WM_EDIT[kind]) return;
  try {
    const body = wmEditChanges(kind, rec, Object.fromEntries(new FormData(e.target)));
    await api(WM_EDIT[kind].url(Number(rec.id)), {method: 'PATCH', body: JSON.stringify(body)});
    state.wm.edit = null;
    notify('Changes saved.');
    wmLoadAll();
  } catch (err) { notify(err.message, true); }
});

// Approval previews use the register's own field labels, never model-authored HTML or local draft values.
function wmPreviewControl(item, ticket) {
  if (item.item_type !== 'work_hub_change' || !['pending','approved'].includes(item.status)
      || !item.review_fingerprint || (item.revision && item.revision.status !== 'open')) return '';
  const label = {milestones:'schedule', drawings:'drawing revision', rfis:'RFI or submittal', boq:'BOQ quantities'}[item.after?.register];
  if (!label) return '';
  return `<details class="wm-preview" data-wm-preview="${Number(item.id)}" data-ticket="${Number(ticket)}" data-fingerprint="${esc(item.review_fingerprint)}">
    <summary>Preview ${esc(label)}</summary><div class="wm-preview-body" aria-live="polite"></div></details>`;
}

function wmPreviewTimeline(saved, proposed, dependencies = []) {
  const rows = [saved, proposed].filter(Boolean);
  const stamp = date => date ? Date.parse(date + 'T00:00:00Z') : NaN;
  const points = [...rows.flatMap(row => [stamp(row.start_date), stamp(row.target_date)]),
    ...dependencies.map(row => stamp(row.target_date))].filter(Number.isFinite);
  if (!points.length) return '<p>No scheduled dates.</p>';
  const first = Math.min(...points), span = Math.max(...points) - first;
  const pos = date => span ? Math.round(27 * (stamp(date) - first) / span) : 0;
  const linked = dependencies.filter(d => Number.isFinite(stamp(d.target_date)));
  const lanes = [...linked.filter(d => d.relation === 'predecessor'), ...rows,
    ...linked.filter(d => d.relation === 'successor')];
  return lanes.map(row => {
    const start = row.start_date || row.target_date, end = row.target_date || row.start_date;
    const cells = Array.from({length:28}, (_, i) => {
      const fill = start && i >= pos(start) && i <= pos(end);
      return fill ? '<i class="wm-on"></i>' : '<i></i>';
    }).join('');
    const label = row === saved ? 'Saved' : row === proposed ? 'Proposed' : 'Linked #' + Number(row.id);
    return `<div class="wm-range" data-lane="${row === proposed ? 'draft' : 'saved'}"><b>${label}</b>
      <span>${row.relation ? '' : esc(wmDay(row.start_date)) + ' → '}${esc(wmDay(row.target_date))}</span>
      <div aria-hidden="true">${cells}</div></div>`;
  }).join('');
}

function wmPreviewGraphic(data) {
  const {saved, proposed, register} = data;
  const rows = [saved, proposed].filter(Boolean);
  const title = proposed.title || proposed.description;
  const labels = Object.fromEntries(WM_EDIT[register].fields.map(([key, label]) => [key, label]));
  Object.assign(labels, {status:'Status', document_id:'Drawing file', send_for_revision:'Send for revision',
    revision_assignee_id:'Revision assignee', depends_on_id:'Predecessor'});
  const format = (key, value) => {
    if (value == null || value === '') return '—';
    if (typeof value === 'boolean') return value ? 'Yes' : 'No';
    if (key === 'status') return esc(wmWord(value));
    if (key === 'document_id' && Number.isSafeInteger(value) && value > 0)
      return `<a target="_blank" rel="noopener noreferrer" href="/api/documents/${value}/file">Open file #${value}</a>`;
    return esc(String(value));
  };
  const changes = Object.keys(proposed).filter(k => saved ? saved[k] !== proposed[k] : proposed[k] != null && proposed[k] !== '');
  const diff = changes.map(k => `<div><dt>${esc(labels[k] || k.replaceAll('_', ' '))}</dt>
    <dd>${saved ? `<del>${format(k, saved[k])}</del> → ` : ''}<ins>${format(k, proposed[k])}</ins></dd></div>`).join('');
  let visual = '';
  if (register === 'milestones') {
    visual = wmPreviewTimeline(saved, proposed, data.dependencies);
    if (data.dependencies?.length) visual += '<h4>Linked milestones · unchanged</h4>' + data.dependencies.map(d =>
      `<p>${d.relation === 'predecessor' ? 'Depends on' : 'Followed by'} · #${Number(d.id)} ${esc(d.title)} · ${esc(wmDay(d.target_date))}</p>`).join('');
  }
  if (register === 'boq' || register === 'milestones') {
    visual += rows.map(row => {
      const qty = register === 'boq';
      const max = qty ? row.planned_qty : 100, value = qty ? row.completed_qty : row.progress_pct;
      const amount = qty ? String(value) + ' / ' + String(max) + ' ' + row.unit : String(value) + '%';
      return `<div class="wm-measure"><span>${row === saved ? 'Saved' : 'Proposed'} · ${esc(amount)}</span>
        <progress aria-label="${row === saved ? 'Saved' : 'Proposed'} progress" max="${Number(max)}" value="${Math.min(value,max)}"></progress></div>`;
    }).join('');
  } else {
    visual = '<div class="wm-proof">' + rows.map(row => {
      const drawing = register === 'drawings';
      return `<div><small>${row === saved ? 'Saved' : 'Proposed'}</small>
        <strong>${esc(drawing ? row.drawing_no : row.rfi_no)}</strong>
        <b>${esc(drawing ? row.revision : wmDay(row.due_date))}</b>
        <span>${esc(wmWord(row.status))}</span>
        ${drawing && row.document_id ? format('document_id', row.document_id) : ''}</div>`;
    }).join('') + '</div>';
  }
  return `<p>${esc(data.project)} · ${saved ? 'Record #' + Number(data.record_id) : 'New entry'}</p>
    <h4>${esc(title)}</h4>${visual}<dl>${diff}</dl><p>Preview only. Nothing has been saved.</p>`;
}

const wmPreviewRequests = new WeakMap();
async function wmLoadPreview(panel) {
  const body = panel.querySelector('.wm-preview-body');
  const token = {}, session = state.session, username = state.user?.username;
  wmPreviewRequests.set(panel, token);
  body.textContent = panel.open ? 'Checking the current record…' : '';
  if (!panel.open) return;
  const {ticket, wmPreview, fingerprint} = panel.dataset;
  const current = () => panel.open && panel.isConnected && wmPreviewRequests.get(panel) === token &&
    session === state.session && username === state.user?.username;
  try {
    const data = await api('/api/tickets/' + Number(ticket) + '?preview_item=' + Number(wmPreview), {cache:'no-store'});
    if (!current()) return;
    if (data.item_id !== Number(wmPreview) || data.fingerprint !== fingerprint) {
      body.textContent = 'This draft changed. Reopen the ticket to review the latest version.';
      return;
    }
    body.innerHTML = wmPreviewGraphic(data);
  } catch (error) {
    if (!current()) return;
    body.textContent = error.status === 409 ? 'This preview is out of date. Refresh the register and review the ticket.'
      : [403,404].includes(error.status) ? 'This preview is no longer available to you.'
      : 'Could not load the preview. Close and reopen it to retry.';
  }
}
document.addEventListener('toggle', event => {
  if (event.target.matches?.('details[data-wm-preview]')) wmLoadPreview(event.target);
}, true);
