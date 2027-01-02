'use strict';
/* StudioOS navigation rules (App Flows map):
   - Back goes where you came from: each screen change is a history entry, so the phone's Back button walks back through screens.
   - Reopen at the last screen if you were away less than 30 minutes, otherwise start at Home.
   - Undo for 10 seconds after any approval: the approval is held for 10 seconds with an Undo button, and only then sent.
   - The Inbox has two parts: Needs you (waiting for a decision) and Updates (already decided).
   - Long-press on the Capture tab opens New.
   Loaded after shell.js and overlays.js. No inline styles (strict CSP). */

Object.assign(state, {flow: {inbox: 'needs', started: false, pop: false, ovPop: false}});

const FLOW_LAST = 'studioos-last';
const FLOW_AWAY_MS = 30 * 60 * 1000;
const FLOW_UNDO_SECONDS = 10;
const FLOW_APPROVALS = ['approve-save-change', 'approve-ticket-item', 'commit-ticket', 'approve-cost', 'approve-payment', 'approve-new-type', 'w-approve', 'cx-approve'];

// pure rules (also run by the tests) ----------------------------------------------------------------
function flowChooseStart(saved, now, validViews, home) {
  if (saved && typeof saved.view === 'string' && Number.isFinite(saved.ts) && now - saved.ts >= 0 && now - saved.ts <= FLOW_AWAY_MS && validViews.includes(saved.view)) return saved.view;
  return home;
}
const FLOW_BLOCKING_FLAGS = ['possible_duplicate', 'near_match_existing', 'unusually_high_amount', 'amount_from_file'];
function flowTicketIsClean(t) {
  const pending = (t.items || []).filter(i => i.status === 'pending');
  if (!pending.length) return false;
  for (const item of pending) {
    if (item.item_type === 'propose_data_type') return false;
    if (item.last_edited_by != null) return false;
    const text = (item.flags || []).map(f => String(f).toLowerCase()).join(' ');
    if (FLOW_BLOCKING_FLAGS.some(flag => text.includes(flag))) return false;
  }
  return true;
}
function flowTicketIsHighRisk(t) {
  const pending = (t.items || []).filter(i => i.status === 'pending');
  if (!flowTicketIsClean(t)) return true;
  return pending.some(i => {
    const k = String(i.item_type || '');
    return k.startsWith('finance_') || k === 'reverse_saved_ticket' || k === 'legacy_money_action' || k.startsWith('period_');
  });
}
function flowInboxSplit(rows) {
  const done = t => ['committed', 'reversed', 'rejected', 'replaced'].includes(t.review_status || t.status);
  return {needs: rows.filter(t => !done(t)), updates: rows.filter(done)};
}

function flowSave() {
  if (!state.user || state.mustSetup2fa) return;
  try { localStorage.setItem(FLOW_LAST + ':' + state.user.username, JSON.stringify({view: state.view, projectTab: state.view === 'project' ? state.pp.tab : null, ts: Date.now(), pid: flowPlace(state.view), ticket: state.view === 'tickets' ? state.ticketDetail?.id || state.flow.restoringTicket : null})); } catch (e) { /* not kept */ }
}
function flowLoad() {
  try { return JSON.parse(localStorage.getItem(FLOW_LAST + ':' + state.user.username) || 'null'); } catch (e) { return null; }
}
const flowViews = saved => navEntriesFor(navRole(), navMenu()).map(entry => entry.view).concat(
  navCanOpen('projects') && state.projects.some(project => project.id === saved?.pid) ? ['project'] : [],
  navCanOpen('books') ? ['expenses', 'orders', 'bills', 'billsdue', 'paid', 'contacts'] : [],
  navCanOpen('books') && Number(saved?.pid) ? ['party'] : [],
  (navCanOpen('people') || navCanOpen('team')) && Number(saved?.pid) ? ['person'] : []
);

