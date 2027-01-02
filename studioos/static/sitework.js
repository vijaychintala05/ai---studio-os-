'use strict';
/* Site work: what a site supervisor and the manager do on site. One screen per project with four parts: Today, Snags, Checklists and
   Reports. It is off for every project until a manager switches it on, and the older screens stay as they were.
   The same screen works with no signal: it draws from the copy kept on this phone for 24 hours (sitestore below), and what is saved
   waits in the outbox (outbox.js) under the person who saved it. The server checks every save again (sitework_rules.py).
   Loaded after outbox.js, projectpage.js and before offline.js. No inline styles (strict CSP). */

const SW_KEEP_MS = 24 * 60 * 60 * 1000;
const SW_RESULTS = {pass: 'Pass', fail: 'Fail', na: 'Not needed'};
const SW_STEP_WORDS = {reported: 'Reported', started: 'Started', fixed: 'Marked fixed', sent_back: 'Sent back', verified: 'Verified', reopened: 'Reopened', corrected: 'Changed', comment: 'Comment'};
const SW_TONES = {'Open': 'warn', 'In progress': 'info', 'Resolved': 'info', 'Closed': 'ok'};
const SW_TABS = [['today', 'Today'], ['snags', 'Snags'], ['checks', 'Checklists'], ['reports', 'Reports']];

// ------------------------------------------------------------------ what the lists show (pure, tested with node)
function swSort(snags, today) {   // overdue first, then by date, then by how serious
  const rank = {Critical: 0, High: 1, Medium: 2, Low: 3};
  return [...snags].sort((a, b) => (a.due_date || '9999').localeCompare(b.due_date || '9999') || rank[a.severity] - rank[b.severity] || b.id - a.id);
}
function swFilter(snags, filter, me) {
  if (filter === 'mine') return snags.filter(s => s.owner === me && ['Open', 'In progress'].includes(s.status));
  if (filter === 'open') return snags.filter(s => ['Open', 'In progress'].includes(s.status));
  if (filter === 'check') return snags.filter(s => s.status === 'Resolved');
  if (filter === 'done') return snags.filter(s => s.status === 'Closed');
  return snags;
}
function swCheckCount(check) {
  const done = check.items.filter(i => i.result).length, failed = check.items.filter(i => i.result === 'fail').length;
  return {done, failed, total: check.items.length, words: `${done} of ${check.items.length} done${failed ? ` · ${failed} failed` : ''}`};
}
// What is still waiting on the phone, read from the outbox rows, so a list never pretends a change has reached StudioOS.
function swWaiting(rows, pid) {
  const out = {snags: [], steps: {}, reports: 0, checks: {}, newChecks: 0};
  for (const row of rows) {
    if (row.path !== '/api/site/save') continue;
    let body;
    try { body = JSON.parse(row.body); } catch (e) { continue; }
    if (body.data?.project_id !== pid) continue;
    if (body.kind === 'snag') out.snags.push({title: body.data.title, place: body.data.place || '', failed: !!row.failed});
    if (body.kind === 'snag_step') out.steps[body.data.record_id] = body.data.step;
    if (body.kind === 'report') out.reports += 1;
    if (body.kind === 'check') { if (body.data.check_id) out.checks[body.data.check_id] = true; else out.newChecks += 1; }
  }
  return out;
}
function swUsable(kept, now) { return !!(kept && kept.data && now - kept.at >= 0 && now - kept.at < SW_KEEP_MS); }

// ------------------------------------------------------------------ the copy kept on this phone (IndexedDB, one per person and project)
let siteStoreDb = null;
function siteStoreOpen() {
  if (siteStoreDb) return Promise.resolve(siteStoreDb);
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) { reject(new Error('no storage')); return; }
    const req = indexedDB.open('studioos-site', 1);
    req.onupgradeneeded = () => { req.result.createObjectStore('packs'); req.result.createObjectStore('sheets'); };
    req.onsuccess = () => { siteStoreDb = req.result; resolve(siteStoreDb); };
    req.onerror = () => reject(req.error);
  });
}
function siteStoreTx(store, mode, fn) {
  return siteStoreOpen().then(db => new Promise((resolve, reject) => {
    const tx = db.transaction(store, mode), req = fn(tx.objectStore(store));
    tx.oncomplete = () => resolve(req?.result);
    tx.onerror = tx.onabort = () => reject(tx.error || new Error('Phone storage failed'));
  }));
}
const sitePackKeep = (owner, pid, data) => siteStoreTx('packs', 'readwrite', s => s.put({at: Date.now(), data}, `${owner}:${pid}`));
async function sitePackFor(owner, pid) {
  const kept = await siteStoreTx('packs', 'readonly', s => s.get(`${owner}:${pid}`));
  if (swUsable(kept, Date.now())) return kept;
  if (kept) await siteStoreTx('packs', 'readwrite', s => s.delete(`${owner}:${pid}`));
  return null;
}
async function siteStoreClear() {
  for (const name of ['packs', 'sheets']) await siteStoreTx(name, 'readwrite', s => s.clear());
}

// ------------------------------------------------------------------ state and loading
const sw = {data: null, pid: null, tab: 'today', filter: 'open', loading: false, error: '', keptAt: 0, host: null, owner: null, waiting: swWaiting([], 0), photos: [], request: 0};
const swMore = {tabs: {}, snag: () => '', photo: null, over: () => '', saved: () => {}};          // the drawing and markup screens add their parts here
const swProject = () => sw.data?.project;
const swOffline = () => !state.user;                                   // the no-signal screen: nobody is signed in
const swHost = () => sw.host?.isConnected ? sw.host : state.user && state.view === 'sitework' ? $('mainContent') : null;

async function swReadWaiting() {
  try { sw.waiting = swWaiting(await outboxFor(sw.owner), sw.pid); } catch (e) { sw.waiting = swWaiting([], 0); }
}
async function swLoad(pid = sw.pid) {
  const session = state.session, turn = ++sw.request;
  sw.loading = true;
  sw.error = '';
  sw.owner = state.user.id;
  try {
    const data = await api('/api/site/home' + (pid ? '?project_id=' + Number(pid) : ''));
    if (session !== state.session || turn !== sw.request) return;
    sw.data = data;
    sw.keptAt = 0;
    sw.pid = data.project?.id || null;
    if (data.project?.on) sitePackKeep(state.user.id, sw.pid, data).catch(() => { /* no room: the screen still works with signal */ });
  } catch (err) {
    if (session !== state.session || turn !== sw.request) return;
    const kept = err instanceof TypeError && pid ? await sitePackFor(sw.owner, pid).catch(() => null) : null;
    if (kept) { sw.data = kept.data; sw.keptAt = kept.at; sw.pid = pid; }
    else if (!sw.data || sw.data.project?.id !== pid) { sw.data = null; sw.error = err instanceof TypeError ? 'There is no signal and this site is not on this phone yet.' : err.message; }
    else sw.error = err instanceof TypeError ? '' : err.message;
  }
  await swReadWaiting();
  if (turn !== sw.request) return;
  sw.loading = false;
  swPaint();
}
// The no-signal screen lends its own box and the copy on the phone.
async function swMountKept(host, kept, owner) {
  Object.assign(sw, {host, data: kept.data, keptAt: kept.at, pid: kept.data.project.id, owner, error: '', loading: false});
  await swReadWaiting();
  swPaint();
}
function swPaint() {
  const host = swHost();
  if (!host) return;
  host.innerHTML = swView();
}

// ------------------------------------------------------------------ the screen
const swChip = (words, tone) => `<span class="sw-chip sw-${tone}">${esc(words)}</span>`;
function swThumb(photo, cls = 'sw-thumb') {
  return `<span class="sw-pic"><img class="${cls}" src="${esc(photo.url)}" alt="${photo.slot === 'after' ? 'After' : photo.slot === 'before' ? 'Before' : 'Photo'}${photo.markup ? ', with marks' : ''}" loading="lazy">${swMore.over(photo.markup)}</span>`;
}
function swSnagCard(s) {
  const late = s.due_date && s.due_date < sw.data.today && ['Open', 'In progress'].includes(s.status), waits = sw.waiting.steps[s.id];
  const pic = [...s.photos].reverse().find(p => p.slot !== 'after') || s.photos[0];
  const facts = [s.place, s.trade, s.contractor].filter(Boolean).join(' · ');
  return `<li><button type="button" class="sw-card" data-sw="snag" data-id="${Number(s.id)}">${pic ? swThumb(pic) : `<span class="sw-thumb sw-nothumb">${icon('snag', 22)}</span>`}
    <span class="sw-card-text"><strong>${esc(s.title)}</strong>${facts ? `<span class="muted">${esc(facts)}</span>` : ''}
    <span class="sw-chips">${waits ? swChip(`${SW_STEP_WORDS[waits]}, not sent yet`, 'warn') : swChip(s.status_word, SW_TONES[s.status] || 'info')}
    ${['High', 'Critical'].includes(s.severity) ? swChip(s.severity, 'bad') : ''}${s.due_date && ['Open', 'In progress'].includes(s.status) ? `<span class="sw-due${late ? ' sw-late' : ''}">${late ? 'Overdue ' : 'By '}${esc(dayText(s.due_date))}</span>` : ''}</span>
    ${s.sent_back ? `<span class="sw-back">Sent back: ${esc(s.sent_back)}</span>` : ''}</span></button></li>`;
}
const swList = (rows, none) => rows.length ? `<ul class="sw-list">${rows.map(swSnagCard).join('')}</ul>` : `<p class="sw-none">${none}</p>`;
function swNewSnags() {
  return sw.waiting.snags.length ? `<ul class="sw-list">${sw.waiting.snags.map(s => `<li class="sw-card sw-wait"><span class="sw-thumb sw-nothumb">${icon('offline', 22)}</span>
    <span class="sw-card-text"><strong>${esc(s.title)}</strong>${s.place ? `<span class="muted">${esc(s.place)}</span>` : ''}<span class="sw-chips">${swChip(s.failed ? 'Needs you: open Waiting to send' : 'On this phone, not sent yet', s.failed ? 'bad' : 'warn')}</span></span></li>`).join('')}</ul>` : '';
}

