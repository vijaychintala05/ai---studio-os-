// Phone alerts are on by default: ask once, repair quietly, respect "Turn off". Fictional data only.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const source = readFileSync(join(__dirname, '../studioos/static/notify.js'), 'utf8');

class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.listeners = {}; this.hidden = false; this.className = ''; this.textContent = ''; }
  append(...n) { n.forEach(x => this.appendChild(x)); }
  appendChild(n) { n.parent = this; this.children.push(n); return n; }
  replaceChildren(...n) { this.children = []; this.append(...n); }
  replaceWith(n) { this.replacement = n; }
  before(n) { n.parent = this.parent; this.parent.children.unshift(n); }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this); }
  setAttribute() {} focus() {} contains() { return false; }
  addEventListener(k, f) { this.listeners[k] = f; }
}
const all = n => [n, ...n.children.flatMap(all)];
const settle = async () => { for (let i = 0; i < 80; i++) await Promise.resolve(); };

async function run({permission = 'default', answer = 'granted', coarse = true, configured = true, stored = {}, sub = null,
  iphoneSafari = false, sent = 1, signedIn = true} = {}) {
  const page = new El('div'), main = page.appendChild(new El('main')), mount = new El('span');
  const posts = [], store = {...stored}, state = {sub, asked: 0, timer: null, signedIn};
  const made = {endpoint: 'https://web.push.apple.com/new', unsubscribe: async () => { state.sub = null; }};
  const pushManager = {getSubscription: async () => state.sub, subscribe: async () => (state.sub = made)};
  const window = {matchMedia: q => ({matches: q.includes('coarse') ? coarse : false})};
  const Notification = {permission, requestPermission: async () => { state.asked++; return (Notification.permission = answer); }};
  if (!iphoneSafari) { window.Notification = Notification; window.PushManager = {}; }
  const fetch = async (path, o = {}) => {
    if (o.method === 'POST') posts.push([path, o.body && JSON.parse(o.body).endpoint]);
    if (!state.signedIn) return {ok: false, json: async () => ({})};
    const body = path.endsWith('/mine') ? {unread: 0, items: []} : path.endsWith('/status') ? {configured, subscribed: false, public_key: 'AQ'}
      : path.endsWith('/test') ? {sent} : {};
    return {ok: true, json: async () => body};
  };
  vm.runInNewContext(source, {window, Notification, fetch, location: {assign() {}}, Uint8Array, Date,
    document: {cookie: '', hidden: false, getElementById: id => id === 'mainContent' ? main : mount, createElement: t => new El(t),
      createElementNS: (_, t) => new El(t), addEventListener() {}},
    navigator: {userAgent: iphoneSafari ? 'iPhone' : 'Android', platform: '', maxTouchPoints: 1,
      serviceWorker: {register: async () => ({}), ready: Promise.resolve({pushManager}), addEventListener() {}}},
    localStorage: {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }, removeItem: k => { delete store[k]; }},
    setInterval: f => { state.timer = f; }, setTimeout() {}, atob: t => Buffer.from(t, 'base64').toString('binary')});
  await settle();
  const ask = () => page.children.find(c => c.className === 'notify-ask');
  const button = text => all(page).find(n => n.tagName === 'button' && n.textContent === text);
  return {ask, button, posts, store, state, page};
}
const SUBSCRIBE = '/api/notifications/push/subscribe';

test('a new phone is asked, and one tap turns alerts on', async () => {
  const r = await run();
  assert.ok(r.ask()); assert.equal(r.state.asked, 0, 'the phone is never asked without a tap');
  await r.button('Turn on phone alerts').listeners.click(); await settle();
  assert.deepEqual(r.posts.map(p => p[0]), [SUBSCRIBE, '/api/notifications/push/test']);
});
test('a test alert that was not sent is not called done', async () => {
  const r = await run({sent: 0});
  await r.button('Turn on phone alerts').listeners.click(); await settle();
  assert.match(r.ask().children[0].textContent, /could not be sent/);
});
test('an allowed phone is registered again quietly', async () => {
  const r = await run({permission: 'granted'});
  assert.equal(r.ask(), undefined); assert.deepEqual(r.posts, [[SUBSCRIBE, 'https://web.push.apple.com/new']]);
});
test('a registration made with an old server key is replaced', async () => {
  const old = {endpoint: 'https://web.push.apple.com/old', options: {applicationServerKey: new Uint8Array([9]).buffer}, dropped: false};
  old.unsubscribe = async () => { old.dropped = true; };
  const r = await run({permission: 'granted', sub: old});
  assert.equal(old.dropped, true); assert.deepEqual(r.posts, [[SUBSCRIBE, 'https://web.push.apple.com/new']]);
});
test('Turn off is respected', async () => {
  const r = await run({permission: 'granted', stored: {'studioos-phone-alerts-off': '1'}});
  assert.equal(r.ask(), undefined); assert.deepEqual(r.posts, []);
});
test('Not now waits seven days', async () => {
  const r = await run(); r.button('Not now').listeners.click();
  assert.equal(r.ask(), undefined);
  assert.equal((await run({stored: r.store})).ask(), undefined);
  assert.ok((await run({stored: {'studioos-phone-alerts-later': String(Date.now() - 8 * 86400000)}})).ask());
});
test('no message on a computer, a blocked phone or a server without the key', async () => {
  for (const o of [{coarse: false}, {permission: 'denied'}, {configured: false}]) assert.equal((await run(o)).ask(), undefined);
});
test('iPhone Safari explains the Home Screen step', async () => {
  const r = await run({iphoneSafari: true});
  assert.match(r.ask().children[0].textContent, /Add to Home Screen/); assert.equal(r.button('Turn on phone alerts'), undefined);
});
test('nothing is asked before sign-in', async () => {
  const r = await run({signedIn: false}); assert.equal(r.ask(), undefined);
  r.state.signedIn = true; r.state.timer(); await settle(); assert.ok(r.ask());
});
