'use strict';
/* Attendance: checking in from the phone, the Admin's approvals, who is in today, and where the office is.
   The phone's place is read only when a person taps Check in. In the office that is enough; anywhere else the front camera
   opens for a selfie. With no signal the check-in is kept on the phone by outbox.js and sent later. Loaded after gapkit.js. */

const AT_WORDS = {waiting: ['Waiting for approval', 'warn'], approved: ['Approved', 'good'], refused: ['Not accepted', 'critical']};
const atToday = () => gkGet('at:today', () => api('/api/attendance/today'));

/* Metres between two places on the ground. The server works it out again; this only decides whether to ask for a selfie. */
function atDistance(a, b) {
  const r = Math.PI / 180, p = Math.sin((b.latitude - a.latitude) * r / 2), q = Math.sin((b.longitude - a.longitude) * r / 2);
  return Math.round(12742000 * Math.asin(Math.min(1, Math.sqrt(p * p + Math.cos(a.latitude * r) * Math.cos(b.latitude * r) * q * q))));
}

function atPlace() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) { reject(new Error('This phone cannot give its place.')); return; }
    navigator.geolocation.getCurrentPosition(p => resolve({latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy_m: p.coords.accuracy}),
      err => reject(new Error(err.code === 1 ? 'StudioOS may not read this phone’s place. Allow location for it in the phone’s settings, then tap again.'
        : 'The phone could not find its place. Move near a window or outside, then tap again.')), {enableHighAccuracy: true, timeout: 20000, maximumAge: 0});
  });
}

async function atSend(tap, photo) {
  const r = await api('/api/attendance/check-in', {method: 'POST', body: JSON.stringify({...tap, request_key: tap.request_key, ...(photo ? {photo} : {})})});
  delete state.gk.ui.atTap;
  gkForget('pe:');
  if (r.queued) {
    const data = state.gk.data['at:today']?.value;
    if (data && !data.gkError) data.me = {saved: true, at: new Date(tap.tapped_at).toTimeString().slice(0, 5)};
  } else {
    gkForget('at:');
    notify(`Checked in at ${r.me?.at}. The owner approves it.`);
  }
}

async function atCheckIn() {
  const ui = state.gk.ui, session = state.session;
  if (ui.atBusy) return;
  ui.atBusy = true;
  render();
  try {
    const tapped_at = new Date().toISOString(), data = atToday(), place = await atPlace();   // the time of the tap, not of the answer
    if (session !== state.session) return;
    const tap = {request_key: 'checkin-' + gkKey(), tapped_at, ...place};
    const inside = data?.office && atDistance(place, data.office) <= data.office.radius_m && place.accuracy_m <= 200;
    if (inside) await atSend(tap);
    else ui.atTap = tap;             // the camera needs its own tap, so the next button asks for the selfie
  } finally { ui.atBusy = false; }
}

/* A selfie only has to show a face: small, so it sends on a weak signal. */
function atSelfie(file) {
  return new Promise((resolve, reject) => {
    const img = new Image(), reader = new FileReader();
    const failed = () => reject(new Error('The selfie could not be read. Take it again.'));
    img.onerror = reader.onerror = reader.onabort = failed;
    img.onload = () => {
      try {
        const scale = Math.min(1, 720 / Math.max(img.width, img.height)), c = document.createElement('canvas');
        c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        const text = c.toDataURL('image/jpeg', 0.7).split(',')[1];
        if (text) resolve(text); else failed();
      } catch (_) { failed(); }
    };
    // The page permits data images, not blob URLs. Decode locally without changing that policy.
    reader.onload = () => { img.src = String(reader.result || ''); };
    reader.readAsDataURL(file);
  });
}

/* What a person sees about today: the button, or what happened to their check-in. Used here and above Home. */
function atCard(data) {
  const ui = state.gk.ui, me = data.me;
  if (me?.saved) return `<p><strong>Check-in at ${esc(me.at)} is saved on this phone.</strong> It is sent when there is signal. Keep StudioOS open then.</p>`;
  if (me && me.state !== 'refused') {
    return `<p><strong>You checked in at ${esc(me.at)}.</strong> ${pill(...AT_WORDS[me.state])}${me.late ? ' ' + pill('Late', 'warn') : ''}</p>`;
  }
  const why = me ? `<p>Your check-in at ${esc(me.at)} was not accepted: ${esc(me.reason)}</p>` : '';
  if (ui.atTap) {
    return why + `<p>You are not at the office, so take a selfie to finish checking in.</p><div class="row-actions">` +
      `<button type="button" class="btn btn-primary at-in" data-at-selfie>Take a selfie</button>` +
      `<button type="button" class="btn btn-secondary" data-at-cancel>Cancel</button></div>`;
  }
  const hours = data.hours ? `Today starts at ${esc(data.hours.start)}. After ${esc(data.hours.late_by)} is late.` : 'Today is not a working day for you. Check in only if you are working.';
  return why + `<p>${hours}</p><button type="button" class="btn btn-primary at-in" data-at-in${ui.atBusy ? ' disabled aria-busy="true"' : ''}>${ui.atBusy ? 'Finding your place…' : 'Check in'}</button>` +
    `<p class="muted">StudioOS reads this phone’s place only when you tap. The exact place and any selfie are deleted after ${Number(data.keep_days)} days.</p>`;
}