function swToday(p) {
  const d = sw.data, mine = swSort(swFilter(p.snags, 'mine', d.me), d.today), check = swSort(swFilter(p.snags, 'check'), d.today);
  const sent = p.reports.some(r => r.date === d.today), waiting = sw.waiting.reports > 0;
  return `<div class="sw-actions"><button type="button" class="btn btn-primary sw-big" data-sw="new-snag">${icon('snag', 22)} Report a snag</button>
    ${d.can_report ? `<button type="button" class="btn btn-secondary sw-big" data-sw="new-report">${icon('report', 22)} <span>Daily report<small>${sent ? 'Sent today' : waiting ? 'On this phone, not sent yet' : 'Not sent today'}</small></span></button>` : ''}</div>
    ${swNewSnags()}
    ${d.can_manage || check.length ? `<section class="sw-part"><h2>${d.can_manage ? 'To check' : 'Waiting for a manager to check'} <span class="sw-count">${check.length}</span></h2>
      ${swList(check, d.can_manage ? 'No fixes are waiting for you.' : '')}</section>` : ''}
    <section class="sw-part"><h2>Yours to fix <span class="sw-count">${mine.length}</span></h2>${swList(mine, 'Nothing is waiting for you on this site.')}</section>`;
}
function swSnags(p) {
  const pills = [['open', 'Open'], ['check', 'To check'], ['done', 'Verified'], ['mine', 'Mine']];
  const rows = swSort(swFilter(p.snags, sw.filter, sw.data.me), sw.data.today);
  return `<div class="sw-actions"><button type="button" class="btn btn-primary sw-big" data-sw="new-snag">${icon('snag', 22)} Report a snag</button></div>
    <div class="sw-pills" role="group" aria-label="Show">${pills.map(([k, w]) => `<button type="button" class="sw-pill" data-sw="filter" data-key="${k}" aria-pressed="${sw.filter === k}">${w} ${swFilter(p.snags, k, sw.data.me).length}</button>`).join('')}</div>
    ${sw.filter === 'open' ? swNewSnags() : ''}${swList(rows, 'No snags here.')}
    ${swOffline() || !p.snags.length ? '' : `<details class="sw-more"><summary>Snag list as a PDF</summary><p class="muted">To print or give to a contractor. It has no amounts. StudioOS does not send it to anybody.</p>
      <div class="field"><label for="swPdfShow">Which snags</label><select class="form-input" id="swPdfShow"><option value="open">Open</option><option value="check">Fixed, to check</option><option value="done">Verified</option><option value="all">All</option></select></div>
      ${p.contractors.length ? `<div class="field"><label for="swPdfWho">Contractor</label><select class="form-input" id="swPdfWho"><option value="">Everybody</option>${p.contractors.map(c => `<option value="${Number(c.id)}">${esc(c.name)}</option>`).join('')}</select></div>` : ''}
      <label class="sw-tick"><input type="checkbox" id="swPdfPhotos" checked> With photos</label><button type="button" class="btn btn-secondary" data-sw="pdf">Open the PDF</button></details>`}`;
}
function swChecks(p) {
  const card = c => { const n = swCheckCount(c);
    return `<li><button type="button" class="sw-card" data-sw="check" data-id="${Number(c.id)}"><span class="sw-card-text"><strong>${esc(c.name)}</strong>
      <span class="muted">${esc([c.place, swTime(c.created_at), c.by].filter(Boolean).join(' · '))}</span>
      <span class="sw-chips">${swChip(n.words, n.failed ? 'bad' : n.done === n.total ? 'ok' : 'info')}${sw.waiting.checks[c.id] ? swChip('Changes not sent yet', 'warn') : ''}</span></span></button></li>`; };
  const half = p.checks.filter(c => { const n = swCheckCount(c); return n.done < n.total; }), cards = p.checks.filter(c => !half.includes(c)).map(card).join('');
  return `<section class="sw-part"><h2>Start a checklist</h2>${p.checklists.length ? `<div class="sw-grid">${p.checklists.map(t =>
      `<button type="button" class="btn btn-secondary sw-pick" data-sw="start-check" data-id="${Number(t.id)}"><span>${esc(t.name)}<small>${t.items.length} lines${t.trade ? ' · ' + esc(t.trade) : ''}</small></span></button>`).join('')}</div>`
      : `<p class="sw-none">${sw.data.can_manage ? 'Add the first checklist, for example False ceiling or Painting.' : 'A manager has not added any checklists yet.'}</p>`}
    ${sw.data.can_manage && !swOffline() ? `<div class="row-actions"><button type="button" class="btn btn-secondary" data-sw="edit-list">Add a checklist</button>${p.checklists.length ? `<label class="sw-inline">Change one
      <select class="form-input" data-sw-edit-list><option value="">Choose…</option>${p.checklists.map(t => `<option value="${Number(t.id)}">${esc(t.name)}</option>`).join('')}</select></label>` : ''}</div>` : ''}</section>
    ${half.length ? `<section class="sw-part"><h2>Not finished yet <span class="sw-count">${half.length}</span></h2><ul class="sw-list">${half.map(card).join('')}</ul></section>` : ''}
    <section class="sw-part"><h2>Done on this site</h2>${sw.waiting.newChecks ? `<p class="sw-note">${sw.waiting.newChecks} on this phone, not sent yet.</p>` : ''}${cards ? `<ul class="sw-list">${cards}</ul>` : '<p class="sw-none">None yet.</p>'}</section>`;
}
// Each part of a report on its own row, with its name in bold.
const swNote = note => `<p>${String(note || '').split('\n').map(line => { const m = /^([A-Z][^:]{2,40}): (.*)$/.exec(line); return m ? `<strong>${esc(m[1])}</strong> ${esc(m[2])}` : esc(line); }).join('\n')}</p>`;
function swReports(p) {
  const sent = p.reports.some(r => r.date === sw.data.today) || sw.waiting.reports > 0;
  const rows = p.reports.map(r => `<li class="sw-report"><h3>${esc(dayText(r.date))}${r.by ? ` <span class="muted">${esc(r.by)}</span>` : ''}</h3>${swNote(r.note)}
    ${(r.plan || []).filter(x => x.needs_task).map(x => `<span class="sw-chips">${swChip('Needs a task: ' + x.text, 'warn')}</span>`).join('')}
    ${r.photos.length ? `<div class="sw-strip">${r.photos.map(ph => `<button type="button" class="sw-shot" data-sw="photo" data-url="${esc(ph.url)}" data-kind="site" data-id="${Number(ph.id)}">${swThumb(ph)}</button>`).join('')}</div>` : ''}
    <div class="row-actions">${r.problems ? `<button type="button" class="btn btn-secondary" data-sw="snag-from-report" data-id="${Number(r.id)}">Make a snag from the problem</button>` : ''}
    ${r.can_correct && r.workers ? `<button type="button" class="btn btn-secondary" data-sw="correct-report" data-id="${Number(r.id)}">Correct this report</button>` : ''}</div></li>`).join('');
  return `${sw.data.can_report ? `<div class="sw-actions"><button type="button" class="btn btn-primary sw-big" data-sw="new-report">${icon('report', 22)} ${sent ? 'Write another report' : "Write today's report"}</button></div>${sent ? '<p class="sw-note">Today’s report is sent.</p>' : ''}` : ''}
    ${sw.waiting.reports ? `<p class="sw-note">${sw.waiting.reports} on this phone, not sent yet.</p>` : ''}<ul class="sw-list">${rows || '<li class="sw-none">No reports yet.</li>'}</ul>`;
}

function swView() {
  const d = sw.data, p = d?.project, offline = swOffline();
  const choices = (d?.projects || []).filter(x => x.on || d.can_manage || x.id === p?.id);
  const head = offline ? '' : `<header class="sw-head"><h1>Site work</h1>${choices.length ? `<div class="field"><label for="swProject">Site</label><select class="form-input" id="swProject">
    ${p ? '' : '<option value="">Choose a site…</option>'}${choices.map(x => `<option value="${Number(x.id)}"${x.id === p?.id ? ' selected' : ''}>${esc(x.name)}${x.on ? '' : ' (off)'}</option>`).join('')}</select></div>` : ''}</header>`;
  if (!d) return `<div class="sw-page">${head}${sw.error ? `<div class="notice fail" role="alert"><span>${esc(sw.error)}</span><button type="button" class="btn btn-secondary" data-sw="reload">Try again</button></div>` : uiLoading(4)}</div>`;
  if (!p) return `<div class="sw-page">${head}${empty('', 'No site is switched on yet', d.can_manage ? 'Choose a site above and switch site work on.' : 'A manager switches site work on for each site.')}</div>`;
  if (!p.on) return `<div class="sw-page">${head}<section class="panel panel-body sw-off"><h2>Site work is off for ${esc(p.name)}</h2>
    <p>Switch it on to report snags with photos, check fixes, fill in checklists and write daily reports for this site. Nothing already saved changes, and you can switch it off again.</p>
    ${d.can_manage ? '<button type="button" class="btn btn-primary" data-sw="switch" data-on="1">Switch on for this site</button>' : '<p class="muted">Ask a manager to switch it on.</p>'}</section></div>`;
  const part = {today: swToday, snags: swSnags, checks: swChecks, reports: swReports, ...swMore.tabs}[sw.tab] || swToday;
  return `<div class="sw-page">${head}${sw.error ? `<div class="notice fail" role="alert"><span>${esc(sw.error)}</span></div>` : ''}
    ${sw.keptAt && !offline ? `<p class="sw-note" role="status">No signal. This is the copy from ${esc(outboxWhen(sw.keptAt))}. What you save waits on this phone.</p>` : ''}
    <nav class="sw-tabs" aria-label="Site work">${SW_TABS.map(([k, w]) => `<button type="button" data-sw="tab" data-key="${k}"${sw.tab === k ? ' aria-current="page"' : ''}>${w}</button>`).join('')}</nav>
    ${part(p)}
    ${d.can_manage && !offline ? '<details class="sw-more"><summary>Site work settings</summary><p>Switching off hides these screens for this site. Everything saved stays.</p><button type="button" class="btn btn-secondary" data-sw="switch" data-on="0">Switch off for this site</button></details>' : ''}</div>`;
}

