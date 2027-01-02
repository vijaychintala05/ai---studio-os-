'use strict';
/* Small shared pieces for the screens added from FRONTEND_GAPS_PLAN.md: register a screen, load its data once,
   build forms and tables, and draft a change request in plain words. Nothing here writes to the books.
   Strict CSP: no inline styles or handlers; one delegated click, change and submit listener. Loaded after app.js. */

Object.assign(state, {gk: {data: {}, ui: {}}});

const GK_SCREENS = {};
const gkRs = paiseText;
const gkKey = () => (globalThis.crypto && crypto.randomUUID ? crypto.randomUUID() : 'gk-' + Date.now() + '-' + Math.random().toString(36).slice(2));

/* Rupees typed by a person to whole paise, without floating point. Returns null when it is not an amount. */
function gkPaise(raw) {
  const m = /^\s*(\d{1,12})(?:\.(\d{1,2}))?\s*$/.exec(String(raw ?? '').replace(/,/g, ''));
  return m ? Number(m[1]) * 100 + Number((m[2] || '').padEnd(2, '0') || 0) : null;
}

/* gkScreen('period', {title, roles, view: () => html, click: {name: el => ...}, submit: {...}, change: {...}}) */
function gkScreen(name, def) { GK_SCREENS[name] = def; }

// Project health: words, colour and sort order (the Projects list and Status and links both read this).
const PL_STATUS = {delayed: ['Delayed', 'critical', 0], off_track: ['Off track', 'critical', 0], at_risk: ['At risk', 'warn', 1], on_track: ['On track', 'good', 2]};

/* Data for a screen is asked for once; a failure is shown instead of asked for again on every repaint. */
function gkGet(key, load) {
  const have = state.gk.data[key];
  if (have !== undefined) return have.value;
  const entry = state.gk.data[key] = {value: undefined};
  Promise.resolve().then(load).then(value => { entry.value = value; })
    .catch(err => { entry.value = {gkError: err.message}; })
    .then(() => { if (state.gk.data[key] === entry) render(); });
  return undefined;
}

function gkForget(prefix = '') {
  for (const key of Object.keys(state.gk.data)) if (key.startsWith(prefix)) delete state.gk.data[key];
}

function gkWait(value) {
  if (value === undefined) return typeof uiLoading === 'function' ? uiLoading(3) : '<div class="loading">Loading…</div>';
  if (value && value.gkError) return `<p class="muted">${esc(value.gkError)}</p>`;
  return '';
}

function gkPanel(title, sub, body) {
  return `<section class="panel section-gap"><div class="panel-head"><div><div class="panel-title">${esc(title)}</div>` +
    (sub ? `<div class="panel-sub">${esc(sub)}</div>` : '') + `</div></div><div class="panel-body">${body}</div></section>`;
}

