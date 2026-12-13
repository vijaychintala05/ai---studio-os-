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
  sendForRevision: false,
};

async function wmLoadAll() {
  if (state.wm.loading) return;
  state.wm.loading = true;
  try {
    const qs = state.wm.dueFilter ? `?due_within_days=${encodeURIComponent(state.wm.dueFilter)}` : '';
    const [opts, ms, cap, drw, rfi, boq, tsk, lv, other] = await Promise.all([
      api('/api/work-mgmt/options'),
      api('/api/work-mgmt/milestones'),
      api('/api/work-mgmt/capacity').catch(() => ({capacity: []})),   // the capacity board is for the working team only
      api('/api/work-mgmt/drawings'),
      api('/api/work-mgmt/rfis'),
      api('/api/work-mgmt/boq'),
      api('/api/work-mgmt/tasks' + qs),
      api('/api/work-mgmt/leave'),
      api('/api/work-mgmt/other-review').catch(() => null),            // Manager and Admin only
    ]);
    state.wm.options = opts;
    state.wm.milestones = ms.milestones || [];
    state.wm.capacity = cap.capacity || [];
    state.wm.drawings = drw.drawings || [];
    state.wm.rfis = rfi.rfis || [];
    state.wm.boq = boq.boq || [];
    state.wm.tasks = tsk.tasks || [];
    state.wm.leave = lv.leave || [];
    state.wm.other = other;
    state.wm.loaded = true;
    state.wm.failed = false;
  } catch (err) {
    state.wm.failed = true;
    state.wm.loaded = true;
    notify(err.message || 'Could not load Work Management data.', true);
  } finally {
    state.wm.loading = false;
    render();
  }
}

