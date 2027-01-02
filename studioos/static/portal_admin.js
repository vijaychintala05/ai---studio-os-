'use strict';
/* StudioOS "Client portal" section of a PROJECT PAGE, for staff (admin, manager, architect): what this project's client said, the files shared
   with them, the records of what was agreed, and (admin) the portal's address and contacts. Every change is a DRAFT change request that a
   person approves. Nothing a client typed is ever used as HTML: everything goes through esc(). No inline styles (strict CSP).
   Loaded after books.js and before projectpage.js, which calls paProjectPanel(). */

const paFresh = () => ({status: null, inbox: null, tab: 'chat', chat: null, deliverables: null, documents: null, records: null, setup: null,
  picked: [], draft: null, form: '', formId: 0, busy: false, loading: false, focus: false});
Object.assign(state, {pa: {pid: null, ...paFresh()}});

const PA_ROLES = ['admin', 'manager', 'architect'];
const PA_KINDS = ['Drawing', 'Render', 'Material selection', 'Report', 'Other'];
// "13 Dec 2026, 8:14 pm": the day and the minute, without seconds.
const paWhen = iso => { const d = new Date(iso); return iso && !Number.isNaN(d.getTime()) ? d.toLocaleString('en-IN', {day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: (typeof studioZone === 'function' ? studioZone() : undefined)}).replace('Sept','Sep') : ''; };
const paCount = (n, one, many) => `${Number(n)} ${Number(n) === 1 ? one : many}`;
const paSize = n => (n < 1048576 ? Math.max(1, Math.round(n / 1024)) + ' KB' : (n / 1048576).toFixed(1) + ' MB');
const paOpts = (items, sel) => items.map(x => `<option value="${esc(x.value ?? x)}"${String(x.value ?? x) === String(sel ?? '') ? ' selected' : ''}>${esc(x.label ?? x)}</option>`).join('');

/* Re-draw the project page without jumping back to the top of it. */
function paDraw() { const y = window.scrollY; render(); window.scrollTo(0, y); }

async function paLoad(pid) {
  const a = state.pa;
  a.loading = true;
  try {
    const [status, inbox, chat] = await Promise.all([api(`/api/portal/${pid}/status`), api(`/api/portal/${pid}/inbox`),
      a.tab === 'chat' ? api(`/api/portal/${pid}/chat`) : null]);
    if (a.pid !== pid) return;
    a.status = status; a.inbox = inbox;
    if (a.draft) {
      const now = await api(`/api/tickets/${Number(a.draft.ticket_id)}`).catch(() => null);
      if (now && a.draft && now.id === a.draft.ticket_id && ['committed', 'reversed', 'rejected'].includes(now.status)) a.draft = null;      // decided in the Inbox meanwhile
    }
    if (chat) a.chat = chat.messages;
    if (a.tab === 'files' || a.tab === 'records') {
      const [shared, held] = await Promise.all([api(`/api/portal/${pid}/deliverables`), api(`/api/portal/${pid}/documents`)]);
      a.deliverables = shared.deliverables; a.documents = held.documents; a.others = held.others || [];
    }
    // What the client answered, kept with the files; only the owner and managers may read it.
    if (a.tab === 'files' && roleIn('CLIENT_LINK_ROLES')) a.decisions = (await api(`/api/portal/${pid}/decisions`)).decisions;
    if (a.tab === 'records') a.records = await api(`/api/portal/${pid}/conversations`);
    if (a.tab === 'setup') a.setup = await api(`/api/portal/${pid}`);
  } catch (e) {
    if (a.pid === pid) { a.status = a.status || {portal: null, domain_set: false, contacts: 0, error: true}; notify(e.message, true); }
  } finally { if (a.pid === pid) { a.loading = false; a.busy = false; paDraw(); } }
}
function paReload() { state.pa.busy = true; return paLoad(state.pa.pid); }

/* Called by Home: open that project's page at its Client portal. */
function paFocus(pid, tab) {
  state.pa = {pid, ...paFresh(), tab: tab === 'files' ? 'files' : 'chat', focus: true};
  openProject(pid, 'files');      // the portal sits on the project's Files & Portal page
}

function paDraftBanner() {
  const d = state.pa.draft;
  if (!d) return '';
  return `<div class="notice"><span><strong>Saved as a draft change request #${Number(d.ticket_id)}.</strong> Nothing changes for the client until it is approved.</span>
    ${d.can_approve === true ? `<button type="button" class="btn btn-primary btn-sm" data-pa="approve" data-id="${Number(d.ticket_id)}">Approve now</button>` : ''}
    <button type="button" class="btn btn-secondary btn-sm" data-view="${isApprover() ? 'approvals' : 'tickets'}">Open change requests</button>
    <button type="button" class="btn btn-secondary btn-sm" data-pa="dismiss">Dismiss</button></div>`;
}

