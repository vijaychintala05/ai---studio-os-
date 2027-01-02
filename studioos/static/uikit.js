'use strict';
/* StudioOS UI kit: small shared parts used by many screens. Plain JS, strict CSP: no inline styles, every visual change is a class
   or a data attribute that the stylesheet (uikit.css) reads. The ideas come from open-source libraries reviewed in
   UI_IMPROVEMENT_PLAN.md (Sonner for toasts, NumberFlow for rolling numbers, Base UI for sheets, BoardUI for the scroll fade);
   no code was copied from them. Loaded after app.js and icons.js, before the screens that use it. */

const uiReducedMotion = () => !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

// ------------------------------------------------------------------ rolling numbers
/* uiDigits('₹12.4L', 'kpi-cash') gives a number whose digits roll to their new value when it changes. Each digit keeps its real
   character in the page (so copying, tests and screen readers read the true value) and a CSS column of 0-9 slides behind it,
   chosen by a class d0..d9. Give a stable key to animate between renders; without a key the number is drawn still. */
function uiDigits(value, key) {
  const text = String(value ?? '');
  const cells = [...text].map(ch => /[0-9]/.test(ch)
    ? `<span class="ui-d d${ch}"><span class="ui-d-real">${ch}</span></span>`
    : `<span class="ui-d-sym">${esc(ch)}</span>`).join('');
  return `<span class="ui-num"${key ? ` data-num-key="${esc(key)}"` : ''} data-num="${esc(text)}">${cells}</span>`;
}
const UI_NUM_LAST = new Map();
function uiRollNumbers(root) {
  const nodes = root.querySelectorAll ? root.querySelectorAll('.ui-num[data-num-key]') : [];
  nodes.forEach(node => {
    const key = node.dataset.numKey, now = node.dataset.num, before = UI_NUM_LAST.get(key);
    UI_NUM_LAST.set(key, now);
    if (before === undefined || before === now || uiReducedMotion()) return;
    // Line the old digits up from the right, start every column at its old digit, then let the transition roll to the new one.
    const digits = [...node.querySelectorAll('.ui-d')];
    const old = [...before].filter(ch => /[0-9]/.test(ch));
    const shift = digits.length - old.length;
    const target = digits.map(d => d.className);
    digits.forEach((d, i) => { d.className = `ui-d d${old[i - shift] ?? '0'}`; });
    void node.offsetWidth;                                   // commit the start position before rolling
    digits.forEach((d, i) => { d.className = target[i] + ' is-rolling'; });
  });
}
if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined') {
  // Runs before the browser paints the new screen, so the roll starts from the old value with no flash.
  new MutationObserver(records => {
    for (const r of records) r.addedNodes.forEach(n => { if (n.nodeType === 1) { if (n.matches?.('.ui-num[data-num-key]')) uiRollNumbers(n.parentNode || n); else uiRollNumbers(n); } });
  }).observe(document.documentElement, {childList: true, subtree: true});
}

// ------------------------------------------------------------------ toasts
/* A stack of short messages at the screen edge. At most three show; the two behind peek out above the front one. A message goes
   after four seconds (eight with a button). A plain message never blocks the page under it; one with a button can be pointed at or
   tabbed into, which stops every clock and spreads the stack, and swiped away (45 px, or a quick flick). The clocks also stop while
   the page is hidden. Errors stay until closed and never hide in the stack. */
const UI_TOAST = {life: 4000, visible: 3, swipe: 45, flick: 0.11, leave: 200, paused: false};
const uiToastTimers = new WeakMap();