function wmProjectOpts() {
  return (state.wm.options.projects || [])
    .map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`)
    .join('');
}

const WM_CAN_WRITE = () => ['admin', 'manager', 'architect', 'site_engineer'].includes(state.user?.role);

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

function wmPeopleOpts() {
  return '<option value="">Choose person…</option>' + (state.wm.options.people || [])
    .map(u => `<option value="${Number(u.id)}">${esc(u.name)} (${esc(wmRole(u.role))})</option>`)
    .join('');
}

function wmDrawingsTab() {
  const tax = state.wm.options.taxonomy || {};
  const discOpts = (tax.drawing_disciplines || ['Architecture', 'Structural', 'MEP', 'Interior', 'Landscape', 'Site', 'Other'])
    .map(d => `<option value="${esc(d)}">${esc(d)}</option>`).join('');
  const canWrite = ['admin', 'manager', 'architect', 'site_engineer'].includes(state.user?.role);
  const rows = (state.wm.drawings || []).map(d => `
    <tr>
      <td><strong>${esc(d.drawing_no)}</strong></td>
      <td>${esc(d.title)}<div class="muted">${esc(d.project_name)} · ${esc(d.discipline)}</div></td>
      <td>${esc(d.revision)}</td>
      <td>${WM_CAN_WRITE() && d.status !== 'revision_requested'
        ? wmStatusSelect('drawings', d.id, d.status, ['draft', 'in_review', 'approved', 'issued_gfc'])
        : `<span class="badge">${esc(wmWord(d.status))}</span>`}</td>
      <td>${d.send_for_revision ? `<strong>Yes</strong> → ${esc(d.revision_assignee_name || 'Assigned')}` : 'No'}
        ${d.file_href ? `<div><a href="${esc(d.file_href)}" target="_blank" rel="noopener noreferrer">Open tagged file</a></div>` : ''}</td>
    </tr>`).join('');

  const formHtml = canWrite ? `
    <details class="panel section-gap wm-add"${state.wm.addDrawing ? ' open' : ''}>
      <summary class="panel-head" data-wm-add>Add a drawing or send one for revision</summary>
      <div class="panel-body">
        <form id="wmDrawingForm" class="form-grid">
          <div class="field"><label for="wmDrwProj">Project</label><select class="form-input" id="wmDrwProj" name="project_id" required>${wmProjectOpts()}</select></div>
          <div class="field"><label for="wmDrwNo">Drawing no.</label><input class="form-input" id="wmDrwNo" name="drawing_no" placeholder="e.g. A-101" required></div>
          <div class="field"><label for="wmDrwTitle">Title</label><input class="form-input" id="wmDrwTitle" name="title" placeholder="Ground Floor Plan" required></div>
          <div class="field"><label for="wmDrwDisc">Discipline</label><select class="form-input" id="wmDrwDisc" name="discipline">${discOpts}</select></div>
          <div class="field"><label for="wmDrwRev">Revision</label><input class="form-input" id="wmDrwRev" name="revision" value="R0"></div>
          <div class="field">
            <label for="wmSendForRevision">
              <input type="checkbox" id="wmSendForRevision" name="send_for_revision" ${state.wm.sendForRevision ? 'checked' : ''}>
              Send for revision
            </label>
          </div>
          <div class="field" id="wmRevisionAssigneeWrap" ${state.wm.sendForRevision ? '' : 'hidden'}>
            <label for="wmRevisionAssignee">Assign revision to *</label>
            <select class="form-input" id="wmRevisionAssignee" name="revision_assignee_id" ${state.wm.sendForRevision ? 'required' : ''}>
              ${wmPeopleOpts()}
            </select>
          </div>
          <div class="field" id="wmRevisionFileWrap" ${state.wm.sendForRevision ? '' : 'hidden'}>
            <label for="wmRevisionDoc">Tag the drawing file * (pick a project document or paste a link)</label>
            <select class="form-input" id="wmRevisionDoc" name="document_id">${wmDocOpts((state.wm.options.projects || [])[0]?.id)}</select>
            <input class="form-input" id="wmRevisionLink" name="file_link" type="url" maxlength="500" placeholder="https://… link to the drawing file" aria-label="Link to the drawing file">
          </div>
          <div class="field"><label for="wmDrwNotes">Notes</label><input class="form-input" id="wmDrwNotes" name="notes" placeholder="Optional revision notes"></div>
          <div class="field"><button class="btn btn-primary" type="submit">Save drawing</button></div>
        </form>
      </div>
    </details>` : '';

  return `
    <section class="panel section-gap">
      <div class="panel-head"><h2>Drawing register</h2></div>
      <div class="panel-body">
        ${rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>No.</th><th>Drawing</th><th>Rev</th><th>Status</th><th>Sent for revision</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="muted">No drawings logged yet.</p>'}
      </div>
    </section>` + formHtml;
}

function wmMilestonesTab() {
  const tax = state.wm.options.taxonomy || {};
  const phaseOpts = (tax.milestone_phases || ['Concept', 'Design', 'GFC', 'Execution', 'Handover', 'Other'])
    .map(d => `<option value="${esc(d)}"${d === 'Design' ? ' selected' : ''}>${esc(d)}</option>`).join('');
  const canWrite = ['admin', 'manager', 'architect', 'site_engineer'].includes(state.user?.role);
  const mRows = (state.wm.milestones || []).map(m => `
    <tr>
      <td><strong>${esc(m.title)}</strong><div class="muted">${esc(m.project_name)} · ${esc(m.phase)}</div></td>
      <td>${esc(wmDay(m.start_date))} → ${esc(wmDay(m.target_date))}</td>
      <td>${WM_CAN_WRITE() ? wmStatusSelect('milestones', m.id, m.status, (state.wm.options.taxonomy || {}).milestone_statuses || ['planned', 'in_progress', 'done', 'delayed'])
        : `<span class="badge">${esc(wmWord(m.status))}</span>`}</td>
      <td>${Number(m.progress_pct)}%</td>
    </tr>`).join('');
  const cRows = (state.wm.capacity || []).map(c => `
    <tr>
      <td><button type="button" class="link-btn" data-wm-person-tasks="${esc(c.name)}"><strong>${esc(c.name)}</strong></button> <span class="muted">(${esc(wmRole(c.role))})</span></td>
      <td>${Number(c.open_tasks)}</td>
      <td>${Number(c.completed_tasks || 0)}</td>
      <td>${Number(c.overdue_tasks)}</td>
      <td>${c.overloaded ? '<span class="badge">Overloaded</span>' : 'Balanced'}</td>
    </tr>`).join('');

  const formHtml = canWrite ? `
    <section class="panel section-gap">
      <div class="panel-head"><h2>Add project milestone</h2></div>
      <div class="panel-body">
        <form id="wmMilestoneForm" class="form-grid">
          <div class="field"><label for="wmMsProj">Project</label><select class="form-input" id="wmMsProj" name="project_id" required>${wmProjectOpts()}</select></div>
          <div class="field"><label for="wmMsTitle">Milestone</label><input class="form-input" id="wmMsTitle" name="title" placeholder="Schematic Design Sign-off" required></div>
          <div class="field"><label for="wmMsPhase">Phase</label><select class="form-input" id="wmMsPhase" name="phase">${phaseOpts}</select></div>
          <div class="field"><label for="wmMsStart">Start date</label><input class="form-input" id="wmMsStart" name="start_date" type="date"></div>
          <div class="field"><label for="wmMsTarget">Target date</label><input class="form-input" id="wmMsTarget" name="target_date" type="date"></div>
          <div class="field"><button class="btn btn-primary" type="submit">Add milestone</button></div>
        </form>
      </div>
    </section>` : '';

  return formHtml + `
    <section class="panel section-gap">
      <div class="panel-head"><h2>Project Schedule & Milestones</h2></div>
      <div class="panel-body">
        ${mRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Milestone</th><th>Dates</th><th>Status</th><th>Progress</th></tr></thead><tbody>${mRows}</tbody></table></div>` : '<p class="muted">No milestones yet.</p>'}
      </div>
    </section>
    <section class="panel section-gap">
      <div class="panel-head"><h2>Team Capacity Board</h2><span class="muted">Click a person to see their tasks</span></div>
      <div class="panel-body">
        <div class="w-table-wrap"><table class="w-table"><thead><tr><th>Person</th><th>Open tasks</th><th>Completed</th><th>Overdue</th><th>Load</th></tr></thead><tbody>${cRows}</tbody></table></div>
      </div>
    </section>`;
}

function wmRfiBoqTab() {
  const canWrite = ['admin', 'manager', 'architect', 'site_engineer'].includes(state.user?.role);
  const rRows = (state.wm.rfis || []).map(r => `
    <tr><td><strong>${esc(r.rfi_no)}</strong> (${esc(r.kind.toUpperCase())})</td><td>${esc(r.title)}<div class="muted">${esc(r.project_name)}</div></td><td>${WM_CAN_WRITE() ? wmStatusSelect('rfis', r.id, r.status, (state.wm.options.taxonomy || {}).rfi_statuses || ['open', 'answered', 'approved', 'closed']) : `<span class="badge">${esc(wmWord(r.status))}</span>`}</td><td>${esc(wmDay(r.due_date))}</td></tr>`).join('');
  const bRows = (state.wm.boq || []).map(b => `
    <tr><td><strong>${esc(b.item_code)}</strong></td><td>${esc(b.description)}<div class="muted">${esc(b.project_name)}</div></td><td>${b.completed_qty} / ${b.planned_qty} ${esc(b.unit)} (${b.pct}%)${WM_CAN_WRITE() ? `<div class="wm-inline"><input class="form-input" type="number" min="0" step="0.1" value="${Number(b.completed_qty)}" data-wm-qty="${Number(b.id)}" aria-label="Completed quantity for ${esc(b.item_code)}"> <button type="button" class="btn btn-secondary btn-sm" data-wm-qty-save="${Number(b.id)}">Save</button></div>` : ''}</td><td>${esc(inr(b.rate_paise / 100))}</td></tr>`).join('');
  const forms = canWrite ? `
    <section class="panel section-gap">
      <div class="panel-head"><h2>Log RFI / Submittal</h2></div>
      <div class="panel-body">
        <form id="wmRfiForm" class="form-grid">
          <div class="field"><label for="wmRfiProj">Project</label><select class="form-input" id="wmRfiProj" name="project_id" required>${wmProjectOpts()}</select></div>
          <div class="field"><label for="wmRfiNo">Ref no.</label><input class="form-input" id="wmRfiNo" name="rfi_no" placeholder="RFI-001" required></div>
          <div class="field"><label for="wmRfiKind">Type</label><select class="form-input" id="wmRfiKind" name="kind"><option value="rfi">RFI</option><option value="submittal">Submittal</option></select></div>
          <div class="field"><label for="wmRfiTitle">Subject</label><input class="form-input" id="wmRfiTitle" name="title" required></div>
          <div class="field"><label for="wmRfiDue">Due date</label><input class="form-input" id="wmRfiDue" name="due_date" type="date"></div>
          <div class="field"><button class="btn btn-primary" type="submit">Save RFI</button></div>
        </form>
      </div>
    </section>
    <section class="panel section-gap">
      <div class="panel-head"><h2>Add BOQ Quantity Item</h2></div>
      <div class="panel-body">
        <form id="wmBoqForm" class="form-grid">
          <div class="field"><label for="wmBoqProj">Project</label><select class="form-input" id="wmBoqProj" name="project_id" required>${wmProjectOpts()}</select></div>
          <div class="field"><label for="wmBoqCode">Code</label><input class="form-input" id="wmBoqCode" name="item_code" placeholder="FLR-01" required></div>
          <div class="field"><label for="wmBoqDesc">Description</label><input class="form-input" id="wmBoqDesc" name="description" placeholder="Italian marble flooring" required></div>
          <div class="field"><label for="wmBoqUnit">Unit</label><select class="form-input" id="wmBoqUnit" name="unit">${((state.wm.options.taxonomy || {}).boq_units || ['sqft', 'rft', 'sqm', 'cum', 'bags', 'nos', 'kg', 'lot']).map(u => `<option value="${esc(u)}">${esc(u)}</option>`).join('')}</select></div>
          <div class="field"><label for="wmBoqPlan">Planned qty</label><input class="form-input" id="wmBoqPlan" name="planned_qty" type="number" step="0.1" min="0.1" required></div>
          <div class="field"><label for="wmBoqRate">Rate (₹)</label><input class="form-input" id="wmBoqRate" name="rate_rupees" type="number" step="1" min="0" value="0"></div>
          <div class="field"><button class="btn btn-primary" type="submit">Add BOQ item</button></div>
        </form>
      </div>
    </section>` : '';
  return forms + `
    <section class="panel section-gap"><div class="panel-head"><h2>RFIs & Submittals</h2></div><div class="panel-body">${rRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Ref</th><th>Subject</th><th>Status</th><th>Due</th></tr></thead><tbody>${rRows}</tbody></table></div>` : '<p class="muted">No RFIs or submittals yet.</p>'}</div></section>
    <section class="panel section-gap"><div class="panel-head"><h2>BOQ Quantity Progress</h2></div><div class="panel-body">${bRows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Code</th><th>Item</th><th>Progress</th><th>Rate</th></tr></thead><tbody>${bRows}</tbody></table></div>` : '<p class="muted">No BOQ items yet.</p>'}</div></section>`;
}

function wmTasksLeaveTab() {
  const tRows = (state.wm.tasks || []).map(t => `
    <tr><td><strong>${esc(t.title)}</strong><div class="muted">${esc(t.project_name)}</div></td><td>${esc(t.assignee || 'Unassigned')}</td><td>${esc(t.due_date ? dayText(t.due_date) : '—')}</td><td><span class="badge">${esc(statusWords(t.status))}</span></td></tr>`).join('');
  const canReview = ['admin', 'manager'].includes(state.user?.role);
  const reviewCell = l => (canReview && l.status === 'pending' && (l.user_id !== state.user?.id || state.user?.role === 'admin'))
    ? `<button type="button" class="btn btn-primary btn-sm" data-wm-leave="${Number(l.id)}:approved">Approve</button> <button type="button" class="btn btn-secondary btn-sm" data-wm-leave="${Number(l.id)}:rejected">Reject</button>` : '';
  const lRows = (state.wm.leave || []).map(l => `
    <tr><td><strong>${esc(l.user_name)}</strong> (${esc(wmWord(l.kind))})</td><td>${esc(wmDay(l.from_date))}${l.to_date && l.to_date !== l.from_date ? ' → ' + esc(wmDay(l.to_date)) : ''}</td><td>${esc(l.reason || '—')}</td><td><span class="badge">${esc(wmWord(l.status))}</span> ${reviewCell(l)}</td></tr>`).join('');
  const csvHref = '/api/work-mgmt/tasks/export.csv' + (state.wm.dueFilter ? `?due_within_days=${encodeURIComponent(state.wm.dueFilter)}` : '');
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
      <div class="panel-head"><h2>Request Leave or Holiday</h2></div>
      <div class="panel-body">
        <form id="wmLeaveForm" class="form-grid">
          <div class="field"><label for="wmLvKind">Type</label><select class="form-input" id="wmLvKind" name="kind">${((state.wm.options.taxonomy || {}).leave_kinds || ['leave', 'holiday']).map(k => `<option value="${esc(k)}">${esc(wmWord(k))}</option>`).join('')}</select></div>
          <div class="field"><label for="wmLvFrom">From</label><input class="form-input" id="wmLvFrom" name="from_date" type="date" required></div>
          <div class="field"><label for="wmLvTo">To</label><input class="form-input" id="wmLvTo" name="to_date" type="date" required></div>
          <div class="field"><label for="wmLvReason">Reason</label><input class="form-input" id="wmLvReason" name="reason" placeholder="Optional note"></div>
          <div class="field"><button class="btn btn-primary" type="submit">Submit request</button></div>
        </form>
        ${lRows ? `<div class="w-table-wrap section-gap"><table class="w-table"><thead><tr><th>Person</th><th>Dates</th><th>Reason</th><th>Status</th></tr></thead><tbody>${lRows}</tbody></table></div>` : '<p class="muted section-gap">No leave requests yet.</p>'}
      </div>
    </section>`;
}

function wmOtherReviewTab() {
  const r = state.wm.other;
  if (!r) return '';
  const lists = (r.lists || []).map(l => `
    <section class="panel section-gap"><div class="panel-head"><h2>${esc(l.list)} (${Number(l.count)})</h2></div>
    <div class="panel-body"><table class="w-table"><thead><tr><th>What it was filed as</th><th>Project</th></tr></thead><tbody>
    ${l.items.map(i => `<tr><td>${esc(i.text || '(no description)')}</td><td>${esc(i.project)}</td></tr>`).join('')}
    </tbody></table></div></section>`).join('');
  const words = (r.words || []).map(w => `<span class="badge">${esc(w.word)} · ${Number(w.count)}</span>`).join(' ');
  const hints = (r.suggestions || []).map(t => `<p>${esc(t)}</p>`).join('');
  return `<section class="panel section-gap"><div class="panel-head"><h2>Filed under Other, ${esc(r.month)}</h2></div>
    <div class="panel-body"><p class="muted">${esc(r.note)}</p>
    <p>${Number(r.total)} record${r.total === 1 ? '' : 's'} this month. ${words || 'Nothing to review.'}</p>${hints}</div></section>` + lists;
}

function workMgmtView() {
  if (!state.wm.loaded && !state.wm.loading) wmLoadAll();
  const tabs = [
    ['drawings', 'Drawings'],
    ['milestones', 'Milestones & Capacity'],
    ['rfiboq', 'RFIs & BOQ'],
    ['tasksleave', 'Tasks & Leave'],
    ...(state.wm.other ? [['otherreview', 'Other review']] : []),
  ];
  const bar = `<div class="ov-chips section-gap">${tabs.map(([k, lbl]) =>
    `<button type="button" class="ov-chip" data-wm-tab="${k}" aria-pressed="${state.wm.tab === k}">${esc(lbl)}</button>`
  ).join('')}</div>`;
  let body = '';
  if (state.wm.tab === 'drawings') body = wmDrawingsTab();
  else if (state.wm.tab === 'milestones') body = wmMilestonesTab();
  else if (state.wm.tab === 'rfiboq') body = wmRfiBoqTab();
  else if (state.wm.tab === 'otherreview') body = wmOtherReviewTab();
  else body = wmTasksLeaveTab();
  return head('Drawings and milestones', 'Drawing revisions, milestones, RFIs, quantities and leave.') + bar + body;
}

document.addEventListener('click', e => {
  const s = e.target.closest?.('[data-wm-add]');
  if (s) state.wm.addDrawing = !s.parentElement.open;      // stays open when the screen repaints
});

const _wmPrevRender = render;
render = function () {
  if (state.view !== 'workmgmt') { _wmPrevRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = workMgmtView();
  $('breadcrumb').textContent = 'Drawings and milestones';
  navRefresh();
};

document.addEventListener('change', e => {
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
    state.wm.sendForRevision = Boolean(e.target.checked);
    const wrap = $('wmRevisionAssigneeWrap');
    const sel = $('wmRevisionAssignee');
    if (wrap) wrap.hidden = !state.wm.sendForRevision;
    if (sel) sel.required = state.wm.sendForRevision;
    const fileWrap = $('wmRevisionFileWrap');
    if (fileWrap) fileWrap.hidden = !state.wm.sendForRevision;
  }
  if (e.target.id === 'wmDrwProj') {                       // the documents offered are those of the chosen project
    const docSel = $('wmRevisionDoc');
    if (docSel) docSel.innerHTML = wmDocOpts(e.target.value);
  }
});

document.addEventListener('click', e => {
  const tab = e.target.closest('[data-wm-tab]');
  if (tab) { state.wm.tab = tab.dataset.wmTab; render(); return; }
  const due = e.target.closest('[data-wm-due]');
  if (due) { state.wm.dueFilter = due.dataset.wmDue; wmLoadAll(); return; }
  const qtyBtn = e.target.closest('[data-wm-qty-save]');
  if (qtyBtn) {
    const id = Number(qtyBtn.dataset.wmQtySave);
    const input = document.querySelector(`[data-wm-qty="${id}"]`);
    api(`/api/work-mgmt/boq/${id}`, {method: 'PATCH', body: JSON.stringify({completed_qty: Number(input?.value || 0)})})
      .then(() => { notify('Progress saved.'); wmLoadAll(); })
      .catch(err => notify(err.message, true));
    return;
  }
  const review = e.target.closest('[data-wm-leave]');
  if (review) {
    const [id, status] = review.dataset.wmLeave.split(':');
    api(`/api/work-mgmt/leave/${Number(id)}`, {method: 'PATCH', body: JSON.stringify({status})})
      .then(() => { notify(status === 'approved' ? 'Leave approved.' : 'Leave rejected.'); wmLoadAll(); })
      .catch(err => notify(err.message, true));
    return;
  }
});

document.addEventListener('submit', async e => {
  if (e.target.id === 'wmDrawingForm') {
    e.preventDefault();
    const f = new FormData(e.target);
    const sendRev = Boolean($('wmSendForRevision')?.checked);
    if (sendRev && !f.get('document_id') && !String(f.get('file_link') || '').trim()) {
      notify('Tag the drawing file for the revision: pick a project document or paste a link.', true);
      return;
    }
    try {
      await api('/api/work-mgmt/drawings', {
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
      state.wm.sendForRevision = false;
      notify('Drawing saved.');
      wmLoadAll();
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
        }),
      });
      notify('Milestone added.');
      wmLoadAll();
    } catch (err) { notify(err.message, true); }
  } else if (e.target.id === 'wmRfiForm') {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      await api('/api/work-mgmt/rfis', {
        method: 'POST',
        body: JSON.stringify({
          project_id: Number(f.get('project_id')),
          rfi_no: String(f.get('rfi_no') || '').trim(),
          kind: String(f.get('kind') || 'rfi'),
          title: String(f.get('title') || '').trim(),
          due_date: String(f.get('due_date') || '') || null,
        }),
      });
      notify('RFI / Submittal saved.');
      wmLoadAll();
    } catch (err) { notify(err.message, true); }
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
      notify('BOQ item added.');
      wmLoadAll();
    } catch (err) { notify(err.message, true); }
  } else if (e.target.id === 'wmLeaveForm') {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      await api('/api/work-mgmt/leave', {
        method: 'POST',
        body: JSON.stringify({
          kind: String(f.get('kind') || 'leave'),
          from_date: String(f.get('from_date') || ''),
          to_date: String(f.get('to_date') || ''),
          reason: String(f.get('reason') || '').trim(),
        }),
      });
      notify('Leave request submitted.');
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