// ------------------------------------------------------------------ sheets (one dialog, used by every form here)
let swSheetPhotos = [];           // [{blob, url, item, slot}] chosen on the open form
let swSheetKey = '';              // one key for one form, so a double tap or a retry saves once
let swSheetDone = null;           // what the form does when it is sent
function swSheet(title, body, foot, onSubmit) {
  let box = document.getElementById('swSheet');
  if (!box) {
    box = document.createElement('dialog');
    box.id = 'swSheet';
    box.className = 'sw-sheet';
    box.setAttribute('aria-labelledby', 'swSheetTitle');
    document.body.append(box);
    box.addEventListener('cancel', e => { e.preventDefault(); swSheetClose(); });
  }
  swSheetPhotos = [];
  swSheetKey = formRequestKey();
  swSheetDone = onSubmit || null;
  for (const k of ['edited', 'draft', 'snag', 'after']) delete box.dataset[k];
  box.innerHTML = `<form id="swForm" novalidate><header class="sw-sheet-head"><h2 id="swSheetTitle" tabindex="-1">${esc(title)}</h2>
    <button type="button" class="sw-close" data-sw="close" aria-label="Close">${icon('close', 22)}</button></header>
    <div class="sw-sheet-body">${body}<p class="auth-error" id="swError" role="alert" tabindex="-1"></p></div>${foot ? `<footer class="sw-sheet-foot">${foot}</footer>` : ''}
    <input type="file" id="swFile" accept="image/jpeg,image/png" capture="environment" hidden aria-label="Take a photo"><input type="file" id="swFiles" accept="image/jpeg,image/png" multiple hidden aria-label="Choose photos"></form>`;
  const camera = box.querySelector('[data-sw="take"]');
  swFileFor = {item: camera?.dataset.item || '', slot: camera?.dataset.slot || ''};
  if (!box.open) box.showModal();
  document.getElementById('swSheetTitle').focus();
  return box;
}
async function swSheetClose(force = false) {
  const box = document.getElementById('swSheet');
  if (!box?.open) return;
  if (!force && box.dataset.edited && !await askConfirm('Close without saving?', 'Close')) return;
  box.close();
  box.replaceChildren();
  swSheetPhotos = [];
}
function swFail(message, field) {
  const line = document.getElementById('swError');
  if (!line) { notify(message, true); return; }
  line.textContent = message;
  const place = field?.closest('fieldset, .field, [data-row]');      // said where it has to be put right, not at the end of a long form
  if (place) place.before(line);
  (field || line).focus({preventScroll: true});
  line.scrollIntoView({block: 'center'});
}
const swField = (label, name, inner) => `<div class="field"><label for="sw-${name}">${label}</label>${inner}</div>`;
const swInput = (label, name, attrs = '', value = '') => swField(label, name, `<input class="form-input" id="sw-${name}" name="${name}" value="${esc(value)}" ${attrs}>`);
const swArea = (label, name, attrs = '', value = '') => swField(label, name, `<textarea class="form-input" id="sw-${name}" name="${name}" rows="2" ${attrs}>${esc(value)}</textarea>`);
const swSelect = (label, name, rows, blank, value) => swField(label, name, `<select class="form-input" id="sw-${name}" name="${name}">${blank ? `<option value="">${blank}</option>` : ''}${rows.map(r =>
  `<option value="${esc(r.id)}"${r.id === value ? ' selected' : ''}>${esc(r.name)}</option>`).join('')}</select>`);
const swPhotoPick = (words, item = '', slot = '') => `<div class="sw-photos" data-sw-photos="${item}"><button type="button" class="btn btn-secondary sw-camera" data-sw="take" data-item="${item}" data-slot="${slot}">${icon('camera', 20)} ${words}</button>
  <button type="button" class="btn btn-secondary" data-sw="pick" data-item="${item}" data-slot="${slot}">From gallery</button><div class="sw-strip"></div></div>`;
let swFileFor = {item: '', slot: ''};
function swStrips() {
  document.querySelectorAll('#swSheet [data-sw-photos]').forEach(box => {
    box.querySelector('.sw-strip').innerHTML = swSheetPhotos.map((p, n) => String(p.item) === box.dataset.swPhotos
      ? `<span class="sw-shot"><button type="button" class="sw-shot" data-sw="photo" data-kind="new" data-n="${n}" aria-label="Draw on photo ${n + 1}">${swThumb(p)}<small>Draw on it</small></button><button type="button" class="sw-drop" data-sw="drop" data-n="${n}" aria-label="Remove photo ${n + 1}">${icon('close', 16)}</button></span>` : '').join('');
  });
}

// ------------------------------------------------------------------ saving, with or without signal
// Returns {id} when StudioOS has it, {queued: true} when it waits on this phone.
async function swSave(kind, data, key, queue = false) {
  const path = '/api/site/save', body = JSON.stringify({kind, data, request_key: key});
  if (swOffline() || queue) {
    await outboxAdd({path, method: 'POST', body, label: outboxLabel(path, body), at: Date.now(), user: sw.owner});
    return {queued: true};
  }
  const r = await api(path, {method: 'POST', body});
  if (!r.queued && !r.saved) throw new Error('This was sent for approval and is not saved yet. See Inbox, Change requests.');
  return r;
}
// A photo that cannot go now is kept on the phone. It names its snag, report or checklist by number, or by the key it was saved with.
async function swSendPhoto(target, photo) {
  const path = '/api/site/photos', body = JSON.stringify({project_id: sw.pid, owner_kind: target.kind, ...(target.id ? {owner_id: target.id} : {owner_key: target.key}),
    ...(photo.item === '' ? {} : {item_no: Number(photo.item)}), slot: photo.slot || '', filename: 'site-photo.jpg', ...(photo.markup ? {markup: photo.markup} : {}), base64: await ppBase64(photo.blob)});
  if (!swOffline() && target.id) {
    try { await api(path, {method: 'POST', body}); return true; }
    catch (err) { if (!(err instanceof TypeError) && ![401, 425, 429, 502, 503, 504].includes(err.status)) throw err; }
  }
  await outboxAdd({path, method: 'POST', body, photo: true, at: Date.now(), expires: Date.now() + OUTBOX_PHOTO_KEEP_MS, user: sw.owner, label: `${target.title} · photo`});
  return false;
}
const swWhy = err => err instanceof TypeError ? 'This needs signal. Try again when you have it.' : err.message;
async function swFinish(r, words, photosWaiting = 0) {
  await swSheetClose(true);
  const said = r.queued ? `${words} on this phone. It is sent when you have signal.` : photosWaiting ? `${words}. ${photosWaiting === 1 ? '1 photo is' : photosWaiting + ' photos are'} still waiting to send.` : `${words}.`;
  if (state.user) { notify(said); outboxPaint(); await swLoad(); swMore.saved(); }
  else { await swReadWaiting(); swPaint(); if (typeof siteOffSaid === 'function') siteOffSaid(said); }
}
async function swSendPhotos(target) {
  let waiting = 0;
  for (const p of [...swSheetPhotos]) if (!await swSendPhoto(target, p)) waiting += 1;
  return waiting;
}

