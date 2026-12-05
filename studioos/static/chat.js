'use strict';
/* StudioOS v0.9.0 conversational chat (decision lines, build requests and record types added).
   Originally v0.8.0 conversational chat. Loaded after app.js; replaces the old
   assistant() and sendChat(). The chat is the landing page. Nothing here saves
   business data by itself: drafts become records only through "Approve and save"
   (a full ticket approval and atomic commit on the server). */

Object.assign(state, {view: 'assistant', thinking: false, thinkingText: '', editing: null, attachments: [], historyOpen: false, sessions: [], sessionsLoading: false, historyQuery: '', historyFilter: 'all', draggingFiles: false});

const CX_SAMPLES = [
  {label: 'Log an expense', icon: 'payment', fill: 'Paid ₹ ', roles: ['admin', 'manager', 'accounts']},
  {label: 'Add a task', icon: 'task', fill: 'Add task: ', roles: ['admin', 'manager', 'architect']},
  {label: 'Personal task', icon: 'task', fill: 'Personal task: ', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts']},
  {label: 'Site update', icon: 'visit', fill: 'Site update for ', roles: ['admin', 'manager', 'site_engineer']},
  {label: 'Show all projects', icon: 'projects', send: 'Show all projects', roles: ['viewer']},
  {label: "What's pending?", icon: 'overdue', send: 'Show pending tasks'},
  {label: 'Budget summary', icon: 'books', send: 'Show the budget summary', roles: ['admin', 'manager', 'accounts']},
];
function cxSamplesForRole() {
  const role = state.user?.role;
  return CX_SAMPLES.filter(s => !s.roles || s.roles.includes(role));
}
const REDUCED_MOTION = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// --- pure chat ux helpers (no page and no network: tested directly with node)
// Model and user text may only produce these fixed elements and text nodes.
// Navigation stays in the separate server-provided actions below the reply.
function cxFormatReply(text) {
  const content = document.createDocumentFragment();
  const lines = String(text ?? '').split(/\r?\n/);
  const make = (tag, parent, classes = '') => {
    const node = document.createElement(tag);
    if (classes) node.className = classes;
    parent.append(node);
    return node;
  };
  const inline = (parent, value) => {
    let offset = 0;
    for (const match of value.matchAll(/`([^`]+)`|\*\*([^*]+)\*\*/g)) {
      parent.append(value.slice(offset, match.index));
      make(match[1] ? 'code' : 'strong', parent, match[1] ? 'cx-code' : '').textContent = match[1] || match[2];
      offset = match.index + match[0].length;
    }
    parent.append(value.slice(offset));
  };
  const tableRow = /^\|.+\|$/;
  const separator = /^\|(?:\s*:?-{3,}:?\s*\|)+$/;
  const cells = row => row.slice(1, -1).split('|').map(cell => cell.trim());
  const addRow = (group, tag, values) => {
    const row = make('tr', group);
    for (const value of values) {
      const cell = make(tag, row);
      if (tag === 'th') cell.scope = 'col';
      inline(cell, value);
    }
  };

  let list = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    const bullet = /^[-•]\s+(.+)$/.exec(line);
    const ordered = /^(\d+)[.)]\s+(.+)$/.exec(line);
    if (bullet || ordered) {
      const tag = bullet ? 'ul' : 'ol';
      if (list?.localName !== tag) {
        list = make(tag, content);
        if (ordered) list.start = Number(ordered[1]);
      }
      inline(make('li', list), bullet ? bullet[1] : ordered[2]);
      continue;
    }
    list = null;
    if (tableRow.test(line) && separator.test(lines[i + 1]?.trim() || '')) {
      const head = cells(line);
      const rows = [];
      i++;
      while (tableRow.test(lines[i + 1]?.trim() || '')) rows.push(cells(lines[++i].trim()));
      // Defect 41: an empty result shows a plain sentence, not a table with headings and no rows.
      if (!rows.length) { make('p', content).textContent = 'Nothing to show for this.'; continue; }
      const wrap = make('div', content, 'cx-table-wrap');
      const table = make('table', wrap, 'cx-table');
      addRow(make('thead', table), 'th', head);
      const body = make('tbody', table);
      rows.forEach(r => addRow(body, 'td', r));
      continue;
    }
    const heading = /^#{1,3}\s+(.+)$/.exec(line);
    if (heading) inline(make('div', content, 'cx-h'), heading[1]);
    else if (line) inline(make('p', content), line);
  }
  return content;
}
function cxFilterSessions(sessions, query, filter) {
  const q = String(query || '').trim().toLowerCase();
  return (sessions || []).filter(s => {
    if (filter === 'open' && !['draft', 'in_review'].includes(s.ticket_status)) return false;
    if (filter === 'saved' && s.ticket_status !== 'committed') return false;
    if (q && !String(s.title || '').toLowerCase().includes(q)) return false;
    return true;
  });
}
function cxGroupSessions(sessions, nowMs) {
  const now = new Date(nowMs ?? Date.now());
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 86400000;
  const groups = {Today: [], Yesterday: [], Earlier: []};
  for (const s of sessions || []) {
    const raw = String(s.updated_at || '');
    const t = Date.parse(raw.includes('T') || raw.endsWith('Z') ? raw : raw.replace(' ', 'T') + 'Z');
    if (Number.isFinite(t) && t >= startToday) groups.Today.push(s);
    else if (Number.isFinite(t) && t >= startYesterday) groups.Yesterday.push(s);
    else groups.Earlier.push(s);
  }
  return Object.entries(groups).filter(([, list]) => list.length > 0).map(([label, items]) => ({label, items}));
}
// --- end pure chat ux helpers
function plain(s) { return String(s ?? '').replace(/\*\*/g, ''); }
function greeting() { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'; }
function firstName() { return (state.user?.display_name || state.user?.username || '').split(' ')[0]; }
function cleanStored(text) { return String(text || '').split('\nPROPOSED ACTION:')[0]; }
function cxOpenDraft() {
  const card = [...state.messages].reverse().find(m => m.card)?.card;
  return card && !['committed', 'reversed'].includes(card.status) && (card.items || []).some(it => it.status === 'pending') ? card : null;
}
function cxCanSend() { return !state.thinking && !state.voiceStatus && (Boolean(String(state.draftText || '').trim()) || state.attachments.length > 0); }

/* Pure rule for whether to show the morning brief card in chat (tested with node). */
function briefShouldShow(seenDate, today, hour, pref, role) {
  if (!today || role === 'viewer') return false;
  if (Number(hour) >= 12) return false;
  if (seenDate && String(seenDate) === String(today)) return false;
  if (pref && (pref.enabled === false || pref.snoozed === true)) return false;
  return true;
}

function cxBriefSeenKey(today) {
  return `studioos-brief-seen:${state.user?.username || 'user'}:${today}`;
}

function cxBriefSeenDate(today) {
  try { return localStorage.getItem(cxBriefSeenKey(today)) || ''; } catch (_) { return ''; }
}

function cxMarkBriefSeen(today) {
  if (!today) return;
  try { localStorage.setItem(cxBriefSeenKey(today), String(today)); } catch (_) {}
}

function cxBrief() {
  const b = state.myworkBrief;
  if (!b || !state.user) return '';
  const pref = (state.chatAlerts?.preferences || []).find(p => p.key === 'morning') || null;
  if (!briefShouldShow(cxBriefSeenDate(b.date), b.date, b.hour, pref, state.user.role)) return '';
  const lines = (b.lines || []).map(l => `<li>• ${esc(l.text)}</li>`).join('');
  return `<section class="cx-brief-card" aria-label="Morning brief">
    <div class="cx-brief-head">
      <div>
        <h2 class="mw-brief-title">${esc(b.greeting || '')}</h2>
        <p class="mw-brief-headline">${esc(b.headline || '')}</p>
      </div>
      <button type="button" class="icon-btn" data-action="cx-brief-close" data-date="${esc(b.date)}" aria-label="Dismiss morning brief" title="Dismiss morning brief">✕</button>
    </div>
    ${lines ? `<ul class="mw-brief-lines">${lines}</ul>` : ''}
    ${b.written_by === 'ai' ? '<div class="mw-brief-ai-note">Written by AI from your work list</div>' : ''}
    <div class="cx-brief-actions">
      <button type="button" class="btn btn-primary btn-sm" data-action="cx-brief-open-mywork" data-date="${esc(b.date)}">Open My work</button>
      <button type="button" class="btn btn-secondary btn-sm" data-action="cx-brief-close" data-date="${esc(b.date)}">Got it</button>
    </div>
  </section>`;
}

/* ------------------------------------------------------------------ view */
function assistant() {
  const msgs = state.messages;
  const lastCardIndex = {};
  msgs.forEach((m, i) => { if (m.card?.id) lastCardIndex[m.card.id] = i; });
  const morningCard = cxBrief();
  const body = msgs.length
    ? morningCard + msgs.map((m, i) => (m.afterSaving && !msgs[i - 1]?.afterSaving ? '<div class="cx-divider"><span>After saving</span></div>' : '') + cxMessage(m, i, lastCardIndex)).join('') + (state.thinking ? cxThinking() : '')
    : (morningCard ? morningCard + cxWelcome(true) : cxWelcome(false));
  const scopeBar = state.scope?.project_id
    ? `<div class="cx-scope-bar"${state.historyOpen ? ' inert' : ''}><span>Project context: <strong>${esc(state.scope.name)}</strong></span><button type="button" class="cx-link" data-action="cx-clear-scope">Clear</button></div>`
    : '';
  return `<div class="cx${state.draggingFiles ? ' cx-drop-active' : ''}" id="cx">
    <div class="cx-bar"${state.historyOpen ? ' inert' : ''}>
      <button class="cx-icon-btn" data-action="cx-menu" aria-label="Menu" title="Menu">☰</button>
      <button class="cx-icon-btn" data-action="cx-history" aria-label="Past conversations" title="Past conversations"><span>Chats</span></button>
      <div class="cx-bar-title">${esc(cxConversationTitle())}${state.settings?.environment === 'test' ? ' <span class="cx-test">TEST COPY</span>' : ''}</div>
      <button class="cx-icon-btn" data-action="new-conversation" aria-label="New conversation" title="New conversation" ${state.thinking || state.voiceStatus ? 'disabled' : ''}>✎ <span>New</span></button>
    </div>
    ${scopeBar}
    ${cxAlerts()}
    <div class="cx-scroll" id="chatMessages"${state.historyOpen ? ' inert' : ''}>${body}</div>
    <button type="button" class="cx-jump" id="cxJump" data-action="cx-jump-bottom" aria-label="Jump to latest" hidden>↓ Latest</button>
    <div class="cx-drop-overlay" aria-hidden="true"><span>Drop photos or PDFs to attach</span></div>
    ${cxComposer()}
    ${state.historyOpen ? cxHistory() : ''}
    ${state.cxSheet ? `<aside class="cx-sheet" role="dialog" aria-label="Change request details"><div class="cx-sheet-head"><button type="button" class="btn btn-secondary btn-sm" data-action="cx-sheet-close">Back to chat</button></div>${ticketDetail(state.cxSheet)}</aside>` : ''}
  </div>`;
}

function cxAlerts() {
  if (!state.chatAlerts) return '';
  const {alerts, preferences} = state.chatAlerts;
  const label = alerts.length > 1 ? `Morning brief and ${alerts.length - 1} more`
    : alerts.length === 1 ? alerts[0].title : 'Alert settings';
  const buttons = alert => `<button type="button" class="cx-link" data-action="cx-alert-preference" data-key="${esc(alert.key)}" data-choice="snooze">Snooze for a day</button>`;
  const cards = alerts.map(alert => `<section class="cx-alert">
    <h3>${esc(alert.title)}</h3><p>${esc(alert.text)}</p>
    <div class="row-actions">${['home', 'tasks', 'books'].includes(alert.view) ? `<button type="button" class="cx-link" data-view="${alert.view}">Open ${alert.view === 'home' ? 'Home' : alert.view === 'tasks' ? 'Tasks' : 'Books'}</button>` : ''}${buttons(alert)}</div>
  </section>`).join('');
  const settings = preferences.map(pref => {
    const on = pref.enabled && !pref.snoozed;
    return `<div class="cx-alert-pref"><span>${esc(pref.label)}${pref.snoozed ? ' · Snoozed' : ''}</span>
      <button type="button" class="btn btn-secondary btn-sm" data-action="cx-alert-preference"
        aria-label="${on ? 'Turn off' : 'Turn on'} ${esc(pref.label)}"
        data-key="${esc(pref.key)}" data-choice="${on ? 'off' : 'on'}">${on ? 'Turn off' : 'Turn on'}</button></div>`;
  }).join('');
  return `<aside class="cx-alerts"${state.historyOpen ? ' inert' : ''}>
    <button type="button" class="cx-link" data-action="cx-alerts" aria-expanded="${!!state.alertsOpen}">${esc(label)}</button>
    ${state.alertsOpen ? `<div class="cx-alert-list">${cards}${settings}</div>` : ''}
  </aside>`;
}

const CX_MARK = '<span class="cx-five" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>';

function cxWelcome(hideGreeting = false) {
  const isViewer = state.user?.role === 'viewer';
  return `<div class="cx-welcome">${hideGreeting ? '' : `<div class="cx-mark">${CX_MARK}</div><h2>${esc(greeting())}${firstName() ? ', ' + esc(firstName()) : ''}.</h2>`}
    <p>${isViewer ? 'Ask about the projects and tasks you can see. Your role has read-only access.' : "Tell me what happened, ask about a project, or attach a bill or photo. I'll draft it; nothing is saved until it's approved."}</p>
    ${cxReminders()}
    ${cxTodayHtml()}
    <div class="cx-chips cx-three">${cxSamplesForRole().slice(0, 3).map(s => `<button class="cx-chip" data-action="cx-sample" data-i="${CX_SAMPLES.indexOf(s)}">${typeof icon === 'function' ? icon(s.icon, 20) : ''}<span>${esc(s.label)}</span></button>`).join('')}</div></div>`;
}
function cxThinking() {
  const label = state.thinkingText || 'Thinking…';
  return `<div class="cx-msg ai thinking"><div class="cx-avatar">${CX_MARK}</div><div class="cx-body"><div class="cx-thinking-row" id="cxThinkingStatus" role="status" aria-label="${esc(label)}"><div class="cx-dots"><span></span><span></span><span></span></div><span class="cx-thinking-label">${esc(label)}</span></div><div class="cx-text" id="cxStreamText" aria-live="off" hidden></div></div></div>`;
}

// P13: what needs attention today, from the same reader the My work screen uses (it only returns what this person may see)
function cxTodayHtml() {
  if (state.user?.role === 'viewer') return '';
  if (state.cxTodayFor !== state.user?.id) { state.cxTodayFor = state.user?.id; state.cxToday = []; cxLoadToday(); }
  if (!state.cxToday?.length) return '';
  const review = isApprover() && state.cxToday.some(item => ['approval', 'money_approval'].includes(item.work_type))
    ? '<button type="button" class="btn btn-secondary btn-sm" data-action="rq-start">Review money requests one by one</button>' : '';
  return review + `<ul class="cx-today">${state.cxToday.map(item => `<li class="cx-kind-${cxKindOf(item.work_type === 'money_approval' ? 'cost' : item.work_type)}"><button type="button" data-view="mywork"><span>${esc(item.title)}</span><small>${esc([item.overdue ? 'Overdue' : '', item.project_name].filter(Boolean).join(', '))}</small></button></li>`).join('')}</ul>`;
}
async function cxLoadToday() {
  const session = state.session;
  try {
    const [approvals, today] = await Promise.all(['approvals', 'today'].map(section => api('/api/my-work?section=' + section)));
    if (session !== state.session) return;
    const seen = new Set();
    state.cxToday = [...(approvals.items || []), ...(today.items || [])].filter(item => !seen.has(item.id) && seen.add(item.id)).slice(0, 3);
    if (state.cxToday.length && !state.messages.length && !state.thinking) render();
  } catch (e) { state.cxToday = []; }
}

// J8: review money requests waiting for this person, one at a time. Each is read and approved on its own
// through the same route and rules as the Inbox; there is deliberately no way to approve them together.
function rqEligible(tickets) {
  return tickets.filter(t => {
    const pending = (t.items || []).filter(i => i.status === 'pending');
    // A money request carries an amount or money lines; setup changes (accounts, companies) stay in the Inbox.
    return t.can_approve === true && pending.length && pending.every(i => /^(finance_|sales_)/.test(i.item_type)
      && (typeof i.after?.amount_paise === 'number' || Boolean(i.after?.lines?.length)));
  });
}
function rqConfirmations(t) {
  const flags = (t.items || []).flatMap(i => i.flags || []).join(' ').toLowerCase();
  return [['duplicate', /possible_duplicate|near_match_existing/], ['amount', /unusually_high_amount/]]
    .filter(([, pattern]) => pattern.test(flags)).map(([name]) => name);
}
const rqPaise = t => (t.items || []).reduce((sum, i) => sum + (i.status === 'pending' ? i.after?.amount_paise || 0 : 0), 0);
function rqCard(t, at, total) {
  const ticks = rqConfirmations(t).map(c => `<label class="cx-confirm"><input type="checkbox" data-rq-tick="${c}"> ${c === 'duplicate' ? "I checked this isn't already entered" : 'I checked this amount is correct'}</label>`).join('');
  const pending = t.items.filter(i => i.status === 'pending');
  // The same warnings and attached files the Inbox shows, so nothing is approved unseen.
  const seen = pending.map(i => (i.flags || []).map(flagForRole)
    .map(f => `<p class="cx-flag">${esc(plainChangeCopy(f.replaceAll('_', ' ')))}</p>`).join('') + approvalFiles(i)).join('');
  return `<p class="muted">${at + 1} of ${total}, change request #${Number(t.id)}</p><dl class="sense-review-rows">${senseReviewRows(pending)}</dl>${seen}${ticks}` +
    `<div class="row-actions"><button type="button" class="btn btn-primary" data-rq="ok"${ticks ? ' disabled' : ''}>Approve and next</button><button type="button" class="btn btn-secondary" data-rq="skip">Skip for now</button><button type="button" class="btn btn-secondary" data-rq="stop">Stop</button></div>`;
}
let RQ = null;
function rqDraw(error = '') {
  const box = RQ?.dialog.querySelector('.rq-body');
  if (!box) return;
  const t = RQ.tickets[RQ.at];
  const done = `<p><strong>Approved ${RQ.saved}${RQ.paise && !RQ.unsummed ? ', ' + esc(inr(RQ.paise / 100)) : ''}. Left waiting: ${RQ.tickets.length - RQ.saved}.</strong></p><button type="button" class="btn btn-primary" data-rq="close">Close</button>`;
  box.innerHTML = (error ? `<p role="alert" class="cx-flag">${esc(error)}</p>` : '') + (t ? rqCard(t, RQ.at, RQ.tickets.length) : done);
}
async function rqStart() {
  const session = state.session;
  const list = await api('/api/tickets?waiting=true&limit=30');
  if (session !== state.session) return;
  const tickets = rqEligible(list);
  if (!tickets.length) { notify('No money request is waiting for your approval.'); return; }
  const dialog = document.createElement('dialog');
  dialog.className = 'modal rq-dialog';
  dialog.setAttribute('aria-label', 'Review one by one');
  dialog.innerHTML = '<div class="modal-head"><h3>Review one by one</h3></div><div class="rq-body" aria-live="polite"></div>';
  RQ = {dialog, tickets, at: 0, saved: 0, paise: 0};
  dialog.addEventListener('close', () => { dialog.remove(); RQ = null; state.cxTodayFor = null; refresh(); render(); });
  dialog.addEventListener('change', () => {
    const ok = dialog.querySelector('[data-rq="ok"]');
    if (ok) ok.disabled = [...dialog.querySelectorAll('[data-rq-tick]')].some(c => !c.checked);
  });
  dialog.addEventListener('click', async e => {
    const b = e.target.closest('[data-rq]');
    if (!b || !RQ) return;
    const what = b.dataset.rq;
    if (what === 'close') { dialog.close(); return; }
    if (what === 'skip') { RQ.at++; rqDraw(); return; }
    if (what === 'stop') { RQ.at = RQ.tickets.length; rqDraw(); return; }
    const t = RQ.tickets[RQ.at];
    b.disabled = true;
    try {
      await api(`/api/tickets/${Number(t.id)}/approve-and-save`, {method: 'POST', body: JSON.stringify({
        confirmed: rqConfirmations(t), review_fingerprints: Object.fromEntries(t.items.map(i => [i.id, i.review_fingerprint]))})});
      RQ.saved++; RQ.paise += rqPaise(t); RQ.at++;
      // No total at all is better than one that leaves out a request priced by its lines.
      RQ.unsummed ||= t.items.some(i => i.status === 'pending' && typeof i.after?.amount_paise !== 'number');
      rqDraw();
    } catch (err) { b.disabled = false; rqDraw(err.message); }
  });
  document.body.appendChild(dialog);
  dialog.showModal();
  rqDraw();
}
document.addEventListener('click', e => {
  if (e.target.closest('[data-action="rq-start"]')) rqStart().catch(err => notify(err.message, true));
});
// end J8

function cxReminders() {
  const w = state.waiting; if (!w || !isApprover()) return '';
  const due = w.reminders || []; const open = (w.requests || []).filter(r => r.state === 'waiting_for_approval');
  if (!open.length) return '';
  return `<button class="cx-reminder${due.length ? ' due' : ''}" data-view="newtypes">${due.length ? '⏰ ' : ''}${open.length} kind${open.length === 1 ? '' : 's'} of information ${open.length === 1 ? 'is' : 'are'} waiting for a place${due.length ? ` · ${due.length} for over a week` : ''} <span>Open</span></button>`;
}

function cxMessage(m, i, lastCardIndex) {
  if (m.role === 'system') return `<div class="cx-decision" role="note">${esc(m.reply)}</div>`;
  const stamp = m.createdAt ? `<span class="cx-time">${esc(time(m.createdAt))}</span>` : '';
  if (m.role === 'user') {
    const failed = m.failed
      ? `<div class="cx-failed" role="alert"><span>Not sent: ${esc(m.errorText || 'Connection error')}</span><button type="button" class="cx-link" data-action="cx-retry" data-i="${i}">Retry</button><button type="button" class="cx-link" data-action="cx-dismiss-failed" data-i="${i}">Remove</button></div>`
      : '';
    const stopped = m.stopped ? `<div class="cx-meta cx-meta-me" role="status">Reply stopped. <button type="button" class="cx-link" data-action="cx-retry" data-i="${i}">Retry</button></div>` : '';
    return `<div class="cx-msg me${m.failed ? ' failed' : ''}"><div class="cx-me-wrap"><div class="cx-bubble"><div data-chat-reply="${i}"></div>${(m.files || []).map(f => `<div class="cx-file">📎 ${esc(f)}</div>`).join('')}</div>${stamp ? `<div class="cx-meta cx-meta-me">${stamp}</div>` : ''}${failed}${stopped}</div></div>`;
  }
  const live = m.card && lastCardIndex[m.card.id] === i;
  const card = m.approvalReview ? cxCard(m.approvalReview.preview, [], m.approvalReview) : !m.card ? '' : live ? cxCard(m.card, m.ask) : `<div class="cx-stale">${esc(m.card.items?.[0]?.line || 'Draft')} <span class="muted">· updated below</span></div>`;
  const asks = live && m.ask?.length ? cxAsks(m.ask, m.card) : (!m.card && m.ask?.length ? cxAsks(m.ask, null) : '');
  const hold = m.build_request ? cxBuildRequest(m.build_request)
    : m.holding_item ? `<div class="cx-note">Kept unchanged in the waiting area. <button class="cx-link" data-action="open-new-type" data-id="${Number(m.holding_item.id)}">Open</button></div>` : '';
  const copyBtn = m.reply && String(m.reply).trim() ? `<button type="button" class="cx-copy-btn" data-action="cx-copy" data-i="${i}" aria-label="Copy reply">Copy</button>` : '';
  const feedback = m.id ? ['up', 'down'].map(rating =>
    `<button type="button" class="cx-copy-btn" data-action="cx-rate" data-i="${i}" data-rating="${rating}" aria-label="${rating === 'up' ? 'Helpful' : 'Not helpful'}" aria-pressed="${m.feedback?.rating === rating}">${rating === 'up' ? '👍' : '👎'}</button>`
  ).join('') : '';
  const previous = state.messages[i - 1];
  const lastExchange = !state.thinking && m.id && previous?.id && previous.role === 'user' && i === state.messages.length - 1;
  const drafted = state.messages.some(entry => entry.card);
  const revised = lastExchange && !state.messages.some(entry => entry.holding_item || entry.build_request);
  const revisions = revised ? `${drafted ? '' : `<button type="button" class="cx-copy-btn" data-action="cx-regenerate" data-i="${i}">Regenerate</button>`}<button type="button" class="cx-copy-btn" data-action="cx-edit-message" data-i="${i}">Edit my last message</button>` : '';
  const meta = (stamp || copyBtn || feedback || revisions) ? `<div class="cx-meta">${stamp}${copyBtn}${feedback}${revisions}</div>` : '';
  const reason = m.id && state.feedbackFor === m.id ? `<form class="cx-feedback-form" data-i="${i}">
    <label for="cx-feedback-reason">Tell us why (optional)</label>
    <input id="cx-feedback-reason" class="form-input" name="reason" maxlength="300" value="${esc(m.feedback?.reason || '')}">
    <div class="row-actions"><button type="submit" class="btn btn-secondary btn-sm">Send</button>
    <button type="button" class="cx-icon-btn" data-action="cx-feedback-close" aria-label="Close feedback" title="Close feedback">×</button></div>
  </form>` : '';
  const choice = m.fileChoice && !state.thinking && i === state.messages.length - 1
    ? `<div class="cx-chips" aria-label="Use this file"><button type="button" class="cx-chip" data-action="cx-file-use" data-i="${i}" data-use="expense">Make an expense</button><button type="button" class="cx-chip" data-action="cx-file-use" data-i="${i}" data-use="site">Add to site report</button></div>` : '';
  const suggestions = !state.thinking && i === state.messages.length - 1 && m.suggestions?.length
    ? `<div class="cx-chips cx-follow-ups" aria-label="Suggested questions">${m.suggestions.map((question, index) =>
      `<button type="button" class="cx-chip" data-action="cx-follow-up" data-i="${i}" data-j="${index}">${esc(question)}</button>`
    ).join('')}</div>` : '';
  return `<div class="cx-msg ai${m.error ? ' error' : ''}${m.fresh ? ' cx-msg-new' : ''}"${i === state.messages.length - 1 ? ' aria-live="polite"' : ''}><div class="cx-avatar">${CX_MARK}</div><div class="cx-body">
    <div class="cx-text" data-i="${i}" data-chat-reply="${i}"></div>
    <div class="cx-after" data-i="${i}">${choice}${asks}${card}${hold}${cxFigures(m.figures)}${cxLinks(m.links)}${(m.drafts || []).map(d => `<button class="btn btn-secondary btn-sm" data-action="cx-open-drafts" data-id="${esc(d.session_id)}">Review ${Number(d.drafted)} drafted ${esc(d.title)}</button>`).join(' ')}</div>${meta}${reason}${suggestions}</div></div>`;
}

function cxRenderCard(card) {
  const tags = {Card: 'section', Column: 'div', Row: 'div', List: 'div', Table: 'div',
    Text: 'span', Badge: 'span', Link: 'button', Button: 'button'};
  const screens = new Set(['tasks', 'projects', 'documents', 'account', 'universal', 'tickets', 'books', 'site', 'sales']);
  const build = component => {
    const type = component.type;
    const text = card.dataModel[component.text?.slice(1)] ?? '';
    if (type === 'Chart') return cxRecordChart(component.series, card.dataModel, text);
    if (type === 'Progress') {
      const meter = document.createElement('progress');
      meter.max = 100;
      meter.value = component.value;
      meter.setAttribute('aria-label', text);
      return meter;
    }
    if (!Object.hasOwn(tags, type)) return document.createDocumentFragment();
    const node = document.createElement(tags[type]);
    node.className = 'cx-record-' + type.toLowerCase();
    if (Array.isArray(component.children)) {
      for (const child of component.children) node.append(build(child));
    } else {
      node.textContent = text;
    }
    if (type === 'Link' && screens.has(component.view)) {
      node.type = 'button';
      node.classList.add('btn', 'btn-secondary', 'btn-sm');
      node.addEventListener('click', () => {
        const view = component.view;
        const id = component.recordId;
        if (Number.isSafeInteger(id) && id > 0) {
          if (view === 'projects') { openProject(id, 'tasks'); return; }
          if (view === 'tasks' || view === 'documents') {
            state.ovRecord = {view, type: view === 'tasks' ? 'task' : 'document', id};
            if (view === 'tasks') state.ovFilter = {status: 'all', mine: false, sort: state.ovFilter.sort};
          }
        }
        switchView(view);
      });
    } else if (type === 'Button') {
      return cxTaskCardAction(node, component, text, card.dataModel[component.field?.slice(1)]);
    } else if (type === 'Link') {
      node.type = 'button';
      node.disabled = true;
    }
    return node;
  };
  return build(card.component);
}

function cxRecordChart(series, data, title) {
  const chart = document.createElement('ul');
  chart.className = 'cx-record-chart';
  chart.setAttribute('aria-label', title);
  const max = Math.max(1, ...series.map(point => point.count));
  for (const point of series) {
    const li = document.createElement('li');
    const label = document.createElement('span');
    label.textContent = data[point.label.slice(1)];
    const count = document.createElement('span');
    count.textContent = String(point.count);
    const bar = document.createElement('meter');
    bar.max = max;
    bar.value = point.count;
    bar.setAttribute('aria-hidden', 'true');
    li.append(label, count, bar);
    chart.append(li);
  }
  return chart;
}

function cxTaskCardAction(button, component, label, fieldLabel) {
  const form = document.createElement('form');
  form.className = 'cx-record-action';
  const status = document.createElement('span');
  status.setAttribute('role', 'status');
  let input;
  if (component.action !== 'complete') {
    const field = document.createElement('label');
    field.textContent = fieldLabel;
    input = document.createElement(component.action === 'comment' ? 'textarea' : 'input');
    if (component.action !== 'comment') input.type = component.action === 'due_date' ? 'date' : 'text';
    input.className = 'form-input';
    input.required = true;
    input.maxLength = component.action === 'comment' ? 1000 : 150;
    field.append(input);
    form.append(field);
  }
  button.type = 'submit';
  button.classList.add('btn', 'btn-secondary', 'btn-sm');
  button.textContent = label;
  form.append(button, status);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    status.textContent = '';
    const session = state.session;
    try {
      const response = await api('/api/chat/card-action', {method: 'POST', body: JSON.stringify({
        token: component.token, card_id: component.cardId, action: component.action, value: input?.value || '',
      })});
      if (session !== state.session) return;
      component.used = true;
      pushReply(response);
      render();
    } catch (error) {
      status.textContent = error.message;
      button.disabled = false;
    }
  });
  button.disabled = component.used === true;
  if (!input) return form;
  input.disabled = button.disabled;
  const details = document.createElement('details');
  const summary = document.createElement('summary');
  summary.textContent = label;
  details.append(summary, form);
  return details;
}