function uiToastBox() { return document.getElementById('toasts'); }
function uiToastLayout() {
  const box = uiToastBox();
  if (!box) return;
  const live = [...box.querySelectorAll('.toast:not(.is-leaving)')];
  // Too many: the oldest message that is not an error goes first, so a problem is never pushed out by good news.
  while (live.length > UI_TOAST.visible + 2) {
    const drop = live.find(t => !t.classList.contains('error')) || live[0];
    live.splice(live.indexOf(drop), 1);
    uiToastLeave(drop);
  }
  // Errors are always in front (newest error first); good news peeks from behind them. The CSS puts errors last in the list too,
  // so spreading the stack never moves the front message out from under the pointer.
  const order = [...live.filter(t => !t.classList.contains('error')), ...live.filter(t => t.classList.contains('error'))];
  order.forEach((t, i) => {
    const behind = order.length - 1 - i;
    t.dataset.behind = behind < UI_TOAST.visible ? String(behind) : 'hidden';
  });
  // An error and good news together are listed one above the other: the error never hides what just worked.
  const mixed = order.some(t => t.classList.contains('error')) && order.some(t => !t.classList.contains('error'));
  box.classList.toggle('has-stack', order.length > 1 && !mixed);
}
/* Where the messages stand: the usual corner, unless that covers something the person needs, such as a button, a box or a total.
   Then the first corner that covers nothing, or the one that covers the least. Only the part of the screen in use counts: behind
   an open side panel the page is out of reach, so its corner is free. */
const UI_TOAST_SPOTS = ['', 'at-left', 'at-top', 'at-top-left'];
const UI_TOAST_AVOID = 'button,a[href],input:not([type=hidden]),select,textarea,summary,output,[role="button"],[role="alert"],.ui-sum,.bk-totals,.money-total,[data-total]';
/* A page that redraws after a file is chosen makes a new, empty file box, which reads "No file chosen". A box marked with
   fileChosenHtml() gets its file back after the redraw, and forgets it once the box has left the page. */
const uiChosenFiles = new Map();
function fileChosenHtml(id) {
  return `<span hidden data-file-chosen="${esc(id)}"></span>`;
}
function uiKeepFiles() {
  for (const [id, files] of uiChosenFiles) {
    const box = document.getElementById(id);
    if (!box) uiChosenFiles.delete(id);
    else if (!box.files.length) box.files = files;
  }
}
document.addEventListener('change', e => {
  const box = e.target;
  if (box?.type !== 'file' || !box.id || !document.querySelector(`[data-file-chosen="${CSS.escape(box.id)}"]`)) return;
  if (!box.files.length) { uiChosenFiles.delete(box.id); return; }
  if (!uiChosenFiles.size) uiFileWatch.observe(document.body, {childList: true, subtree: true});
  uiChosenFiles.set(box.id, box.files);
}, true);
const uiFileWatch = typeof MutationObserver === 'undefined' ? null
  : new MutationObserver(() => { uiKeepFiles(); if (!uiChosenFiles.size) uiFileWatch.disconnect(); });