// ------------------------------------------------------------------ report a snag
// From a notice: this project's snags, read fresh.
function swOpenSnags(pid) {
  if (pid && pid !== sw.pid) Object.assign(sw, {pid, data: null});
  sw.tab = 'snags';
  switchView('sitework');
}
// + New, Site snag: the project on screen (or the only one, or the last one used) and then the same form as Site work.
async function swSnagNew(projectId) {
  await swLoad(Number(projectId) || sw.pid || null);
  if (sw.error || !sw.data) { notify(sw.error || 'Site work could not be opened. Try again.', true); return; }
  if (!sw.data.projects.length) { notify('Ask your manager to add you to a project first.', true); return; }
  swSnagForm({choose: true});
}
function swSnagForm(start = {}) {
  const d = sw.data, p = swProject()?.on ? swProject() : null, due = start.due_date || '', blank = (label, rows) => [{id: '', name: label}, ...rows];
  const pick = (label, name, rows, o = {}) => fieldChip({id: 'sw-' + name, label, icon: o.icon, prefix: o.prefix, clear: o.clear, tone: o.tone, detail: o.detail, control:
    `<select class="form-input" id="sw-${name}" name="${name}"${o.required ? ' required' : ''}>${rows.map(r => `<option value="${esc(r.id)}"${o.dots ? ` class="fc-dot ${tpPriorityToneClass(r.id)}"` : ''}${String(r.id) === String(o.value ?? '') ? ' selected' : ''}>${esc(r.name)}</option>`).join('')}</select>`});
  const chosen = swProject(), project = !start.choose ? '' : pick('Project', 'project', blank('Choose a project…', d.projects), {icon: 'projects', required: true, value: !state.scope?.project_id && d.projects.length > 1 ? '' : chosen?.id});
  const lead = fcLead('sw-title', 'What is wrong', 'name="title" maxlength="200" required', {tag: 'textarea', placeholder: 'What is wrong?', value: start.title || ''});
  const ready = d.snags_ready !== false;                               // the kept copy of an older visit does not say
  if (!p || !ready) {   // something has to be set up first: say what, and let the person who can do it start from here
    const [words, button] = !ready ? ['Snags are kept in the Work pack, which is not added yet. ' + (isAdmin() ? 'Add it in Records and workflows, then come back here.' : 'Ask the owner to add it in Records and workflows.'), isAdmin() ? 'Open Records and workflows' : '']
      : !chosen ? ['Choose the project the snag is on.', '']
        : d.can_manage ? [`Site work is off for ${chosen.name}. Switch it on to report snags there. Nothing already saved changes.`, 'Switch on site work'] : [`Site work is off for ${chosen.name}. Ask a manager to switch it on.`, ''];
    swSheet('Report a snag', `<div class="fc">${ready ? `${lead}<div class="fc-chips">${project}</div>` : ''}<div class="fc-part"><p>${esc(words)}</p>
      ${button ? `<span><button type="button" class="btn btn-secondary" data-sw="${ready ? 'snag-switch' : 'snag-pack'}">${button}</button></span>` : ''}</div></div>`, '');
    fcStart(); fcMount($('swSheet'));
    $('sw-project')?.focus();
    return;
  }
  const own = new Set(p.trades.map(t => t.name.toLowerCase()));      // then the firm's trades this project has not added
  const trades = [...p.trades, ...(p.firm_trades || []).filter(n => !own.has(n.toLowerCase())).map(n => ({id: 'name:' + n, name: n}))];
  const who = p.people.some(x => x.id === d.me) ? d.me : p.people[0]?.id, levels = ['Low', 'Medium', 'High', 'Critical'].map(x => ({id: x, name: x}));
  const tray = [trades.length && ['trade', 'Trade', 'hardware'], p.contractors.length && ['contractor', 'Contractor', 'vendor'], ['detail', 'More details', 'draft']].filter(Boolean);
  swSheet('Report a snag', `<div class="fc">${start.choose ? '' : `<p class="sw-note">For ${esc(p.name)}.</p>`}${start.where ? `<p class="sw-note">Placed on ${esc(start.where)}.</p>` : ''}${lead}
    <div class="fc-chips">${project}
      ${p.rooms.length ? pick('Room', 'room_id', blank('Choose a room…', p.rooms), {icon: 'tile', required: !start.pin}) : ''}
      ${fieldChip({id: 'sw-place', label: p.rooms.length ? 'Where in the room' : 'Where', icon: 'pin', kind: 'text', control: `<input class="form-input" id="sw-place" name="place" type="text" maxlength="80"${p.rooms.length || start.pin ? '' : ' required'} placeholder="${p.rooms.length ? 'Where in the room' : 'Where is it?'}" value="${esc(start.place || '')}">`})}
      ${pick('How serious', 'severity', levels, {value: 'Medium', dots: true, tone: tpPriorityToneClass('Medium')})}
      ${pick('Who will get it fixed', 'owner', p.people, {icon: 'me', value: who})}
      ${fieldChip({id: 'sw-due_date', label: 'Fix by', icon: 'overdue', kind: 'date', prefix: true, due: true, clear: true, control: `<input class="form-input" id="sw-due_date" name="due_date" type="date" min="${esc(d.today)}" value="${esc(due)}">`})}
      ${trades.length ? pick('Trade', 'trade_id', blank('Not chosen', trades), {icon: 'hardware', prefix: true, detail: 'trade'}) : ''}
      ${p.contractors.length ? pick('Contractor', 'contractor_id', blank('Not chosen', p.contractors), {icon: 'vendor', prefix: true, detail: 'contractor'}) : ''}</div>
    ${swPhotoPick('Take a photo', '', 'before')}
    ${fcFold('detail', 'More details', '<textarea class="form-input" id="sw-detail" name="detail" rows="2" maxlength="2000" aria-label="More details"></textarea>')}
    <div class="fc-bar"><span class="fc-adds">${fcQuick(tray)}</span></div></div>`,
    '<button type="submit" class="btn btn-primary sw-big">Save snag</button>', async v => {
      if (start.choose && Number(v.project) !== sw.pid) { swFail('Choose the project the snag is on.', document.getElementById('sw-project')); return; }
      if (!v.title.trim()) { swFail('Say what is wrong.', document.getElementById('sw-title')); return; }
      if (!start.pin && !v.room_id && !v.place.trim()) { swFail('Say where it is.', document.getElementById(v.room_id === undefined ? 'sw-place' : 'sw-room_id')); return; }
      if (v.due_date && v.due_date < localTodayIso()) { swFail('Choose a date to fix it by that has not passed.', document.getElementById('sw-due_date')); return; }
      const data = {project_id: sw.pid, title: v.title.trim(), severity: v.severity, owner: Number(v.owner)};
      for (const k of ['place', 'detail', 'due_date']) if (v[k]?.trim()) data[k] = v[k].trim();
      for (const k of ['room_id', 'trade_id', 'contractor_id']) if (v[k]) data[k] = Number(v[k]);
      if (v.trade_id?.startsWith('name:')) { delete data.trade_id; data.trade = v.trade_id.slice(5); }
      for (const k of ['source', 'source_id', 'source_item', 'pin']) if (start[k] !== undefined) data[k] = start[k];
      const key = swSheetKey, r = await swSave('snag', data, key);
      const waiting = await swSendPhotos({kind: 'snag', id: r.id, key, title: data.title});
      await swFinish(r, 'Snag saved', waiting);
    });
  fcStart();
  fcMount($('swSheet'));
  $('sw-title').focus();
}
// Another project was chosen on the form: its rooms, people and contractors, with what was typed kept.
async function swSnagProject(pid) {
  const kept = swSheetPhotos, words = Object.fromEntries(new FormData($('swForm')));
  await swLoad(Number(pid));
  if (!$('swSheet')?.open) return;
  if (sw.error) { swFail(sw.error); return; }
  swSnagForm({choose: true, title: words.title, place: words.place, due_date: words.due_date});
  swSheetPhotos = kept;
  swStrips();
  for (const k of ['severity', 'detail']) if (words[k] && $('sw-' + k)) $('sw-' + k).value = words[k];
  fcReveal($('swSheet'));
  swSnagTone();
  if (words.title || kept.length) $('swSheet').dataset.edited = '1';
}
function swSnagTone() {   // how serious wears the same colours as a task's priority
  const s = $('sw-severity'), chip = s?.closest('.fchip');
  if (!chip) return;
  chip.classList.remove('tp-tone-low', 'tp-tone-medium', 'tp-tone-high', 'tp-tone-critical');
  chip.classList.add(tpPriorityToneClass(s.value));
}

