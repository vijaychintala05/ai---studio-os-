'use strict';
/* StudioOS phone shell: five tabs at the bottom of the screen on a phone, and a round menu button above them.
   Owner: Home, Money, Ask Sensy, Projects, More. Everyone else keeps Inbox second; Accounts has Books in place of Projects.
   Each tab opens a screen that already exists. Tapping the tab you are on goes back to that tab's top screen. The round button opens
   the screens of the area you are in, upward from the button; a phone has no row of tabs along the top. The computer menu is
   unchanged and both are hidden above phone width (shell.css). Loaded after app.js and the screen modules. No inline styles. */

const SHELL_HOME = {site_engineer: 'home', architect: 'home', manager: 'home', admin: 'home', accounts: 'home', viewer: 'home'};   // the Home screen builds each role's own widgets
const SHELL_MONEY = ['books', 'sales', 'receipts', 'reports', 'taxtools', 'party', 'expenses', 'bills', 'paid', 'contacts', 'ledger', 'chart', 'budget', 'activity', 'bankfeed', 'monthend', 'moneyfiles', 'periodclose', 'findetail', 'taxrules'];

function shellTabs(role, menu) {
  const home = {key: 'home', label: 'Home', icon: 'home', top: SHELL_HOME[role] || 'overview', views: ['home', 'today', 'overview', 'insights', 'mytime', 'myclaims', 'mywork']};
  const inbox = {key: 'inbox', label: 'Inbox', icon: 'inbox', top: 'tickets', views: ['tickets', 'approvals', 'inbox', 'newtypes', 'timesheets']};
  const ai = {key: 'capture', label: 'Ask Sensy', icon: 'capture', top: 'assistant', views: ['assistant']};
  const money = {key: 'books', label: role === 'accounts' ? 'Books' : 'Money', icon: 'books', top: 'books', views: SHELL_MONEY};
  const projects = {key: 'projects', label: 'Projects', icon: 'projects', top: 'projects', views: ['projects', 'project', 'planbudget', 'tasks', 'work', 'site', 'sitework', 'documents', 'recycle', 'savedviews', 'projectstatus', 'workmgmt']};
  const more = {key: 'me', label: 'More', icon: 'more', top: 'me', views: ['me', 'account', 'settings', 'automations', 'team', 'agents', 'aireader', 'restructure', 'selfcheck', 'safety', 'universal']};
  const tabs = role === 'admin' ? [home, money, ai, projects, more] : role === 'accounts' ? [home, inbox, ai, money, more] : [home, inbox, ai, projects, more];
  return menu && !menu.includes('tickets') ? tabs.filter(t => t.key !== 'inbox') : tabs;
}

function shellActive(tabs, view) {
  const hit = tabs.find(t => t.views.includes(view));
  if (hit) return hit.key;
  // Money and People have no tab on most phone bars, so their screens light nothing rather than "Me".
  const section = typeof navSectionOf === 'function' ? navSectionOf(view) : '';
  return section === 'money' || section === 'people' ? '' : 'me';
}

function shellRefresh() {
  let bar = document.getElementById('tabBar');
  const role = state.user && state.user.role;
  if (!role || state.mustSetup2fa) { if (bar) bar.hidden = true; return; }
  if (!bar) {
    bar = document.createElement('nav');
    bar.id = 'tabBar';
    bar.className = 'tab-bar';
    bar.setAttribute('aria-label', 'Main tabs');
    document.body.appendChild(bar);
  }
  const tabs = shellTabs(role, navMenu());
  const active = shellActive(tabs, state.view);
  bar.hidden = false;
  bar.innerHTML = tabs.map(t => {
    // the badge sits on the icon and is read as part of the tab's name (the span itself is hidden from screen readers)
    // the owner has no Inbox tab, so its count sits on More, where Inbox is
    const count = t.key === 'inbox' || (t.key === 'me' && !tabs.some(x => x.key === 'inbox')) ? navInboxWaiting() : 0;
    const badge = count > 0 ? `<span class="tab-badge" aria-hidden="true">${count > 99 ? '99+' : count}</span>` : '';
    const name = count > 0 ? `${t.label}, ${count} waiting` : t.label;
    return `<button type="button" class="tab-btn tab-${t.key}" data-shell-tab="${t.key}" aria-label="${esc(name)}"` +
      `${t.key === active ? ' aria-current="page"' : ''}><span class="tab-icon" aria-hidden="true">${icon(t.icon, 24)}${badge}</span><span class="tab-label">${esc(t.label)}</span></button>`;
  }).join('');
  shellSubMenu();
}