function uiToastPlace() {
  const box = uiToastBox();
  if (!box || !box.childElementCount || document.body.classList.contains('chat-mode')) { box?.classList.remove(...UI_TOAST_SPOTS.filter(Boolean)); return; }
  const open = [...document.querySelectorAll('dialog[open]')].pop() || document.querySelector('#senseDrawer:not([hidden])');
  const inUse = open && open.getClientRects().length ? open : document.body;
  const things = [...inUse.querySelectorAll(UI_TOAST_AVOID)].filter(el => !box.contains(el) && !el.closest('[inert]'))
    .map(el => el.getBoundingClientRect()).filter(r => r.width && r.height && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth);
  // The words of a table count too, and the box being filled in counts most.
  const words = [...inUse.querySelectorAll('td,th')].map(el => el.getBoundingClientRect()).filter(r => r.width && r.bottom > 0 && r.top < innerHeight);
  const at = document.activeElement?.matches?.('input,select,textarea') && inUse.contains(document.activeElement) ? document.activeElement.getBoundingClientRect() : null;
  let best = null;
  for (const spot of UI_TOAST_SPOTS) {
    box.classList.remove(...UI_TOAST_SPOTS.filter(Boolean));
    if (spot) box.classList.add(spot);
    const covers = [...box.querySelectorAll('.toast:not(.is-leaving)')].map(t => t.getBoundingClientRect());
    const under = r => covers.some(c => r.left < c.right && r.right > c.left && r.top < c.bottom && r.bottom > c.top);
    const count = things.filter(under).length + words.filter(under).length / 4 + (at && under(at) ? 5 : 0);
    if (!best || count < best.count) best = {spot, count};
    if (!count) break;
  }
  box.classList.remove(...UI_TOAST_SPOTS.filter(Boolean));
  if (best.spot) box.classList.add(best.spot);
}
function uiToastClock(node, start) {
  const t = uiToastTimers.get(node);
  if (!t || node.classList.contains('error')) return;
  clearTimeout(t.timer);
  if (start && !UI_TOAST.paused && !document.hidden) {
    t.started = Date.now();
    t.timer = setTimeout(() => uiToastLeave(node), Math.max(0, t.left));
  } else if (!start && t.started) {
    t.left -= Date.now() - t.started;                        // keep what is left, so a pause does not restart the clock
    t.started = 0;
  }
}
function uiToastAll(start) {
  const box = uiToastBox();
  if (box) box.querySelectorAll('.toast:not(.is-leaving)').forEach(n => uiToastClock(n, start));
}
function uiToastLeave(node) {
  if (!node || !node.isConnected || node.classList.contains('is-leaving')) return;
  const t = uiToastTimers.get(node);
  if (t) clearTimeout(t.timer);
  node.classList.add('is-leaving');
  setTimeout(() => {
    node.remove();
    // Nobody is pointing at an empty stack: without this, a message that left from under a finger stopped the clock for the next one.
    if (!uiToastBox()?.childElementCount) { UI_TOAST.paused = false; uiToastBox()?.classList.remove('is-open'); }
    uiToastLayout();
  }, uiReducedMotion() ? 0 : UI_TOAST.leave);
  uiToastLayout();
}
// Opening another screen puts away the errors of the one you left. Called by switchView.
function uiToastLeaveErrors() {
  uiToastBox()?.querySelectorAll('.toast.error:not(.is-leaving)').forEach(node => { if (Date.now() - Number(node.dataset.at || 0) > 1500) uiToastLeave(node); });
}
// Trying again puts away the old problem: if it is still there, the new answer says so.
if (typeof document !== 'undefined') {
  document.addEventListener('submit', uiToastLeaveErrors, true);
  // So does correcting a box: the message was about what stood there before.
  document.addEventListener('change', e => { if (e.target?.closest?.('form,dialog') && !e.target.closest('#toasts')) uiToastLeaveErrors(); }, true);
}
// Called by notify() in app.js with the finished message node.
function uiToastAdd(node) {
  const box = uiToastBox();
  if (!box) return;
  // The same message already on screen stands for both: a failing server must not fill the screen with copies.
  const same = [...box.querySelectorAll('.toast:not(.is-leaving)')].find(other => other.className === node.className
    && other.textContent === node.textContent && other.dataset.pendingTicket === node.dataset.pendingTicket);
  if (same) same.remove();
  if (!/\berror\b/.test(node.className) && typeof uiToastLeaveErrors === 'function') uiToastLeaveErrors();    // it worked now: the older problem is over
  box.appendChild(node);
  node.dataset.at = String(Date.now());
  uiToastTimers.set(node, {timer: 0, left: node.querySelector('.toast-action') ? UI_TOAST.life * 2 : UI_TOAST.life, started: 0});   // a message with a button stays longer
  uiToastLayout();
  uiToastPlace();
  uiToastClock(node, true);
}
(function uiToastWiring() {
  if (typeof document === 'undefined') return;
  const pause = on => { UI_TOAST.paused = on; uiToastBox()?.classList.toggle('is-open', on); uiToastAll(!on); };
  // Leaving closes the stack only after a moment, so crossing the gap between two messages does not fold it under the pointer.
  let closing = 0;
  document.addEventListener('pointerover', e => {
    if (e.pointerType !== 'mouse') return;                   // a finger does not hover: a tap must not stop the clock
    if (!e.target.closest?.('#toasts .toast')) return;
    clearTimeout(closing);
    if (!UI_TOAST.paused) pause(true);
  });
  document.addEventListener('pointerout', e => {
    if (!e.target.closest?.('#toasts') || e.relatedTarget?.closest?.('#toasts .toast')) return;
    clearTimeout(closing);
    closing = setTimeout(() => { if (!uiToastBox()?.contains(document.activeElement)) pause(false); }, 300);
  });
  document.addEventListener('focusin', e => { if (e.target.closest?.('#toasts')) pause(true); });
  document.addEventListener('focusout', e => { if (e.target.closest?.('#toasts') && !e.relatedTarget?.closest?.('#toasts')) pause(false); });
  document.addEventListener('visibilitychange', () => uiToastAll(!document.hidden));
  window.addEventListener('resize', () => uiToastPlace());
  // Swipe a message away: right or down. The message follows in three steps (classes), then leaves past 45 px or on a flick.
  let drag = null;
  document.addEventListener('pointerdown', e => {
    const node = e.target.closest?.('#toasts .toast');
    if (!node || e.target.closest('button,a')) return;
    drag = {node, x: e.clientX, y: e.clientY, at: Date.now(), dist: 0, axis: ''};
  });
  document.addEventListener('pointermove', e => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.axis && Math.hypot(dx, dy) > 6) drag.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
    drag.dist = Math.max(0, drag.axis === 'x' ? dx : drag.axis === 'y' ? dy : 0);
    const step = drag.dist >= 36 ? 3 : drag.dist >= 20 ? 2 : drag.dist >= 8 ? 1 : 0;
    drag.node.dataset.drag = step ? `${drag.axis}${step}` : '';
  });
  const end = () => {
    if (!drag) return;
    const {node, dist, at, axis} = drag;
    drag = null;
    const speed = dist / Math.max(1, Date.now() - at);
    if (dist >= UI_TOAST.swipe || (dist > 8 && speed > UI_TOAST.flick)) { node.dataset.drag = ''; node.classList.add(`is-swiped-${axis || 'x'}`); uiToastLeave(node); }
    else node.dataset.drag = '';
  };
  document.addEventListener('pointerup', end);
  document.addEventListener('pointercancel', end);
}());