function cxFigures(figures) {
  return (figures || []).filter(card => card.rows?.length).map(card => {
    const from = card.source || {};
    const source = ['projects', 'books'].includes(from.view)
      ? `<button type="button" class="cx-link" data-view="${from.view}">${esc(from.label)}</button>`
      : '';
    return `<section class="cx-figures" aria-label="Verified figures">
      <strong>${esc(card.title)}</strong>
      <dl>${card.rows.map(row => `<div><dt>${esc(row.label)}</dt><dd>${esc(row.value)}</dd></div>`).join('')}</dl>
      ${card.note ? `<p class="cx-fine">${esc(card.note)}</p>` : ''}${source}
    </section>`;
  }).join('');
}

/* Buttons that chat offers: a PDF, a message link the person presses themselves, or a settings screen. The address is checked
   again here, so only StudioOS PDFs, WhatsApp and email links can ever be opened from a chat answer. */
function cxLinks(links) {
  const ok = (links || []).map(l => {
    const label = esc(l.label || 'Open');
    if (l.kind === 'source' && ['document', 'task', 'site_report', 'conversation'].includes(l.record_kind)
        && Number.isSafeInteger(l.id) && l.id > 0 && Number.isSafeInteger(l.project_id) && l.project_id > 0) {
      return `<button type="button" class="btn btn-secondary btn-sm" data-action="cx-source" data-kind="${l.record_kind}" data-id="${l.id}" data-project="${l.project_id}">Source: ${label}</button>`;
    }
    if (l.kind === 'say' && typeof l.text === 'string') return `<button type="button" class="btn btn-secondary btn-sm" data-action="cx-say" data-text="${esc(l.text)}"${l.send === true ? ' data-send="1"' : ''}>${label}</button>`;
    if (l.kind === 'screen' && /^[a-z]+$/.test(l.view || '')) return `<button type="button" class="btn btn-secondary btn-sm" data-view="${esc(l.view)}">${label}</button>`;
    if (l.kind === 'copy' && ['bill', 'invoice'].includes(l.what) && Number.isInteger(l.id)) return `<button type="button" class="btn btn-secondary btn-sm" data-dp-chat-copy="${esc(l.what)}" data-dp-id="${Number(l.id)}">${label}</button>`;
    if (l.kind === 'pdf' && /^\/api\/[A-Za-z0-9\/._?=&-]+$/.test(l.href || '')) return `<a class="btn btn-secondary btn-sm" href="${esc(l.href)}" target="_blank" rel="noopener">${label}</a>`;
    if (l.kind === 'external' && /^(https:\/\/wa\.me\/|mailto:)/.test(l.href || '')) return `<a class="btn btn-secondary btn-sm" href="${esc(l.href)}" target="_blank" rel="noopener">${label}</a>`;
    return '';
  }).filter(Boolean);
  return ok.length ? `<div class="cx-links row-actions">${ok.join(' ')}</div>` : '';
}

