'use strict';
/* StudioOS navigation: one map for the left menu, the tabs inside each section, the top bar trail and the screens that show up in search.
   The left menu has five places (Home, Inbox, Projects, Money, Settings); each opens a section whose screens are tabs across the top.
   Which places a person sees follows the role rules already in the app (ROLE_MENU in interaction.js, and the finance, approver and
   admin checks). Nothing here grants access: it only decides what to show, and the server still checks every request.
   The first half is plain data and functions (tested with node); the second half wires them to the page. No inline styles (strict CSP). */

const NAV_SECTIONS = [
  {id: 'home', label: 'Home', icon: 'home', tabs: [
    {view: 'home', label: 'Home', words: 'start page what needs me'},
    {view: 'today', label: 'Today', words: 'my day to do morning list'},
    {view: 'mytime', label: 'My time', words: 'timesheet hours log time leave holiday', short: 'Time and leave'},
    {view: 'myclaims', label: 'My claims', words: 'reimbursement expense claim owed to me', inside: 'mytime', short: 'Expense claims'},
    {view: 'insights', label: 'Dashboards', words: 'ask questions charts reports dashboards'},
  ]},
  {id: 'inbox', label: 'Inbox', icon: 'inbox', tabs: [
    {view: 'tickets', label: 'Change requests', words: 'tickets proposals review approve changes'},
    {view: 'approvals', label: 'Approvals', need: 'approver', words: 'approve costs payments money waiting'},
    {view: 'timesheets', label: 'Timesheets', need: 'approver', words: 'time approve hours submitted'},
    {view: 'inbox', label: 'Files to sort', words: 'inbox files photos upload intake sort'},
    {view: 'newtypes', tab: 'waiting', label: 'Waiting for a place', words: 'new kinds of information parked unplaced'},
  ]},
  {id: 'mywork', label: 'My work', icon: 'task', tabs: [
    {view: 'mywork', label: 'My work', words: 'my work today week overdue assigned blocked approvals personal workspace'},
  ]},
  {id: 'projects', label: 'Projects', icon: 'projects', tabs: [
    {view: 'projects', label: 'Projects', words: 'clients sites jobs'},
    {view: 'tasks', label: 'Tasks', words: 'to do assign deadlines'},
    {view: 'site', label: 'Site reports', words: 'daily visit photos snag'},
    {view: 'documents', label: 'Documents', words: 'nas files drawings folders'},
    {view: 'planbudget', label: 'Plan and budget', words: 'baseline slip schedule'},
    {view: 'work', label: 'Records and workflows', words: 'work stages dependencies work plan business packs'},
    {view: 'projectstatus', label: 'Status and links', need: 'approver', parent: 'projects', words: 'health documents due links'},
    {view: 'sitework', label: 'Site work', parent: 'projects', words: 'snags defects punch list checklists daily report site supervisor photos verify'},
    {view: 'savedviews', label: 'Saved views', parent: 'tasks', words: 'filters views'},
    {view: 'workmgmt', label: 'Drawings and milestones', parent: 'planbudget', words: 'work hub milestones drawings revision rfi boq capacity leave workload busy'},
    {view: 'recycle', label: 'Templates and recycle bin', need: 'approver', parent: 'work', words: 'deleted restore templates recycle'},
  ]},
  {id: 'people', label: 'People', icon: 'gang', tabs: [
    {view: 'people', label: 'People', words: 'staff directory team employees org chart who reports to manager designation department salary payroll pay payslip wages joining'},
    {view: 'attendance', label: 'Attendance', words: 'check in checkin check-in selfie office who is in today late absent present approve attendance'},
    {view: 'leave', label: 'Leave', words: 'leave balance ask for leave apply casual sick earned comp-off loss of pay attendance who is away team calendar requests approve leave'},
    {view: 'workcalendar', label: 'Work calendar', words: 'holidays state holiday half day leave policy working days year calendar'},
  ]},
  {id: 'money', label: 'Money', icon: 'books', tabs: [
    {view: 'books', label: 'Books and cash', need: 'books', words: 'books accounts bank cash vendors suppliers payments utr fixed assets depreciation yearly budget'},
    {view: 'sales', label: 'Sales and receipts', sub: 'Sales', need: 'finance', words: 'quotes tax invoices credit notes retention held back'},
    {view: 'receipts', label: 'Receipts and retainers', need: 'finance', parent: 'sales', words: 'client payments advances customer statement'},
    {view: 'budget', label: 'Budgets and costs', need: 'finance', words: 'expenses bills purchase orders po'},
    {view: 'reports', label: 'Reports and tax', sub: 'Reports', need: 'books', words: 'profit loss balance sheet cash flow budget actual gstr gstr-1 gstr-3b returns'},
    {view: 'taxtools', label: 'Tax and recurring', need: 'books', parent: 'reports', words: 'gst gstr gstr-1 gstr1 gstr-3b gstr3b gstr-2b gstr2b returns filing tds calculator recurring budgets petty cash'},
    {view: 'ledger', label: 'Accounting and setup', need: 'finance', words: 'ledger journal entries'},
    {view: 'chart', label: 'Chart of accounts', need: 'finance', parent: 'ledger', words: 'ledger heads'},
    {view: 'activity', label: 'Activity log', need: 'finance', parent: 'ledger', words: 'audit history'},
    {view: 'bankfeed', label: 'Bank feed', need: 'books', parent: 'ledger', words: 'banking and controls bank statement csv import match reconcile reconciliation rules', short: 'Bank feed'},
    {view: 'monthend', label: 'Month-end checklist', need: 'books', inside: 'bankfeed', words: 'close month end checklist unmatched overdue balance'},
    {view: 'moneyfiles', label: 'Attachments', need: 'books', words: 'receipts proof files bill documents attach', inside: 'bankfeed'},
    {view: 'periodclose', label: 'Period close', need: 'books', words: 'lock month close legal hold gst registration', inside: 'bankfeed'},
    {view: 'findetail', label: 'Stock and purchases', need: 'books', words: 'inventory goods receipt grn material in hand stores issue project cost purchase path supplier invoice', inside: 'bankfeed'},
    {view: 'taxrules', label: 'Tax rules', need: 'books', parent: 'reports', words: 'gst tds rate threshold rule section'},
  ]},
  {id: 'settings', label: 'Settings', icon: 'settings', tabs: [
    {view: 'team', group: 'People', label: 'Team and roles', need: 'admin', words: 'users people permissions'},
    {view: 'announcements', group: 'People', label: 'Message everyone', need: 'admin', words: 'announcement notice broadcast send message all staff team notification'},
    {view: 'automations', group: 'Work', label: 'Automations', need: 'approver', words: 'task project automation templates workflows rules monitor execution history'},
    {view: 'settings', group: 'AI', label: 'AI settings', need: 'admin', words: 'provider model keys'},
    {view: 'pdflook', group: 'Documents', label: 'Document look', need: 'admin', words: 'pdf logo brand colour invoice bill template letterhead payment history'},
    {view: 'aireader', group: 'AI', label: 'AI reader', need: 'admin', words: 'fields extraction'},
    {view: 'agents', group: 'AI', label: 'Automatic checks', need: 'approver', words: 'hooks agents'},
    {view: 'newtypes', group: 'Records', tab: 'types', label: 'Record types', words: 'fields kinds of record'},
    {view: 'universal', group: 'Records', label: 'Custom record types', words: 'custom records'},
    {view: 'restructure', group: 'Records', label: 'Edit a record type', need: 'admin', words: 'rename fields'},
    {view: 'allsettings', group: 'System', label: 'All settings', need: 'admin', words: 'email choices quiet hours every setting limits switches spending cap chat email address numbering prefix server file history'},
    {view: 'selfcheck', group: 'System', label: 'System check', words: 'health diagnostics'},
    {view: 'approvalrules', group: 'People', label: 'Approval rules', need: 'admin', words: 'rules who approves roles policy', short: 'Approval rules'},
    {view: 'worktime', label: 'Working time', need: 'admin', words: 'holidays rates working days limits', inside: 'approvalrules'},
    {view: 'tryout', label: 'Try before proposing', need: 'admin', words: 'preview validate workflow report view layout history', inside: 'admintools'},
    {view: 'admintools', group: 'System', label: 'Checks and jobs', need: 'admin', words: 'admin tools try before proposing record designer integrity history jobs rules intake senders correct cost packs', short: 'Checks and jobs'},
    {view: 'typetools', label: 'Record designer tools', need: 'admin', words: 'dictionary approved designs capability required fields', inside: 'admintools', short: 'Record designer'},
    {view: 'safety', group: 'System', label: 'Data safety', need: 'admin', words: 'backups restore recovery'},
  ]},
];