// ------------------------------------------------------------------ one snag
async function swSnagOpen(id) {
  const kept = swProject().snags.find(s => s.id === id);
  let full = null;
  if (state.user) {
    try { full = await api(`/api/site/snags/${Number(id)}`); }
    catch (err) { if (!(err instanceof TypeError)) { notify(err.message, true); return; } }
  }
  const s = full?.snag || kept, d = sw.data, waits = sw.waiting.steps[id];
  if (!s) return;
  const facts = [['Where', s.place], ['Trade', s.trade], ['Contractor', s.contractor], ['Fixing it', s.owner_name], ['Fix by', s.due_date ? dayText(s.due_date) : ''], ['Reported by', s.raised_by], ['Fixed by', s.fixed_by_name], ['Checked by', s.verified_by_name]].filter(f => f[1]);
  const open = ['Open', 'In progress'].includes(s.status), own = s.fixed_by === d.me;
  const foot = waits ? '' : open ? '<button type="button" class="btn btn-primary sw-big" data-sw="fix">Mark fixed</button>'
    : s.status === 'Resolved' && d.can_manage && !own ? '<button type="button" class="btn btn-secondary sw-big" data-sw="step" data-step="sent_back">Send back</button><button type="button" class="btn btn-primary sw-big" data-sw="step" data-step="verified">Verify fix</button>'
    : s.status === 'Closed' && d.can_manage ? '<button type="button" class="btn btn-secondary sw-big" data-sw="step" data-step="reopened">Reopen</button>' : '';
  const box = swSheet(s.title, `<p class="sw-chips">${swChip(waits ? `${SW_STEP_WORDS[waits]}, not sent yet` : s.status_word, waits ? 'warn' : SW_TONES[s.status] || 'info')}${swChip(s.severity, ['High', 'Critical'].includes(s.severity) ? 'bad' : 'info')}</p>
    ${s.sent_back ? `<p class="sw-back">Sent back: ${esc(s.sent_back)}</p>` : ''}
    ${s.status === 'Resolved' && own && d.can_manage ? '<p class="sw-note">You marked this fixed, so somebody else checks it.</p>' : ''}
    ${s.photos.length ? `<div class="sw-gallery">${s.photos.map(ph => `<button type="button" class="sw-shot" data-sw="photo" data-url="${esc(ph.url)}" data-kind="snag" data-id="${Number(ph.id)}">${swThumb(ph, 'sw-photo')}<small>${ph.slot === 'after' ? 'After' : ph.slot === 'before' ? 'Before' : 'Photo'}</small></button>`).join('')}</div>` : '<p class="sw-none">No photos yet.</p>'}
    ${s.detail ? `<p>${esc(s.detail)}</p>` : ''}<dl class="sw-facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
    ${swMore.snag(s)}
    ${full ? `<div class="row-actions">${full.can_change ? '<button type="button" class="btn btn-secondary" data-sw="snag-edit">Change this snag</button>' : ''}<button type="button" class="btn btn-secondary" data-sw="snag-comment">Add a comment</button></div>` : ''}
    ${full ? `<section class="sw-part"><h3>History</h3><ol class="sw-steps">${full.steps.map(x => `<li><strong>${SW_STEP_WORDS[x.step]}</strong> <span class="muted">${esc([x.by, swTime(x.at)].filter(Boolean).join(' · '))}</span>${x.note ? `<p>${esc(x.note)}</p>` : ''}</li>`).join('')}</ol></section>`
      : '<p class="muted">The history needs signal.</p>'}`, foot);
  box.dataset.snag = id;
  sw.snagOpen = s;
  box.dataset.after = full?.has_after_photo ? '1' : '';
}
const swTime = iso => iso ? time(iso) : '';
function swFixForm(id, hasAfter) {
  const s = swProject().snags.find(x => x.id === id);
  swSheet('Mark fixed', `<p>${esc(s?.title || '')}</p>${swPhotoPick(hasAfter ? 'Take another photo' : 'Take a photo of the fix', '', 'after')}${hasAfter ? '<p class="muted">A photo of the fix is already here.</p>' : ''}
    ${swArea('What was done (optional)', 'note', 'maxlength="1000"')}`, '<button type="submit" class="btn btn-primary sw-big">Save as fixed</button>', async v => {
    if (!swSheetPhotos.length && !hasAfter) { swFail('Take a photo of the finished fix.', document.querySelector('#swSheet [data-sw="take"]')); return; }
    const waiting = await swSendPhotos({kind: 'snag', id, title: s?.title || 'Snag #' + id});       // the photo goes first: the server asks for it
    const r = await swSave('snag_step', {project_id: sw.pid, record_id: id, step: 'fixed', ...(v.note.trim() ? {note: v.note.trim()} : {})}, swSheetKey, waiting > 0 && !hasAfter);
    await swFinish(r, 'Marked fixed');
  });
}
function swSnagComment(id) {
  swSheet('Add a comment', `<p>${esc(sw.snagOpen?.title || '')}</p>${swArea('Comment', 'comment', 'maxlength="2000" required')}`,
    '<button type="submit" class="btn btn-primary sw-big">Save comment</button>', async v => {
      if (!v.comment.trim()) { swFail('Write the comment first.', document.getElementById('sw-comment')); return; }
      await swFinish(await swSave('snag_edit', {project_id: sw.pid, record_id: id, comment: v.comment.trim()}, swSheetKey), 'Comment saved');
    });
}
// Put right what was reported. Only what changed is sent, and the history says what it was.
function swSnagEdit(id) {
  const s = sw.snagOpen, p = swProject();
  if (!s || s.id !== id) return;
  const had = {title: s.title, severity: s.severity, owner: String(s.owner || ''), due_date: s.due_date || '', place: s.place || '', trade: s.trade || '', contractor_id: String(s.contractor_id || ''), detail: s.detail || ''};
  const names = [...new Set([...p.trades.map(t => t.name), ...(p.firm_trades || []), had.trade].filter(Boolean))].map(n => ({id: n, name: n}));
  const people = p.people.some(x => String(x.id) === had.owner) || !had.owner ? p.people : [{id: had.owner, name: s.owner_name}, ...p.people];
  const levels = ['Low', 'Medium', 'High', 'Critical'].map(x => ({id: x, name: x}));
  const pick = (label, name, rows, blank) => swField(label, name, `<select class="form-input" id="sw-${name}" name="${name}">${blank ? `<option value="">${blank}</option>` : ''}${rows.map(r => `<option value="${esc(r.id)}"${String(r.id) === had[name] ? ' selected' : ''}>${esc(r.name)}</option>`).join('')}</select>`);
  swSheet('Change this snag', `${swArea('What is wrong', 'title', 'maxlength="200" required', had.title)}
    ${p.rooms.length ? swSelect('Move it to another room', 'room_id', p.rooms, 'Keep it where it is') : ''}${swInput('Where', 'place', 'maxlength="170"', had.place)}
    ${pick('How serious', 'severity', levels)}${pick('Who will get it fixed', 'owner', people)}${swInput('Fix by', 'due_date', 'type="date"', had.due_date)}
    ${names.length ? pick('Trade', 'trade', names, 'Not chosen') : ''}${p.contractors.length ? pick('Contractor', 'contractor_id', p.contractors, 'Not chosen') : ''}
    ${swArea('More details', 'detail', 'maxlength="2000"', had.detail)}`, '<button type="submit" class="btn btn-primary sw-big">Save changes</button>', async v => {
    const data = {project_id: sw.pid, record_id: id};
    for (const k of Object.keys(had)) if (v[k] !== undefined && v[k].trim() !== had[k]) data[k] = ['owner', 'contractor_id'].includes(k) ? Number(v[k]) || null : v[k].trim();
    if (v.room_id) { data.room_id = Number(v.room_id); data.place = v.place.trim() === had.place ? '' : v.place.trim().slice(0, 80); }
    if (data.due_date && data.due_date < localTodayIso()) { swFail('Choose a date to fix it by that has not passed.', document.getElementById('sw-due_date')); return; }
    if (Object.keys(data).length === 2) { swFail('Nothing has changed.'); return; }
    await swFinish(await swSave('snag_edit', data, swSheetKey), 'Snag changed');
  });
}
function swStepForm(id, step) {
  const s = swProject().snags.find(x => x.id === id), back = step === 'sent_back';
  swSheet(back ? 'Send back' : 'Reopen', `<p>${esc(s?.title || '')}</p>${swArea(back ? 'What still needs doing' : 'Why it is open again', 'note', 'maxlength="1000" required')}`,
    `<button type="submit" class="btn btn-primary sw-big">${back ? 'Send back' : 'Reopen snag'}</button>`, async v => {
      if (!v.note.trim()) { swFail('Give the reason, so it can be put right.', document.getElementById('sw-note')); return; }
      await swFinish(await swSave('snag_step', {project_id: sw.pid, record_id: id, step, note: v.note.trim()}, swSheetKey), back ? 'Sent back' : 'Reopened');
    });
}