function cxAsks(allAsks, card) {
  const editable = card && !['committed', 'reversed'].includes(card.status);
  const asks = cxVisibleAsks(allAsks, card);
  if (!asks.length) return '';
  return `<div class="cx-asks">${asks.map(a => `<div class="cx-ask"><div class="cx-ask-q">${esc(a.text)}</div>${
    a.choices?.length ? `<div class="cx-ask-choices">${a.choices.map((c, j) => `<button class="cx-choice" ${editable || !a.field ? '' : 'disabled'} data-action="cx-answer" data-ask="${esc(a.id)}" data-j="${j}">${esc(c.label)}</button>`).join('')}</div>`
    : /^Set up the company/i.test(a.text)   // Section B, defect 64: a set-up question gets a button, not a reply prompt
      ? `<button class="btn btn-secondary btn-sm" type="button" data-action="cx-setup-company">Set up company</button>`
      : `<button class="cx-link" data-action="cx-reply-hint">Type your answer below</button>`}</div>`).join('')}</div>`;
}

function cxBuildRequest(r) {
  const states = {waiting_for_approval: ['Waiting for a place', 'draft'], built: ['Built ✓', 'ok'], retired: ['Undone', ''], rejected: ['Not built', ''], kept: ['Kept as a note', '']};
  const [label, cls] = states[r.state] || [r.state, ''];
  const sample = (r.samples || [])[0];
  const preview = (r.fields || []).map(f => `<div class="cx-bfield"><span class="cx-f-label">${esc(f.label)}${f.required && f.required !== 'optional' ? ' <em>' + esc({draft: 'needed to save', approve: 'needed', close: 'needed to close'}[f.required] || '') + '</em>' : ''}</span><span class="cx-f-value">${esc(sample?.values?.[f.name] ?? '—')}</span></div>`).join('');
  const qs = r.unanswered_questions || [];
  const answering = state.answeringBuild === r.request_id;
  const form = answering ? `<form class="cx-bq" data-id="${Number(r.request_id)}">${qs.map((q, j) => `<label for="bq-${j}">${esc(q.text)}</label><textarea class="form-input" id="bq-${j}" name="${esc(q.id)}" rows="2" maxlength="600"></textarea>`).join('')}<div class="cx-edit-actions"><button class="btn btn-primary btn-sm" type="submit">Save answers</button><button class="btn btn-secondary btn-sm" type="button" data-action="cx-build-cancel">Cancel</button></div></form>` : '';
  let actions = '';
  if (r.state === 'waiting_for_approval') {
    actions = `<div class="cx-actions">${isAdmin() ? `<button class="btn btn-primary" data-action="cx-build-approve" data-id="${Number(r.request_id)}">Approve build</button>` : ''}${qs.length && !answering ? `<button class="btn btn-secondary" data-action="cx-build-answer" data-id="${Number(r.request_id)}">Answer questions (${qs.length})</button>` : ''}<button class="btn btn-secondary" data-action="cx-build-keep">Keep waiting</button>${isAdmin() ? `<button class="btn btn-danger btn-sm" data-action="cx-build-reject" data-id="${Number(r.request_id)}">Reject</button>` : ''}</div>
      ${isAdmin() ? '' : '<div class="cx-fine">The Admin approves new kinds of records.</div>'}`;
  } else if (r.state === 'built') {
    actions = `<div class="cx-fine">${r.added} added · ${r.drafted} drafted for approval · ${r.waiting} still waiting</div>`;
  }
  return `<section class="cx-card cx-build" aria-label="New kind of record"><div class="cx-card-head"><span class="cx-state ${cls}">${esc(label)}</span><span class="muted">Request #${Number(r.request_id)}</span></div>
    <div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(String(r.title || '').replace(/^./, c => c.toUpperCase()))}</span></div>
    ${r.purpose ? `<p class="cx-bp"><strong>Why:</strong> ${esc(r.purpose)}</p>` : ''}
    <p class="cx-bp"><strong>Waiting:</strong> ${esc(r.why_needed)}${r.oldest_days ? ` Oldest ${r.oldest_days} day${r.oldest_days === 1 ? '' : 's'}.` : ''}</p>
    <div class="cx-bsub">How one record would look${sample ? ' (filled from a waiting entry)' : ''}</div><div class="cx-fields">${preview}</div>
    <p class="cx-bp muted">${esc(r.impact)}</p></div>${form}${actions}</section>`;
}

// --- pure card helpers (no page and no network: the tests run this block directly with node)
// Turn what a person typed into the value the server stores (rupees become paise, numbers become numbers). Shared by the one-field
// editor and the missing-details form, so both follow the same rules.
function cxCoerce(item, field, raw) {
  const text = raw == null ? '' : String(raw);
  const rupees = () => Number(text.replace(/[₹,\s]/g, ''));
  const shown = (item.fields || []).find(x => x.key === field) || {};
  let value = raw;
  if (field.endsWith('_paise')) {
    const n = rupees();
    if (!Number.isFinite(n) || n < 0) return {error: 'Enter an amount in rupees, like 12500'};
    value = Math.round(n * 100);
  } else if (field === 'progress' || field === 'cost_id') {
    if (!/^\d+$/.test(text.trim())) return {error: 'Enter a whole number'};
    value = Number(raw);
  } else if (field === 'gst_included') value = text === '' ? null : text === 'true';
  else if (field === 'markup_bps') {                              // typed as a percentage
    const n = Number(text.replace('%', '').trim());
    if (!Number.isFinite(n) || n < 0 || n > 100) return {error: 'Enter the mark-up as a percentage from 0 to 100'};
    value = Math.round(n * 100);
  } else if (field.endsWith('_id') && /^\d+$/.test(text.trim()) && (item.fields || []).some(x => x.key === field && x.choices)) value = Number(text);
  else if (shown.type === 'boolean' && !item.graph) value = text === 'yes' ? true : text === 'no' ? false : null;
  if (shown.type === 'record_id') {
    const found = (shown.choices || []).find(choice => String(choice.value) === text);
    if (!found) return {error: 'Choose a record from the list'};
    value = found.value;
  }
  if (shown.type === 'money' && !item.graph && text.trim() !== '') {
    const n = rupees();
    if (!Number.isFinite(n) || n <= 0) return {error: 'Enter an amount in rupees, like 12500'};
    value = Math.round(n * 100);
  }
  if ((field === 'parent_id' || field.startsWith('accounts.')) && /^\d+$/.test(text)) value = Number(raw);
  if (field === 'slots.gst_rate' && text.trim() !== '') value = Number(text.replace('%', ''));
  return {value};
}

// The draft's values with one field changed ("group.name" changes a value inside a group).
function cxAfterWith(after, field, value) {
  const dot = field.indexOf('.');
  if (dot < 0) return {...after, [field]: value};
  const group = field.slice(0, dot), sub = field.slice(dot + 1);
  return {...after, [group]: {...(after[group] || {}), [sub]: value}};
}

// Details a person can fill in together: missing values on any pending draft (everyday entries, built record types, books entries).
// A detail that is already asked as a tap-to-choose question stays a question (one tap is quicker than a form). On a built-type
// record the project is only ever chosen by tap, so it is never part of the form.
const CX_FORM_MAX = 6;
function cxMissingFields(card, asks) {
  if (!card || ['committed', 'reversed'].includes(card.status)) return [];
  const tapped = new Set((asks || []).filter(a => a.choices && a.choices.length && a.item_id && a.field).map(a => a.item_id + ':' + a.field));
  const out = [];
  for (const item of card.items || []) {
    if (item.status !== 'pending') continue;
    for (const f of item.fields || []) {
      if (item.graph && f.key === 'project_id') continue;
      if (f.marker === 'missing' && !f.locked && !tapped.has(item.id + ':' + f.key)) out.push({item, field: f});
    }
  }
  return out.slice(0, CX_FORM_MAX);
}

// Free-typing questions that the form already covers are not asked twice.
function cxVisibleAsks(asks, card) {
  const covered = new Set(cxMissingFields(card, asks).map(r => r.item.id + ':' + r.field.key));
  return (asks || []).filter(a => !(a.free_text && a.item_id && a.field && covered.has(a.item_id + ':' + a.field)));
}
// A "MISSING: field" flag repeats a detail the card already shows as missing: leave it out.
function cxRedundantMissing(flag, item) {
  if (/^MISSING required:/i.test(String(flag))) return true;      // the form below the card already lists what is still needed
  const m = /^MISSING:\s*(.+)$/i.exec(String(flag));
  if (!m) return false;
  return m[1].split(/[,\s]+/).filter(Boolean).every(key => (item.fields || []).some(f => f.key === key && f.marker === 'missing'));
}
// --- end pure card helpers

// one sentence that would fill this kind of form, shown under it
const CX_EDIT_EXAMPLES = {
  create_project: 'start date 5 December, manager <name>', create_task: 'start date 3 December, due date 8 December, assigned to me, priority High, #flooring',
  record_cost: 'date today, expense account Materials, paid through UPI', record_payment: 'payment date today, paid through cash',
  finance_expense: 'paid through cash, vendor <vendor name>, invoice number INV-12',
  finance_po: 'vendor <vendor name>, amount 25000, po number PO-12',
  finance_payment: 'paid through cash, reference UTR123', finance_direct_bill_payment: 'paid through cash, reference UTR123',
};
function cxMissingForm(card, asks) {
  const rows = cxMissingFields(card, asks);
  if (!rows.length) return '';
  const several = new Set(rows.map(r => r.item.id)).size > 1;
  const one = ({item, field}) => {
    const id = `cxm-${Number(item.id)}-${esc(field.key)}`;
    const input = cxFieldInput(item, field, id).replace(/ name="value"/, ` name="${esc('m__' + Number(item.id) + '__' + field.key)}"`);
    const where = several ? `${esc(item.title || 'Draft')}: ` : '';          // name the draft only when the form spans several
    return `<div class="cx-missing-field${field.required ? ' req' : ''}"><label for="${id}">${where}${esc(field.label)}${field.required ? '<span class="req-star" aria-hidden="true">*</span>' : ''}</label>${input}</div>`;
  };
  const need = rows.filter(r => r.field.required), more = rows.filter(r => !r.field.required);
  // Section B, defect 21: 'all in' only when no required field is missing on the whole card, not only in this small form.
  const gaps = (card.items || []).flatMap(i => (i.flags || []).filter(f => /^MISSING required/.test(f)));
  const gapNames = gaps.map(g => g.replace(/^MISSING required:\s*/, '').replace(/\s*\(fill these in[^)]*\)\s*$/, '')).join(', ');
  const head = need.length ? `<strong>${need.length === 1 ? '1 required detail to fill in' : need.length + ' required details to fill in'}</strong>` +
    `<span class="muted">Fill them in here, or just tell me in the chat, for example “${CX_EDIT_EXAMPLES[rows[0].item.item_type] || 'start date 5 December'}”.</span>`
    : gaps.length ? `<strong>Still missing: ${esc(gapNames)}</strong><span class="muted">Fill them in here, or tell me in the chat.</span>`
    : '<strong>All the required details are in</strong><span class="muted">You can add more below, or tell me in the chat.</span>';
  return `<form class="cx-missing" data-ticket="${Number(card.id)}"><div class="cx-missing-head">${head}</div>${need.map(one).join('')}` +
    (more.length ? `<details class="cx-more"${need.length ? '' : ' open'}><summary>More details (optional)</summary>${more.map(one).join('')}</details>` : '') +
    `<div class="cx-edit-actions"><button class="btn btn-secondary btn-sm" type="submit">Save details</button></div></form>`;   // Section B, defect 87: one main button per card
}

const MARK_LABEL = {sourced: 'from your words', answered: 'you answered', edited: 'edited', guessed: 'AI guess, please check', missing: 'missing', invalid: 'check this'};
const MARK_SYMBOL = {sourced: '✓', answered: '✓', edited: '✓', guessed: '?', missing: '!', invalid: '!'};
// P3: the kind of record picks the colour on the card edge; the kind is also written in the card title
function cxKindOf(type) {
  const t = String(type || '');
  if (/cost|payment|expense|bill|finance|sales|petty/.test(t)) return 'money';
  if (/site|snag/.test(t)) return 'site';
  if (/task/.test(t)) return 'task';
  if (/project/.test(t)) return 'design';
  return 'material';
}
// P1: the amount, or the name of the thing, in large type
function cxLead(item) {
  const fields = item.fields || [];
  const field = ['amount_paise', 'title', 'name'].map(key => fields.find(f => f.key === key && f.marker !== 'missing')).find(Boolean);
  return field ? `<p class="cx-lead${field.key === 'amount_paise' ? ' money' : ''}">${esc(field.display)}</p>` : '';
}