// ------------------------------------------------------------------ scroll fade
/* Long lists that scroll under a header soften their top edge once you scroll, instead of cutting text in half. The top bar gets
   the same soft edge when the page itself scrolls. Purely a class; the look is in uikit.css. */
const UI_FADE_AREAS = '.ov-body,.sense-split-left,.ui-fade,.sense-drawer-body';
if (typeof document !== 'undefined') {
  document.addEventListener('scroll', e => {
    const el = e.target === document ? null : e.target;
    if (!el) { document.body.classList.toggle('is-scrolled', window.scrollY > 4); return; }
    if (el.matches?.(UI_FADE_AREAS)) el.classList.toggle('is-scrolled', el.scrollTop > 4);
  }, {capture: true, passive: true});
}

// ------------------------------------------------------------------ loading rows
/* A sum the way it is written in an account book: the figures, the sign between them, and a double rule under the answer.
   The double rule is only drawn when the figures are settled; `open` leaves a broken line, so a wrong total never looks final.
   parts: [{label, value}], ops: the signs between them (one fewer than the parts), the last part is the answer. */
function uiSum(parts, ops, {open = false, note = '', label = ''} = {}) {
  return `<div class="ui-sum${open ? ' is-open' : ''}" role="group" aria-label="${esc(label)}">` + parts.map((p, i) =>
    `${i ? `<span class="ui-sum-op" aria-hidden="true">${esc(ops[i - 1])}</span>` : ''}<span class="ui-sum-part${i === parts.length - 1 || p.ruled ? ' is-answer' : ''}">` +
    `<span class="ui-sum-label">${esc(p.label)}</span><span class="ui-sum-figure">${esc(p.value)}</span></span>`).join('') +
    (note ? `<span class="ui-sum-note">${note}</span>` : '') + '</div>';
}

/* Placeholder rows shaped like the list that is coming, with a short spoken label. Motion stops when reduced motion is asked. */
function uiSkeleton(rows = 3, label = 'Loading…', extra = '') {
  return `<div class="ui-skel${extra ? ' ' + extra : ''}" role="status"><span class="sr-only">${esc(label)}</span>` +
    Array.from({length: rows}, (_, i) => `<div class="ui-skel-row" aria-hidden="true"><span class="ui-skel-dot"></span><span class="ui-skel-lines"><span class="ui-skel-line w${(i % 3) + 1}"></span><span class="ui-skel-line short"></span></span></div>`).join('') +
    `</div>`;
}

/* A loading state for a whole screen or panel: the same placeholder rows, and also the shared `loading` class so that "is the page
   still loading?" checks (and the pulse rules for .loading) treat it like the plain line it replaces. */
function uiLoading(rows = 4, label = 'Loading…') { return uiSkeleton(rows, label, 'loading'); }