// ------------------------------------------------------------------ the daily report
const SW_TRADES = ['Carpenter', 'Electrician', 'Plumber', 'Painter', 'Mason', 'Tile layer', 'False ceiling', 'Polisher', 'Helper'];
const SW_OUTCOMES = {done: 'Done', partly: 'Partly', not_done: 'Not done'};
const swDraftKey = () => `studioos-sitework-report:${sw.owner}:${sw.pid}`;
function swDraft(value) {   // a half-written report stays on this phone until it is saved
  try {
    if (value === undefined) return swDraftShape(JSON.parse(localStorage.getItem(swDraftKey()) || 'null'));
    if (value) localStorage.setItem(swDraftKey(), JSON.stringify(value)); else localStorage.removeItem(swDraftKey());
  } catch (e) { /* storage unavailable */ }
  return null;
}
let swRowNo = 0;
let swReportStart = {};           // {report} when a saved report is being corrected
const swMoreOf = (row, keys) => keys.some(k => row[k]) ? ' open' : '';
const swDrop = words => `<button type="button" class="sw-close sw-row-drop" data-sw="row-drop" aria-label="${words}">${icon('close', 18)}</button>`;
function swCell(label, n, key, value, attrs = '') {
  return `<div class="field"><label for="swr-${n}-${key}">${label}</label><input class="form-input" id="swr-${n}-${key}" data-f="${key}" value="${esc(value ?? '')}" ${attrs}></div>`;
}
function swCellPick(label, n, key, rows, blank, value) {
  const gone = value && !rows.some(r => String(r.id) === String(value));       // a finished task or an old room stays chosen on a correction
  return `<div class="field"><label for="swr-${n}-${key}">${label}</label><select class="form-input" id="swr-${n}-${key}" data-f="${key}"><option value="">${blank}</option>${gone ? `<option value="${esc(value)}" selected>The one chosen before</option>` : ''}${rows.map(r =>
    `<option value="${esc(r.id)}"${String(r.id) === String(value ?? '') ? ' selected' : ''}>${esc(r.name)}</option>`).join('')}</select></div>`;
}
function swLineRow(kind, row = {}) {   // one line of work: done today, or planned
  const p = swProject(), n = ++swRowNo, plan = kind === 'plan', tasks = p.tasks || [];
  const rooms = p.rooms.length ? swCellPick('Room', n, 'room_id', p.rooms, 'Choose a room…', row.room_id) : swCell('Where', n, 'place', row.place, 'maxlength="80"');
  return `<div class="sw-row" data-row="${kind}"${row.plan_line_id ? ` data-line="${Number(row.plan_line_id)}"` : ''}><div class="sw-row-top"><div class="field"><label for="swr-${n}-text">${plan ? 'Work planned' : 'Work done'}</label>
      <textarea class="form-input" id="swr-${n}-text" data-f="text" rows="1" maxlength="1000" placeholder="${plan ? 'e.g. Start wall tiling' : 'e.g. Ceiling framing finished'}">${esc(row.text || '')}</textarea></div>${swDrop(plan ? 'Remove this plan line' : 'Remove this work line')}</div>
    <details class="sw-more"${swMoreOf(row, ['trade', 'room_id', 'place', 'task_id', 'workers_needed', 'materials_needed', 'needs_task'])}><summary>${plan ? 'Trade, room, workers, materials, task' : 'Trade, room, task'}</summary><div class="sw-cells">
      ${swCell('Trade', n, 'trade', row.trade, 'maxlength="80" list="swTrades" autocomplete="off"')}${rooms}
      ${plan ? swCell('Workers needed', n, 'workers_needed', row.workers_needed, 'type="number" inputmode="numeric" min="1" max="999" step="1"') + swCell('Materials needed', n, 'materials_needed', row.materials_needed, 'maxlength="400"') : ''}
      ${tasks.length || row.task_id ? swCellPick('Task', n, 'task_id', tasks, 'No task', row.task_id) : ''}
      ${plan ? `<label class="sw-tick"><input type="checkbox" data-f="needs_task"${row.needs_task ? ' checked' : ''}> Needs a task (a manager will see this)</label>` : ''}</div></details></div>`;
}
function swWorkerRow(row = {}) {
  const p = swProject(), n = ++swRowNo;
  return `<div class="sw-row sw-worker" data-row="worker">${swCell('Trade', n, 'trade', row.trade, 'maxlength="80" list="swTrades" autocomplete="off" placeholder="e.g. Carpenter"')}
    ${swCell('How many', n, 'count', row.count, 'type="number" inputmode="numeric" min="1" max="999" step="1"')}${swDrop('Remove these workers')}
    ${p.contractors.length || row.contractor_id ? swCellPick('Contractor', n, 'contractor_id', p.contractors, 'Not chosen', row.contractor_id) : ''}</div>`;
}
function swPlannedRow(line, row = {}) {   // a line of the last plan: how did it go?
  const n = ++swRowNo, open = ['partly', 'not_done'].includes(row.outcome);
  return `<fieldset class="sw-line" data-row="planned" data-line="${Number(line.id)}"><legend>${esc(line.text)}</legend>
    ${[line.trade, line.place].some(Boolean) ? `<p class="muted">${esc([line.trade, line.place].filter(Boolean).join(' · '))}</p>` : ''}
    <div class="sw-choice">${Object.entries(SW_OUTCOMES).map(([k, w]) => `<label><input type="radio" name="swo${n}" data-f="outcome" value="${k}"${row.outcome === k ? ' checked' : ''}><span>${w}</span></label>`).join('')}</div>
    <div class="sw-line-more"${open ? '' : ' hidden'}>${swCell('Why', n, 'reason', row.reason, 'maxlength="400" placeholder="e.g. Tiles not delivered"')}
      <button type="button" class="btn btn-secondary" data-sw="carry">Add to the next plan</button></div></fieldset>`;
}
// What is on the form now: read from the page, so the draft, the total and the save can never differ.
function swReportRead() {
  const form = $('swForm'), val = id => document.getElementById(id)?.value ?? '';
  const rows = kind => [...form.querySelectorAll(`[data-row="${kind}"]`)].map(box => {
    const row = box.dataset.line ? {plan_line_id: Number(box.dataset.line)} : {};
    box.querySelectorAll('[data-f]').forEach(x => {
      if (x.type === 'radio') { if (x.checked) row[x.dataset.f] = x.value; }
      else if (x.type === 'checkbox') { if (x.checked) row[x.dataset.f] = true; }
      else if (x.value.trim()) row[x.dataset.f] = ['room_id', 'task_id', 'contractor_id', 'count', 'workers_needed'].includes(x.dataset.f) ? Number(x.value) : x.value.trim();
    });
    return row;
  });
  return {date: val('sw-date'), planned: rows('planned'), work: rows('work'), workers: rows('worker'), nobody: !!$('swNobody')?.checked, materials: val('sw-materials').trim(), problems: val('sw-problems').trim(),
    plan_date: val('sw-plan_date'), plan: rows('plan'), no_work: !!$('swNoWork')?.checked, no_work_reason: val('sw-no_work_reason').trim(), same_day: form.querySelector('[name="same_day"]:checked')?.value || ''};
}
const swReportDay = date => date === sw.data.today && swProject().next_day || (date ? addDaysIso(date, 1) : '');
function swReportPlanned(date, v) {   // the plan lines this report has to answer
  const p = swProject(), old = swReportStart.report, waiting = (p.open_plan || []).filter(x => x.planned_on < date && x.report_id !== old?.id);
  const before = (old?.work || []).filter(x => x.plan_line_id).map(x => ({id: x.plan_line_id, text: x.text, trade: x.trade, place: x.place}));
  return [...before, ...waiting].map(x => swPlannedRow(x, (v.planned || []).find(y => y.plan_line_id === x.id))).join('');
}
function swReportDate(v) {   // the parts that follow the date
  const date = $('sw-date').value, planned = date ? swReportPlanned(date, v) : '', p = swProject();
  $('swPlanned').innerHTML = planned ? `<h3>The last plan: how did it go?</h3>${planned}` : '';
  const twice = date && !swReportStart.report && p.reports.find(r => r.date === date);
  $('swTwice').innerHTML = twice ? `<fieldset class="sw-line"><legend>A report for ${esc(dayText(date))} is already saved${twice.by ? ' by ' + esc(twice.by) : ''}.</legend><div class="sw-choice">
    ${twice.can_correct ? `<label><input type="radio" name="same_day" value="replace"${v.same_day === 'replace' ? ' checked' : ''}><span>Replace it</span></label>` : ''}<label><input type="radio" name="same_day" value="add"${v.same_day === 'add' ? ' checked' : ''}><span>Add another</span></label></div>
    <p class="muted">With "Add another", count only workers who are not in the first report.</p></fieldset>` : '';
}
function swReportTotal() {
  const none = $('swNobody').checked, total = swReportRead().workers.reduce((n, w) => n + (w.count || 0), 0);
  $('swWorkers').hidden = none;
  $('swTotal').textContent = none ? 'Total on site: 0' : `Total on site: ${total}`;
  const off = $('swNoWork').checked;
  $('swPlan').hidden = off;
  $('swNoWorkWhy').hidden = !off;
}
// What the form says, as the data to save. Returns {data} or {why, at: a CSS selector}. Pure, tested with node.
function swReportData(v, pid, today) {
  const clean = (row, keys) => Object.fromEntries(keys.filter(k => row[k] !== undefined && row[k] !== '').map(k => [k, row[k]]));
  const place = ['text', 'trade', 'room_id', 'place', 'task_id'], whole = n => Number.isInteger(n) && n >= 1 && n <= 999;
  if (!v.date || v.date > today) return {why: 'Choose today or an earlier date.', at: '#sw-date'};
  for (const x of v.planned) {
    const at = `[data-row="planned"][data-line="${x.plan_line_id}"]`;
    if (!x.outcome) return {why: 'Say how each planned line went.', at: at + ' input'};
    if (x.outcome !== 'done' && !x.reason) return {why: 'Say why it is not finished.', at: at + ' [data-f="reason"]'};
  }
  const work = v.work.filter(x => x.text);
  if (!work.length && !v.planned.length) return {why: 'Say what work was done today.', at: '[data-row="work"] textarea'};
  const workers = v.nobody ? [] : v.workers.filter(x => x.trade || x.count !== undefined || x.contractor_id);
  if (!v.nobody && !workers.length) return {why: 'Enter the workers on site, or tick "Nobody on site".', at: '[data-row="worker"] input'};
  const bad = workers.find(x => !whole(x.count));
  if (bad) return {why: `Enter how many ${bad.trade ? 'for ' + bad.trade : 'workers'}, from 1 to 999.`, at: '[data-row="worker"] [data-f="count"]'};
  const plan = v.no_work ? [] : v.plan.filter(x => x.text);
  if (v.no_work && !v.no_work_reason) return {why: 'Say why there is no work.', at: '#sw-no_work_reason'};
  if (!v.no_work && !plan.length) return {why: 'Add the plan for the next day, or tick "No work".', at: '[data-row="plan"] textarea'};
  if (plan.some(x => x.workers_needed !== undefined && !whole(x.workers_needed))) return {why: 'Enter the workers needed, from 1 to 999.', at: '[data-row="plan"] [data-f="workers_needed"]'};
  if (!v.plan_date || v.plan_date <= v.date) return {why: 'Choose the day the plan is for, after the report date.', at: '#sw-plan_date'};
  const data = {project_id: pid, date: v.date, plan_date: v.plan_date,
    lines: [...v.planned.map(x => ({...clean(x, ['plan_line_id', 'outcome']), ...(x.outcome === 'done' ? {} : {reason: x.reason})})), ...work.map(x => clean(x, place))],
    workers: workers.map(x => clean(x, ['trade', 'contractor_id', 'count'])), plan: plan.map(x => clean(x, [...place, 'workers_needed', 'materials_needed', 'needs_task', 'plan_line_id']))};
  for (const k of ['materials', 'problems']) if (v[k]) data[k] = v[k];
  if (v.no_work) data.no_work_reason = v.no_work_reason;
  return {data};
}
const swTextLines = text => String(text || '').split('\n').map(x => x.trim().slice(0, 1000)).filter(Boolean).map(x => ({text: x}));
// A draft from before the report had lines is opened as lines, so nothing typed is lost. Pure.
function swDraftShape(v) {
  if (!v || Array.isArray(v.work)) return v || null;
  return {date: v.date, planned: [], work: swTextLines(v.work_done), workers: Number(v.people) > 0 ? [{count: Number(v.people)}] : [], nobody: String(v.people ?? '') === '0',
    materials: v.materials || '', problems: v.problems || '', plan: swTextLines(v.tomorrow), no_work: false, no_work_reason: ''};
}
// A saved report as the form shows it, to correct it. Pure.
function swReportAsForm(r) {
  return {date: r.date, planned: r.work.filter(x => x.plan_line_id), work: r.work.length ? r.work.filter(x => !x.plan_line_id) : swTextLines(r.work_done || r.note), workers: r.workers.length ? r.workers : r.people > 0 ? [{count: r.people}] : [], nobody: r.people === 0,
    materials: r.materials || '', problems: r.problems || '', plan_date: r.plan_date || '', plan: r.plan.length ? r.plan : swTextLines(r.tomorrow), no_work: !!r.no_work_reason, no_work_reason: r.no_work_reason || ''};
}
function swReportForm(report = null) {
  swReportStart = {report};
  const p = swProject(), today = localTodayIso(), v = (report ? swReportAsForm(report) : swDraft()) || {work: [], workers: [], plan: [], planned: []};
  const date = v.date ?? today, last = p.reports.find(r => r.workers?.length && r.id !== report?.id);
  const trades = [...new Set([...p.trades.map(t => t.name), ...(p.firm_trades?.length ? p.firm_trades : SW_TRADES)])];
  const box = swSheet(report ? 'Correct this report' : 'Daily report', `${report ? '<p class="sw-note">The corrected report takes the place of the old one. The old one is kept in the history.</p>' : ''}
    ${swInput('Date', 'date', `type="date" max="${today}" required`, date)}<div id="swTwice"></div>
    <section class="sw-part" id="swPlanned"></section>
    <section class="sw-part"><h3>Work done today</h3><div class="sw-rows" id="swWork">${(v.work.length ? v.work : [{}]).map(x => swLineRow('work', x)).join('')}</div>
      <button type="button" class="btn btn-secondary" data-sw="row-add" data-kind="work">Add more work</button></section>
    <section class="sw-part"><h3>Workers today</h3><label class="sw-tick"><input type="checkbox" id="swNobody"${v.nobody ? ' checked' : ''}> Nobody on site</label>
      <div class="sw-part" id="swWorkers">${last && !report ? `<button type="button" class="btn btn-secondary" data-sw="same-workers">Same as ${esc(dayText(last.date))}</button>` : ''}
        <div class="sw-rows" id="swWorkerRows">${(v.workers.length ? v.workers : [{}]).map(swWorkerRow).join('')}</div>
        <button type="button" class="btn btn-secondary" data-sw="row-add" data-kind="worker">Add another trade</button></div>
      <p class="sw-total" id="swTotal" role="status"></p></section>
    <section class="sw-part"><h3>Photos, materials and problems</h3>${report?.photos.length ? '<p class="muted">Photos already on this report stay with it.</p>' : ''}${swPhotoPick('Take a photo')}
      ${swArea('Materials received (optional)', 'materials', 'maxlength="2000"', v.materials)}${swArea('Delays or problems (optional)', 'problems', 'maxlength="2000"', v.problems)}</section>
    <section class="sw-part"><h3>Plan for the next working day</h3>${swInput('Plan for', 'plan_date', 'type="date" required', v.plan_date || swReportDay(date))}
      <label class="sw-tick"><input type="checkbox" id="swNoWork"${v.no_work ? ' checked' : ''}> No work that day</label>
      <div id="swNoWorkWhy">${swInput('Why', 'no_work_reason', 'maxlength="400" placeholder="e.g. Holiday, or waiting for tiles"', v.no_work_reason)}</div>
      <div class="sw-part" id="swPlan"><div class="sw-rows" id="swPlanRows">${(v.plan.length ? v.plan : [{}]).map(x => swLineRow('plan', x)).join('')}</div>
        <button type="button" class="btn btn-secondary" data-sw="row-add" data-kind="plan">Add another line</button></div></section>
    <datalist id="swTrades">${trades.map(t => `<option value="${esc(t)}"></option>`).join('')}</datalist>`, `<button type="submit" class="btn btn-primary sw-big">${report ? 'Save the corrected report' : 'Save report'}</button>`, async () => {
    const now = swReportRead(), out = swReportData(now, sw.pid, localTodayIso());
    if (out.why) { swFail(out.why, $('swForm').querySelector(out.at)); return; }
    const twice = $('swTwice').querySelector('input');
    if (twice && !now.same_day) { swFail('Say whether to replace the saved report or add another.', twice); return; }
    const replaces = report || (now.same_day === 'replace' ? p.reports.find(r => r.date === now.date) : null);
    if (replaces) out.data.replaces_id = replaces.id;
    const key = swSheetKey, r = await swSave('report', out.data, key);
    if (!report) swDraft(null);
    const waiting = await swSendPhotos({kind: 'report', id: r.id, key, title: 'Daily report ' + dayText(now.date)});
    await swFinish(r, report ? 'Corrected report saved' : 'Report saved', waiting);
    if (state.user && state.view !== 'sitework') {                              // it was opened from another screen: show it there too
      await refresh();
      if (state.view === 'project' && state.pp?.id === sw.pid && await ppLoad(sw.pid)) render();
    }
  });
  if (!report) box.dataset.draft = '1';
  swReportDate(v);
  swReportTotal();
}
// + New, Site report, and the buttons on the older screens. The project is never guessed: with several, it is asked first.
// A site with site work switched off keeps the plain form: this returns false.
async function swReportNew(projectId) {
  await swLoad(Number(projectId) || null);
  if (sw.error || !sw.data) return false;
  const all = sw.data.projects, pick = chosen => all.length < 2 ? '' : swField('Project', 'report-project', `<select class="form-input" id="sw-report-project"><option value="">Choose a project…</option>${all.map(x =>
    `<option value="${Number(x.id)}"${x.id === chosen ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select>`);
  if (!projectId && all.length > 1) { swSheet('Daily report', pick(null), ''); $('sw-report-project').focus(); return true; }
  if (!sw.data.project?.on) return false;
  swReportForm();
  $('sw-date').closest('.field').insertAdjacentHTML('beforebegin', pick(sw.pid));
  return true;
}
function swReportTap(act, b) {
  if (act === 'row-add') {
    const kind = b.dataset.kind, into = $({work: 'swWork', worker: 'swWorkerRows', plan: 'swPlanRows'}[kind]);
    into.insertAdjacentHTML('beforeend', kind === 'worker' ? swWorkerRow() : swLineRow(kind));
    into.lastElementChild.querySelector('textarea,input').focus();
  } else if (act === 'row-drop') {
    const row = b.closest('.sw-row'), rows = row.parentElement, kind = row.dataset.row;
    row.remove();
    if (!rows.children.length) rows.insertAdjacentHTML('beforeend', kind === 'worker' ? swWorkerRow() : swLineRow(kind));
    rows.querySelector('textarea,input').focus();
  } else if (act === 'same-workers') {
    const last = swProject().reports.find(r => r.workers?.length);
    const live = new Set(swProject().contractors.map(c => c.id));                // a contractor who left the project is not filled in
    $('swWorkerRows').innerHTML = last.workers.map(w => swWorkerRow({...w, contractor_id: live.has(w.contractor_id) ? w.contractor_id : null})).join('');
    $('swWorkerRows').querySelector('[data-f="count"]').focus();
  } else if (act === 'carry') {
    const id = Number(b.closest('[data-line]').dataset.line), old = swReportStart.report;
    const line = [...(swProject().open_plan || []), ...(old?.work || []).map(x => ({...x, id: x.plan_line_id}))].find(x => x.id === id);
    if (!document.querySelector(`#swPlanRows [data-line="${id}"]`)) {
      for (const row of [...$('swPlanRows').children]) if (!row.querySelector('[data-f="text"]').value.trim()) row.remove();
      $('swPlanRows').insertAdjacentHTML('beforeend', swLineRow('plan', {...line, plan_line_id: id}));
    }
    $('swNoWork').checked = false;
    b.disabled = true;
    b.textContent = 'Added to the next plan';
  } else return;
  swReportChanged();
}
function swReportChanged() {
  $('swSheet').dataset.edited = '1';
  swReportTotal();
  if ($('swSheet').dataset.draft) swDraft(swReportRead());
}

