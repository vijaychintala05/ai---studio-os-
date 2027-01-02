/* StudioOS: keeps every open screen up to date without a browser reload.
   Every 20 seconds, when the page is shown again, and when another screen is opened, it asks the server for one small
   stamp that changes whenever anything is saved, sent or decided. Only when the stamp has changed is the screen's data
   read again. It never draws over someone who is typing, dragging or answering a question; it waits until they stop. */
const FRESH_MS = 20000;
const fresh = {stamp: null, waiting: false, busy: false, typed: 0, forms: new WeakSet()};

// A form the person has typed or chosen something in is left alone until it is sent or closed.
function freshTouched(e) {
  fresh.typed = Date.now();
  const form = e.isTrusted && e.target.closest?.('#mainContent form');
  if (form) fresh.forms.add(form);
}
document.addEventListener('input', freshTouched, true);
document.addEventListener('change', freshTouched, true);

function freshBusy() {
  const el = document.activeElement;
  const main = document.getElementById('mainContent');
  return Boolean(document.querySelector('dialog[open]') || (typeof SENSE_DRAWER !== 'undefined' && SENSE_DRAWER.open)
    || (typeof flowHold !== 'undefined' && flowHold) || (typeof tpDrag !== 'undefined' && (tpDrag.live || tpDrag.busy.size))
    || document.body.classList.contains('chat-mode') || state.mustSetup2fa
    || (el && main?.contains(el) && el.matches('input, textarea, select, [contenteditable="true"]'))
    || Date.now() - fresh.typed < 4000
    || [...(main?.querySelectorAll('form') || [])].some(form => fresh.forms.has(form)));
}

async function freshCheck() {
  if (!state.user || state.mustSetup2fa || document.hidden || fresh.busy) return;
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return;
  fresh.busy = true;
  const session = state.session;
  try {
    const {stamp} = await api('/api/changes');
    if (session !== state.session) return;
    if (fresh.stamp === null) fresh.stamp = stamp;
    else if (stamp !== fresh.stamp) { fresh.stamp = stamp; fresh.waiting = true; }
    if (fresh.waiting && !freshBusy()) await freshDraw();
  } catch (_) { /* the next check tries again */ } finally { fresh.busy = false; }
}

// Read the data again and keep the person where they were: the scroll place, the open sections and the focused button.
async function freshDraw() {
  fresh.waiting = false;
  const view = state.view, top = window.scrollY;
  const open = [...document.querySelectorAll('#mainContent details')].map(d => d.open);
  await refresh();
  if (state.view === 'project' && state.pp?.id && typeof ppLoad === 'function') { if (await ppLoad(state.pp.id)) render(); }
  if (state.view === 'sitework' && typeof swLoad === 'function' && sw.data && !sw.loading) await swLoad();
  if (state.view === 'home' && typeof anHome === 'function') anHome();
  if (state.view !== view) return;
  const now = [...document.querySelectorAll('#mainContent details')];
  if (now.length === open.length) now.forEach((d, i) => { d.open = open[i]; });
  if (Math.abs(window.scrollY - top) > 4) window.scrollTo(0, top);
}

// After this person's own save the lists are read again at once, so the next check need not read them all a second time. The stamp comes
// from the save itself, before that reading, so another person's later change still counts as new. Home and a project page hold more
// than these lists, so there the next check still draws them again.
const _freshRefresh = refresh;
refresh = async function (...args) {
  const saved = state.savedStamp, session = state.session;
  state.savedStamp = null;
  const out = await _freshRefresh.apply(this, args);
  if (saved && session === state.session && !state.refreshFailed?.length && !['home', 'project'].includes(state.view)) fresh.stamp = saved;
  return out;
};

const _freshSwitchView = switchView;
switchView = function (view) {
  const out = _freshSwitchView.apply(this, arguments);
  if (state.user) setTimeout(freshCheck, 50);
  return out;
};
document.addEventListener('visibilitychange', () => { if (!document.hidden) freshCheck(); });
window.addEventListener('focus', () => freshCheck());
setInterval(freshCheck, FRESH_MS);