function paTabs() {
  const a = state.pa, tabs = [['chat', 'Messages'], ['files', 'Files'], ['records', 'What was agreed']]
    .concat(isAdmin() ? [['setup', 'Setup']] : state.user?.role === 'manager' ? [['setup', 'Sign-in links']] : []);
  return `<div class="tabs" role="tablist">${tabs.map(([k, l]) => `<button type="button" role="tab" class="pa-tab${a.tab === k ? ' active' : ''}" aria-selected="${a.tab === k}" data-pa="tab" data-tab="${k}">${l}</button>`).join('')}</div>`;
}

/* ---------- messages ---------- */
function paChat() {
  const a = state.pa, msgs = a.chat || [];
  const list = msgs.map(m => `<li class="pa-msg ${m.from === 'client' ? 'pa-client' : 'pa-staff'}">
    <label><input type="checkbox" data-pa="pick" data-id="${Number(m.id)}"${a.picked.includes(m.id) ? ' checked' : ''} aria-label="Select this message for a record">
    <strong>${esc(m.from === 'client' ? m.author + ' (client)' : m.author)}</strong> <span class="muted">${esc(paWhen(m.at))}</span></label><div>${esc(m.body)}</div></li>`).join('');
  const n = a.picked.length;
  return `<p class="muted">Clients see this thread. Internal talk stays in <button type="button" class="cx-link" data-pp="tab" data-tab="chat">Team chat</button>, which clients never see. Tick messages to write up what was agreed.</p>
    ${list ? `<ul class="pa-thread">${list}</ul>` : '<p class="muted">No messages yet.</p>'}
    <form data-pa-form="reply" class="section-gap"><label class="w-sub" for="paReply">Reply to the client</label>
      <textarea id="paReply" name="body" class="form-input" rows="2" maxlength="2000" required></textarea>
      <div class="mt-17"><button type="submit" class="btn btn-primary">Send</button> <button type="button" class="btn btn-secondary" data-pa="refresh">Refresh</button></div></form>
    <div class="section-gap"><button type="button" class="btn btn-secondary" data-pa="start-record"${n ? '' : ' disabled'}>Write up ${n} selected message${n === 1 ? '' : 's'}</button></div>
    ${a.form === 'record' ? paNotReady() || paRecordForm() : ''}`;
}
function paRecordForm() {
  return `<form data-pa-form="record" class="pa-box"><div class="panel-title">New record of what was agreed</div>
    <p class="muted">The record and each checklist line will point to the ${paCount(state.pa.picked.length, 'message', 'messages')} you ticked, as proof.</p>
    <label class="w-sub" for="paRt">Title</label><input id="paRt" name="title" class="form-input" maxlength="150" required>
    <label class="w-sub" for="paRs">Summary of what was agreed</label><textarea id="paRs" name="summary" class="form-input" rows="4" maxlength="4000" required></textarea>
    <label class="w-sub" for="paRa">Checklist (one item per line)</label><textarea id="paRa" name="actions" class="form-input" rows="4" placeholder="Send revised kitchen layout&#10;Client: pay the advance"></textarea><p class="muted">Start a line with “Client:” when the client does it. They then see “You do this”.</p>
    <label class="pa-check"><input type="checkbox" name="shared"> Show this record to the client</label>
    <div class="mt-17"><button type="submit" class="btn btn-primary">Save as draft</button> <button type="button" class="btn btn-secondary" data-pa="cancel-form">Cancel</button></div></form>`;
}

