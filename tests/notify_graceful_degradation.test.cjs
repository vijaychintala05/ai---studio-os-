const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tag, namespaceURI = null, ownerDocument = null) { this.tagName = tag; this.namespaceURI = namespaceURI; this.ownerDocument = ownerDocument; this.children = []; this.listeners = {}; this.hidden = false; this.attributes = {}; this.className = ''; this.textContent = ''; }
  append(...nodes) { for (const node of nodes) this.appendChild(node); }
  appendChild(node) { node.parent = this; this.children.push(node); return node; }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  focus() { if (this.ownerDocument) this.ownerDocument.activeElement = this; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  contains(node) { return this === node || this.children.some(child => child.contains && child.contains(node)); }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); }
  click() { return this.listeners.click && this.listeners.click({target: this}); }
  change() { return this.listeners.change && this.listeners.change({target: this}); }
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
}

async function settle() { for (let i = 0; i < 30; i++) await Promise.resolve(); }

function find(node, predicate) {
  if (predicate(node)) return node;
  for (const child of node.children || []) { const match = find(child, predicate); if (match) return match; }
  return null;
}

function setup({ready, holdSettings = false, unavailable = false, singleNotice = false} = {}) {
  const mount = new Element('div');
  const calls = [];
  const held = {email: deferred(), calendar: deferred(), quiet: deferred()};
  const state = {read: new Set(), failMine: false, emptyMine: false, holdNextMine: false, heldMine: null};
  const notices = [
    {id: 'fictional-1', title: 'Site access needs review', body: 'Check the west entrance.', urgency: 'urgent'},
    {id: 'fictional-2', title: 'Delivery window changed', body: 'The acoustic panels arrive at 14:00.', urgency: 'normal'},
  ].slice(0, singleNotice ? 1 : 2);
  const documentListeners = {};
  const serviceWorkerListeners = {};
  const document = {
    cookie: '', hidden: false, activeElement: null, getElementById: () => mount,
    createElement: tag => new Element(tag, null, document),
    createElementNS: (namespace, tag) => new Element(tag, namespace, document),
    addEventListener: (name, fn) => { documentListeners[name] = fn; },
  };
  const navigator = {
    userAgent: 'Chromium', platform: 'Linux', maxTouchPoints: 0,
    serviceWorker: {register: async () => ({}), ready: ready.promise, addEventListener: (name, fn) => { serviceWorkerListeners[name] = fn; }},
  };
  const jsonResponse = body => ({ok: true, json: async () => body});
  const fetch = async (path, options = {}) => {
    calls.push([path, options.method || 'GET', options.body]);
    if (path === '/api/notifications/mine') {
      if (state.failMine) return {ok: false, json: async () => ({detail: 'Fictional notice service unavailable'})};
      const items = state.emptyMine ? [] : notices.map(item => ({...item, read: state.read.has(item.id)}));
      const response = jsonResponse({unread: items.filter(item => !item.read).length, items});
      if (state.holdNextMine) { state.holdNextMine = false; state.heldMine = deferred(); return state.heldMine.promise; }
      return response;
    }
    if (path.endsWith('/read')) { state.read.add(path.split('/').at(-2)); return jsonResponse({}); }
    if (path === '/api/notifications/push/status') {
      if (unavailable) throw new Error('offline');
      return jsonResponse({configured: true, subscribed: false, public_key: 'AQ'});
    }
    if (path === '/api/notifications/email') {
      if (options.method === 'PUT') return jsonResponse({});
      if (unavailable) throw new Error('offline');
      if (holdSettings) return held.email.promise;
      return jsonResponse({configured: true, has_email: true, mode: 'urgent', modes: [{id: 'urgent', label: 'Urgent only'}, {id: 'all', label: 'All notices'}]});
    }
    if (path === '/api/notifications/calendar') {
      if (unavailable) throw new Error('offline');
      if (holdSettings) return held.calendar.promise;
      return jsonResponse({on: false});
    }
    if (path === '/api/notifications/quiet-hours') {
      if (options.method === 'PUT') return jsonResponse({});
      if (unavailable) throw new Error('offline');
      if (holdSettings) return held.quiet.promise;
      return jsonResponse({quiet_start: 22, quiet_end: 7});
    }
    throw new Error(`Unexpected request ${path}`);
  };
  const context = {document, navigator, fetch, location: {assign() {}}, window: {matchMedia: () => ({matches: false})},
    setInterval() {}, atob: text => Buffer.from(text, 'base64').toString('binary'), Uint8Array, Promise, String, Error};
  vm.runInNewContext(readFileSync(require.resolve('../studioos/static/notify.js'), 'utf8'), context);
  return {mount, calls, held, state, document, documentListeners, serviceWorkerListeners, ready};
}