// ------------------------------------------------------------------ rolling figures on tiles
/* Every figure tile (.v-tile-value, .stat-value) rolls its digits when the value changes between draws, with no change to the
   screens that draw them: after each render the plain text is swapped for the same text made by uiDigits, keyed by screen and
   label. The real characters stay in the page, so copying, tests and screen readers see the same value. */
function uiNumberize(root = document.getElementById('mainContent')) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll('.v-tile-value,.stat-value').forEach((el, index) => {
    if (el.children.length || el.querySelector('.ui-num')) return;
    const text = el.textContent.trim();
    if (!text || text.length > 20 || !/[0-9]/.test(text)) return;
    const label = el.parentElement?.querySelector('.v-tile-label,.stat-top')?.textContent.trim() || String(index);
    el.innerHTML = uiDigits(text, `${typeof state === 'object' ? state.view : ''}|${label}`);
  });
}
if (typeof onAfterRender === 'function') onAfterRender(() => uiNumberize());
if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined') {
  // Some panels redraw their figures on their own (a report tab, a refreshed tile row) without a full screen draw.
  let numTimer = 0;
  new MutationObserver(records => {
    if (!records.some(r => [...r.addedNodes].some(n => n.nodeType === 1 && (n.matches?.('.v-tile-value,.stat-value') || n.querySelector?.('.v-tile-value,.stat-value'))))) return;
    clearTimeout(numTimer);
    numTimer = setTimeout(() => uiNumberize(), 0);
  }).observe(document.documentElement, {childList: true, subtree: true});
}

// ------------------------------------------------------------------ narrow a long list as you type
/* A select marked data-find gets a small box above its label. Typing keeps the options that fit (the same scoring as the Ctrl+K
   search: "bnk" finds Bank), always keeping the chosen one. The select is never replaced, so forms, labels and tests are unchanged.
   The box sits outside the field's <label>, so the field keeps its own name. */
const UI_FIND_ALL = new WeakMap(), UI_FIND_SHOWN = new WeakMap();
const uiFindSig = select => [...select.options].map(o => o.value).join('|');
function uiFindFit(text, query) {
  const words = String(query || '').toLowerCase().split(/\s+/).filter(Boolean), hay = String(text || '').toLowerCase();
  return words.every(w => hay.includes(w) || (typeof navFuzzy === 'function' && navFuzzy(hay, w) >= 0.6));
}
function uiFindApply(select, input) {
  // If a loader gave the select new choices since the last narrowing, start from those.
  if (!UI_FIND_ALL.has(select) || UI_FIND_SHOWN.get(select) !== uiFindSig(select)) UI_FIND_ALL.set(select, [...select.options].map(o => o.cloneNode(true)));
  const keep = select.value;
  select.replaceChildren(...UI_FIND_ALL.get(select).filter(o => o.value === keep || o.value === '' || uiFindFit(o.textContent, input.value)).map(o => o.cloneNode(true)));
  select.value = keep;
  UI_FIND_SHOWN.set(select, uiFindSig(select));
}
function uiFindEnhance(root = document) {
  root.querySelectorAll('select[data-find]:not([data-find-on])').forEach(select => {
    if (select.options.length < 13) return;                 // a short list needs no box; it is checked again when the choices change
    select.dataset.findOn = '1';
    const label = select.closest('label') || select;
    const input = document.createElement('input');
    input.type = 'search'; input.className = 'form-input ui-find'; input.placeholder = 'Type to narrow the list';
    input.setAttribute('aria-label', 'Type to narrow the list'); input.autocomplete = 'off';
    input.addEventListener('input', () => uiFindApply(select, input));
    // In a form laid out in columns the two share one place, so the box never looks like a field of its own.
    const grid = typeof getComputedStyle === 'function' && /grid/.test(getComputedStyle(label.parentNode).display);
    if (!grid) { label.parentNode.insertBefore(input, label); return; }
    const cell = document.createElement('div');
    cell.className = 'ui-find-cell ' + [...label.classList].filter(c => /full|wide|span/.test(c)).join(' ');
    label.parentNode.insertBefore(cell, label);
    cell.append(input, label);
  });
}
if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined') {
  let findTimer = 0;
  new MutationObserver(records => {
    if (!records.some(r => [...r.addedNodes].some(n => n.nodeType === 1 && (n.tagName === 'OPTION' || n.tagName === 'SELECT' || n.querySelector?.('select[data-find]'))))) return;
    clearTimeout(findTimer);
    findTimer = setTimeout(() => uiFindEnhance(), 30);
  }).observe(document.documentElement, {childList: true, subtree: true});
}

