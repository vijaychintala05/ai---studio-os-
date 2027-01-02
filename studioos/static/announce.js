'use strict';
/* Message everyone. The Admin writes a message under Settings, sees how it looks on a locked phone and how many people get it,
   and confirms before it goes. Everyone else sees messages kept on Home, with "Got it". Loaded after gapkit.js. */

const AN_AUDIENCE = [['all', 'Everyone'], ['role', 'One role'], ['project', 'A project team'], ['people', 'People I choose']];
const AN_EMPTY = {title: '', body: '', kind: 'all', role: '', project_id: '', user_ids: [], urgency: 'normal', send_at: '', pin_until: '', needs_ack: false};
const anDraft = () => (state.gk.ui.announce = state.gk.ui.announce || {...AN_EMPTY, user_ids: [], key: gkKey()});

/* The people a draft would reach, from the lists the server sent. The server works it out again when it sends. */
function anPeople(d, data) {
  const team = (data.projects || []).find(p => String(p.id) === String(d.project_id));
  return (data.people || []).filter(p => d.kind === 'all' || (d.kind === 'role' && p.role === d.role) ||
    (d.kind === 'project' && team && team.user_ids.includes(p.id)) || (d.kind === 'people' && d.user_ids.includes(p.id)));
}

function anReach(d, data) {
  const people = anPeople(d, data), silent = people.filter(p => !p.phone);
  if (!people.length) return 'Nobody chosen yet.';
  return `Goes to ${people.length} ${people.length === 1 ? 'person' : 'people'}.` + (silent.length
    ? ` ${silent.length === people.length ? 'None of them has' : `${silent.map(p => p.name).join(', ')} ${silent.length === 1 ? 'has' : 'have'} not`} turned on phone alerts, so they see it only when they open StudioOS.` : '');
}

function anRemember(form) {
  const d = anDraft(), v = gkValues(form);
  for (const k of ['title', 'body', 'kind', 'role', 'project_id', 'urgency', 'send_at', 'pin_until']) if (k in v) d[k] = v[k];
  d.needs_ack = v.needs_ack === 'yes';
  if (d.kind === 'people') d.user_ids = [...form.querySelectorAll('[name="user_id"]:checked')].map(x => Number(x.value));
  return d;
}

function anFormHtml(d, data) {
  const roles = [['', 'Choose a role'], ...(data.roles || []).map(r => [r, tpRoleLabel(r)])];
  const projects = [['', 'Choose a project'], ...(data.projects || []).map(p => [p.id, p.name])];
  const who = d.kind === 'role' ? gkSelect('Role', 'role', roles, d.role, 'data-gk-change="audience"')
    : d.kind === 'project' ? gkSelect('Project', 'project_id', projects, d.project_id, 'data-gk-change="audience"')
    : d.kind === 'people' ? `<fieldset class="an-people"><legend>People</legend>${(data.people || []).map(p =>
      `<label><input type="checkbox" name="user_id" value="${Number(p.id)}" data-gk-change="audience"${d.user_ids.includes(p.id) ? ' checked' : ''}> ${esc(p.name)}</label>`).join('')}</fieldset>` : '';
  return gkForm('send',
    gkSelect('Who is it for', 'kind', AN_AUDIENCE, d.kind, 'data-gk-change="audience"') + who +
    `<p class="muted" id="anReach" role="status">${esc(anReach(d, data))}</p>` +
    gkInput('Title (shows on the locked phone, so no amounts or client names)', 'title', 'required maxlength="60"', 'text', d.title) +
    `<div class="field"><label for="anBody">Message</label><textarea class="form-input" id="anBody" name="body" rows="4" maxlength="2000" required>${esc(d.body)}</textarea></div>` +
    gkSelect('How important', 'urgency', [['normal', 'Normal: waits for quiet hours to end'], ['urgent', 'Urgent: sent at once, even at night']], d.urgency) +
    gkInput('Send later (empty to send now)', 'send_at', '', 'datetime-local', d.send_at) +
    gkInput('Keep on Home until (optional)', 'pin_until', '', 'date', d.pin_until) +
    `<label class="an-check"><input type="checkbox" name="needs_ack" value="yes"${d.needs_ack ? ' checked' : ''}> Ask each person to tap “Got it”</label>` +
    `<div class="an-preview" aria-label="How it looks on a locked phone"><strong>StudioOS</strong><span id="anPreview">${esc(d.title || 'Your title')}</span></div>`,
    d.send_at ? 'Plan message' : 'Send message');
}

