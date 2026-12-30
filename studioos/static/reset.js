/* The "set a new password" page. The secret part of the link is after the # sign, so it is never sent in the page request. */
(function () {
  const token = decodeURIComponent((location.hash || '').replace(/^#/, ''));
  const byId = id => document.getElementById(id);
  async function answer(r) {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check what you typed and try again.');
    return data;
  }
  fetch('/api/auth/reset/info', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({token})}).then(answer).then(info => {
    byId('resetIntro').textContent = 'Hello ' + info.name + '. Choose a new password.';
    byId('resetPageEmail').value = info.email;
    byId('resetPasswordForm').hidden = false;
    byId('resetPassword').focus();
  }).catch(e => { byId('resetIntro').textContent = e.message; byId('resetSignIn').hidden = false; });
  byId('resetPasswordForm').addEventListener('submit', event => {
    event.preventDefault();
    const error = byId('resetPageError'), button = event.submitter || event.target.querySelector('[type="submit"]');
    error.textContent = '';
    if (byId('resetPassword').value !== byId('resetRepeat').value) {
      error.textContent = 'The two passwords are not the same. Type them again.';
      byId('resetRepeat').focus();
      return;
    }
    button.disabled = true;
    fetch('/api/auth/reset/accept', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token, password: byId('resetPassword').value})}).then(answer).then(() => {
      byId('resetPasswordForm').hidden = true;
      byId('resetIntro').textContent = 'Your new password is saved. Sign in with it now.';
      byId('resetSignIn').hidden = false;
    }).catch(e => { error.textContent = e.message; button.disabled = false; });
  });
})();
