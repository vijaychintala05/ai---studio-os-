/* StudioOS service worker: keeps the app shell (the page, scripts and styles) so StudioOS opens with no signal. It never keeps API
   answers (they are private to the signed-in person) and it never sends anything on its own; unsent drafts wait in the page outbox
   (outbox.js). The server supplies a versioned cache name and its complete asset list. */
const CACHE = 'studioos-shell-version';
const ASSETS = ['/'];

self.addEventListener('install', event => {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS)));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith('studioos-shell-') && k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener('message', event => {
  if (event.data && event.data.type === 'SW_KILL') {
    event.waitUntil(
      caches.keys().then(keys => Promise.all(keys.map(k => caches.delete(k))))
        .then(() => self.registration.unregister())
    );
  }
});

/* Phone alerts. The push carries no text: ask StudioOS (signed in through the app's own cookie) what the newest unread notice is,
   and show only its title. If that cannot be done, still show a plain alert: the phone requires one for every push. */
self.addEventListener('push', event => {
  event.waitUntil((async () => {
    let title = 'StudioOS', link = '/', tag = 'studioos-notice';
    try {
      const res = await fetch('/api/notifications/mine', {credentials: 'same-origin', headers: {Accept: 'application/json'}});
      if (res.ok) {
        const data = await res.json();
        const fresh = (data.items || []).filter(i => !i.read);
        if (fresh.length) { title = fresh[0].title; link = fresh[0].link || '/'; tag = 'studioos-notice-' + fresh[0].id; }
        else title = 'StudioOS: you have an update';
      } else title = 'StudioOS: you have an update. Open the app to read it.';
    } catch (e) { title = 'StudioOS: you have an update. Open the app to read it.'; }
    await self.registration.showNotification(title, {body: 'Tap to open StudioOS.', tag, icon: '/static/icon-192.png', badge: '/static/icon-192.png', data: {link}});
  })());
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const link = (event.notification.data && event.notification.data.link) || '/';
  const target = link.startsWith('/') && !link.startsWith('//') ? link : '/';
  event.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(list => {
    for (const c of list) { if ('focus' in c) { c.focus(); if ('navigate' in c && target !== '/') c.navigate(target).catch(() => {}); return; } }
    return self.clients.openWindow(target);
  }));
});

self.addEventListener('fetch', event => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname === '/mcp' || url.pathname === '/sw.js') return;     // never keep private answers
  if (req.mode === 'navigate' && url.pathname === '/') {
    event.respondWith(
      fetch(req).then(res => {
        if (res && res.ok) caches.open(CACHE).then(c => c.put('/', res.clone())).catch(() => {});
        return res;
      }).catch(() => caches.open(CACHE).then(c => c.match('/')).then(hit => hit || new Response('Offline — reconnect and reload StudioOS.', {status: 503, headers: {'Content-Type': 'text/plain'}})))
    );
    return;
  }
  if (ASSETS.includes(url.pathname + url.search)) {
    // This cache belongs to one version and each address carries the fingerprint of its contents, so a kept file is never out of
    // date: a new version has new addresses and its own cache. Asking the server again for every file on every opening is not needed.
    event.respondWith(
      caches.open(CACHE).then(cache => cache.match(req).then(hit => hit || fetch(req).then(res => {
        if (res && res.ok) cache.put(req, res.clone());
        return res;
      })))
    );
  }
});
