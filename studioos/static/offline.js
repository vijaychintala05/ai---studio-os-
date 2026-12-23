'use strict';
/* StudioOS with no signal. Opening the app asks the server who is signed in; with no answer it used to stop at the sign-in page.
   Now a phone where a site person was signed in during the last 24 hours opens this small screen instead: their project names, their
   open snags, the daily site report and snag photos. Nothing else of StudioOS opens: no money, approvals, clients or other people.
   Nobody is signed in here. What is saved goes to the outbox (outbox.js) under that person and is sent after they sign in again,
   when the server checks access as always. The phone's own lock protects this screen.
   Owner decision 9, 23 Dec 2026 (site work plan). A site with site work switched on
   opens that screen from the copy on this phone (sitework.js). Loaded after outbox.js, projectpage.js and sitework.js. No inline styles (strict CSP). */

const SITE_PACK_KEY = 'studioos-site-pack';
const SITE_PACK_MS = 24 * 60 * 60 * 1000;
const SITE_PACK_REFRESH_MS = 10 * 60 * 1000;

// Only these fields are ever copied to the phone. Each is named here, so an amount or a client cannot slip in with a record.
function sitePackFrom(user, projects, items, at) {
  return {
    v: 1, at,
    user: {id: Number(user.id), username: String(user.username || ''), display_name: String(user.display_name || user.username || '')},
    projects: (projects || []).map(p => ({id: Number(p.id), name: String(p.name || '')})),
    snags: (items || []).filter(i => i.work_type === 'snag' && i.project_id && i.status !== 'done')
      .map(i => ({id: Number(i.source?.entity_id), project_id: Number(i.project_id), title: String(i.title || ''), due: String(i.due_date || '')}))
      .filter(s => s.id),
  };
}
function sitePackUsable(pack, now) {
  return !!(pack && pack.v === 1 && pack.user?.id && Array.isArray(pack.projects) && pack.projects.length &&
    now - pack.at >= 0 && now - pack.at < SITE_PACK_MS);
}

function sitePackRead() {
  try {
    const pack = JSON.parse(localStorage.getItem(SITE_PACK_KEY) || 'null');
    if (sitePackUsable(pack, Date.now())) return pack;
    if (pack) localStorage.removeItem(SITE_PACK_KEY);
  } catch (e) { /* storage unavailable */ }
  return null;
}
function sitePackClear() { try { localStorage.removeItem(SITE_PACK_KEY); } catch (e) { /* storage unavailable */ } }

// Kept current while the person is signed in. The time is taken from an answer the server gave to this session, never from the phone alone.
let sitePackBusy = false;
async function sitePackSave() {
  if (sitePackBusy || !state.user || state.mustSetup2fa || !roleIn('SITE_UPDATE_ROLES')) return;
  const kept = sitePackRead(), session = state.session;
  if (kept && kept.user.id === state.user.id && Date.now() - kept.at < SITE_PACK_REFRESH_MS) return;
  sitePackBusy = true;
  try {
    const work = await api('/api/my-work?section=assigned&work_type=snag');   // their own snags only, by the same reader as My work
    if (session !== state.session || !state.user) return;
    localStorage.setItem(SITE_PACK_KEY, JSON.stringify(sitePackFrom(state.user, state.projects, work.items, Date.now())));
  } catch (e) { /* no signal or no storage: the older copy stays until its 24 hours are up */ }
  finally { sitePackBusy = false; }
}

const _siteRefresh = refresh;
refresh = async function (...args) {
  const out = await _siteRefresh(...args);
  sitePackSave();
  return out;
};
const _siteSignedIn = signedIn;
signedIn = function (r) {
  const kept = sitePackRead();
  if (kept && kept.user.id !== Number(r.user?.id)) { sitePackClear(); siteStoreClear().catch(() => {}); }   // one person's site list is never left for the next
  siteOffHide();
  _siteSignedIn(r);
};

// ------------------------------------------------------------------ the screen
const siteOff = {pack: null, projectId: null, form: false, photoFor: null, saved: '', error: ''};
const siteOffBox = () => document.getElementById('offlineLayer');

function siteOffStart() {
  const pack = sitePackRead();
  if (!pack || state.user) return false;
  siteOff.pack = pack;
  const has = id => pack.projects.some(p => p.id === id), begun = Number(readSiteDraft(localStorage, pack.user.username)?.project_id);
  siteOff.projectId = has(begun) ? begun : has(siteOff.projectId) ? siteOff.projectId : pack.projects[0].id;   // a half-written report reopens on its own site
  siteOff.saved = siteOff.error = '';
  $('loginLayer').classList.add('hidden');
  document.querySelector('.shell').inert = true;
  siteOffBox().hidden = false;
  siteOffDraw().then(() => document.getElementById('offTitle')?.focus());
  return true;
}
function siteOffHide() {
  const box = siteOffBox();
  if (box) { box.hidden = true; box.replaceChildren(); }
  siteOff.pack = null;
  siteOff.form = false;
}
// On the sign-in page: offered only when the server cannot be reached and this phone holds a usable site list.
function siteOffOffer(show) {
  const button = $('workOffline');
  if (button) button.hidden = !(show && sitePackRead());
}

