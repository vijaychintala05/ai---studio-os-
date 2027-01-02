/* Client portal screens. Plain text only: every value from the server is shown with textContent, never as HTML. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var state = { ident: '', lastMsg: 0, timer: null, sending: false };

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }
  function csrf() {
    var m = document.cookie.match(/(?:^|; )studioos_portal_csrf=([^;]*)/);
    return m ? decodeURIComponent(m[1]) : '';
  }
  function api(path, method, body) {
    var opts = { method: method || 'GET', credentials: 'same-origin', headers: {} };
    if (opts.method !== 'GET') {
      opts.headers['X-CSRF-Token'] = csrf();
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body || {});
    }
    return fetch('/portal-api' + path, opts).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) {
          var detail = data && data.detail;
          if (Array.isArray(detail)) detail = 'Check what you typed and try again.';
          var e = new Error(detail || 'That did not work. Try again.');
          e.status = r.status;
          throw e;
        }
        return data;
      });
    });
  }
  function show(id, on) { $(id).hidden = !on; }
  function say(id, text, ok) {
    var n = $(id);
    n.textContent = text || '';
    n.className = 'msg' + (ok ? ' ok' : '');
    n.hidden = !text;
  }
  // A problem with one field is said under that field, and the field is marked for screen readers.
  var errSeq = 0;
  function fieldError(input, text) {
    var id = input.getAttribute('data-err') || ('fe-' + (++errSeq));
    var n = document.getElementById(id);
    if (!text) { if (n) n.remove(); input.removeAttribute('aria-invalid'); input.removeAttribute('aria-describedby'); input.removeAttribute('data-err'); return; }
    if (!n) { n = document.createElement('p'); n.id = id; n.className = 'field-error'; n.setAttribute('role', 'alert'); input.insertAdjacentElement('afterend', n); }
    n.textContent = text;
    input.setAttribute('data-err', id); input.setAttribute('aria-invalid', 'true'); input.setAttribute('aria-describedby', id);
    input.focus();
  }
  document.addEventListener('input', function (ev) { if (ev.target.getAttribute && ev.target.getAttribute('data-err')) fieldError(ev.target, ''); });
  function fail(e, id) {
    if (e && e.status === 401 && $('main') && !$('main').hidden) { toLogin('Your session ended. Sign in again.'); return; }
    say(id, e && e.message ? e.message : 'Something went wrong.');
  }
  // "13 Dec 2026, 8:14 pm" for a time and "20 Dec 2026" for a day; blank, never "Invalid Date", when there is none.
  function when(iso) {
    var d = new Date(iso);
    return iso && !isNaN(d.getTime()) ? d.toLocaleString('en-IN', {day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: (typeof state !== 'undefined' && state.zone) || undefined}).replace('Sept','Sep') : '';
  }
  function day(iso) {
    var d = new Date(String(iso || '').slice(0, 10) + 'T00:00:00');
    return isNaN(d.getTime()) ? String(iso || '') : d.toLocaleDateString('en-IN', {day: 'numeric', month: 'short', year: 'numeric'}).replace('Sept','Sep');
  }
  function size(n) {
    if (!n && n !== 0) return '';
    if (n < 1024) return n + ' B';
    if (n < 1048576) return Math.round(n / 1024) + ' KB';
    return (n / 1048576).toFixed(1) + ' MB';
  }

  /* ---------- sign in ---------- */
  function toLogin(note) {
    stopPolling();
    show('loading', false); show('main', false); show('login', true);
    show('ask-form', !window.portalPasskeyOnly && !state.noCodes); show('code-form', false);   // portalPasskeyOnly: set by portal_passkey.js when codes are off
    say('login-msg', note || '');
  }
  // The page says whose it is, and asks only for the kind of address a code can go to.
  var KINDS = {
    both: {label: 'Phone number or email', way: 'phone number or email address', other: 'phone or email', ask: 'Enter your phone number or email address.'},
    email: {label: 'Email address', way: 'email address', other: 'email address', ask: 'Enter your email address.'},
    phone: {label: 'Phone number', way: 'phone number', other: 'phone number', ask: 'Enter your phone number.'}};
  function kind() { return KINDS[state.by || 'both']; }
  api('/login/ways').then(function (w) {
    if (w.studio) { $('login-studio').textContent = w.studio; show('login-studio', true); }
    if (!w.email && !w.phone) {                 // nothing can be sent from here: say so instead of promising a code that never comes
      if (window.portalPasskeyOnly) return;
      state.noCodes = true;
      show('ask-form', false);
      $('login-how').textContent = 'This page can\u2019t send sign-in codes yet. Ask your studio for a sign-in link. They can make one for you in a moment.';
      return;
    }
    if (w.email === w.phone) return;
    state.by = w.email ? 'email' : 'phone';
    $('ident-label').textContent = kind().label;
    $('login-how').textContent = 'Sign in with the ' + kind().way + ' your studio has on file for you. We will send you a 6-digit code.';
    $('back-btn').textContent = 'Use a different ' + kind().other;
    if (state.by === 'phone') $('ident').setAttribute('inputmode', 'tel');
  }).catch(function () {});
  function askCode(btn) {
    btn.disabled = true;
    return api('/login/request', 'POST', { identifier: state.ident }).then(function (r) {
      say('login-msg', ''); fieldError($('ident'), '');
      $('sent-note').textContent = r.message || 'If that matches, a code has been sent.';
      show('ask-form', false); show('code-form', true); $('code').value = ''; $('code').focus();
      waitForNext();
    }).catch(function (e) {
      if (e.status === 400 && !$('ask-form').hidden) { say('login-msg', ''); fieldError($('ident'), e.message); } else say('login-msg', e.message);
      return e;
    });
  }
  // A new code stops the last one, so the button waits a little: the first message may still be on its way.
  function waitForNext() {
    var btn = $('again-btn'), left = 30;
    clearInterval(state.again);
    function tick() {
      btn.disabled = left > 0;
      btn.textContent = left > 0 ? 'Send a new code in ' + left + ' seconds' : 'Send a new code';
      if (left-- <= 0) clearInterval(state.again);
    }
    tick(); state.again = setInterval(tick, 1000);
  }
  $('ask-form').addEventListener('submit', function (ev) {
    ev.preventDefault();
    var ident = $('ident').value.trim();
    if (!ident) { fieldError($('ident'), kind().ask); return; }
    if (ident.indexOf('@') >= 0 ? !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(ident) : state.by === 'email' || ident.replace(/\D/g, '').length < 10) {
      fieldError($('ident'), ident.indexOf('@') < 0 && state.by === 'email' ? 'Codes go by email here. Type your email address.' : ident.indexOf('@') >= 0 ? 'Check the email address. It should look like name@example.com.' : 'Check the phone number. It needs 10 digits.');
      return;
    }
    state.ident = ident;
    var btn = ev.target.querySelector('button');
    askCode(btn).then(function () { btn.disabled = false; });
  });
  $('again-btn').addEventListener('click', function () {
    askCode($('again-btn')).then(function (e) {
      if (e) $('again-btn').disabled = false;
      else $('sent-note').textContent = 'A new code is on its way if that matches a person on this project. The last code no longer works.';
    });
  });
  $('code-form').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (!$('code').value.trim()) { fieldError($('code'), 'Enter the 6-digit code we sent you.'); return; }
    var btn = ev.target.querySelector('button[type=submit]'); btn.disabled = true;
    api('/login/verify', 'POST', { identifier: state.ident, code: $('code').value }).then(function () {
      say('login-msg', ''); start();
    }).catch(function (e) { say('login-msg', e.message); }).then(function () { btn.disabled = false; });
  });
  $('back-btn').addEventListener('click', function () { say('login-msg', ''); show('code-form', false); show('ask-form', true); $('ident').focus(); });
  $('logout-btn').addEventListener('click', function () {
    api('/logout', 'POST').catch(function () {}).then(function () { toLogin(''); });
  });

  /* ---------- main ---------- */
  function start() {
    api('/me').then(function (me) {
      state.zone = me.time_zone || '';   // the studio's time zone, for every time shown
      $('who').textContent = 'Signed in as ' + me.name;
      $('project-name').textContent = me.project;
      document.title = me.project + ' · Client portal';
      show('loading', false); show('login', false); show('main', true);
      loadFiles(); loadMoney(); loadSchedule(); loadChat(true); startPolling();
    }).catch(function (e) {
      if (e.status === 401) toLogin(''); else { show('loading', false); toLogin(e.message); }
    });
  }
  function selectTab(name) {
    ['files', 'agreed', 'schedule', 'chat', 'money'].forEach(function (n) {
      $('tab-' + n).setAttribute('aria-selected', String(n === name));
      show('panel-' + n, n === name);
    });
    if (name === 'chat') { var t = $('thread'); t.scrollTop = t.scrollHeight; window.scrollTo(0, document.body.scrollHeight); }
    if (name === 'agreed') loadAgreed();
  }
  $('tab-files').addEventListener('click', function () { selectTab('files'); });
  $('tab-agreed').addEventListener('click', function () { selectTab('agreed'); });
  $('tab-chat').addEventListener('click', function () { selectTab('chat'); });
  $('tab-money').addEventListener('click', function () { selectTab('money'); loadMoney(); });

  $('tab-schedule').addEventListener('click', function () { selectTab('schedule'); loadSchedule(); });

  /* ---------- the schedule: only what the studio marked for the client, and only when it is switched on ---------- */
  function dates(x) {
    if (x.start && x.due && x.start !== x.due) return day(x.start) + ' to ' + day(x.due);
    return x.due || x.start ? day(x.due || x.start) : 'Date to be decided';
  }
  function stateTag(s) {
    return s === 'done' ? el('span', 'tag ok', 'Done') : el('span', s === 'under_way' ? 'tag warn' : 'tag', s === 'under_way' ? 'Under way' : 'Planned');
  }
  function loadSchedule() {
    api('/schedule').then(function (r) {
      show('tab-schedule', r.shown);
      if (!r.shown) { if ($('tab-schedule').getAttribute('aria-selected') === 'true') selectTab('files'); return; }
      show('schedule-empty', r.stages.length === 0);
      var list = $('schedule'); list.textContent = '';
      r.stages.forEach(function (s) {
        var li = el('li', 'item'), row = el('div', 'row');
        li.appendChild(el('h2', '', s.name));
        row.appendChild(stateTag(s.state));
        if (s.start || s.due) row.appendChild(el('span', 'muted', dates(s)));
        li.appendChild(row);
        s.items.forEach(function (t) {
          var line = el('div', 'row');
          line.appendChild(stateTag(t.state));
          line.appendChild(el('strong', '', t.title));
          line.appendChild(el('span', 'muted', dates(t)));
          li.appendChild(line);
        });
        list.appendChild(li);
      });
    }).catch(function (e) { fail(e, 'main-msg'); });
  }

  /* ---------- invoices and receipts: read only, and only when the studio shows them ---------- */
  function moneyItem(title, detail, tag, href, label) {
    var li = el('li', 'item');
    li.appendChild(el('h2', '', title));
    var row = el('div', 'row');
    if (tag) row.appendChild(tag);
    row.appendChild(el('span', 'muted', detail));
    li.appendChild(row);
    var a = el('a', 'btn', label); a.href = href; a.target = '_blank'; a.rel = 'noopener';
    li.appendChild(a);
    return li;
  }
  function loadMoney() {
    api('/money').then(function (r) {
      show('tab-money', r.shown);
      if (!r.shown) return;
      $('money-due').textContent = r.due_paise > 0 ? 'Still to pay: ' + r.due : 'Nothing is due.';
      show('money-empty', r.invoices.length === 0);
      var inv = $('invoices'); inv.textContent = '';
      r.invoices.forEach(function (i) {
        var tag = i.due_paise > 0 ? el('span', 'tag warn', i.due_now + ' due by ' + day(i.due_date))
          : i.held_paise > 0 ? el('span', 'tag ok', 'Nothing due today') : el('span', 'tag ok', 'Paid');
        inv.appendChild(moneyItem('Invoice ' + i.number, day(i.date) + ' · ' + i.total, tag,
          '/portal-api/money/invoices/' + i.id + '/pdf', 'Open invoice ' + i.number));
      });
      var rec = $('receipts'); rec.textContent = '';
      r.receipts.forEach(function (p) {
        rec.appendChild(moneyItem('Payment received ' + p.amount, day(p.date) + ' · against invoice ' + p.invoice_number, null,
          '/portal-api/money/receipts/' + p.id + '/pdf', 'Open receipt ' + p.reference));
      });
    }).catch(function (e) { fail(e, 'main-msg'); });
  }

  /* ---------- files and approvals ---------- */
  function statusTag(a) {
    if (a.state === 'approved') return el('span', 'tag ok', 'You approved this');
    if (a.state === 'changes_requested') return el('span', 'tag warn', 'You asked for changes');
    return el('span', 'tag warn', 'Waiting for your answer');
  }
  function approvalBlock(item) {
    var a = item.approval;
    var box = el('div', 'approval');
    box.appendChild(statusTag(a));
    if (a.earlier_version) box.appendChild(el('p', 'note', 'This was updated after your last answer, so we need your answer again.'));
    if (a.by && a.at) box.appendChild(el('p', 'note', a.by + ' · ' + when(a.at) + (a.comment ? ' — “' + a.comment + '”' : '')));
    var msg = el('p', 'msg', ''); msg.hidden = true; msg.setAttribute('role', 'alert');
    var buttons = el('div', 'buttons');
    var approve = el('button', 'btn primary', a.state === 'approved' ? 'Approved' : 'Approve'); approve.type = 'button';
    if (a.state === 'approved') { approve.disabled = true; approve.setAttribute('aria-disabled', 'true'); }   // already answered: nothing to press
    var change = el('button', 'btn', 'Ask for changes'); change.type = 'button';
    var form = el('div', 'change-form'); form.hidden = true;
    var ta = el('textarea', ''); ta.rows = 3; ta.maxLength = 2000; ta.id = 'change-' + item.id;
    var label = el('label', '', 'What would you like changed?'); label.htmlFor = ta.id;
    var send = el('button', 'btn primary', 'Send to my design team'); send.type = 'button';
    form.appendChild(label); form.appendChild(ta); form.appendChild(send);
    function submit(decision, comment, buttonsToLock) {
      buttonsToLock.forEach(function (b) { b.disabled = true; });
      api('/deliverables/' + item.id + '/decision', 'POST', { decision: decision, comment: comment }).then(function () {
        loadFiles();
      }).catch(function (e) {
        msg.textContent = e.status === 401 ? 'Your session ended. Sign in again.' : e.message; msg.hidden = false;
        if (e.status === 401) toLogin('Your session ended. Sign in again.');
      }).then(function () { buttonsToLock.forEach(function (b) { b.disabled = b === approve && a.state === 'approved'; }); });
    }
    approve.addEventListener('click', function () { if (a.state !== 'approved') submit('approved', '', [approve, change]); });
    change.addEventListener('click', function () { form.hidden = !form.hidden; if (!form.hidden) ta.focus(); });
    send.addEventListener('click', function () {
      if (ta.value.trim().length < 3) { fieldError(ta, 'Say what should change.'); return; }
      submit('changes_requested', ta.value, [send, approve, change]);
    });
    buttons.appendChild(approve); buttons.appendChild(change);
    box.appendChild(buttons); box.appendChild(form); box.appendChild(msg);
    return box;
  }
  function loadFiles() {
    api('/deliverables').then(function (r) {
      var ul = $('files'); ul.textContent = '';
      show('files-empty', r.items.length === 0);
      r.items.forEach(function (it) {
        var li = el('li', 'item'); li.id = 'file-' + it.id;
        li.appendChild(el('h2', '', it.title));
        var row = el('div', 'row');
        if (it.kind) row.appendChild(el('span', 'tag', it.kind));
        if (it.added) row.appendChild(el('span', 'muted', 'Added ' + when(it.added)));
        li.appendChild(row);
        if (it.note) li.appendChild(el('p', '', it.note));
        if (it.picture) {
          var look = el('a', 'picture'), img = el('img', '');
          look.href = '/portal-api/deliverables/' + it.id + '/picture'; look.target = '_blank'; look.rel = 'noopener';
          look.setAttribute('aria-label', 'Open ' + it.title + ' larger');
          img.src = look.href; img.alt = it.title; img.loading = 'lazy';
          img.addEventListener('error', function () { look.remove(); });
          look.appendChild(img); li.appendChild(look);
        }
        var dl = el('a', 'btn', 'Download ' + it.file_name + (it.size_bytes ? ' (' + size(it.size_bytes) + ')' : ''));
        dl.href = '/portal-api/deliverables/' + it.id + '/file';
        li.appendChild(dl);
        if (it.approval) li.appendChild(approvalBlock(it));
        li.appendChild(askButton(it.title));
        ul.appendChild(li);
      });
      say('main-msg', '');
    }).catch(function (e) { fail(e, 'main-msg'); });
  }

  /* ---------- ask about something: opens the chat with a starting line; the client can ask anything ---------- */
  function askAbout(topic) {
    selectTab('chat');
    var ta = $('chat-body');
    if (!ta.value.trim()) ta.value = 'About “' + topic + '”: ';
    ta.focus();
    ta.setSelectionRange(ta.value.length, ta.value.length);
  }
  function askButton(topic, label) {
    var b = el('button', 'btn quiet', label || 'Ask a question about this'); b.type = 'button';
    b.addEventListener('click', function () { askAbout(topic); });
    return b;
  }

  /* ---------- what we agreed: records of conversations, with proof ---------- */
  function actionRow(a) {
    var li = el('li', 'todo');
    var head = el('div', 'row');
    head.appendChild(el('span', a.state === 'Done' ? 'tag ok' : 'tag warn', a.state === 'Done' ? 'Done' : 'To do'));
    head.appendChild(el('strong', '', a.text));
    li.appendChild(head);
    var meta = [];
    if (a.by_client) meta.push('You do this');
    else if (a.owner) meta.push(a.owner + ' from your studio does this');
    if (a.due_date) meta.push('Due ' + day(a.due_date));
    if (meta.length) li.appendChild(el('p', 'muted', meta.join(' · ')));
    if (a.note) li.appendChild(el('p', '', a.note));
    if (a.file) {
      var f = el('a', 'btn', 'Download ' + a.file.name);
      f.href = '/portal-api/conversations/actions/' + a.id + '/file';
      li.appendChild(f);
    }
    li.appendChild(askButton(a.text));
    if (a.deliverable) {
      var b = el('button', 'btn', 'See “' + a.deliverable.title + '” in Files'); b.type = 'button';
      b.addEventListener('click', function () {
        selectTab('files');
        var target = $('file-' + a.deliverable.id);
        if (target) { target.scrollIntoView(); }
      });
      li.appendChild(b);
    }
    return li;
  }
  function loadAgreed() {
    api('/conversations').then(function (r) {
      var ul = $('agreed'); ul.textContent = '';
      show('agreed-empty', r.records.length === 0);
      r.records.forEach(function (rec) {
        var li = el('li', 'item');
        li.appendChild(el('h2', '', rec.title));
        if (rec.created) li.appendChild(el('p', 'muted', when(rec.created) + (rec.updated ? ' · Updated ' + when(rec.updated) : '')));
        li.appendChild(el('p', '', rec.summary));
        if (rec.actions.length) {
          var open = rec.actions.filter(function (a) { return a.state !== 'Done'; }).length;
          li.appendChild(el('p', 'muted', rec.actions.length + ' item' + (rec.actions.length === 1 ? '' : 's') + ' · ' + open + ' still to do'));
          var todo = el('ul', 'list');
          rec.actions.forEach(function (a) { todo.appendChild(actionRow(a)); });
          li.appendChild(todo);
        }
        var good = rec.messages.length > 0 && rec.messages.every(function (m) { return m.verified; });
        var det = el('details', 'proof');
        det.appendChild(el('summary', '', 'Proof: ' + rec.messages.length + ' message' + (rec.messages.length === 1 ? '' : 's') + ' from our conversation'
          + (good ? ' (verified)' : ' (could not be verified)')));
        rec.messages.forEach(function (m) {
          var q = el('div', 'quote');
          q.appendChild(el('span', 'meta', (m.from === 'client' ? 'You' : m.author) + ' · ' + when(m.at) + ' · ' + (m.verified ? 'verified' : 'NOT verified')));
          q.appendChild(document.createTextNode(m.body));
          det.appendChild(q);
        });
        li.appendChild(det);
        li.appendChild(askButton(rec.title));
        ul.appendChild(li);
      });
    }).catch(function (e) { fail(e, 'main-msg'); });
  }

  /* ---------- messages ---------- */
  function addBubble(m) {
    if (m.id != null && $('thread').querySelector('[data-msg-id="' + String(m.id) + '"]')) return;
    var li = el('li', 'bubble ' + (m.from === 'client' ? 'client' : 'staff'));
    if (m.id != null) li.setAttribute('data-msg-id', String(m.id));
    li.appendChild(el('span', 'meta', (m.from === 'client' ? 'You' : m.author) + ' · ' + when(m.at)));
    li.appendChild(document.createTextNode(m.body));
    $('thread').appendChild(li);
    state.lastMsg = Math.max(state.lastMsg, m.id);
  }
  function loadChat(initial) {
    api('/chat?after=' + (initial ? 0 : state.lastMsg)).then(function (r) {
      var t = $('thread');
      if (initial) { t.textContent = ''; state.lastMsg = 0; }
      var nearEnd = t.scrollHeight - t.scrollTop - t.clientHeight < 80;
      r.messages.forEach(addBubble);
      show('chat-empty', t.children.length === 0);
      if (initial || nearEnd) window.requestAnimationFrame(function () { t.scrollTop = t.scrollHeight; });
    }).catch(function (e) { if (e.status === 401) toLogin('Your session ended. Sign in again.'); });
  }
  $('chat-form').addEventListener('submit', function (ev) {
    ev.preventDefault();
    var ta = $('chat-body'), body = ta.value.trim();
    if (!body) { fieldError(ta, 'Write a message first.'); return; }
    if (state.sending) return;
    state.sending = true;
    var btn = ev.target.querySelector('button'); btn.disabled = true;
    api('/chat', 'POST', { body: body }).then(function () { ta.value = ''; say('main-msg', ''); loadChat(false); })
      .catch(function (e) { fail(e, 'main-msg'); })
      .then(function () { state.sending = false; btn.disabled = false; });
  });
  function startPolling() {
    stopPolling();
    state.timer = window.setInterval(function () { if (!document.hidden) { loadChat(false); } }, 20000);
  }
  function stopPolling() { if (state.timer) { window.clearInterval(state.timer); state.timer = null; } }

  start();
})();