// ------------------------------------------------------------------ phone bottom sheets
/* On a phone the side panel (task details, "New" forms, contacts, the Ask panel) is a bottom sheet with two resting heights (the Base UI
   drawer idea of snap points): its own height, and nearly the full screen. Drag the handle or the title up to make it full; drag down
   from full to go back, and down again to close. A tap on the handle switches between the two. The CSS decides what the sheet looks
   like (one class, is-full); on a wide screen the handle is hidden and nothing here runs. */
const uiSheetPhone = () => !!(window.matchMedia && window.matchMedia('(max-width:599px)').matches);
function uiSheetSet(full) {
  const drawer = document.getElementById('senseDrawer'), handle = document.getElementById('senseDrawerHandle');
  if (!drawer) return;
  drawer.classList.toggle('is-full', full);
  if (handle) handle.setAttribute('aria-label', full ? 'Make the panel smaller' : 'Make the panel full height');
}
function uiSheetReset(full = false) { uiSheetSet(full); }
(function uiSheetGestures() {
  if (typeof document === 'undefined') return;
  let y0 = null;
  document.addEventListener('touchstart', e => { y0 = uiSheetPhone() && e.target.closest('#senseDrawerHandle,.sense-drawer-head') && !e.target.closest('button:not(#senseDrawerHandle)') ? e.touches[0].clientY : null; }, {passive: true});
  document.addEventListener('touchend', e => {
    if (y0 === null) return;
    const dy = e.changedTouches[0].clientY - y0; y0 = null;
    const drawer = document.getElementById('senseDrawer');
    if (!drawer || drawer.hidden) return;
    const full = drawer.classList.contains('is-full');
    if (dy < -60 && !full) uiSheetSet(true);
    else if (dy > 90) { if (full) uiSheetSet(false); else if (typeof closeSenseDrawer === 'function') closeSenseDrawer(); }
  }, {passive: true});
  document.addEventListener('click', e => {
    if (!e.target.closest('#senseDrawerHandle')) return;
    uiSheetSet(!document.getElementById('senseDrawer').classList.contains('is-full'));
  });
}());

// ------------------------------------------------------------------ filter bar
/* One slim row above a list: search, one Filter button, and the switches that belong to the page. Everything that narrows the list
   sits behind the Filter button; whatever is switched on shows under the row as a chip that removes it. The menu opens and closes
   without drawing the page again, and stays open while a choice inside it does draw the page again. */
