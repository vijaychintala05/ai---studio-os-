'use strict';
/* StudioOS outbox: when there is no signal, the drafts a person makes on site (a site report, a task, a time entry, a work change, the
   evening status, a check-in) are kept on the phone and sent when the connection is back. Only requests that make a DRAFT for approval are kept;
   nothing is ever approved or changed by this. Kept in IndexedDB on this device; a send the server refuses is shown to the person
   instead of being retried. Also registers the service worker (sw.js) so the app opens offline.
   Loaded after app.js and the screen modules. No inline styles (strict CSP). */

const OUTBOX_PATHS = [/^\/api\/site-reports$/, /^\/api\/site-expenses$/, /^\/api\/tasks$/, /^\/api\/time\/propose$/, /^\/api\/work\/propose$/, /^\/api\/rhythm\/status\/reply$/, /^\/api\/site\/save$/, /^\/api\/attendance\/check-in$/];
const OUTBOX_SITE_KINDS = {snag: 'Snag', snag_step: 'Snag update', check: 'Checklist', report: 'Daily report'};   // settings and checklist forms need signal
const OUTBOX_PHOTO_KEEP_MS = 7 * 24 * 60 * 60 * 1000;   // owner decision, 23 Dec 2026: an unsent photo stays on the phone for up to 7 days
const OUTBOX_LABELS = {
  '/api/site-reports': 'Site report',
  '/api/site-expenses': 'Site expense',
  '/api/tasks': 'Task',
  '/api/time/propose': 'Time entry',
  '/api/work/propose': 'Work change',
  '/api/rhythm/status/reply': 'Evening status',
  '/api/attendance/check-in': 'Check-in',
};
function outboxLabel(path, body) {
  if (path === '/api/site/save') {
    try { const {kind, data} = JSON.parse(body), hint = data.title || data.work_done || data.place || data.note || ''; return OUTBOX_SITE_KINDS[kind] + (hint ? ` (${String(hint).trim().slice(0, 40)})` : ''); }
    catch (e) { return 'Site work'; }
  }
  const base = OUTBOX_LABELS[String(path || '').split('?')[0]] || 'Draft';
  try {
    const parsed = typeof body === 'string' && body ? JSON.parse(body) : null;
    const hint = parsed && (parsed.title || parsed.note || parsed.text || parsed.activity || parsed.kind);
    if (hint) return base + ' (' + String(hint).trim().slice(0, 40) + ')';
  } catch (e) { /* ignore */ }
  return base;
}
function outboxQueueable(method, path, body) {
  if (String(path).split('?')[0] === '/api/work/propose' && body !== undefined) {
    try { if (JSON.parse(body).kind === 'work_variation') return false; }
    catch (_) { return false; }
  }
  if (String(path).split('?')[0] === '/api/site/save') {
    try { if (!OUTBOX_SITE_KINDS[JSON.parse(body).kind]) return false; }
    catch (_) { return false; }
  }
  return String(method).toUpperCase() === 'POST' && OUTBOX_PATHS.some(rx => rx.test(String(path).split('?')[0]));
}
function outboxSummary(items, last) {
  const waiting = items.filter(i => !i.failed).length, failed = items.filter(i => i.failed).length;
  const parts = [];
  if (waiting) parts.push(`Saved on phone · ${waiting} waiting`);
  if (failed) parts.push(`${failed} could not be sent`);
  if (last) parts.push(`last synced ${new Date(last).toTimeString().slice(0, 5)}`);
  return parts.join(' · ');
}