/* ---------- files ---------- */
function paFileForm(d) {
  const a = state.pa, docs = a.documents || [];
  const pick = docs.map(x => ({value: x.id, label: `${x.name} (${paSize(x.size_bytes)})`}));
  const id = d ? Number(d.id) : 0;
  return `<form data-pa-form="${d ? 'file-edit' : 'file-add'}" data-id="${id}" class="pa-box">
    <label class="w-sub" for="paFt${id}">Title the client sees</label><input id="paFt${id}" name="title" class="form-input" maxlength="300" required value="${esc(d?.title || '')}">
    <label class="w-sub" for="paFk${id}">Kind</label><select id="paFk${id}" name="kind" class="form-input">${paOpts(PA_KINDS, d?.kind)}</select>
    <label class="w-sub" for="paFf${id}">File</label>${pick.length ? `<select id="paFf${id}" name="file" class="form-input">${paOpts(pick, d?.file?.id)}</select>` : '<p class="muted">No file on this project can be shared yet.</p>'}
    ${paOthers()}
    <label class="w-sub" for="paFr${id}">Release</label><select id="paFr${id}" name="release" class="form-input">${paOpts(['Draft', 'Final', 'Superseded'], d?.release || 'Draft')}</select>
    <label class="pa-check"><input type="checkbox" name="shared"${d?.shared_with_client ? ' checked' : ''}> Share with the client (they see it only when also Final)</label>
    <label class="pa-check"><input type="checkbox" name="needs"${d?.needs_client_approval ? ' checked' : ''}> Ask the client to approve it</label>
    <label class="w-sub" for="paFn${id}">Short note for the client (optional)</label><textarea id="paFn${id}" name="note" class="form-input" rows="2" maxlength="4000">${esc(d?.note_for_client || '')}</textarea>
    <div class="mt-17"><button type="submit" class="btn btn-primary"${pick.length ? '' : ' disabled'}>Save as draft</button> <button type="button" class="btn btn-secondary" data-pa="cancel-form">Cancel</button></div></form>`;
}
// Files the project lists but StudioOS holds no copy of: say why they are not in the choice above, and where to add one.
function paOthers() {
  const names = state.pa.others || [];
  const why = names.length ? `${names.slice(0, 5).map(n => `<strong>${esc(n)}</strong>`).join(', ')}${names.length > 5 ? ` and ${names.length - 5} more` : ''} can’t be chosen: StudioOS knows where ${names.length === 1 ? 'it is' : 'they are'} but holds no copy to give a client. ` : '';
  return `<p class="muted">${why}${why ? 'To share one' : 'To add a file'}, upload it to Files to sort, choose this project and approve it. <button type="button" class="cx-link" data-view="inbox">Upload a file</button></p>`;
}
function paFiles() {
  const a = state.pa, items = a.deliverables;
  if (!items) return '<div class="loading">Loading…</div>';
  const rows = items.map(d => {
    const ap = d.approval ? `<span class="tag ${d.approval.state === 'approved' ? 'good' : d.approval.state === 'pending' && !d.client_sees ? 'gray' : 'warn'}">${esc({approved: 'Client approved', changes_requested: 'Client asked for changes', pending: d.client_sees ? 'Waiting for the client' : 'Client will be asked once they can see it'}[d.approval.state] || d.approval.state)}</span>
      ${d.approval.comment ? `<span class="muted">“${esc(d.approval.comment)}”</span>` : ''}${d.approval.earlier_version ? ' <span class="muted">(changed since their last answer)</span>' : ''}` : '';
    return `<li class="pa-item"><div><strong>${esc(d.title)}</strong> <span class="tag gray">${esc(d.kind)}</span> <span class="tag ${d.release === 'Final' ? 'good' : 'gray'}">${esc(d.release)}</span>
      <span class="tag ${d.client_sees ? 'good' : 'gray'}">${d.client_sees ? 'Client can see it' : 'Hidden from client'}</span>${d.client_sees || !d.file ? '' : ` <span class="muted">${d.release !== 'Final' && !d.shared_with_client ? 'Set it to Final and share it' : d.release !== 'Final' ? 'Set it to Final' : 'Tick Share with the client'} to show it.</span>`}</div>
      <div class="muted">${d.file ? esc(d.file.name) : 'File missing'}${d.note_for_client ? ' · ' + esc(d.note_for_client) : ''}</div><div>${ap}</div>
      <button type="button" class="btn btn-secondary btn-sm" data-pa="edit-file" data-id="${Number(d.id)}">Edit</button>
      ${a.form === 'file-edit' && a.formId === d.id ? paFileForm(d) : ''}</li>`;
  }).join('');
  const adding = a.form === 'file-add' && !paNotReady();
  return `<p class="muted">A client sees a file only when it is Final and shared. Every change is a draft a person approves.</p>
    ${paNotReady() || '<div><button type="button" class="btn btn-primary btn-sm" data-pa="add-file">Add a file</button></div>'}
    ${adding ? paFileForm(null) : ''}${rows ? `<ul class="pa-list section-gap">${rows}</ul>` : '<p class="muted">Nothing shared yet.</p>'}${paDecisions()}`;
}

// Sharing files and writing up what was agreed are switched on once for the studio, by the owner.
function paNotReady() {
  if (state.pa.status?.files_ready !== false) return '';
  return `<div class="notice warn"><span><strong>Sharing files with clients is not switched on yet.</strong> ${isAdmin() ? 'You do this once, for every project.' : 'Ask the owner to switch it on here.'}</span>
    ${isAdmin() ? '<button type="button" class="btn btn-primary btn-sm" data-pa="files-on">Switch on file sharing</button>' : ''}</div>`;
}
async function paFilesOn(pid) {
  const r = await paPost(`/api/portal/${pid}/files-on`);
  if (!r.ready) await paPost(`/api/tickets/${Number(r.ticket_id)}/approve-and-save`);
  state.pa.status = null;
}