function atWaiting(list) {
  const office = list.filter(c => c.in_office);
  const all = office.length > 1 ? `<p>${gkButton('approveOffice', `Approve all ${office.length} from the office`, '', true)}</p>` : '';
  return all + `<ul class="at-list">${list.map(c => `<li><div class="at-who"><strong>${esc(c.name)}</strong> ` +
    `${pill(c.in_office ? 'In the office' : 'Outside the office', c.in_office ? 'good' : 'warn')}${c.late ? ' ' + pill('Late', 'warn') : ''}${c.day_off ? ' ' + pill('Day off', '') : ''}` +
    `<div class="muted">${esc(dayText(c.day))} at ${esc(c.at)}${c.in_office || c.distance_m === null ? '' : `, ${atFar(c.distance_m)} from the office`}${c.sent_later ? '. Sent later, so the time is the phone’s own' : ''}</div></div>` +
    (c.photo ? `<img class="at-selfie" src="/api/attendance/checkins/${Number(c.id)}/photo" alt="Selfie by ${esc(c.name)}" loading="lazy">` : '') +
    `<div class="row-actions">${gkButton('approve', 'Approve', `data-id="${Number(c.id)}"`, true)}${gkButton('refuse', 'Do not accept', `data-id="${Number(c.id)}"`)}</div></li>`).join('')}</ul>`;
}
const atFar = m => m < 1000 ? `${Number(m)} m` : `${(m / 1000).toFixed(1)} km`;

function atBoard(people) {
  const label = p => {
    const c = p.checkin;
    if (p.state === 'in') return pill(`${c.in_office ? 'Office' : 'Outside'} ${c.at}`, c.late ? 'warn' : 'good') + (c.late ? ' ' + pill('Late', 'warn') : '') + (c.state === 'waiting' ? ' ' + pill('Waiting', '') : '');
    return {missing: pill('Not checked in', 'critical'), leave: pill('On leave', ''), off: pill('Day off', '')}[p.state];
  };
  const order = {missing: 0, in: 1, leave: 2, off: 3};
  const count = s => people.filter(p => p.state === s).length;
  return `<p>${count('in')} in, ${count('missing')} not checked in, ${count('leave')} on leave, ${count('off')} off.</p>` +
    gkStackTable(['Name', 'Starts', 'Today'], [...people].sort((a, b) => order[a.state] - order[b.state]).map(p => [esc(p.name), esc(p.start || ''), label(p)]), 'Nobody to show.');
}

function atSetup(data) {
  const s = data.setup, spot = state.gk.ui.atSpot;
  return `<p>${data.on ? 'The office is saved. Check-in is on.' : 'Check-in is off until you save where the office is.'}</p>` +
    `<p>Stand inside the office with this phone or laptop and use where it is. Or copy the office from a map: in Google Maps, press and hold (or right-click) on it, and copy the two numbers.</p><p>${gkButton('spot', data.on ? 'Move the office to where I am' : 'Use where I am now')} ` +
    `<span role="status">${spot ? `Place found, right to about ${Math.round(spot.accuracy_m)} m.` : ''}</span></p>` +
    gkForm('office', gkInput('Or the office from a map, like 17.4401, 78.3489', 'on_map', 'maxlength="60" autocomplete="off"') + gkInput('Office area in metres', 'radius_m', 'required min="50" max="500" step="1"', 'number', s.radius_m) +
      gkInput('The day starts at', 'start', 'required', 'time', s.start) +
      gkInput('Late after this many minutes', 'late_after', 'required min="0" max="240" step="1"', 'number', s.late_after), data.on ? 'Save' : 'Turn on check-in') +
    (data.on ? `<p>${gkButton('officeOff', 'Turn check-in off')}</p>` : '') +
    '<p class="muted">Part-time staff: set their own days and times under People, open the person, Change, Job.</p>';
}

function atView() {
  const top = head('Attendance', 'Check in, and see who is in today.');
  const data = atToday();
  if (!data || data.gkError) return top + gkWait(data);
  const parts = [];
  if (data.on) parts.push(['me', 'My check-in', () => gkPanel('Today', dayText(data.today), atCard(data))]);
  if (data.on && data.sees_board) {
    const board = gkGet('at:board', () => api('/api/attendance/board'));
    const ready = board && !board.gkError;
    const n = ready ? board.waiting.length : 0;
    if (data.can_decide) parts.push(['approve', n ? `To approve (${n})` : 'To approve', () => gkPanel('Check-ins to approve', 'A person counts as present only after you approve.',
      ready ? (n ? atWaiting(board.waiting) : '<p class="muted">Nothing is waiting.</p>') : gkWait(board))]);
    parts.push(['board', 'Who is in', () => gkPanel('Who is in today', '', ready ? atBoard(board.people) : gkWait(board))]);
  }
  if (data.can_decide) parts.push(['office', 'Office and times', () => gkPanel('Office and times', '', atSetup(data))]);
  if (!parts.length) return top + gkPanel('Today', '', '<p class="muted">The owner has not turned on check-in yet.</p>');
  return top + gkSections('atSection', parts) + `<p><button type="button" class="cx-link" data-gk-click="myMonth">See my month, or ask for an attendance fix</button></p>`;
}