// What is on this phone, one row each: what it is, when it was saved, and exactly one state in plain words.
function outboxState(item, offline, sendingId) {
  if (item.failed) return ['Needs you', 'bad'];
  if (item.id === sendingId) return ['Sending', 'info'];
  return offline ? ['Waiting for signal', 'warn'] : ['Waiting to send', 'warn'];
}
function outboxWhen(at, now = Date.now()) {
  const then = new Date(at), clock = then.toTimeString().slice(0, 5);
  const days = Math.round((new Date(now).setHours(0, 0, 0, 0) - new Date(at).setHours(0, 0, 0, 0)) / 86400000);
  return days <= 0 ? `today ${clock}` : days === 1 ? `yesterday ${clock}` : `${days} days ago`;
}
// A photo is removed from the phone after a week, so from the first day the row says how long is left.
function outboxLeft(item, now = Date.now()) {
  if (!item.photo || !item.expires || now - item.at < 86400000) return '';
  const days = Math.max(0, Math.ceil((item.expires - now) / 86400000));
  return days <= 1 ? 'Deleted from this phone within a day if it is not sent' : `Kept on this phone for ${days} more days`;
}
function outboxRowsHtml(items, offline, sendingId, now = Date.now()) {
  return `<ul class="ob-list">${items.map(item => {
    const [words, tone] = outboxState(item, offline, sendingId), left = outboxLeft(item, now);
    let thumb = '';
    if (item.photo) {
      try { const data = JSON.parse(item.body).base64; if (/^[A-Za-z0-9+/=]+$/.test(data)) thumb = `<img class="ob-thumb" src="data:image/jpeg;base64,${data}" alt="">`; }
      catch (e) { /* no picture to show */ }
    }
    return `<li class="ob-row ob-${tone}">${thumb}<div class="ob-text"><strong>${esc(item.label || outboxLabel(item.path, item.body))}</strong>
      <span class="muted">Saved ${esc(outboxWhen(item.at || now, now))}</span>
      <span class="ob-state">${words}${item.failed && item.reason ? ': ' + esc(item.reason) : ''}</span>${left ? `<span class="muted">${left}</span>` : ''}
      ${item.failed ? `<span class="row-actions"><button type="button" class="btn btn-secondary btn-sm" data-retry-draft="${Number(item.id)}">Try again</button>
      <button type="button" class="btn btn-secondary btn-sm" data-remove-draft="${Number(item.id)}">Discard</button></span>` : ''}</div></li>`;
  }).join('')}</ul>`;
}

// ------------------------------------------------------------------ storage (IndexedDB, guarded)
let outboxDb = null;
function outboxOpen() {
  if (outboxDb) return Promise.resolve(outboxDb);
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) { reject(new Error('no storage')); return; }
    const req = indexedDB.open('studioos-outbox', 1);
    req.onupgradeneeded = () => req.result.createObjectStore('q', {keyPath: 'id', autoIncrement: true});
    req.onsuccess = () => { outboxDb = req.result; resolve(outboxDb); };
    req.onerror = () => reject(req.error);
  });
}
function outboxTx(mode, fn) {
  return outboxOpen().then(db => new Promise((resolve, reject) => {
    const tx = db.transaction('q', mode), store = tx.objectStore('q');
    const req = fn(store);
    tx.oncomplete = () => resolve(req && req.result !== undefined ? req.result : undefined);
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error || new Error('Outbox storage transaction aborted'));
  }));
}
const outboxAll = () => outboxTx('readonly', s => s.getAll());
const outboxAdd = item => outboxTx('readwrite', s => s.add(item));
const outboxPut = item => outboxTx('readwrite', s => s.put(item));
const outboxDelete = id => outboxTx('readwrite', s => s.delete(id));

// ------------------------------------------------------------------ keeping a draft when the network fails
function outboxEnsureRequestKey(rawBody) {
  if (!rawBody || typeof rawBody !== 'string') return rawBody || '';
  try {
    const obj = JSON.parse(rawBody);
    if (obj && typeof obj === 'object' && !Array.isArray(obj) && !obj.request_key) {
      obj.request_key = 'outbox-' + (typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + '-' + Math.random().toString(36).slice(2, 10));
      return JSON.stringify(obj);
    }
  } catch (e) { /* leave non-JSON untouched */ }
  return rawBody;
}
const _outboxApi = api;
api = async function (path, opts = {}) {
  const method = (opts.method || 'GET').toUpperCase();
  const owner = state.user?.id, session = state.session;
  if (owner != null && outboxQueueable(method, path, opts.body)) {
    opts = {...opts, body: outboxEnsureRequestKey(opts.body)};
  }
  try { return await _outboxApi(path, opts); }
  catch (err) {
    if (err instanceof TypeError && owner != null && session === state.session && outboxQueueable(method, path, opts.body)) {
      try {
        const bodyWithKey = opts.body;
        await outboxAdd({path, method, body: bodyWithKey, label: outboxLabel(path, bodyWithKey), at: Date.now(), user: owner});
        if (session === state.session) {
          notify('Saved on this device. Keep StudioOS open when you reconnect to send it.');
          outboxPaint();
        }
        return {queued: true, saved_on_phone: true};
      } catch (e) { throw new Error('Could not save on this device. Keep this form open, check storage and retry when online.'); }
    }
    throw err;
  }
};

// ------------------------------------------------------------------ sending when the connection is back
let outboxBusy = false, outboxSending = null;
async function outboxFor(owner) {
  if(owner==null)return [];
  const rows=await outboxAll();
  for(const row of rows)if(row.photo && row.expires<=Date.now())await outboxDelete(row.id);
  return rows.filter(i=>i.user===owner && (!i.photo || i.expires>Date.now()));
}