// The client's address with what you do with it: open it, copy it, or copy a message to send.
const paUrl = portal => `https://${portal.address}`;
function paAddress(portal) {
  if (!portal) return 'Not set up for this project yet.';
  if (!portal.address) return `Clients open <strong>${esc(portal.slug)}</strong> (${portal.enabled ? 'on' : 'off'}).`;
  return `Clients open <a href="${esc(paUrl(portal))}" target="_blank" rel="noopener"><strong>${esc(portal.address)}</strong></a> (${portal.enabled ? 'on' : 'off'}).
    <span class="row-actions"><a class="btn btn-secondary btn-sm" href="${esc(paUrl(portal))}" target="_blank" rel="noopener">Open</a>
    <button type="button" class="btn btn-secondary btn-sm" data-pa="copy-address">Copy address</button>
    <button type="button" class="btn btn-secondary btn-sm" data-pa="copy-message">Copy a message for the client</button></span>`;
}
async function paCopy(text, done) {
  try { await navigator.clipboard.writeText(text); notify(done); } catch (_) { notify('Could not copy. Select the address and copy it.', true); }
}

function paDecisions() {
  const list = state.pa.decisions;
  if (!list) return '';
  const items = list.map(x => `<li class="pa-item"><span class="tag ${x.decision === 'approved' ? 'good' : 'warn'}">${x.decision === 'approved' ? 'Approved' : 'Asked for changes'}</span> <strong>${esc(x.deliverable || 'File')}</strong> (version ${Number(x.version)})
    <div class="muted">${esc(x.by)} · ${esc(paWhen(x.at))}</div>${x.comment ? `<div>“${esc(x.comment)}”</div>` : ''}</li>`).join('');
  return `<div class="w-sub section-gap">Client decisions</div>${items ? `<ul class="pa-list">${items}</ul>` : '<p class="muted">The client has not answered anything yet.</p>'}`;
}

function paItemForm(rec) {
  return `<form data-pa-form="add-items" data-id="${Number(rec.id)}" class="pa-box">
    <label class="w-sub" for="paNi${rec.id}">New checklist items, one per line</label><textarea id="paNi${rec.id}" name="actions" class="form-input" rows="3" required></textarea>
    <div class="mt-17"><button type="submit" class="btn btn-primary">Save as draft</button> <button type="button" class="btn btn-secondary" data-pa="cancel-form">Cancel</button></div></form>`;
}