// ------------------------------------------------------------------ checklists
function swCheckForm(template, check) {
  const items = check ? check.items : template.items.map((text, no) => ({no, text, result: '', note: ''}));
  const p = swProject();
  const line = i => `<fieldset class="sw-line" data-line="${i.no}"><legend>${esc(i.text)}</legend><div class="sw-choice">${Object.entries(SW_RESULTS).map(([k, w]) =>
    `<label><input type="radio" name="r${i.no}" value="${k}"${i.result === k ? ' checked' : ''}><span>${w}</span></label>`).join('')}</div>
    <div class="sw-line-more"${i.result === 'fail' || i.note ? '' : ' hidden'}>${swInput('What is wrong', `n${i.no}`, 'maxlength="300"', i.note)}${swPhotoPick('Photo', String(i.no))}</div>
    ${i.by ? `<p class="muted">${esc(i.by)} · ${esc(swTime(i.at))}</p>` : ''}
    ${check && i.result === 'fail' ? (i.snag_id ? `<p class="muted">Snag #${Number(i.snag_id)} was made from this line.</p>` : `<button type="button" class="btn btn-secondary" data-sw="snag-from-check" data-check="${Number(check.id)}" data-item="${i.no}">Make a snag</button>`) : ''}</fieldset>`;
  const shots = (check?.photos || []).map(ph => `<button type="button" class="sw-shot" data-sw="photo" data-url="${esc(ph.url)}" data-kind="site" data-id="${Number(ph.id)}">${swThumb(ph)}</button>`).join('');
  swSheet(check ? check.name : template.name, `${check ? `<p class="muted">${esc([check.place, swTime(check.created_at), check.by].filter(Boolean).join(' · '))}</p>` : `${p.rooms.length ? swSelect('Room <span class="req-star">*</span>', 'room_id', p.rooms, 'Choose a room…') : ''}${swInput(p.rooms.length ? 'Where in the room (optional)' : 'Where <span class="req-star">*</span>', 'place', 'maxlength="80"')}`}
    ${shots ? `<div class="sw-strip">${shots}</div>` : ''}${items.map(line).join('')}`, '<button type="submit" class="btn btn-primary sw-big">Save checklist</button>', async v => {
    if (!check && !v.room_id && !v.place.trim()) { swFail('Say where this was checked.', document.getElementById(p.rooms.length ? 'sw-room_id' : 'sw-place')); return; }
    const answers = [];
    for (const i of items) {
      const result = v['r' + i.no], note = result === 'na' || !result ? '' : (v['n' + i.no] || '').trim();
      if (!result) continue;
      if (result === 'fail' && !note) { swFail(`Say what is wrong: ${i.text}`, document.getElementById('sw-n' + i.no)); return; }
      if (result !== i.result || note !== i.note) answers.push({item: i.no, result, note});
    }
    if (!answers.length && !(check && swSheetPhotos.length)) { swFail(check ? 'Nothing has changed.' : 'Mark at least one line.'); return; }
    const key = swSheetKey, data = {project_id: sw.pid, answers, ...(check ? {check_id: check.id} : {template_id: template.id, ...(v.room_id ? {room_id: Number(v.room_id)} : {}), ...(v.place.trim() ? {place: v.place.trim()} : {})})};
    const r = answers.length ? await swSave('check', data, key) : {id: check.id};
    const waiting = await swSendPhotos({kind: 'check', id: check?.id || r.id, key, title: check?.name || template.name});
    await swFinish(r, 'Checklist saved', waiting);
  });
}
function swListForm(t) {
  swSheet(t ? 'Change a checklist' : 'Add a checklist', `${t ? `<p class="sw-note">Checks already done keep the lines they were done with.</p><input type="hidden" name="name" value="${esc(t.name)}"><p><strong>${esc(t.name)}</strong></p>` : swInput('Name', 'name', 'maxlength="80" required placeholder="e.g. False ceiling"')}
    ${swInput('Trade (optional)', 'trade', 'maxlength="80"', t?.trade)}${swField('Lines, one on each row', 'items', `<textarea class="form-input" id="sw-items" name="items" rows="10" required>${esc((t?.items || []).join('\n'))}</textarea>`)}
    ${t ? '<label class="sw-tick"><input type="checkbox" name="retired"> Stop using this checklist</label>' : ''}`, '<button type="submit" class="btn btn-primary sw-big">Save checklist</button>', async v => {
    const items = v.items.split('\n').map(x => x.trim()).filter(Boolean);
    if (!v.name.trim()) { swFail('Give the checklist a name.', document.getElementById('sw-name')); return; }
    if (!t && swProject().checklists.some(x => x.name.toLowerCase() === v.name.trim().toLowerCase())) { swFail('A checklist with this name exists. Change that one instead.', document.getElementById('sw-name')); return; }
    if (!items.length) { swFail('Write at least one line.', document.getElementById('sw-items')); return; }
    await swFinish(await swSave('checklist', {name: v.name.trim(), trade: v.trade.trim(), items, ...(v.retired ? {retired: true} : {})}, swSheetKey), 'Checklist saved');
  });
}