/* Cells are HTML already escaped by the caller. */
function gkTable(headers, rows, emptyText, opts = {}) {
  if (!rows.length) return `<p class="muted">${esc(emptyText)}</p>`;
  // opts.stack: on a phone each row becomes a card, so no word or date breaks across lines (phone audit F19/F20).
  const label = i => (opts.stack && headers[i] ? ` data-label="${esc(headers[i])}"` : '');
  return `<div class="w-table-wrap"><table class="w-table${opts.stack ? ' w-table-stack' : ''}"><thead><tr>${headers.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead>` +
    `<tbody>${rows.map(cells => `<tr>${cells.map((c, i) => `<td${label(i)}>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
const gkStackTable = (headers, rows, emptyText) => gkTable(headers, rows, emptyText, {stack: true});

function gkOptions(list, selected) {
  return list.map(([value, label]) => `<option value="${esc(value)}"${String(value) === String(selected ?? '') ? ' selected' : ''}>${esc(label)}</option>`).join('');
}

function gkSelect(label, name, list, selected, extra = '') {
  return `<label class="g-field"><span>${esc(label)}</span><select class="form-input" name="${esc(name)}" ${extra}>${gkOptions(list, selected)}</select></label>`;
}

function gkInput(label, name, extra = '', type = 'text', value = '') {
  return `<label class="g-field"><span>${esc(label)}</span><input class="form-input" type="${esc(type)}" name="${esc(name)}" value="${esc(value)}" ${extra}></label>`;
}

function gkForm(submit, fields, button, attrs = '') {
  return `<form class="g-form" data-gk-submit="${esc(submit)}" ${attrs}>${fields}<div class="g-form-end"><button type="submit" class="btn btn-primary btn-sm">${esc(button)}</button></div></form>`;
}

function gkButton(action, label, attrs = '', primary = false) {
  return `<button type="button" class="btn ${primary ? 'btn-primary' : 'btn-secondary'} btn-sm" data-gk-click="${esc(action)}" ${attrs}>${esc(label)}</button>`;
}

function gkValues(form) {
  const out = {};
  for (const [k, v] of new FormData(form)) out[k] = typeof v === 'string' ? v.trim() : v;
  return out;
}

/* Put the shared tab bar of related screens under the heading, as the project workspace does. */
function gkHubBar() {
  if (typeof navHubBar !== 'function') return;
  const bar = navHubBar(state.view, state.user?.role, typeof navMenuFor === 'function' ? navMenuFor(state.user?.role, state.user?.dashboard) : undefined);
  const main = $('mainContent');
  if (!bar || !main?.querySelector) return;
  const heading = main.querySelector('.headline');
  if (heading) heading.insertAdjacentHTML('afterend', bar); else main.insertAdjacentHTML('afterbegin', bar);
}

/* One section at a time, chosen with pills. list: [id, label, () => html]; only the shown section loads its data. */
/* Which part of a screen was open, kept for this tab and person, so a refresh comes back to it. */
const gkSectionKey = key => `gk-section:${Number(state.user?.id) || 0}:${key}`;
function gkKeptSection(key) { try { return sessionStorage.getItem(gkSectionKey(key)); } catch (_) { return null; } }
function gkSections(key, list) {
  const open = list.filter(Boolean);
  if (state.gk.ui.sectionAll) return open.map(s => s[2]()).join('');
  const current = open.find(s => s[0] === (state.gk.ui[key] ?? gkKeptSection(key))) || open[0];
  if (!current) return '';
  return `<div class="sense-filter-bar" role="tablist">` + open.map(([id, label]) =>
    `<button type="button" class="sense-filter-pill${id === current[0] ? ' active' : ''}" role="tab" aria-selected="${id === current[0]}" data-gk-click="section" data-key="${esc(key)}" data-id="${esc(id)}">${esc(label)}</button>`).join('') +
    `</div>` + current[2]();
}

GK_SCREENS._any = {click: {section: el => {
  state.gk.ui[el.dataset.key] = el.dataset.id;
  try { sessionStorage.setItem(gkSectionKey(el.dataset.key), el.dataset.id); } catch (_) { /* private window */ }
}}, submit: {}};

/* After drafting, offer the same review sheet the rest of the app uses (the Admin may approve there). */
function gkDrafted(ticket, what) {
  if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(ticket, what === 'Drafted' ? 'Check this change' : what);   // its sheet says what happens next
  else notify(`${what} as change request #${ticket}. Nothing changes until it is approved.`);
  refresh();   // so the new request shows in Change requests and Approvals straight away
}

/* Send a change for approval and say so. The server decides whether it is allowed. */
async function gkDraft(url, body, what = 'Drafted', saved = 'Saved.', next = null) {
  const r = await api(url, {method: 'POST', body: JSON.stringify(body)});
  if (r.direct_saved) { notify(saved, false, null, next); refresh(); return r; }   // F15: saved in one step, no request to approve
  const ticket = r.ticket_id || r.ticket?.id;
  gkDrafted(ticket, what);
  return r;
}

async function gkRun(fn, form = null) {
  let typed = null;
  try { await fn(); } catch (err) {
    notify(err.message, true);
    if (form) typed = [...form.elements].filter(box => box.name && box.type !== 'file').map(box => [box.name, box.value, box.checked]);
  }
  render();
  if (typed) gkTypeBack(form, typed);
}

/* A refused form keeps what was typed: only the wrong part has to be corrected. */
function gkTypeBack(old, typed) {
  const form = [...document.querySelectorAll(`form[data-gk-submit="${CSS.escape(old.dataset.gkSubmit || '')}"]`)].find(f => (f.dataset.id || '') === (old.dataset.id || ''));
  if (!form || form === old) return;
  const boxes = [...form.elements].filter(box => box.name && box.type !== 'file');
  typed.forEach(([name, value, checked], i) => {
    const box = boxes[i]?.name === name ? boxes[i] : boxes.find(b => b.name === name);
    if (!box) return;
    if (box.type === 'checkbox' || box.type === 'radio') box.checked = checked;
    else box.value = value;
  });
}

for (const kind of ['click', 'change', 'submit']) {
  document.addEventListener(kind, e => {
    const attr = `data-gk-${kind}`;
    const el = e.target.closest(`[${attr}]`);
    const screen = GK_SCREENS[state.view];
    if (!el) return;
    const name = el.getAttribute(attr);
    const handler = (screen && screen[kind] && screen[kind][name]) || (GK_SCREENS._any && GK_SCREENS._any[kind] && GK_SCREENS._any[kind][name]);
    if (!handler) return;
    if (kind === 'submit') e.preventDefault();
    gkRun(() => handler(el), kind === 'submit' ? el : null);
  });
}

const _gkRender = render;
render = function () {
  const screen = GK_SCREENS[state.view];
  if (!screen || !screen.view) { _gkRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  const body = screen.roles && !screen.roles.includes(state.user?.role)
    ? head(screen.title, 'Your role does not include this screen.') : screen.view();
  $('mainContent').innerHTML = body;
  $('breadcrumb').textContent = (screen.crumb && screen.crumb()) || screen.title;
  gkHubBar();
};

/* Whenever the app reloads (after an approval, for example) these screens ask for their lists again. */
const _gkRefresh = refresh;
refresh = function () {
  gkForget();
  return _gkRefresh.apply(this, arguments);
};

const _gkSwitchView = switchView;
switchView = function (view) {
  if (GK_SCREENS[view]) gkForget();
  return _gkSwitchView(view);
};

/* ------------------------------------------------------------ decision cards -------------------------- */
/* One waiting item at a time: the facts, then the choices. Deciding folds the card away and opens the next,
   so a long queue is worked through without scanning a table. The choices are the same buttons the table
   had, so every decision still goes through the same change request. items: [{id, title, facts:[[label,
   html]], note, actions: html}]. done: ids already decided on this screen. */
function gkDecisionCards(key, items, emptyText) {
  const ui = (state.gk.ui.dcards = state.gk.ui.dcards || {});
  const skipped = (ui[key] = ui[key] || {done: [], at: 0});
  const open = items.filter(i => !skipped.done.includes(String(i.id)));
  if (!open.length) return `<p class="muted">${esc(items.length ? 'All decided. The changes are waiting for approval.' : emptyText)}</p>`;
  const at = Math.min(Math.max(skipped.at, 0), open.length - 1);
  const it = open[at];
  const facts = (it.facts || []).map(([l, v]) => `<div><dt>${esc(l)}</dt><dd>${v}</dd></div>`).join('');
  const nav = open.length > 1
    ? `<button type="button" class="btn btn-secondary btn-sm" data-gk-click="dcPrev" data-key="${esc(key)}" aria-label="Previous">Previous</button>` +
      `<button type="button" class="btn btn-secondary btn-sm" data-gk-click="dcNext" data-key="${esc(key)}" aria-label="Next">Next</button>` : '';
  return `<div class="gk-dcard" data-dcard="${esc(key)}" data-dcard-id="${esc(String(it.id))}" tabindex="-1">` +
    `<div class="gk-dcard-head"><strong>${open.length} ${open.length === 1 ? 'needs' : 'need'} your decision</strong><span class="muted">${at + 1} of ${open.length}</span></div>` +
    `<div class="gk-dcard-body"><div class="gk-dcard-title">${it.title}</div><dl class="gk-dcard-facts">${facts}</dl>` +
    (it.note ? `<p class="muted">${esc(it.note)}</p>` : '') + `</div>` +
    `<div class="gk-dcard-foot">${it.actions || ''}${nav}</div>` +
    `<p class="muted gk-dcard-keys">J next, K previous</p></div>`;
}
function gkDecided(key, id) {
  const ui = (state.gk.ui.dcards = state.gk.ui.dcards || {});
  const s = (ui[key] = ui[key] || {done: [], at: 0});
  s.done.push(String(id));
}
if (typeof GK_SCREENS !== 'undefined') {
  const dcStep = (el, d) => { const s = ((state.gk.ui.dcards = state.gk.ui.dcards || {})[el.dataset.key] = (state.gk.ui.dcards || {})[el.dataset.key] || {done: [], at: 0}); s.at = Math.max(0, s.at + d); };
  Object.assign(GK_SCREENS._any.click, {dcNext: el => dcStep(el, 1), dcPrev: el => dcStep(el, -1)});
}
document.addEventListener('keydown', event => {
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (event.key !== 'j' && event.key !== 'k') return;
  if (event.target.closest('input,textarea,select,[contenteditable]')) return;
  const card = document.querySelector('[data-dcard]');
  if (!card) return;
  const btn = card.querySelector(`[data-gk-click="${event.key === 'j' ? 'dcNext' : 'dcPrev'}"]`);
  if (btn) { event.preventDefault(); btn.click(); }
});