function cxCard(card, asks, review = null) {
  const reviewStatus = card.review_status || card.status;
  const saved = reviewStatus === 'committed', reversed = reviewStatus === 'reversed', rejected = reviewStatus === 'rejected';
  const head = saved ? '<span class="cx-state ok">Saved ✓</span>' : reversed ? '<span class="cx-state">Undone</span>' : rejected ? (card.items.every(i => i.note === 'Discarded from the chat') ? '<span class="cx-state">Discarded</span>' : '<span class="cx-state">Rejected</span>') : '<span class="cx-state draft">Draft · not saved</span>';
  const inMissingForm = new Set(cxMissingFields(card, asks).map(r => r.item.id + ':' + r.field.key));
  const items = card.items.map(item => {
    if (item.status === 'rejected') {
      return `<div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(item.title || 'Proposed change')}</span><span class="${item.note === 'Discarded from the chat' ? 'tag' : 'tag critical'}">${item.note === 'Discarded from the chat' ? 'Discarded' : 'Rejected'}</span></div>${item.note && item.note !== 'Discarded from the chat' ? `<p>Rejected: ${esc(item.note)}</p>` : ''}</div>`;
    }
    const decided = item.status !== 'pending';
    // an optional detail that is still blank is not a problem: it waits in "More details (optional)" below;
    // a missing detail already shown in the missing-details form below is not repeated in the top grid
    const fields = (item.fields || []).filter(f => !((f.marker === 'missing' && f.required === false) || (f.marker === 'missing' && inMissingForm.has(item.id + ':' + f.key)))).map(f => {
      const editing = state.editing && state.editing.item === item.id && state.editing.field === f.key;
      if (editing) return cxEditForm(item, f);
      const mark = f.marker || 'guessed';
      return `<button class="cx-field m-${esc(mark)}" ${saved || reversed || decided || f.locked || review ? 'disabled' : ''} data-action="cx-edit" data-item="${Number(item.id)}" data-field="${esc(f.key)}" aria-label="${esc('Change ' + String(f.label).toLowerCase() + ', now ' + f.display)}" title="${esc(f.source ? 'Source: ' + f.source : MARK_LABEL[mark] || '')}">
        <span class="cx-f-label">${esc(f.label)}${f.required && mark === 'missing' ? '<span class="req-star" aria-hidden="true">*</span>' : ''}</span><span class="cx-f-value">${esc(f.display)}</span><span class="cx-f-mark" aria-label="${esc(MARK_LABEL[mark] || mark)}">${MARK_SYMBOL[mark] || '?'}</span></button>`;
    }).join('');
    const flags = (item.flags || []).filter(fl => !/offline interpreter|requires reapproval/i.test(fl) && !/date[_ ]interpretation[_ ]shown/i.test(fl) && !cxRedundantMissing(fl, item)).map(fl => `<div class="cx-flag">${esc(humanFlag(fl))}</div>`).join('');
    const confirm = !saved && !reversed && item.status === 'pending' ? (item.needs_confirmation || []).map(c => `<label class="cx-confirm"><input type="checkbox" name="cx-confirm" value="${esc(c)}" data-ticket="${Number(card.id)}"> ${c === 'duplicate' ? "I checked this isn't already entered" : 'I checked this amount is correct'}</label>`).join('') : '';
    const status = item.status === 'approved' && !saved ? '<span class="tag good">Approved</span>' : '';
    if (saved || reversed) return `<div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(item.title || 'Draft')}</span>${status}</div>${cxLead(item)}<div class="cx-done-line">${esc(String(item.line || '').split(' · ').slice(1).join(' · '))}</div></div>`;
    const pendingCount = card.items.filter(x => x.status === 'pending').length;
    const notNow = !review && item.can_reject === true && item.status === 'pending' && pendingCount > 1 ? `<button class="cx-link cx-notnow" data-action="cx-reject-item" data-id="${Number(item.id)}">Reject</button>` : '';
    return `<div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(item.title || 'Draft')}</span>${status}${notNow}</div>${cxLead(item)}${fields ? `<div class="cx-fields">${fields}</div>` : ''}${cxStructured(item)}${item.attachments?.length ? approvalFiles(item) : ''}${flags}${confirm}</div>`;
  }).join('');
  let actions;
  if (saved) actions = `<div class="cx-actions">${isAdmin() ? (card.undo_ticket_id ? `<span class="cx-state draft">Undo requested, waiting for approval · <a href="#" data-action="open-ticket" data-id="${Number(card.undo_ticket_id)}">Change request #${Number(card.undo_ticket_id)}</a></span>` : `<button class="btn btn-secondary btn-sm" data-action="cx-undo" data-id="${Number(card.id)}">Undo</button>`) : ''}<button class="btn btn-secondary btn-sm" data-action="cx-details" data-id="${Number(card.id)}">Details</button></div>`;
  else if (rejected) actions = `<div class="cx-actions">${state.restorable === Number(card.id) ? `<button class="btn btn-primary btn-sm" data-action="cx-restore-draft" data-id="${Number(card.id)}">Restore draft</button>` : ''}<button class="btn btn-secondary btn-sm" data-action="cx-details" data-id="${Number(card.id)}">Details</button></div>`;
  else if (reversed) actions = '';
  else if (card.can_approve === true) {
    const hasPending = card.items.some(x => x.status === 'pending');
    const taskItem = card.items.find(x => x.item_type === 'create_task' && x.status === 'pending');
    const projItem = card.items.find(x => x.item_type === 'create_project' && x.status === 'pending');
    const fullTaskBtn = taskItem ? `<button type="button" class="btn btn-secondary" data-action="cx-open-task-panel" data-prefill="${esc(JSON.stringify(taskItem.after || {}))}">Open full task form</button>` : '';
    const fullProjBtn = projItem ? `<button type="button" class="btn btn-secondary" data-action="cx-open-project-panel" data-prefill="${esc(JSON.stringify(projItem.after || {}))}">Open full project form</button>` : '';
    actions = `<div class="cx-actions"><button class="btn btn-primary" data-action="cx-approve" data-id="${Number(card.id)}" data-review="${esc(JSON.stringify(Object.fromEntries(card.items.map(item => [item.id, item.review_fingerprint]))))}" ${review ? `data-card-token="${esc(review.token)}" data-card-id="${Number(review.card_id)}"` : ''}>${card.items.every(item => item.item_type === 'reverse_saved_ticket') ? 'Approve undo' : 'Approve and save'}</button>${fullTaskBtn}${fullProjBtn}${hasPending && !review ? `<button class="btn btn-secondary" data-action="cx-discard-draft" data-id="${Number(card.id)}">Discard draft</button>` : ''}<button class="btn btn-secondary" data-action="cx-details" data-id="${Number(card.id)}">Details</button></div><div class="cx-fine">Saving records your approval.</div>`;
  } else actions = `<div class="cx-waiting">${esc(card.reason || 'Waiting for approval.')}</div><div class="cx-actions"><button class="btn btn-secondary btn-sm" data-action="cx-details" data-id="${Number(card.id)}">Details</button></div>`;
  const tone = saved ? ' saved' : (rejected || reversed ? ' closed' : ' is-draft');
  return `<section class="cx-card${tone} cx-kind-${cxKindOf(card.items?.[0]?.item_type)}" aria-label="Draft to review"><div class="cx-card-head">${head}<span class="muted">Change request #${Number(card.id)}</span></div>${saved && card.saved_at ? `<div class="cx-saved-line">Approved by ${card.saved_by_you ? 'you' : esc(card.saved_by || 'a teammate')}, ${esc(time(card.saved_at))}</div>` : ''}${items}${review ? '' : cxMissingForm(card, asks)}${actions}</section>`;
}
// v0.10.0: what a structured draft adds to the card: the double-entry lines, the steps
// of a procedure, why each account was chosen, and anything still stopping it being saved.
function cxStructured(item) {
  let out = '';
  if (item.journal?.length) out += `<table class="cx-journal"><caption>How it will be entered in the books</caption><tbody>${item.journal.map(j => `<tr><td class="cx-j-side">${esc(j.side)}</td><td>${esc(j.account)}${j.new ? ' <span class="tag">new</span>' : ''}</td><td class="cx-j-amt">${esc(j.amount)}</td></tr>`).join('')}</tbody></table>`;
  if (item.steps?.length) out += `<ol class="cx-steps">${item.steps.map(t => `<li>${esc(t)}</li>`).join('')}</ol>`;
  if (item.notes?.length) out += `<ul class="cx-notes">${item.notes.map(t => `<li>${esc(t)}</li>`).join('')}</ul>`;
  if (item.explain?.length) out += `<div class="cx-why">${item.explain.map(t => `<div>${esc(t)}</div>`).join('')}</div>`;
  if (item.problems?.length && item.status === 'pending') out += item.problems.map(t => `<div class="cx-flag">${esc(t)}</div>`).join('');
  return out;
}
function humanFlag(f) {
  const s = String(f);
  if (/possible_duplicate|near_match/i.test(s)) return 'Looks like something already entered: ' + s.replace(/^[^:]*:\s*/, '');
  if (/unusually_high_amount/i.test(s)) return 'This amount is unusually high for this kind of entry.';
  if (/invalid_phone/i.test(s)) return 'The phone number does not look like a 10-digit mobile number.';
  if (/^MISSING:/i.test(s)) return 'Missing: ' + s.replace(/^MISSING:\s*/i, '').replace(/_paise\b/g, '').replace(/_/g, ' ');
  if (/date[_ ]interpretation[_ ]shown/i.test(s)) return 'Please check the interpreted date above.';
  if (/low[_ ]confidence/i.test(s)) return 'The AI was not sure about this one. Please check the values.';
  return s.replace(/_/g, ' ');
}
function cxFieldInput(item, f, id) {
  // Section B, defects 63 and 64: without a company these fields have nothing to choose from; say so once, with a button.
  if (!f.choices?.length && ['vendor', 'paid_through_id', 'expense_account_id'].includes(f.key) && item.after && item.after.entity_id == null) {
    return '<div class="cx-hint muted">Set up your company to choose these. <button type="button" class="btn btn-secondary btn-sm" data-action="cx-setup-company">Set up company</button></div>';
  }
  let input;
  if (f.choices?.length) input = `<select class="form-input" id="${id}" name="value">${f.raw == null ? '<option value="">Choose…</option>' : ''}${f.choices.map(c => `<option value="${esc(c.value)}" ${String(f.raw) === String(c.value) ? 'selected' : ''}>${esc(c.label)}</option>`).join('')}</select>`;
  else if (f.type === 'money' && item.graph) input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" value="${f.raw?.amount == null ? '' : esc(String(f.raw.amount))}" placeholder="Amount in ₹">`;
  else if (f.type === 'money') input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" value="${f.raw == null ? '' : esc(String(f.raw / 100))}" placeholder="Amount in ₹">`;
  else if (f.type === 'project') input = `<select class="form-input" id="${id}" name="value"><option value="">No project</option>${(state.projects || []).map(p => `<option ${f.display === p.name || f.raw === p.name ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select>`;
  else if (f.key === 'payment_mode') input = `<select class="form-input" id="${id}" name="value">${[['cash', 'Cash'], ['upi', 'UPI'], ['bank_transfer', 'Bank transfer'], ['cheque', 'Cheque'], ['card', 'Card']].map(([v, l]) => `<option value="${v}" ${f.raw === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  else if (f.key === 'kind') input = `<select class="form-input" id="${id}" name="value"><option value="expense" ${f.raw === 'expense' ? 'selected' : ''}>Already spent</option><option value="commitment" ${f.raw === 'commitment' ? 'selected' : ''}>Purchase order</option></select>`;
  else if (f.key === 'gst_included') input = `<select class="form-input" id="${id}" name="value"><option value="">Not sure yet</option><option value="true" ${f.raw === true ? 'selected' : ''}>Included</option><option value="false" ${f.raw === false ? 'selected' : ''}>Not included</option></select>`;
  else if (f.key.endsWith('_paise')) input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" value="${f.raw == null ? '' : esc(String(f.raw / 100))}" placeholder="Amount in ₹">`;
  else if (f.key === 'project' && !item.record_type && (state.projects || []).length) input = `<select class="form-input" id="${id}" name="value"><option value="">Choose a project…</option>${(state.projects || []).map(p => `<option ${f.raw === p.name ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select>`;
  else if (f.key === 'project' && item.record_type) input = `<select class="form-input" id="${id}" name="value">${[...(state.projects || []).map(p => p.name), 'Not project related'].map(n => `<option ${f.raw === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
  else if (f.type === 'boolean') input = `<select class="form-input" id="${id}" name="value"><option value="">Not known</option><option value="yes" ${f.raw === true ? 'selected' : ''}>Yes</option><option value="no" ${f.raw === false ? 'selected' : ''}>No</option></select>`;
  else if (f.type === 'date') input = `<input class="form-input" id="${id}" name="value" type="date" value="${esc(f.raw || '')}">`;
  else if (f.type === 'integer' || f.type === 'decimal') input = `<input class="form-input" id="${id}" name="value" inputmode="${f.type === 'integer' ? 'numeric' : 'decimal'}" value="${f.raw == null ? '' : esc(String(f.raw))}">`;
  else if (typeof regMeta === 'function' && regMeta(item, f.key) && regControl(regMeta(item, f.key), id, f.raw)) input = regControl(regMeta(item, f.key), id, f.raw);   // calendar, drop-down or people list from the form's field list
  else if (f.key.startsWith('data.')) input = `<textarea class="form-input" id="${id}" name="value" rows="2">${f.raw == null ? '' : esc(String(f.raw))}</textarea>`;
  else if (f.key === 'markup_bps') input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" placeholder="e.g. 10" value="${f.raw == null ? '' : esc(String(f.raw / 100))}">`;
  else if (f.key === 'progress') input = `<input class="form-input" id="${id}" name="value" inputmode="numeric" value="${f.raw == null ? '' : esc(String(f.raw))}" placeholder="0 to 100">`;
  else if (f.key === 'assignee' && (state.users || []).some(u => u.active !== false && u.role !== 'viewer')) {
    const people = (state.users || []).filter(u => u.active !== false && u.role !== 'viewer');
    const opts = people.map(u => { const name = u.display_name || u.username; return `<option value="${esc(name)}" ${f.raw === name ? 'selected' : ''}>${esc(name)} · ${esc(String(u.role).replaceAll('_', ' '))}</option>`; }).join('');
    input = `<select class="form-input" id="${id}" name="value"><option value="">Not assigned yet</option>${opts}</select>`;
  }
  else input = `<input class="form-input" id="${id}" name="value" value="${f.raw == null ? '' : esc(String(f.raw))}">`;
  return input;
}

function cxEditForm(item, f) {
  const id = `cxe-${Number(item.id)}-${esc(f.key)}`;
  const input = cxFieldInput(item, f, id);
  return `<form class="cx-edit" data-item="${Number(item.id)}" data-field="${esc(f.key)}"><label for="${id}">${esc(f.label)}</label>${input}<div class="cx-edit-actions"><button class="btn btn-primary btn-sm" type="submit">Update</button><button class="btn btn-secondary btn-sm" type="button" data-action="cx-edit-cancel">Cancel</button></div></form>`;
}

function cxCountText(text) {
  const used = String(text || '').length;
  return used >= 5000 ? 'Limit reached: 5,000 characters' : used >= 4500 ? `${5000 - used} characters left` : '';
}

function cxFileSize(bytes) {
  if (!Number(bytes)) return '';
  return bytes < 1048576 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1048576).toFixed(1)} MB`;
}
// P18: "@" offers the projects (and, where this role may list them, the people) this person already sees
function cxMentionNames(text) {
  const match = /(?:^|\s)@([^@\n]{0,30})$/.exec(String(text || ''));
  if (!match) return [];
  const typed = match[1].toLowerCase();
  const names = [...(state.projects || []).map(p => p.name), ...(state.users || []).map(u => u.display_name)];
  return [...new Set(names.filter(name => name && name.toLowerCase().includes(typed)))].slice(0, 6);
}
function cxMentionHtml(text) {
  return cxMentionNames(text).map(name => `<button type="button" class="cx-chip" data-action="cx-mention" data-name="${esc(name)}">${esc(name)}</button>`).join('');
}

function cxComposer() {
  const speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  const serverVoice = state.settings?.chat_voice && navigator.mediaDevices?.getUserMedia && window.MediaRecorder
    && window.AudioContext && window.OfflineAudioContext;
  const placeholder = cxOpenDraft() ? "Reply to update this draft (e.g. 'paid through UPI'), or tap any field above" : ((window.matchMedia && window.matchMedia('(max-width: 600px)').matches) ? 'Reply or tap a field' : 'Message StudioOS');
  const attached = state.attachments.length
    ? `<div class="cx-attached">${state.attachments.map((f, i) => {
        const preview = f.previewUrl ? `<img class="cx-att-thumb" src="${esc(f.previewUrl)}" alt="">` : `<span class="cx-att-badge">${esc((f.name.split('.').pop() || 'FILE').toUpperCase().slice(0, 4))}</span>`;
        return `<span class="cx-att">${preview}<span class="cx-att-name">${esc(f.name)}<small>${cxFileSize((f.file || f).size)}</small></span><button type="button" data-action="cx-unattach" data-i="${i}" aria-label="Remove ${esc(f.name)}">✕</button></span>`;
      }).join('')}<div class="cx-fine">We'll keep the file as it is.</div></div>`
    : '';
  return `<div class="cx-composer"${state.historyOpen ? ' inert' : ''}>
    ${attached}
    ${state.chatRevision ? '<div class="cx-scope-bar"><strong>Editing your last message</strong><button type="button" class="cx-link" data-action="cx-cancel-message-edit">Cancel</button></div>' : ''}
    <div class="cx-chips cx-mentions" id="cxMentions" aria-label="Projects and people">${cxMentionHtml(state.draftText)}</div>
    <form class="cx-form" id="chatForm">
      ${state.user?.role === 'viewer' || state.chatRevision ? '' : `<label class="cx-tool" title="Attach a photo or file" aria-label="Attach a photo or file">${typeof icon === 'function' ? icon('attach', 22) : '＋'}<input type="file" id="chatFiles" multiple accept="image/*,.pdf,.txt,.csv" class="cx-file-input"></label>`}
      <textarea class="cx-input" id="chatInput" rows="1" placeholder="${esc(placeholder)}" aria-label="Message" maxlength="5000">${esc(state.draftText || '')}</textarea>
      <span class="cx-count" id="cxCount" role="status">${cxCountText(state.draftText)}</span>
      ${speech ? `<button class="cx-tool${state.listening ? ' on' : ''}" type="button" data-action="cx-mic" aria-label="Speak">${typeof icon === 'function' ? icon('mic', 22) : '🎤'}</button>` : ''}
      ${state.chatController
        ? '<button class="btn btn-secondary btn-sm cx-stop" type="button" data-action="cx-stop">Stop</button>'
        : `<button class="cx-send" type="submit" id="chatSend" aria-label="Send" ${cxCanSend() ? '' : 'disabled'}>${typeof icon === 'function' ? icon('send', 20) : '↑'}</button>`}
    </form>
    ${serverVoice || speech ? `<div class="cx-voice">
      <label for="cxVoiceLanguage">Voice language hint</label>
      <select class="form-input" id="cxVoiceLanguage" ${state.voiceStatus ? 'disabled' : ''}>
        ${[['', 'Auto'], ['en', 'English'], ['hi', 'Hindi'], ['ta', 'Tamil'], ['te', 'Telugu']].map(([value, label]) =>
          `<option value="${value}" ${(state.voiceLanguage || '') === value ? 'selected' : ''}>${label}</option>`).join('')}
      </select>
      ${serverVoice ? `<button class="btn btn-secondary btn-sm" type="button" data-action="cx-voice" ${state.voiceStatus === 'Recording' || (!state.voiceStatus && !state.thinking && !state.listening) ? '' : 'disabled'}>${state.voiceStatus === 'Recording' ? 'Finish recording' : 'Record for transcription'}</button>` : ''}
      ${state.voiceStatus ? `<span role="status">${esc(state.voiceStatus)}</span>` : ''}
    </div>` : ''}
  </div>`;
}

// Defect 88: the header names the open conversation (its first message), else the app name.
function cxConversationTitle() {
  if (!state.sessionId) return 'StudioOS';
  const first = (state.messages || []).find(m => m.role === 'user' && m.reply);
  const line = String(first?.reply || '').trim().split('\n')[0].slice(0, 60);
  return line || 'StudioOS';
}
function cxHistoryStatusPill(status) {
  if (!status) return '';
  const map = {committed: ['Saved', 'ok'], reversed: ['Undone', ''], rejected: ['Rejected', 'bad'], draft: ['Open draft', 'draft'], in_review: ['In review', 'draft']};
  const [label, cls] = map[status] || [status, ''];
  return `<span class="cx-hpill${cls ? ' ' + cls : ''}">${esc(label)}</span>`;
}
// Section G: the server does the search and the filters; this only draws the answer.
async function cxLoadHistory(more = false) {
  const params = new URLSearchParams();
  const q = String(state.historyQuery || '').trim();
  if (q) params.set('q', q);
  const extra = state.historyExtra || {};
  Object.entries(extra).forEach(([key, value]) => { if (value) params.set(key, value); });
  const status = {open: 'Open draft', saved: 'Saved'}[state.historyFilter];
  if (status) params.set('status', status);
  if (!extra.sort) params.set('sort', 'newest');
  if (more && state.historyCursor) params.set('cursor', state.historyCursor);
  state.sessionsLoading = !more;
  const list = $('cxHistoryList');
  if (list && !more) list.innerHTML = cxHistoryListHtml();
  try {
    const r = await api('/api/chat/sessions?' + params.toString());
    state.sessions = more ? [...(state.sessions || []), ...(r.items || [])] : (r.items || []);
    state.historyReads = r.reads || '';
    state.historyCursor = r.next_cursor || null;
    state.historyFacets = r.facets || {};
    state.historyTotal = r.total || 0;
  } finally {
    state.sessionsLoading = false;
    const again = $('cxHistoryList');
    if (again) again.innerHTML = cxHistoryListHtml();
    const filters = $('cxHistorySelects');
    if (filters && !filters.contains(document.activeElement)) filters.innerHTML = cxHistorySelectsHtml();
  }
}
const CX_HISTORY_KINDS = {'Task': 'task', 'Expense or bill': 'money', 'Payment': 'money', 'Site update or issue': 'site', 'Project': 'design', 'Vendor or client': 'material', 'Time': 'task'};
function cxHistorySelectsHtml() {
  const extra = state.historyExtra || {};
  const facets = state.historyFacets || {};
  const select = (key, label, options) => `<select class="form-input" data-hextra="${key}" aria-label="${label}">${options.map(([value, text]) =>
    `<option value="${esc(value)}" ${String(extra[key] || '') === String(value) ? 'selected' : ''}>${esc(text)}</option>`).join('')}</select>`;
  const counted = (any, group) => [['', any], ...Object.entries(facets[group] || {}).filter(([name, n]) => n || extra[group] === name).map(([name, n]) => [name, `${name} (${n})`])];
  return select('when', 'When', [['', 'Any time'], ['today', 'Today'], ['yesterday', 'Yesterday'], ['last7', 'Last 7 days'], ['this_month', 'This month'], ['last_month', 'Last month']])
    + select('kind', 'Kind', counted('Any kind', 'kind'))
    + select('project', 'Project', [['', 'Any project'], ...(state.projects || []).map(p => [p.id, p.name])])
    + select('status', 'Status', counted('Any status', 'status'))
    + select('has', 'Has', [['', 'With or without files'], ['photo_or_file', 'Photo or file'], ['amount', 'Amount']])
    + select('sort', 'Sort', [['', 'Newest first'], ['oldest', 'Oldest first'], ['largest', 'Largest amount']]);
}
// The words searched for, marked in a result's snippet. Each piece is escaped before it is joined.
function cxMarked(text, query) {
  const words = String(query || '').split(/\s+/).filter(w => w.length > 1).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (!words.length) return esc(text);
  return String(text || '').split(new RegExp(`(${words.join('|')})`, 'ig')).map((part, i) => (i % 2 ? `<mark>${esc(part)}</mark>` : esc(part))).join('');
}
function cxHistoryRow(s) {
  const strip = [...new Set((s.kinds || []).map(k => CX_HISTORY_KINDS[k]).filter(Boolean))][0] || 'none';
  const who = [...(s.projects || []), ...(s.parties || [])].slice(0, 2);
  return `<div class="cx-hitem cx-kind-${strip}"><button class="cx-hrow${s.id === state.sessionId ? ' current' : ''}" data-action="cx-open-session" data-id="${esc(s.id)}">
      <span class="cx-htitle">${esc(s.title)}</span><span class="cx-hmeta">${who.map(w => `<span>${esc(w)}</span>`).join('')}<span>${esc(time(s.updated_at))}</span>${s.amount_paise ? `<span>${esc(inr(s.amount_paise / 100))}</span>` : ''}${s.status && s.status !== 'Question only' ? `<span class="cx-hpill">${esc(s.status)}</span>` : cxHistoryStatusPill(s.status ? null : s.ticket_status)}</span>${s.snippet ? `<span class="cx-hsnippet">${cxMarked(s.snippet, state.historyQuery)}</span>` : ''}</button>
    <span class="cx-hactions"><button type="button" class="cx-link" data-action="cx-hrename" data-id="${esc(s.id)}">Rename</button><button type="button" class="cx-link" data-action="cx-hhide" data-id="${esc(s.id)}">Hide from list</button></span></div>`;
}
function cxHistoryListHtml() {
  if (state.sessionsLoading) return '<p class="muted cx-hempty">Loading conversations…</p>';
  const all = state.sessions || [];
  const reads = state.historyReads ? `<p class="cx-hreads">${esc(state.historyReads)}</p>` : '';
  const filtering = state.historyQuery || state.historyFilter !== 'all' || Object.values(state.historyExtra || {}).some(Boolean);
  if (!all.length) {
    return `${reads}<p class="muted cx-hempty">${filtering ? 'No chats match these words or filters.' : 'No conversations yet.'}</p>${filtering
      ? `<div class="cx-chips">${state.historyExtra?.when ? '<button type="button" class="cx-chip" data-action="cx-hdates">Search all dates</button>' : ''}<button type="button" class="cx-chip" data-action="cx-hclear">Clear filters</button></div>` : ''}`;
  }
  // one-line chats with nothing drafted are grouped at the end, unless the person is searching
  const isShort = s => !filtering && !s.ticket_id && s.messages <= 2;
  const groups = cxGroupSessions(all.filter(s => !isShort(s)));
  const short = all.filter(isShort);
  if (short.length) groups.push({label: 'Short chats', items: short});
  const more = state.historyCursor ? '<button type="button" class="btn btn-secondary btn-sm" data-action="cx-hmore">Show more chats</button>' : '';
  return reads + groups.map(g => `<div class="cx-hgroup">${esc(g.label)}</div>${g.items.map(cxHistoryRow).join('')}`).join('') + more;
}
function cxHistory() {
  const filters = [['all', 'All'], ['open', 'Open drafts'], ['saved', 'Saved']];
  return `<div class="cx-drawer-backdrop" data-action="cx-history-close"></div><aside class="cx-drawer" role="dialog" aria-modal="true" aria-label="Past conversations"><div class="cx-drawer-head"><strong>Conversations</strong><button class="cx-icon-btn" data-action="cx-history-close" aria-label="Close" title="Close">✕</button></div>
    <button class="btn btn-primary cx-newchat" data-action="new-conversation" ${state.thinking ? 'disabled' : ''}>✎ New conversation</button>
    ${state.sessionId ? (state.memoryForgotten
      ? '<p class="cx-fine cx-memory-off">Memory is off for this chat.</p>'
      : '<button type="button" class="btn btn-secondary cx-newchat" data-action="cx-forget-memory">Forget this chat</button>') : ''}
    <input class="form-input cx-hsearch" id="cxHistorySearch" type="search" placeholder="Search conversations…" aria-label="Search conversations" value="${esc(state.historyQuery || '')}">
    <div class="cx-hfilters" role="group" aria-label="Filter conversations">${filters.map(([k, l]) => `<button type="button" class="cx-hfilter${state.historyFilter === k ? ' active' : ''}" data-action="cx-hfilter" data-filter="${k}" aria-pressed="${state.historyFilter === k ? 'true' : 'false'}">${l}</button>`).join('')}</div>
    <div class="cx-hselects" id="cxHistorySelects">${cxHistorySelectsHtml()}</div>
    <div class="cx-hlist" id="cxHistoryList">${cxHistoryListHtml()}</div></aside>`;
}

/* Defect 65: a new conversation does not silently drop an open draft. */
async function cxStartNewConversation() {
  const openDraft = document.querySelector('[data-action="cx-discard-draft"]');
  // askConfirm is true only when the user picks 'Discard draft'; Cancel keeps the draft.
  if (openDraft && await askConfirm('Keep this draft for later? Cancel keeps it in your change requests.', 'Discard draft')) {
    openDraft.click();
  }
  state.sessionId = ''; state.messages = []; state.draftText = ''; cxClearAttachments(); state.historyOpen = false; state.memoryForgotten = false; state.editing = null;
  try { sessionStorage.removeItem('studioos-chat-id'); } catch (x) {}
  if (!cxIsActive()) state.view = 'assistant';
  render();
}

/* ------------------------------------------------------------------ behaviour */
function cxUpdateJump() {
  const scroll = $('chatMessages'), btn = $('cxJump');
  if (!scroll || !btn) return;
  const dist = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight;
  btn.hidden = dist < 160;
}
function cxIsActive() {
  return state.view === 'assistant' || (typeof SENSE_DRAWER !== 'undefined' && SENSE_DRAWER.open && SENSE_DRAWER.kind === 'ask');
}
function afterChatRender() {
  if (!cxIsActive()) return;
  document.querySelectorAll('[data-chat-reply]').forEach(node => {
    const message = state.messages[Number(node.dataset.chatReply)];
    if (message?.recordCards?.length) {
      // The structured data is rendered as text nodes, including any markup in stored fields.
      const cards = message.recordCards.map(cxRenderCard);
      if (message.recordSummary) {
        const summary = document.createElement('p');
        summary.textContent = message.recordSummary;
        cards.unshift(summary);
      }
      if (message.refreshed) {
        const note = document.createElement('p');
        note.className = 'cx-fine';
        note.textContent = 'Updated to match your current records.';
        cards.push(note);
      }
      node.replaceChildren(...cards);
    } else {
      node.replaceChildren(cxFormatReply(message?.reply));
    }
  });
  cxShowStreamText(state.streamText || '');
  if (state.historyOpen) document.querySelector('.cx-drawer [data-action="cx-history-close"]')?.focus();
  const scroll = $('chatMessages');
  if (scroll) {
    scroll.addEventListener('scroll', cxUpdateJump, {passive: true});
    const last = state.messages.length - 1;
    if (last >= 0 && state.messages[last].role === 'assistant' && !state.thinking && !state.keepScroll) showReply(last);
    else if (!state.keepScroll) scroll.scrollTop = scroll.scrollHeight;
    cxUpdateJump();
  }
  state.keepScroll = false;
  sizeInput();
  state.messages.forEach(m => { if (m.fresh) m.fresh = false; });
}
function showReply(i) {
  // Show a new reply from its start if it is taller than the visible chat, like Claude or ChatGPT.
  const scroll = $('chatMessages'); const msg = document.querySelector(`.cx-text[data-i="${i}"]`)?.closest('.cx-msg');
  if (!scroll || !msg) return;
  if (msg.offsetHeight > scroll.clientHeight * 0.8) scroll.scrollTop = msg.offsetTop - scroll.offsetTop - 8;
  else scroll.scrollTop = scroll.scrollHeight;
}
function sizeInput() { const t = $('chatInput'); if (!t) return; t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 160) + 'px'; }

function cxIsRasterImage(file) {
  return /^image\/(jpeg|png|webp)$/.test(file?.type || '');
}

// The page's image policy permits data URLs but blocks blob URLs.
async function cxRasterDataUrl(file) {
  const {base64} = await encodeFile(file);
  return `data:${file.type};base64,${base64}`;
}

function cxCompressImage(file) {
  if (!cxIsRasterImage(file)) return Promise.resolve(file);
  return new Promise(resolve => {
    const img = new Image();
    img.onload = () => {
      const maxDim = 1600, scale = Math.min(1, maxDim / Math.max(img.width, img.height));
      if (scale >= 1 && file.size < 600 * 1024 && file.type !== 'image/webp') { resolve(file); return; }
      const c = document.createElement('canvas');
      c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      c.toBlob(blob => {
        if (!blob) { resolve(file); return; }
        const name = file.name.replace(/\.[^.]+$/, '') + '.jpg';
        resolve(new File([blob], name, {type: 'image/jpeg'}));
      }, 'image/jpeg', 0.82);
    };
    img.onerror = () => resolve(file);
    cxRasterDataUrl(file).then(url => { img.src = url; }, () => resolve(file));
  });
}
function cxAddFiles(fileList) {
  if (!fileList || !fileList.length || state.user?.role === 'viewer') return;
  for (const f of fileList) {
    if (f.size > 8 * 1024 * 1024) { notify(`${f.name} is larger than 8 MB`, true); continue; }
    // 53: only photos, PDF, TXT and CSV, checked here as well as by the picker and the server.
    const named = String(f.name || '').toLowerCase();
    const okType = /^image\/(jpeg|png|webp)$/.test(f.type || '') || f.type === 'application/pdf' || f.type === 'text/plain' || f.type === 'text/csv' || /\.(jpe?g|png|webp|pdf|txt|csv)$/.test(named);
    if (!okType) { notify('StudioOS accepts photos, PDF, TXT and CSV.', true); continue; }
    const attachment = {file: f, name: f.name || 'image.png', type: f.type || '', previewUrl: ''};
    state.attachments.push(attachment);
    if (cxIsRasterImage(f)) cxRasterDataUrl(f).then(url => {
      if (!state.attachments.includes(attachment)) return;
      attachment.previewUrl = url;
      if (cxIsActive()) render();
    }, () => {});
  }
  render();
}
function cxRemoveAttachment(index) {
  state.attachments.splice(index, 1);
  render();
}
function cxClearAttachments() {
  state.attachments = [];
}

/* With a draft open on the screen, "start date 5 December" or "paid through cash" is an edit of that draft, not a new question:
   it goes straight to the chat (the server applies it to the draft). Questions ("what is the budget...") are left alone. */
const CX_EDIT_WORDS = ['date', 'manager', 'status', 'stage', 'client', 'customer', 'location', 'address', 'budget', 'amount', 'vendor', 'supplier', 'paid',
  'account', 'project', 'phone', 'mobile', 'priority', 'due', 'assign', 'assigned', 'owner', 'invoice', 'reference', 'billable', 'markup', 'mark-up',
  'notes', 'note', 'description', 'code', 'type', 'start', 'end', 'category', 'through', 'name', 'title'];
function cxLooksLikeEdit(text) {
  const open = [...state.messages].reverse().find(m => m.card)?.card;
  if (!open || ['committed', 'reversed'].includes(open.status)) return false;
  const t = String(text || '').toLowerCase().trim();
  if (/^(?:what|how|which|who|when|where|why|show|list|give|tell|can|could|is|are|do|does)\b/.test(t)) return false;
  const words = new Set(CX_EDIT_WORDS);
  for (const it of open.items || []) for (const f of it.fields || []) String(f.label || '').toLowerCase().split(/[^a-z#-]+/).filter(w => w.length > 3).forEach(w => words.add(w));
  const first = /^(?:please\s+)?(?:also\s+|and\s+)?(?:set\s+|change\s+|update\s+|make\s+|put\s+|edit\s+|use\s+|add\s+|with\s+)?(?:the\s+|its\s+)?([a-z#-]+)/.exec(t);
  if (first && words.has(first[1])) return true;
  return /\b(?:is|to|=|:)\s+\S/.test(t) && [...words].some(w => new RegExp('\\b' + w + '\\b').test(t));
}

function pushReply(r, extra = {}) {
  // The server answered with a report (Section A): draw it with the report view.
  if (r.view_answer) { state.messages.push({role: 'assistant', id: r.message_id, answer: r.view_answer, q: r.view_question, ...extra}); if (r.session_id) state.sessionId = r.session_id; return; }
  state.messages.push({role: 'assistant', id: r.message_id, reply: r.reply || '', card: r.preview || r.card || null, ask: r.ask || [], holding_item: r.holding_item, build_request: r.build_request || null, links: r.links || [], figures: r.figures, recordCards: r.record_cards, recordSummary: r.record_summary, approvalReview: r.approval_review, suggestions: r.suggestions || [], createdAt: new Date().toISOString(), fresh: !REDUCED_MOTION, ...extra});
}

async function cxSaveFeedback(message, rating, reason) {
  message.feedback = await api('/api/chat/feedback', {
    method: 'POST', body: JSON.stringify({message_id: message.id, rating, reason}),
  });
}

function cxShowStreamText(text) {
  const preview = $('cxStreamText');
  if (!preview) return;
  const scroll = $('chatMessages');
  const follow = scroll && scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 80;
  preview.textContent = text;
  preview.hidden = !text;
  $('cxThinkingStatus').hidden = !!text;
  if (follow) scroll.scrollTop = scroll.scrollHeight;
  cxUpdateJump();
}

async function cxStreamChat(body, controller, session) {
  const response = await fetch('/api/chat/stream', {
    method: 'POST', credentials: 'same-origin', signal: controller.signal,
    headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf()},
    body: JSON.stringify(body),
  });
  if (response.status === 401 && session === state.session && state.user) {
    showLogin('Your session ended. Sign in again.');
    throw new DOMException('', 'AbortError');
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(plainRequestError(response.status, data.detail));
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let cards;
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true}).replace(/\r\n/g, '\n');
      let next;
      while ((next = buffer.indexOf('\n\n')) >= 0) {
        const lines = buffer.slice(0, next).split('\n').filter(l => l && !l.startsWith(':'));
        buffer = buffer.slice(next + 2);
        const evLine = lines.find(l => l.startsWith('event: '));
        const dataLines = lines.filter(l => l.startsWith('data: ')).map(l => l.slice(6));
        if (!evLine || !dataLines.length) continue;
        let payload;
        try { payload = JSON.parse(dataLines.join('\n')); } catch (e) { continue; }
        const event = evLine.trim();
        if (event === 'event: step' && session === state.session) {
          state.thinkingText = payload.text;
          const label = document.querySelector('.cx-thinking-label'); if (label) label.textContent = payload.text;
        }
        if (event === 'event: record_cards') cards = payload;
        if (event === 'event: result') return cards ? {...payload, record_cards: cards} : payload;
        if (event === 'event: error') throw new Error(plainRequestError(payload.status, payload.detail));
        if (event === 'event: answer' && session === state.session) {
          state.streamText = payload.text;
          cxShowStreamText(payload.text);
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  throw new Error('The reply was interrupted. Try again.');
}

async function sendChat(content, retryFiles = null, replaceIndex = -1, revision = null, fileAs = '') {
  const v = String(content ?? '').trim();
  const attached = revision ? [] : retryFiles ? retryFiles.slice() : state.attachments.slice();
  const files = attached.map(a => (a && a.file ? a.file : a));
  if ((!v && !files.length) || state.thinking || state.voiceStatus) return;
  if (navigator.onLine === false) {
    // J2: nothing leaves the box; it is sent when the connection returns, if this chat is still open.
    if (!state.queued) {
      state.queued = {session: state.session};
      window.addEventListener('online', () => {
        const queued = state.queued; state.queued = null;
        if (queued && queued.session === state.session && cxIsActive()) sendChat($('chatInput')?.value ?? state.draftText);
      }, {once: true});
    }
    state.draftText = v;
    notify('You’re offline. Will send when you’re back online.');
    return;
  }
  // a photo or PDF on its own: ask what it is for instead of guessing
  if (!v && !fileAs && files.length === 1 && ['image/jpeg', 'image/png', 'application/pdf'].includes(files[0].type)) {
    state.messages.push({role: 'user', reply: 'Attached files', files: [files[0].name], createdAt: new Date().toISOString()},
      {role: 'assistant', reply: 'What should I do with this file?', fileChoice: files[0]});
    state.draftText = ''; cxClearAttachments(); render();
    return;
  }
  const outgoing = {role: 'user', reply: v || 'Attached files', files: files.map(f => f.name), createdAt: new Date().toISOString()};
  const session = state.session;
  const controller = files.length ? null : new AbortController();
  if (replaceIndex >= 0 && state.messages[replaceIndex]) state.messages.splice(replaceIndex, 1, outgoing);
  else state.messages.push(outgoing);
  if (!retryFiles) { state.draftText = ''; cxClearAttachments(); }
  state.thinking = true;
  state.chatController = controller;
  state.streamText = '';
  state.feedbackFor = null;
  state.chatRevision = null;
  state.thinkingText = files.length ? (files.length === 1 ? 'Uploading attachment…' : `Uploading ${files.length} attachments…`) : 'Thinking…';
  state.editing = null;
  render();
  try {
    let r;
    const receiptTypes = ['image/jpeg', 'image/png', 'image/webp', 'application/pdf'];
    if (!v && files.length === 1 && ['image/jpeg', 'image/png', 'application/pdf'].includes(files[0].type)) {
      if (!state.scope?.project_id) throw new Error('Choose the project before sending this photo or PDF.');
      const file = await encodeFile(await cxCompressImage(files[0]));
      const source = await api('/api/intake/upload', {method: 'POST', body: JSON.stringify(file)});
      r = await api('/api/chat/attachment', {method: 'POST', body: JSON.stringify({
        intake_id: source.id, session_id: state.sessionId, project_id: state.scope.project_id,
      })});
    } else if (files.length && v && files.length <= 5 && files.every(f => receiptTypes.includes(f.type))) {
      // words plus photos or PDFs: the photos are the receipt of the expense or payment drafted from the words
      const ids = [];
      for (const f of files) {
        const prepared = await cxCompressImage(f);
        const enc = await encodeFile(prepared);
        const saved = await api('/api/expense-images', {method: 'POST', body: JSON.stringify({filename: enc.filename, base64: enc.base64})});
        ids.push(saved.id);
      }
      state.thinkingText = 'Drafting your entry…'; render();
      const activeTaskId = (typeof tpState !== 'undefined' && tpState.activeTaskId) ? tpState.activeTaskId : null;
      r = await api('/api/chat', {method: 'POST', body: JSON.stringify({message: v, report_view: true, session_id: state.sessionId, attachment_ids: ids, ...(state.scope && state.scope.project_id ? {project_id: state.scope.project_id} : {}), ...(activeTaskId ? {active_task_id: activeTaskId} : {})})});
      const attached = new Set((r.preview?.items || []).flatMap(item => item.after?.receipt_ids || []));
      if (ids.some(id => !attached.has(id))) {
        r.reply += '\n\nThe file uploaded, but it was not linked to this change.';
      }
    } else if (files.length) {
      const attachments = [];
      for (const f of files) attachments.push(await encodeFile(await cxCompressImage(f)));
      r = await api('/api/new-types/intake', {method: 'POST', body: JSON.stringify({text: v || 'Attached files', session_id: state.sessionId, attachments})});
      r = {...r, reply: `I've kept ${files.length === 1 ? 'that file' : 'those files'} unchanged for review. To draft an expense from a receipt photo right away, include a short note (for example, "Paid ₹1,200 to Ravi").`};
    } else {
      const activeTaskId = (typeof tpState !== 'undefined' && tpState.activeTaskId) ? tpState.activeTaskId : null;
      r = await cxStreamChat({
        message: v, report_view: true, session_id: state.sessionId,
        ...(state.scope?.project_id ? {project_id: state.scope.project_id} : {}),
        ...(activeTaskId ? {active_task_id: activeTaskId} : {}),
        ...(revision ? {revision: revision.mode, revise_reply_id: revision.replyId} : {}),
      }, controller, session);
    }
    if (session !== state.session) return;
    state.sessionId = r.session_id; try { sessionStorage.setItem('studioos-chat-id', state.sessionId); } catch (e) {}
    outgoing.id = r.user_message_id;
    if (r.replaced_messages?.length) {
      state.messages = state.messages.filter(message => !r.replaced_messages.includes(message.id));
    }
    pushReply(r);
  } catch (err) {
    if (session === state.session) {
      if (controller?.signal.aborted) {
        outgoing.stopped = true;
        outgoing.retryPayload = {text: v, files, revision};
        if (!state.draftText) state.draftText = v;
      } else {
        outgoing.failed = true;
        const offline = /failed to fetch|networkerror|load failed/i.test(err.message || '');
        outgoing.errorText = offline ? 'No connection. Your message is kept; tap Retry.' : (err.message || 'Could not send');
        outgoing.retryPayload = {text: v, files, revision};
        if (!offline) notify(err.message, true);
      }
    }
  } finally {
    if (session === state.session) {
      state.chatController = null;
      state.streamText = '';
      state.thinking = false;
      state.thinkingText = '';
      render();
      if (state.messages.at(-1)?.card) refresh();
    }
  }
}

async function reloadCard() {
  if (!state.sessionId) return;
  const h = await api('/api/chat/history/' + encodeURIComponent(state.sessionId));
  const idx = state.messages.map(m => !!m.card).lastIndexOf(true);
  if (h.card && idx >= 0) { state.messages[idx].card = h.card; state.messages[idx].ask = ['committed', 'reversed'].includes(h.card.status) ? [] : (h.ask || []); }
  const bidx = state.messages.map(m => !!m.build_request).lastIndexOf(true);
  if (h.build_request && bidx >= 0) state.messages[bidx].build_request = h.build_request;
  // Bring in decision lines written by the server (approved, saved, undone...).
  const known = state.messages.filter(m => m.role === 'system').length;
  h.messages.filter(m => m.speaker === 'system').slice(known).forEach(m => state.messages.push({role: 'system', reply: m.content, afterSaving: m.after_saving, createdAt: m.created_at || ''}));
  return h;
}

// After a change is saved, ask the server for today's version of the record cards already on screen.
async function cxRefreshCards() {
  if (!state.sessionId) return;
  const session = state.sessionId;
  try {
    const response = await api('/api/chat/refresh-cards', {method: 'POST', body: JSON.stringify({session_id: session})});
    if (session !== state.sessionId) return;
    for (const fresh of response.messages || []) {
      const message = state.messages.find(item => item.id === fresh.id);
      if (!message) continue;
      message.reply = fresh.reply;
      message.recordCards = fresh.record_cards;
      message.recordSummary = fresh.record_summary || undefined;
      message.refreshed = fresh.refreshed === true;
    }
  } catch (error) { /* the cards refresh the next time the conversation is opened */ }
}

async function openSession(id) {
  const h = await api('/api/chat/history/' + encodeURIComponent(id));
  state.sessionId = id; try { sessionStorage.setItem('studioos-chat-id', id); } catch (e) {}
  state.memoryForgotten = !!h.memory_forgotten;
  state.messages = h.messages.filter(m => !m.superseded).map(m => ({role: m.speaker === 'user' ? 'user' : m.speaker === 'system' ? 'system' : 'assistant', id: m.id, reply: cleanStored(m.content), links: m.links || [], figures: m.figures, recordCards: m.record_cards, recordSummary: m.record_summary, refreshed: m.refreshed === true, feedback: m.feedback, afterSaving: !!m.after_saving, createdAt: m.created_at || ''}));
  if (state.messages.at(-1)?.role === 'assistant') state.messages.at(-1).suggestions = h.suggestions || [];
  state.feedbackFor = null;
  state.chatRevision = null;
  const extra = h.card ? {card: h.card, ask: h.ask || []} : h.build_request ? {build_request: h.build_request} : null;
  if (extra) {
    const firstAfter = state.messages.findIndex(m => m.afterSaving);
    const roles = state.messages.map(m => m.role);
    const before = firstAfter >= 0 ? roles.slice(0, firstAfter) : roles;
    const last = before.lastIndexOf('assistant');
    if (last >= 0) Object.assign(state.messages[last], extra); else state.messages.push({role: 'assistant', reply: '', ...extra});
  }
  state.historyOpen = false; state.editing = null;
  render();
}

async function restoreConversation() {
  if (!state.sessionId || state.messages.length) return;
  try { await openSession(state.sessionId); } catch (e) { state.sessionId = ''; try { sessionStorage.removeItem('studioos-chat-id'); } catch (x) {} }
}

let recognition = null;
let voiceCapture = null;

function cxCancelVoice() {
  if (!voiceCapture) return;
  const capture = voiceCapture;
  voiceCapture = null;
  capture.cancelled = true;
  clearTimeout(capture.timer);
  capture.controller.abort();
  if (capture.recorder?.state === 'recording') capture.recorder.stop();
  capture.stream?.getTracks().forEach(track => track.stop());
}

async function cxVoiceWav(blob) {
  const native = new AudioContext();
  let decoded;
  try {
    decoded = await native.decodeAudioData(await blob.arrayBuffer());
  } finally {
    await native.close();
  }
  const rate = 16000;
  const frameCount = Math.min(rate * 30, Math.floor(decoded.duration * rate));
  if (frameCount < rate / 4) throw new Error('Record at least a quarter second.');
  const converter = new OfflineAudioContext(1, frameCount, rate);
  const source = converter.createBufferSource();
  source.buffer = decoded;
  source.connect(converter.destination);
  source.start();
  const samples = (await converter.startRendering()).getChannelData(0);
  const bytes = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const tag = (offset, text) => [...text].forEach((letter, index) => bytes.setUint8(offset + index, letter.charCodeAt(0)));
  tag(0, 'RIFF'); bytes.setUint32(4, bytes.byteLength - 8, true); tag(8, 'WAVE');
  tag(12, 'fmt '); bytes.setUint32(16, 16, true); bytes.setUint16(20, 1, true); bytes.setUint16(22, 1, true);
  bytes.setUint32(24, rate, true); bytes.setUint32(28, rate * 2, true); bytes.setUint16(32, 2, true); bytes.setUint16(34, 16, true);
  tag(36, 'data'); bytes.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, index) => bytes.setInt16(44 + index * 2, Math.max(-1, Math.min(1, sample)) * 32767, true));
  return new Blob([bytes], {type: 'audio/wav'});
}

async function cxRecordVoice() {
  if (voiceCapture?.recorder?.state === 'recording') {
    voiceCapture.recorder.stop();
    return;
  }
  if (voiceCapture || state.thinking) return;
  const session = state.session;
  const chat = state.sessionId;
  if (!await askConfirm('Groq will receive this recording to turn it into text. StudioOS does not store the audio. Avoid speaking private details. You can review the text before sending it.', 'Start recording')
      || session !== state.session || chat !== state.sessionId) return;
  const capture = {controller: new AbortController()};
  voiceCapture = capture;
  state.voiceStatus = 'Opening microphone…';
  render();
  try {
    capture.stream = await navigator.mediaDevices.getUserMedia({audio: true});
    if (capture.cancelled) { capture.stream.getTracks().forEach(track => track.stop()); return; }
    const recorder = new MediaRecorder(capture.stream);
    capture.recorder = recorder;
    const chunks = [];
    const recorded = new Promise((resolve, reject) => {
      recorder.addEventListener('dataavailable', event => { if (event.data.size) chunks.push(event.data); });
      recorder.addEventListener('error', () => reject(new Error('Could not record audio.')));
      recorder.addEventListener('stop', () => resolve(new Blob(chunks, {type: recorder.mimeType})));
    });
    recorder.start();
    capture.timer = setTimeout(() => { if (recorder.state === 'recording') recorder.stop(); }, 29_500);
    state.voiceStatus = 'Recording';
    render();
    const audio = await recorded;
    clearTimeout(capture.timer);
    capture.stream.getTracks().forEach(track => track.stop());
    if (capture.cancelled) return;
    state.voiceStatus = 'Transcribing…';
    render();
    const body = await cxVoiceWav(audio);
    if (capture.cancelled) return;
    const reply = await api('/api/chat/voice', {method: 'POST', body, signal: capture.controller.signal,
      headers: {'Content-Type': 'audio/wav', 'X-StudioOS-Language': state.voiceLanguage || ''}});
    if (session === state.session && chat === state.sessionId) {
      if (reply.text) state.draftText = [state.draftText, reply.text].filter(Boolean).join(' ');
      else notify('No speech was detected. Try another recording.', true);
    }
  } catch (error) {
    if (session === state.session && !capture.cancelled) {
      notify(error.message || 'Voice input could not finish. Try the browser microphone or type your message.', true);
    }
  } finally {
    if (voiceCapture === capture) {
      cxCancelVoice();
      state.voiceStatus = '';
      render();
      $('chatInput')?.focus();
    }
  }
}

async function toggleMic() {
  if (state.voiceStatus) return;
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Speech) return;
  if (state.listening && recognition) { recognition.stop(); return; }
  let told = false; try { told = localStorage.getItem('studioos-voice-notice') === '1'; } catch (e) {}
  if (!told) {
    if (!await askConfirm("Voice is turned into text by your phone's or browser's own speech service (Apple on iPhone, Google on Chrome). Continue?")) return;
    try { localStorage.setItem('studioos-voice-notice', '1'); } catch (e) {}
  }
  recognition = new Speech();
  recognition.lang = {hi: 'hi-IN', ta: 'ta-IN', te: 'te-IN'}[state.voiceLanguage] || 'en-IN'; recognition.interimResults = true; recognition.continuous = false;
  const start = $('chatInput')?.value || '';
  recognition.onresult = e => { const said = Array.from(e.results).map(r => r[0].transcript).join(''); const t = $('chatInput'); if (t) { t.value = (start ? start + ' ' : '') + said; state.draftText = t.value; sizeInput(); } };
  recognition.onend = () => { state.listening = false; render(); };
  recognition.onerror = e => { state.listening = false; if (e.error !== 'aborted' && e.error !== 'no-speech') notify('Voice input stopped: ' + e.error, true); render(); };
  state.listening = true; render(); recognition.start();
}

/* Delegated handlers. Registered on the capture phase so they run before app.js's. */
document.addEventListener('click', async e => {
  // v0.9.0 fix: "Details" on a chat card opened the ticket behind the chat, so nothing seemed to happen.
  const det = e.target.closest('[data-action="open-ticket"]');
  if (det && state.view === 'assistant') {
    e.stopImmediatePropagation();
    try { state.ticketDetail = await api('/api/tickets/' + Number(det.dataset.id)); state.view = 'tickets'; render(); document.getElementById('ticketReview')?.scrollIntoView(); } catch (err) { notify(err.message, true); }
    return;
  }
  const b = e.target.closest('[data-action^="cx-"],[data-action="new-conversation"]');
  if (!b) return;
  const a = b.dataset.action;
  if (state.voiceStatus && ['new-conversation', 'cx-history', 'cx-open-session'].includes(a)) return;
  if (a === 'new-conversation') { e.stopImmediatePropagation(); if (state.thinking) return; cxStartNewConversation(); return; }
  // Section B, defect 19: the task and project panels handle these two buttons; the chat must not swallow them.
  if (a === 'cx-open-task-panel' || a === 'cx-open-project-panel') return;
  e.stopImmediatePropagation();
  if (state.thinking && ['cx-history','cx-open-session'].includes(a)) return;
  try {
    if (a === 'cx-stop') { state.chatController?.abort(); return; }
    if (a === 'cx-alerts') {
      state.alertsOpen = !state.alertsOpen;
      state.keepScroll = true;
      render();
      document.querySelector('[data-action="cx-alerts"]')?.focus();
      return;
    }
    if (a === 'cx-alert-preference') {
      if (b.dataset.key === 'whatsapp' && b.dataset.choice === 'on'
          && !await askConfirm('Send a daily WhatsApp reminder to the work number saved for your account?', 'Turn on')) return;
      state.chatAlerts = await api('/api/chat/alerts', {method: 'POST',
        body: JSON.stringify({key: b.dataset.key, action: b.dataset.choice})});
      state.keepScroll = true;
      render();
      document.querySelector('[data-action="cx-alerts"]')?.focus();
      return;
    }
    if (a === 'cx-voice') { await cxRecordVoice(); return; }
    if (a === 'cx-source') {
      const kind = b.dataset.kind;
      if (kind === 'conversation') {
        openProject(Number(b.dataset.project), 'files');
      } else {
        const view = {document: 'documents', task: 'tasks', site_report: 'site'}[kind];
        if (!view) return;
        state.ovRecord = {view, type: kind, id: Number(b.dataset.id)};
        if (view === 'tasks') state.ovFilter = {status: 'all', mine: false, sort: state.ovFilter.sort};
        switchView(view);
      }
      return;
    }
    if (a === 'cx-edit-message' || a === 'cx-regenerate') {
      const index = Number(b.dataset.i);
      const reply = state.messages[index];
      const previous = state.messages[index - 1];
      if (state.thinking || !reply?.id || previous?.role !== 'user') return;
      if (a === 'cx-regenerate') {
        await sendChat(previous.reply, null, -1, {mode: 'regenerate', replyId: reply.id});
      } else {
        // after a draft the history stays as it is: the corrected words are sent as a change to that draft
        if (!state.messages.some(entry => entry.card)) state.chatRevision = {mode: 'edit', replyId: reply.id, draft: state.draftText};
        state.draftText = previous.reply;
        state.keepScroll = true;
        render();
        $('chatInput')?.focus();
      }
      return;
    }
    if (a === 'cx-cancel-message-edit') {
      state.draftText = state.chatRevision?.draft || '';
      state.chatRevision = null;
      state.keepScroll = true;
      render();
      $('chatInput')?.focus();
      return;
    }
    if (a === 'cx-file-use') {
      const i = Number(b.dataset.i);
      const file = state.messages[i]?.fileChoice;
      if (!file || state.thinking) return;
      const site = b.dataset.use === 'site';
      state.messages.splice(i - 1, 2);
      return sendChat(site ? 'Site photo' : '', [file], -1, null, b.dataset.use);
    }
    if (a === 'cx-mention') {
      const box = $('chatInput');
      if (!box) return;
      box.value = box.value.replace(/@[^@\n]{0,30}$/, b.dataset.name + ' ');
      box.dispatchEvent(new Event('input', {bubbles: true}));
      box.focus();
      return;
    }
    if (a === 'cx-follow-up') {
      const question = state.messages[Number(b.dataset.i)]?.suggestions?.[Number(b.dataset.j)];
      if (question) sendChat(question);
      return;
    }
    if (a === 'cx-rate') {
      const message = state.messages[Number(b.dataset.i)];
      if (!message?.id) return;
      await cxSaveFeedback(message, b.dataset.rating, message.feedback?.rating === b.dataset.rating ? message.feedback.reason : '');
      state.feedbackFor = message.id;
      state.keepScroll = true;
      render();
      $('cx-feedback-reason')?.focus();
      return;
    }
    if (a === 'cx-feedback-close') { state.feedbackFor = null; state.keepScroll = true; render(); return; }
    if (a === 'cx-sample') { const s = CX_SAMPLES[Number(b.dataset.i)]; if (s.send) sendChat(s.send); else { state.draftText = s.fill; render(); const t = $('chatInput'); if (t) { t.value = s.fill; t.dispatchEvent(new Event('input', {bubbles: true})); } t?.focus(); t?.setSelectionRange(t.value.length, t.value.length); } return; }
    if (a === 'cx-history') { state.historyOpen = true; state.historyFilter = 'all'; state.historyQuery = ''; state.historyExtra = {}; state.historyCursor = null; render(); await cxLoadHistory(); return; }
    if (a === 'cx-history-close') { state.historyOpen = false; render(); document.querySelector('[data-action="cx-history"]')?.focus(); return; }
    if (a === 'cx-forget-memory') {
      const chatId = state.sessionId;
      if (!chatId || state.thinking || !await askConfirm('Stop using this chat as memory? Its messages will stay in history.')) return;
      await api('/api/chat/forget', {method: 'POST', body: JSON.stringify({session_id: chatId})});
      if (state.sessionId === chatId) { state.memoryForgotten = true; render(); }
      return;
    }
    if (a === 'cx-hfilter') { state.historyFilter = b.dataset.filter || 'all'; render(); await cxLoadHistory(); return; }
    if (a === 'cx-open-session') { await openSession(b.dataset.id); return; }
    if (a === 'cx-hmore') { await cxLoadHistory(true); return; }
    if (a === 'cx-hdates') { state.historyExtra = {...state.historyExtra, when: ''}; render(); await cxLoadHistory(); return; }
    if (a === 'cx-hclear') { state.historyFilter = 'all'; state.historyQuery = ''; state.historyExtra = {}; render(); await cxLoadHistory(); return; }
    if (a === 'cx-hrename' || a === 'cx-hhide') {
      let body = {hidden: true};
      if (a === 'cx-hrename') {
        const title = await askText('New name for this chat');
        if (!title || !title.trim()) return;
        body = {title: title.trim().slice(0, 120)};
      } else if (!await askConfirm('Hide this chat from your list? Its messages are kept.')) return;
      await api(`/api/chat/sessions/${encodeURIComponent(b.dataset.id)}/preferences`, {method: 'POST', body: JSON.stringify(body)});
      await cxLoadHistory();
      return;
    }
    if (a === 'cx-clear-scope') { ovSetScope(null); render(); return; }
    if (a === 'cx-jump-bottom') { const sc = $('chatMessages'); if (sc) sc.scrollTop = sc.scrollHeight; cxUpdateJump(); return; }
    if (a === 'cx-copy') {
      const m = state.messages[Number(b.dataset.i)];
      if (m && navigator.clipboard?.writeText) { await navigator.clipboard.writeText(plain(m.reply)); notify('Copied to clipboard.'); }
      return;
    }
    if (a === 'cx-retry') {
      const idx = Number(b.dataset.i), m = state.messages[idx];
      if (m?.retryPayload) await sendChat(m.retryPayload.text, m.retryPayload.files, idx, m.retryPayload.revision);
      return;
    }
    if (a === 'cx-dismiss-failed') { state.messages.splice(Number(b.dataset.i), 1); state.keepScroll = true; render(); return; }
    if (a === 'cx-mic') { toggleMic(); return; }
    if (a === 'cx-unattach') { cxRemoveAttachment(Number(b.dataset.i)); return; }
    if (a === 'cx-reply-hint') { $('chatInput')?.focus(); return; }
    if (a === 'cx-menu') { if (window.matchMedia('(max-width:599px)').matches) { switchView('me'); return; } $('sidebar').classList.toggle('open'); return; }
    if (a === 'cx-edit') { state.editing = {item: Number(b.dataset.item), field: b.dataset.field}; const sc = $('chatMessages')?.scrollTop; render(); if (sc != null && $('chatMessages')) $('chatMessages').scrollTop = sc; document.querySelector('.cx-edit .form-input')?.focus(); return; }
    if (a === 'cx-edit-cancel') { state.editing = null; const sc = $('chatMessages')?.scrollTop; render(); if (sc != null && $('chatMessages')) $('chatMessages').scrollTop = sc; return; }
    if (a === 'cx-discard-draft') {
      const card = [...state.messages].reverse().find(m => m.card && Number(m.card.id) === Number(b.dataset.id))?.card;
      const pending = (card?.items || []).filter(x => x.status === 'pending');
      if (!pending.length) return;
      b.disabled = true;
      try {
        for (const it of pending) await api(`/api/tickets/items/${Number(it.id)}/reject`, {method: 'POST', body: JSON.stringify({note: 'Discarded from the chat'})});
        await reloadCard();
        state.keepScroll = true;
        render(); refresh();
        state.restorable = Number(b.dataset.id);
        setTimeout(() => { if (state.restorable === Number(b.dataset.id)) { state.restorable = null; state.keepScroll = true; render(); } }, 15000);
        state.keepScroll = true;
        render();
        notify('Draft discarded.');
      } catch (err) { b.disabled = false; notify(err.message, true); }
      return;
    }
    if (a === 'cx-restore-draft') {
      b.disabled = true;
      try {
        await api(`/api/tickets/${Number(b.dataset.id)}/restore-draft`, {method: 'POST', body: '{}'});
        state.restorable = null;
        await reloadCard();
        state.keepScroll = true;
        render(); refresh();
        notify('Draft restored.');
      } catch (err) { b.disabled = false; notify(err.message, true); }
      return;
    }
    if (a === 'cx-say') {
      if (b.dataset.send) { sendChat(b.dataset.text); return; }
      const box = $('chatInput');
      if (box) { box.value = state.draftText = b.dataset.text; box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
      return;
    }
    if (a === 'cx-answer') {
      const msg = [...state.messages].reverse().find(m => m.ask?.some(x => x.id === b.dataset.ask));
      const ask = msg?.ask.find(x => x.id === b.dataset.ask); const choice = ask?.choices[Number(b.dataset.j)];
      if (!choice) return;
      if (!ask.field || !ask.item_id) { sendChat(String(choice.value)); return; }
      state.messages.push({role: 'user', reply: choice.label, createdAt: new Date().toISOString()}); state.thinking = true; state.thinkingText = 'Updating draft…'; render();
      try {
        const r = await api('/api/chat/answer', {method: 'POST', body: JSON.stringify({session_id: state.sessionId, item_id: ask.item_id, field: ask.field, value: choice.value, label: choice.label})});
        pushReply(r);
      } finally { state.thinking = false; state.thinkingText = ''; render(); }
      return;
    }
    if (a === 'cx-approve') {
      const id = Number(b.dataset.id);
      const confirmed = b.dataset.confirmed ? JSON.parse(b.dataset.confirmed) :
        [...document.querySelectorAll(`input[name="cx-confirm"][data-ticket="${id}"]:checked`)].map(x => x.value);
      b.disabled = true;
      try {
        const r = b.dataset.cardToken
          ? await api('/api/chat/card-action', {method: 'POST', body: JSON.stringify({
            token: b.dataset.cardToken, card_id: Number(b.dataset.cardId), action: 'approve', confirmed,
          })})
          : await api(`/api/tickets/${id}/approve-and-save`, {method: 'POST', body: JSON.stringify({confirmed, review_fingerprints: JSON.parse(b.dataset.review)})});
        if (b.dataset.cardToken) {
          for (const message of state.messages) {
            if (Number(b.dataset.cardId) === message.approvalReview?.card_id) message.approvalReview = null;
          }
        } else await reloadCard();
        // J13: a short tap on phones that support it, unless the person prefers less motion
        if (navigator.vibrate && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) navigator.vibrate(30);
        await cxRefreshCards();
        render(); refresh();
      } catch (err) {
        b.disabled = false;
        if (err.data?.needs_confirmation) { const box = document.querySelector(`input[name="cx-confirm"][value="${err.data.needs_confirmation}"]`)?.closest('label'); if (box) { box.classList.add('attention'); box.scrollIntoView({block: 'center'}); } else notify(err.message, true); }
        else notify(err.message, true);
      }
      return;
    }
    if (a === 'cx-reject-item') {
      await api(`/api/tickets/items/${Number(b.dataset.id)}/reject`, {method: 'POST', body: JSON.stringify({note: 'Rejected from the chat'})});
      await reloadCard(); state.keepScroll = true; render(); return;
    }
    if (a === 'cx-build-answer') { state.answeringBuild = Number(b.dataset.id); state.keepScroll = true; render(); document.querySelector('.cx-bq textarea')?.focus(); return; }
    if (a === 'cx-build-cancel') { state.answeringBuild = null; state.keepScroll = true; render(); return; }
    if (a === 'cx-build-keep') { notify('It stays safely in the waiting area. Nothing is lost.'); return; }
    if (a === 'cx-build-reject') {
      if (!await askConfirm('Do not build this kind of record? The waiting entries stay in the history.')) return;
      await api(`/api/new-types/${Number(b.dataset.id)}/reject`, {method: 'POST', body: JSON.stringify({note: 'Rejected from the chat'})});
      await reloadCard(); render(); refresh(); return;
    }
    if (a === 'cx-build-approve') {
      if (!await askConfirm('Build this kind of record? It adds a new record type only; existing data and tables are not changed.')) return;
      b.disabled = true;
      try {
        const r = await api(`/api/new-types/${Number(b.dataset.id)}/approve-structure`, {method: 'POST', body: JSON.stringify({note: 'Approved from the chat'})});
        await reloadCard();
        const done = (r.waiting_check || []).filter(x => x.session_id);
        const n = done.reduce((t, x) => t + x.drafted, 0);
        state.messages.push({role: 'assistant', reveal: !REDUCED_MOTION, drafts: done,
          reply: n ? `Built. I checked the waiting area and drafted **${n}** ${n === 1 ? 'entry' : 'entries'} for you to approve. Nothing is saved until you approve them.` : 'Built. You can now add these records in the chat. Nothing else was waiting with values to add.'});
        render(); refresh();
      } catch (err) { b.disabled = false; notify(err.message, true); }
      return;
    }
    if (a === 'cx-open-drafts') { await openSession(b.dataset.id); return; }
    if (a === 'cx-details') { state.cxSheet = await api('/api/tickets/' + Number(b.dataset.id)); render(); return; }
    if (a === 'cx-sheet-close') { state.cxSheet = null; render(); return; }
    if (a === 'cx-undo') {
      if (!await askConfirm('Undo this save? The history will keep a record of the change.')) return;
      const undo=await api(`/api/tickets/${Number(b.dataset.id)}/reverse`, {method: 'POST', body: JSON.stringify({reason: 'Undone from the chat after saving'})});
      notify('Change request #'+undo.ticket_id+' opened. Review it to undo this save.');
      await reloadCard();
      render(); refresh();
    }
  } catch (err) { notify(err.message, true); }
}, true);

document.addEventListener('submit', async e => {
  const form = e.target;
  if (form.classList?.contains('cx-feedback-form')) {
    e.preventDefault(); e.stopImmediatePropagation();
    const message = state.messages[Number(form.dataset.i)];
    if (!message?.feedback) return;
    try {
      await cxSaveFeedback(message, message.feedback.rating, new FormData(form).get('reason'));
      state.feedbackFor = null;
      state.keepScroll = true;
      render();
      notify('Feedback saved.');
    } catch (err) { notify(err.message, true); }
    return;
  }
  if (form.classList?.contains('cx-bq')) {
    e.preventDefault(); e.stopImmediatePropagation();
    const answers = {}; for (const [k, v] of new FormData(form)) if (String(v).trim()) answers[k] = String(v).trim();
    if (!Object.keys(answers).length) { notify('Answer at least one question', true); return; }
    try {
      await api(`/api/new-types/${Number(form.dataset.id)}/answers`, {method: 'POST', body: JSON.stringify({answers})});
      state.answeringBuild = null; await reloadCard(); state.keepScroll = true; render(); notify('Thanks. The proposed record was updated.');
    } catch (err) { notify(err.message, true); }
    return;
  }
  if (form.classList?.contains('cx-missing')) {
    e.preventDefault(); e.stopImmediatePropagation();
    const card = [...state.messages].reverse().find(m => m.card && Number(m.card.id) === Number(form.dataset.ticket))?.card;
    if (!card) return;
    const changes = new Map();
    for (const [name, raw] of new FormData(form).entries()) {
      const m = /^m__(\d+)__(.+)$/.exec(name);
      if (!m || String(raw).trim() === '') continue;                    // left empty: it stays missing
      const item = card.items.find(i => i.id === Number(m[1]));
      if (!item) continue;
      const got = cxCoerce(item, m[2], raw);
      if (got.error) { const label = (item.fields || []).find(x => x.key === m[2])?.label || m[2]; notify(label + ': ' + got.error, true); return; }
      const entry = changes.get(item.id) || {item, after: item.after};
      entry.after = cxAfterWith(entry.after, m[2], got.value);
      changes.set(item.id, entry);
    }
    if (!changes.size) { notify('Fill in at least one detail, or leave them for later.', true); return; }
    const sc = $('chatMessages')?.scrollTop;
    try {
      for (const {item, after} of changes.values()) await api('/api/tickets/items/' + item.id, {method: 'PATCH', body: JSON.stringify({after, note: ''})});
    } catch (err) { notify(err.message, true); }
    try { await reloadCard(); } catch (err) { /* the card refreshes on the next message */ }
    render(); if (sc != null && $('chatMessages')) $('chatMessages').scrollTop = sc;
    return;
  }
  if (form.classList?.contains('cx-edit')) {
    e.preventDefault(); e.stopImmediatePropagation();
    const itemId = Number(form.dataset.item), field = form.dataset.field;
    const card = [...state.messages].reverse().find(m => m.card?.items?.some(i => i.id === itemId))?.card;
    const item = card?.items.find(i => i.id === itemId);
    if (!item) return;
    const raw = new FormData(form).get('value');
    const got = cxCoerce(item, field, raw);
    if (got.error) { notify(got.error, true); return; }
    const after = cxAfterWith(item.after, field, got.value);
    try {
      await api('/api/tickets/items/' + itemId, {method: 'PATCH', body: JSON.stringify({after, note: ''})});
      state.editing = null; await reloadCard(); const sc = $('chatMessages')?.scrollTop; render(); if (sc != null && $('chatMessages')) $('chatMessages').scrollTop = sc;
    } catch (err) { notify(err.message, true); }
    return;
  }
  if (form.id === 'chatForm') { e.preventDefault(); e.stopImmediatePropagation(); sendChat($('chatInput').value, null, -1, state.chatRevision); setTimeout(() => $('chatInput')?.focus(), 0); }
}, true);

document.addEventListener('change', e => {
  const key = e.target.dataset?.hextra;
  if (!key) return;
  state.historyExtra = {...(state.historyExtra || {}), [key]: e.target.value};
  cxLoadHistory();
});
document.addEventListener('input', e => {
  if (e.target.id === 'cxVoiceLanguage') {
    state.voiceLanguage = e.target.value;
  } else if (e.target.id === 'chatInput') {
    state.draftText = e.target.value;
    const count = $('cxCount'); if (count) count.textContent = cxCountText(state.draftText);
    const mentions = $('cxMentions'); if (mentions) mentions.innerHTML = cxMentionHtml(state.draftText);
    sizeInput();
    const sendBtn = $('chatSend');
    if (sendBtn) sendBtn.disabled = !cxCanSend();
  } else if (e.target.id === 'cxHistorySearch') {
    state.historyQuery = e.target.value;
    clearTimeout(state.historyTimer);
    state.historyTimer = setTimeout(() => cxLoadHistory(), 220);
  }
});
document.addEventListener('change', e => {
  if (e.target.id === 'chatFiles') {
    cxAddFiles(e.target.files);
    e.target.value = '';
  }
});
document.addEventListener('paste', e => {
  if (e.target?.id !== 'chatInput' || state.user?.role === 'viewer') return;
  const items = [...(e.clipboardData?.items || [])].filter(it => it.kind === 'file' && it.type.startsWith('image/'));
  if (!items.length) return;
  const files = items.map(it => it.getAsFile()).filter(Boolean);
  if (files.length) { e.preventDefault(); cxAddFiles(files); }
});
let cxDragDepth = 0;
document.addEventListener('dragenter', e => {
  if (!cxIsActive() || state.user?.role === 'viewer' || !e.dataTransfer?.types?.includes('Files')) return;
  cxDragDepth++;
  const cx = $('cx');
  if (cx) cx.classList.add('cx-drop-active');
});
document.addEventListener('dragover', e => {
  if (!cxIsActive() || state.user?.role === 'viewer' || !e.dataTransfer?.types?.includes('Files')) return;
  e.preventDefault();
});
document.addEventListener('dragleave', () => {
  if (!cxIsActive() || cxDragDepth <= 0) return;
  cxDragDepth--;
  if (cxDragDepth === 0) { const cx = $('cx'); if (cx) cx.classList.remove('cx-drop-active'); }
});
document.addEventListener('drop', e => {
  if (!cxIsActive() || state.user?.role === 'viewer' || !e.dataTransfer?.files?.length) return;
  e.preventDefault();
  cxDragDepth = 0;
  const cx = $('cx');
  if (cx) cx.classList.remove('cx-drop-active');
  cxAddFiles(e.dataTransfer.files);
});

// Re-apply chat behaviour after every render; restore the open conversation on start.
const _render = render;
render = function () {
  document.body.classList.toggle('chat-mode', state.view === 'assistant');
  _render();
  afterChatRender();
};
const _refresh = refresh;
refresh = async function () {
  await _refresh();
  if (state.user && !state.mustSetup2fa) {
    const session = state.session;
    const [waiting, recordTypes, alerts, brief] = await Promise.allSettled([
      api('/api/waiting'), api('/api/record-types'), api('/api/chat/alerts'),
      state.user.role === 'viewer' ? Promise.resolve(null) : api('/api/my-work/brief'),
    ]);
    if (state.session !== session) return;
    if (waiting.status === 'fulfilled') state.waiting = waiting.value;
    if (recordTypes.status === 'fulfilled') state.recordTypes = recordTypes.value;
    if (alerts.status === 'fulfilled') state.chatAlerts = alerts.value;
    if (brief.status === 'fulfilled' && brief.value) state.myworkBrief = brief.value;
    if (state.view !== 'assistant' || !state.messages.length) render();
  }
  await restoreConversation();
};

document.addEventListener('click', e => {
  if (e.target.closest('#navLogout')) signOut();
  const briefClose = e.target.closest('[data-action="cx-brief-close"]');
  if (briefClose) {
    cxMarkBriefSeen(briefClose.dataset.date);
    render();
    return;
  }
  const briefOpen = e.target.closest('[data-action="cx-brief-open-mywork"]');
  if (briefOpen) {
    cxMarkBriefSeen(briefOpen.dataset.date);
    state.mywork.data = null;
    switchView('mywork');
  }
});

document.addEventListener('keydown', event => {
  const drawer = document.querySelector('.cx-drawer');
  if (!drawer || state.ov) return;
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
  if (event.key === '/' && !typing) { event.preventDefault(); $('cxHistorySearch')?.focus(); return; }
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    if (document.activeElement?.tagName === 'SELECT') return;
    const rows = [...drawer.querySelectorAll('.cx-hrow')];
    if (!rows.length) return;
    event.preventDefault();
    const at = rows.indexOf(document.activeElement) + (event.key === 'ArrowDown' ? 1 : -1);
    rows[Math.max(0, Math.min(rows.length - 1, at))].focus();
    return;
  }
  if (event.key === 'Escape') {
    event.preventDefault();
    drawer.querySelector('[data-action="cx-history-close"]')?.click();
  } else if (event.key === 'Tab') {
    const buttons = [...drawer.querySelectorAll('button:not(:disabled)')];
    const first = buttons[0], last = buttons.at(-1);
    if ((event.shiftKey && document.activeElement === first) || (!event.shiftKey && document.activeElement === last)) {
      event.preventDefault();
      (event.shiftKey ? last : first)?.focus();
    }
  }
});

// J14: desktop shortcuts. Alt+N new chat, Alt+H past chats, Alt+Enter approves the draft that has focus.
function cxShortcut(e, typing, inDraft) {
  if (!e.altKey || e.ctrlKey || e.metaKey || typing) return null;   // Ctrl+Alt is AltGr: it types characters
  if (e.code === 'KeyN') return 'new';
  if (e.code === 'KeyH') return 'history';
  return e.code === 'Enter' && inDraft ? 'approve' : null;
}
document.addEventListener('keydown', e => {
  if (!cxIsActive() || state.ov) return;
  const at = document.activeElement;
  const card = at?.closest?.('.cx-card.is-draft');
  const what = cxShortcut(e, /^(INPUT|TEXTAREA|SELECT)$/.test(at?.tagName || ''), Boolean(card));
  if (!what) return;
  e.preventDefault();
  if (what === 'approve') card.querySelector('[data-action="cx-approve"]')?.click();
  else document.querySelector(what === 'new' ? '[data-action="new-conversation"]' : '[data-action="cx-history"]')?.click();
});

// Section B, defect 89: Escape cancels an open field edit and returns focus to that field.
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || !state.editing) return;
  const { item, field } = state.editing;
  state.editing = null;
  render();
  document.querySelector(`[data-action="cx-edit"][data-item="${Number(item)}"][data-field="${CSS.escape(String(field))}"]`)?.focus();
});

// Section B, defect 28: a date in the past is flagged on its field, and can still be saved.
document.addEventListener('change', e => {
  const input = e.target;
  if (!input || input.type !== 'date' || !input.closest('.cx-missing, .cx-edit')) return;
  input.parentElement?.querySelector('.cx-past-warning')?.remove();
  if (input.value && input.value < new Date().toISOString().slice(0, 10)) {
    const note = document.createElement('span');
    note.className = 'cx-past-warning muted';
    note.textContent = 'That date is in the past. You can still save it.';
    input.insertAdjacentElement('afterend', note);
  }
});

// Section B, defects 63 and 64: company set-up is reached from the chat with one button, not by typing a reply.
document.addEventListener('click', e => {
  const b = e.target.closest('[data-action="cx-setup-company"]');
  if (!b) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  if (typeof isAdmin === 'function' && !isAdmin()) { notify('Ask the owner to set up the company first.', true); return; }
  switchView('ledger');
  document.querySelector('[data-u="setup-finance"]')?.click();
}, true);

// P21: tap a photo to see it full screen
document.addEventListener('click', e => {
  const link = e.target.closest('.cx-card .approval-files a');
  const image = link?.querySelector('img');
  if (!image) return;
  e.preventDefault();
  const view = document.createElement('dialog');
  view.className = 'cx-photo-view';
  const large = document.createElement('img');
  large.src = link.getAttribute('href'); large.alt = image.alt;
  const close = document.createElement('button');
  close.type = 'button'; close.className = 'btn btn-secondary'; close.textContent = 'Close';
  close.addEventListener('click', () => view.close());
  view.addEventListener('close', () => view.remove());
  view.append(close, large);
  document.body.appendChild(view);
  view.showModal();
});
// P22: scrolling down hides the chat's top bar on phones; scrolling up brings it back
let cxLastScroll = 0;
document.addEventListener('scroll', e => {
  if (e.target?.id !== 'chatMessages') return;
  const at = e.target.scrollTop;
  if (Math.abs(at - cxLastScroll) < 12) return;
  document.body.classList.toggle('cx-bar-away', at > cxLastScroll && at > 80);
  cxLastScroll = at;
}, true);
