'use strict';
/* StudioOS phone shell (App Flows map): role-specific tabs at the bottom of the screen on a phone: Home, Inbox, Capture, Projects and Me.
   Accounts has Books in place of Projects. Each tab opens a screen that already exists; Home depends on the role. Tapping the tab you
   are on goes back to that tab's top screen. The desktop sidebar is unchanged and the bar is hidden above phone width (shell.css).
   Loaded after app.js and the screen modules. No inline styles (strict CSP). */

const SHELL_HOME = {site_engineer: 'home', architect: 'home', manager: 'home', admin: 'home', accounts: 'home', viewer: 'home'};   // the Home screen builds each role's own widgets

function shellTabs(role, menu) {
  const home = SHELL_HOME[role] || 'overview';
  const tabs = [
    {key: 'home', label: 'Home', icon: 'home', top: home, views: ['home', 'today', 'overview', 'insights', 'mytime', 'myclaims', 'mywork']},
    {key: 'inbox', label: 'Inbox', icon: 'inbox', top: 'tickets', views: ['tickets', 'approvals', 'inbox', 'newtypes', 'timesheets']},
    {key: 'capture', label: 'Ask', icon: 'capture', top: 'assistant', views: ['assistant']},
  ];
  if (role === 'accounts') {
    tabs.push({key: 'books', label: 'Books', icon: 'books', top: 'books', views: ['books', 'sales', 'receipts', 'reports', 'taxtools', 'party', 'expenses', 'bills', 'paid', 'contacts', 'ledger', 'chart', 'budget', 'activity', 'bankfeed', 'monthend', 'moneyfiles', 'periodclose', 'findetail', 'taxrules']});
  } else {
    tabs.push({key: 'projects', label: 'Projects', icon: 'projects', top: 'projects', views: ['projects', 'project', 'planbudget', 'tasks', 'work', 'site', 'sitework', 'documents', 'recycle', 'savedviews', 'projectstatus', 'workmgmt']});
  }
  tabs.push({key: 'me', label: 'Me', icon: 'me', top: 'me', views: ['me', 'account', 'settings', 'automations', 'team', 'agents', 'aireader', 'restructure', 'selfcheck', 'safety', 'universal']});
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
    const count = t.key === 'inbox' ? navInboxWaiting() : 0;
    const badge = count > 0 ? `<span class="tab-badge" aria-hidden="true">${count > 99 ? '99+' : count}</span>` : '';
    const name = count > 0 ? `${t.label}, ${count} waiting` : t.label;
    return `<button type="button" class="tab-btn tab-${t.key}" data-shell-tab="${t.key}" aria-label="${esc(name)}"` +
      `${t.key === active ? ' aria-current="page"' : ''}><span class="tab-icon" aria-hidden="true">${icon(t.icon, 24)}${badge}</span><span class="tab-label">${esc(t.label)}</span></button>`;
  }).join('');
}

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