/* ---------- what was agreed ---------- */
function paActionForm(act) {
  const a = state.pa, docs = (a.documents || []).map(x => ({value: x.id, label: x.name})), dels = (a.deliverables || []).map(x => ({value: x.id, label: x.title}));
  return `<form data-pa-form="action-edit" data-id="${Number(act.id)}" class="pa-box">
    <label class="w-sub" for="paAt${act.id}">What needs doing</label><input id="paAt${act.id}" name="text" class="form-input" maxlength="500" required value="${esc(act.text)}">
    <label class="w-sub" for="paAp${act.id}">Done?</label><select id="paAp${act.id}" name="progress" class="form-input">${paOpts(['Open', 'Done'], act.state)}</select>
    <label class="w-sub" for="paAn${act.id}">What was done (the client sees this)</label><textarea id="paAn${act.id}" name="note" class="form-input" rows="2" maxlength="4000">${esc(act.note)}</textarea>
    <label class="w-sub" for="paAf${act.id}">Uploaded file that shows it was done</label><select id="paAf${act.id}" name="file" class="form-input"><option value="keep">Keep as it is${act.file ? ' (' + esc(act.file.name) + ')' : ''}</option><option value="">None</option>${paOpts(docs, '')}</select>
    <label class="w-sub" for="paAd${act.id}">Client file that addresses it</label><select id="paAd${act.id}" name="deliverable" class="form-input"><option value="">None</option>${paOpts(dels, act.deliverable?.id)}</select>
    <div class="mt-17"><button type="submit" class="btn btn-primary">Save as draft</button> <button type="button" class="btn btn-secondary" data-pa="cancel-form">Cancel</button></div></form>`;
}
function paRecordEditForm(rec) {
  return `<form data-pa-form="record-edit" data-id="${Number(rec.id)}" class="pa-box">
    <label class="w-sub" for="paEt${rec.id}">Title</label><input id="paEt${rec.id}" name="title" class="form-input" maxlength="150" required value="${esc(rec.title)}">
    <label class="w-sub" for="paEs${rec.id}">Summary</label><textarea id="paEs${rec.id}" name="summary" class="form-input" rows="4" maxlength="4000" required>${esc(rec.summary)}</textarea>
    <label class="pa-check"><input type="checkbox" name="shared"${rec.shared_with_client ? ' checked' : ''}> Show this record to the client</label>
    <div class="mt-17"><button type="submit" class="btn btn-primary">Save as draft</button> <button type="button" class="btn btn-secondary" data-pa="cancel-form">Cancel</button></div></form>`;
}
function paRecords() {
  const a = state.pa, r = a.records;
  if (!r) return '<div class="loading">Loading…</div>';
  const warn = paNotReady() + (r.thread_ok ? '' : '<div class="notice fail"><span><strong>The conversation thread failed its integrity check.</strong> Proof tags below show as not verified. Tell the owner.</span></div>');
  const cards = r.records.map(rec => {
    const good = rec.messages.length && rec.messages.every(m => m.verified);
    const acts = rec.actions.map(x => `<li class="pa-item"><span class="tag ${x.state === 'Done' ? 'good' : 'warn'}">${esc(x.state)}</span> ${esc(x.text)}
      <span class="muted">${x.owner ? esc(x.owner) + ' · ' : ''}${x.due_date ? 'due ' + esc(dayText(x.due_date)) : ''}</span>${x.note ? `<div>${esc(x.note)}</div>` : ''}
      ${x.file ? `<div class="muted">File: ${esc(x.file.name)}</div>` : ''}${x.deliverable ? `<div class="muted">Client file: ${esc(x.deliverable.title)}</div>` : ''}
      <button type="button" class="btn btn-secondary btn-sm" data-pa="edit-action" data-id="${Number(x.id)}">Update</button>
      ${a.form === 'action-edit' && a.formId === x.id ? paActionForm(x) : ''}</li>`).join('');
    const proof = rec.messages.map(m => `<li class="pa-msg"><strong>${esc(m.author)}</strong> <span class="muted">${esc(paWhen(m.at))} · ${m.verified ? 'verified' : 'NOT verified'}</span><div>${esc(m.body)}</div></li>`).join('');
    return `<div class="pa-box"><div class="row-between"><div><strong>${esc(rec.title)}</strong>
      <div class="muted">${esc(paWhen(rec.created))}${rec.updated ? ' · updated ' + esc(paWhen(rec.updated)) : ''} · <span class="tag ${rec.shared_with_client ? 'good' : 'gray'}">${rec.shared_with_client ? 'Client can see it' : 'Not shared'}</span></div></div>
      <button type="button" class="btn btn-secondary btn-sm" data-pa="edit-record" data-id="${Number(rec.id)}">Edit</button></div>
      ${a.form === 'record-edit' && a.formId === rec.id ? paRecordEditForm(rec) : `<p>${esc(rec.summary)}</p>`}
      ${acts ? `<ul class="pa-list">${acts}</ul>` : '<p class="muted">No checklist items.</p>'}
      ${a.form === 'add-items' && a.formId === rec.id ? paItemForm(rec) : `<button type="button" class="btn btn-secondary btn-sm" data-pa="add-items" data-id="${Number(rec.id)}">Add checklist item</button>`}
      <details><summary>Proof: ${paCount(rec.messages.length, 'message', 'messages')} ${good ? '(verified)' : '(NOT verified)'}</summary><ul class="pa-thread">${proof}</ul></details></div>`;
  }).join('');
  return warn + (cards || '<p class="muted">Nothing written up yet. Tick messages in Messages and choose “Write up”.</p>');
}