Element.prototype.replaceWith = function (node) { this.replacement = node; node.parent = this; };

async function open(app) {
  await settle();
  const wrap = app.mount.replacement;
  const button = wrap.children[0];
  const panel = wrap.children[1];
  await button.click();
  await settle();
  return {button, panel};
}

async function main() {
  const failureReady = deferred();
  failureReady.resolve({pushManager: {getSubscription: async () => null}});
  const failedLoad = setup({ready: failureReady, singleNotice: true});
  await settle();
  const failureWrap = failedLoad.mount.replacement;
  const failureButton = failureWrap.children[0];
  const failurePanel = failureWrap.children[1];
  failedLoad.state.failMine = true;
  await failureButton.click();
  await settle();
  const failureMessage = find(failurePanel, node => node.className === 'notify-empty');
  assert.equal(failureMessage.textContent, 'Could not load notices. Close and reopen the bell to try again.', 'failed notices fetch must not appear as a successful empty inbox');
  assert.equal(failurePanel.children.filter(node => node.className.includes('notify-item')).length, 0);

  failedLoad.state.failMine = false;
  failedLoad.state.emptyMine = true;
  await failureButton.click();
  await failureButton.click();
  await settle();
  assert.equal(find(failurePanel, node => node.className === 'notify-empty').textContent, 'Nothing new. Notices that need you will show here.');
  assert.equal(failurePanel.children.filter(node => node.className.includes('notify-item')).length, 0);

  failedLoad.state.emptyMine = false;
  await failureButton.click();
  await failureButton.click();
  await settle();
  assert.equal(failurePanel.children.filter(node => node.className.includes('notify-item')).length, 1, 'a successful retry should restore one row without duplicates');
  assert.equal(failurePanel.children.find(node => node.className.includes('notify-item')).className, 'notify-item is-unread is-urgent');
  assert.equal(failedLoad.mount.replacement.children[0].children[1].textContent, '1', 'unread badge should return on retry');
  assert.ok(failedLoad.calls.every(([, method]) => method === 'GET'), 'opening and retrying notices should not write records');

  const raceReady = deferred();
  raceReady.resolve({pushManager: {getSubscription: async () => null}});
  const badgeRace = setup({ready: raceReady, singleNotice: true});
  const race = await open(badgeRace);
  assert.equal(race.button.children[1].textContent, '1');
  badgeRace.state.holdNextMine = true;
  badgeRace.serviceWorkerListeners.message();
  await settle();
  assert.ok(badgeRace.state.heldMine, 'background count refresh should be held');
  await find(race.panel, node => node.className.includes('notify-item')).click();
  await settle();
  assert.equal(badgeRace.state.read.has('fictional-1'), true, 'the fixture notice should be marked read');
  assert.equal(race.panel.children.filter(node => node.className.includes('notify-item is-unread')).length, 0, 'fresh list should show the notice as read');
  assert.equal(race.button.children[1].hidden, true, 'fresh list should clear the unread badge');
  badgeRace.state.heldMine.resolve({ok: true, json: async () => ({unread: 1, items: [{id: 'fictional-1', title: 'Site access needs review', body: 'Check the west entrance.', urgency: 'urgent', read: false}]})});
  await settle();
  assert.equal(race.button.children[1].hidden, true, 'an older background response must not restore a stale unread badge');
  assert.equal(race.panel.children.filter(node => node.className.includes('notify-item is-unread')).length, 0, 'the stale response must not change the read row');
  assert.deepEqual(badgeRace.calls.filter(([, method]) => method !== 'GET').map(([path, method]) => [path, method]), [['/api/notifications/fictional-1/read', 'POST']]);

  const blockedReady = deferred();
  const blockedPush = setup({ready: blockedReady, holdSettings: true});
  const blocked = await open(blockedPush);
  assert.equal(blocked.panel.children.filter(node => node.className.includes('notify-item')).length, 2, 'notice list should render while serviceWorker.ready is pending');
  await find(blocked.panel, node => node.className.includes('notify-item')).click();
  await settle();
  assert.deepEqual([...blockedPush.state.read], ['fictional-1'], 'notice read should work while push setup is pending');
  const blockedMore = find(blocked.panel, node => node.tagName === 'details');
  find(blocked.panel, node => node.className.includes('notify-item is-unread')).focus();
  let prevented = false;
  blockedPush.documentListeners.keydown({key: 'Escape', preventDefault: () => { prevented = true; }});
  assert.equal(prevented, true, 'Escape should prevent its default action while closing notices');
  assert.equal(blocked.panel.hidden, true, 'Escape should close the panel while optional setup is pending');
  assert.equal(blockedPush.document.activeElement, blocked.button, 'Escape should return focus to the bell');
  blockedPush.held.email.resolve({ok: true, json: async () => ({configured: true, has_email: true, mode: 'urgent', modes: []})});
  blockedPush.held.calendar.resolve({ok: true, json: async () => ({on: false})});
  blockedPush.held.quiet.resolve({ok: true, json: async () => ({quiet_start: 22, quiet_end: 7})});
  blockedReady.resolve({pushManager: {getSubscription: async () => null}});
  await settle();
  assert.equal(blocked.panel.hidden, true, 'late settings results must not reopen the closed panel');
  assert.equal(blockedMore.children.length, 1, 'late settings results must not fill the closed panel');

  const ready = deferred();
  ready.resolve({pushManager: {getSubscription: async () => null}});
  const pending = setup({ready, holdSettings: true});
  const {button, panel} = await open(pending);
  assert.equal(panel.children.filter(node => node.className.includes('notify-item')).length, 2, 'notice list should not wait for optional settings');
  assert.ok(panel.children[1].children.length, 'push controls should appear when push setup succeeds');
  assert.equal(panel.children[2].children.length, 1, 'email, calendar and quiet-hours requests are still pending');

  const first = find(panel, node => node.className.includes('notify-item'));
  await first.click();
  await settle();
  assert.deepEqual([...pending.state.read], ['fictional-1'], 'reading one notice should mark only that notice');
  assert.equal(panel.children.filter(node => node.className.includes('notify-item is-unread')).length, 1);
  assert.ok(pending.calls.some(([path, method]) => path === '/api/notifications/fictional-1/read' && method === 'POST'));

  // Settings finishing after a later close must not update the detached panel.
  const oldMore = panel.children.find(node => node.tagName === 'details');
  await button.click();
  for (const [name, result] of Object.entries({
    email: {configured: true, has_email: true, mode: 'urgent', modes: []}, calendar: {on: false}, quiet: {quiet_start: 22, quiet_end: 7},
  })) pending.held[name].resolve({ok: true, json: async () => result});
  await settle();
  assert.equal(oldMore.children.length, 1, 'late settings results must not populate a closed panel');

  const unavailable = setup({ready, unavailable: true});
  const failedSettings = await open(unavailable);
  assert.equal(failedSettings.panel.children.filter(node => node.className.includes('notify-item')).length, 2, 'notices should render when optional settings are unavailable');

  const normal = setup({ready});
  const regular = await open(normal);
  await settle();
  const more = regular.panel.children.find(node => node.tagName === 'details');
  assert.equal(more.hidden, false);
  assert.equal(more.children.length, 4, 'email, calendar and quiet-hours controls should appear after loading');
  const emailSelect = find(more, node => node.tagName === 'select');
  emailSelect.value = 'all';
  await emailSelect.change();
  assert.ok(normal.calls.some(([path, method, body]) => path === '/api/notifications/email' && method === 'PUT' && JSON.parse(body).mode === 'all'), 'email preference should still save');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
