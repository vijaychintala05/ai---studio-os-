'use strict';
/* StudioOS v0.9.0 conversational chat (decision lines, build requests and record types added).
   Originally v0.8.0 conversational chat. Loaded after app.js; replaces the old
   assistant() and sendChat(). The chat is the landing page. Nothing here saves
   business data by itself: drafts become records only through "Approve and save"
   (a full ticket approval and atomic commit on the server). */

Object.assign(state, {view: 'assistant', thinking: false, thinkingText: '', editing: null, attachments: [], historyOpen: false, sessions: [], sessionsLoading: false, historyQuery: '', historyFilter: 'all', draggingFiles: false, cxPendingFileReminder: false, mentions: [], cxFollow: true});

const CX_SAMPLES = [
  {label: 'Log an expense', hint: 'Amount, supplier and project', icon: 'payment', form: 'expense', roles: ['admin', 'manager', 'accounts']},
  {label: 'Add a task', hint: 'Assign a teammate and due date', icon: 'task', form: 'task', roles: ['admin', 'manager', 'architect']},
  {label: 'Personal task', hint: 'Quick reminder just for you', icon: 'task', form: 'personal_task', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts']},
  {label: 'Site update', hint: 'What happened on site today', icon: 'visit', form: 'site_update', roles: ['admin', 'manager', 'site_engineer']},
  {label: 'Show all projects', hint: 'Browse active studio projects', icon: 'projects', send: 'Show all projects', roles: ['viewer']},
  {label: "What's pending?", hint: 'See open tasks and approvals', icon: 'overdue', send: "What's pending?"},
  {label: 'Budget summary', hint: 'Totals across your projects', icon: 'books', send: 'Show the budget summary', roles: ['admin', 'manager', 'accounts']},
];
const CX_MARK = '<span class="cx-five" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>';
function cxIcon(name, size = 18, fallback = '') {
  return typeof icon === 'function' ? (icon(name, size) || fallback) : fallback;
}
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
    for (const match of value.matchAll(/`([^`]+)`|\*\*([^*]+)\*\*|(^|[^\w*])\*([^\s*](?:[^*]*[^\s*])?)\*(?![\w*])/g)) {
      const before = match[3] || '';
      parent.append(value.slice(offset, match.index) + before);
      if (match[1]) make('code', parent, 'cx-code').textContent = match[1];
      else make(match[2] ? 'strong' : 'em', parent).textContent = match[2] || match[4];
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

  // Open lists, outermost first: {indent, tag, node, item}. A deeper indent opens a list inside the last item.
  let lists = [];
  const listLine = /^(\s*)(?:([-•*])|(\d+)[.)])\s+(\S.*)$/;
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i], line = raw.trim();
    if (/^```/.test(line)) {
      const code = [];
      while (++i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i]);
      make('code', make('pre', content, 'cx-pre')).textContent = code.join('\n');
      lists = [];
      continue;
    }
    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(line)) { make('hr', content); lists = []; continue; }
    const item = listLine.exec(raw);
    if (item) {
      const indent = item[1].replace(/\t/g, '    ').length, tag = item[2] ? 'ul' : 'ol';
      while (lists.length && (lists.at(-1).indent > indent || (lists.at(-1).indent === indent && lists.at(-1).tag !== tag))) lists.pop();
      let open = lists.at(-1);
      if (!open || open.indent < indent) {
        open = {indent, tag, node: make(tag, open ? open.item : content)};
        if (item[3]) open.node.start = Number(item[3]);
        lists.push(open);
      }
      open.item = make('li', open.node);
      inline(open.item, item[4].trim());
      continue;
    }
    if (!line) {                       // a blank line between two items does not end their list
      const next = lines.slice(i + 1).find(x => x.trim());
      if (!next || !listLine.test(next)) lists = [];
      continue;
    }
    if (lists.length && /^\s{2,}/.test(raw) && !tableRow.test(line)) { inline(make('p', lists.at(-1).item), line); continue; }
    lists = [];
    if (tableRow.test(line) && separator.test(lines[i + 1]?.trim() || '')) {
      const wrap = make('div', content, 'cx-table-wrap');
      const table = make('table', wrap, 'cx-table');
      addRow(make('thead', table), 'th', cells(line));
      const body = make('tbody', table);
      i++;
      while (tableRow.test(lines[i + 1]?.trim() || '')) addRow(body, 'td', cells(lines[++i].trim()));
      continue;
    }
    const heading = /^#{1,6}\s+(.+)$/.exec(line), quote = /^>\s?(.*)$/.exec(line);
    if (heading) inline(make('div', content, 'cx-h'), heading[1]);
    else if (quote) inline(make('blockquote', content), quote[1]);
    else inline(make('p', content), line);
  }
  return content;
}
// A reply that is still arriving can end in the middle of a table, a bold word or a code block. This is the part that can be shown.
function cxHalfWritten(text) {
  const lines = String(text ?? '').split('\n');
  if (lines.filter(line => /^\s*```/.test(line)).length % 2) return lines.join('\n') + '\n```';
  let first = lines.length;
  while (first > 0 && /^\s*\|/.test(lines[first - 1])) first--;
  if (first < lines.length) {
    if (!/\|\s*$/.test(lines.at(-1))) lines.pop();                                   // a row still being written
    if (!/^\s*\|[\s:|-]+\|\s*$/.test(lines[first + 1] || '')) lines.length = first;    // the heading row alone is not a table yet
    return lines.join('\n');
  }
  let last = lines.pop().replace(/\*+$/, '').replace(/^\s*(?:#{1,6}|[-•*>]|\d+[.)])\s*$/, '');
  if ((last.match(/\*\*/g) || []).length % 2) last += '**';
  if ((last.match(/`/g) || []).length % 2) last += '`';
  return [...lines, last].join('\n');
}
function cxFilterSessions(sessions, query, filter) {
  const q = String(query || '').trim().toLowerCase();
  return (Array.isArray(sessions) ? sessions : []).filter(s => {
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
const greeting = () => studioGreeting();   // one greeting for the whole app (app.js)
function cleanStored(text) { return String(text || '').split('\nPROPOSED ACTION:')[0]; }
function cxOpenDraft() {
  const last = [...state.messages].reverse().find(m => m.role === 'assistant');
  const card = last?.card;                                    // only while the draft is the newest thing said
  return card && !['committed', 'reversed'].includes(card.status) && (card.items || []).some(it => it.status === 'pending') ? card : null;
}
function cxCanSend() { return !state.thinking && (Boolean(String(state.draftText || '').trim()) || state.attachments.length > 0); }

// Keep only unsent text and a boolean attachment reminder. File bytes and File objects stay in memory.
function cxComposerContext() {
  try {
    let tab = sessionStorage.getItem('studioos-chat-tab');
    if (!tab) { tab = (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`); sessionStorage.setItem('studioos-chat-tab', tab); }
    return {tab, sessionId: state.sessionId || 'new', projectId: state.scope?.project_id || 'all'};
  } catch (_) { return null; }
}
function cxComposerKey() {
  if (!state.user?.username) return '';
  const context = cxComposerContext();
  if (!context) return '';
  return `studioos-chat-composer:${JSON.stringify([state.user.username, context.tab, context.sessionId, context.projectId])}`;
}
function cxStoreComposer() {
  const key = cxComposerKey();
  if (!key) return;
  try {
    const text = String(state.draftText || '');
    const hasFile = !!state.cxPendingFileReminder || state.attachments.length > 0;
    if (!text && !hasFile) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, JSON.stringify({text, attachmentPending: hasFile, ...(state.mentions?.length ? {mentions: state.mentions} : {})}));
  } catch (_) {}
}
function cxRestoreComposer() {
  const key = cxComposerKey();
  if (!key) return;
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
    if (!saved || typeof saved !== 'object') return;
    state.draftText = typeof saved.text === 'string' ? saved.text : '';
    state.cxPendingFileReminder = saved.attachmentPending === true;
    state.mentions = Array.isArray(saved.mentions) ? saved.mentions.filter(m => m && typeof m.label === 'string' && Number.isSafeInteger(m.id)) : [];
  } catch (_) {}
}
function cxForgetComposer() {
  const key = cxComposerKey();
  if (key) try { sessionStorage.removeItem(key); } catch (_) {}
  state.cxPendingFileReminder = false;
}
// The first answer gives a new conversation its number. What was typed meanwhile moves with it.
function cxUseSession(id) {
  if (id && id !== state.sessionId) {
    const waiting = state.cxPendingFileReminder;
    cxForgetComposer();
    state.cxPendingFileReminder = waiting;
    state.sessionId = id;
    cxStoreComposer();
  }
  try { sessionStorage.setItem('studioos-chat-id', state.sessionId); } catch (e) {}
}

/* A conversation left alone this long is over: coming back to Sensy opens a new one. The old one stays in Past
   conversations. Pure rule (tested with node). */
const CX_QUIET_MINUTES = 30;
function cxConversationOver(lastActive, nowMs, busy) {
  return !busy && Number(lastActive) > 0 && nowMs - Number(lastActive) >= CX_QUIET_MINUTES * 60000;
}
function cxTouch() { try { sessionStorage.setItem('studioos-chat-active', String(Date.now())); } catch (_) {} }
function cxLastActive() { try { return Number(sessionStorage.getItem('studioos-chat-active')) || 0; } catch (_) { return 0; } }
// Anything unfinished keeps the conversation open: an answer on its way, unsent words or files, a draft to decide.
function cxUnfinished() {
  return !!(state.thinking || state.listening || state.editing || String(state.draftText || '').trim() || state.attachments?.length ||
    state.cxPendingFileReminder || cxTurnLoad() || cxThreadContext().drafts.length || state.messages.at(-1)?.build_request || state.messages.at(-1)?.failed);
}
function cxClearConversation() {
  cxForgetComposer(); cxOpeningSession++;
  state.sessionId = ''; state.messages = []; state.draftText = ''; state.mentions = []; state.chatRevision = null;
  cxClearAttachments(); state.historyOpen = false; state.memoryForgotten = false;
  try { sessionStorage.removeItem('studioos-chat-id'); sessionStorage.removeItem('studioos-chat-active'); } catch (_) {}
}
function cxStartNewIfOver(lastActive = cxLastActive()) {
  if (!state.user || !state.sessionId || !state.messages.length || !cxConversationOver(lastActive, Date.now(), cxUnfinished())) return false;
  cxClearConversation();
  return true;
}
// Back in the app after a while, or opening Sensy again from another screen.
document.addEventListener('visibilitychange', () => {
  if (document.hidden || !cxStartNewIfOver() || !cxIsActive()) return;
  render();
  notify('New conversation started. The last one is in Past conversations.');
});
document.addEventListener('click', () => { if (state.user && !cxIsActive()) cxStartNewIfOver(); }, true);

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

/* The question the brief's "Ask about my day" button sends. It must stay a plain question (tests check it against the
   server's read-only rule) so the assistant answers from live data and changes nothing. */
const CX_BRIEF_QUESTION = 'What needs my attention today? Look at my tasks and my leave, and if I may see them, invoices and bills that are overdue or due soon.';

function cxBrief() {
  const b = state.myworkBrief;
  if (!b || !state.user) return '';
  const pref = (state.chatAlerts?.preferences || []).find(p => p.key === 'morning') || null;
  if (!briefShouldShow(cxBriefSeenDate(b.date), b.date, b.hour, pref, state.user.role)) return '';
  const lines = (b.lines || []).map(l => `<li>${esc(l.text)}</li>`).join('');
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
      <button type="button" class="btn btn-secondary btn-sm" data-action="cx-brief-ask" data-date="${esc(b.date)}"${state.thinking ? ' disabled' : ''}>Ask about my day</button>
      <button type="button" class="btn btn-secondary btn-sm" data-action="cx-brief-close" data-date="${esc(b.date)}">Got it</button>
    </div>
  </section>`;
}

/* ------------------------------------------------------------------ view */
function cxChatTitle() {
  const known = state.messages.length && (state.sessions || []).find(s => s.id === state.sessionId);
  return known ? known.title : 'Ask Sensy';
}
function assistant() {
  const msgs = state.messages;
  const lastCardIndex = {};
  msgs.forEach((m, i) => { if (m.card?.id) lastCardIndex[m.card.id] = i; });
  const morningCard = cxBrief();
  const body = msgs.length
    ? morningCard + msgs.map((m, i) => (m.afterSaving && !msgs[i - 1]?.afterSaving ? '<div class="cx-divider"><span>After saving</span></div>' : '') + cxMessage(m, i, lastCardIndex)).join('') + (state.thinking ? cxThinking() : '')
    : (morningCard ? morningCard + cxWelcome(true) : cxWelcome(false));
  const covered = state.historyOpen ? ' inert' : '';
  const listOpen = cxRailOpen();
  return `<div class="cx${state.draggingFiles ? ' cx-drop-active' : ''}${msgs.length ? '' : ' cx-empty'}" id="cx">
    <div class="cx-bar"${covered}>
      <button type="button" class="cx-icon-btn cx-menu-btn" data-action="cx-menu" aria-label="Menu" title="Menu">${cxIcon('menu', 18, '☰')}</button>
      <button type="button" class="cx-icon-btn cx-rail-btn" data-action="cx-rail" aria-expanded="${listOpen}" aria-label="${listOpen ? 'Hide your chats' : 'Show your chats'}" title="${listOpen ? 'Hide your chats' : 'Show your chats'}">${cxIcon('sidebar', 18, '☰')}</button>
      <button type="button" class="cx-icon-btn cx-history-btn" data-action="cx-history" aria-label="Past conversations" title="Past conversations">${cxIcon('history', 18, '')}</button>
      <div class="cx-bar-title" title="${esc(cxChatTitle())}"><span>${esc(cxChatTitle())}</span>${state.settings?.environment === 'test' ? ' <span class="cx-test">TEST COPY</span>' : ''}</div>
      ${cxAlertsButton()}
      <button type="button" class="cx-icon-btn cx-new-btn" data-action="new-conversation" aria-label="New conversation" title="New conversation" ${state.thinking ? 'disabled' : ''}>${cxIcon('newChat', 18, '✎')}<span>New</span></button>
    </div>
    ${cxAlerts()}
    <div class="cx-scroll" id="chatMessages" role="log" aria-label="Conversation" aria-live="polite"${covered}>${body}</div>
    <div class="cx-drop-overlay" aria-hidden="true"><span>Drop photos or PDFs to attach</span></div>
    ${cxComposer()}
    ${state.historyOpen ? cxHistory() : ''}
  </div>`;
}

// The updates button sits in the top bar; what it opens hangs below it.
function cxAlertsButton() {
  if (!state.chatAlerts) return '';
  const {alerts} = state.chatAlerts;
  const label = alerts.length > 1 ? `${alerts.length} updates` : alerts.length === 1 ? alerts[0].title : 'Alert settings';
  return `<button type="button" class="cx-icon-btn cx-alerts-btn${alerts.length ? ' has-news' : ''}" data-action="cx-alerts" aria-expanded="${!!state.alertsOpen}" aria-label="${esc(label)}" title="${esc(label)}">${cxIcon('bell', 18, '')}${alerts.length ? `<span>${esc(label)}</span>` : ''}</button>`;
}

function cxAlerts() {
  if (!state.chatAlerts) return '';
  if (!state.alertsOpen) return '';
  const {alerts, preferences} = state.chatAlerts;
  const buttons = alert => alert.read_only ? '' : `<button type="button" class="cx-link" data-action="cx-alert-preference" data-key="${esc(alert.key)}" data-choice="snooze">Snooze for a day</button>`;
  const cards = alerts.map(alert => `<section class="cx-alert">
    <h3>${esc(alert.title)}</h3><p>${esc(alert.text)}</p>
    <div class="row-actions">${['home', 'tasks', 'books', 'mywork', 'tickets', 'inbox'].includes(alert.view) ? `<button type="button" class="cx-link" data-view="${alert.view}">Open ${alert.view === 'home' ? 'Home' : alert.view === 'tasks' ? 'Tasks' : alert.view === 'mywork' ? 'My work' : alert.view === 'tickets' ? 'Tickets' : alert.view === 'inbox' ? 'Inbox' : 'Books'}</button>` : ''}${buttons(alert)}</div>
  </section>`).join('');
  const settings = preferences.map(pref => {
    const on = pref.enabled && !pref.snoozed;
    return `<div class="cx-alert-pref"><span>${esc(pref.label)}${pref.snoozed ? ' · Snoozed' : ''}</span>
      <button type="button" class="btn btn-secondary btn-sm" data-action="cx-alert-preference"
        aria-label="${on ? 'Turn off' : 'Turn on'} ${esc(pref.label)}"
        data-key="${esc(pref.key)}" data-choice="${on ? 'off' : 'on'}">${on ? 'Turn off' : 'Turn on'}</button></div>`;
  }).join('');
  return `<aside class="cx-alerts" aria-label="Updates"${state.historyOpen ? ' inert' : ''}><div class="cx-alert-list">${cards}${settings}</div></aside>`;
}

/* What to ask first, from what is on the person's plate now. Counts come from the task list this page already holds, so
   they are the same numbers the Tasks screen shows. */
function cxStarters() {
  const out = [];
  const project = state.scope?.project_id ? state.scope.name : '';
  const today = localTodayIso(), closed = closedTaskStatuses();
  const open = (state.tasks || []).filter(t => !closed.includes(t.status) && (!project || Number(t.project_id) === Number(state.scope.project_id)));
  const late = open.filter(t => t.due_date && t.due_date < today);
  const on = project ? ` on ${project}` : '';
  if (project) out.push({label: `How is ${project} doing?`, icon: 'projects'});
  if (late.length) out.push({label: `What is overdue${on}?`, hint: `${late.length} ${late.length === 1 ? 'task is' : 'tasks are'} past the due date`, icon: 'overdue'});
  else out.push({label: 'What needs my attention today?', icon: 'overdue'});
  out.push({label: `What is due in the next 7 days${on}?`, icon: 'calendar'});
  if (roleIn('MONEY_READ_ROLES')) out.push({label: project ? `Show the budget for ${project}` : 'Which invoices are overdue?', icon: 'payment'});
  else out.push({label: 'Show my projects', icon: 'projects'});
  if (!project && isApprover()) out.push({label: 'What is waiting for my approval?', icon: 'inbox'});
  return out.slice(0, 4);
}

function cxWelcome(hideGreeting = false) {
  const isViewer = state.user?.role === 'viewer';
  const projectName = state.scope?.project_id ? state.scope.name : '';
  const first = String(state.user?.display_name || '').trim().split(/\s+/)[0];
  return `<div class="cx-welcome${hideGreeting ? ' cx-welcome-compact' : ''}">${hideGreeting ? '' : `<div class="cx-mark">${CX_MARK}</div>
    <h2>${projectName ? esc(projectName) : esc(greeting()) + (first ? ', ' + esc(first) : '')}</h2>
    <p>${isViewer ? 'Ask about the projects and tasks you can see.' : 'Ask about your work, or say what to record.'} <span class="cx-ai-pill">${isViewer ? 'Read-only access' : 'Nothing is saved until you approve it.'}</span></p>`}
    ${cxReminders()}
    <div class="cx-starters" aria-label="Questions to start with">${cxStarters().map(s => `<button type="button" class="cx-starter" data-action="cx-starter" data-text="${esc(s.label)}"><span class="cx-starter-icon" aria-hidden="true">${cxIcon(s.icon, 18, '')}</span><span class="cx-chip-copy"><span class="cx-chip-title">${esc(s.label)}</span>${s.hint ? `<span class="cx-chip-hint">${esc(s.hint)}</span>` : ''}</span></button>`).join('')}</div>
    <div class="cx-chips cx-quick" aria-label="Quick entries">${cxSamplesForRole().filter(s => s.form).map(s => `<button type="button" class="cx-chip cx-sample-card" data-action="cx-sample" data-i="${CX_SAMPLES.indexOf(s)}" title="${esc(s.hint)}">${cxIcon(s.icon, 16, '')}<span>${esc(s.label)}</span></button>`).join('')}</div></div>`;
}
// The reply as it arrives. #cxLive is filled by cxDrawLive; the finished, checked answer then takes its place.
function cxThinking() {
  const label = state.thinkingText || 'Thinking…';
  return `<div class="cx-msg ai thinking"><div class="cx-body"><div class="cx-ai-label">Sensy</div><div class="cx-text cx-live" id="cxLive" aria-live="off" hidden></div><div class="cx-thinking-row" id="cxThinkingStatus" role="status" aria-label="${esc(label)}">${CX_MARK}<span class="cx-thinking-label">${esc(label)}</span></div></div></div>`;
}

function cxReminders() {
  const w = state.waiting; if (!w || !isApprover()) return '';
  const due = w.reminders || []; const open = (w.requests || []).filter(r => r.state === 'waiting_for_approval');
  if (!open.length) return '';
  return `<button class="cx-reminder${due.length ? ' due' : ''}" data-view="newtypes"><span class="cx-reminder-lead">${due.length ? cxIcon('overdue', 16, '') : ''}${open.length} kind${open.length === 1 ? '' : 's'} of information ${open.length === 1 ? 'is' : 'are'} waiting for a place${due.length ? ` · ${due.length} for over a week` : ''}</span> <span>Open</span></button>`;
}

function cxMessage(m, i, lastCardIndex) {
  if (m.role === 'system') return `<div class="cx-decision" role="note">${esc(m.reply)}</div>`;
  const stamp = m.createdAt ? `<span class="cx-time">${esc(time(m.createdAt))}</span>` : '';
  if (m.role === 'user') {
    const failed = m.failed
      ? `<div class="cx-failed" role="alert"><span>Not sent: ${esc(m.errorText || 'Connection error')}</span><button type="button" class="cx-link" data-action="cx-retry" data-i="${i}">Retry</button><button type="button" class="cx-link" data-action="cx-dismiss-failed" data-i="${i}">Remove</button></div>`
      : '';
    const stopped = m.stopped ? '<div class="cx-meta cx-meta-me cx-stopped" role="status">Reply stopped</div>' : '';
    return `<div class="cx-msg me${m.failed ? ' failed' : ''}"><div class="cx-me-wrap"><div class="cx-bubble"><div data-chat-reply="${i}"></div>${(m.files || []).map(f => `<div class="cx-file">${cxIcon('attach', 14, '')}<span>${esc(f)}</span></div>`).join('')}</div>${stamp ? `<div class="cx-meta cx-meta-me">${stamp}</div>` : ''}${failed}${stopped}</div></div>`;
  }
  const live = m.card && lastCardIndex[m.card.id] === i;
  const card = m.approvalReview ? cxCard(m.approvalReview.preview, [], m.approvalReview) : !m.card ? '' : live ? cxCard(m.card, m.ask) : `<div class="cx-stale">${esc(m.card.items?.[0]?.line || 'Draft')} <span class="muted">· updated below</span></div>`;
  const companyChoices = m.balanceChoices?.length && i === state.messages.length - 1
    ? `<div class="cx-ask-choices" aria-label="Choose company">${m.balanceChoices.map((choice, index) =>
      `<button class="cx-choice" data-action="cx-balance-company" data-index="${index}">${esc(choice.label)}</button>`).join('')}</div>`
    : '';
  const asks = companyChoices || (live && m.ask?.length ? cxAsks(m.ask, m.card) : (!m.card && m.ask?.length ? cxAsks(m.ask, null) : ''));
  const hold = m.build_request ? cxBuildRequest(m.build_request)
    : m.holding_item ? `<div class="cx-note">Kept unchanged in the waiting area. <button class="cx-link" data-action="open-new-type" data-id="${Number(m.holding_item.id)}">Open</button></div>` : '';
  const copyBtn = m.reply && String(m.reply).trim() ? `<button type="button" class="cx-copy-btn" data-action="cx-copy" data-i="${i}" aria-label="Copy reply">${cxIcon('copy', 14, '')}<span>Copy</span></button>` : '';
  const feedback = m.id ? ['up', 'down'].map(rating =>
    `<button type="button" class="cx-copy-btn cx-rate-btn" data-action="cx-rate" data-i="${i}" data-rating="${rating}" aria-label="${rating === 'up' ? 'Helpful' : 'Not helpful'}" aria-pressed="${m.feedback?.rating === rating}">${cxIcon(rating === 'up' ? 'thumbUp' : 'thumbDown', 15, rating === 'up' ? 'Yes' : 'No')}</button>`
  ).join('') : '';
  const previous = state.messages[i - 1];
  const revised = !state.thinking && m.id && previous?.id && previous.role === 'user'
    && i === state.messages.length - 1 && !state.messages.some(entry => entry.card || entry.holding_item || entry.build_request);
  const revisions = revised ? `<button type="button" class="cx-copy-btn" data-action="cx-regenerate" data-i="${i}">${cxIcon('refresh', 14, '')}<span>Regenerate</span></button><button type="button" class="cx-copy-btn" data-action="cx-edit-message" data-i="${i}">${cxIcon('draft', 14, '')}<span>Edit my last message</span></button>` : '';
  const meta = (stamp || copyBtn || feedback || revisions) ? `<div class="cx-meta">${stamp}${copyBtn}${feedback}${revisions}</div>` : '';
  const reason = m.id && state.feedbackFor === m.id ? `<form class="cx-feedback-form" data-i="${i}">
    ${m.feedback?.rating === 'down' ? '<p class="cx-fine">The Admin can now read this question and answer, with client names and amounts hidden.</p>' : ''}
    <label for="cx-feedback-reason">Tell us why (optional)</label>
    <input id="cx-feedback-reason" class="form-input" name="reason" maxlength="300" value="${esc(m.feedback?.reason || '')}">
    <div class="row-actions"><button type="submit" class="btn btn-secondary btn-sm">Save feedback</button>
    <button type="button" class="cx-link" data-action="cx-feedback-close">Done</button></div>
  </form>` : '';
  const suggestions = !state.thinking && i === state.messages.length - 1 && m.suggestions?.length
    ? `<div class="cx-chips cx-follow-ups" aria-label="Suggested questions">${m.suggestions.map((question, index) =>
      `<button type="button" class="cx-chip" data-action="cx-follow-up" data-i="${i}" data-j="${index}">${esc(question)}</button>`
    ).join('')}</div>` : '';
  const next = !state.thinking && i === state.messages.length - 1 && m.next?.length
    ? `<div class="cx-chips cx-follow-ups" aria-label="Next steps">${m.next.map((step, index) =>
      `<button type="button" class="cx-chip" data-action="cx-next" data-i="${i}" data-j="${index}">${esc(step.label)}</button>`).join('')}</div>` : '';
  return `<div class="cx-msg ai${m.error ? ' error' : ''}${m.fresh ? ' cx-msg-new' : ''}${m.partial ? ' partial' : ''}"><div class="cx-body">
    <div class="cx-ai-label">Sensy</div>
    <div class="cx-text" data-i="${i}" data-chat-reply="${i}"></div>
    ${m.partial ? '<p class="cx-fine">You stopped this reply. It was not checked and is not kept in the chat.</p>' : ''}
    <div class="cx-after" data-i="${i}">${asks}${card}${hold}${cxFigures(m.figures)}${cxBlocks(m.blocks)}${m.blocksHidden ? '<p class="cx-block-note">The tables and charts that were here are hidden because your access has changed.</p>' : ''}${cxLinks((m.links || []).filter(l => l.kind !== 'source'))}${cxSources(m)}${(m.drafts || []).map(d => `<button class="btn btn-secondary btn-sm" data-action="cx-open-drafts" data-id="${esc(d.session_id)}">Review ${Number(d.drafted)} drafted ${esc(d.title)}</button>`).join(' ')}</div>${meta}${reason}${suggestions}${next}</div></div>`;
}

// Where an answer came from: records that can be opened, then the lists that were read.
function cxSources(m) {
  if (m.sourcesHidden) return '';
  const links = (m.links || []).filter(l => l.kind === 'source');
  const linked = new Set(links.map(l => l.label));
  const read = [...new Set((m.sources || []).filter(s => typeof s === 'string' && s && !linked.has(s)))];
  const chips = links.map(l => cxLinks([l])).filter(Boolean).concat(read.map(label => `<span class="cx-source">${esc(label)}</span>`));
  if (!chips.length) return '';
  const row = `<div class="cx-sources">${chips.join('')}</div>`;
  return chips.length > 4 ? `<details class="cx-sources-more"><summary>${chips.length} sources</summary>${row}</details>`
    : `<div class="cx-sources-line"><span class="cx-fine">From</span>${row}</div>`;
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
  button.type = 'button';
  button.classList.add('btn', 'btn-secondary', 'btn-sm');
  button.textContent = label;
  button.disabled = component.used === true;
  const send = async value => {
    const session = state.session;
    const response = await api('/api/chat/card-action', {method: 'POST', body: JSON.stringify({
      token: component.token, card_id: component.cardId, action: component.action, value,
    })});
    if (session !== state.session) return;
    component.used = true;
    pushReply(response);
    render();
  };
  button.addEventListener('click', async () => {
    if (button.disabled) return;
    if (component.action !== 'complete') { cxOpenTaskAction(component.action, label, fieldLabel, send); return; }
    button.disabled = true;
    try { await send(''); } catch (error) { notify(error.message, true); button.disabled = false; }
  });
  return button;
}

// A new due date, a new assignee or a comment for one task: asked in a pop-up, then shown on a card to approve.
function cxOpenTaskAction(action, label, fieldLabel, send) {
  const dialog = cxDialog(label, document.body);
  dialog.classList.add('cx-form-panel');
  const form = document.createElement('form');
  const field = document.createElement('label');
  field.className = 'field';
  field.textContent = fieldLabel;
  const input = document.createElement(action === 'comment' ? 'textarea' : 'input');
  if (action !== 'comment') input.type = action === 'due_date' ? 'date' : 'text';
  input.className = 'form-input';
  input.required = true;
  input.maxLength = action === 'comment' ? 1000 : 150;
  field.append(input);
  const status = document.createElement('p');
  status.setAttribute('role', 'alert');
  const ok = document.createElement('button');
  ok.type = 'submit';
  ok.className = 'btn btn-primary';
  ok.textContent = 'OK';
  form.append(field, status, ok);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    event.stopPropagation();
    if (ok.disabled) return;
    ok.disabled = true;
    status.textContent = '';
    try { await send(input.value); dialog.close(); } catch (error) { status.textContent = error.message; ok.disabled = false; }
  });
  dialog.querySelector('section').append(form);
  input.focus();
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
    if (l.kind === 'ticket' && Number.isSafeInteger(l.id) && l.id > 0) return `<button type="button" class="btn btn-secondary btn-sm" data-action="open-ticket" data-id="${l.id}">${label}</button>`;
    if (l.kind === 'screen' && /^[a-z]+$/.test(l.view || '')) return `<button type="button" class="btn btn-secondary btn-sm" data-view="${esc(l.view)}">${label}</button>`;
    if (l.kind === 'copy' && ['bill', 'invoice'].includes(l.what) && Number.isInteger(l.id)) return `<button type="button" class="btn btn-secondary btn-sm" data-dp-chat-copy="${esc(l.what)}" data-dp-id="${Number(l.id)}">${label}</button>`;
    if (l.kind === 'pdf' && /^\/api\/[A-Za-z0-9\/._?=&-]+$/.test(l.href || '')) return `<a class="btn btn-secondary btn-sm" href="${esc(l.href)}" target="_blank" rel="noopener">${label}</a>`;
    if (l.kind === 'external' && /^(https:\/\/wa\.me\/|mailto:)/.test(l.href || '')) return `<a class="btn btn-secondary btn-sm" href="${esc(l.href)}" target="_blank" rel="noopener">${label}</a>`;
    return '';
  }).filter(Boolean);
  return ok.length ? `<div class="cx-links row-actions">${ok.join(' ')}</div>` : '';
}

// One tap settles one detail of the draft ("Yesterday"); the card then shows it. Nothing is saved until it is approved.
async function cxTapAnswer(ask, choice, button) {
  if (state.thinking) return;
  const session = state.session, thread = state.sessionId;
  const current = () => session === state.session && thread === state.sessionId;
  const buttons = [...button.closest('.cx-ask-choices').querySelectorAll('button')];
  buttons.forEach(b => { b.disabled = true; });
  try {
    const said = await api('/api/chat/answer', {method: 'POST', body: JSON.stringify({session_id: thread, item_id: ask.item_id, field: ask.field, value: choice.value, label: choice.label, also: ask.also || []})});
    if (!current()) return;
    const message = state.messages.find(m => m.ask?.includes(ask));
    if (message && said.reply) message.reply = said.reply;       // the words above the card describe the draft as it is now
    await reloadCard();
    if (!current()) return;
    state.keepScroll = true;
    render();
  } catch (error) {
    buttons.forEach(b => { b.disabled = false; });
    if (current()) notify(error.message, true);
  }
}

function cxAsks(allAsks, card) {
  const editable = card && !['committed', 'reversed'].includes(card.status);
  const asks = cxVisibleAsks(allAsks, card);
  if (!asks.length) return '';
  return `<div class="cx-asks">${asks.map(a => `<div class="cx-ask"><div class="cx-ask-q">${esc(a.text)}</div>${
    a.choices?.length ? `<div class="cx-ask-choices">${a.choices.map((c, j) => `<button class="cx-choice" ${editable || !a.field ? '' : 'disabled'} data-action="cx-answer" data-ask="${esc(a.id)}" data-j="${j}">${esc(c.label)}</button>`).join('')}</div>`
    : /^Set up the company/i.test(a.text)   // Section B, defect 64: a set-up question gets a button, not a reply prompt
      ? `<button class="btn btn-secondary btn-sm" type="button" data-view="ledger">Set up company</button>`
      : `<button class="cx-link" data-action="cx-reply-hint">Type your answer below</button>`}</div>`).join('')}</div>`;
}

// The questions about a new kind of record, in their own pop-up form.
function cxOpenBuildQuestions(requestId) {
  const request = [...state.messages].reverse().find(m => m.build_request?.request_id === requestId)?.build_request;
  if (!request?.unanswered_questions?.length) return;
  const dialog = cxDialog('Answer questions', document.body);
  dialog.classList.add('cx-form-panel');
  const section = dialog.querySelector('section');
  section.innerHTML = `<form><div class="form-grid">${request.unanswered_questions.map((q, j) =>
    `<div class="field"><label for="bq-${j}">${esc(q.text)}</label><textarea class="form-input" id="bq-${j}" name="${esc(q.id)}" rows="2" maxlength="600"></textarea></div>`).join('')}</div>
    <p class="notice fail" role="alert" hidden></p>
    <div class="cx-actions"><button class="btn btn-primary" type="submit">OK</button><button class="btn btn-secondary" type="button" data-cx-close>Cancel</button></div></form>`;
  const form = section.querySelector('form'), ok = form.querySelector('[type="submit"]'), problem = form.querySelector('[role="alert"]');
  form.querySelector('[data-cx-close]').onclick = () => dialog.close();
  form.addEventListener('submit', async event => {
    event.preventDefault();
    event.stopPropagation();
    if (ok.disabled) return;
    const answers = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, String(v).trim()]).filter(([, v]) => v));
    if (!Object.keys(answers).length) { problem.textContent = 'Answer at least one question.'; problem.hidden = false; return; }
    ok.disabled = true;
    try {
      await api(`/api/new-types/${Number(requestId)}/answers`, {method: 'POST', body: JSON.stringify({answers})});
    } catch (error) { problem.textContent = error.message; problem.hidden = false; ok.disabled = false; return; }
    dialog.close();
    await reloadCard().catch(() => null);
    state.keepScroll = true;
    render();
    notify('Thanks. The proposed record was updated.');
  });
  form.querySelector('textarea').focus();
}

function cxBuildRequest(r) {
  const states = {waiting_for_approval: ['Waiting for a place', 'draft'], built: ['Built ✓', 'ok'], retired: ['Undone', ''], rejected: ['Not built', ''], kept: ['Kept as a note', '']};
  const [label, cls] = states[r.state] || [r.state, ''];
  const sample = (r.samples || [])[0];
  const preview = (r.fields || []).map(f => `<div class="cx-bfield"><span class="cx-f-label">${esc(f.label)}${f.required && f.required !== 'optional' ? ' <em>' + esc({draft: 'needed to save', approve: 'needed', close: 'needed to close'}[f.required] || '') + '</em>' : ''}</span><span class="cx-f-value">${esc(sample?.values?.[f.name] ?? '—')}</span></div>`).join('');
  const qs = r.unanswered_questions || [];
  let actions = '';
  if (r.state === 'waiting_for_approval') {
    actions = `<div class="cx-actions">${isAdmin() ? `<button class="btn btn-primary" data-action="cx-build-approve" data-id="${Number(r.request_id)}">Approve build</button>` : ''}${qs.length ? `<button class="btn btn-secondary" data-action="cx-build-answer" data-id="${Number(r.request_id)}">Answer questions (${qs.length})</button>` : ''}<button class="btn btn-secondary" data-action="cx-build-keep">Keep waiting</button>${isAdmin() ? `<button class="btn btn-danger btn-sm" data-action="cx-build-reject" data-id="${Number(r.request_id)}">Reject</button>` : ''}</div>
      ${isAdmin() ? '' : '<div class="cx-fine">The Admin approves new kinds of records.</div>'}`;
  } else if (r.state === 'built') {
    actions = `<div class="cx-fine">${r.added} added · ${r.drafted} drafted for approval · ${r.waiting} still waiting</div>`;
  }
  return `<section class="cx-card cx-build" aria-label="New kind of record"><div class="cx-card-head"><span class="cx-state ${cls}">${esc(label)}</span><span class="muted">Request #${Number(r.request_id)}</span></div>
    <div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(String(r.title || '').replace(/^./, c => c.toUpperCase()))}</span></div>
    ${r.purpose ? `<p class="cx-bp"><strong>Why:</strong> ${esc(r.purpose)}</p>` : ''}
    <p class="cx-bp"><strong>Waiting:</strong> ${esc(r.why_needed)}${r.oldest_days ? ` Oldest ${r.oldest_days} day${r.oldest_days === 1 ? '' : 's'}.` : ''}</p>
    <div class="cx-bsub">How one record would look${sample ? ' (filled from a waiting entry)' : ''}</div><div class="cx-fields">${preview}</div>
    <p class="cx-bp muted">${esc(r.impact)}</p></div>${actions}</section>`;
}

// --- pure card helpers (no page and no network: the tests run this block directly with node)
// Turn what a person typed into the value the server stores (rupees become paise, numbers become numbers). Used by the
// pop-up form for every kind of draft.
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
  if (!shown.type && shown.choices?.length) {                    // a choice whose value is a number or yes/no (a GST rate, an item)
    const picked = shown.choices.find(choice => String(choice.value) === text);
    if (picked && typeof picked.value !== 'string') value = picked.value;
  }
  if ((field === 'parent_id' || field.startsWith('accounts.')) && /^\d+$/.test(text)) value = Number(raw);
  if (field === 'slots.gst_rate' && text.trim() !== '') value = Number(text.replace('%', ''));
  return {value};
}

// The draft's values with one field changed ("group.name" changes a value inside a group; "lines.2.item_id" changes one
// value on the third row of a list, such as a bill line).
function cxAfterWith(after, field, value) {
  const dot = field.indexOf('.');
  if (dot < 0) return {...after, [field]: value};
  const group = field.slice(0, dot), sub = field.slice(dot + 1);
  const row = /^(\d+)\.(.+)$/.exec(sub);
  if (row && Array.isArray(after[group])) {
    const rows = after[group].slice(), n = Number(row[1]);
    if (n < rows.length) rows[n] = {...rows[n], [row[2]]: value};
    return {...after, [group]: rows};
  }
  return {...after, [group]: {...(after[group] || {}), [sub]: value}};
}

// Every detail of one draft that its pop-up form shows, in the form's own order: the fields the firm's normal form has
// (``layout``, from the shared field list), then what the draft already holds, then anything the assistant still asks.
// References the server keeps for itself (request keys, record ids) are never shown.
const CX_FORM_HIDDEN = /(^|_)(request_key|idempotency_key|digest|version|workflow_key)$/;
function cxFormFields(item, layout = [], asks = []) {
  const held = new Map((item.fields || []).map(f => [f.key, f]));
  const out = [], used = new Set();
  const add = field => { if (!used.has(field.key)) { used.add(field.key); out.push(field); } };
  const empty = f => f.raw == null || f.raw === '' || f.marker === 'missing' || f.marker === 'invalid';
  const personal = item.after?.task_type === 'personal';                     // a personal task has no project
  for (const row of layout) {
    const f = held.get(row.key), custom = row.key.startsWith('custom.') ? item.after?.custom?.[row.key.slice(7)] : undefined;
    if (f?.locked) continue;
    const raw = f ? f.raw : custom ?? item.after?.[row.key] ?? null;
    add({...f, ...row, raw, required: Boolean(row.required) && !(personal && row.key === 'project'),
      marker: f?.marker || (raw == null || raw === '' ? 'missing' : 'sourced')});
  }
  for (const f of cxDraftFieldChoices(item)) {
    if (CX_FORM_HIDDEN.test(f.key)) continue;
    if (f.raw && typeof f.raw === 'object' && !item.graph) continue;          // lists and groups are changed in the change request
    if (/(^|_)id$/.test(f.key) && !f.key.includes('.') && f.type !== 'project' && f.key !== 'cost_id' && !Array.isArray(f.choices)) continue;
    add(f);
  }
  // A list with nothing in it yet (no company set up, for example) is shown greyed out, so the gap is not a mystery.
  for (const f of item.fields || []) if (f.locked && f.type === 'record_id' && empty(f)) add({...f, choices: []});
  for (const a of asks || []) {
    if (!a.field || a.item_id !== item.id) continue;
    const known = out.find(f => f.key === a.field);
    if (known) { known.asked = true; continue; }
    if (held.get(a.field)?.locked) continue;
    add({key: a.field, label: a.text, raw: null, marker: 'missing', asked: true, choices: a.choices?.length ? a.choices : undefined});
  }
  return out.map(f => ({...f, blank: empty(f)}));
}

// What the card says is still to fill in. ``must``: approval cannot work without it; ``other``: worth a look first.
function cxStillNeeded(fields) {
  const blank = fields.filter(f => f.blank && !f.locked);
  return {must: blank.filter(f => f.required === true || f.needed === true).map(f => f.label),
    other: blank.filter(f => f.required === undefined && !f.needed && f.marker === 'missing').map(f => f.label)};
}

// A draft that could not be saved as it stands: the card offers its form, and Approve only once this is settled.
function cxNotReady(item) {
  return item.status === 'pending' && (item.not_ready === true || Boolean(item.problems?.length));
}

// The draft's values after the form: only what the person changed. An emptied box clears the value.
function cxFormChanges(item, fields, before, now) {
  let after = item.after || {};
  for (const f of fields) {
    const raw = now[f.key];
    if (raw === undefined || raw === before[f.key]) continue;
    let value;
    if (String(raw).trim() === '') {
      const typed = f.type || f.choices || (f.key.includes('.') && !f.key.startsWith('custom.')) || /(_paise|_id|_bps|_days|_included|^progress)$/.test(f.key);
      value = typed ? null : '';
    } else {
      const got = cxCoerce({...item, fields}, f.key, raw);
      if (got.error) return {error: `${f.label}: ${got.error}`, key: f.key};
      value = f.key.endsWith('_days') ? Number(got.value) : got.value;
    }
    after = cxAfterWith(after, f.key, value);
  }
  const changes = Object.fromEntries(Object.entries(after).filter(([key, value]) => (item.after || {})[key] !== value));
  return {after, changes};
}

// Questions about a draft's details are answered in its form, so the chat does not ask them a second time.
const CX_FORM_ASKS_ALL = new Set(['finance_expense', 'finance_po', 'finance_payment', 'finance_direct_bill_payment']);   // their questions are the form's own blanks
function cxVisibleAsks(asks, card) {
  const pending = (card?.items || []).filter(item => item.status === 'pending');
  const formOnly = pending.some(item => CX_FORM_ASKS_ALL.has(item.item_type));
  return (asks || []).filter(a => {
    if (!card || a.tap) return true;                 // one tap settles it, so it stays on the card
    if (a.field && a.item_id) return false;
    if (/^Set up the company/i.test(a.text) || a.id === 'is_this_a_new_payment') return true;
    return !formOnly;
  });
}
// A "MISSING: field" flag repeats a detail the card already shows as missing: leave it out.
function cxRedundantMissing(flag, item) {
  if (/^MISSING required:/i.test(String(flag))) return true;      // the card already lists what is still needed
  const m = /^MISSING:\s*(.+)$/i.exec(String(flag));
  if (!m) return false;
  return m[1].split(/[,\s]+/).filter(Boolean).every(key => (item.fields || []).some(f => f.key === key && f.marker === 'missing'));
}
// Reminders that never stop an approval. Everything else, including any warning not known here, stays prominent.
const CX_MINOR_FLAG = /^(No receipt attached|Reminder: No approved budget|date[_ ]interpretation[_ ]shown)/i;
function cxSplitFlags(flags) {
  const minor = flags.filter(flag => CX_MINOR_FLAG.test(flag));
  return {major: flags.filter(flag => !CX_MINOR_FLAG.test(flag)), minor};
}
const CX_ALERT_FLAG = /below zero|possible_duplicate|near_match|unusually_high/i;
// The amount, what for, who and where, on one line: the draft's own summary without its title.
function cxHeadline(item) {
  const shown = key => (item.fields || []).find(f => f.key === key && f.raw != null && f.raw !== '')?.display;
  if (item.item_type === 'finance_text_entry' && shown('slots.amount')) {      // plain words here; the books lines are in their own table
    return [...new Set(['slots.amount', 'slots.item', 'slots.from_party', 'slots.to_party', 'project_id'].map(shown).filter(Boolean))].join(' · ');
  }
  return String(item.line || '').split(' · ').slice(1).join(' · ');
}

// What usually comes next after saving one entry from the chat.
const CX_NEXT_FORMS = {finance_expense: ['expense', 'Add another expense'], create_task: ['task', 'Add another task'], site_update: ['site_update', 'Add another site update']};
function cxNextSteps(items, projects) {
  const done = (items || []).filter(item => item.status !== 'rejected');
  if (done.length !== 1) return [];
  const [item] = done, after = item.after || {}, steps = [];
  const project = (projects || []).find(p => after.project_id ? p.id === after.project_id : Boolean(after.project) && (p.id === after.project || p.name === after.project));
  const form = after.task_type === 'personal' ? ['personal_task', 'Add another personal task'] : CX_NEXT_FORMS[item.item_type];
  if (form) steps.push({form: form[0], label: form[1], project_id: project?.id || null});
  if (project) steps.push({open: project.id, label: 'Open ' + project.name});
  return steps;
}
// --- end pure card helpers

// The fields the firm's normal form has for this kind of draft: tasks and projects from the shared field list (forms.js),
// clients and suppliers from their own form (books.js).
function cxFormLayout(item) {
  const type = typeof FORM_TICKETS === 'object' ? FORM_TICKETS[item.item_type] : null;
  if (type) {
    return createFields(type).map(field => ({key: ticketFieldKey(field), label: field.label, required: Boolean(field.required),
      more: Boolean(field.extra)}));
  }
  const kind = typeof PARTY_DRAFT_KINDS === 'object' ? PARTY_DRAFT_KINDS[item.item_type] : null;
  if (kind && item.item_type.startsWith('create_')) {
    return partyFields(kind).map(field => ({key: field.name, label: field.label.replace(/ \*$/, ''), required: field.name === 'name',
      more: !['name', 'phone', 'trade'].includes(field.name), party: {...field, kind}}));
  }
  return [];
}
function cxCanOpenForm(item) {
  return item.status === 'pending' && (!item.revision || item.revision.status === 'open');
}
function cxItemForm(item, asks) {
  if (!cxCanOpenForm(item)) return [];
  const personal = item.item_type === 'create_task' && item.after?.task_type === 'personal';   // no project, and its kind is settled
  return cxFormFields(item, cxFormLayout(item), asks).filter(f => !(personal && ['project', 'task_type'].includes(f.key)));
}

// The pop-up form is built from the parts every current form uses (fields.js, compactform.js): what the entry is about
// is written large at the top, short details are chips, and anything less common waits behind "Add detail".
const CX_LEADS = ['title', 'name', 'values.title', 'amount_paise', 'slots.amount', 'note'];
const CX_CHIP_ICONS = [[/project/, 'projects'], [/assignee|manager|owner/, 'me'], [/due_date/, 'overdue'], [/date/, 'calendar'],
  [/vendor|supplier|client|party|payee/, 'vendor'], [/paid|payment|account|bank/, 'payment'], [/bill|invoice/, 'bill'],
  [/categor|location/, 'pin'], [/compan|entity/, 'books']];

function cxFormControl(item, field, id) {
  const name = `name="${esc(field.key)}"`;
  const listed = Array.isArray(field.choices) && !field.choices.length;
  let html;
  if (listed) html = `<select class="form-input" id="${id}" disabled><option>Nothing to choose from yet</option></select>`;
  else if (field.party) html = contactControlHtml(field.party, {[field.key]: field.raw}, id).replace(/name="[^"]*"/, name);
  else html = cxFieldInput(item, field, id).replace(/name="[^"]*"/, name);
  if (field.required && !listed && !/ required[ >]/.test(html)) html = html.replace(name, name + ' required');
  const holder = document.createElement('template');
  holder.innerHTML = html;
  return holder.content.firstElementChild;
}

function cxFormLead(fields) {
  for (const key of CX_LEADS) {
    const field = fields.find(f => f.key === key);
    if (field && !field.choices) return field;
  }
  return null;
}

function cxFormPart(item, field, id, {lead = false, detail = ''} = {}) {
  const control = cxFormControl(item, field, id);
  const label = esc(field.label), star = field.required || field.needed;
  const money = field.type === 'money' || field.key.endsWith('_paise');
  if (control.matches('input, textarea') && control.type !== 'date') {
    // A setAttribute, not a property: the control goes into the page as markup.
    control.setAttribute('placeholder', lead || !control.placeholder || money ? field.label : control.placeholder);
  }
  if (lead) {
    control.classList.add('fc-title');
    if (control.matches('textarea')) control.setAttribute('rows', '1');
    return `<label class="sr-only" for="${id}">${label}</label><div class="fc-name${money ? ' fc-amount' : ''}">${money ? '<span class="fc-rupee" aria-hidden="true">₹</span>' : ''}${control.outerHTML}${star ? '<span class="req-star" aria-hidden="true">*</span>' : ''}</div>`;
  }
  if (control.matches('textarea')) {
    if (detail) return fcFold(detail, field.label, `<label class="sr-only" for="${id}">${label}</label>${control.outerHTML}`);
    control.classList.add('fc-brief');
    control.setAttribute('rows', '1');
    return `<label class="sr-only" for="${id}">${label}</label>${control.outerHTML}`;
  }
  const date = control.type === 'date', select = control.matches('select');
  const tone = field.key === 'priority' ? tpPriorityToneClass(field.raw) : '';
  return fieldChip({id, label: label + (star ? ' <span class="req-star">*</span>' : ''), control: control.outerHTML, detail, tone,
    kind: date ? 'date' : select ? 'select' : 'text', prefix: date || control.disabled, due: field.key === 'due_date', clear: date,
    icon: field.key === 'priority' ? '' : CX_CHIP_ICONS.find(([test]) => test.test(field.key))?.[1] || 'draft'});
}

function cxFormBody(item, fields) {
  const later = field => field.blank && !field.required && !field.asked && !field.near && (field.more || field.marker === 'empty');
  const top = cxFormLead(fields);
  const chips = [], briefs = [], folds = [], tray = [];
  let lead = '';
  fields.forEach((field, index) => {
    const id = 'cx-form-' + index;
    if (field === top) { lead = cxFormPart(item, field, id, {lead: true}); return; }
    const detail = later(field) ? 'cx-' + index : '';
    const html = cxFormPart(item, field, id, {detail});
    (html.includes('class="fchip') ? chips : detail ? folds : briefs).push(html);
    if (detail) tray.push([detail, field.label, 'draft', false]);
  });
  const named = marker => fields.filter(f => f.marker === marker && !f.blank).map(f => f.label);
  const notes = [['AI guess, please check', named('guessed')], ['Same as last time, please check', named('suggested')]]
    .filter(([, labels]) => labels.length).map(([words, labels]) => `${words}: ${labels.join(', ')}.`)
    .concat(fields.filter(f => f.hint).map(f => `${f.label}: ${f.hint}`));
  return `<div class="fc">${lead}${briefs.join('')}<div class="fc-chips">${chips.join('')}</div>
    ${notes.map(text => `<p class="tp-hint">${esc(text)}</p>`).join('')}${folds.join('')}
    ${tray.length ? `<div class="fc-bar"><span class="fc-adds">${fcTrayButton()}</span></div>${fcTray(tray)}` : ''}</div>`;
}

// Bring a detail that is put away in the tray back onto the form, so the person can see what needs correcting.
function cxFormShowDetail(form, control) {
  const part = control.closest('[data-fc-detail]');
  if (!part) return;
  fcOpen.add(part.dataset.fcDetail);
  fcPicked(form, part.dataset.fcDetail, true);
  if (part.classList.contains('fchip')) part.hidden = false; else part.classList.add('is-open');
}

// After a form closes, bring what to press next into view: Approve, or the form still to fill in.
function cxShowNextButton(cardId) {
  const card = document.querySelector(`.cx-card[data-ticket="${Number(cardId)}"]`);
  (card?.querySelector('[data-action="cx-approve"]') || card?.querySelector('.cx-open-form') || card)?.scrollIntoView({block: 'nearest'});
}

// One pop-up form for one draft. OK updates the draft only; the card then shows everything and a person approves it there.
async function cxOpenForm(cardId, itemId) {
  const message = [...state.messages].reverse().find(m => Number(m.card?.id) === cardId);
  const item = message?.card.items.find(row => row.id === itemId);
  if (!item || !cxCanOpenForm(item) || state.thinking) return;
  const session = state.session, thread = state.sessionId;
  const url = item.revision ? '/api/ai/drafts/' + encodeURIComponent(item.revision.id) : '';
  const dialog = cxFormDialog(item.title || 'Draft');
  const section = dialog.querySelector('section');
  const current = () => session === state.session && thread === state.sessionId;
  const active = () => dialog.open && current();
  section.textContent = 'Opening the form…';
  try {
    if (typeof loadCreateFormOptions === 'function') await loadCreateFormOptions().catch(() => null);
    let version;
    if (url) {
      const draft = await api(url);
      if (!active()) return;
      if (!draft.can_edit || draft.ticket_item_id !== itemId || draft.version !== item.revision.version) {
        throw new Error('This draft changed or can no longer be edited. Open the change request to see the latest details.');
      }
      version = draft.version;
    }
    const fields = cxItemForm(item, message.ask);
    if (item.item_type === 'create_project' && !item.fields?.some(f => f.key === 'company_id' && (f.locked || f.choices?.length))) {
      const options = await api('/api/projects/form-options').catch(() => null);
      const choices = (options?.companies || []).map(row => ({value: row.id, label: row.name}));
      const chosen = choices.some(c => c.value === item.after?.company_id) ? item.after.company_id : null;
      const at = fields.findIndex(f => f.key === 'company_id');
      if (at >= 0) fields.splice(at, 1);
      if (choices.length) fields.push({key: 'company_id', label: 'Company', choices, raw: chosen, blank: chosen == null, type: 'record_id'});
    }
    if (!active()) return;
    cxShowForm(dialog, item, fields, active, async got => {
      if (Object.keys(got.changes).length) {
        if (url) await api(url + '/edit', {method: 'POST', body: JSON.stringify({expected_version: version, changes: got.changes})});
        else await api('/api/tickets/items/' + itemId, {method: 'PATCH', body: JSON.stringify({after: got.after, note: ''})});
      }
      return async () => {
        if (!current()) return;
        try { await reloadCard(); }
        catch (_) { if (current()) notify('The details are on the draft. Reopen this conversation to see the latest card.'); return; }
        if (!current()) return;
        state.keepScroll = true;
        render();
        cxShowNextButton(cardId);
      };
    }, url ? async got => {
      // Read the actual current card, not a guessed version or a second edit request.
      const latest = await reloadCard();
      if (!active()) return;
      const row = latest?.card?.id === cardId && latest.card.items.find(r => r.id === itemId);
      if (!row || row.revision?.id !== item.revision.id) throw new Error('Could not find this draft in the conversation. Try checking it again.');
      state.keepScroll = true;
      render();
      const unchanged = row.revision.version === version && JSON.stringify(row.after) === JSON.stringify(item.after) && cxCanOpenForm(row);
      const matches = cxCanOpenForm(row) && Object.entries(got.changes).every(([key, value]) => JSON.stringify(row.after?.[key]) === JSON.stringify(value));
      return unchanged ? 'unchanged' : matches ? 'matches' : 'changed';
    } : null);
  } catch (error) {
    if (active()) section.textContent = error.message;
  }
}

// A shortcut ("Log an expense") opens its form at once. Closing it leaves nothing behind; OK makes the draft and shows its card.
async function cxOpenQuickForm(kind, projectId = state.scope?.project_id) {
  if (state.thinking) return;
  const session = state.session, thread = state.sessionId;
  const label = CX_SAMPLES.find(sample => sample.form === kind)?.label || 'New entry';
  const dialog = cxFormDialog(label);
  const section = dialog.querySelector('section');
  const current = () => session === state.session && thread === state.sessionId;
  const active = () => dialog.open && current();
  const send = body => api('/api/chat/quick-form', {method: 'POST', body: JSON.stringify({kind, ...(projectId ? {project_id: projectId} : {}), ...body})});
  const requestKey = cxNewRequestId();
  section.textContent = 'Opening the form…';
  try {
    if (typeof loadCreateFormOptions === 'function') await loadCreateFormOptions().catch(() => null);
    const {item} = await send({});
    if (!active()) return;
    cxShowForm(dialog, item, cxItemForm(item, []), active, async got => {
      const made = await send({after: got.after, request_key: requestKey});
      return async () => {
        if (!current()) return;
        try { await openSession(made.session_id); }
        catch (_) { notify('The draft is ready. Open it from Chat history or your Inbox.'); return; }
        await refresh();
        if (state.sessionId === made.session_id) cxShowNextButton(made.preview?.id);
      };
    });
  } catch (error) {
    if (active()) section.textContent = error.message;
  }
}

// The form itself. ``save`` sends what the person typed and answers with what to do once the form has closed.
function cxShowForm(dialog, item, fields, active, save, reconcile = null) {
  const section = dialog.querySelector('section');
  if (!fields.length) throw new Error('Open the change request to edit this draft.');
  fcStart();
  section.innerHTML = `<form novalidate><div class="fc-fields">${cxFormBody(item, fields)}</div>
    <p class="notice fail" role="alert" tabindex="-1" hidden></p>
    <p class="cx-fine">OK puts these details on the card. Nothing is saved until you approve it there.</p>
    <div class="modal-actions"><button type="button" class="btn btn-secondary" data-cx-close>Cancel</button><button type="button" class="btn btn-secondary" data-cx-check hidden>Check latest draft</button><button type="submit" class="btn btn-primary">OK</button></div></form>`;
  section.querySelector('form').prepend(dialog.querySelector('.modal-head'));   // one scrolling form, its heading and buttons always in view
  fcMount(dialog);
  const form = section.querySelector('form'), ok = form.querySelector('[type="submit"]'), problem = form.querySelector('[role="alert"]');
  const values = () => Object.fromEntries(new FormData(form));
  const before = values();
  const fail = (text, key) => {
    problem.textContent = text;
    problem.hidden = false;
    const control = key && form.elements.namedItem(key);
    if (control) { cxFormShowDetail(form, control); control.focus(); } else problem.focus();
  };
  const check = form.querySelector('[data-cx-check]'), close = form.querySelector('[data-cx-close]');
  close.onclick = () => dialog.close();
  form.addEventListener('invalid', event => cxFormShowDetail(form, event.target), true);
  form.addEventListener('change', event => {   // the priority chip wears the colour of the priority chosen
    if (event.target.name !== 'priority') return;
    const chip = event.target.closest('.fchip');
    chip.classList.remove(...[...chip.classList].filter(name => name.startsWith('tp-tone-')));
    const tone = tpPriorityToneClass(event.target.value);
    if (tone) chip.classList.add(tone);
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    event.stopPropagation();
    if (!active() || ok.disabled) return;
    problem.hidden = true;
    if (!checkEntryForm(form)) return;   // names what is missing, the way every other form does
    const got = cxFormChanges(item, fields, before, values());
    if (got.error) { fail(got.error, got.key); return; }
    ok.disabled = true;
    let done;
    try { done = await save(got); }
    catch (error) {
      if (!active()) return;
      if (reconcile && (error instanceof TypeError || error.status === 408 || error.status === 409 || error.status >= 500)) {
        fail(error.message + ' Check the latest draft before trying again.');
        check.hidden = false;
        check.onclick = async () => {
          check.disabled = true;
          try {
            const result = await reconcile(got);
            if (!active()) return;
            check.hidden = true;
            if (result === 'unchanged') {
              ok.disabled = false;
              fail('The draft did not change. You can try OK again.');
            } else {
              close.textContent = 'Close and review';
              fail(result === 'matches' ? 'Your submitted details are on the latest draft. Close and review it before approval.'
                : 'The draft changed elsewhere. Your entries are still here. Close and review the latest draft before reapplying any changes.');
            }
          } catch (_) {
            if (active()) fail('Could not check the latest draft. Your entries are still here. Try checking again.');
          } finally { check.disabled = false; }
        };
      } else {
        ok.disabled = false;
        fail(error.message);
      }
      return;
    }
    dialog.close();
    await done();
  });
  form.querySelector('.form-input:not([disabled])')?.focus();
}

const MARK_LABEL = {sourced: 'from your words', answered: 'you answered', edited: 'edited', guessed: 'AI guess, please check', suggested: 'same as last time, please check', missing: 'missing', invalid: 'check this'};
const MARK_SYMBOL = {sourced: '✓', answered: '✓', edited: '✓', guessed: '?', suggested: '?', missing: '!', invalid: '!'};
function cxCard(card, asks, review = null) {
  const reviewStatus = card.review_status || card.status;
  const saved = reviewStatus === 'committed', reversed = reviewStatus === 'reversed', replaced = reviewStatus === 'replaced', rejected = reviewStatus === 'rejected' || replaced;
  const head = saved ? '<span class="cx-state ok">Saved ✓</span>' : reversed ? '<span class="cx-state">Undone</span>' : rejected ? `<span class="cx-state">${replaced ? 'Replaced' : 'Rejected'}</span>` : '<span class="cx-state draft">Draft · not saved</span>';
  const needs = {must: [], other: []};
  const items = card.items.map(item => {
    if (item.status === 'rejected') {
      const swapped = isReplacedItem(item);   // F7: set aside by a newer submission, which is not a refusal
      return `<div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(item.title || 'Proposed change')}</span><span class="tag ${swapped ? 'gray' : 'critical'}">${swapped ? 'Replaced' : 'Rejected'}</span></div>${item.note ? `<p>${swapped ? '' : 'Rejected: '}${esc(item.note)}</p>` : ''}</div>`;
    }
    const decided = item.status !== 'pending' || (item.revision && item.revision.status !== 'open');
    // The card only reports: every filled detail is a plain line, and what is still blank is named once below them.
    const fields = (item.fields || []).filter(f => f.marker !== 'missing' && f.marker !== 'empty' && f.raw !== null && f.raw !== '').map(f => {
      const mark = f.marker || 'guessed';
      return `<div class="cx-field m-${esc(mark)}" title="${esc(f.source ? 'Source: ' + f.source : MARK_LABEL[mark] || '')}">
        <span class="cx-f-label">${esc(f.label)}</span><span class="cx-f-value">${esc(/^\d{4}-\d{2}-\d{2}$/.test(f.display) ? dayText(f.display) : f.display)}</span><span class="cx-f-mark" role="img" aria-label="${esc(MARK_LABEL[mark] || mark)}">${MARK_SYMBOL[mark] || '?'}</span></div>`;
    }).join('');
    const form = saved || reversed || decided || review ? [] : cxItemForm(item, asks);
    const need = cxStillNeeded(form), blanks = [...need.must, ...need.other];
    needs.must.push(...need.must); needs.other.push(...need.other);
    const formButton = form.length ? `${blanks.length ? `<p class="cx-need"><strong>Still to fill in:</strong> ${blanks.map(esc).join(', ')}</p>` : ''}
      <button type="button" class="btn ${blanks.length ? 'btn-primary' : 'btn-secondary'} cx-open-form" data-action="cx-open-form" data-card="${Number(card.id)}" data-item="${Number(item.id)}">${blanks.length ? 'Open form' : 'Change details'}</button>` : '';
    const shownFlags = cxSplitFlags((item.flags || []).filter(fl => !/offline interpreter|requires reapproval/i.test(fl) && !cxRedundantMissing(fl, item) && !(blanks.length && /^(missing[_:]|Check contact: Choose the vendor)/i.test(fl))));
    const flags = shownFlags.major.map(fl => `<div class="cx-flag${CX_ALERT_FLAG.test(fl) ? ' cx-alert' : ''}">${esc(humanFlag(fl))}</div>`).join('');
    const attach = form.length && !blanks.length && item.item_type === 'finance_expense' && !item.revision && shownFlags.minor.some(fl => /^No receipt/i.test(fl))
      ? `<label class="btn btn-secondary btn-sm cx-attach-bill">${cxIcon('attach', 16, '')}<span>Attach the bill</span><input type="file" class="cx-file-input" data-cx-bill="${Number(item.id)}" data-card="${Number(card.id)}" accept="image/jpeg,image/png,image/webp,application/pdf"></label>` : '';
    const minor = shownFlags.minor.length || attach ? `<div class="cx-minor">${shownFlags.minor.map(fl => `<span>${esc(humanFlag(fl))}</span>`).join('')}${attach}</div>` : '';
    const confirm = !saved && !reversed && item.status === 'pending' ? (item.needs_confirmation || []).map(c => `<label class="cx-confirm"><input type="checkbox" name="cx-confirm" value="${esc(c)}" data-ticket="${Number(card.id)}"> ${c === 'duplicate' ? "I checked this isn't already entered" : 'I checked this amount is correct'}</label>`).join('') : '';
    const status = item.status === 'approved' && !saved ? '<span class="tag good">Approved</span>'
      : item.revision ? `<span class="tag">v${Number(item.revision.version)} · ${esc(item.revision.status)}</span>` : '';
    if (saved || reversed) return `<div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(item.title || 'Draft')}</span>${status}</div><div class="cx-done-line">${esc(cxHeadline(item))}</div></div>`;
    const pendingCount = card.items.filter(x => x.status === 'pending').length;
    const notNow = !review && item.can_reject === true && item.status === 'pending' && pendingCount > 1 ? `<button class="cx-link cx-notnow" data-action="cx-reject-item" data-id="${Number(item.id)}">Reject</button>` : '';
    return `<div class="cx-item"><div class="cx-item-head"><span class="cx-kind">${esc(item.title || 'Draft')}</span>${status}${notNow}</div>${cxHeadline(item) ? `<p class="cx-headline">${esc(cxHeadline(item))}</p>` : ''}${flags}${fields ? `<div class="cx-fields">${fields}</div>` : ''}${cxStructured(item)}${typeof wmPreviewControl === "function" ? wmPreviewControl(item, card.id) : ""}${item.attachments?.length ? approvalFiles(item) : ''}${minor}${formButton}${confirm}</div>`;
  }).join('');
  let actions;
  if (saved) actions = `<div class="cx-actions">${isAdmin() ? `<button class="btn btn-secondary btn-sm" data-action="cx-undo" data-id="${Number(card.id)}">Undo</button>` : ''}<button class="btn btn-secondary btn-sm" data-action="open-ticket" data-id="${Number(card.id)}">Details</button></div>`;
  else if (rejected) actions = `<div class="cx-actions"><button class="btn btn-secondary btn-sm" data-action="open-ticket" data-id="${Number(card.id)}">Details</button></div>`;
  else if (reversed) actions = '';
  // A draft made by Sensy is approved on the Change requests screen, unless the owner has switched on approving from chat.
  else if (card.items.some(item => item.revision) && !(card.chat_approve && card.can_approve === true)) {
    actions = `<div class="cx-actions"><button class="btn ${needs.must.length ? 'btn-secondary' : 'btn-primary'}" data-action="open-ticket" data-id="${Number(card.id)}">Open change request</button></div>`;
  }
  else if (card.can_approve === true) {
    const hasPending = card.items.some(x => x.status === 'pending');
    const held = needs.must.length > 0 || card.items.some(cxNotReady);
    const unsure = card.items.some(item => (item.fields || []).some(f => ['guessed', 'suggested', 'invalid'].includes(f.marker || 'guessed') && f.raw != null && f.raw !== ''));
    actions = `${unsure ? '<div class="cx-legend"><span class="guess">?</span> please check <span class="miss">!</span> needs correcting</div>' : ''}<div class="cx-actions cx-decide">${held ? '' : `<button class="btn ${needs.other.length ? 'btn-secondary' : 'btn-primary'}" data-action="cx-approve" data-id="${Number(card.id)}" data-review="${esc(JSON.stringify(Object.fromEntries(card.items.map(item => [item.id, item.review_fingerprint]))))}" ${review ? `data-card-token="${esc(review.token)}" data-card-id="${Number(review.card_id)}"` : ''}>Approve and save</button>`}${hasPending && !review ? `<button class="btn btn-secondary" data-action="cx-discard-draft" data-id="${Number(card.id)}">Discard</button>` : ''}</div><div class="cx-fine">${held ? 'Settle what is still missing above, then approve it here.' : 'Saving records your approval.'} <button type="button" class="cx-link cx-details" data-action="open-ticket" data-id="${Number(card.id)}">Details</button></div>`;
  } else actions = `<div class="cx-waiting">${esc(card.reason || 'Waiting for approval.')}</div><div class="cx-actions"><button class="btn btn-secondary btn-sm" data-action="open-ticket" data-id="${Number(card.id)}">Details</button></div>`;
  return `<section class="cx-card" aria-label="Draft to review" data-ticket="${Number(card.id)}"><div class="cx-card-head">${head}<span class="muted">Change request #${Number(card.id)}</span></div>${items}${actions}</section>`;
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
  if (/^Reminder: No approved budget/i.test(s)) return s.replace(/^Reminder:\s*/i, '').replace(/ This cost will.*$/i, '');
  if (/^gstin_missing$/i.test(s)) return 'No GSTIN given. Without it, GST on this supplier’s bills can’t be claimed.';
  if (/date[_ ]interpretation[_ ]shown/i.test(s)) return 'Check the date above.';
  if (/low[_ ]confidence/i.test(s)) return 'The AI is not sure about this one. Check the values.';
  return s.replace(/_/g, ' ');
}
function cxFieldInput(item, f, id) {
  let input;
  if (f.choices?.length) input = `<select class="form-input" id="${id}" name="value">${f.raw == null ? '<option value="">Choose…</option>' : ''}${f.choices.map(c => `<option value="${esc(c.value)}" ${String(f.raw) === String(c.value) ? 'selected' : ''}>${esc(c.label)}</option>`).join('')}</select>`;
  else if (f.type === 'money' && item.graph) input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" value="${f.raw?.amount == null ? '' : esc(String(f.raw.amount))}" placeholder="Amount in ₹">`;
  else if (f.type === 'money') input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" value="${f.raw == null ? '' : esc(String(f.raw / 100))}" placeholder="Amount in ₹">`;
  else if (f.type === 'project') input = `<select class="form-input" id="${id}" name="value"><option value="">No project</option>${(state.projects || []).map(p => `<option ${f.display === p.name || f.raw === p.name ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select>`;
  else if (f.key === 'payment_mode') input = `<select class="form-input" id="${id}" name="value">${f.raw == null || f.raw === '' ? '<option value="">Choose…</option>' : ''}${[['cash', 'Cash'], ['upi', 'UPI'], ['bank_transfer', 'Bank transfer'], ['cheque', 'Cheque'], ['card', 'Card']].map(([v, l]) => `<option value="${v}" ${f.raw === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  else if (f.key === 'kind') input = `<select class="form-input" id="${id}" name="value">${f.raw == null || f.raw === '' ? '<option value="">Choose…</option>' : ''}<option value="expense" ${f.raw === 'expense' ? 'selected' : ''}>Already spent</option><option value="commitment" ${f.raw === 'commitment' ? 'selected' : ''}>Purchase order</option></select>`;
  else if (f.key === 'gst_included') input = `<select class="form-input" id="${id}" name="value"><option value="">Not sure yet</option><option value="true" ${f.raw === true ? 'selected' : ''}>Included</option><option value="false" ${f.raw === false ? 'selected' : ''}>Not included</option></select>`;
  else if (f.key.endsWith('_paise')) input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" value="${f.raw == null ? '' : esc(String(f.raw / 100))}" placeholder="Amount in ₹">`;
  else if (f.key === 'project' && !item.record_type && (state.projects || []).length) input = `<select class="form-input" id="${id}" name="value"><option value="">Choose a project…</option>${(state.projects || []).map(p => `<option ${f.raw === p.name ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select>`;
  else if (f.key === 'project' && item.record_type) input = `<select class="form-input" id="${id}" name="value">${f.raw == null || f.raw === '' ? '<option value="">Choose…</option>' : ''}${[...(state.projects || []).map(p => p.name), 'Not project related'].map(n => `<option ${f.raw === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
  else if (f.type === 'boolean') input = `<select class="form-input" id="${id}" name="value"><option value="">Not known</option><option value="yes" ${f.raw === true ? 'selected' : ''}>Yes</option><option value="no" ${f.raw === false ? 'selected' : ''}>No</option></select>`;
  else if (f.type === 'date' || (!f.type && /(^|_)date$/.test(f.key) && /^(\d{4}-\d{2}-\d{2})?$/.test(f.raw ?? ''))) input = `<input class="form-input" id="${id}" name="value" type="date" value="${esc(f.raw || '')}">`;
  else if (f.type === 'integer' || f.type === 'decimal') input = `<input class="form-input" id="${id}" name="value" inputmode="${f.type === 'integer' ? 'numeric' : 'decimal'}" value="${f.raw == null ? '' : esc(String(f.raw))}">`;
  else if (typeof regMeta === 'function' && regMeta(item, f.key) && regControl(regMeta(item, f.key), id, f.raw)) input = regControl(regMeta(item, f.key), id, f.raw);   // calendar, drop-down or people list from the form's field list
  else if (f.key.startsWith('data.') || f.key === 'note' || f.key === 'description') input = `<textarea class="form-input" id="${id}" name="value" rows="2">${f.raw == null ? '' : esc(String(f.raw))}</textarea>`;
  else if (f.key === 'markup_bps') input = `<input class="form-input" id="${id}" name="value" inputmode="decimal" placeholder="e.g. 10" value="${f.raw == null ? '' : esc(String(f.raw / 100))}">`;
  else if (f.key === 'progress') input = `<input class="form-input" id="${id}" name="value" inputmode="numeric" value="${f.raw == null ? '' : esc(String(f.raw))}" placeholder="0 to 100">`;
  else if (f.key === 'assignee' && peopleChoices().length) input = fieldControl('task', 'assignee', {kind: 'select', id, name: 'value', value: f.raw, options: peopleChoices(), blank: 'Not assigned yet'});
  else input = `<input class="form-input" id="${id}" name="value" value="${f.raw == null ? '' : esc(String(f.raw))}">`;
  return input;
}

function cxComposer() {
  const speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  const openCard = cxOpenDraft();
  const placeholder = openCard && !openCard.items.some(item => item.revision)
    ? 'Say what to change' : 'Ask Sensy';
  const attached = state.attachments.length
    ? `<div class="cx-attached">${state.attachments.map((f, i) => {
        const preview = f.previewUrl ? `<img class="cx-att-thumb" src="${esc(f.previewUrl)}" alt="">` : `<span class="cx-att-badge">${esc((f.name.split('.').pop() || 'FILE').toUpperCase().slice(0, 4))}</span>`;
        return `<span class="cx-att">${preview}<span class="cx-att-name">${esc(f.name)}</span><button type="button" data-action="cx-unattach" data-i="${i}" aria-label="Remove ${esc(f.name)}">${cxIcon('close', 14, '✕')}</button></span>`;
      }).join('')}<div class="cx-fine">Attachments are kept unchanged for review.</div></div>`
    : '';
  const fileReminder = state.cxPendingFileReminder && !state.attachments.length
    ? '<div class="cx-scope-bar" role="status"><span>A selected file was not saved. Reattach it before sending, or remove this reminder to continue without it.</span><button type="button" class="cx-link" data-action="cx-dismiss-file-reminder">Remove reminder</button></div>' : '';
  const viewer = state.user?.role === 'viewer';
  const drafts = cxThreadContext().drafts.length;
  const taskId = cxTaskId();
  const task = taskId ? (state.tasks || []).find(t => Number(t.id) === taskId) || {title: 'The open task'} : null;
  const chips = [
    state.scope?.project_id ? `<span class="cx-ctx"><span class="cx-ctx-name" title="Answers are about this project">${cxIcon('projects', 14, '')}${esc(state.scope.name)}</span><button type="button" data-action="cx-clear-scope" aria-label="Stop using ${esc(state.scope.name)}">${cxIcon('close', 12, '✕')}</button></span>` : '',
    task ? `<span class="cx-ctx"><span class="cx-ctx-name" title="The task that is open">${cxIcon('task', 14, '')}${esc(task.title)}</span><button type="button" data-action="cx-task-off" aria-label="Do not use ${esc(task.title)}">${cxIcon('close', 12, '✕')}</button></span>` : '',
    `<span id="cxScreen" class="cx-ctx"${cxOnScreen() ? '' : ' hidden'}>${cxScreenChip()}</span>`,
    ...(state.mentions || []).map((m, i) => `<span class="cx-ctx"><span class="cx-ctx-name">@${esc(m.label)}</span><button type="button" data-action="cx-unmention" data-i="${i}" aria-label="Remove ${esc(m.label)}">${cxIcon('close', 12, '✕')}</button></span>`),
  ].join('');
  return `<div class="cx-composer"${state.historyOpen ? ' inert' : ''}>
    <button type="button" class="cx-jump" id="cxJump" data-action="cx-jump-bottom" aria-label="Jump to latest" hidden>${cxIcon('arrowDown', 15, '↓')}<span>Latest</span></button>
    ${drafts ? `<div class="cx-composer-actions"><button type="button" class="cx-link" data-action="cx-choose-draft">Review drafts (${drafts})</button></div>` : ''}
    ${fileReminder}
    ${state.chatRevision ? '<div class="cx-scope-bar"><strong>Editing your last message</strong><button type="button" class="cx-link" data-action="cx-cancel-message-edit">Cancel</button></div>' : ''}
    <form class="cx-form" id="chatForm">
      <div class="cx-pop" id="cxPop" hidden></div>
      ${attached}
      <textarea class="cx-input" id="chatInput" rows="1" placeholder="${esc(placeholder)}" aria-label="Message" aria-describedby="cxComposerHint" autocomplete="off">${esc(state.draftText || '')}</textarea>
      <div class="cx-form-row">
        <button class="cx-tool cx-plus" type="button" data-action="cx-plus" aria-label="Add a file, a record or an action" title="Add a file, a record or an action" aria-haspopup="menu" aria-expanded="false">${cxIcon('plus', 20, '＋')}</button>
        <div class="cx-menu" id="cxPlusMenu" role="menu" aria-label="Add to your message" hidden>
          ${viewer || state.chatRevision ? '' : `<button type="button" role="menuitem" data-action="cx-attach">${cxIcon('attach', 18, '')}<span>Attach a photo or file</span></button>`}
          <button type="button" role="menuitem" data-action="cx-mention">${cxIcon('task', 18, '')}<span>Mention a record <kbd>@</kbd></span></button>
          <button type="button" role="menuitem" class="cx-explore" data-action="cx-explore">${cxIcon('search', 18, '')}<span>Find an action or screen <kbd>/</kbd></span></button>
        </div>
        ${viewer || state.chatRevision ? '' : '<input type="file" id="chatFiles" multiple accept="image/*,.pdf,.txt,.csv" hidden>'}
        <div class="cx-ctx-row">${chips}</div>
        ${speech ? `<button class="cx-tool${state.listening ? ' on' : ''}" type="button" data-action="cx-mic" aria-label="Speak" title="Speak">${cxIcon('mic', 20, '🎤')}</button>` : ''}
        ${state.chatController
          ? `<button class="cx-send cx-stop" type="button" data-action="cx-stop" aria-label="Stop" title="Stop">${cxIcon('stop', 18, '■')}</button>`
          : `<button class="cx-send" type="submit" id="chatSend" aria-label="Send" title="Send" ${cxCanSend() ? '' : 'disabled'}>${cxIcon('send', 20, '↑')}</button>`}
      </div>
    </form>
    <p class="cx-composer-hint" id="cxComposerHint">Sensy can make mistakes, so check important figures. <span>Type @ for a record, / for an action.</span></p>
  </div>`;
}

function cxHistoryStatusPill(status) {
  if (!status) return '';
  const map = {committed: ['Saved', 'ok'], reversed: ['Undone', ''], rejected: ['Rejected', 'bad'], replaced: ['Replaced', ''], draft: ['Waiting for approval', 'draft'], in_review: ['Waiting for approval', 'draft']};
  const [label, cls] = map[status] || [status, ''];
  return `<span class="cx-hpill${cls ? ' ' + cls : ''}">${esc(label)}</span>`;
}
function cxHistoryRow(s) {
  const open = state.historyMenu === s.id;
  return `<div class="cx-hitem${s.id === state.sessionId ? ' current' : ''}"><button type="button" class="cx-hrow${s.id === state.sessionId ? ' current' : ''}" data-action="cx-open-session" data-id="${esc(s.id)}"${s.id === state.sessionId ? ' aria-current="true"' : ''}>
      <span class="cx-htitle">${s.pinned ? cxIcon('pin', 12, '') : ''}${esc(s.title)}</span>${s.found ? `<span class="cx-hfound">${esc(s.found)}</span>` : ''}<span class="cx-hmeta"><span>${esc(time(s.updated_at))}</span>${cxHistoryStatusPill(s.ticket_status)}</span></button>
    <button type="button" class="cx-hmore" data-action="cx-hmenu" data-id="${esc(s.id)}" aria-expanded="${open}" aria-label="Rename or pin ${esc(s.title)}" title="Rename or pin">${cxIcon('more', 16, '…')}</button>
    ${open ? `<div class="cx-hactions"><button type="button" class="cx-link" data-action="cx-rename" data-id="${esc(s.id)}">Rename</button><button type="button" class="cx-link" data-action="cx-pin" data-id="${esc(s.id)}">${s.pinned ? 'Unpin' : 'Pin to top'}</button></div>` : ''}</div>`;
}
function cxHistoryListHtml() {
  if (state.sessionsLoading && !state.sessions.length) return '<p class="muted cx-hempty">Loading conversations…</p>';
  if (state.sessionsFailed && !state.sessions.length) return '<p class="muted cx-hempty">Could not load conversations.</p>';
  const searching = String(state.historyQuery || '').trim();
  const hits = searching.length > 1 && state.sessionHits?.q === searching ? state.sessionHits.rows : null;
  const filtered = cxFilterSessions(hits || state.sessions, hits ? '' : searching, state.historyFilter);
  if (!filtered.length) return `<p class="muted cx-hempty">${searching.length > 1 && !hits ? 'Searching…' : state.sessions.length ? 'No matching conversations.' : 'No conversations yet.'}</p>`;
  const groups = cxGroupSessions(filtered.filter(s => !s.pinned));
  const pinned = filtered.filter(s => s.pinned);
  if (pinned.length) groups.unshift({label: 'Pinned', items: pinned});
  return groups.map(g => `<div class="cx-hgroup">${esc(g.label)}</div>` + g.items.map(cxHistoryRow).join('')).join('');
}
function cxHistory() {
  const filters = [['all', 'All'], ['open', 'Open drafts'], ['saved', 'Saved']];
  return `<div class="cx-drawer-backdrop" data-action="cx-history-close"></div><aside class="cx-drawer" role="dialog" aria-modal="true" aria-label="Past conversations"><div class="cx-drawer-head"><strong>Conversations</strong><button class="cx-icon-btn" data-action="cx-history-close" aria-label="Close" title="Close">${cxIcon('close', 18, '✕')}</button></div>
    <button type="button" class="cx-newchat" data-action="new-conversation" ${state.thinking ? 'disabled' : ''}>${cxIcon('newChat', 16, '✎')}<span>New conversation</span></button>
    <input class="form-input cx-hsearch" id="cxHistorySearch" type="search" placeholder="Search your chats" aria-label="Search your chats" value="${esc(state.historyQuery || '')}">
    <div class="cx-hfilters" role="group" aria-label="Filter conversations">${filters.map(([k, l]) => `<button type="button" class="cx-hfilter${state.historyFilter === k ? ' active' : ''}" data-action="cx-hfilter" data-filter="${k}" aria-pressed="${state.historyFilter === k ? 'true' : 'false'}">${l}</button>`).join('')}</div>
    <div class="cx-hlist" id="cxHistoryList">${cxHistoryListHtml()}</div>
    ${state.sessionId ? `<div class="cx-hfoot">${state.memoryForgotten
      ? '<p class="cx-fine cx-memory-off">Memory is off for this chat.</p>'
      : '<button type="button" class="cx-link" data-action="cx-forget-memory" title="Sensy stops using this chat as memory. The messages stay here.">Forget this chat</button>'}</div>` : ''}</aside>`;
}
function cxDrawHistoryList() {
  document.querySelectorAll('#cxHistoryList').forEach(list => { list.innerHTML = cxHistoryListHtml(); });
}
// Words are looked for inside the messages too, on the server, a moment after typing stops.
let cxSearchTimer = 0;
function cxSearchHistory() {
  clearTimeout(cxSearchTimer);
  const q = String(state.historyQuery || '').trim(), session = state.session;
  cxDrawHistoryList();
  if (q.length < 2) return;
  cxSearchTimer = setTimeout(async () => {
    let rows;
    try { rows = await api('/api/chat/sessions?q=' + encodeURIComponent(q)); }
    catch (error) { rows = cxFilterSessions(state.sessions, q, 'all'); }        // titles only, when the search cannot be reached
    if (session !== state.session || q !== String(state.historyQuery || '').trim()) return;
    state.sessionHits = {q, rows};
    cxDrawHistoryList();
  }, 250);
}
async function cxChangeSession(id, change) {
  const saved = await api('/api/chat/sessions/' + encodeURIComponent(id), {method: 'PATCH', body: JSON.stringify(change)});
  await cxLoadSessions();
  return saved;
}
async function cxLoadSessions() {
  const session = state.session;
  state.sessionsLoading = true;
  try {
    const rows = await api('/api/chat/sessions');
    if (session !== state.session) return;
    state.sessions = rows;
    state.sessionsFailed = false;
    state.sessionsKey = cxSessionsKey();
    state.sessionHits = null;
    if (String(state.historyQuery || '').trim().length > 1) cxSearchHistory();
  } catch (error) { if (session === state.session) state.sessionsFailed = true; }
  finally {
    if (session === state.session) {
      state.sessionsLoading = false;
      cxDrawHistoryList();
      const title = document.querySelector('#cx .cx-bar-title > span');
      if (title && !title.classList.contains('cx-test')) { title.textContent = cxChatTitle(); title.parentElement.title = cxChatTitle(); }
    }
  }
}
// The list is read again only when this conversation has gained a message or another one was opened.
function cxSessionsKey() { return JSON.stringify([state.session, state.user?.username, state.sessionId, state.messages.length]); }
function cxRailOpen() { try { return localStorage.getItem('studioos-chat-rail') !== 'closed'; } catch (e) { return true; } }

/* ------------------------------------------------------------------ behaviour */
function cxUpdateJump() {
  const scroll = $('chatMessages'), btn = $('cxJump');
  if (!scroll || !btn) return;
  const dist = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight;
  btn.hidden = dist < 160 || !!scroll.querySelector('.cx-welcome');   // starter screen: nothing newer to jump to
}
function cxIsActive() {
  return state.view === 'assistant' || (typeof SENSE_DRAWER !== 'undefined' && SENSE_DRAWER.open && SENSE_DRAWER.kind === 'ask');
}
// Sources and open drafts of the conversation on screen.
function cxThreadContext() {
  const sources = new Map();
  const labels = new Set();
  const tickets = new Map();
  for (const message of state.messages) {
    if (!message.sourcesHidden) {
      for (const label of message.sources || []) if (typeof label === 'string') labels.add(label);
      for (const link of message.links || []) {
        if (link.kind === 'source') sources.set(JSON.stringify([link.record_kind, link.project_id, link.id, link.revision]), link);
      }
    }
    if (message.card?.id) tickets.set(message.card.id, message.card);
  }
  const drafts = [...tickets.values()].flatMap(card =>
    ['committed', 'reversed', 'rejected', 'replaced'].includes(card.status) ? [] :
      (card.items || []).filter(item => item.revision?.status === 'open' && item.status === 'pending')
        .map(item => ({item, ticket: card.id})));
  return {sources: [...sources.values()], labels: [...labels], drafts};
}

function cxDraftFieldChoices(item) {
  return (item.fields || []).filter(field => !field.locked && field.key !== 'id');
}

function cxChooseDraft() {
  const session = state.session;
  const thread = state.sessionId;
  const dialog = cxDialog('Choose a draft to edit');
  const panel = dialog.querySelector('section');
  const entries = cxThreadContext().drafts;
  if (!entries.length) {
    panel.textContent = 'There are no open drafts in this conversation.';
    return;
  }
  for (const {item, ticket} of entries) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'cx-context-item';
    const title = document.createElement('strong');
    title.textContent = (item.title || 'Draft') + ' · v' + item.revision.version;
    const details = document.createElement('span');
    details.textContent = item.line || 'Change request #' + ticket;
    button.append(title, details);
    button.onclick = async () => {
      if (button.disabled) return;
      button.disabled = true;
      const url = '/api/ai/drafts/' + encodeURIComponent(item.revision.id);
      try {
        const current = await api(url);
        if (!dialog.open || session !== state.session || thread !== state.sessionId) return;
        if (current.version !== item.revision.version || current.ticket_item_id !== item.id || !current.can_edit) {
          throw new Error('This draft has changed. Open its change request to review the current values.');
        }
        dialog.close();
        await cxOpenForm(Number(ticket), item.id);
      } catch (error) {
        if (dialog.open) panel.textContent = error.message || 'Could not check the draft.';
      } finally {
        button.disabled = false;
      }
    };
    panel.append(button);
  }
}

function cxDialog(title, parent = $('cx')) {
  const dialog = document.createElement('dialog');
  dialog.className = 'cx-review-panel';
  dialog.setAttribute('aria-label', title);
  dialog.innerHTML = `<header><strong>${esc(title)}</strong><button type="button" class="cx-icon-btn" aria-label="Close" title="Close">×</button></header><section></section>`;
  dialog.querySelector('button').onclick = () => dialog.close();
  dialog.addEventListener('close', () => dialog.remove(), {once: true});
  dialog.addEventListener('click', event => {
    if (event.target.closest('[data-view],[data-action]')) dialog.close();
  });
  parent.append(dialog);
  dialog.showModal();
  return dialog;
}

// The box a draft's form opens in: the same one as every current form. It sits outside the chat, so a refresh behind it
// cannot wipe what is typed.
function cxFormDialog(title) {
  const dialog = document.createElement('dialog');
  dialog.className = 'modal fc-dialog cx-form-panel';
  dialog.setAttribute('aria-label', title);
  dialog.innerHTML = `<div class="modal-head"><h3>${esc(title)}</h3><button type="button" class="icon-btn" data-fc-shut aria-label="Close" title="Close">${cxIcon('close', 18, '×')}</button></div><section></section>`;
  dialog.querySelector('[data-fc-shut]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => dialog.remove(), {once: true});
  document.body.append(dialog);
  dialog.showModal();
  return dialog;
}

async function cxExplore() {
  const dialog = cxDialog('Find an action or screen');
  const panel = dialog.querySelector('section');
  panel.textContent = 'Loading…';
  const session = state.session;
  try {
    const catalog = await api('/api/ai/config?discover=true');
    if (!dialog.open || session !== state.session) return;
    if (!catalog.v2) { dialog.close(); return; }
    const rows = [...catalog.screens, ...catalog.actions, ...(catalog.legacy || [])];
    panel.innerHTML = '<input class="form-input" type="search" aria-label="Search actions and screens" placeholder="Search actions and screens"><div class="cx-results"></div>';
    const input = panel.querySelector('input');
    const results = panel.querySelector('.cx-results');
    const filter = () => {
      const words = input.value.toLowerCase().trim().split(/\s+/);
      results.replaceChildren();
      for (const row of rows) {
        const terms = [row.label, row.about, row.key?.replaceAll('_', ' ')].join(' ').toLowerCase();
        if (!words.every(word => terms.includes(word))) continue;
        const button = document.createElement('button');
        button.className = 'cx-context-item';
        button.type = 'button';
        const name = document.createElement('strong');
        name.textContent = row.label;
        const hint = document.createElement('span');
        hint.textContent = row.view ? 'Open screen ↗' : row.about || 'Add question to message';
        button.append(name, hint);
        if (row.view) button.dataset.view = row.view;
        else button.onclick = () => {
          const composer = $('chatInput');
          if (!composer || composer.disabled || session !== state.session) return;
          dialog.close();
          composer.value = [composer.value, row.prompt || row.label].filter(Boolean).join('\n');
          composer.dispatchEvent(new Event('input', {bubbles: true}));
          composer.focus();
        };
        results.append(button);
      }
      if (!results.childElementCount) results.textContent = 'No matching actions or screens.';
    };
    input.oninput = filter;
    filter();
    input.focus();
  } catch (error) {
    panel.textContent = 'Could not load actions. Close and try again.';
  }
}

// On a wide screen the person's chats stay beside the conversation. It can be hidden, and stays that way.
function cxMountWorkspace() {
  const root = $('cx');
  if (!root || root.closest('.sense-drawer-ask') || state.historyOpen || root.classList.contains('cx-workspace')) return;
  root.classList.add('cx-workspace');
  if (!cxRailOpen()) { root.classList.add('cx-rail-closed'); return; }
  const template = document.createElement('template');
  template.innerHTML = cxHistory();
  const rail = template.content.querySelector('.cx-drawer');
  rail.className = 'cx-rail';
  rail.removeAttribute('role');
  rail.removeAttribute('aria-modal');
  rail.querySelector('.cx-drawer-head').remove();
  root.prepend(rail);
  if (state.railScroll) rail.querySelector('.cx-hlist').scrollTop = state.railScroll;
  rail.querySelector('.cx-hlist').addEventListener('scroll', event => { state.railScroll = event.target.scrollTop; }, {passive: true});
  if (state.sessionsKey !== cxSessionsKey() && !state.sessionsLoading && !state.thinking) cxLoadSessions();
}

function afterChatRender() {
  if (!cxIsActive()) return;
  cxMountWorkspace();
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
  if (state.historyOpen) document.querySelector('.cx-drawer [data-action="cx-history-close"]')?.focus();
  const scroll = $('chatMessages');
  if (scroll) {
    scroll.addEventListener('scroll', cxUpdateJump, {passive: true});
    const last = state.messages.length - 1;
    if (last >= 0 && state.messages[last].role === 'assistant' && !state.thinking && !state.keepScroll) showReply(last);
    else if (!state.keepScroll) scroll.scrollTo({top: last < 0 ? 0 : scroll.scrollHeight, behavior: 'instant'});      // an empty chat starts at its greeting
    cxUpdateJump();
  }
  state.keepScroll = false;
  sizeInput();
  state.messages.forEach(m => { if (m.fresh) m.fresh = false; });
}
function showReply(i) {
  // Show a new reply from its start if it is taller than the visible chat, like Claude or ChatGPT.
  const scroll = $('chatMessages'); const msg = document.querySelector(`.cx-text[data-i="${i}"]`)?.closest('.cx-msg')
    || (i === state.messages.length - 1 ? [...document.querySelectorAll('#chatMessages .cx-msg')].at(-1) : null);      // a table answer draws its own words, with no number on them
  if (!scroll || !msg) return;
  cxScrollToReply(scroll, msg);
}
// The end of the reply, but never past its first line: a long reply is read from its start.
function cxScrollToReply(scroll, msg) {
  const start = msg.offsetTop - scroll.offsetTop - 8, end = scroll.scrollHeight - scroll.clientHeight;
  scroll.scrollTo({top: Math.max(0, Math.min(start, end)), behavior: 'instant'});
}
let cxLiveTop = null;
function cxDrawLive(rec) {
  const box = $('cxLive');
  if (!box) return;
  const text = rec?.live?.text || '';
  box.hidden = !text;
  box.replaceChildren(cxFormatReply(cxHalfWritten(text)));
  const scroll = $('chatMessages');
  if (!scroll) return;
  // Someone who scrolls while the reply is being written is reading: the page stops moving under them.
  const atEnd = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 6;
  if (cxLiveTop !== null && !atEnd && Math.abs(scroll.scrollTop - cxLiveTop) > 40) state.cxFollow = false;
  if (state.cxFollow) { cxScrollToReply(scroll, box.closest('.cx-msg')); cxLiveTop = scroll.scrollTop; }
  cxUpdateJump();
}
function sizeInput() { const t = $('chatInput'); if (!t) return; t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 200) + 'px'; }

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
    const attachment = {file: f, name: f.name || 'image.png', type: f.type || '', previewUrl: ''};
    state.attachments.push(attachment);
    if (cxIsRasterImage(f)) cxRasterDataUrl(f).then(url => {
      if (!state.attachments.includes(attachment)) return;
      attachment.previewUrl = url;
      if (cxIsActive()) render();
    }, () => {});
  }
  if (state.attachments.length) state.cxPendingFileReminder = false;
  cxStoreComposer();
  render();
}
function cxRemoveAttachment(index) {
  state.attachments.splice(index, 1);
  if (!state.attachments.length) state.cxPendingFileReminder = false;
  cxStoreComposer();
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

/* An answer brings a draft card only when the draft is new or was changed by it. An old draft stays where it was made. */
function cxSameDraft(card) {
  if (!card) return false;
  const before = [...state.messages].reverse().find(m => m.card)?.card;
  const looks = c => JSON.stringify([c.ticket_id ?? c.id, c.status, (c.items || []).map(i => [i.id, i.status, i.fields, i.after, i.flags])]);
  return Boolean(before) && looks(before) === looks(card);
}

function pushReply(r, extra = {}) {
  if (cxSameDraft(r.preview || r.card)) r = {...r, preview: null, card: null, ask: []};
  state.messages.push({role: 'assistant', id: r.message_id, reply: r.reply || '', card: r.preview || r.card || null, ask: r.ask || [], holding_item: r.holding_item, build_request: r.build_request || null, links: r.links || [], sources: r.sources || [], balanceChoices: r.balance_choices, figures: r.figures, blocks: r.blocks || [], recordCards: r.record_cards, recordSummary: r.record_summary, approvalReview: r.approval_review, suggestions: r.suggestions || [], createdAt: new Date().toISOString(), fresh: !REDUCED_MOTION, ...extra});
}

async function cxSaveFeedback(message, rating, reason) {
  message.feedback = await api('/api/chat/feedback', {
    method: 'POST', body: JSON.stringify({message_id: message.id, rating, reason}),
  });
}

// ---- Sending a message: stored turns that survive a dropped connection.
const CX_TURN_KEY = 'studioos-chat-turn';
const CX_TURN_POLL_MS = 1500;
const CX_TURN_SEND_TRIES = 8;

async function cxSendTextTurn(body, controller, session, requestId = '') {
  return cxTurnChat(body, controller, session, requestId);
}

function cxNewRequestId() {
  try { if (crypto.randomUUID) return crypto.randomUUID(); } catch (e) {}
  const part = () => Math.random().toString(36).slice(2, 10);
  return ('r' + part() + part() + Date.now().toString(36)).replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40);
}

function cxTurnSave(rec) {
  // Only keep the send envelope. Replaying from the server rechecks access to the reply.
  const {request_id, user, turn_id, session_id, body} = rec;
  try { sessionStorage.setItem(CX_TURN_KEY, JSON.stringify({request_id, user, turn_id, session_id, body})); } catch (e) {}
}
function cxTurnClear() { try { sessionStorage.removeItem(CX_TURN_KEY); } catch (e) {} }
// The stored turn belongs to the person who sent it (same idea as the kept typing): after a sign-out and another person's
// sign-in on the same browser tab, it is dropped, never followed.
function cxTurnLoad() {
  try {
    const rec = JSON.parse(sessionStorage.getItem(CX_TURN_KEY) || 'null');
    if (!rec || typeof rec.request_id !== 'string' || !rec.body) return null;
    if (!state.user || rec.user !== state.user.username) { cxTurnClear(); return null; }
    const {request_id, user, turn_id, session_id, body} = rec;
    const resume = {request_id, user, turn_id, session_id, body, last_seq: 0};
    cxTurnSave(resume); // Remove reply data written by older clients.
    return resume;
  } catch (e) { return null; }
}

function cxPause(ms, signal) {
  return new Promise(resolve => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener('abort', () => { clearTimeout(timer); resolve(); }, {once: true});
  });
}

function cxTurnStatusText(text) {
  state.thinkingText = text;
  const label = document.querySelector('#cxThinkingStatus .cx-thinking-label');
  if (label) label.textContent = text;
  const status = $('cxThinkingStatus');
  if (status) status.setAttribute('aria-label', text);
}

// Draw the arriving words once per frame, however many events came in.
let cxLiveFrame = 0;
function cxLiveText() {
  if (cxLiveFrame || typeof requestAnimationFrame !== 'function') return;
  cxLiveFrame = requestAnimationFrame(() => { cxLiveFrame = 0; cxDrawLive(state.chatTurn); });
}

// Handle one event from the server. Returns true once the turn is over.
function cxTurnEvent(rec, ev) {
  if (!Number.isSafeInteger(ev.seq) || ev.seq <= rec.last_seq) return false;
  // A withheld range is intentionally represented by one access_changed event.
  if (ev.seq !== rec.last_seq + 1 && ev.kind !== 'access_changed') {
    const error = new Error('Waiting for missing events.');
    error.noStream = true;
    throw error;
  }
  rec.last_seq = ev.seq;
  const p = ev.payload || {};
  if (ev.kind === 'status') {
    if (rec.stopping) cxTurnStatusText('Stopping…');
    else if (p.state === 'queued') cxTurnStatusText('Waiting…');
    else if (p.state === 'running') cxTurnStatusText(p.step ? String(p.step) : 'Working…');
  } else if (ev.kind === 'text_delta') {
    // Words of the reply as they are written. A new round replaces the last one; an emptied event is one already over.
    if (typeof p.text === 'string' && p.text && !rec.access) {
      rec.live = {round: p.round, text: (rec.live?.round === p.round ? rec.live.text : '') + p.text};
      if (!rec.stopping) cxTurnStatusText('Writing…');
      cxLiveText();
    }
  } else if (ev.kind === 'text_final') {
    if (!rec.access) rec.reply = p.reply ?? '';
  } else if (ev.kind === 'error') {
    rec.error = String(p.message || 'This did not finish. Try again.');
  } else if (ev.kind === 'access_changed') {
    delete rec.reply;
    delete rec.live;
    cxLiveText();
    rec.access = String(p.message || 'Your access changed, so part of this answer is hidden.');
  } else if (ev.kind === 'done') {
    rec.status = p.status || 'done';
    rec.reply_message_id = p.reply_message_id || rec.reply_message_id || null;
    cxTurnSave(rec);
    return true;
  }
  cxTurnSave(rec);
  return false;
}

// The browser's own network error text ("Load failed" in Safari, "Failed to fetch" elsewhere) means nothing to a person.
// Same plain wording as api() in app.js; it stays a TypeError with no status, so Retry still treats it as "may not have arrived".
// It wraps the fetch() promise rather than calling fetch itself, so each call site keeps a plain fetch() of its own address
// that tests/check_write_routes_have_ui.mjs can see.
async function cxReachable(request) {
  try { return await request; }
  catch (error) {
    if (!(error instanceof TypeError)) throw error;
    throw new TypeError('Could not reach StudioOS. Check your connection and tap Retry.', {cause: error});
  }
}

// Read one live connection. Ends when the server closes it (it does so every ~25 seconds) or the turn is over.
async function cxTurnReadStream(rec, signal) {
  const response = await cxReachable(fetch(`/api/ai/turns/${encodeURIComponent(rec.turn_id)}/events?after_seq=${rec.last_seq}`, {
    credentials: 'same-origin', signal, headers: {Accept: 'text/event-stream', 'Last-Event-ID': String(rec.last_seq)},
  }));
  if (!response.ok || !(response.headers.get('content-type') || '').includes('text/event-stream') || !response.body) {
    const error = new Error('No live connection.');
    error.status = response.status;
    error.noStream = true;
    throw error;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) return false;
      buffer += decoder.decode(value, {stream: true}).replace(/\r\n/g, '\n');
      let next;
      while ((next = buffer.indexOf('\n\n')) >= 0) {
        const lines = buffer.slice(0, next).split('\n').filter(l => l && !l.startsWith(':'));
        buffer = buffer.slice(next + 2);
        const id = lines.find(l => l.startsWith('id: '));
        const kind = lines.find(l => l.startsWith('event: '));
        const data = lines.filter(l => l.startsWith('data: ')).map(l => l.slice(6)).join('\n');
        if (!kind || !data) continue;
        let payload;
        try { payload = JSON.parse(data); } catch (e) { continue; }
        if (!id) {
          if (kind === 'event: error' && payload?.code === 'no_access') {
            const error = new Error('This reply is no longer available.');
            error.status = 404;
            throw error;
          }
          continue;
        }
        if (cxTurnEvent(rec, {seq: Number(id.slice(4)), kind: kind.slice(7).trim(), payload})) return true;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

async function cxTurnReadPage(rec, signal) {
  const page = await api(`/api/ai/turns/${encodeURIComponent(rec.turn_id)}/events?after_seq=${rec.last_seq}`, {signal});
  for (const ev of page.events || []) if (cxTurnEvent(rec, ev)) return true;
  return false;
}

// A completed turn can outlive its event log. Resolve the exact reply through
// authorized history, never by taking the most recent answer or resending the request.
async function cxRecoverTurn(rec, signal) {
  const turn = await api('/api/ai/turns/' + encodeURIComponent(rec.turn_id), {signal});
  if (turn.turn_id !== rec.turn_id || turn.session_id !== rec.session_id) {
    throw Object.assign(new Error('Conversation changed.'), {status: 404});
  }
  if (['cancelled', 'interrupted', 'failed'].includes(turn.status)) {
    rec.status = turn.status;
    return true;
  }
  if (turn.status !== 'done') return false;
  const history = await api('/api/chat/history/' + encodeURIComponent(turn.session_id), {signal});
  const message = history.messages.find(m => m.id === turn.reply_message_id && m.speaker === 'assistant' && !m.superseded);
  if (!message || message.sources_hidden || rec.access) {
    throw Object.assign(new Error('This answer is unavailable.'), {status: 404});
  }
  rec.reply = {
    message_id: message.id, session_id: turn.session_id, reply: cleanStored(message.content),
    links: message.links || [], sources: message.sources || [], figures: message.figures,
    record_cards: message.record_cards, record_summary: message.record_summary, blocks: message.blocks || [],
  };
  if (history.messages.filter(m => m.speaker === 'assistant' && !m.superseded).at(-1)?.id === message.id) {
    rec.reply.preview = history.card;
    rec.reply.ask = history.ask || [];
  }
  rec.status = 'done';
  return true;
}

// Follow a turn until it is over. A dropped connection just means "try again from the last event number".
async function cxFollowTurn(rec, controller, session) {
  let live = typeof ReadableStream === 'function' && typeof TextDecoder === 'function';
  while (!controller.signal.aborted && session === state.session) {
    let over = false, pause = 0;
    try {
      const previous = rec.last_seq;
      if (rec.stopping) over = await cxRecoverTurn(rec, controller.signal);
      else {
        over = live ? await cxTurnReadStream(rec, controller.signal) : await cxTurnReadPage(rec, controller.signal);
        if (!over && previous === rec.last_seq) over = await cxRecoverTurn(rec, controller.signal);
      }
      if (!over) pause = live ? 300 : CX_TURN_POLL_MS;
    } catch (err) {
      if (controller.signal.aborted) break;
      if ([401, 403, 404].includes(err.status)) throw new Error(err.status === 404 ? 'This reply is no longer available. Ask again.' : plainRequestError(err.status, ''));
      if (err.noStream) live = false;          // no live connection here: check every second or so instead
      cxTurnStatusText(rec.stopping ? 'Checking whether the reply was saved…' : 'Connection lost. Reconnecting…');
      pause = CX_TURN_POLL_MS;
    }
    if (over) return;
    await cxPause(pause, controller.signal);
  }
  throw new DOMException('', 'AbortError');
}

// The result in the same shape the old path gives, or an error in plain words.
function cxTurnResult(rec) {
  if (rec.status === 'interrupted') throw new Error('This was interrupted. Check the conversation before asking again.');
  if (rec.status === 'cancelled') throw new DOMException('', 'AbortError');
  if (rec.reply === undefined || rec.status === 'failed') throw new Error(rec.access || rec.error || 'This did not finish. Try again.');
  // the worker stores the same result object the old path returns (reply, card, blocks...); a plain string is also accepted
  const result = rec.reply && typeof rec.reply === 'object' ? {...rec.reply} : {reply: rec.reply};
  return {...result, message_id: result.message_id || rec.reply_message_id, session_id: result.session_id || rec.session_id};
}

// True for a refusal the server meant (bad input, no access): sending the same request id again would not help.
function cxDefinite(err) { return Number.isInteger(err?.status) && err.status >= 400 && err.status < 500 && err.status !== 408; }

async function cxTurnChat(body, controller, session, requestId = '') {
  const sid = body.session_id;
  const rec = {request_id: requestId || cxNewRequestId(), user: state.user?.username || '', turn_id: '', last_seq: 0, session_id: sid || '', body: {...body, ...(sid ? {} : {session_id: undefined})}};
  cxTurnSave(rec);                 // saved before sending, so a reload can pick the turn up again
  state.chatTurn = rec;
  try {
    await cxTurnStart(rec, controller);
    await cxFollowTurn(rec, controller, session);
    const result = cxTurnResult(rec);
    cxTurnClear();
    return result;
  } catch (err) {
    cxTurnClear();
    if (err?.name === 'AbortError') controller.abort();     // a turn cancelled elsewhere counts as stopped
    // A send that never got an answer may be retried by hand with the SAME request id: the server then returns the same turn.
    if (err && !rec.status && !cxDefinite(err)) { err.requestId = rec.request_id; err.requestBody = rec.body; }
    if (rec.live?.text && controller.signal.aborted) controller.shown = rec.live.text;      // stays on screen, marked as stopped
    throw err;
  } finally {
    state.chatTurn = null;
  }
}

// Send the message. If the connection drops, send the very same request again: the server returns the same turn.
async function cxTurnStart(rec, controller) {
  cxTurnStatusText('Waiting…');
  for (let attempt = 1; !rec.turn_id; attempt++) {
    try {
      const turn = await api('/api/ai/turns', {method: 'POST', signal: controller.signal, body: JSON.stringify({...rec.body, client_request_id: rec.request_id})});
      rec.turn_id = turn.turn_id;
      if (rec.stopping) await cxTurnCancel(rec);
      rec.session_id = turn.session_id || rec.session_id;
      rec.last_seq = Math.min(rec.last_seq, 0);
      cxTurnSave(rec);
    } catch (err) {
      if (controller.signal.aborted) throw new DOMException('', 'AbortError');
      // A dropped connection, a timeout (408) or a server fault (5xx): send the very same request again, a few times.
      const again = err instanceof TypeError || err?.status === 408 || (Number.isInteger(err?.status) && err.status >= 500);
      if (!again || attempt >= CX_TURN_SEND_TRIES) throw err;
      await cxPause(Math.min(CX_TURN_POLL_MS * attempt, 8000), controller.signal);
    }
  }
}

// Keep following the same turn until the server confirms cancellation or returns a saved result.
async function cxTurnCancel(rec) {
  if (!rec.turn_id || rec.cancelSent) return;
  rec.cancelSent = true;
  try {
    await api('/api/ai/turns/' + encodeURIComponent(rec.turn_id) + '/cancel', {method: 'POST', body: '{}'});
  } catch (error) {
    rec.cancelSent = false;
    rec.stopping = false;
    if (state.chatTurn === rec) cxTurnStatusText('Could not confirm stop. Still checking the reply…');
  }
}

async function cxStop() {
  const rec = state.chatTurn;
  if (!rec) {
    state.chatController?.abort();
    return;
  }
  rec.stopping = true;
  cxTurnStatusText('Stopping…');
  await cxTurnCancel(rec);
}

// Page load: a turn that was still going when the page closed is followed again; a finished one shows its reply once.
async function cxResumeTurn() {
  const rec = cxTurnLoad();
  if (!rec || state.thinking || !state.user) return;
  if (state.sessionId && rec.session_id && rec.session_id !== state.sessionId) return;
  const session = state.session;
  const controller = new AbortController();
  if (rec.session_id && !state.sessionId) cxUseSession(rec.session_id);
  state.cxFollow = true; cxLiveTop = null;
  const text = String(rec.body.message || '');
  const outgoing = state.messages.filter(m => m.role === 'user').at(-1)?.reply === text ? null : {role: 'user', reply: text, createdAt: new Date().toISOString()};
  if (outgoing) state.messages.push(outgoing);
  state.thinking = true;
  state.chatController = controller;
  state.chatTurn = rec;
  state.thinkingText = 'Working…';
  render();
  try {
    if (!rec.turn_id) await cxTurnStart(rec, controller);
    if (rec.status === undefined) await cxFollowTurn(rec, controller, session);
    const r = cxTurnResult(rec);
    cxTurnClear();
    if (session !== state.session) return;
    if (r.session_id) cxUseSession(r.session_id);
    if (!(r.message_id && state.messages.some(m => m.id === r.message_id))) pushReply(r);
  } catch (err) {
    cxTurnClear();
    if (rec.status === 'cancelled') controller.abort();
    if (session === state.session && !controller.signal.aborted) {
      const mark = outgoing || state.messages.filter(m => m.role === 'user').at(-1);
      if (mark) { mark.failed = true; mark.errorText = err.message || 'Could not send'; mark.retryPayload = cxRetryPayload(text, [], rec.body, (!rec.status && !cxDefinite(err)) ? rec.request_id : ''); }
      notify(err.message, true);
    } else if (session === state.session) cxStopped(outgoing || state.messages.filter(m => m.role === 'user').at(-1), rec.live?.text);
  } finally {
    if (session === state.session) {
      state.chatController = null; state.chatTurn = null; state.thinking = false; state.thinkingText = '';
      if (!state.cxFollow) state.keepScroll = true;
      render();
    }
  }
}

// Stop keeps the words that had arrived on the screen, plainly marked. They are not part of the saved conversation.
function cxStopped(message, shown) {
  if (message) message.stopped = true;
  if (shown) state.messages.push({role: 'assistant', reply: cxHalfWritten(shown), partial: true});
}

// What Retry needs. The very same request id is only reused together with the very same stored body (including the
// revision), because the server refuses a known id that arrives with different content (409). Without the stored body
// the retry gets a NEW request id.
function cxRetryPayload(text, files, body, requestId) {
  const keep = !!(requestId && body && typeof body === 'object');
  const revision = keep && body.revision ? {mode: body.revision, replyId: body.revise_reply_id} : null;
  return {text, files, revision, requestId: keep ? requestId : '', body: keep ? body : null};
}

// Keep upload identity only while the original File remains in this tab's retry state.
const cxIntakeAttempts = new WeakMap();

// Keep key and encoded bytes only with the in-memory File; a new selection gets a fresh key even if bytes match.
const cxExpenseReceiptAttempts = new WeakMap();
async function cxUploadExpenseReceipt(file) {
  const scope = JSON.stringify([state.session, state.user?.username, state.sessionId, state.scope?.project_id]);
  let attempt = cxExpenseReceiptAttempts.get(file);
  if (attempt && attempt.scope !== scope) throw new Error('The conversation changed. Select the receipt again before retrying.');
  if (!attempt) {
    const key = globalThis.crypto?.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
    attempt = {scope, key};
    cxExpenseReceiptAttempts.set(file, attempt);
  }
  if (!attempt.encoded) {
    const enc = await encodeFile(await cxCompressImage(file));
    if (scope !== JSON.stringify([state.session, state.user?.username, state.sessionId, state.scope?.project_id])) {
      throw new Error('The conversation changed. Select the receipt again before retrying.');
    }
    attempt.encoded = {filename: enc.filename, base64: enc.base64};
  }
  const saved = await api('/api/expense-images', {method: 'POST', body: JSON.stringify({
    ...attempt.encoded, request_key: attempt.key,
  })});
  attempt.id = saved.id;
  return saved;
}

// The bill for an expense still waiting on its card. It becomes part of the draft, so the person approves both together.
async function cxAttachBill(input) {
  const file = input.files?.[0], cardId = Number(input.dataset.card), itemId = Number(input.dataset.cxBill);
  input.value = '';
  if (!file || state.thinking) return;
  const thread = state.sessionId, label = input.closest('label');
  const find = () => state.messages.flatMap(m => Number(m.card?.id) === cardId ? m.card.items : []).find(row => row.id === itemId);
  if (!['image/jpeg', 'image/png', 'image/webp', 'application/pdf'].includes(file.type)) { notify('Attach a JPG, PNG, WebP or PDF.', true); return; }
  input.disabled = true;
  if (label) label.querySelector('span').textContent = 'Attaching…';
  try {
    const saved = await cxUploadExpenseReceipt(file);
    const item = find();
    if (thread !== state.sessionId || !item) return;
    await api('/api/tickets/items/' + itemId, {method: 'PATCH', body: JSON.stringify({after: {...item.after, receipt_ids: [...(item.after.receipt_ids || []), saved.id]}, note: ''})});
    if (thread !== state.sessionId) return;
    await reloadCard();
    notify('The bill is on the draft. Approve the card to save both.');
  } catch (error) { notify(error.message, true); }
  finally { if (thread === state.sessionId) { state.keepScroll = true; render(); } }
}

async function cxSendProjectAttachment(file) {
  const scope = () => JSON.stringify([state.session, state.user?.username, state.sessionId, state.scope?.project_id]);
  const original = scope();
  const check = () => {
    if (original !== scope()) throw new Error('The conversation changed. Check the original project’s Inbox before retrying.');
  };
  let pending = cxIntakeAttempts.get(file);
  if (pending && pending.scope !== original) {
    throw new Error('This upload belongs to another conversation or project. Open its Inbox to review it.');
  }
  if (!pending) {
    const body = await encodeFile(await cxCompressImage(file));
    check();
    const source = await api('/api/intake/upload', {method: 'POST', body: JSON.stringify(body)});
    pending = {scope: original, id: source.id};
    cxIntakeAttempts.set(file, pending);
  }
  check();
  try {
    return await api('/api/chat/attachment', {method: 'POST', body: JSON.stringify({
      intake_id: pending.id, session_id: state.sessionId, project_id: state.scope.project_id,
    })});
  } catch (error) {
    if (error?.status === 409) throw new Error('This upload already has a draft. Open Inbox or Tickets to review it. Do not upload it again.');
    throw error;
  }
}

async function sendChat(content, retryFiles = null, replaceIndex = -1, revision = null, requestId = '', storedBody = null) {
  const v = String(content ?? '').trim();
  const attached = revision ? [] : retryFiles ? retryFiles.slice() : state.attachments.slice();
  const files = attached.map(a => (a && a.file ? a.file : a));
  if ((!v && !files.length) || state.thinking) return;
  if (state.cxPendingFileReminder && !files.length) {
    notify('Reattach the file or remove its reminder before sending.', true);
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    // Do not stage a turn or write files while offline. Retry stays attached to its original message.
    notify('You’re offline. Nothing was sent. Reconnect and send again. Closing this tab may lose unsent text or files.', true);
    return;
  }
  // Records picked with @ belong to this message; a retry or a new version of it keeps the ones it was sent with.
  const revised = revision ? state.messages.find((m, i) => m.role === 'user' && state.messages[i + 1]?.id === revision.replyId) : null;
  const earlier = replaceIndex >= 0 ? state.messages[replaceIndex]?.mentions : revision?.mode === 'regenerate' ? revised?.mentions : null;
  const mentions = (earlier || (retryFiles ? [] : state.mentions) || []).slice();
  // What was open when it was first asked; a retry asks about the same thing.
  const about = replaceIndex >= 0 ? state.messages[replaceIndex]?.about : revision?.mode === 'regenerate' ? revised?.about : cxOnScreen();
  const outgoing = {role: 'user', reply: v || 'Attached files', files: files.map(f => f.name), mentions, about, createdAt: new Date().toISOString()};
  const session = state.session;
  const receiptTypes = ['image/jpeg', 'image/png', 'image/webp', 'application/pdf'];
  const withWords = Boolean(files.length && v && files.length <= 5 && files.every(f => receiptTypes.includes(f.type)));
  const controller = files.length && !withWords ? null : new AbortController();
  if (replaceIndex >= 0 && state.messages[replaceIndex]) state.messages.splice(replaceIndex, 1, outgoing);
  else state.messages.push(outgoing);
  if (!retryFiles && !(revision?.mode === 'regenerate')) { cxForgetComposer(); state.draftText = ''; state.mentions = []; cxClearAttachments(); }
  state.cxFollow = true; cxLiveTop = null;
  cxTouch();
  state.thinking = true;
  state.chatController = controller;
  state.feedbackFor = null;
  state.chatRevision = null;
  state.thinkingText = files.length ? (files.length === 1 ? 'Uploading attachment…' : `Uploading ${files.length} attachments…`) : 'Thinking…';
  render();
  try {
    let r;
    const activeTaskId = cxTaskId();
    const reuse = !!(requestId && storedBody);
    const chatBody = reuse ? storedBody : {
      message: v, session_id: state.sessionId,
      ...(state.scope?.project_id ? {project_id: state.scope.project_id} : {}),
      ...(activeTaskId ? {active_task_id: activeTaskId} : {}),
      ...(mentions.length ? {mentions: mentions.map(m => ({kind: m.kind, id: m.id}))} : {}),
      ...(about ? {on_screen: cxScreenBody(about)} : {}),
      ...(revision ? {revision: revision.mode, revise_reply_id: revision.replyId} : {}),
    };
    if (!v && files.length === 1 && ['image/jpeg', 'image/png', 'application/pdf'].includes(files[0].type)) {
      if (!state.scope?.project_id) throw new Error('Choose the project before sending this photo or PDF.');
      r = await cxSendProjectAttachment(files[0]);
    } else if (withWords) {
      // Words plus photos or PDFs. A question is answered from what is written in them; anything else makes a draft that
      // holds them as its receipt. Both go the same way as a typed message, so the reply can be watched, stopped and resumed.
      if (!reuse) {
        chatBody.attachment_ids = [];
        for (const f of files) {
          chatBody.attachment_ids.push((await cxUploadExpenseReceipt(f)).id);
          if (controller.signal.aborted) throw new DOMException('', 'AbortError');
        }
      }
      r = await cxSendTextTurn(chatBody, controller, session, reuse ? requestId : '');
      const linked = new Set((r.preview?.items || []).flatMap(item => item.after?.receipt_ids || []));
      if (!r.read_files && (chatBody.attachment_ids || []).some(id => !linked.has(id))) {
        r.reply += '\n\nThe file uploaded, but it was not linked to this change.';
      }
    } else if (files.length) {
      const attachments = [];
      for (const f of files) attachments.push(await encodeFile(await cxCompressImage(f)));
      r = await api('/api/new-types/intake', {method: 'POST', body: JSON.stringify({text: v || 'Attached files', session_id: state.sessionId, attachments})});
      r = {...r, reply: `I've kept ${files.length === 1 ? 'that file' : 'those files'} unchanged for review. To draft an expense from a receipt photo right away, include a short note (for example, "Paid ₹1,200 to Ravi").`};
    } else {
      r = await cxSendTextTurn(chatBody, controller, session, reuse ? requestId : '');
    }
    if (session !== state.session) return;
    cxUseSession(r.session_id);
    cxTouch();
    outgoing.id = r.user_message_id;
    if (r.replaced_messages?.length) {
      state.messages = state.messages.filter(message => !r.replaced_messages.includes(message.id));
    }
    pushReply(r);
  } catch (err) {
    if (session === state.session) {
      if (controller?.signal.aborted) {
        cxStopped(outgoing, controller.shown);
      } else {
        outgoing.failed = true;
        outgoing.errorText = err.message || 'Could not send';
        outgoing.retryPayload = cxRetryPayload(v, files, err.requestBody, err.requestId || '');
        if (!outgoing.retryPayload.requestId) outgoing.retryPayload.revision = revision;
        notify(err.message, true);
      }
    }
  } finally {
    if (session === state.session) {
      state.chatController = null;
      state.thinking = false;
      state.thinkingText = '';
      if (!state.cxFollow) state.keepScroll = true;
      render();
      if (state.messages.at(-1)?.card) refresh();
    }
  }
}

async function reloadCard() {
  if (!state.sessionId) return;
  const thread = state.sessionId;
  const session = state.session;
  const h = await api('/api/chat/history/' + encodeURIComponent(state.sessionId));
  if (thread !== state.sessionId || session !== state.session) return;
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

let cxOpeningSession = 0;
async function openSession(id) {
  const request = ++cxOpeningSession;
  const session = state.session;
  const previous = state.sessionId;
  const h = await api('/api/chat/history/' + encodeURIComponent(id));
  if (request !== cxOpeningSession || session !== state.session || previous !== state.sessionId) return;
  if (previous !== id) {
    const selectedFileNeedsCue = state.attachments.length > 0 || state.cxPendingFileReminder;
    cxStoreComposer();
    state.draftText = '';
    state.mentions = [];
    state.cxPendingFileReminder = false;
    cxClearAttachments();
    state.sessionId = id;
    try { sessionStorage.setItem('studioos-chat-id', id); } catch (e) {}
    cxRestoreComposer();
    if (selectedFileNeedsCue) { state.cxPendingFileReminder = true; cxStoreComposer(); }
  } else if (!state.draftText && !state.attachments.length && !state.cxPendingFileReminder) {
    cxRestoreComposer();
  }
  state.memoryForgotten = !!h.memory_forgotten;
  state.messages = h.messages.filter(m => !m.superseded).map(m => ({role: m.speaker === 'user' ? 'user' : m.speaker === 'system' ? 'system' : 'assistant', id: m.id, reply: cleanStored(m.content), links: m.links || [], sources: m.sources || [], sourcesHidden: !!m.sources_hidden, figures: m.figures, blocks: m.blocks || [], blocksHidden: m.blocks_unavailable === true, recordCards: m.record_cards, recordSummary: m.record_summary, refreshed: m.refreshed === true, feedback: m.feedback, afterSaving: !!m.after_saving, createdAt: m.created_at || ''}));
  if (state.messages.at(-1)?.role === 'assistant') state.messages.at(-1).suggestions = h.suggestions || [];
  state.feedbackFor = null;
  state.chatRevision = null;
  const extra = h.card ? {card: h.card, ask: h.ask || []} : h.build_request ? {build_request: h.build_request} : null;
  if (extra) {
    const firstAfter = state.messages.findIndex(m => m.afterSaving);
    const roles = state.messages.map(m => m.role);
    const before = firstAfter >= 0 ? roles.slice(0, firstAfter) : roles;
    const made = h.card?.made_at_message ? state.messages.findIndex(m => m.role === 'assistant' && Number(m.id) > Number(h.card.made_at_message)) : -1;
    const last = made >= 0 && made < before.length ? made : before.lastIndexOf('assistant');
    if (last >= 0) Object.assign(state.messages[last], extra); else state.messages.push({role: 'assistant', reply: '', ...extra});
  }
  state.historyOpen = false;
  cxTouch();
  render();
}

async function restoreConversation() {
  if (!state.sessionId || state.messages.length) return;
  const lastActive = cxLastActive();
  try { await openSession(state.sessionId); cxStartNewIfOver(lastActive); } catch (e) { state.sessionId = ''; try { sessionStorage.removeItem('studioos-chat-id'); } catch (x) {} }
}

let recognition = null;
async function toggleMic() {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Speech) return;
  if (state.listening && recognition) { recognition.stop(); return; }
  let told = false; try { told = localStorage.getItem('studioos-voice-notice') === '1'; } catch (e) {}
  if (!told) {
    if (!await askConfirm("Voice is turned into text by your phone's or browser's own speech service (Apple on iPhone, Google on Chrome). Continue?")) return;
    try { localStorage.setItem('studioos-voice-notice', '1'); } catch (e) {}
  }
  recognition = new Speech();
  recognition.lang = 'en-IN'; recognition.interimResults = true; recognition.continuous = false;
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
  if (a === 'new-conversation') { e.stopImmediatePropagation(); if (state.thinking) return; cxClearConversation(); if (!cxIsActive()) state.view = 'assistant'; render(); if (!cxSmallScreen()) $('chatInput')?.focus(); return; }
  e.stopImmediatePropagation();
  if (state.thinking && ['cx-history','cx-open-session'].includes(a)) { notify('Wait for the reply to finish, or stop it first.'); return; }
  try {
    if (a === 'cx-stop') { cxStop(); return; }
    if (a === 'cx-starter') { sendChat(b.dataset.text); return; }
    if (a === 'cx-rail') {
      try { localStorage.setItem('studioos-chat-rail', cxRailOpen() ? 'closed' : 'open'); } catch (x) {}
      state.keepScroll = true;
      render();
      document.querySelector('[data-action="cx-rail"]')?.focus();
      return;
    }
    if (a === 'cx-plus') { cxPopClose(); cxPlusMenu($('cxPlusMenu').hidden); return; }
    if (a === 'cx-attach') { cxPlusMenu(false); $('chatFiles')?.click(); return; }
    if (a === 'cx-explore') { cxPlusMenu(false); cxExplore(); return; }
    if (a === 'cx-choose-draft') { cxChooseDraft(); return; }
    if (a === 'cx-mention') { cxPlusMenu(false); cxTypeInto('@'); return; }
    if (a === 'cx-pick') { cxPopPick(Number(b.dataset.i)); return; }
    if (a === 'cx-task-off') { state.cxTask = null; b.closest('.cx-ctx')?.remove(); $('chatInput')?.focus(); return; }
    if (a === 'cx-screen-off') { state.cxScreenOff = cxScreenKey(cxOnScreen()); cxRefreshScreen(); $('chatInput')?.focus(); return; }
    if (a === 'cx-unmention') { cxDropMention(Number(b.dataset.i)); return; }
    if (a === 'cx-table-more') {
      const block = b.closest('.cx-block'), open = b.getAttribute('aria-expanded') !== 'true';
      block.querySelectorAll('tr[data-more]').forEach(row => { row.hidden = !open; });
      b.setAttribute('aria-expanded', String(open));
      b.textContent = open ? 'Show fewer' : b.dataset.label;
      return;
    }
    if (a === 'cx-hmenu') { state.historyMenu = state.historyMenu === b.dataset.id ? '' : b.dataset.id; cxDrawHistoryList(); document.querySelector(`[data-action="cx-hmenu"][data-id="${CSS.escape(b.dataset.id)}"]`)?.focus(); return; }
    if (a === 'cx-pin') {
      const row = (state.sessionHits?.rows || []).concat(state.sessions).find(s => s.id === b.dataset.id);
      state.historyMenu = '';
      await cxChangeSession(b.dataset.id, {pinned: !row?.pinned});
      notify(row?.pinned ? 'Chat unpinned.' : 'Chat pinned to the top.');
      return;
    }
    if (a === 'cx-rename') { cxRenameChat(b.dataset.id); return; }
    if (a === 'cx-dismiss-file-reminder') { state.cxPendingFileReminder = false; cxStoreComposer(); render(); return; }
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
        state.chatRevision = {mode: 'edit', replyId: reply.id, draft: state.draftText, mentions: state.mentions};
        state.draftText = previous.reply;
        state.mentions = (previous.mentions || []).slice();
        state.keepScroll = true;
        render();
        $('chatInput')?.focus();
      }
      return;
    }
    if (a === 'cx-cancel-message-edit') {
      state.draftText = state.chatRevision?.draft || '';
      state.mentions = state.chatRevision?.mentions || [];
      state.chatRevision = null;
      state.keepScroll = true;
      render();
      $('chatInput')?.focus();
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
    if (a === 'cx-sample') { const s = CX_SAMPLES[Number(b.dataset.i)]; if (s.send) sendChat(s.send); else if (s.form) await cxOpenQuickForm(s.form); else { state.draftText = s.fill; render(); const t = $('chatInput'); t?.focus(); t?.setSelectionRange(t.value.length, t.value.length); } return; }
    if (a === 'cx-history') { state.historyOpen = true; render(); await cxLoadSessions(); return; }
    if (a === 'cx-history-close') { state.historyOpen = false; render(); document.querySelector('[data-action="cx-history"]')?.focus(); return; }
    if (a === 'cx-forget-memory') {
      const chatId = state.sessionId;
      if (!chatId || state.thinking || !await askConfirm('Stop using this chat as memory? Its messages will stay in history.')) return;
      await api('/api/chat/forget', {method: 'POST', body: JSON.stringify({session_id: chatId})});
      if (state.sessionId === chatId) { state.memoryForgotten = true; render(); }
      return;
    }
    if (a === 'cx-hfilter') {
      state.historyFilter = b.dataset.filter || 'all';
      document.querySelectorAll('.cx-hfilter').forEach(f => { const on = f.dataset.filter === state.historyFilter; f.classList.toggle('active', on); f.setAttribute('aria-pressed', String(on)); });
      cxDrawHistoryList();
      return;
    }
    if (a === 'cx-open-session') { await openSession(b.dataset.id); return; }
    if (a === 'cx-clear-scope') { ovSetScope(null); render(); return; }
    if (a === 'cx-jump-bottom') { const sc = $('chatMessages'); if (sc) sc.scrollTop = sc.scrollHeight; cxUpdateJump(); return; }
    if (a === 'cx-copy') {
      const m = state.messages[Number(b.dataset.i)];
      if (m && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(plain(m.reply));
        notify('Copied to clipboard.');
        b.setAttribute('aria-pressed', 'true');
        const span = b.querySelector('span');
        if (span) span.textContent = 'Copied';
        setTimeout(() => {
          b.removeAttribute('aria-pressed');
          if (span) span.textContent = 'Copy';
        }, 1800);
      }
      return;
    }
    if (a === 'cx-retry') {
      const idx = Number(b.dataset.i), m = state.messages[idx];
      if (m?.retryPayload) await sendChat(m.retryPayload.text, m.retryPayload.files, idx, m.retryPayload.revision, m.retryPayload.requestId || '', m.retryPayload.body || null);
      return;
    }
    if (a === 'cx-dismiss-failed') { state.messages.splice(Number(b.dataset.i), 1); state.keepScroll = true; render(); return; }
    if (a === 'cx-mic') { toggleMic(); return; }
    if (a === 'cx-unattach') { cxRemoveAttachment(Number(b.dataset.i)); return; }
    if (a === 'cx-reply-hint') { $('chatInput')?.focus(); return; }
    if (a === 'cx-menu') { if (window.matchMedia('(max-width:599px)').matches) { switchView('me'); return; } $('sidebar').classList.toggle('open'); return; }
    if (a === 'cx-next') {
      const step = state.messages[Number(b.dataset.i)]?.next?.[Number(b.dataset.j)];
      if (step?.form) await cxOpenQuickForm(step.form, step.project_id);
      else if (step?.open) openProject(step.open);
      return;
    }
    if (a === 'cx-open-form') { await cxOpenForm(Number(b.dataset.card), Number(b.dataset.item)); return; }
    if (a === 'cx-discard-draft') {
      const card = [...state.messages].reverse().find(m => m.card && Number(m.card.id) === Number(b.dataset.id))?.card;
      const pending = (card?.items || []).filter(x => x.status === 'pending');
      if (!pending.length) return;
      if (!await askConfirm('Discard this draft? Nothing was saved.')) return;
      b.disabled = true;
      try {
        for (const it of pending) await api(`/api/tickets/items/${Number(it.id)}/reject`, {method: 'POST', body: JSON.stringify({note: 'Discarded from the chat'})});
        await reloadCard();
        state.keepScroll = true;
        render(); refresh();
        notify('Draft discarded.');
      } catch (err) { b.disabled = false; notify(err.message, true); }
      return;
    }
    if (a === 'cx-balance-company') {
      const last = state.messages.at(-1);
      const index = Number(b.closest('.cx-after')?.dataset.i);
      if (index !== state.messages.length - 1 || state.thinking) return;
      const choice = last?.balanceChoices?.[Number(b.dataset.index)];
      if (choice && !state.draftText && !state.attachments.length) await sendChat(choice.request);
      else if (choice) notify('Finish your current message before choosing a company.');
      return;
    }
    if (a === 'cx-answer') {
      const msg = [...state.messages].reverse().find(m => m.ask?.some(x => x.id === b.dataset.ask));
      const ask = msg?.ask.find(x => x.id === b.dataset.ask); const choice = ask?.choices[Number(b.dataset.j)];
      if (!choice) return;
      if (ask.tap && ask.field && ask.item_id) await cxTapAnswer(ask, choice, b);
      else sendChat(String(choice.value));   // any other detail of a draft is answered in its form, never here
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
        await cxRefreshCards();
        const savedCard = [...state.messages].reverse().find(m => Number(m.card?.id) === id)?.card;
        const next = b.dataset.cardToken ? [] : cxNextSteps(savedCard?.items, state.projects);
        const n = (r.committed_records || []).length;
        state.messages.push({role: 'assistant', reply: `Saved. ${n === 1 ? 'The record is' : n + ' records are'} now in StudioOS${isAdmin() ? ', and you can undo it from the card' : ''}.`, reveal: !REDUCED_MOTION, next});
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
    if (a === 'cx-build-answer') { cxOpenBuildQuestions(Number(b.dataset.id)); return; }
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
    if (a === 'cx-undo') {
      if (!await askConfirm('Undo this save? The history will keep a record of the change.')) return;
      const undo=await api(`/api/tickets/${Number(b.dataset.id)}/reverse`, {method: 'POST', body: JSON.stringify({reason: 'Undone from the chat after saving'})});
      notify('Ticket #'+undo.ticket_id+' opened. Review it to undo this save.');
      await reloadCard();
      state.messages.push({role: 'assistant', reply: 'I opened an undo request. Review and approve it to undo the saved change.', reveal: !REDUCED_MOTION});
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
  if (form.id === 'chatForm') {
    e.preventDefault(); e.stopImmediatePropagation();
    const inp = form.querySelector('#chatInput') || $('chatInput');
    if (inp && cxSmallScreen() && !state.thinking) inp.blur();      // the phone's keyboard makes room for the reply
    sendChat(inp ? inp.value : '', null, -1, state.chatRevision);
  }
}, true);

document.addEventListener('input', e => {
  if (e.target.id === 'chatInput') {
    state.draftText = e.target.value;
    cxCheckMentions();
    cxStoreComposer();
    sizeInput();
    cxPopFor(e.target);
    const sendBtn = e.target.closest('form')?.querySelector('#chatSend') || $('chatSend');
    if (sendBtn) sendBtn.disabled = !cxCanSend();
  } else if (e.target.id === 'cxHistorySearch') {
    state.historyQuery = e.target.value;
    cxSearchHistory();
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
document.addEventListener('change', event => { if (event.target.matches?.('[data-cx-bill]')) cxAttachBill(event.target); });
const _render = render;
render = function () {
  document.body.classList.toggle('chat-mode', state.view === 'assistant');
  const place = $('chatMessages')?.scrollTop;                   // a redraw builds the list again, starting from the top
  const typing = document.activeElement?.id === 'chatInput' && state.view === 'assistant' ? document.activeElement : null;
  const caret = typing && [typing.selectionStart, typing.selectionEnd];
  _render();
  if (typing && !typing.isConnected && $('chatInput')) { $('chatInput').focus({preventScroll: true}); $('chatInput').setSelectionRange(...caret); }
  const kept = state.keepScroll && place;
  afterChatRender();                                           // fills in the messages, so only now is there somewhere to scroll to
  if (kept) { $('chatMessages')?.scrollTo({top: place, behavior: 'instant'}); cxUpdateJump(); }
};
// The reminders, updates and morning brief are drawn on Ask Sensy and on "Waiting for a place" only. They are the slowest lists to put
// together, so they are read when one of those screens is open and not after every save on another screen.
const CX_EXTRA_VIEWS = ['assistant', 'newtypes'];
const cxExtras = {stale: true, seq: 0};
async function cxLoadExtras() {
  const session = state.session, seq = ++cxExtras.seq;
  const [waiting, recordTypes, alerts, brief] = await Promise.allSettled([
    api('/api/waiting'), api('/api/record-types'), api('/api/chat/alerts'),
    state.user.role === 'viewer' ? Promise.resolve(null) : api('/api/my-work/brief'),
  ]);
  if (state.session !== session || seq !== cxExtras.seq) return;
  if (waiting.status === 'fulfilled') state.waiting = waiting.value;
  if (recordTypes.status === 'fulfilled') state.recordTypes = recordTypes.value;
  if (alerts.status === 'fulfilled') state.chatAlerts = alerts.value;
  if (brief.status === 'fulfilled' && brief.value) state.myworkBrief = brief.value;
  cxExtras.stale = [waiting, recordTypes, alerts, brief].some(r => r.status === 'rejected');
  if (state.view !== 'assistant' || !state.messages.length) render();
}
const _refresh = refresh;
refresh = async function () {
  cxExtras.stale = true;
  await _refresh();
  if (state.user && !state.mustSetup2fa && CX_EXTRA_VIEWS.includes(state.view)) await cxLoadExtras();
  await restoreConversation();
  cxRestoreComposer();
  if (state.view === 'assistant') render();
  cxResumeTurn();
};
const _cxExtrasSwitch = switchView;
switchView = function (view) {
  const out = _cxExtrasSwitch.apply(this, arguments);
  if (cxExtras.stale && state.user && !state.mustSetup2fa && CX_EXTRA_VIEWS.includes(state.view)) cxLoadExtras();
  return out;
};

document.addEventListener('click', e => {
  if (e.target.closest('#navLogout')) signOut();
  const briefClose = e.target.closest('[data-action="cx-brief-close"]');
  if (briefClose) {
    cxMarkBriefSeen(briefClose.dataset.date);
    render();
    return;
  }
  const briefAsk = e.target.closest('[data-action="cx-brief-ask"]');
  if (briefAsk && !state.thinking) {
    cxMarkBriefSeen(briefAsk.dataset.date);
    sendChat(CX_BRIEF_QUESTION);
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
  if (!drawer || state.ov || document.querySelector('dialog[open]')) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    drawer.querySelector('[data-action="cx-history-close"]')?.click();
  } else if (event.key === 'Tab') {
    const buttons = [...drawer.querySelectorAll('button:not(:disabled), input')];
    const first = buttons[0], last = buttons.at(-1);
    if ((event.shiftKey && document.activeElement === first) || (!event.shiftKey && document.activeElement === last)) {
      event.preventDefault();
      (event.shiftKey ? last : first)?.focus();
    }
  }
});

/* ------------------------------------------------------------------ @ for a record, / for an action */
function cxSmallScreen() { return window.matchMedia('(max-width: 700px)').matches; }
function cxPlusMenu(open) {
  const menu = $('cxPlusMenu'), button = document.querySelector('[data-action="cx-plus"]');
  if (!menu || !button) return;
  menu.hidden = !open;
  button.setAttribute('aria-expanded', String(open));
  if (open) menu.querySelector('button')?.focus();
}
// Put a character in the message box as if it had been typed there.
function cxTypeInto(text) {
  const box = $('chatInput');
  if (!box) return;
  const at = box.selectionStart ?? box.value.length, before = box.value.slice(0, at);
  const add = (before && !/\s$/.test(before) ? ' ' : '') + text;
  box.value = before + add + box.value.slice(at);
  box.focus();
  box.setSelectionRange(at + add.length, at + add.length);
  box.dispatchEvent(new Event('input', {bubbles: true}));
}

// One small list above the message box: records after @, actions and screens after / at the start of a message.
const cxPop = {kind: '', start: 0, items: [], index: 0, asked: 0, timer: 0};
/* What the person has open next to the chat: an invoice or bill they asked about, the open contact, or the open report. It is shown as a
   label they can remove, and goes with each message so "this" means it. The server reads it again as this person. */
function cxOnScreen() {
  let open = state.cxAbout?.view === state.view ? state.cxAbout : null;
  if (!open && state.view === 'party' && state.bk?.partyId) {
    const party = state.bk.party?.party;
    open = {kind: 'party', id: Number(state.bk.partyId), label: party?.id === state.bk.partyId ? party.name : 'This contact'};
  }
  if (!open && state.view === 'reports' && state.rp?.entityId && state.rp.opts) {
    const {tab} = state.rp, query = rpReportFilters(tab), filters = {};
    for (const key of ['date_from', 'date_to', 'as_of', 'year_month']) if (/^\d{4}-\d{2}(-\d{2})?$/.test(query.get(key) || '')) filters[key] = query.get(key);
    if (query.get('project_id')) filters.project_id = Number(query.get('project_id'));
    open = {kind: 'report', report: RP_REPORT_PATHS[tab].split('/').pop(), entity_id: Number(state.rp.entityId), ...filters, label: RP_NAMES.find(r => r[0] === tab)[1]};
  }
  return open && cxScreenKey(open) !== state.cxScreenOff ? open : null;
}
// The task the person asked about. It goes with their messages until they take its label off, close the panel or open another screen.
function cxTaskId() {
  return state.cxTask?.view === state.view ? Number(state.cxTask.id) || null : null;
}
const cxScreenKey = open => open ? open.kind + ':' + (open.report || open.id) : '';
const cxScreenBody = ({label, view, ...open}) => open;
function cxScreenChip() {
  const open = cxOnScreen();
  return open ? `<span class="cx-ctx-name" title="Sensy knows this is open">${cxIcon('eye', 14, '')}${esc(open.label)}</span><button type="button" data-action="cx-screen-off" aria-label="Do not use ${esc(open.label)}">${cxIcon('close', 12, '✕')}</button>` : '';
}
function cxRefreshScreen() {
  const chip = $('cxScreen');
  if (!chip) return;
  chip.hidden = !cxOnScreen();
  chip.innerHTML = cxScreenChip();
}
function cxAskAbout(open) {
  state.cxAbout = {...open, view: state.view};
  state.cxScreenOff = '';
  if (state.view === 'assistant') render();
  senseOpenAskDrawer();
  if (state.view !== 'assistant' && SENSE_DRAWER.kind !== 'ask') state.cxAbout = null;      // they kept the form they were filling in
  else if (!matchMedia('(pointer: coarse)').matches) requestAnimationFrame(() => $('chatInput')?.focus());      // after the panel has opened; on a phone the keyboard would cover it
}
const CX_MENTION_KINDS = {project: 'Project', task: 'Task', snag: 'Site issue', site_report: 'Site report', document: 'File', party: 'Contact', invoice: 'Client invoice', bill: 'Supplier bill'};
function cxPopWord(box) {
  const before = box.value.slice(0, box.selectionStart ?? box.value.length);
  const command = /^\/([^\n/]{0,40})$/.exec(before);
  if (command) return {kind: '/', q: command[1].trim(), start: 0};
  const record = /(?:^|\s)@([^\n@]{0,40})$/.exec(before);
  if (!record || record[1].trim().split(/\s+/).length > 5) return null;
  const start = before.length - record[1].length - 1;
  if (state.mentions.some(m => before.slice(start).startsWith('@' + m.label))) return null;       // already picked: this is the rest of the sentence
  return {kind: '@', q: record[1].trim(), start};
}
function cxPopFor(box) {
  const word = cxPopWord(box);
  clearTimeout(cxPop.timer);
  const asked = ++cxPop.asked;
  if (!word) { cxPopClose(); return; }
  Object.assign(cxPop, {kind: word.kind, start: word.start});
  if (word.kind === '/') { cxCommands(word.q, asked); return; }
  if (word.q.length < 2) {
    const wanted = word.q.toLowerCase();
    cxPopShow((state.projects || []).filter(p => p.name.toLowerCase().includes(wanted)).slice(0, 6)
      .map(p => ({kind: 'project', id: p.id, title: p.name, detail: 'Project'})), 'Type a name or number to find a project, task, file, contact, invoice or bill.');
    return;
  }
  cxPop.timer = setTimeout(async () => {
    let groups;
    try { groups = (await api('/api/search?mention=true&q=' + encodeURIComponent(word.q))).groups; }
    catch (error) { groups = {}; }
    if (asked !== cxPop.asked) return;
    const found = Object.values(groups).flatMap(rows => rows.filter(r => CX_MENTION_KINDS[r.type]).slice(0, /^(invoice|bill)s?\b/i.test(word.q) ? 8 : 4))
      .map(r => ({kind: r.type, id: r.id, title: r.title, detail: [CX_MENTION_KINDS[r.type], r.type === 'project' ? '' : r.detail].filter(Boolean).join(' · ')}));
    cxPopShow(found.slice(0, 24), found.length ? '' : 'Nothing found with that name.');
  }, 180);
}
async function cxCommands(q, asked) {
  if (!state.cxCatalog || state.cxCatalog.user !== state.user?.username) {
    const user = state.user?.username;
    cxPopShow([], 'Loading…');
    try { state.cxCatalog = {user, ...await api('/api/ai/config?discover=true')}; }
    catch (error) { if (asked === cxPop.asked) cxPopShow([], 'Could not load actions. Try again.'); return; }
    if (asked !== cxPop.asked) return;
  }
  const {actions = [], screens = [], legacy = []} = state.cxCatalog;
  const rows = cxSamplesForRole().filter(s => s.form).map(s => ({title: s.label, detail: s.hint, form: s.form}))
    .concat([...actions, ...legacy].filter(x => !x.view).map(x => ({title: x.label, detail: x.about || 'Ask Sensy', prompt: x.prompt || x.label})),
      screens.concat(actions.filter(x => x.view)).map(x => ({title: x.label, detail: 'Open screen', view: x.view})));
  const words = q.toLowerCase().split(/\s+/).filter(Boolean), seen = new Set();
  const hits = rows.filter(r => {
    const key = r.title.toLowerCase();
    if (seen.has(key) || !words.every(w => (key + ' ' + r.detail.toLowerCase()).includes(w))) return false;
    seen.add(key);
    return true;
  });
  hits.sort((x, y) => Number(!x.title.toLowerCase().startsWith(q.toLowerCase())) - Number(!y.title.toLowerCase().startsWith(q.toLowerCase())));
  cxPopShow(hits.slice(0, 40), hits.length ? '' : 'No matching action or screen.');
}
function cxPopShow(items, note = '') {
  const pop = $('cxPop'), box = $('chatInput');
  if (!pop || !box) return;
  Object.assign(cxPop, {items, index: 0});
  pop.innerHTML = (items.length ? `<div class="cx-pop-list" id="cxPopList" role="listbox" aria-label="${cxPop.kind === '@' ? 'Records' : 'Actions and screens'}">${items.map((r, i) =>
    `<div class="cx-pop-item${i ? '' : ' on'}" id="cxPop${i}" role="option" aria-selected="${!i}" data-action="cx-pick" data-i="${i}"><strong>${esc(r.title)}</strong><span>${esc(r.detail)}</span></div>`).join('')}</div>` : '')
    + (note ? `<p class="cx-pop-note" role="status">${esc(note)}</p>` : '');
  pop.hidden = false;
  if (items.length) { box.setAttribute('aria-controls', 'cxPopList'); box.setAttribute('aria-activedescendant', 'cxPop0'); }
  else { box.removeAttribute('aria-controls'); box.removeAttribute('aria-activedescendant'); }
}
function cxPopClose() {
  cxPop.asked++;
  clearTimeout(cxPop.timer);
  cxPop.items = [];
  const pop = $('cxPop'), box = $('chatInput');
  if (pop) { pop.hidden = true; pop.innerHTML = ''; }
  box?.removeAttribute('aria-controls');
  box?.removeAttribute('aria-activedescendant');
}
function cxPopMove(step) {
  cxPop.index = (cxPop.index + step + cxPop.items.length) % cxPop.items.length;
  document.querySelectorAll('#cxPopList .cx-pop-item').forEach((row, i) => {
    row.classList.toggle('on', i === cxPop.index);
    row.setAttribute('aria-selected', String(i === cxPop.index));
    if (i === cxPop.index) row.scrollIntoView({block: 'nearest'});
  });
  $('chatInput')?.setAttribute('aria-activedescendant', 'cxPop' + cxPop.index);
}
function cxPopPick(index) {
  const row = cxPop.items[index], box = $('chatInput');
  if (!row || !box) return;
  const end = box.selectionStart ?? box.value.length, rest = box.value.slice(end);
  const put = text => { box.value = text + rest; box.setSelectionRange(text.length, text.length); };
  if (cxPop.kind === '@') {
    if (state.mentions.length >= 5) { notify('Five records are the most one message can mention.', true); return; }
    const label = row.title.length > 48 ? row.title.slice(0, 47).trimEnd() + '…' : row.title;
    if (!state.mentions.some(m => m.kind === row.kind && m.id === row.id)) state.mentions.push({kind: row.kind, id: row.id, label});
    put(box.value.slice(0, cxPop.start) + '@' + label + ' ');
  } else put(row.prompt || '');
  state.draftText = box.value;
  cxPopClose();
  cxStoreComposer();
  if (row.view) { switchView(row.view); return; }
  if (row.form) { cxOpenQuickForm(row.form).catch(error => notify(error.message, true)); return; }
  state.keepScroll = true;
  const caret = box.selectionStart;
  render();
  $('chatInput')?.focus();
  $('chatInput')?.setSelectionRange(caret, caret);
}
// A picked record stays only while its name is still in the message.
function cxCheckMentions() {
  const kept = state.mentions.filter(m => state.draftText.includes('@' + m.label));
  if (kept.length === state.mentions.length) return;
  state.mentions = kept;
  document.querySelectorAll('.cx-ctx [data-action="cx-unmention"]').forEach((b, i) => { if (!kept[i] || !b.parentElement.textContent.includes(kept[i].label)) b.parentElement.remove(); });
  document.querySelectorAll('.cx-ctx [data-action="cx-unmention"]').forEach((b, i) => { b.dataset.i = String(i); });
}
function cxDropMention(index) {
  const gone = state.mentions[index];
  if (!gone) return;
  state.mentions.splice(index, 1);
  state.draftText = String(state.draftText || '').replace('@' + gone.label, gone.label);
  cxStoreComposer();
  state.keepScroll = true;
  render();
  $('chatInput')?.focus();
}

function cxRenameChat(id) {
  const row = (state.sessionHits?.rows || []).concat(state.sessions).find(s => s.id === id);
  if (!row) return;
  const dialog = cxDialog('Rename chat', document.body);
  dialog.classList.add('cx-form-panel');
  const form = document.createElement('form');
  form.innerHTML = `<label class="field" for="cxChatName">Name<input class="form-input" id="cxChatName" maxlength="80" value="${esc(row.title)}"></label>
    <p class="cx-fine">Leave it empty to use the automatic name.</p><p role="alert"></p><button type="submit" class="btn btn-primary">Save name</button>`;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    event.stopPropagation();
    const save = form.querySelector('button');
    save.disabled = true;
    try {
      state.historyMenu = '';
      await cxChangeSession(id, {title: form.querySelector('input').value});
      dialog.close();
    } catch (error) { form.querySelector('[role="alert"]').textContent = error.message; save.disabled = false; }
  });
  dialog.querySelector('section').append(form);
  form.querySelector('input').select();
}

// The list is answered before Enter sends the message (app.js), so these run first.
document.addEventListener('keydown', event => {
  if (event.target.id === 'chatInput' && !event.isComposing && !$('cxPop')?.hidden) {
    const key = event.key;
    if (key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); cxPopClose(); return; }
    if (cxPop.items.length && (key === 'ArrowDown' || key === 'ArrowUp')) { event.preventDefault(); cxPopMove(key === 'ArrowDown' ? 1 : -1); return; }
    if (cxPop.items.length && ((key === 'Enter' && !event.shiftKey) || key === 'Tab')) { event.preventDefault(); event.stopImmediatePropagation(); cxPopPick(cxPop.index); return; }
  }
  const menu = $('cxPlusMenu');
  if (menu && !menu.hidden && menu.contains(event.target)) {
    const rows = [...menu.querySelectorAll('button')], at = rows.indexOf(event.target);
    if (event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); cxPlusMenu(false); document.querySelector('[data-action="cx-plus"]')?.focus(); }
    else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); rows[(at + (event.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length].focus(); }
    return;
  }
  // Ctrl+J or Cmd+J opens Sensy beside any screen, and closes it again.
  if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'j' && state.user && !state.mustSetup2fa
      && !document.querySelector('dialog[open]') && typeof senseOpenAskDrawer === 'function') {
    event.preventDefault();
    if (state.view !== 'assistant' && SENSE_DRAWER.open && SENSE_DRAWER.kind === 'ask') { closeSenseDrawer(); return; }
    senseOpenAskDrawer();
    $('chatInput')?.focus();
  }
}, true);
document.addEventListener('pointerdown', event => {
  if (event.target.closest?.('.cx-pop-item')) { event.preventDefault(); return; }       // the message box keeps the cursor
  if (!event.target.closest?.('#cxPop, #chatInput') && $('cxPop') && !$('cxPop').hidden) cxPopClose();
  if (!event.target.closest?.('#cxPlusMenu, [data-action="cx-plus"]') && $('cxPlusMenu') && !$('cxPlusMenu').hidden) cxPlusMenu(false);
});

// Escape closes the Updates box, as it closes every other box over the chat.
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || !state.alertsOpen || state.view !== 'assistant' || state.ov || state.historyOpen || document.querySelector('dialog[open]')) return;
  event.preventDefault();
  state.alertsOpen = false;
  state.keepScroll = true;
  render();
  document.querySelector('[data-action="cx-alerts"]')?.focus();
});