// The round button above the bar: the screens of the area you are in, and nothing else.
function shellSubMenu() {
  let btn = document.getElementById('subMenuBtn'), pop = document.getElementById('subMenu');
  if (!btn) {
    btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'subMenuBtn';
    btn.className = 'sub-fab';
    btn.setAttribute('aria-controls', 'subMenu');
    btn.setAttribute('aria-expanded', 'false');
    pop = document.createElement('nav');
    pop.id = 'subMenu';
    pop.className = 'sub-pop';
    pop.hidden = true;
    document.body.append(pop, btn);
  }
  const area = navAreaMenu();
  if (!area || area.view !== btn.dataset.area) shellSubClose();
  btn.hidden = !area;
  document.body.classList.toggle('has-sub-menu', Boolean(area));
  if (!area) return;
  btn.dataset.area = area.view;
  if (btn.getAttribute('aria-expanded') !== 'true') shellSubPaint(false);
  pop.setAttribute('aria-label', area.label + ' screens');
  const item = t => `<button type="button" class="sub-item" ${destinationAttrs(t)}${area.current(t) ? ' aria-current="page"' : ''}>${esc(t.label)}${tabCount(t)}</button>`;
  const anyOpen = area.groups.some(g => g.tabs.some(area.current));
  pop.innerHTML = `<strong class="sub-title">${esc(area.label)}</strong>` + area.groups.map((g, i) => !g.name ? g.tabs.map(item).join('') :
    `<details class="sub-group" name="sub-groups"${g.tabs.some(area.current) || (!anyOpen && !i) ? ' open' : ''}><summary>${esc(g.name)}</summary>${g.tabs.map(item).join('')}</details>`).join('');
}

function shellSubPaint(open) {
  const btn = document.getElementById('subMenuBtn');
  if (!btn) return;
  btn.setAttribute('aria-expanded', String(open));
  btn.setAttribute('aria-label', open ? 'Close the screen list' : 'Screens here');
  btn.innerHTML = icon(open ? 'close' : 'menu', 24);
}

function shellSubClose(focus) {
  const pop = document.getElementById('subMenu');
  if (!pop || pop.hidden) return;
  pop.hidden = true;
  shellSubPaint(false);
  if (focus) document.getElementById('subMenuBtn')?.focus();
}

document.addEventListener('click', e => {
  const pop = document.getElementById('subMenu');
  if (!pop) return;
  if (e.target.closest('#subMenuBtn')) {
    const open = pop.hidden;
    pop.hidden = !open;
    shellSubPaint(open);
    if (open) (pop.querySelector('[aria-current="page"]') || pop.querySelector('button, summary'))?.focus();
    return;
  }
  if (!pop.hidden && !e.target.closest('#subMenu')) shellSubClose();
  else if (e.target.closest('#subMenu button')) shellSubClose();
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') shellSubClose(true); });
// One group open at a time (also for browsers that do not know details[name]).
document.addEventListener('toggle', e => {
  const d = e.target;
  if (d.matches?.('.sub-group') && d.open) d.parentElement.querySelectorAll('.sub-group[open]').forEach(x => { if (x !== d) x.open = false; });
}, true);
// The button steps back while the page is moving, so it does not hide what is being read.
(() => {
  let timer = 0;
  addEventListener('scroll', e => {
    const btn = document.getElementById('subMenuBtn');
    if (!btn || e.target.closest?.('#subMenu')) return;
    btn.classList.add('faded');
    clearTimeout(timer);
    timer = setTimeout(() => btn.classList.remove('faded'), 500);
  }, {passive: true, capture: true});
})();

document.addEventListener('click', e => {
  const b = e.target.closest('[data-shell-tab]');
  if (!b || !state.user) return;
  const tabs = shellTabs(state.user.role, navMenu());
  const tab = tabs.find(t => t.key === b.dataset.shellTab);
  if (!tab) return;
  if (tab.key === 'inbox') {
    const c = state.inboxCounts || {};
    switchView(!c.tickets && c.approvals ? 'approvals' : tab.top);
    return;
  }
  switchView(tab.top);        // from another tab: its top; on the same tab: back to its top
});
