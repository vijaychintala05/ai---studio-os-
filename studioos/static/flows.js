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
  try { localStorage.setItem(FLOW_LAST + ':' + state.user.username, JSON.stringify({view: state.view, projectTab: state.view === 'project' ? state.pp.tab : null, ts: Date.now(), pid: state.view === 'project' ? state.pp.id : null, ticket: state.view === 'tickets' ? state.ticketDetail?.id || state.flow.restoringTicket : null})); } catch (e) { /* not kept */ }
}
function flowLoad() {
  try { return JSON.parse(localStorage.getItem(FLOW_LAST + ':' + state.user.username) || 'null'); } catch (e) { return null; }
}
const flowViews = saved => navEntriesFor(navRole(), navMenu()).map(entry => entry.view).concat(
  navCanOpen('projects') && state.projects.some(project => project.id === saved?.pid) ? ['project'] : []
);

// history -------------------------------------------------------------------------------------------
const _flowSwitch = switchView;
switchView = function (v) {
  const fromOverlay = !state.ov && Boolean(history.state?.ov);
  if (state.user && !state.flow.pop && (state.view !== v || fromOverlay || (v === 'project' && history.state?.pid !== state.pp.id))) {
    const entry = {v, projectTab: v === 'project' ? state.pp.tab : null, owner: state.user.username, pid: v === 'project' ? state.pp.id : null};
    try {
      if (fromOverlay) history.replaceState(entry, '');
      else history.pushState(entry, '');
    } catch (e) { /* history blocked */ }
  }
  _flowSwitch(v);
  flowSave();
};
window.addEventListener('popstate', e => {
  if (state.ov || state.flow.ovPop) { state.flow.ovPop = false; return; }       // that Back closed an overlay
  if (state.user && e.state?.owner === state.user.username && flowViews(e.state).includes(e.state.v)) {
    state.flow.pop = true;
    if (e.state.v === 'project') { ppSelect(e.state.pid); state.pp.tab = e.state.projectTab || 'overview'; }
    try { _flowSwitch(e.state.v); flowSave(); } finally { state.flow.pop = false; }
  }
});

// reopen at the last screen, once, after sign-in ---------------------------------------------------------
const _flowRender = render;
render = function () {
  if (state.user && !state.mustSetup2fa && !state.flow.started) {
    state.flow.started = true;
    ovLoadScope();
    const saved = flowLoad();
    const start = flowChooseStart(saved, Date.now(), flowViews(saved), homeViewFor(state.user.role));
    if (start === 'project' && saved && Number.isInteger(saved.pid)) { ppSelect(saved.pid); state.pp.tab = saved.projectTab || 'overview'; }
    if (start !== state.view) state.view = start;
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
    try { history.replaceState({v: state.view, owner: state.user.username, pid: start === 'project' ? saved.pid : null}, ''); } catch (e) { /* ignore */ }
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
function flowClearHold() {
  if (flowHold) { clearInterval(flowHold.timer); flowHold = null; }
  const bar = document.getElementById('undoBar');
  if (bar) bar.hidden = true;
}
function flowApproveHeld() {
  const held = flowHold;
  flowClearHold();
  if (held && held.session === state.session) flowFire(held);
}
function flowApprovalLabel(b) {
  const a = b.dataset.action, id = b.dataset.id;
  if (['approve-save-change', 'commit-ticket', 'cx-approve'].includes(a) && id) {
    const t = (state.ticketDetail && String(state.ticketDetail.id) === String(id)) ? state.ticketDetail : (state.tickets || []).find(x => String(x.id) === String(id));
    const sum = t && typeof changeRequestSummary === 'function' ? changeRequestSummary(t.summary).slice(0, 50) : '';
    return `Change request #${id}${sum ? ' · ' + sum : ''}`;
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
    const label = flowApprovalLabel(b);
    const bar = flowBar();
    bar.hidden = false;
    bar.innerHTML = `<span role="status">Approval pending: ${esc(label)}.</span><span aria-hidden="true" class="flow-countdown"></span><button type="button" class="btn btn-secondary btn-sm" data-flow="undo">Undo</button><button type="button" class="btn btn-primary btn-sm" data-flow="approve-now">Approve now</button>`;
    const countdown = bar.querySelector('[aria-hidden]');
    const paint = () => { countdown.textContent = `${held.left} s`; };
    paint();
    held.timer = setInterval(() => {
      held.left -= 1;
      if (held.left <= 0) flowApproveHeld();
      else paint();
    }, 1000);
    flowHold = held;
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