// Where a screen is open at: a project, a contact, one expense, or a page of the sales register.
function flowPlace(view) {
  if (view === 'project') return state.pp.id || null;
  if (view === 'party') return state.bk?.partyId || null;
  if (view === 'expenses') return state.ml?.lists.expenses?.open || null;
  if (view === 'person') return state.gk?.ui.personId || null;
  if (view === 'reports') return state.bm?.page || null;            // Fixed assets, Yearly budgets and the other tools are pages of their own
  return view === 'sales' ? state.sales?.tab || null : null;
}
function flowGoTo(entry) {
  if (entry.v === 'project') { ppSelect(entry.pid); state.pp.tab = entry.projectTab || 'overview'; }
  if (entry.v === 'party') Object.assign(state.bk, {partyId: Number(entry.pid), party: null, loading: null});
  if (entry.v === 'expenses') mlState('expenses').open = Number(entry.pid) || null;
  if (entry.v === 'sales' && ['quotes', 'invoices', 'credits'].includes(entry.pid) && typeof salesBook === 'function') salesBook().tab = entry.pid;
  if (entry.v === 'person') state.gk.ui.personId = Number(entry.pid) || null;
  if (entry.v === 'reports' && typeof BM_PAGES === 'object') {
    if (BM_PAGES[entry.pid]) setTimeout(() => { if (state.view === 'reports') openBooksTool(entry.pid); }, 0);
    else if (state.bm.page) Object.assign(state.bm, {page: null, tool: null});
  }
}
// The web address of a screen, so it can be bookmarked or sent to a colleague: #/expenses/84. It says where, never what is there.
const flowAddress = entry => '#/' + entry.v + (entry.pid ? '/' + encodeURIComponent(entry.pid) : '');
function flowFromAddress(hash) {
  const m = /^#\/([a-z]+)(?:\/([A-Za-z0-9_-]{1,40}))?$/.exec(String(hash || ''));
  return m ? {v: m[1], pid: m[2] ? (/^\d+$/.test(m[2]) ? Number(m[2]) : m[2]) : null} : null;
}
const flowEntry = v => ({v, projectTab: v === 'project' ? state.pp.tab : null, owner: state.user.username, pid: flowPlace(v)});
function flowNote() {
  const entry = flowEntry(state.view);
  try { history.pushState(entry, '', flowAddress(entry)); } catch (e) { /* history blocked */ }
  flowSave();      // a browser refresh opens this page again, not the one before it
}

// history -------------------------------------------------------------------------------------------
const _flowSwitch = switchView;
switchView = function (v) {
  const fromOverlay = !state.ov && Boolean(history.state?.ov);
  if (state.user && !state.flow.pop && (state.view !== v || fromOverlay || (['project', 'party', 'person'].includes(v) && history.state?.pid !== flowPlace(v)))) {
    const entry = flowEntry(v);
    try {
      if (!fromOverlay && history.state) history.replaceState({...history.state, y: window.scrollY}, '');     // where you were, for Back
      if (fromOverlay) history.replaceState(entry, '', flowAddress(entry));
      else history.pushState(entry, '', flowAddress(entry));
    } catch (e) { /* history blocked */ }
  }
  _flowSwitch(v);
  flowSave();
};
window.addEventListener('popstate', e => {
  if (state.ov || state.flow.ovPop) { state.flow.ovPop = false; return; }       // that Back closed an overlay
  // An open box closes first and the page behind it stays, the way Back works on a phone. A box with typing in it asks, as Escape does.
  const box = [...document.querySelectorAll('dialog[open]')].at(-1);
  if (box && state.user) {
    const now = flowEntry(state.view);
    try { history.pushState(now, '', flowAddress(now)); } catch (err) { /* history blocked */ }
    if (box.dispatchEvent(new Event('cancel', {cancelable: true})) && box.isConnected && box.open) box.close();
    return;
  }
  const entry = e.state || (state.user && flowFromAddress(location.hash));      // no state: somebody typed or pasted an address
  if (state.user && entry && (!e.state || entry.owner === state.user.username) && flowViews(entry).includes(entry.v)) {
    state.flow.pop = true;
    flowGoTo(entry);
    try { flowBack(entry.y, _flowSwitch(entry.v)); flowSave(); } finally { state.flow.pop = false; }
  } else if (state.user && entry && !e.state) flowRefused(entry);
});
/* Some jobs open a screen that belongs to another part of StudioOS: a setting kept in Money, a project's drawings. A line at the
   top of that screen leads back to where the person came from, until they go somewhere else. */
