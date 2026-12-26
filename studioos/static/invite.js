/* The invitation page. The secret part of the link is after the # sign, so it is never sent in the page request. */
(function () {
  const token = decodeURIComponent((location.hash || '').replace(/^#/, ''));
  const byId = id => document.getElementById(id);
  async function answer(r) {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check what you typed and try again.');
    return data;
  }
  fetch('/api/auth/invite/info', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({token})}).then(answer).then(info => {
    byId('inviteIntro').textContent = 'Hello ' + info.name + '. Make your account for ' + info.email + '.';
    byId('inviteForm').hidden = false;
    byId('inviteUsername').focus();
  }).catch(e => { byId('inviteIntro').textContent = e.message; byId('inviteSignIn').hidden = false; });
  byId('inviteForm').addEventListener('submit', event => {
    event.preventDefault();
    const error = byId('inviteError'), button = event.submitter || event.target.querySelector('[type="submit"]');
    error.textContent = '';
    if (byId('invitePassword').value !== byId('inviteRepeat').value) {
      error.textContent = 'The two passwords are not the same. Type them again.';
      byId('inviteRepeat').focus();
      return;
    }
    button.disabled = true;
    fetch('/api/auth/invite/accept', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token, username: byId('inviteUsername').value.trim(), password: byId('invitePassword').value})}).then(answer)
      .then(() => location.replace('/'))
      .catch(e => { error.textContent = e.message; button.disabled = false; });
  });
})();