function anSentHtml(m) {
  const unread = m.people.filter(p => !p.read), done = m.people.length - unread.length;
  const when = {planned: 'Goes out', sent: 'Sent', recalled: 'Taken back, sent'}[m.state];
  const names = list => list.map(p => esc(p.name)).join(', ');
  const got = m.people.filter(p => p.got_it);
  return `<li class="an-sent"><strong>${esc(m.title)}</strong> ${m.urgency === 'urgent' ? pill('Urgent', 'critical') : ''}${m.state === 'recalled' ? pill('Taken back', '') : ''}` +
    `<div class="muted">${when} ${esc(time(m.send_at))} by ${esc(m.by)}</div><p>${esc(m.body)}</p>` +
    (m.state === 'sent' ? `<p>${done} of ${m.people.length} have read it.${m.needs_ack ? ` ${got.length} tapped “Got it”.` : ''}</p>` +
      (unread.length ? `<p class="muted">Not read yet: ${names(unread)}</p>` : '') : '') +
    `<div class="row-actions">${m.state === 'sent' && unread.length && !m.reminded ? gkButton('remind', 'Remind those who have not read it', `data-id="${Number(m.id)}"`) : ''}` +
    `${m.state === 'recalled' ? '' : gkButton('recall', m.state === 'planned' ? 'Cancel it' : 'Take it back', `data-id="${Number(m.id)}"`)}</div></li>`;
}

/* Who is getting phone alerts, and what to check on an Android phone that stops them. */
function anAlertState(p) {
  if (!p.devices) return 'Not turned on';
  if (p.failing) return 'Turned on, but the last alert did not get through';
  return p.last_reached ? `Last alert reached ${time(p.last_reached)}` : 'Turned on, nothing sent yet';
}

function anAlertsHtml(data) {
  if (!data.alerts_set_up) return '<p class="muted">Phone alerts are not set up on this server yet. Whoever installed StudioOS adds the alert key (Phone alerts, in the installation guide).</p>';
  const trouble = (data.people || []).filter(p => !p.devices || p.failing).length;
  return `<p>${trouble ? `${trouble} of ${data.people.length} are not getting alerts.` : 'Everyone has alerts turned on.'}</p>` +
    `<ul class="an-list">${data.people.map(p => `<li><strong>${esc(p.name)}</strong> <span class="muted">${esc(anAlertState(p))}</span></li>`).join('')}</ul>` +
    '<p><strong>Android phone not ringing?</strong> Menu names differ by phone. In the phone’s Settings, open the browser or StudioOS app, then:</p>' +
    '<ul><li>Allow notifications.</li><li>Set battery use to “Unrestricted” or “No restrictions”.</li>' +
    '<li>On Xiaomi, Redmi, Oppo, Realme or Vivo, also turn on “Auto-start”.</li></ul>' +
    '<p class="muted">On an iPhone, StudioOS must be added to the Home Screen and opened from there.</p>';
}

function anView() {
  const data = gkGet('an:all', () => api('/api/announcements'));
  const top = head('Message everyone', 'Send one message to the whole studio, a role, a project team or chosen people.');
  if (!data || data.gkError) return top + gkWait(data);
  return top + gkPanel('New message', `Up to ${data.normal_per_day} normal messages a day, so people keep reading them.`, anFormHtml(anDraft(), data)) +
    gkPanel('Phone alerts', 'Who is reachable on their phone.', anAlertsHtml(data)) +
    gkPanel('Sent messages', 'Only the Admin sees who has read a message.', data.messages.length
      ? `<ul class="an-list">${data.messages.map(anSentHtml).join('')}</ul>` : '<p class="muted">No messages yet.</p>');
}