let flowReturn = null;       // {label, view, go}
function flowReturnTo(label, view, go) { flowReturn = {label, view, go, session: state.session}; }
const _flowReturnSwitch = switchView;
switchView = function (v) {
  if (flowReturn && flowReturn.view !== v) flowReturn = null;
  if (state.view === 'project' && v !== 'project' && flowFromPage && !flowReturn && state.pp.id) {
    const id = state.pp.id, tab = state.pp.tab, name = state.pp.data?.project?.name || 'the project';
    flowReturnTo(name, v, () => openProject(id, tab));
  }
  return _flowReturnSwitch(v);
};
let flowFromPage = false;    // the last press was inside the page itself, not on a menu
document.addEventListener('click', e => {
  flowFromPage = Boolean(e.target.closest?.('#mainContent'));
  const item = e.target.closest?.('#sectionTabs [data-view], #subMenu [data-view]');
  if (item && document.getElementById('sectionTabs')?.parentElement?.dataset.workspace === 'settings' &&
      NAV_SECTIONS.find(x => x.id === 'money').tabs.some(t => t.view === item.dataset.view)) {
    flowReturnTo('Settings', item.dataset.view, () => switchView('allsettings'));
  }
  if (e.target.closest?.('[data-flow-return]') && flowReturn) { const go = flowReturn.go; flowReturn = null; go(); }
}, true);
// Money screens draw their own content once their figures arrive, so the line is put back whenever the page is drawn again.
let flowReturnWatch = null;
function flowReturnLine() {
  const main = document.getElementById('mainContent');
  if (!main) return;
  if (!flowReturnWatch && typeof MutationObserver === 'function') {
    flowReturnWatch = new MutationObserver(flowReturnLine);
    flowReturnWatch.observe(main, {childList: true});
  }
  if (!flowReturn || flowReturn.session !== state.session || flowReturn.view !== state.view || main.querySelector('[data-flow-return]')) return;
  main.insertAdjacentHTML('afterbegin', `<div class="flow-return"><button type="button" class="btn btn-secondary btn-sm" data-flow-return>← Back to ${esc(flowReturn.label)}</button></div>`);
}
onAfterRender(flowReturnLine);
function flowBack(y, loading) {
  if (!y) return;
  window.scrollTo(0, y);
  if (loading?.then) loading.then(() => window.scrollTo(0, y), () => {});      // the list may only be tall enough once it has arrived
}
// Somebody followed a link to a screen their role does not have: say so, rather than quietly showing another one.
function flowRefused(asked) {
  const known = navEntriesFor('admin', undefined).map(x => x.view).concat(['expenses', 'orders', 'bills', 'billsdue', 'paid', 'contacts']);
  if (known.includes(asked.v) && !flowViews(asked).includes(asked.v)) notify('You don’t have access to this screen.', true);
}