function siteOffReportForm(values) {
  const v = values || {}, area = (name, label, hint, required) => `<div class="field"><label for="off-${name}">${label}</label>
    <textarea class="form-input" id="off-${name}" name="${name}" rows="2" placeholder="${hint}"${required ? ' required' : ''}>${esc(v[name] || '')}</textarea></div>`;
  return `<form id="offReport" class="off-card" novalidate><h2>Daily report</h2>
    <div class="field"><label for="off-date">Report date</label><input class="form-input" id="off-date" name="date" type="date" value="${localTodayIso()}" max="${localTodayIso()}" required></div>
    ${area('work_done', 'Work done today', 'e.g. Ceiling framing finished in the living room', true)}
    <div class="field"><label for="off-people_on_site">People on site (number)</label><input class="form-input" id="off-people_on_site" name="people_on_site" type="number" inputmode="numeric" min="0" step="1" value="${esc(v.people_on_site || '')}" required></div>
    ${area('materials', 'Materials received', 'Optional')}${area('issues', 'Delays or problems', 'Optional')}${area('tomorrow', 'Plan for tomorrow', 'Optional')}
    <p class="auth-error" id="offReportError" role="alert"></p>
    <button type="submit" class="btn btn-primary off-main">Save report</button>
    <button type="button" class="btn btn-secondary off-main" data-off="form-close">Close, keep my draft</button></form>`;
}

// The short screen, for a site whose full copy is not on this phone.
function siteOffShort(draft, snags, online) {
  return `${siteOff.form ? siteOffReportForm(draft) : `<button type="button" class="btn ${online ? 'btn-secondary' : 'btn-primary'} off-main" data-off="form">${draft ? 'Continue the daily report' : 'Write the daily report'}</button>`}
    <section class="off-card"><h2>Your open snags here</h2>${snags.length ? snags.map(s => `<div class="off-snag"><strong>${esc(s.title)}</strong>
      ${s.due ? `<span class="muted">Due ${esc(dayText(s.due))}</span>` : ''}
      <div class="off-pair"><button type="button" class="btn btn-secondary" data-off="photo" data-id="${s.id}" data-slot="before">Photo before</button>
      <button type="button" class="btn btn-secondary" data-off="photo" data-id="${s.id}" data-slot="after">Photo after</button></div></div>`).join('')
      : '<p class="muted">None were assigned to you when this list was saved.</p>'}</section>`;
}

async function siteOffDraw() {
  const box = siteOffBox(), pack = siteOff.pack;
  if (!box || !pack) return;
  let waiting = [], readable = true, kept = null;
  try { waiting = await outboxFor(pack.user.id); } catch (e) { readable = false; }
  try { kept = await sitePackFor(pack.user.id, siteOff.projectId); } catch (e) { /* the short list below still works */ }
  if (siteOff.pack !== pack) return;
  const online = navigator.onLine !== false;
  const snags = pack.snags.filter(s => s.project_id === siteOff.projectId);
  const draft = readSiteDraft(localStorage, pack.user.username);
  box.innerHTML = `<div class="off-page">
    <header class="off-head"><div><h1 id="offTitle" tabindex="-1">Working without signal</h1>
      <p class="muted">${esc(pack.user.display_name)} · list saved ${esc(outboxWhen(pack.at))}</p></div></header>
    <p class="off-note${online ? ' off-online' : ''}" role="status">${online
      ? 'Signal may be back. Connect to send what is waiting.'
      : 'Reports and photos you save here stay on this phone. They are sent after you sign in with signal.'}</p>
    ${online ? '<button type="button" class="btn btn-primary off-main" data-off="connect">Connect and send</button>' : ''}
    ${readable ? '' : '<p class="auth-error" role="alert">This phone is not letting StudioOS save. Free some space before you start.</p>'}
    <div class="field"><label for="offProject">Site</label><select class="form-input" id="offProject">${pack.projects.map(p =>
      `<option value="${p.id}"${p.id === siteOff.projectId ? ' selected' : ''}>${esc(p.name)}</option>`).join('')}</select></div>
    ${siteOff.saved ? `<p class="off-saved" role="status">${esc(siteOff.saved)}</p>` : ''}${siteOff.error ? `<p class="auth-error" role="alert">${esc(siteOff.error)}</p>` : ''}
    ${kept ? '<div id="siteOffWork"></div>' : siteOffShort(draft, snags, online)}
    <section class="off-card"><h2>Waiting to send${waiting.length ? ` · ${waiting.length}` : ''}</h2>${waiting.length ? outboxRowsHtml(waiting.map(w => ({...w, failed: false})), !online, null) : '<p class="muted">Nothing yet.</p>'}</section>
    <button type="button" class="btn btn-secondary off-main" data-off="signin">Go to sign in</button>
    <input type="file" id="offPhoto" class="newtype-file-input" accept="image/jpeg,image/png" capture="environment" aria-label="Choose a photo" hidden></div>`;
  if (kept) await swMountKept(document.getElementById('siteOffWork'), kept, pack.user.id);
}
// Site work saved something while there is no signal: say so and show it in the waiting list.
function siteOffSaid(words) {
  siteOff.saved = words;
  siteOffDraw();
}