async function atDecide(ids, approve, reason = '') {
  const r = await api('/api/attendance/decide', {method: 'POST', body: JSON.stringify({ids, approve, reason})});
  gkForget('at:');
  gkForget('pe:');
  notify(`${r.decided} check-in${r.decided === 1 ? '' : 's'} ${approve ? 'approved' : 'not accepted'}.`);
}
async function atOffice(body) {
  await api('/api/attendance/office', {method: 'PUT', body: JSON.stringify(body)});
  delete state.gk.ui.atSpot;
  gkForget('at:');
}

gkScreen('attendance', {
  title: 'Attendance', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts'], view: atView,
  click: {
    myMonth: () => { state.gk.ui.peLeaveSection = 'attendance'; switchView('leave'); },
    approve: el => atDecide([Number(el.dataset.id)], true),
    approveOffice: async () => {
      const ids = (state.gk.data['at:board']?.value?.waiting || []).filter(c => c.in_office).map(c => c.id);
      if (await askConfirm(`Approve ${ids.length} check-ins from the office?`, 'Approve')) await atDecide(ids, true);
    },
    refuse: async el => {
      const reason = await askText('Why is this check-in not accepted? The person sees this.', '', 'Do not accept');
      if (reason) await atDecide([Number(el.dataset.id)], false, reason);
    },
    spot: async () => { state.gk.ui.atSpot = await atPlace(); },
    officeOff: async () => { if (await askConfirm('Turn check-in off? Nobody is reminded or can check in until you turn it on again.', 'Turn off')) await atOffice({on: false}); },
  },
  submit: {
    office: async form => {
      const v = gkValues(form), on = state.gk.data['at:today']?.value?.on;
      let spot = state.gk.ui.atSpot;
      const typed = String(v.on_map || '').trim(), found = /^(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)$/.exec(typed);
      if (typed && !found) throw new Error('Paste the two numbers from the map with a comma between them, like 17.4401, 78.3489.');
      if (found) spot = {latitude: Number(found[1]), longitude: Number(found[2])};
      if (!spot && !on) throw new Error('Say where the office is first: stand in it and press “Use where I am now”, or paste it from a map.');
      await atOffice({radius_m: Number(v.radius_m), start: v.start.slice(0, 5), late_after: Number(v.late_after), ...(spot ? {latitude: spot.latitude, longitude: spot.longitude} : {})});
      notify('Saved. Check-in is on.');
    },
  },
});

/* ------------------------------------------------------------ the button above Home -------------------- */
function atHomeBar() {
  const main = document.getElementById('mainContent');
  let bar = document.getElementById('atBar');
  const staff = state.user && !state.mustSetup2fa && roleIn('STAFF_WRITE_ROLES');
  const data = main && staff && state.view === 'home' ? atToday() : null;
  const show = data && !data.gkError && data.on && data.reminded && data.hours && (!data.me || data.me.state === 'refused');
  if (data === undefined && bar && state.view === 'home') return;       // reading again: keep what is on the screen
  if (!show) { bar?.remove(); return; }
  if (!bar) {
    bar = document.createElement('section');
    bar.id = 'atBar';
    bar.className = 'at-bar';
    bar.setAttribute('aria-label', 'Check in');
    main.before(bar);
  }
  const html = atCard(data);
  if (bar.dataset.html !== html) { bar.dataset.html = html; bar.innerHTML = html; }
}
// Home draws itself without passing the draw on, so this goes round the finished one, once every script has loaded.
window.addEventListener('DOMContentLoaded', () => {
  const draw = render;
  render = function () { draw(); atHomeBar(); };
});

document.addEventListener('click', e => {
  if (e.target.closest('[data-at-in]')) gkRun(atCheckIn);
  else if (e.target.closest('[data-at-selfie]')) atCamera();
  else if (e.target.closest('[data-at-cancel]')) { delete state.gk.ui.atTap; render(); }
});

/* The camera belongs to the page, not to the card: the card may be drawn again while the camera is open. */
function atCamera() {
  const tap = state.gk.ui.atTap, session = state.session, input = document.createElement('input');
  if (!tap) return;
  document.getElementById('atFile')?.remove();
  Object.assign(input, {id: 'atFile', type: 'file', accept: 'image/*', hidden: true});
  input.setAttribute('capture', 'user');
  input.setAttribute('aria-label', 'Selfie');
  input.addEventListener('change', () => {
    const file = input.files[0];
    input.remove();
    if (file && session === state.session) gkRun(async () => atSend(tap, await atSelfie(file)));
  });
  document.body.append(input);
  input.click();
}
