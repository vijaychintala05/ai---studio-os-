/* The invitation page. The secret part of the link is after the # sign, so it is never sent in the page request. */
(function () {
  const token = decodeURIComponent((location.hash || '').replace(/^#/, ''));
  const byId = id => document.getElementById(id);
  const send = body => ({method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  async function answer(r) {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check what you typed and try again.');
    return data;
  }
  fetch('/api/auth/invite/info', send({token})).then(answer).then(info => {
    byId('inviteIntro').textContent = 'Hello ' + info.name + '. Make your account for ' + info.email + '.';
    byId('inviteForm').hidden = false;
  }).catch(e => { byId('inviteIntro').textContent = e.message; });
  byId('inviteForm').addEventListener('submit', event => {
    event.preventDefault();
    byId('inviteError').textContent = '';
    fetch('/api/auth/invite/accept', send({token, username: byId('inviteUsername').value.trim(), password: byId('invitePassword').value})).then(answer)
      .then(() => location.replace('/'))
      .catch(e => { byId('inviteError').textContent = e.message; });
  });
})();