document.addEventListener('click', e => {
  const button = e.target.closest('[data-off]');
  if (!button) return;
  const act = button.dataset.off;
  if (act === 'open') { siteOffStart(); return; }
  if (!siteOff.pack) return;
  if (act === 'form' || act === 'form-close') {
    siteOff.form = act === 'form';
    siteOff.saved = '';
    siteOffDraw().then(() => { if (siteOff.form) document.getElementById('off-work_done')?.focus(); });
  }
  if (act === 'photo') {
    siteOff.photoFor = {id: Number(button.dataset.id), slot: button.dataset.slot, pid: siteOff.projectId, owner: siteOff.pack.user.id,
      title: siteOff.pack.snags.find(s => s.id === Number(button.dataset.id))?.title};
    document.getElementById('offPhoto').click();
  }
  if (act === 'connect') { button.disabled = true; button.textContent = 'Connecting…'; initialize(); }
  if (act === 'signin') { siteOffHide(); showLogin(); siteOffOffer(true); }
});

document.addEventListener('input', e => {
  const form = e.target.closest?.('#offReport');
  if (!form || !siteOff.pack) return;
  $('offReportError').textContent = '';
  saveSiteDraft(localStorage, siteOff.pack.user.username, {...Object.fromEntries(new FormData(form)), project_id: siteOff.projectId});
});
document.addEventListener('change', async e => {
  if (e.target.id === 'offProject') { siteOff.projectId = Number(e.target.value); siteOff.saved = '';
    const kept = readSiteDraft(localStorage, siteOff.pack.user.username);
    if (kept) saveSiteDraft(localStorage, siteOff.pack.user.username, {...kept, project_id: siteOff.projectId});   // the site shown is the site it is filed under
    siteOffDraw(); return; }
  if (e.target.id !== 'offPhoto' || !siteOff.photoFor || !e.target.files.length) return;
  const file = e.target.files[0], target = siteOff.photoFor;
  siteOff.photoFor = null;
  siteOff.saved = siteOff.error = '';
  try {
    const blob = await ppShrink(file);
    await queueSnagPhoto(target, `/api/snags/${target.id}/photos`,
      JSON.stringify({filename: 'snag-photo.jpg', base64: await ppBase64(blob), slot: target.slot, expected_project_id: target.pid}));
    siteOff.saved = 'Photo saved on this phone.';
  } catch (err) { siteOff.error = err.message; }
  siteOffDraw();
});

document.addEventListener('submit', async e => {
  if (e.target.id !== 'offReport' || !siteOff.pack) return;
  e.preventDefault();
  const form = e.target, pack = siteOff.pack, v = Object.fromEntries(new FormData(form)), button = form.querySelector('[type=submit]');
  if (button.disabled) return;
  const problem = !String(v.work_done).trim() ? ['work_done', 'Say what work was done today.']
    : !/^\d+$/.test(v.people_on_site) ? ['people_on_site', 'Enter the number of people on site.']
    : !v.date || v.date > localTodayIso() ? ['date', 'Choose today or an earlier date.'] : null;
  if (problem) { $('offReportError').textContent = problem[1]; form.elements[problem[0]].focus(); return; }
  button.disabled = true;
  try {
    const body = outboxEnsureRequestKey(JSON.stringify({project_id: siteOff.projectId, date: v.date, note: composeSiteReport(v), direct_save: true}));
    const site = pack.projects.find(p => p.id === siteOff.projectId)?.name || '';
    await outboxAdd({path: '/api/site-reports', method: 'POST', body, label: `Site report (${site})`, at: Date.now(), user: pack.user.id});
    clearSiteDraft(localStorage, pack.user.username);
    siteOff.form = false;
    siteOff.saved = 'Report saved on this phone.';
    await siteOffDraw();
    document.getElementById('offTitle')?.focus();
  } catch (err) {
    button.disabled = false;
    $('offReportError').textContent = 'This phone could not save the report. Your typing is still here. Free some space and try again.';
  }
});
// The connection changing must not redraw over a half-written report.
const siteOffLine = () => { if (siteOff.pack && !siteOff.form) siteOffDraw(); else if (!state.user && !siteOff.pack) siteOffOffer(navigator.onLine === false); };
window.addEventListener('online', siteOffLine);
window.addEventListener('offline', siteOffLine);