async function outboxFlush(onlyId = null) {
  const session=state.session;
  const send=()=>session===state.session && sendOutboxItems(onlyId);
  const sent=await(navigator.locks?navigator.locks.request('studioos-send',send):send());
  if(sent&&session===state.session)document.dispatchEvent(new Event('studioos-outbox-sent'));   // an open screen reads itself again
}

async function sendOutboxItems(onlyId) {
  if (outboxBusy || !state.user || state.mustSetup2fa) return;
  const owner = state.user.id, session = state.session;
  outboxBusy = true;
  let photosFull = false, sent = 0;
  try {
    const items = (await outboxFor(owner)).filter(i => onlyId == null ? !i.failed : i.failed && i.id === onlyId).sort((a, b) => a.id - b.id);
    for (const it of items) {
      if (session !== state.session) break;
      if (it.photo && photosFull) continue;
      try {
        if(it.photo && (it.expires<=Date.now() || !(await outboxFor(owner)).some(row=>row.id===it.id)))continue;
        if(session!==state.session)break;
        outboxSending = it.id;
        outboxListPaint();
        await _outboxApi(it.path, {method: it.method, body: it.body});
        await outboxDelete(it.id);
        sent += 1;
        if (session === state.session) state.outboxLast = Date.now();
      } catch (err) {
        if (session !== state.session || err instanceof TypeError || err?.status === 401) break;   // no signal or no session: nothing else can go either
        if (it.photo && err?.status === 429) { photosFull = true; continue; }                       // the hourly photo limit: reports and tasks still go
        if ([425, 429, 502, 503, 504].includes(err?.status)) continue;                              // busy, or a photo whose snag has not arrived yet: tried again on the next pass
        if(it.photo && !(await outboxFor(owner)).some(row=>row.id===it.id))continue;
        if(session!==state.session)break;
        await outboxPut({...it, failed: true, reason: String(err.message || 'Refused').slice(0, 200)});   // the server said no: show it, do not retry
      }
    }
  } catch (e) { /* storage unavailable */ }
  outboxSending = null;
  outboxBusy = false;
  outboxPaint();
  return sent;
}

// The full list opens from the notice and stays current while it is open.
async function outboxListHtml() {
  const items = await outboxFor(state.user?.id), offline = navigator.onLine === false;
  if (!items.length) return empty('✓', 'Everything is sent', 'Nothing is waiting on this phone.');
  return `<p class="muted">${offline ? 'There is no signal. These are safe on this phone.' : 'Keep StudioOS open until the list is empty.'}</p>` + outboxRowsHtml(items, offline, outboxSending);
}
async function outboxListPaint() {
  const box = document.getElementById('outboxList');
  if (!box || !state.user) return;
  try { const html = await outboxListHtml(); if (box.isConnected) box.innerHTML = html; } catch (e) { /* storage unavailable */ }
}
async function outboxListOpen() {
  const html = await outboxListHtml();
  openSenseDrawer('Waiting to send', 'Saved on this phone, not yet in StudioOS', `<div id="outboxList" aria-live="polite">${html}</div>`,
    navigator.onLine === false ? '' : '<button type="button" class="btn btn-primary" data-outbox="flush">Send now</button>');
}

let outboxPaintTurn = 0;
async function outboxPaint() {
  const turn = ++outboxPaintTurn;
  outboxListPaint();
  const owner = state.user?.id, session = state.session;
  let items = [];
  if (owner != null) {
    try { items = await outboxFor(owner); } catch (e) { /* none */ }
  }
  if (turn !== outboxPaintTurn || session !== state.session || owner !== state.user?.id) return;
  // Concurrent reads can both start before a notice exists. Find it only
  // after the latest read wins, and remove duplicate notices from older clients.
  const [first, ...extras] = document.querySelectorAll('#outboxChip');
  extras.forEach(extra => extra.remove());
  let chip = first;
  if (owner == null) { if (chip) chip.hidden = true; return; }
  const offline = typeof navigator !== 'undefined' && navigator.onLine === false;
  if (!items.length && !offline) { if (chip) chip.hidden = true; return; }
  if (!chip) {
    chip = document.createElement('div');
    chip.id = 'outboxChip';
    chip.className = 'notice outbox-chip';
    chip.setAttribute('role', 'status');
    const main = document.getElementById('mainContent');
    (main ? main.parentNode : document.body).insertBefore(chip, main || null);
  }
  chip.hidden = false;
  const waiting = items.filter(i => !i.failed);
  const failed = items.filter(i => i.failed);
  const sendNow = !offline && waiting.length ? ' <button type="button" class="btn btn-primary btn-sm" data-outbox="flush">Send now</button>' : '';
  chip.innerHTML = `<span>${offline ? 'Offline. ' : ''}${esc(outboxSummary(items, state.outboxLast)) || 'Nothing waiting'}</span>${items.length ? '<button type="button" class="btn btn-secondary btn-sm" data-outbox="list">See the list</button>' : ''}${sendNow}` +
    (failed.length ? '<ul>' + failed.map(item => `<li><strong>${esc(item.label || outboxLabel(item.path, item.body))}</strong>: ${esc(item.reason)}
      <button type="button" class="btn btn-secondary btn-sm" data-retry-draft="${Number(item.id)}">Retry</button>
      <button type="button" class="btn btn-secondary btn-sm" data-remove-draft="${Number(item.id)}">Discard draft</button></li>`).join('') +
      '</ul><button type="button" class="btn btn-secondary btn-sm" data-outbox="discard">Discard what could not be sent</button>' : '');
}