/* ---------- setup (admin) ---------- */
function paSetup() {
  const s = state.pa.setup;
  if (!s) return '<div class="loading">Loading…</div>';
  const portal = s.portal, owner = s.can_manage === true;
  const contacts = s.contacts.map(c => `<tr><td>${esc(c.name)}</td><td>${esc(c.phone)}</td><td>${esc(c.email)}</td><td>${c.active ? 'On' : 'Off'}</td>
    <td>${Number(c.passkeys) ? `${Number(c.passkeys)} passkey${Number(c.passkeys) === 1 ? '' : 's'}` : 'No passkey yet'}</td>
    <td>${owner ? `<button type="button" class="btn btn-secondary btn-sm" data-pa="edit-contact" data-id="${Number(c.id)}">Edit</button> <button type="button" class="btn btn-secondary btn-sm" data-pa="contact" data-id="${Number(c.id)}" data-on="${c.active ? '0' : '1'}">${c.active ? 'Switch off' : 'Switch on'}</button>` : ''}
    ${c.active && portal?.enabled ? `<button type="button" class="btn btn-secondary btn-sm" data-pa="contact-link" data-id="${Number(c.id)}">Sign-in link</button><button type="button" class="btn btn-secondary btn-sm" data-pa="contact-recover" data-id="${Number(c.id)}">Lost device</button>` : ''}</td></tr>`).join('');
  if (!owner) {
    return `<p class="muted">${portal ? paAddress(portal) : 'The portal is not set up for this project yet. Ask the owner.'} Give a client their one-time link in person or by phone or WhatsApp. It works once and expires in 24 hours.</p>
      ${contacts ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Name</th><th>Phone</th><th>Email</th><th>Status</th><th>Passkeys</th><th></th></tr></thead><tbody>${contacts}</tbody></table></div>` : '<p class="muted">Nobody can sign in yet. Ask the owner to add the client.</p>'}`;
  }
  return `<p class="muted">${paAddress(portal)}${s.domain_set ? '' : ' Clients can’t open their page yet: StudioOS has no web address for client pages. Whoever installed StudioOS adds it once in the server settings (STUDIOOS_PORTAL_DOMAIN, in the installation guide under Client portal). You can add people here meanwhile.'}</p>
    ${s.codes_by && !s.codes_by.email && !s.codes_by.phone && !s.passkey_only ? '<div class="notice warn"><span><strong>Clients can’t get a sign-in code yet.</strong> No email or message service is set up for it on the server (STUDIOOS_PORTAL_SENDER, in the installation guide under Client portal). Until then, use Sign-in link beside the person’s name and send it to them yourself.</span></div>' : ''}
    <form data-pa-form="portal"><label class="w-sub" for="paSlug">Address name (letters, numbers, hyphens)</label>
      <input id="paSlug" name="slug" class="form-input" maxlength="40" required value="${esc(portal?.slug || '')}">
      <label class="pa-check"><input type="checkbox" name="enabled"${!portal || portal.enabled ? ' checked' : ''}> Portal is on</label>
      <div class="mt-17"><button type="submit" class="btn btn-primary">Save</button></div></form>
    <div class="w-sub section-gap">People who can sign in</div>
    ${state.pa.form === 'contact-edit' ? paContactForm((s.contacts || []).find(c => c.id === state.pa.formId)) : ''}
    ${contacts ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Name</th><th>Phone</th><th>Email</th><th>Status</th><th>Passkeys</th><th></th></tr></thead><tbody>${contacts}</tbody></table></div>` : '<p class="muted">Nobody yet.</p>'}
    ${paContactForm(null)}`;
}
// Adding starts from the client already on the project, unless they are on the list; correcting starts from what is saved.
function paContactForm(c) {
  const s = state.pa.setup, known = s.client, id = c ? Number(c.id) : 0;
  const listed = known && (s.contacts || []).some(x => (known.phone && x.phone === known.phone) || (known.email && x.email === known.email) || x.name === known.name);
  const v = c || (known && !listed ? known : {});
  return `<form data-pa-form="${c ? 'contact-edit' : 'contact-add'}" data-id="${id}" class="pa-box"><div class="panel-title">${c ? 'Correct ' + esc(c.name) : 'Add a person'}</div>
      ${!c && v.name ? '<p class="muted">Filled in from the client on this project. Check it before you add them.</p>' : ''}
      <label class="w-sub" for="paCn${id}">Name</label><input id="paCn${id}" name="name" class="form-input" maxlength="150" required value="${esc(v.name || '')}">
      <label class="w-sub" for="paCp${id}">Phone (10 digits)</label><input id="paCp${id}" name="phone" class="form-input" inputmode="numeric" maxlength="20" value="${esc(v.phone || '')}">
      <label class="w-sub" for="paCe${id}">Email</label><input id="paCe${id}" name="email" class="form-input" type="email" maxlength="200" value="${esc(v.email || '')}">
      ${c ? '<p class="muted">Changing the phone or email signs them out. Codes then go to the new one.</p>' : ''}
      <div class="mt-17"><button type="submit" class="btn btn-primary">${c ? 'Save' : 'Add person'}</button>${c ? ' <button type="button" class="btn btn-secondary" data-pa="cancel-form">Cancel</button>' : ''}</div></form>`;
}

/* ---------- the section itself (called by the project page) ---------- */
function paProjectPanel(pid) {
  if (!PA_ROLES.includes(state.user?.role)) return '';
  const a = state.pa;
  if (a.pid !== pid) state.pa = Object.assign({pid}, paFresh());
  if (!state.pa.status && !state.pa.loading) { state.pa.loading = true; Promise.resolve().then(() => paLoad(pid)); }
  const x = state.pa;
  if (x.focus && x.status) { x.focus = false; window.setTimeout(() => document.getElementById('pp-portal')?.scrollIntoView({block: 'start'}), 0); }
  let inner;
  if (!x.status) inner = '<div class="loading">Loading…</div>';
  else if (!x.status.portal && x.tab !== 'setup') {
    inner = `<div class="notice warn"><span>The portal is not set up for this project.${isAdmin() ? '' : ' Ask the owner to set it up.'}</span>${isAdmin() ? '<button type="button" class="btn btn-secondary btn-sm" data-pa="tab" data-tab="setup">Set it up</button>' : ''}</div>`;
  } else inner = ({chat: paChat, files: paFiles, records: paRecords, setup: paSetup}[x.tab] || paChat)();
  const unread = Number(x.inbox?.unread || 0);
  const news = (x.inbox?.items || []).filter(i => i.unread).slice(0, 5).map(i => `<li><span class="tag warn">new</span> <span class="pa-news">${esc(i.summary)}</span> <span class="muted">${esc(paWhen(i.at))}</span></li>`).join('');
  const sub = x.status?.portal ? `Clients open ${esc(x.status.portal.address || x.status.portal.slug)} · ${x.status.contacts ? paCount(x.status.contacts, 'person', 'people') : 'nobody'} can sign in${x.status.contacts ? '' : ' yet'}` : 'What this project\'s client sees, and what they say.';
  return `<section class="panel section-gap" id="pp-portal"><div class="panel-head"><div><div class="panel-title">Client portal</div><div class="panel-sub">${sub}</div></div>
    ${unread ? `<button type="button" class="btn btn-secondary btn-sm" data-pa="seen">${unread} new · Mark as read</button>` : ''}</div>
    <div class="panel-body">${paDraftBanner()}${news ? `<ul class="rs-history">${news}</ul>` : ''}${x.status ? paTabs() : ''}${inner}</div></section>`;
}

/* ---------- actions ---------- */
async function paPost(path, data, method = 'POST') { return api(path, {method, body: JSON.stringify(data || {})}); }
async function paDrafted(r) {
  const a = state.pa;
  const pid = a.pid;
  a.draft = {...r, can_approve: false};
  a.form = '';
  a.picked = [];
  a.records = null;
  try {
    const ticket = await api(`/api/tickets/${Number(r.ticket_id)}`);
    if (state.pa !== a || a.pid !== pid || a.draft?.ticket_id !== r.ticket_id) return;
    a.draft.can_approve = ticket.can_approve === true;
  } catch (_) {
    // The draft already exists. Leave it available in change requests.
  }
  if (state.pa === a && a.pid === pid) return paReload();
}

async function paSubmit(form) {
  if (state.pa.busy) return;
  state.pa.busy = true;
  const f = new FormData(form), kind = form.dataset.paForm, id = Number(form.dataset.id || 0), pid = state.pa.pid, g = k => String(f.get(k) || '').trim();
  const blank = v => (v === '' ? null : Number(v));
  try {
    if (kind === 'reply') { await paPost(`/api/portal/${pid}/chat`, {body: g('body')});
      if (state.pa.inbox?.unread) await paPost(`/api/portal/${pid}/inbox/seen?only=messages`).catch(() => {});      // whoever replies has read the messages; an answer on a file is still news
      await paReload(); return; }
    if (kind === 'record') {
      const actions = g('actions').split('\n').map(x => x.trim()).filter(Boolean).map(text => ({text, message_ids: state.pa.picked}));
      await paDrafted(await paPost(`/api/portal/${pid}/conversation-records`, {title: g('title'), summary: g('summary'), message_ids: state.pa.picked, shared_with_client: f.get('shared') === 'on', actions}));
    } else if (kind === 'file-add' || kind === 'file-edit') {
      const body = {title: g('title'), kind: g('kind'), release: g('release'), shared_with_client: f.get('shared') === 'on', needs_client_approval: f.get('needs') === 'on', note_for_client: g('note')};
      if (f.get('file')) body.file = Number(f.get('file'));
      await paDrafted(await paPost(kind === 'file-add' ? `/api/portal/${pid}/deliverables` : `/api/portal/${pid}/deliverables/${id}/edit`, body));
    } else if (kind === 'add-items') {
      // New items rest on the same messages the record already cites as proof.
      const record = state.pa.records.records.find(r => r.id === id), message_ids = (record?.messages || []).map(m => m.id).slice(0, 60);
      const actions = g('actions').split('\n').map(x => x.trim()).filter(Boolean).map(text => ({text, message_ids}));
      await paDrafted(await paPost(`/api/portal/${pid}/conversations/${id}/add-items`, {message_ids: [], actions}));
    } else if (kind === 'record-edit') {
      await paDrafted(await paPost(`/api/portal/${pid}/conversations/${id}/edit`, {title: g('title'), summary: g('summary'), shared_with_client: f.get('shared') === 'on'}));
    } else if (kind === 'action-edit') {
      const body = {text: g('text'), progress: g('progress')}, clear = [];
      if (g('note')) body.resolution_note = g('note'); else clear.push('resolution_note');
      if (g('file') === 'keep') { /* leave the file as it is */ } else if (blank(g('file')) !== null) body.resolution_file = blank(g('file')); else clear.push('resolution_file');
      if (blank(g('deliverable')) !== null) body.resolution_deliverable = blank(g('deliverable')); else clear.push('resolution_deliverable');
      await paDrafted(await paPost(`/api/portal/${pid}/conversation-actions/${id}/edit`, {...body, clear}));
    } else if (kind === 'portal') {
      await paPost(`/api/portal/${pid}`, {slug: g('slug'), enabled: f.get('enabled') === 'on'}, 'PUT');
      if (state.pa.status?.files_ready === false) await paFilesOn(pid);      // the owner sets the portal up once: sharing files comes with it
      notify('Portal saved.'); await paReload();
    } else if (kind === 'contact-edit') {
      await paPost(`/api/portal/${pid}/contacts/${id}`, {name: g('name'), phone: g('phone'), email: g('email')}, 'PATCH'); state.pa.form = ''; notify('Details saved.'); await paReload();
    } else if (kind === 'contact-add') {
      await paPost(`/api/portal/${pid}/contacts`, {name: g('name'), phone: g('phone'), email: g('email')}); notify('Person added.'); await paReload();
    }
  } catch (e) {
    notify(e.message, true);
  } finally {
    state.pa.busy = false;
  }
}

document.addEventListener('submit', e => {
  const form = e.target.closest('form[data-pa-form]');
  if (!form) return;
  e.preventDefault();
  if (!state.pa.busy) paSubmit(form);
});
document.addEventListener('change', e => {
  const pick = e.target.closest('[data-pa="pick"]');
  if (!pick) return;
  const id = Number(pick.dataset.id), set = new Set(state.pa.picked);
  if (pick.checked) set.add(id); else set.delete(id);
  state.pa.picked = [...set].sort((x, y) => x - y); paDraw();
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-pa]');
  if (!b || b.dataset.pa === 'pick' || state.pa.busy) return;
  const a = state.pa, act = b.dataset.pa, id = Number(b.dataset.id || 0);
  if (act === 'tab') { a.tab = b.dataset.tab; a.form = ''; a.picked = []; a.records = a.setup = a.deliverables = null; await paReload(); }
  else if (act === 'refresh') await paReload();
  else if (act === 'seen') { try { await paPost(`/api/portal/${a.pid}/inbox/seen`); } catch (err) { notify(err.message, true); } await paReload(); }
  else if (act === 'files-on') { try { await paFilesOn(a.pid); notify('File sharing is on.'); } catch (err) { notify(err.message, true); } await paReload(); }
  else if (act === 'copy-address' || act === 'copy-message') {
    const portal = a.setup?.portal || a.status?.portal, name = state.pp.data?.project?.name || 'your project';
    if (portal?.address) await paCopy(act === 'copy-address' ? paUrl(portal)
      : `Hello, this is your page for ${name}: ${paUrl(portal)}\nSign in with the phone number or email address you gave us. You can see the files we share, approve them and write to us there.`,
    act === 'copy-address' ? 'Address copied.' : 'Message copied. Paste it in WhatsApp or email.');
  }
  else if (act === 'dismiss') { a.draft = null; paDraw(); }
  else if (act === 'approve') {
    try { await paPost(`/api/tickets/${id}/approve-and-save`); notify('Approved and saved.'); a.draft = null; a.records = a.deliverables = null; } catch (err) { notify(err.message, true); }
    await paReload();
  }
  else if (act === 'start-record') { a.form = 'record'; paDraw(); }
  else if (act === 'add-file') { a.form = 'file-add'; a.formId = 0; paDraw(); }
  else if (act === 'edit-file') { a.form = 'file-edit'; a.formId = id; paDraw(); }
  else if (act === 'add-items') { a.form = 'add-items'; a.formId = id; paDraw(); }
  else if (act === 'edit-record') { a.form = 'record-edit'; a.formId = id; paDraw(); }
  else if (act === 'edit-contact') { a.form = 'contact-edit'; a.formId = id; paDraw(); document.getElementById('paCn' + id)?.focus(); }
  else if (act === 'edit-action') { a.form = 'action-edit'; a.formId = id; paDraw(); }
  else if (act === 'cancel-form') { a.form = ''; paDraw(); }
  else if (act === 'contact') {
    try { await paPost(`/api/portal/${a.pid}/contacts/${id}`, {active: b.dataset.on === '1'}, 'PATCH'); } catch (err) { notify(err.message, true); }
    await paReload();
  }
  else if (act === 'contact-link' || act === 'contact-recover') {
    const person = (a.setup?.contacts || []).find(c => c.id === id), recovery = act === 'contact-recover';
    if (!person) return;
    const ok = await askConfirm(recovery ? `${person.name} lost a device? This replaces ALL their passkeys when they use the link, and signs them out. Continue?`
      : `Create a one-time sign-in link for ${person.name}? Any older unused link stops working.`, recovery ? 'Create recovery link' : 'Create link');
    if (!ok) return;
    try {
      const r = await paPost(`/api/portal/${a.pid}/contacts/${id}/enrolment-link`, {reason: recovery ? 'Lost device: recovery link from the portal setup screen' : 'First passkey: link from the portal setup screen', purpose: recovery ? 'recovery' : 'first_passkey'});
      passkeyLinkDialog(person.name, r.link, r.expires_at, recovery);
      await paReload();
    } catch (err) { notify(err.message, true); }
  }
});