// The headings of the Settings list, in the order they are shown.
const NAV_SETTINGS_GROUPS = ['People', 'Work', 'AI', 'Records', 'Documents', 'System'];
// Screens that have no tab of their own but belong to a section (so the menu still shows where you are).
const NAV_BELONGS = {party: 'money', expenses: 'money', bills: 'money', orders: 'money', paid: 'money', contacts: 'money', billsdue: 'money', project: 'projects', person: 'people'};
// Screens reached from the top bar or the account block, not from a section.
const NAV_EXTRA = [
  {view: 'assistant', label: 'Ask Sensy', words: 'chat ai question assistant sensy studio'},
  {view: 'account', label: 'My account', words: 'password two-factor profile sign out email notices calendar link google todoist quiet hours'},
  {view: 'me', label: 'Me and all screens', words: 'menu everything list screens account theme sign out'},
];
const NAV_ALL_VIEWS = [...new Set(NAV_SECTIONS.flatMap(s => s.tabs.map(t => t.view)).concat(NAV_EXTRA.map(t => t.view), Object.keys(NAV_BELONGS)))];
const NAV_NEED = {books: ['admin', 'accounts'], finance: ['admin', 'manager', 'accounts'], approver: ['admin', 'manager'], admin: ['admin']};

function navAllowsFor(role, tab, menu) {
  if (!role) return false;
  if (menu && !menu.includes(tab.view)) return false;
  return !tab.need || NAV_NEED[tab.need].includes(role);
}

function navTabsFor(section, role, menu) {
  return section.tabs.filter(t => navAllowsFor(role, t, menu));
}

// Screens that share one tab (`inside`) show their own tab bar under the heading. They stay in search and on the Me page.
function navHubOf(view) {
  for (const s of NAV_SECTIONS) for (const t of s.tabs) if (t.view === view && t.inside) return t.inside;
  return view;
}

function navHubBar(view, role, menu) {
  const hub = navHubOf(view);
  const section = NAV_SECTIONS.find(s => s.tabs.some(t => t.view === hub && !t.inside));
  if (!section) return '';
  if (section.tabs.some(t => t.view === hub && t.parent)) return '';   // a hub that is itself a sub-tab is opened out in the sub-tab row: one row, not two
  const members = navTabsFor(section, role, menu).filter(t => t.view === hub || t.inside === hub);
  if (members.length < 2) return '';
  return `<div class="sense-tabs" role="tablist" aria-label="Related screens">` + members.map(t =>
    `<button type="button" class="sense-tab" role="tab" aria-selected="${t.view === view}" data-view="${t.view}">${t.short || t.label}</button>`).join('') + '</div>';
}

// Where a screen sits in the menu: a screen inside a hub is placed by its hub (which may itself sit under a primary tab).
function navAnchorOf(tabs, view) {
  let t = tabs.find(x => x.view === view);
  if (t && t.inside) t = tabs.find(x => x.view === t.inside) || t;
  return t;
}

// Primary tabs: not a sub-tab (`parent`) and not a hub member (`inside`).
function navPrimaryTabsFor(section, role, menu) {
  return navTabsFor(section, role, menu).filter(t => !t.parent && !t.inside);
}

function navSubTabsFor(section, view, role, menu) {
  const allowed = navTabsFor(section, role, menu);
  const current = navAnchorOf(allowed, view);
  if (!current) return [];
  const rootView = current.parent || current.view;
  // A sub-tab that is a hub brings its member screens into this row, so a screen is never three rows of tabs deep.
  const children = allowed.filter(t => t.parent === rootView).flatMap(t => [t, ...allowed.filter(m => m.inside === t.view)]);
  if (!children.length) return [];
  const root = allowed.find(t => t.view === rootView && !t.parent);
  return root ? [root, ...children] : children;
}

// The name a screen has in the sub-tab row: the screen's own name (as on its heading), not the tab's name again.
const navSubLabel = t => t.sub || t.short || t.label;

function navSectionOf(view, ntTab) {
  if (NAV_BELONGS[view]) return NAV_BELONGS[view];
  for (const s of NAV_SECTIONS) {
    if (s.tabs.some(t => t.view === view && (!t.tab || t.tab === (ntTab || 'waiting')))) return s.id;
  }
  return '';
}

function tabCount(t) {
  const c = state.inboxCounts || {};
  const n = t.view === 'mywork' ? c.mywork : t.view === 'approvals' ? c.approvals : t.view === 'tickets' ? c.tickets : t.view === 'timesheets' ? c.timesheets : t.view === 'newtypes' && t.tab === 'waiting' ? c.parked : 0;
  return n ? ` <span class="tab-count" aria-label="${n} waiting">${n}</span>` : '';
}
function navTabIsCurrent(tab, view, ntTab, section) {
  if (view === 'person' && tab.view === 'people') return true;
  if (tab.view === view && (!tab.tab || tab.tab === (ntTab || 'waiting'))) return true;
  if (!tab.parent && !tab.inside && section) {
    const anchor = navAnchorOf(section.tabs, view);
    if (anchor && (anchor.view === tab.view || anchor.parent === tab.view)) return true;
  }
  return false;
}

// Every screen a person may open, for search. Only screens the role allows are listed.
function navEntriesFor(role, menu) {
  const out = [];
  NAV_SECTIONS.forEach(s => navTabsFor(s, role, menu).forEach(t => out.push({view: t.view, tab: t.tab || '', label: t.label, section: s.label, words: t.words || ''})));
  NAV_EXTRA.forEach(t => { if (navAllowsFor(role, {view: t.view}, null)) out.push({view: t.view, tab: '', label: t.label, section: '', words: t.words}); });
  return out;
}