// reopen at the last screen, once, after sign-in ---------------------------------------------------------
const _flowRender = render;
render = function () {
  if (state.user && !state.mustSetup2fa && !state.flow.started) {
    state.flow.started = true;
    ovLoadScope();
    const asked = flowFromAddress(typeof location === 'undefined' ? '' : location.hash);
    const last = flowLoad();
    // The address wins. When it is the place this browser was last at, what was open there (a request, a project tab) comes back too.
    const same = asked && last && last.view === asked.v && (last.pid ?? null) === asked.pid;
    const saved = asked && flowViews(asked).includes(asked.v) ? {...(same ? last : {}), ...asked, view: asked.v, ts: Date.now()} : last;
    const start = flowChooseStart(saved, Date.now(), flowViews(saved), homeViewFor(state.user.role));
    if (saved && start === saved.view && saved.pid) flowGoTo({...saved, v: start});
    const moved = start !== state.view;
    state.view = start;
    if (start === 'tickets' && Number.isSafeInteger(saved?.ticket)) {
      const id = saved.ticket, session = state.session;
      state.flow.restoringTicket = id;
      api('/api/tickets/' + id).then(ticket => {
        if (state.session === session && state.view === 'tickets' && !state.ticketDetail) state.ticketDetail = ticket;
      }).catch(() => {}).finally(() => {
        if (state.session !== session) return;
        state.flow.restoringTicket = null;
        render();
      });
    }
    try { history.replaceState(flowEntry(state.view), '', flowAddress(flowEntry(state.view))); } catch (e) { /* ignore */ }
    if (asked) setTimeout(() => flowRefused(asked), 0);
    if (moved) { render(); flowSave(); return; }     // drawn from the top: a screen that a later file draws would show Home here
  }
  _flowRender();
  flowSave();
};

// Inbox: Needs you / Sent by me / Updates + Exceptions & Batch Approve ------------------------------------
const _flowTickets = tickets;
tickets = function () {
  const all = state.tickets || [];
  const split = flowInboxSplit(all);
  const mineOnly = t => !isApprover() && Number(t.submitter_id) === Number(state.user?.id) && !(t.items || []).some(i => i.status === 'returned');
  const sent = split.needs.filter(mineOnly);
  const needs = split.needs.filter(t => !mineOnly(t));
  const seg = state.flow.inbox;
  const cleanNeeds = needs.filter(flowTicketIsClean);
  const flaggedNeeds = needs.filter(flowTicketIsHighRisk);
  const rf = seg === 'needs' ? (state.flow.riskFilter || 'all') : 'all';
  const filteredNeeds = rf === 'flagged' ? flaggedNeeds : rf === 'clean' ? cleanNeeds : needs;
  state.tickets = seg === 'updates' ? split.updates : seg === 'sent' ? sent : filteredNeeds;
  state.ticketPageRawCount = all.length;
  state.ticketInboxSeg = seg;
  let html;
  try { html = _flowTickets(); } finally { state.tickets = all; delete state.ticketPageRawCount; delete state.ticketInboxSeg; }
  const tab = (k, label, n) => `<button type="button" class="w-tab${seg === k ? ' on' : ''}" role="tab" aria-selected="${seg === k}" data-flow="inbox" data-seg="${k}">${label} <span class="muted">${n}</span></button>`;
  const sentTab = sent.length || !isApprover() ? tab('sent', 'Sent by me', sent.length) : '';
  let batchBar = '';
  if (seg === 'needs' && isApprover() && needs.length) {
    const chip = (k, label, n) => `<button type="button" class="btn btn-sm ${rf === k ? 'btn-primary' : 'btn-secondary'}" data-flow="risk-filter" data-risk="${k}">${label} (${n})</button>`;
    const batchBtn = cleanNeeds.length
      ? `<button type="button" class="btn btn-accent btn-sm" data-flow="batch-approve-clean" data-ids="${cleanNeeds.map(t => Number(t.id)).join(',')}">Approve ${cleanNeeds.length} clean ${cleanNeeds.length === 1 ? 'request' : 'requests'}</button>`
      : '';
    batchBar = `<div class="flow-batch-bar"><div class="flow-batch-chips" role="group" aria-label="Filter queue">${chip('all', 'All waiting', needs.length)}${chip('flagged', 'Exceptions & money', flaggedNeeds.length)}${chip('clean', 'Clean & ready', cleanNeeds.length)}</div><div class="flow-batch-actions">${batchBtn}</div></div>`;
  }
  return `<div class="w-tabs" role="tablist" aria-label="Inbox">${tab('needs', 'Needs you', needs.length)}${sentTab}${tab('updates', 'Updates', split.updates.length)}</div>${batchBar}` + html;
};