async function anSend(form) {
  const d = anRemember(form), data = state.gk.data['an:all']?.value || {}, count = anPeople(d, data).length;
  if (!count) throw new Error('Choose who the message is for.');
  const people = `${count} ${count === 1 ? 'person' : 'people'}`;
  if (!await askConfirm(d.send_at ? `Plan “${d.title}” for ${people}?` : `Send “${d.title}” to ${people} now?`, d.send_at ? 'Plan message' : 'Send message')) return;
  const audience = {all: {}, role: {role: d.role}, project: {project_id: Number(d.project_id)}, people: {user_ids: d.user_ids}}[d.kind];
  const r = await api('/api/announcements', {method: 'POST', body: JSON.stringify({request_key: d.key, title: d.title, body: d.body, urgency: d.urgency,
    audience: {kind: d.kind, ...audience}, needs_ack: d.needs_ack, pin_until: d.pin_until || null, send_at: d.send_at || null})});
  delete state.gk.ui.announce;
  gkForget('an:');
  notify(r.state === 'planned' ? 'Message planned.' : `Message sent to ${r.people === 1 ? '1 person' : `${Number(r.people)} people`}.`);
  anHome();
}

gkScreen('announcements', {
  title: 'Message everyone', roles: ['admin'], view: anView,
  change: {audience: el => { anRemember(el.form); }},
  submit: {send: anSend},
  click: {
    remind: async el => {
      const r = await api(`/api/announcements/${Number(el.dataset.id)}/remind`, {method: 'POST', body: '{}'});
      gkForget('an:');
      notify(`Reminder sent to ${r.people === 1 ? '1 person' : `${Number(r.people)} people`}.`);
    },
    recall: async el => {
      if (!await askConfirm('Take this message back? It leaves everyone’s bell and Home. An alert already on a phone stays there.', 'Take it back')) return;
      await api(`/api/announcements/${Number(el.dataset.id)}/recall`, {method: 'POST', body: '{}'});
      gkForget('an:');
      anHome();
    },
  },
});

// Typing keeps the draft through a repaint and updates the picture of the locked phone.
document.addEventListener('input', e => {
  const form = e.target.form;
  if (!form || state.view !== 'announcements' || form.dataset.gkSubmit !== 'send') return;
  const preview = document.getElementById('anPreview');
  if (preview) preview.textContent = anRemember(form).title || 'Your title';
});

/* ------------------------------------------------------------ what everyone sees above the page ------- */
async function anHome() {
  const session = state.session;
  let messages = [];
  try { messages = (await api('/api/announcements/mine')).messages; } catch (e) { /* tried again later */ }
  if (session !== state.session) return;
  document.getElementById('anBar')?.remove();
  const main = document.getElementById('mainContent');
  if (!messages.length || !main) return;
  const bar = document.createElement('section');
  bar.id = 'anBar';
  bar.className = 'an-bar';
  bar.setAttribute('aria-label', 'Messages from the studio');
  bar.innerHTML = messages.map(m => `<div class="notice${m.urgent ? ' warn' : ''}"><div><strong>${esc(m.title)}</strong><p>${esc(m.body)}</p></div>` +
    `<button type="button" class="btn btn-primary btn-sm" data-an-got="${Number(m.id)}">Got it</button></div>`).join('');
  main.before(bar);
}
document.addEventListener('click', async e => {
  const button = e.target.closest('[data-an-got]');
  if (!button) return;
  button.disabled = true;
  try { await api(`/api/announcements/${Number(button.dataset.anGot)}/got-it`, {method: 'POST', body: '{}'}); await anHome(); }
  catch (err) { button.disabled = false; notify(err.message, true); }
});
if (typeof signedIn === 'function') {
  const _anSignedIn = signedIn;
  signedIn = function (r) {
    document.getElementById('anBar')?.remove();
    _anSignedIn(r);
    anHome();
  };
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && state.user) anHome(); });