// How closely one typed word fits a name when it is not spelled out in full (the idea behind cmdk's command score): the letters
// must appear in order; a letter right after the last one counts 1, one that starts a word 0.9, any other jump 0.17, and a match
// that is spread out counts a little less. "bnk" finds Bank feed, "exp clm" finds Expense claims. Words under 3 letters never fuzz.
function navFuzzy(text, word) {
  const t = String(text || '').toLowerCase(), w = String(word || '').toLowerCase();
  if (w.length < 3) return 0;
  let score = 0, at = -1;
  for (const ch of w) {
    const next = t.indexOf(ch, at + 1);
    if (next < 0) return 0;
    score += next === at + 1 ? 1 : (next === 0 || /[\s\-\/&(]/.test(t[next - 1])) ? 0.9 : 0.17;
    at = next;
  }
  return (score / w.length) * Math.pow(0.99, at + 1 - w.length);
}
const NAV_FUZZY_MIN = 0.6;

function navScore(entry, query) {
  const words = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return 0;
  const label = entry.label.toLowerCase(), hay = (entry.label + ' ' + entry.section + ' ' + entry.words).toLowerCase();
  let score = 0;
  for (const w of words) {
    if (label.startsWith(w)) score += 4;
    else if (label.includes(w)) score += 3;
    else if (hay.includes(w)) score += 1;
    else {
      const near = navFuzzy(entry.label, w);           // a shortened or partly typed word: always ranks below a spelled-out match
      if (near < NAV_FUZZY_MIN) return 0;              // every typed word must match something
      score += near * 0.5;
    }
  }
  return score;
}

function navSearch(entries, query, limit = 8) {
  return entries.map(e => ({e, s: navScore(e, query)})).filter(x => x.s > 0).sort((a, b) => b.s - a.s).slice(0, limit).map(x => x.e);
}

// What the Me page lists: every screen this person may open, by place (the same map as the menu and the tabs).
function navMeSections(role, menu) {
  return NAV_SECTIONS.map(s => ({id: s.id, label: s.label, items: navTabsFor(s, role, menu).map(t => ({view: t.view, tab: t.tab || '', label: t.label}))}))
    .filter(s => s.items.length > 0);
}

/* --- page wiring (not run by the node tests) --- */

const NAV_RAIL_KEY = 'studioos-menu-narrow';
const NAV_WIDE = '(min-width: 1024px)';      // a computer: an area's screens can sit in a second panel beside the menu

/* One menu at a time (owner's design): picking an area with several screens opens them in a second panel and the main menu
   shrinks to icons. Pointing at the icons (or tabbing into them) opens the full menu over the page. Closing the panel brings the
   full menu back. Money and Settings already had this panel; it now does the same for every area. */
const NAV_PANEL_KEY = 'studioos-side-panel';           // whether that second panel is open, kept so a refresh does not turn it into tabs
function navPanel(on) {
  if (on === undefined) {
    if (state.sidePanel === undefined) { try { state.sidePanel = localStorage.getItem(NAV_PANEL_KEY) === 'open'; } catch (e) { state.sidePanel = false; } }
    return state.sidePanel;
  }
  state.sidePanel = on;
  try { localStorage.setItem(NAV_PANEL_KEY, on ? 'open' : 'closed'); } catch (e) { /* kept for this visit only */ }
  return on;
}
function navWide() { return window.matchMedia(NAV_WIDE).matches; }
function navSetAutoRail(on) {
  const bar = document.getElementById('sidebar');
  if (!bar) return;
  bar.classList.toggle('auto-rail', on);
  if (!on) bar.classList.remove('peek');
}
function navSyncRail() {
  const strip = document.getElementById('sectionTabs'), page = strip?.parentElement;
  if (!page) return;
  const money = page.classList.contains('has-settings-index') && !page.classList.contains('index-closed');
  navSetAutoRail(navWide() && !strip.hidden && (money || page.classList.contains('has-side-panel')));
}

(() => {
  let timer = 0, shut = false;                   // shut: just clicked, so stay closed until the pointer leaves
  const bar = () => document.getElementById('sidebar');
  const peek = on => { clearTimeout(timer); const b = bar(); if (b) b.classList.toggle('peek', on && b.classList.contains('auto-rail')); };
  const wait = (on, ms) => { clearTimeout(timer); timer = setTimeout(() => peek(on), ms); };
  document.addEventListener('mouseover', e => { if (!shut && e.target.closest?.('#sidebar.auto-rail:not(.peek)') && !e.relatedTarget?.closest?.('#sidebar')) wait(true, 450); });      // a pause, so passing over the edge does not cover the menu beside it
  document.addEventListener('mouseout', e => { if (e.target.closest?.('#sidebar') && !e.relatedTarget?.closest?.('#sidebar')) { shut = false; wait(false, 180); } });
  document.addEventListener('focusin', e => { if (e.target.closest?.('#sidebar') && e.target.matches(':focus-visible')) { shut = false; peek(true); } });
  document.addEventListener('focusout', e => { if (e.target.closest?.('#sidebar') && e.relatedTarget && !e.relatedTarget.closest('#sidebar')) peek(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') peek(false); });
  document.addEventListener('click', e => {
    if (e.target.closest('#sidebar.auto-rail .nav-link:not(.nav-collapse)') && e.detail) { shut = true; peek(false); }
  });
})();

// Clicking an area opens its panel. On the area you are already in, a closed panel only opens: the screen does not change.
document.addEventListener('click', e => {
  const close = e.target.closest('[data-side-close]');
  if (close) { navPanel(false); navRefresh(); document.querySelector('#mainNav [aria-current="page"]')?.focus(); return; }
  const btn = e.target.closest('#mainNav [data-section]');
  if (!btn || !state.user || !navWide() || btn.dataset.section === 'settings') return;
  const page = document.getElementById('sectionTabs')?.parentElement;
  const closed = !navPanel() || page?.classList.contains('index-closed');
  navPanel(true);
  page?.classList.remove('index-closed');
  if (closed && btn.getAttribute('aria-current') === 'page') { e.preventDefault(); e.stopImmediatePropagation(); navRefresh(); }
}, true);
window.matchMedia?.(NAV_WIDE).addEventListener('change', () => { if (state.user) navRefresh(); });

function navRole() { return state.user && state.user.role; }
// What is waiting for this person across Inbox: change requests plus money approvals. Read by the sidebar, the phone tab and the tabs.
function navInboxWaiting() {
  const c = state.inboxCounts || {};
  return (Number(c.tickets) || 0) + (Number(c.approvals) || 0) + (Number(c.timesheets) || 0);
}
// The owner can make a dashboard for a role. Then that role's menu has Dashboards too (state.user.dashboard says so at sign-in).
function navMenuFor(role, hasDashboard) {
  const menu = typeof ROLE_MENU !== 'undefined' ? ROLE_MENU[role] : undefined;
  return menu && hasDashboard && !menu.includes('insights') ? [...menu, 'insights'] : menu;
}
function navMenu() { return navMenuFor(navRole(), state.user?.dashboard); }

// True when the signed-in person may open this screen (used by other screens for shortcuts).
function navCanOpen(view) {
  return NAV_SECTIONS.some(s => s.tabs.some(t => t.view === view && navAllowsFor(navRole(), t, navMenu())));
}

function navUpdateTabFade(strip) {
  if (!strip || strip.hidden) return;
  strip.classList.toggle('can-scroll-right', strip.scrollWidth - strip.scrollLeft - strip.clientWidth > 4);
}
// Where the More list shows (tablets and phones), tabs that do not fit are left to that list, so no name is cut or covered.
// The open screen's tab always stays.
function navFitTabs(strip) {
  if (!strip || strip.hidden || strip.parentElement?.classList.contains('has-side-panel')) return;
  const tabs = [...strip.querySelectorAll('.section-tab')];
  tabs.forEach(tab => { tab.hidden = false; });
  const more = strip.querySelector('.shell-more');
  if (more && more.offsetParent) {
    for (let i = tabs.length - 1; i >= 0 && strip.scrollWidth > strip.clientWidth; i--) {
      if (tabs[i].getAttribute('aria-current') !== 'page') tabs[i].hidden = true;
    }
  }
  navUpdateTabFade(strip);
}
window.addEventListener('resize', () => navFitTabs(document.getElementById('sectionTabs')));
document.fonts?.ready.then(() => navFitTabs(document.getElementById('sectionTabs')));

function navFillIcons() {
  document.querySelectorAll('#mainNav [data-section]').forEach(btn => {
    const sec = NAV_SECTIONS.find(s => s.id === btn.dataset.section);
    const slot = btn.querySelector('.nav-icon');
    if (sec && slot && !slot.firstChild) slot.innerHTML = icon(sec.icon, 24);
  });
  const collapse = document.querySelector('#navCollapse .nav-icon');
  if (collapse && !collapse.firstChild) collapse.innerHTML = icon('chevron', 24);
  const a = document.querySelector('.ask-icon'); if (a && !a.firstChild) a.innerHTML = icon('capture', 16);
  // the account menu's theme buttons use the same icon set as the Me page (no Unicode glyphs)
  const themeIcons = {device: 'device', light: 'sun', dark: 'moon', sunlight: 'contrast'};
  document.querySelectorAll('#userMenuPanel [data-theme-set]').forEach(b => { if (!b.firstChild) b.innerHTML = icon(themeIcons[b.dataset.themeSet], 20) + `<span class="theme-word">${esc(b.title)}</span>`; });
}

// Both navigation surfaces use the same role-filtered destinations as Me.
function directoryGroups(section, role, menu) {
  const groups = new Map();
  for (const tab of navTabsFor(section, role, menu)) {
    const parent = section.tabs.find(t => t.view === tab.inside);
    const group = tab.group || parent?.group || ({
      books:'Overview', sales:'Sales', receipts:'Sales', budget:'Purchases', findetail:'Purchases',
      bankfeed:'Banking', monthend:'Banking', moneyfiles:'Banking', periodclose:'Banking',
      reports:'Reports and tax', taxrules:'Reports and tax', taxtools:'Reports and tax'
    })[tab.view] || 'Accountant';
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(tab);
  }
  const order = section.id === 'settings' ? NAV_SETTINGS_GROUPS :
    ['Overview','Sales','Purchases','Banking','Reports and tax','Accountant'];
  return order.filter(name => groups.has(name)).map(name => ({name, tabs:groups.get(name)}));
}

const directoryIcons = {Work:'task', Books:'books', People:'gang', AI:'capture', Documents:'sheet', Records:'boq', System:'settings',
    Overview:'books', Sales:'payment', Purchases:'bill', Banking:'reconcile', Accountant:'periodlock', 'Reports and tax':'report'};

function sidebarGroups(groups, strip, tabButton) {
  const previous = new Map([...strip.querySelectorAll('details[data-group]')].map(el => [el.dataset.group, el.open]));
  const key = state.view === 'allsettings' ? state.view + ':' + state.gk.ui.asGroup : state.view;
  const samePage = strip.dataset.lastView === key;
  strip.dataset.lastView = key;
  return groups.map(group => {
    const active = group.tabs.some(destinationCurrent);
    const open = samePage ? previous.get(group.name) ?? active : active;
    return `<details class="section-group" data-group="${esc(group.name)}"${open ? ' open' : ''}>
      <summary>${icon(directoryIcons[group.name],18)}${esc(group.name)}</summary>
      ${group.tabs.map(tabButton).join('')}</details>`;
  }).join('');
}

function workspaceGroups(id, section, role, menu) {
  const groups = directoryGroups(section, role, menu);
  if (id === 'money') {
    const sales = groups.find(g => g.name === 'Sales');
    if (sales?.tabs.some(t => t.view === 'sales')) {
      sales.tabs = sales.tabs.flatMap(t => t.view !== 'sales' ? [t] : [
        {...t, label:'Quotes', register:'quotes', words:'estimates proposals'},
        {register:'invoices', label:'Invoices', words:'tax invoices overdue unpaid'},
        {register:'credits', label:'Credit notes', words:'client credit'}
      ]);
    }
  }
  if (id === 'money' && navCanOpen('books')) {
    groups.find(g => g.name === 'Overview')?.tabs.push(
      {view:'contacts', label:'Contacts', words:'suppliers clients'}
    );
    groups.find(g => g.name === 'Purchases')?.tabs.unshift(
      {view:'expenses', label:'Expenses', words:'project costs receipts'},
      {view:'orders', label:'Purchase orders', words:'po order supplier materials'},
      {view:'bills', label:'All bills', words:'supplier invoice'},
      {view:'billsdue', label:'Bills due & Pay', words:'outstanding payments credits'},
      {view:'paid', label:'Payments made', words:'supplier'},
      {tool:'items', label:'Item list', words:'materials units names'}
    );
    groups.find(g => g.name === 'Banking')?.tabs.push({tool:'bank', label:'Bank reconciliation', words:'opening closing balance statement'});
    groups.find(g => g.name === 'Reports and tax')?.tabs.push({tool:'budgets', label:'Yearly budgets', words:'budget year account'},
      {tool:'gstr', label:'GSTR-2B check', words:'gst supplier bills input credit'});
    groups.find(g => g.name === 'Accountant')?.tabs.push({tool:'assets', label:'Fixed assets', words:'depreciation furniture machines'});
  }
  if (id === 'settings') {
    const docs = groups.find(g => g.name === 'Documents');
    if (docs) docs.tabs = docs.tabs.flatMap(t => t.view !== 'pdflook' ? [t] : [
      {...t, pdfSection:'brand', words:'logo brand colour letterhead'},
      {view:t.view, pdfSection:'templates', label:'PDF templates', words:'document look layouts designs invoice bill'},
      {view:t.view, pdfSection:'payment', label:'PDF payment details', words:'bank history receipts'}
    ]);
  }
  if (id === 'settings' && navCanOpen('allsettings')) {
    groups.splice(1, 0, {name:'Books', tabs:[
      {view:'allsettings', shortcut:'money', label:'Books preferences', words:'invoice prefix supplier limits budgets money'},
      {view:'allsettings', shortcut:'history', label:'Settings history', words:'changes audit'},
      ...NAV_SECTIONS.find(s => s.id === 'money').tabs.filter(t =>
        ['chart','taxrules','periodclose'].includes(t.view) && navAllowsFor(navRole(), t, navMenu()))
    ]});
  }
  return groups;
}

function destinationAttrs(t) {
  if (t.pdfSection) return `data-view="pdflook" data-pdf-section="${esc(t.pdfSection)}"`;
  if (t.shortcut) return `data-shortcut="${esc(t.shortcut)}"`;
  if (t.tool) return `data-book-tool="${esc(t.tool)}"`;
  if (t.action) return `data-sense-new="${esc(t.action)}"`;
  if (t.register && !t.view) return `data-register="${esc(t.register)}"`;
  return `data-view="${esc(t.view)}"${t.register ? ' data-register="quotes"' : ''}${t.tab ? ` data-tab="${esc(t.tab)}"` : ''}`;
}

function destinationCurrent(t) {
  if (t.tool) return state.view === 'reports' && state.bm?.page === t.tool;
  if (t.view === 'reports' && state.view === 'reports' && state.bm?.page) return false;
  if (t.pdfSection) return state.view === t.view && (state.gk.ui.plSection || 'brand') === t.pdfSection;
  if (t.view === 'chart' && state.moneyEntry) return false;   // New expense opens over the chart; it is not the chart
  if (t.view === 'expenses' && state.view === 'chart' && state.moneyEntry) return true;
  if (t.register) return state.view === 'sales' && (state.sales?.tab || 'quotes') === t.register;
  if (t.view === 'allsettings' && state.view === t.view) {
    const group = state.gk.ui.asQuery ? '' : state.gk.ui.asGroup;
    return t.shortcut ? t.shortcut === group : !['money','history'].includes(group);
  }
  return t.view === state.view;
}

// The screens of the area you are in, for the phone's round menu button: null when the area has only one.
function navAreaMenu() {
  if (!state.user || ['assistant', 'me', 'account'].includes(state.view)) return null;
  const id = navSectionOf(state.view, state.ntTab), section = NAV_SECTIONS.find(s => s.id === id);
  if (!section) return null;
  const grouped = ['money', 'settings'].includes(id);
  const groups = grouped ? workspaceGroups(id, section, navRole(), navMenu()) : [{name: '', tabs: navTabsFor(section, navRole(), navMenu())}];
  if (groups.reduce((n, g) => n + g.tabs.length, 0) < 2) return null;
  return {view: id, label: section.label, groups, current: t => grouped ? destinationCurrent(t) : t.view === state.view && (!t.tab || t.tab === (state.ntTab || 'waiting'))};
}

function openDirectory(id) {
  const section = NAV_SECTIONS.find(s => s.id === id);
  const groups = workspaceGroups(id, section, navRole(), navMenu());
  if (!groups.length) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'workspace-directory';
  dialog.dataset.owner = String(state.session);
  dialog.setAttribute('aria-labelledby','directoryTitle');
  dialog.innerHTML = `<header><h2 id="directoryTitle">${id === 'settings' ? 'Settings' : 'Books menu'}</h2>
    <button type="button" aria-label="Close menu">${icon('close',20)}</button></header>
    <label>${icon('search',19)}<input type="search" autofocus aria-label="Search destinations" placeholder="Search ${id === 'settings' ? 'settings' : 'Books'}"></label>
    <div class="directory-grid">${groups.map(g => `<details${window.matchMedia('(min-width: 1024px)').matches || g.tabs.some(destinationCurrent) ? ' open' : ''}><summary>${icon(directoryIcons[g.name],20)}${esc(g.name)}</summary>
      ${g.tabs.map(t => `<button type="button" ${destinationAttrs(t)}${destinationCurrent(t) ? ' aria-current="page"' : ''} data-keywords="${esc([g.name,t.label,t.words].join(' ').toLowerCase())}">${esc(t.label)}${icon('arrowRight',16)}</button>`).join('')}</details>`).join('')}</div>
    <p hidden role="status">No matching screens. Try another word.</p>`;
  const input = dialog.querySelector('input');
  input.oninput = () => {
    const terms = input.value.toLowerCase().trim().split(/\s+/);
    for (const item of dialog.querySelectorAll('[data-keywords]'))
      item.hidden = !terms.every(term => item.dataset.keywords.includes(term));
    for (const group of dialog.querySelectorAll('details')) {
      group.hidden = !group.querySelector('button:not([hidden])');
      if (input.value.trim()) {
        group.dataset.wasOpen ??= String(group.open);
        group.open = !group.hidden;
      } else if (group.dataset.wasOpen !== undefined) {
        group.open = group.dataset.wasOpen === 'true';
        delete group.dataset.wasOpen;
      }
    }
    dialog.querySelector('p').hidden = !!dialog.querySelector('details:not([hidden])');
  };
  dialog.onclick = event => {
    const button = event.target.closest('button');
    if (!button) return;
    dialog.close();
  };
  dialog.onclose = () => dialog.remove();
  document.body.appendChild(dialog);
  dialog.showModal();
}

document.addEventListener('click', event => {
  const target = event.target.closest('#sectionTabs button, .workspace-directory button, #subMenu button');
  if (target?.dataset.bookTool) { target.closest('dialog')?.close(); openBooksTool(target.dataset.bookTool); return; }
  if (target?.dataset.pdfSection) state.gk.ui.plSection = target.dataset.pdfSection;
  if (target?.dataset.register) {
    const book = salesBook();
    Object.assign(book, {tab:target.dataset.register, statusFilter:'all', q:'', form:null, fromBooks:target.dataset.register !== 'quotes'});
    if (!target.dataset.view) {
      target.closest('dialog')?.close();
      switchView('sales');
      return;
    }
  }
  if (target?.dataset.shortcut || target?.dataset.view === 'allsettings') {
    state.gk.ui.asQuery = '';
    state.gk.ui.asGroup = target.dataset.shortcut || '';
    if (target.dataset.shortcut) {
      target.closest('dialog')?.close();
      switchView('allsettings');
      return;
    }
  }
  const trigger = event.target.closest('[data-directory],#mainNav [data-section="settings"]');
  if (!trigger || !state.user) return;
  event.stopImmediatePropagation();
  openDirectory(trigger.dataset.directory || 'settings');
}, true);

function navRefresh() {
  const nav = document.getElementById('mainNav');
  if (!nav) return;
  navFillIcons();
  navUserMenuFill();
  const role = navRole(), menu = navMenu();
  const directory = document.querySelector('.workspace-directory[open]');
  if (directory && directory.dataset.owner !== String(state.session)) directory.close();
  const active = navSectionOf(state.view, state.ntTab);
  if (state.navOwner !== state.session) {
    state.navOwner = state.session;
    state.lastSectionTab = {};
  }
  state.lastSectionTab ||= {};
  NAV_SECTIONS.forEach(sec => {
    const btn = nav.querySelector('[data-section="' + sec.id + '"]');
    if (!btn) return;
    const tabs = navTabsFor(sec, role, menu);
    btn.hidden = !tabs.length;
    btn.title = sec.label;
    if (tabs.length) {
      // Home, Inbox and Settings always keep their familiar landing screens.
      if (['projects', 'money', 'people'].includes(sec.id) && active === sec.id &&
          tabs.some(t => t.view === state.view && !t.parent && !t.inside)) {
        state.lastSectionTab[sec.id] = state.view;
      }
      const remembered = tabs.find(t => t.view === state.lastSectionTab[sec.id]);
      btn.dataset.view = active === sec.id ? tabs[0].view : (remembered || tabs[0]).view;
    }
    btn.classList.toggle('active', sec.id === active);
    if (sec.id === active) btn.setAttribute('aria-current', 'page'); else btn.removeAttribute('aria-current');
  });
  const divider = nav.querySelector('.nav-divider');
  const settingsShown = nav.querySelector('[data-section="settings"]') && !nav.querySelector('[data-section="settings"]').hidden;
  if (divider) divider.hidden = !settingsShown;
  const account = document.querySelector('.foot-user');
  if (account) { account.classList.toggle('active', state.view === 'account'); if (state.view === 'account') account.setAttribute('aria-current', 'page'); else account.removeAttribute('aria-current'); }

  // The one count of things waiting for this person: change requests, money approvals and timesheets (the badge, the phone tab and the tabs all read it).
  const requests = state.workQueue?.waiting_tickets || 0;
  const money = isApprover() ? (state.approvals?.costs?.length || 0) + (state.approvals?.payments?.length || 0) : 0;
  const sheets = navCanOpen('timesheets') ? state.workQueue?.timesheets || 0 : 0;
  state.inboxCounts = {...(state.inboxCounts || {}), tickets: requests, approvals: money, timesheets: sheets, parked: state.workQueue?.parked || 0};
  const waiting = navInboxWaiting();
  const badge = document.getElementById('approvalBadge');
  if (badge) { badge.innerHTML = typeof uiDigits === 'function' ? uiDigits(waiting, 'inbox-badge') : String(waiting); badge.hidden = !waiting; }   // the number rolls when it changes
  const inboxBtn = nav.querySelector('[data-section="inbox"]');
  if (inboxBtn) {
    // Opening Inbox lands where something is waiting: money approvals when no change request needs this person
    inboxBtn.dataset.view = requests ? 'tickets' : money ? 'approvals' : sheets ? 'timesheets' : 'tickets';
    inboxBtn.setAttribute('aria-label', waiting ? `Inbox, ${waiting} waiting` : 'Inbox');
    // The number counts change requests, money approvals and timesheets, so say so (new files are not in it).
    inboxBtn.title = waiting ? [requests && `${requests} change ${requests === 1 ? 'request' : 'requests'}`, money && `${money} money ${money === 1 ? 'approval' : 'approvals'}`,
      sheets && `${sheets} ${sheets === 1 ? 'timesheet' : 'timesheets'}`].filter(Boolean).join(', ') + ' waiting' : '';
  }
  // Settings shows a "!" when the System check has failed (admins only). The button's name says so, since a badge span cannot be announced.
  const needsAttention = isAdmin() && state.safety?.overall === 'fail';
  const safety = document.getElementById('safetyBadge');
  if (safety) { safety.hidden = !needsAttention; safety.title = 'Something needs attention. Open Settings, then System check.'; }
  const settingsBtn = nav.querySelector('[data-section="settings"]');
  if (settingsBtn) settingsBtn.setAttribute('aria-label', needsAttention ? 'Settings, needs attention' : 'Settings');

  // the trail in the top bar: Section › Screen (the screen name is written by each screen's own code)
  const sec = NAV_SECTIONS.find(s => s.id === active);
  const crumb = document.getElementById('crumbSection'), dash = document.getElementById('crumbDash');
  const leaf = document.getElementById('breadcrumb');
  const same = Boolean(sec && leaf && leaf.textContent.trim() === sec.label);          // 'Home › Home' says nothing twice
  if (crumb) { crumb.textContent = sec ? sec.label : ''; crumb.hidden = !sec || same; }
  if (crumb) {
    const root = sec && nav.querySelector('[data-section="' + sec.id + '"]');
    if (root?.dataset.view) crumb.dataset.view = root.dataset.view;
    else delete crumb.dataset.view;
  }
  if (dash) dash.hidden = !sec || same;
  navPaintPins();
  navPaintPinButton();
  const environment = document.getElementById('envLabel');
  if (environment) environment.title = document.getElementById('envText')?.textContent || '';
  const ask = document.getElementById('askBtn');
  if (ask) { ask.hidden = !role || state.view === 'assistant'; }

  // the tabs of the current section (primary tabs only; grouped sub-views render as a compact switcher below)
  const strip = document.getElementById('sectionTabs');
  if (!strip) return;
  const main = document.getElementById('mainContent');
  const hubView = sec?.id === 'home' ? state.view : '';
  if (main && (main.dataset.hubView || '') !== hubView) {
    main.dataset.hubView = hubView;
    if (hubView && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      main.getAnimations().forEach(animation => animation.cancel());
      main.animate([{opacity: 0.65, transform: 'translateY(4px)'}, {opacity: 1, transform: 'none'}],
        {duration: 180, easing: 'ease-out'});
    }
  }
  strip.classList.toggle('hub-tabs', sec?.id === 'home');
  const tabs = sec ? navPrimaryTabsFor(sec, role, menu) : [];
  strip.parentElement.dataset.workspace = ['money','settings'].includes(sec?.id) ? sec.id : '';
  const indexed = Boolean(sec && ['settings','money'].includes(sec.id) && tabs.length > 1 && state.view !== 'assistant');
  if (strip.parentElement) strip.parentElement.classList.toggle('has-settings-index', indexed);   // Settings lists its screens down the side
  let subStrip = document.getElementById('sectionSubTabs');
  const side = Boolean(sec && !indexed && navPanel() && navWide() && tabs.length > 1 && !['assistant', 'project'].includes(state.view));
  strip.parentElement.classList.toggle('has-side-panel', side);
  if (!sec || tabs.length < 2 || state.view === 'assistant' || state.view === 'project') {
    strip.hidden = true; strip.innerHTML = '';
    navSyncRail();
    if (subStrip) { subStrip.hidden = true; subStrip.innerHTML = ''; }
    return;
  }
  strip.hidden = false;
  strip.setAttribute('aria-label', sec.label + ' screens');
  const focusedView = sec.id === 'home' && strip.contains(document.activeElement) ? document.activeElement.dataset.view : '';
  const tabButton = t => {
    const current = indexed ? destinationCurrent(t) : navTabIsCurrent(t, state.view, state.ntTab, sec);
    const inside = !t.view ? 0 : navTabsFor(sec, role, menu).filter(c => c.parent === t.view || c.inside === t.view).length;   // screens that open from inside this tab
    const more = inside ? `<span class="tab-more" aria-hidden="true">›</span>` : '';
    return `<button type="button" class="section-tab" ${destinationAttrs(t)}${current ? ' aria-current="page"' : ''}${inside ? ` title="Opens ${inside} more ${inside === 1 ? 'screen' : 'screens'}"` : ''}>${esc(t.label)}${more}${tabCount(t)}</button>`;
  };
  if (indexed) {
    const groups = workspaceGroups(sec.id, sec, role, menu);
    const currentTab = groups.flatMap(group => group.tabs).find(destinationCurrent);
    if (leaf && currentTab?.register) leaf.textContent = 'Sales › ' + currentTab.label;
    if (leaf && currentTab?.pdfSection) leaf.textContent = currentTab.label;
    const collapsed = strip.parentElement.classList.contains('index-closed');
    const title = sec.id === 'money' ? 'Books menu' : 'Settings';
    strip.innerHTML = `<button type="button" class="directory-trigger" data-directory="${sec.id}" aria-label="${title}">${icon('menu',18)}<span>${title}</span></button>` +
      `<button type="button" class="index-toggle" aria-expanded="${!collapsed}" aria-label="${collapsed ? 'Expand' : 'Collapse'} sidebar"><span>${sec.label}</span>${icon('chevron',18)}</button>` +
      sidebarGroups(groups, strip, tabButton);
    strip.querySelector('.index-toggle').addEventListener('click', event => {
      const closed = strip.parentElement.classList.toggle('index-closed');
      event.currentTarget.setAttribute('aria-expanded', String(!closed));
      event.currentTarget.setAttribute('aria-label', closed ? 'Expand sidebar' : 'Collapse sidebar');
      navSyncRail();
    });
  } else strip.innerHTML = (side ? `<div class="side-head"><strong>${esc(sec.label)}</strong><button type="button" class="side-close" data-side-close aria-label="Close this panel" title="Close this panel">${icon('chevron', 18)}</button></div>` : '') +
      tabs.map(tabButton).join('');
  if (!indexed && !side && tabs.length > 3 && sec.id !== 'home') {
    strip.insertAdjacentHTML('beforeend', `<select class="shell-more" aria-label="More ${esc(sec.label)} screens">
      <option value="">More</option>${tabs.map((tab, index) => `<option value="${index}">${esc(tab.label)}</option>`).join('')}
    </select>`);
    const more = strip.querySelector('.shell-more');
    more.addEventListener('change', () => {
      if (more.value === '') return;
      strip.querySelectorAll('.section-tab')[Number(more.value)]?.click();
      strip.querySelector('[aria-current="page"]')?.focus({preventScroll: true});
    });
  }
  if (!strip.dataset.scrollBound) {
    strip.dataset.scrollBound = '1';
    strip.addEventListener('scroll', () => navUpdateTabFade(strip), {passive: true});
  }
  const activeTab = strip.querySelector('[aria-current="page"]');
  if (focusedView) [...strip.querySelectorAll('button')].find(tab => tab.dataset.view === focusedView)?.focus({preventScroll: true});
  navFitTabs(strip);
  navSyncRail();
  if (!indexed && !side && activeTab && typeof activeTab.scrollIntoView === 'function') activeTab.scrollIntoView({inline: 'nearest', block: 'nearest'});
  const subs = navSubTabsFor(sec, state.view, role, menu);
  if (!indexed && subs.length > 1) {
    if (!subStrip) {
      subStrip = document.createElement('nav');
      subStrip.id = 'sectionSubTabs';
      subStrip.className = 'section-subtabs';
      strip.insertAdjacentElement('afterend', subStrip);
    }
    subStrip.hidden = false;
    subStrip.setAttribute('aria-label', 'In this tab');
    const listed = subs.some(t => t.view === state.view);
    subStrip.innerHTML = subs.map(t => {
      const here = navAnchorOf(navTabsFor(sec, role, menu), state.view);      // a screen not in the row lights its hub's pill
      const current = t.view === state.view || (!listed && here && t.view === here.view);
      return `<button type="button" class="section-subtab" data-view="${esc(t.view)}"${current ? ' aria-current="page"' : ''}>${esc(navSubLabel(t))}</button>`;
    }).join('');
    const here = subStrip.querySelector('[aria-current="page"]');      // on a phone the row scrolls: keep this screen's tab in view
    if (here && typeof here.scrollIntoView === 'function') here.scrollIntoView({inline: 'nearest', block: 'nearest'});
  } else if (subStrip) {
    subStrip.hidden = true; subStrip.innerHTML = '';
  }
}

/* The Me page (the phone's last tab): who you are, the colour theme, and every screen you may open, by place. */
function navPinnedEntries() {
  if (typeof studioPins !== 'function' || !state.user) return [];
  const entries = navPinnable();
  return studioPins().map(view => entries.find(entry => entry.view === view && !entry.tab)).filter(Boolean);
}

// Every screen that can be pinned: the menu's screens, and the money lists that are pages of their own (moneylists.js).
function navPinnable() {
  const lists = navCanOpen('books') ? [['expenses', 'Expenses'], ['orders', 'Purchase orders'], ['bills', 'All bills'], ['billsdue', 'Bills due & Pay'], ['paid', 'Payments made'], ['contacts', 'Contacts']] : [];
  return navEntriesFor(navRole(), navMenu()).concat(lists.map(([view, label]) => ({view, label})));
}

// The pin beside the screen name: the screen then sits at the top of the menu and first in search.
function navPaintPinButton() {
  const b = document.getElementById('pinScreen');
  if (!b) return;
  const entry = state.user && typeof studioPins === 'function' && navPinnable().find(x => x.view === state.view && !x.tab);
  b.hidden = !entry;
  if (!entry) return;
  const on = studioPins().includes(entry.view);
  b.dataset.pinScreen = entry.view;
  b.setAttribute('aria-pressed', String(on));
  b.setAttribute('aria-label', on ? `Unpin ${entry.label}` : `Pin ${entry.label}`);
  b.title = on ? 'Pinned to the menu' : 'Pin to the menu';
  if (!b.firstChild) b.innerHTML = icon('pin', 18);
}
document.addEventListener('click', e => {
  const b = e.target.closest('#pinScreen');
  if (!b || !state.user) return;
  const view = b.dataset.pinScreen, pins = studioPins();
  studioSavePins(pins.includes(view) ? pins.filter(v => v !== view) : [...pins, view]);
  navPaintPinButton();
});

function navPaintPins() {
  const holder = document.getElementById('shellPins');
  if (!holder) return;
  const entries = navPinnedEntries();
  holder.hidden = !entries.length;
  holder.innerHTML = entries.length ? '<div class="shell-pin-label">Pinned</div>' + entries.map((entry, index) =>
    `<div class="shell-pin"><button type="button" class="nav-link" data-view="${esc(entry.view)}" title="${esc(entry.label)}">${esc(entry.label)}</button>
    ${index ? `<button type="button" data-pin-up="${esc(entry.view)}" aria-label="Move ${esc(entry.label)} up" title="Move up">↑</button>` : ''}</div>`
  ).join('') : '';
}

function navMeView() {
  const u = state.user || {};
  const name = u.display_name || u.username || 'StudioOS', role = String(u.role || '').replace('_', ' ');
  // Each place is one folded row with a count (the page used to list all ~60 screens open, about 3,900px tall for an admin).
  // The place holding the screen you came from starts open; the find box below opens every group with a match.
  const from = state.meFrom || '';
  const onBar = typeof shellTabs === 'function' && u.role && window.matchMedia('(max-width:599px)').matches ? shellTabs(u.role, navMenu()).map(t => t.key === 'books' ? 'money' : t.key) : [];
  const waiting = navInboxWaiting();
  const sections = navMeSections(navRole(), navMenu()).map(sec => `<details class="panel me-panel me-group" data-me-group="${esc(sec.id)}"${sec.items.some(i => i.view === from) ? ' open' : ''}${onBar.includes(sec.id) ? ' data-on-bar hidden' : ''}>` +
    `<summary class="me-group-head"><span class="me-group-name">${esc(sec.label)}</span><span class="me-group-count muted">${sec.id === 'inbox' && waiting ? `${waiting} waiting` : sec.items.length}</span></summary>` +
    `<div class="panel-body me-list">${sec.id === 'settings' ? '<button class="btn btn-secondary" type="button" data-directory="settings">Settings</button>' : ''}${sec.items.map(i => `<button type="button" class="me-link" data-view="${esc(i.view)}"${i.tab ? ` data-tab="${esc(i.tab)}"` : ''}>${esc(i.label)}</button>`).join('')}</div></details>`).join('');
  const find = `<label class="me-find"><span class="sr-only">Find a screen</span><input class="form-input" type="search" id="meFind" placeholder="Find a screen" autocomplete="off"></label>` +
    `<p class="muted me-find-none" id="meFindNone" hidden>No screen has that name.</p>`;
  return head('More', 'Your account, the colour theme and the places that are not on the bar. Find a screen reaches all of them.') +
    `<section class="panel me-panel"><div class="panel-body me-who"><span class="avatar" aria-hidden="true">${esc(name.slice(0, 1).toUpperCase())}</span>` +
    `<div><strong>${esc(name)}</strong><div class="muted">${esc(role)}</div></div></div>` +
    `<div class="panel-body me-actions"><div class="theme-switch" role="group" aria-label="Colour theme">` +
    `${[['device', 'Match device', 'device'], ['light', 'Light', 'sun'], ['dark', 'Dark', 'moon'], ['sunlight', 'Sunlight', 'contrast']].map(([k, label, ic]) => `<button class="icon-btn" type="button" data-theme-set="${k}" aria-pressed="${(window.studioThemeChoice ? window.studioThemeChoice() : document.documentElement.getAttribute('data-theme')) === k}" aria-label="${label} theme${k === 'sunlight' ? ' (high contrast)' : ''}" title="${label}">${icon(ic, 24)}<span class="theme-word">${label}</span></button>`).join('')}</div>` +
    `<button type="button" class="btn btn-secondary" data-nav="refresh">Refresh data</button>` +
    `<button type="button" class="btn btn-secondary" data-view="account">My account</button>` +
    `<button type="button" class="btn btn-secondary" data-nav="signout">Sign out</button></div></section>` + find + sections;
}

/* Find a screen on the Me page: hides the names that do not match and opens the groups that do, without a re-render. */
function navMeFilter(text) {
  const q = String(text || '').trim().toLowerCase();
  let shown = 0;
  document.querySelectorAll('#mainContent .me-group').forEach(group => {
    let hits = 0;
    group.querySelectorAll('.me-link').forEach(link => {
      const hit = !q || link.textContent.toLowerCase().includes(q) || group.querySelector('.me-group-name').textContent.toLowerCase().includes(q);
      link.hidden = !hit;
      if (hit) hits += 1;
    });
    group.hidden = !hits || (!q && group.hasAttribute('data-on-bar'));
    if (q) group.open = hits > 0;
    shown += hits;
  });
  const none = document.getElementById('meFindNone');
  if (none) none.hidden = shown > 0;
}
document.addEventListener('input', e => { if (e.target && e.target.id === 'meFind') navMeFilter(e.target.value); });

function navPaintMe() {
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = navMeView();
  $('breadcrumb').textContent = 'More';
  ovChrome();
  outboxPaint();
}

/* The account menu in the top bar: name, colour theme, My account and Sign out (this replaced three theme buttons and Sign out on the bar). */
function navUserMenuClose(focusButton) {
  const panel = document.getElementById('userMenuPanel'), btn = document.getElementById('userMenuBtn');
  if (!panel || panel.hidden) return;
  panel.hidden = true;
  if (btn) { btn.setAttribute('aria-expanded', 'false'); if (focusButton) btn.focus(); }
}
function navUserMenuFill() {
  const u = state.user || {};
  const name = u.display_name || u.username || 'StudioOS';
  const av = document.getElementById('userMenuAvatar'), nm = document.getElementById('userMenuName'), rl = document.getElementById('userMenuRole');
  if (av) av.textContent = name.slice(0, 1).toUpperCase();
  if (nm) nm.textContent = name;
  if (rl) rl.textContent = String(u.role || '').replace('_', ' ');
}
document.addEventListener('click', e => {
  const btn = e.target.closest('#userMenuBtn'), panel = document.getElementById('userMenuPanel');
  if (btn && panel) {
    const open = panel.hidden;
    navUserMenuFill();
    panel.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    if (open) panel.querySelector('button')?.focus();
    return;
  }
  if (e.target.closest('[data-nav="refresh"]')) { navUserMenuClose(false); document.getElementById('refreshBtn')?.click(); return; }
  if (e.target.closest('[data-nav="signout"]')) { document.getElementById('logoutBtn')?.click(); return; }
  if (panel && !panel.hidden && (!e.target.closest('#userMenuPanel') || e.target.closest('[data-view], #logoutBtn'))) navUserMenuClose(false);
});
document.addEventListener('focusout', e => {
  const panel = document.getElementById('userMenuPanel'), btn = document.getElementById('userMenuBtn');
  if (!panel || panel.hidden) return;
  if (e.target.closest && e.target.closest('#userMenu') && e.relatedTarget && !panel.contains(e.relatedTarget) && e.relatedTarget !== btn) {
    navUserMenuClose(false);
  }
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') navUserMenuClose(true); });

/* The menu can be made narrower (icons only); the choice is remembered on this device. */
function navSetNarrow(on, persist = true) {
  const bar = document.getElementById('sidebar');
  if (!bar) return;
  bar.classList.toggle('rail', on);
  const b = document.getElementById('navCollapse');
  if (b) { b.setAttribute('aria-pressed', String(on)); b.setAttribute('aria-label', on ? 'Make the menu wider' : 'Make the menu narrower'); }
  if (!persist) return;
  try { localStorage.setItem(NAV_RAIL_KEY, on ? '1' : '0'); } catch (e) { /* storage may be blocked: the menu still works */ }
}
document.addEventListener('DOMContentLoaded', () => {
  const compact = window.matchMedia('(min-width: 741px) and (max-width: 1023px)');
  const applyRail = () => {
    let saved = null;
    try { saved = localStorage.getItem(NAV_RAIL_KEY); } catch { /* Use the viewport default. */ }
    navSetNarrow(saved === null ? compact.matches : saved === '1', false);
  };
  applyRail();
  compact.addEventListener('change', applyRail);
});
document.addEventListener('click', e => {
  if (e.target.closest('#navCollapse')) navSetNarrow(!document.getElementById('sidebar').classList.contains('rail'));
});

/* Search: screens that match what is typed are listed first in the one search box (overlays.js), then projects, tasks and files.
   Only screens this person may open are listed. Ctrl+K opens the search from anywhere; the / key already does too. */
// Each project has its own client portal, so a search for it lists the projects you can open it on.
function navPortalRows() {
  if (typeof PA_ROLES === 'undefined' || !PA_ROLES.includes(navRole()) || !navCanOpen('projects')) return '';
  const recent = [state.pa?.pid, ...(state.home?.recent || [])].filter(Boolean).map(Number);      // the one last opened comes first
  const rank = p => { const at = recent.indexOf(Number(p.id)); return at < 0 ? recent.length : at; };
  const rows = [...(state.projects || [])].sort((a, b) => rank(a) - rank(b)).slice(0, 5);
  return rows.length ? '<div class="w-sub">Client portal</div>' + rows.map(p =>
    `<button type="button" class="ov-row" data-nav-portal="${Number(p.id)}"><strong>${esc(p.name)}</strong><span class="muted">Client portal</span></button>`).join('') : '';
}

function ovScreenRows(q) {
  const query = String(q || '').trim();
  if (query.length === 1) return '';
  const entries = navEntriesFor(navRole(), navMenu());
  const pinned = navPinnedEntries();
  const found = query ? navSearch(entries, query, 5) : pinned;
  const recents = !query && state.home?.owner === state.session && navCanOpen('projects')
    ? (state.home.recent || []).map(id => (state.projects || []).find(p => Number(p.id) === id))
      .filter(Boolean).map(p => `<button type="button" class="ov-row" data-recent-project="${Number(p.id)}"><strong>${esc(p.name)}</strong></button>`).join('')
    : '';
  const projects = recents ? '<div class="w-sub">Recent projects</div>' + recents : '';
  const portals = query.length > 2 && ('client portal'.includes(query.toLowerCase()) || 'share files with client'.includes(query.toLowerCase())) ? navPortalRows() : '';
  if (!found.length) return portals + projects;
  return portals + projects + (query ? '<div class="w-sub">Screens</div>' : '<div class="w-sub">Pinned</div>') + found.map(e => `<button type="button" class="ov-row" data-nav-go data-go-view="${esc(e.view)}"` +
    `${e.tab ? ` data-go-tab="${esc(e.tab)}"` : ''}><strong>${esc(e.label)}</strong><span class="muted">${esc(e.section)}</span></button>`).join('');
}

document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && state.user && typeof ovOpen === 'function' && !state.ov) { e.preventDefault(); ovOpen('search'); }
});
document.addEventListener('click', e => {
  const up = e.target.closest('[data-pin-up]');
  if (up) {
    const order = navPinnedEntries().map(entry => entry.view);
    const index = order.indexOf(up.dataset.pinUp);
    if (index > 0) {
      [order[index - 1], order[index]] = [order[index], order[index - 1]];
      studioSavePins(order);
      document.querySelectorAll('#shellPins .nav-link')[index - 1]?.focus();
    }
    return;
  }
  const portal = e.target.closest('[data-nav-portal]');
  if (portal) { ovClose(true); paFocus(Number(portal.dataset.navPortal)); return; }
  const project = e.target.closest('[data-recent-project]');
  if (project && navCanOpen('projects')) {
    ovClose(true);
    openProject(Number(project.dataset.recentProject));
    return;
  }
  const row = e.target.closest('[data-nav-go]');
  if (!row) return;
  const targetView = row.dataset.goView;
  const targetTab = row.dataset.goTab;
  e.stopPropagation();
  // switchView replaces the overlay history entry; do not queue a competing Back.
  if (typeof ovClose === 'function') ovClose(Boolean(targetView));
  if (targetTab) state.ntTab = targetTab;
  if (targetView) switchView(targetView);
});

/* The one render wrapper for the shell. Every screen module has wrapped render before this file loads, so the page
   is drawn once here, and then the menu, the phone tabs and the trail are refreshed once (they used to run 3 to 4 times). */
const navRenderPage = render;
render = function () {
  if (state.mustSetup2fa) state.view = 'account';
  if (state.view === 'me' && state.user) navPaintMe(); else navRenderPage();
  if (['sales','receipts'].includes(state.view)) salesLabelRows($('mainContent'));
  addTableSearch();
  if (state.user && !$('refreshBanner') && state.refreshFailed?.length && state.view !== 'assistant' && !$('mainContent').querySelector('[data-retry-load]')) {
    $('mainContent').insertAdjacentHTML('afterbegin', refreshBanner());
  }
  markCurrentNavigation();
  navRefresh();
  shellRefresh();
};
