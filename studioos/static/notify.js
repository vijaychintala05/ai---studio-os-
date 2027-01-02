'use strict';
/* StudioOS notices: a bell with the unread count, the list of notices, the button that turns on phone alerts, and
   (under "Email, calendar and quiet hours") which notices also come by email, a private calendar link for Google Calendar,
   and the hours when notices that are not urgent wait.
   Phone alerts on an iPhone need StudioOS added to the Home Screen first (Share, then Add to Home Screen), iOS 16.4 or newer,
   and the button below must be tapped by the person: the phone refuses to ask for permission any other way.
   No inline styles (strict CSP). */
(function () {
  const mount = document.getElementById('notifyMount');
  if (!mount) return;
  const csrfToken = () => decodeURIComponent(document.cookie.split('; ').find(x => x.startsWith('studioos_csrf='))?.split('=')[1] || '');
  async function api(path, options) {
    const method = (options && options.method) || 'GET';
    const headers = {Accept: 'application/json'};
    if (method !== 'GET') { headers['X-CSRF-Token'] = csrfToken(); headers['Content-Type'] = 'application/json'; }
    const res = await fetch(path, {method, credentials: 'same-origin', headers, body: options && options.body});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'That didn\'t work. Try again.');
    return data;
  }
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; };

  const wrap = el('div', 'notify-wrap');
  const btn = el('button', 'icon-btn notify-btn');
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('width', '20');
  svg.setAttribute('height', '20');
  svg.setAttribute('aria-hidden', 'true');
  const bell = document.createElementNS(svg.namespaceURI, 'path');
  bell.setAttribute('d', 'M6 9a6 6 0 0 1 12 0c0 6 3 6 3 8H3c0-2 3-2 3-8M10 20a2.5 2.5 0 0 0 4 0');
  bell.setAttribute('fill', 'none');
  bell.setAttribute('stroke', 'currentColor');
  bell.setAttribute('stroke-width', '2');
  bell.setAttribute('stroke-linejoin', 'round');
  svg.appendChild(bell);
  btn.appendChild(svg);
  btn.type = 'button'; btn.setAttribute('aria-label', 'Notices'); btn.title = 'Notices'; btn.setAttribute('aria-expanded', 'false');
  const badge = el('span', 'notify-badge'); badge.hidden = true;
  btn.appendChild(badge);
  const panel = el('div', 'notify-panel'); panel.hidden = true; panel.setAttribute('role', 'group'); panel.setAttribute('aria-label', 'Notices');
  wrap.append(btn, panel);
  mount.replaceWith(wrap);

  function standalone() { return window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true; }
  function isApple() { return /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1); }
  const device = /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1) ? 'phone' : 'computer';
  const alerts = device === 'phone' ? 'phone alerts' : 'alerts';
  const Alerts = device === 'phone' ? 'Phone alerts' : 'Alerts';
  function keyBytes(text) {
    const pad = '='.repeat((4 - text.length % 4) % 4);
    const raw = atob((text + pad).replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, c => c.charCodeAt(0));
  }

  async function registration() {
    if (!('serviceWorker' in navigator)) return null;
    return navigator.serviceWorker.register('/sw.js').then(() => navigator.serviceWorker.ready).catch(() => null);
  }

  /* Phone alerts are on by default. The phone itself insists on one tap the first time, so StudioOS asks once on the page.
     After that, every time the app opens it quietly checks this phone is still registered and repairs it if not.
     Only "Turn off" on this phone stops that. */
  const OFF_KEY = 'studioos-phone-alerts-off', LATER_KEY = 'studioos-phone-alerts-later', ASK_AGAIN_MS = 7 * 86400000;
  const remember = (key, value) => { try { if (value) localStorage.setItem(key, value); else localStorage.removeItem(key); } catch (e) { /* private browsing */ } };
  const recall = key => { try { return localStorage.getItem(key); } catch (e) { return null; } };

  async function connectPhone(reg, publicKey) {
    const key = keyBytes(publicKey);
    let sub = await reg.pushManager.getSubscription();
    const used = sub && sub.options && sub.options.applicationServerKey;
    if (used) {   // made with an older server key: it can never receive an alert, so replace it
      const old = new Uint8Array(used);
      if (old.length !== key.length || old.some((b, i) => b !== key[i])) { await sub.unsubscribe(); sub = null; }
    }
    if (!sub) sub = await reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: key});
    await api('/api/notifications/push/subscribe', {method: 'POST', body: JSON.stringify({endpoint: sub.endpoint})});
  }

  let askBox = null;
  function closeAsk() { if (askBox) askBox.remove(); askBox = null; }
  function askForAlerts(text, canTurnOn) {
    const page = document.getElementById('mainContent');
    if (askBox || !page) return;
    askBox = el('div', 'notify-ask'); askBox.setAttribute('role', 'region'); askBox.setAttribute('aria-label', 'Phone alerts');
    const note = el('p', '', text); note.setAttribute('role', 'status');
    const row = el('div', 'notify-ask-actions');
    if (canTurnOn) {
      const on = el('button', 'btn btn-primary btn-sm', 'Turn on phone alerts'); on.type = 'button';
      on.addEventListener('click', async () => { on.disabled = true; const done = await turnOn(note); on.disabled = false; if (done) { row.remove(); setTimeout(closeAsk, 6000); } });
      row.appendChild(on);
    }
    const later = el('button', 'btn btn-secondary btn-sm', 'Not now'); later.type = 'button';
    later.addEventListener('click', () => { remember(LATER_KEY, String(Date.now())); closeAsk(); });
    row.appendChild(later);
    askBox.append(note, row);
    page.before(askBox);
  }

  async function keepAlertsOn() {
    try {
      if (recall(OFF_KEY)) return;
      const phone = window.matchMedia('(pointer: coarse)').matches;
      const needsHomeScreen = isApple() && !standalone();
      if (!needsHomeScreen && !('Notification' in window && 'PushManager' in window)) return;
      const status = await api('/api/notifications/push/status');
      if (!status.configured) return;
      if (!needsHomeScreen && Notification.permission === 'granted') {
        const reg = await registration();
        if (reg) await connectPhone(reg, status.public_key);
        return;
      }
      if (!phone || Date.now() - Number(recall(LATER_KEY) || 0) < ASK_AGAIN_MS) return;
      if (needsHomeScreen) askForAlerts('Get StudioOS alerts on this phone: tap the Share button, choose Add to Home Screen, then open StudioOS from the Home Screen.', false);
      else if (Notification.permission === 'default') askForAlerts('Get an alert on this phone when a task or approval needs you.', true);
    } catch (e) { /* the bell still works; try again next time the app opens */ }
  }

  async function turnOn(note) {
    try {
      const status = await api('/api/notifications/push/status');
      if (!status.configured) { note.textContent = `${Alerts} are not switched on for this StudioOS yet. ${state.user?.role === 'admin' ? 'Whoever installed it adds the alert keys on the server (Phone alerts, in the installation guide).' : 'Ask the owner to finish the alert setup.'}`; return; }
      const reg = await registration();
      if (!reg || !('PushManager' in window)) { note.textContent = 'This browser cannot receive alerts. On an iPhone, add StudioOS to the Home Screen and open it from there.'; return; }
      const permission = await Notification.requestPermission();
      if (permission !== 'granted') { note.textContent = device === 'phone' ? 'Alerts are blocked. Open Settings on your phone, find StudioOS, and allow Notifications.' : 'Alerts are blocked. Open this site’s settings in your browser and allow Notifications.'; return; }
      await connectPhone(reg, status.public_key);
      remember(OFF_KEY, ''); remember(LATER_KEY, '');
      const test = await api('/api/notifications/push/test', {method: 'POST'});
      const text = test.sent ? `Done. A test alert is on its way to this ${device}.`
        : `This ${device} is ready, but the test alert could not be sent. Ask the owner to check the alert setup.`;
      note.textContent = text;
      render();
      return true;
    } catch (e) { note.textContent = e.message || 'Could not turn on alerts. Try again.'; }
  }

  async function turnOff(note) {
    try {
      remember(OFF_KEY, '1');
      const reg = await registration();
      const sub = reg && await reg.pushManager.getSubscription();
      if (sub) { await api('/api/notifications/push/unsubscribe', {method: 'POST', body: JSON.stringify({endpoint: sub.endpoint})}); await sub.unsubscribe(); }
      note.textContent = `${Alerts} are off for this ${device}.`;
      render();
    } catch (e) { note.textContent = e.message || 'Could not turn off alerts.'; }
  }

  async function setupBox() {
    const box = el('div', 'notify-setup'); const note = el('p');
    let status = {configured: false, subscribed: false};
    try { status = await api('/api/notifications/push/status'); } catch (e) { /* the list still works */ }
    let subscribedHere = false;
    try { const reg = await registration(); subscribedHere = !!(reg && await reg.pushManager.getSubscription()) && status.subscribed; } catch (e) { /* ignore */ }
    if (isApple() && !standalone()) {
      note.textContent = 'To get alerts on this iPhone: tap the Share button, choose Add to Home Screen, then open StudioOS from the Home Screen and tap the bell.';
      box.appendChild(note);
    } else if (subscribedHere) {
      note.textContent = `${Alerts} are on for this ${device}.`;
      const off = el('button', 'btn btn-secondary btn-sm', 'Turn off'); off.type = 'button'; off.addEventListener('click', () => turnOff(note));
      const test = el('button', 'btn btn-secondary btn-sm', 'Send me a test'); test.type = 'button';
      test.addEventListener('click', () => api('/api/notifications/push/test', {method: 'POST'}).then(r => { note.textContent = r.sent ? 'Test sent.' : 'The test alert could not be sent. Ask the owner to check the alert setup.'; }).catch(e => { note.textContent = e.message; }));
      box.append(note, test, off);
    } else {
      note.textContent = status.configured ? `Get an alert on this ${device} when something needs you.` : `${Alerts} are not switched on for this StudioOS yet. ${state.user?.role === 'admin' ? 'Whoever installed it adds the alert keys on the server (Phone alerts, in the installation guide).' : 'Ask the owner to finish the alert setup.'}`;
      box.appendChild(note);
      if (status.configured) { const on = el('button', 'btn btn-primary btn-sm', `Turn on ${alerts}`); on.type = 'button'; on.addEventListener('click', () => turnOn(note)); box.appendChild(on); }
    }
    return box;
  }

  // Email me: which of my own notices also come by email. Shown only when the owner has set up the mail server.
  async function emailBox() {
    const box = el('div', 'notify-setup'); const note = el('p');
    let status = null;
    try { status = await api('/api/notifications/email'); } catch (e) { return null; }
    if (!status.configured) { note.textContent = 'Email notices are not switched on for this StudioOS yet. Ask the owner to finish the mail setup.'; box.appendChild(note); return box; }
    if (!status.has_email) { note.textContent = 'Add your email address to your StudioOS profile to get notices by email.'; box.appendChild(note); return box; }
    const label = el('label', 'notify-field', 'Email me');
    const pick = el('select');
    for (const m of status.modes) { const o = el('option', '', m.label); o.value = m.id; o.selected = m.id === status.mode; pick.appendChild(o); }
    pick.addEventListener('change', () => api('/api/notifications/email', {method: 'PUT', body: JSON.stringify({mode: pick.value})})
      .then(() => { note.textContent = 'Saved.'; }).catch(e => { note.textContent = e.message; }));
    label.appendChild(pick);
    const test = el('button', 'btn btn-secondary btn-sm', 'Send me a test email'); test.type = 'button';
    test.addEventListener('click', () => api('/api/notifications/email/test', {method: 'POST'})
      .then(() => { note.textContent = 'Test email sent. Check your inbox (and spam folder).'; }).catch(e => { note.textContent = e.message; }));
    box.append(label, note, test);
    return box;
  }

  // My tasks in Google Calendar: a private link that Google Calendar reads by itself. Shown once, when it is made.
  async function calendarBox() {
    const box = el('div', 'notify-setup'); const note = el('p');
    let status = null;
    try { status = await api('/api/notifications/calendar'); } catch (e) { return null; }
    const show = (url) => {
      box.replaceChildren();
      const how = el('p', '', 'In Google Calendar on a computer: next to "Other calendars" press +, choose "From URL", paste this link and press "Add calendar". Keep the link private: anyone who has it can see your task names.');
      const field = el('input', 'notify-link'); field.type = 'text'; field.readOnly = true; field.value = url; field.setAttribute('aria-label', 'Your calendar link');
      const copy = el('button', 'btn btn-secondary btn-sm', 'Copy link'); copy.type = 'button';
      copy.addEventListener('click', () => { field.select(); (navigator.clipboard ? navigator.clipboard.writeText(url) : Promise.reject()).then(() => { copy.textContent = 'Copied'; }).catch(() => { copy.textContent = 'Select and copy the link'; }); });
      box.append(how, field, copy);
    };
    const make = (text) => { const b = el('button', 'btn btn-secondary btn-sm', text); b.type = 'button';
      b.addEventListener('click', () => api('/api/notifications/calendar/link', {method: 'POST'}).then(d => show(d.url)).catch(e => { note.textContent = e.message; })); return b; };
    if (status.on) {
      note.textContent = 'Your tasks are on your calendar link. Lost the link, or shared it by mistake? Make a new one: the old one stops working.';
      const off = el('button', 'btn btn-secondary btn-sm', 'Switch off'); off.type = 'button';
      off.addEventListener('click', () => api('/api/notifications/calendar', {method: 'DELETE'}).then(() => { note.textContent = 'Calendar link switched off.'; off.remove(); }).catch(e => { note.textContent = e.message; }));
      box.append(note, make('Make a new link'), off);
    } else {
      note.textContent = 'See your StudioOS tasks with due dates in Google Calendar.';
      box.append(note, make('Get my calendar link'));
    }
    return box;
  }

  // Google: connect once, then sign in with Google and get task reminders in Google Calendar.
  async function googleBox() {
    let status = null;
    try { status = await api('/api/auth/google/connection'); } catch (e) { return null; }
    if (!status.available) return null;
    const box = el('div', 'notify-setup'); const note = el('p');
    const button = (text, action) => { const b = el('button', 'btn btn-secondary btn-sm', text); b.type = 'button';
      b.addEventListener('click', () => action().catch(e => { note.textContent = e.message; })); return b; };
    const connect = () => api('/api/auth/google/connect', {method: 'POST'}).then(d => location.assign(d.url));
    if (!status.connected) {
      note.textContent = 'Connect Google to sign in with it and get task reminders in Google Calendar.';
      box.append(note, button('Connect Google', connect));
    } else {
      note.textContent = 'Google connected: ' + status.email + '. ' + (status.problem || 'Your tasks are kept in the "StudioOS tasks" calendar.');
      box.append(note);
      if (status.problem) box.append(button('Connect again', connect));
      box.append(button('Disconnect', () => api('/api/auth/google/connection', {method: 'DELETE'}).then(() => { box.replaceChildren(note); note.textContent = 'Google disconnected.'; })));
    }
    return box;
  }

  // Todoist: paste your own token once, and your open tasks are kept in your Todoist.
  async function todoistBox() {
    let status = null;
    try { status = await api('/api/todoist/connection'); } catch (e) { return null; }
    if (!status.available) return null;
    const box = el('div', 'notify-setup'); const note = el('p');
    const button = (text, action) => { const b = el('button', 'btn btn-secondary btn-sm', text); b.type = 'button';
      b.addEventListener('click', () => action().catch(e => { note.textContent = e.message; })); return b; };
    const draw = (now) => {
      box.replaceChildren(note);
      if (now.connected && !now.problem) {
        note.textContent = 'Todoist connected. Your open tasks are sent there every few minutes. Changes made in Todoist do not come back.';
        box.append(button('Disconnect Todoist', () => api('/api/todoist/connection', {method: 'DELETE'}).then(draw)));
        return;
      }
      note.textContent = now.problem || 'Send your tasks to Todoist. In Todoist open Settings, Integrations, Developer, copy your API token and paste it here.';
      const field = el('input', 'notify-link'); field.type = 'password'; field.autocomplete = 'off'; field.setAttribute('aria-label', 'Your Todoist API token');
      box.append(field, button('Connect Todoist', () => api('/api/todoist/connection', {method: 'PUT', body: JSON.stringify({token: field.value})}).then(draw)));
    };
    draw(status);
    return box;
  }

  // Quiet hours: notices that are not urgent wait until they end. The same start and end means none.
  async function quietBox() {
    const box = el('div', 'notify-setup'); const note = el('p', '', 'Quiet hours: notices that are not urgent wait until they end.');
    let q = null;
    try { q = await api('/api/notifications/quiet-hours'); } catch (e) { return null; }
    const hour = (name, label, chosen) => {
      const wrapLabel = el('label', 'notify-field', label); const pick = el('select'); pick.name = name;
      for (let h = 0; h < 24; h++) { const o = el('option', '', String(h).padStart(2, '0') + ':00'); o.value = String(h); o.selected = h === chosen; pick.appendChild(o); }
      wrapLabel.appendChild(pick); return [wrapLabel, pick];
    };
    const [fromLabel, from] = hour('quiet_start', 'From', q.quiet_start);
    const [toLabel, to] = hour('quiet_end', 'Until', q.quiet_end);
    const save = () => api('/api/notifications/quiet-hours', {method: 'PUT', body: JSON.stringify({quiet_start: Number(from.value), quiet_end: Number(to.value)})})
      .then(() => { note.textContent = from.value === to.value ? 'Saved. No quiet hours.' : 'Quiet hours saved.'; }).catch(e => { note.textContent = e.message; });
    from.addEventListener('change', save); to.addEventListener('change', save);
    box.append(note, fromLabel, toLabel);
    return box;
  }

  function setBadge(n) { badge.textContent = n > 99 ? '99+' : String(n); badge.hidden = !n; btn.setAttribute('aria-label', n ? `Notices, ${n} unread` : 'Notices'); }

  let countRefreshVersion = 0, checkedAlerts = false;
  async function refreshCount() {
    const version = ++countRefreshVersion;
    try {
      const data = await api('/api/notifications/mine');
      if (version === countRefreshVersion) setBadge(data.unread || 0);
      if (!checkedAlerts) { checkedAlerts = true; keepAlertsOn(); }
      return data;
    } catch (e) { return null; }
  }

  let renderVersion = 0;
  // My account and Settings open the bell at its choices: email, calendar, Todoist and quiet hours.
  window.openNoticeChoices = () => { if (panel.hidden) btn.click(); setTimeout(() => { const more = panel.querySelector('.notify-more'); if (more) { more.open = true; more.scrollIntoView({block: 'nearest'}); } }, 400); };
  /* A notice opens the very thing it is about: the request or the task, not only the app's first screen. */
  async function openNoticeLink(link) {
    const found = /^\/?#\/(tickets|task|approvals|portal|sitework|record|person)(?:\/(\d+))?$/.exec(link || '');
    if (!found) return false;
    if (found[1] === 'task') { openTaskDetailDrawer(Number(found[2])); return true; }
    if (found[1] === 'portal') { paFocus(Number(found[2])); return true; }      // the client portal of that project
    if (found[1] === 'sitework') { swOpenSnags(Number(found[2]) || null); return true; }   // the snags of that project
    if (found[1] === 'person') { state.gk.ui.pePersonSection = 'projects'; peOpenPerson(Number(found[2])); return true; }   // someone who just joined: put them on a project
    if (found[1] === 'record') {                                                         // one record of your own kinds, with its comments
      const id = Number(found[2]);
      if (!navCanOpen('work')) {                                                          // no such screen for this role: the record's comments alone
        try {
          const r = await api('/api/graph/record/' + id);
          openSenseDrawer(r.label, r.type_title + (r.project ? ' · ' + r.project : ''), `<div id="uTalk-${id}" data-type="${esc(r.type_key)}"></div>`);
          await uShowComments(id);
        } catch (e) { notify(e.message, true); }
        return true;
      }
      try { if (!state.g.catalog) await gLoad(); switchView('work'); await gOpen(Number(found[2])); } catch (e) { notify(e.message, true); }
      return true;
    }
    try {
      const ticket = found[2] ? await api('/api/tickets/' + Number(found[2])) : null;
      switchView(found[1]);
      state.ticketDetail = ticket;
      window.render();
      if (ticket) document.getElementById('ticketReview')?.scrollIntoView({block: 'start'});
    } catch (e) { notify(e.message, true); }
    return true;
  }
  // The same link opened from a phone alert or an email arrives in the address, once the person is signed in.
  const noticeLink = /^#\/(tickets|task|portal|sitework|record|person)\/\d+$/;
  const arrived = noticeLink.test(location.hash) ? location.hash : '';
  // ... or in a StudioOS that is already open.
  if (typeof window.addEventListener === 'function') window.addEventListener('hashchange', () => { if (state.user && !state.mustSetup2fa && !history.state && noticeLink.test(location.hash)) openNoticeLink(location.hash); });
  if (arrived && typeof onAfterRender === 'function') {
    let done = false;
    onAfterRender(() => { if (done || !state.user || state.mustSetup2fa || !Array.isArray(state.tickets)) return; done = true; openNoticeLink(arrived); });
  }

  async function render() {
    const version = ++renderVersion;
    const data = await refreshCount();
    if (version !== renderVersion || panel.hidden) return;
    panel.replaceChildren();
    const head = el('div', 'notify-head'); head.appendChild(el('strong', '', 'Notices'));
    if (data?.unread > 1) {
      const all = el('button', 'btn btn-secondary btn-sm', 'Mark all as read'); all.type = 'button';
      all.addEventListener('click', () => api('/api/notifications/read-all', {method: 'POST'}).then(render).catch(e => notify(e.message, true)));
      head.appendChild(all);
    }
    const pushSlot = el('div', 'notify-push-slot');
    const more = el('details', 'notify-more'); more.appendChild(el('summary', '', 'Email, calendar and quiet hours'));
    panel.append(head, pushSlot, more);
    if (!data) {
      panel.appendChild(el('div', 'notify-empty', 'Could not load notices. Close and reopen the bell to try again.'));
    } else if (!data.items.length) {
      panel.appendChild(el('div', 'notify-empty', 'Nothing new. Notices that need you will show here.'));
    }
    for (const item of (data && data.items) || []) {
      const row = el('button', 'notify-item' + (item.read ? '' : ' is-unread') + (item.urgency === 'urgent' ? ' is-urgent' : ''));
      row.type = 'button';
      row.appendChild(el('span', 'notify-title', item.title));
      if (item.body) row.appendChild(el('span', 'notify-body', item.body));
      row.addEventListener('click', async () => {
        try { await api(`/api/notifications/${item.id}/read`, {method: 'POST'}); } catch (e) { /* still open it */ }
        refreshCount();
        if (await openNoticeLink(item.link)) { panel.hidden = true; btn.setAttribute('aria-expanded', 'false'); renderVersion++; return; }
        if (item.link && item.link !== '/' && item.link.startsWith('/') && !item.link.startsWith('//')) { panel.hidden = true; btn.setAttribute('aria-expanded', 'false'); renderVersion++; location.assign(item.link); } else render();
      });
      panel.appendChild(row);
    }
    // The boxes always stand in the same order: one that is ready early waits for those above it.
    const settled = new Map();
    const fillWhenReady = (request, parent) => {
      const above = settled.get(parent) || Promise.resolve();
      settled.set(parent, above.then(() => request).then(box => { if (box && version === renderVersion && !panel.hidden) parent.appendChild(box); }));
    };
    // Optional settings can wait on push, email, calendar or quiet-hours services.
    // Render notices first, then let each settings section arrive independently.
    fillWhenReady(setupBox(), pushSlot);
    fillWhenReady(emailBox(), more);
    fillWhenReady(googleBox(), more);
    fillWhenReady(calendarBox(), more);
    fillWhenReady(todoistBox(), more);
    fillWhenReady(quietBox(), more);
  }

  btn.addEventListener('click', () => {
    const open = panel.hidden;
    panel.hidden = !open; btn.setAttribute('aria-expanded', String(open));
    if (open) render();
    else renderVersion++;
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || panel.hidden) return;
    event.preventDefault();
    panel.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    renderVersion++;
    btn.focus();
  });
  document.addEventListener('click', e => { if (!wrap.contains(e.target) && !panel.hidden) { panel.hidden = true; btn.setAttribute('aria-expanded', 'false'); renderVersion++; } });
  if ('serviceWorker' in navigator) navigator.serviceWorker.addEventListener('message', () => refreshCount());

  // Count unread now and every minute while signed in. A signed-out page just gets a refusal, which is ignored.
  refreshCount();
  setInterval(() => { if (!document.hidden) refreshCount(); }, 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshCount(); });
})();