// 10 seconds to undo an approval ---------------------------------------------------------------------------
let flowHold = null;
function flowBar() {
  let bar = document.getElementById('undoBar');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'undoBar';
    bar.className = 'undo-bar';
    document.body.appendChild(bar);
  }
  return bar;
}
function flowFire(held) {
  const t = document.createElement('button');
  Object.assign(t.dataset, held.dataset);
  t.dataset.flowGo = '1';
  document.body.appendChild(t);
  t.click();
  t.remove();
}
// An approval still in its 10 seconds is written down in this browser, so a reload or a closed page never loses it.
const FLOW_KEPT = 'studioos-approval-held';
function flowKeep(held) {
  try {
    if (held) localStorage.setItem(FLOW_KEPT, JSON.stringify({user: state.user?.username, dataset: held.dataset, label: held.label, at: Date.now()}));
    else localStorage.removeItem(FLOW_KEPT);
  } catch (_) { /* no storage: the page still asks before it closes */ }
}
function flowClearHold() {
  if (flowHold) { clearInterval(flowHold.timer); flowHold = null; flowKeep(null); }
  const bar = document.getElementById('undoBar');
  if (bar) bar.hidden = true;
}
function flowApproveHeld() {
  const held = flowHold;
  flowClearHold();
  if (held && held.session === state.session) flowFire(held);
}
function flowStartHold(held, words = 'Approval pending') {
  const bar = flowBar();
  bar.hidden = false;
  bar.innerHTML = `<span role="status">${esc(words)}: ${esc(held.label)}.</span><span aria-hidden="true" class="flow-countdown"></span><button type="button" class="btn btn-secondary btn-sm" data-flow="undo">Undo</button><button type="button" class="btn btn-primary btn-sm" data-flow="approve-now">Approve now</button>`;
  const countdown = bar.querySelector('[aria-hidden]');
  const paint = () => { countdown.textContent = `${held.left} s`; };
  flowHold = held;
  flowKeep(held);
  if (held.wait) return;       // left over from an earlier visit: the person decides, no countdown
  paint();
  held.timer = setInterval(() => {
    held.left -= 1;
    if (held.left <= 0) flowApproveHeld();
    else paint();
  }, 1000);
}
// The page was reloaded or closed inside the 10 seconds: carry the same approval on.
let flowResumed = false;
function flowResume() {
  if (flowResumed || !state.user || state.mustSetup2fa || !Array.isArray(state.tickets)) return;
  flowResumed = true;
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(FLOW_KEPT) || 'null'); } catch (_) { /* nothing kept */ }
  if (!kept || flowHold) return;
  if (kept.user !== state.user.username || Date.now() - kept.at > 86400000) { flowKeep(null); return; }
  const wait = Date.now() - kept.at > 60000;
  flowStartHold({dataset: kept.dataset, label: kept.label, left: FLOW_UNDO_SECONDS, session: state.session, wait},
    wait ? 'You approved this before the page closed. It is not saved yet' : 'Approval pending');
}
if (typeof onAfterRender === 'function') onAfterRender(flowResume);
function flowApprovalLabel(b) {
  const a = b.dataset.action, id = b.dataset.id;
  if (['approve-save-change', 'commit-ticket', 'cx-approve'].includes(a) && id) {
    const t = (state.ticketDetail && String(state.ticketDetail.id) === String(id)) ? state.ticketDetail : (state.tickets || []).find(x => String(x.id) === String(id));
    return t ? requestTitle(t).slice(0, 90) : `Request #${id}`;
  }
  if (a === 'approve-ticket-item' && id) return `Item #${id}`;
  if (a === 'approve-cost' && id) return `Cost #${id}`;
  if (a === 'approve-payment' && id) return `Payment #${id}`;
  if (a === 'approve-new-type' && id) return `Design #${id}`;
  return (b.textContent || 'Approval').trim();
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-action]');
  if (b && FLOW_APPROVALS.includes(b.dataset.action) && !b.dataset.flowGo && !b.dataset.recordReview) {
    e.preventDefault();
    e.stopImmediatePropagation();
    if (flowHold) { notify('Approve or undo the change that is already waiting.'); return; }
    const held = {dataset: {...b.dataset}, left: FLOW_UNDO_SECONDS, session: state.session};
    if (b.dataset.action === 'approve-save-change') {
      const review = changeSaveReview(b.dataset.id);
      if (!review) return;
      held.dataset.review = JSON.stringify(review);
    }
    if (b.dataset.action === 'cx-approve') {
      const id = Number(b.dataset.id);
      held.dataset.confirmed = JSON.stringify([...document.querySelectorAll(`input[name="cx-confirm"][data-ticket="${id}"]:checked`)].map(input => input.value));
    }
    held.label = flowApprovalLabel(b);
    flowStartHold(held);
    return;
  }
  const f = e.target.closest('[data-flow]');
  if (!f) return;
  if (f.dataset.flow === 'undo') { flowClearHold(); notify('Not approved. Nothing was changed.'); }
  if (f.dataset.flow === 'approve-now') flowApproveHeld();
  if (f.dataset.flow === 'inbox') { state.flow.inbox = f.dataset.seg; state.flow.riskFilter = 'all'; render(); }
  if (f.dataset.flow === 'risk-filter') { state.flow.riskFilter = f.dataset.risk; render(); }
  if (f.dataset.flow === 'batch-approve-clean') {
    const ids = String(f.dataset.ids || '').split(',').map(Number).filter(n => Number.isInteger(n) && n > 0);
    if (!ids.length) return;
    f.disabled = true;
    api('/api/tickets/batch-approve-and-save', {method: 'POST', body: JSON.stringify({ticket_ids: ids, note: 'Batch approved clean requests from Inbox'})})
      .then(async res => {
        const ok = Number(res.approved_count || 0);
        const skip = Number(res.skipped_count || 0);
        const msg = ok && skip
          ? `Approved ${ok} clean ${ok === 1 ? 'request' : 'requests'}. ${skip} left for individual review.`
          : ok
            ? `Approved ${ok} clean ${ok === 1 ? 'request' : 'requests'}.`
            : `No requests were batch-approved (${skip} need individual review).`;
        notify(msg, !ok && skip > 0);
        await refresh();
      })
      .catch(err => { notify(err.message || 'Batch approval failed.', true); f.disabled = false; });
  }
}, true);
window.addEventListener('beforeunload', e => { if (flowHold) { e.preventDefault(); e.returnValue = ''; } });
// Leaving the page: the approval stays written down and carries on when the page opens again.
window.addEventListener('pagehide', () => { if (flowHold) { clearInterval(flowHold.timer); flowHold = null; } });
window.addEventListener('pageshow', e => { if (e.persisted) { flowResumed = false; flowResume(); } });
document.addEventListener('visibilitychange', () => { if (document.hidden && flowHold) flowApproveHeld(); });

// long-press on Capture opens New --------------------------------------------------------------------------
(function longPress() {
  let timer = null, fired = false;
  document.addEventListener('pointerdown', e => {
    if (!e.target.closest('[data-shell-tab="capture"]')) return;
    fired = false;
    timer = setTimeout(() => { fired = true; if (typeof ovOpen === 'function') ovOpen('newform'); }, 500);
  });
  const stop = () => clearTimeout(timer);
  document.addEventListener('pointerup', stop);
  document.addEventListener('pointercancel', stop);
  document.addEventListener('click', e => {
    if (fired && e.target.closest('[data-shell-tab="capture"]')) { e.preventDefault(); e.stopImmediatePropagation(); fired = false; }
  }, true);
}());
