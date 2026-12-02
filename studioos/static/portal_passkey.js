/* Client portal: sign in with a passkey. Loaded after portal.js and passkey_codec.js. Plain text only (textContent), no inline code. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  function say(text) { var n = $('login-msg'); n.textContent = text || ''; n.hidden = !text; }
  function post(path, body) {
    return fetch(path, {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})}).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) { var e = new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong. Try again.'); e.status = r.status; throw e; }
        return data;
      });
    });
  }
  if (!window.PublicKeyCredential || !navigator.credentials) return;
  fetch('/portal-api/passkey/status', {credentials: 'same-origin'}).then(function (r) { return r.ok ? r.json() : {}; }).then(function (st) {
    if (!st.available) return;
    $('passkey-btn').hidden = false;
    if (st.passkey_only) {
      window.portalPasskeyOnly = true;
      $('ask-form').hidden = true; $('code-form').hidden = true;
      var intro = document.querySelector('#login .muted');
      if (intro) intro.textContent = 'Sign in with the passkey on this phone or computer. If you do not have one yet, ask your studio for a sign-in link.';
    }
  }).catch(function () {});
  $('passkey-btn').addEventListener('click', function () {
    var btn = $('passkey-btn'); if (btn.disabled) return;
    btn.disabled = true; say('');
    post('/portal-api/passkey/login/options').then(function (options) {
      return navigator.credentials.get({publicKey: passkeyGetOptions(options)});
    }).then(function (credential) {
      return post('/portal-api/passkey/login/verify', {credential: passkeyAssertionJson(credential)});
    }).then(function () { location.reload(); })
      .catch(function (e) { say(passkeyMessage(e)); })
      .then(function () { btn.disabled = false; });
  });
})();