document.addEventListener('click', async e => {
  const single = e.target.closest('[data-retry-draft],[data-remove-draft]');
  if (single && !outboxBusy) {
    const session = state.session, owner = state.user?.id;
    const id = Number(single.dataset.retryDraft || single.dataset.removeDraft);
    if (single.dataset.retryDraft) return outboxFlush(id);
    if (!await askConfirm('Discard this draft permanently?', 'Discard')) return;
    const items = await outboxFor(owner);
    if (session === state.session && items.some(i => i.failed && i.id === id)) await outboxDelete(id);
    return outboxPaint();
  }
  if (e.target.closest('[data-outbox="list"]')) { outboxListOpen().catch(() => notify('This list could not be read from the phone.', true)); return; }
  const flushBtn = e.target.closest('[data-outbox="flush"]');
  if (flushBtn) {
    if (flushBtn.disabled) return;
    flushBtn.disabled = true;
    flushBtn.textContent = 'Sending…';
    try { await outboxFlush(); }
    finally { if (flushBtn.isConnected) { flushBtn.disabled = false; flushBtn.textContent = 'Send now'; } }
    return;
  }
  const b = e.target.closest('[data-outbox="discard"]');
  if (!b) return;
  if (typeof askConfirm === 'function' && !await askConfirm('Discard all drafts that could not be sent? This cannot be undone.', 'Discard')) return;
  const session = state.session;
  for (const i of (await outboxFor(state.user?.id)).filter(x => x.failed)) {
    if (session !== state.session) break;
    await outboxDelete(i.id);
  }
  outboxPaint();
});
window.addEventListener('online', () => { outboxFlush(); });
window.addEventListener('offline', () => { outboxPaint(); });
setInterval(() => { if (navigator.onLine !== false) outboxFlush(); }, 60000);

const _outboxRender = render;
render = function () {
  _outboxRender();
  outboxPaint();
  if (!state.outboxStarted && state.user) { state.outboxStarted = true; outboxFlush(); }
};

// Signing in is the moment waiting drafts can go. The project page draws itself without the render above, so it cannot be relied on.
const _outboxSignedIn = signedIn;
signedIn = function (r) {
  _outboxSignedIn(r);
  state.outboxStarted = true;
  outboxFlush();
};

if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => { /* the app works without it */ }); });
}

// Photos still waiting on this phone for this person. Sign out asks about them; a session that ends by itself leaves them alone.
async function outboxUnsentPhotos(owner) {
  return (await outboxFor(owner)).filter(row => row.photo).length;
}

async function clearOfflinePhotos(owner) {
  if(owner==null)return;
  for(const row of await outboxAll())if(row.photo&&row.user===owner)await outboxDelete(row.id);
}

// The photo belongs to the person who took it. It is kept even if their session ended while it was being sent: only they can see or send it.
async function queueSnagPhoto(target,path,body) {
  if(target.owner==null)return;
  const at=Date.now();
  try {
    await outboxAdd({path,body,at,user:target.owner,method:'POST',photo:true,expires:at+OUTBOX_PHOTO_KEEP_MS,
      label:(target.title||'Snag #'+target.id)+' · '+target.slot+' photo'});
  } catch (_) { throw new Error('Photo could not be stored. Keep the original and retry online.'); }
  if(target.session!==state.session)return;
  notify('Photo saved on this phone. It is sent when you have signal.');
  outboxPaint();
}

setInterval(()=>outboxPaint(),60000);