const UI_BAR_OPEN = new Set(), UI_BAR_FLIP = new Set();      // FLIP: no room on the right, so the menu hangs from the button's right edge
const uiFilterField = (label, control) => `<label class="sb-field"><span>${esc(label)}</span>${control}</label>`;
function uiFilterMenu(id, count, body, label = 'Filter') {
  const open = UI_BAR_OPEN.has(id);
  return `<div class="sb-menu" data-sb-menu="${esc(id)}"><button type="button" class="sb-btn${count ? ' is-on' : ''}" data-sb-toggle="${esc(id)}" aria-expanded="${open}" aria-controls="sb-${esc(id)}">` +
    `${icon('filter', 14)}<span>${esc(label)}</span>${count ? `<span class="sb-n" aria-label="${Number(count)} on">${Number(count)}</span>` : ''}</button>` +
    `<div class="sb-pop${UI_BAR_FLIP.has(id) ? ' sb-flip' : ''}" id="sb-${esc(id)}" role="group" aria-label="${esc(label)}"${open ? '' : ' hidden'}>${body}</div></div>`;
}
// chips: [{label, value, attrs, tone}]. attrs are the data attributes the page listens for to switch that one filter off.
function uiFilterChips(chips, clearAttrs, note = '') {
  if (!chips.length) return '';
  return `<div class="sb-chips" role="group" aria-label="Filters that are on">` + chips.map(c =>
    `<button type="button" class="sb-chip${c.tone ? ` ${c.tone}` : ''}" ${c.attrs} aria-label="Remove filter: ${esc(c.label ? `${c.label} ${c.value}` : c.value)}">` +
    `${c.label ? `<span class="sb-chip-k">${esc(c.label)}</span> ` : ''}<span class="sb-chip-v">${esc(c.value)}</span>${icon('close', 12)}</button>`).join('') +
    `<button type="button" class="sb-clear" ${clearAttrs}>Clear filters</button>${note ? `<span class="sb-note" aria-live="polite">${esc(note)}</span>` : ''}</div>`;
}
function uiFilterSet(id, open) {
  UI_BAR_OPEN[open ? 'add' : 'delete'](id);
  const menu = document.querySelector(`[data-sb-menu="${id}"]`);
  if (!menu) return;
  const pop = menu.querySelector('.sb-pop');
  pop.hidden = !open;
  if (open) {
    UI_BAR_FLIP.delete(id);
    pop.classList.remove('sb-flip');
    if (pop.getBoundingClientRect().right > document.documentElement.clientWidth - 8) { UI_BAR_FLIP.add(id); pop.classList.add('sb-flip'); }
  }
  menu.querySelector('.sb-btn').setAttribute('aria-expanded', String(open));
}
(function uiFilterWiring() {
  if (typeof document === 'undefined' || !document.addEventListener) return;
  document.addEventListener('click', e => {
    const toggle = e.target.closest?.('[data-sb-toggle]'), inside = e.target.closest?.('[data-sb-menu]')?.dataset.sbMenu;
    [...UI_BAR_OPEN].filter(id => id !== inside).forEach(id => uiFilterSet(id, false));
    if (toggle) uiFilterSet(toggle.dataset.sbToggle, !UI_BAR_OPEN.has(toggle.dataset.sbToggle));
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || !UI_BAR_OPEN.size) return;
    const id = [...UI_BAR_OPEN].pop(), menu = document.querySelector(`[data-sb-menu="${id}"]`);
    uiFilterSet(id, false);
    if (menu) { e.stopPropagation(); menu.querySelector('.sb-btn').focus(); }
  }, true);
  // A choice in the menu usually draws the page again: put the keyboard back on the same control.
  document.addEventListener('change', e => {
    const el = e.target, menu = el.closest?.('[data-sb-menu]')?.dataset.sbMenu, name = el.getAttribute?.('aria-label') || el.name;
    if (!menu || !name) return;
    setTimeout(() => {
      if (el.isConnected) return;
      const same = [...document.querySelectorAll(`[data-sb-menu="${menu}"] :is(select,input)`)].find(x => (x.getAttribute('aria-label') || x.name) === name);
      same?.focus({preventScroll: true});
    }, 0);
  });
})();

/* On a phone no table scrolls sideways: one that is too wide becomes a block for each row, with the column name beside each value.
   The layout is .w-table-stack in theme.css, which a wider screen ignores. */
function uiStackWideTables(root) {
  root.querySelectorAll('.w-table-wrap > .w-table:not(.w-table-stack)').forEach(table => {
    const wrap = table.parentElement;
    if (!wrap.clientWidth || wrap.scrollWidth <= wrap.clientWidth + 1) return;
    if (!['auto', 'scroll'].includes(getComputedStyle(wrap).overflowX)) return;      // it has a phone layout of its own
    const names = [...(table.tHead?.rows[0]?.cells || [])];
    if (!names.length || names.some(th => th.colSpan > 1)) return;
    [...table.tBodies, ...(table.tFoot ? [table.tFoot] : [])].forEach(part => [...part.rows].forEach(row => {
      let at = 0;
      [...row.cells].forEach(cell => {
        const name = names[at]?.textContent.trim();
        if (name && cell.colSpan === 1 && !cell.dataset.label) cell.dataset.label = name;
        at += cell.colSpan;
      });
    }));
    table.classList.add('w-table-stack');
  });
}
if (typeof window !== 'undefined' && window.matchMedia && typeof MutationObserver === 'function' && document.body) {
  const phone = window.matchMedia('(max-width: 599px)');
  let waiting = 0;
  const fit = () => { if (phone.matches && !waiting) waiting = requestAnimationFrame(() => { waiting = 0; uiStackWideTables(document.body); }); };
  new MutationObserver(fit).observe(document.body, {childList: true, subtree: true});
  window.addEventListener('resize', fit);
}