// ------------------------------------------------------------------ taps
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-sw]');
  if (!b || !b.closest('.sw-page, #swSheet')) return;
  const act = b.dataset.sw, p = swProject(), id = Number(b.dataset.id);
  if (act === 'tab') { sw.tab = b.dataset.key; swPaint(); swHost()?.querySelector('.sw-tabs [aria-current]')?.focus(); }
  if (act === 'filter') { sw.filter = b.dataset.key; swPaint(); swHost()?.querySelector('.sw-pill[aria-pressed="true"]')?.focus(); }
  if (act === 'reload') { sw.data = null; sw.error = ''; swPaint(); swLoad(); }
  if (act === 'close') swSheetClose();
  if (act === 'new-snag') swSnagForm();
  if (act === 'snag-pack') { swSheetClose(); switchView('work'); }
  if (act === 'snag-switch') {
    b.disabled = true;
    try { await swSave('setting', {project_id: p.id, enabled: true}, formRequestKey()); notify('Site work is on for this site.'); await swSnagProject(p.id); }
    catch (err) { b.disabled = false; swFail(swWhy(err)); }
  }
  if (act === 'new-report') swReportForm();
  if (act === 'correct-report') swReportForm(p.reports.find(x => x.id === id));
  if (['row-add', 'row-drop', 'same-workers', 'carry'].includes(act)) swReportTap(act, b);
  if (act === 'snag') swSnagOpen(id);
  if (act === 'snag-edit') swSnagEdit(Number($('swSheet').dataset.snag));
  if (act === 'snag-comment') swSnagComment(Number($('swSheet').dataset.snag));
  if (act === 'fix') swFixForm(Number($('swSheet').dataset.snag), !!$('swSheet').dataset.after);
  if (act === 'start-check') swCheckForm(p.checklists.find(t => t.id === id));
  if (act === 'check') { const c = p.checks.find(x => x.id === id); swCheckForm(null, c); }
  if (act === 'edit-list') swListForm();
  if (act === 'snag-from-report') { const r = p.reports.find(x => x.id === id); swSnagForm({title: r.problems.slice(0, 200), source: 'report', source_id: id}); }
  if (act === 'snag-from-check') {
    const c = p.checks.find(x => x.id === Number(b.dataset.check)), i = c.items[Number(b.dataset.item)];
    swSnagForm({title: (i.note || i.text).slice(0, 200), place: c.place.slice(0, 80), source: 'check', source_id: c.id, source_item: i.no});
  }
  if (act === 'take' || act === 'pick') { swFileFor = {item: b.dataset.item, slot: b.dataset.slot}; $(act === 'take' ? 'swFile' : 'swFiles').click(); }
  if (act === 'pdf') {
    const who = $('swPdfWho')?.value;
    window.open(`/api/site/snags.pdf?project_id=${Number(sw.pid)}&show=${$('swPdfShow').value}&photos=${$('swPdfPhotos').checked}${who ? '&contractor_id=' + Number(who) : ''}`, '_blank', 'noopener');
  }
  if (act === 'drop') { swSheetPhotos.splice(Number(b.dataset.n), 1); swStrips(); }
  if (act === 'photo') {
    if (swMore.photo && b.dataset.kind) swMore.photo(b);
    else window.open(b.dataset.url, '_blank', 'noopener');
  }
  if (act === 'step') {
    const step = b.dataset.step, snag = Number($('swSheet').dataset.snag);
    if (step !== 'verified') { swStepForm(snag, step); return; }
    b.disabled = true;
    try { await swFinish(await swSave('snag_step', {project_id: sw.pid, record_id: snag, step}, swSheetKey), 'Fix verified'); }
    catch (err) { b.disabled = false; swFail(swWhy(err)); }
  }
  if (act === 'switch') {
    const on = b.dataset.on === '1';
    if (!on && !await askConfirm(`Switch site work off for ${p.name}? Everything saved stays.`, 'Switch off')) return;
    b.disabled = true;
    try { await swSave('setting', {project_id: p.id, enabled: on}, formRequestKey()); notify(on ? 'Site work is on for this site.' : 'Site work is off for this site.'); await swLoad(p.id); }
    catch (err) { b.disabled = false; notify(swWhy(err), true); }
  }
});
document.addEventListener('change', async e => {
  const t = e.target;
  if (t.id === 'sw-project' && t.value) { swSnagProject(t.value); return; }
  if (t.id === 'sw-severity') swSnagTone();
  if (t.id === 'swProject' && t.value) { sw.pid = Number(t.value); sw.data = null; swPaint(); swLoad(sw.pid); return; }
  if (t.matches?.('[data-sw-edit-list]') && t.value) { swListForm(swProject().checklists.find(x => x.id === Number(t.value))); t.value = ''; return; }
  if (t.id === 'sw-report-project' && t.value) {        // the lines, workers and photos belong to one site: start that site's own form
    if ($('swSheet').dataset.edited) notify('What you wrote for the other project is kept as its draft. Photos are not kept.');
    if (!await swReportNew(t.value)) { await swSheetClose(true); await modal('site', {projectId: Number(t.value), plain: true}); }
    return;
  }
  if (t.id === 'sw-date' && $('swTotal')) { const now = swReportRead(); swReportDate(now); $('sw-plan_date').value = swReportDay(t.value); swReportChanged(); }
  if (t.closest?.('.sw-line') && t.type === 'radio') { const more = t.closest('.sw-line').querySelector('.sw-line-more'); if (more) more.hidden = !['fail', 'partly', 'not_done'].includes(t.value); }
  if (t.id !== 'swFile' && t.id !== 'swFiles') return;
  const files = [...t.files], {item, slot} = swFileFor, key = swSheetKey;
  t.value = '';
  for (const file of files.slice(0, 20)) {
    try {
      const blob = await ppShrink(file), url = 'data:image/jpeg;base64,' + await ppBase64(blob);
      if (key !== swSheetKey) return;                                // the form was closed meanwhile
      swSheetPhotos.push({blob, url, item, slot});
      $('swSheet').dataset.edited = '1';
    } catch (err) { swFail(err.message); }
  }
  swStrips();
});
document.addEventListener('input', e => {
  const form = e.target.closest?.('#swForm');
  if (!form || e.target.type === 'file') return;
  if (e.target.id === 'sw-report-project') return;      // choosing the project is not writing
  const box = $('swSheet');
  box.dataset.edited = '1';
  $('swError').textContent = '';
  if ($('swTotal')) swReportChanged();
});
document.addEventListener('submit', async e => {
  if (e.target.id !== 'swForm') return;
  e.preventDefault();
  const button = e.target.querySelector('.sw-sheet-foot [type=submit]');
  if (!swSheetDone || !button || button.disabled) return;
  const words = button.textContent;
  button.disabled = true;
  button.textContent = 'Saving…';
  try { await swSheetDone(Object.fromEntries(new FormData(e.target))); }
  catch (err) { swFail(swOffline() || err.name === 'QuotaExceededError' ? 'This phone could not save it. Free some space and try again. Your typing is still here.' : swWhy(err)); }
  finally { if (button.isConnected) { button.disabled = false; button.textContent = words; } }
});
// A photo that cannot be shown (no signal) becomes a plain box, never a broken picture.
document.addEventListener('error', e => {
  if (e.target.matches?.('.sw-page img, #swSheet img')) { const box = document.createElement('span'); box.className = e.target.className + ' sw-nothumb'; box.textContent = 'Photo needs signal'; e.target.replaceWith(box); }
}, true);
document.addEventListener('studioos-outbox-sent', () => { if (state.user && state.view === 'sitework' && !$('swSheet')?.open) swLoad(); });

// Opened again, from the menu or anywhere else: what it had is shown at once, then read fresh.
const _swSwitchView = switchView;
switchView = function (view) {
  const out = _swSwitchView.apply(this, arguments);
  if (view === 'sitework' && state.user && sw.data && !sw.loading && sw.owner === state.user.id) swLoad();
  return out;
};
const _swRender = render;
render = function () {
  if (state.view !== 'sitework') { _swRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  sw.host = null;
  if (sw.owner !== state.user?.id) Object.assign(sw, {data: null, pid: null, tab: 'today'});
  $('breadcrumb').textContent = 'Site work';
  if (state.scope?.project_id && !sw.data) sw.pid = state.scope.project_id;
  swPaint();
  if (typeof navRefresh === 'function') navRefresh();
  if (!sw.data && !sw.loading) swLoad();
};
