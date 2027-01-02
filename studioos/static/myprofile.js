/* "My profile" on the My account screen, and "Invite by email" on Team and roles. Fills the empty slots those screens leave. */
// A picture from a phone is large, so it is made small here before it is sent (also used by the profile setup screen in app.js).
async function smallPhoto(file) {
  let bitmap;
  try { bitmap = await createImageBitmap(file); } catch (_) { throw new Error('StudioOS cannot read that as a picture. Choose a JPG or PNG photo.'); }
  const scale = Math.min(1, 256 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement('canvas'); canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', 0.85).split(',')[1];
}
(function () {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; };
  function field(form, label, name, value, type) {
    const wrap = el('div', 'field'); const l = el('label', '', label); const input = el(type === 'area' ? 'textarea' : 'input', 'form-input');
    if (type && type !== 'area') input.type = type;
    input.id = 'mp-' + name; input.name = name; input.value = value || ''; l.htmlFor = input.id;
    wrap.append(l, input); form.appendChild(wrap); return input;
  }
  const noToday = input => { input.dataset.noToday = ''; return input; };   // nobody was born today
  function panel(title, sub) {
    const section = el('section', 'panel'); const head = el('div', 'panel-head'); const words = el('div');
    words.append(el('div', 'panel-title', title), el('div', 'panel-sub', sub)); head.appendChild(words);
    const body = el('div', 'panel-body'); section.append(head, body); return [section, body];
  }
  async function profile(slot) {
    let me; try { me = await api('/api/me/profile'); } catch (e) { return; }
    const [section, body] = panel('My profile', 'Your name, photo and details.');
    const note = el('p'); note.setAttribute('role', 'status');
    const photo = el('img', 'profile-photo'); photo.alt = 'Your photo'; photo.width = 96; photo.height = 96; photo.hidden = !me.photo; if (me.photo) photo.src = me.photo;
    const photoBox = el('div', 'field'); const photoLabel = el('label', '', me.photo ? 'Change your photo' : 'Add your photo');
    const pick = el('input', 'form-input'); pick.type = 'file'; pick.id = 'mp-photo'; pick.accept = 'image/jpeg,image/png'; photoLabel.htmlFor = pick.id; photoBox.append(photoLabel, pick);
    pick.addEventListener('change', async () => {
      if (!pick.files[0]) return;
      try {
        const saved = await api('/api/me/profile/photo', {method: 'PUT', body: JSON.stringify({photo_base64: await smallPhoto(pick.files[0])})});
        photos = null; showOwnPhoto(); photo.src = saved.photo; photo.hidden = false; note.textContent = 'Photo saved.';
      } catch (e) { note.textContent = e.message || 'That picture could not be read.'; }
    });
    const form = el('form', 'form-grid');
    const inputs = {display_name: field(form, 'Name', 'display_name', me.display_name), phone: field(form, 'Phone', 'phone', me.phone, 'tel'),
      date_of_birth: noToday(field(form, 'Date of birth', 'date_of_birth', me.date_of_birth, 'date')), address: field(form, 'Address', 'address', me.address, 'area'),
      about: field(form, 'About me', 'about', me.about, 'area')};
    const save = el('button', 'btn btn-primary', 'Save profile'); save.type = 'submit'; form.appendChild(save);
    form.addEventListener('submit', event => {
      event.preventDefault(); event.stopPropagation();
      const data = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value]));
      api('/api/me/profile', {method: 'PUT', body: JSON.stringify(data)}).then(saved => { state.user.display_name = saved.display_name; updateIdentity(); note.textContent = 'Saved.' + (saved.phone_shared ? ' Someone else in StudioOS has the same phone number, so check yours.' : ''); }).catch(e => { note.textContent = e.message; });
    });
    body.append(el('p', 'muted', 'Signed in as ' + me.username + (me.email ? ', ' + me.email : '')), photo, photoBox, form, note);
    slot.appendChild(section);
  }
  async function invites(slot) {
    if (!state.user || state.user.role !== 'admin') return;
    let waiting; try { waiting = await api('/api/invitations'); } catch (e) { return; }
    const [section, body] = panel('Invite by email', 'They get a link and make their own account.');
    const note = el('p'); note.setAttribute('role', 'status');
    // The link is kept as a fingerprint only, so it can be shown just once. It stays here with a Copy button until the next one is made.
    const shown = el('div', 'invite-link'); shown.hidden = true;
    const showLink = (who, d) => {
      const pass = ' Copy this link and send it to ' + who + ' yourself. It works once, for 7 days.';
      note.textContent = (d.replaced ? 'The link sent before has stopped working. ' : '') + (d.sent ? 'Invitation emailed to ' + who + '. You can also send the link yourself.'
        : d.outcome === 'failed' ? 'The email could not be sent. Check the mail settings.' + pass
          : 'No email was sent, because email is not set up in StudioOS.' + pass);
      const link = el('input', 'form-input'); link.readOnly = true; link.value = d.link; link.setAttribute('aria-label', 'Invitation link for ' + who);
      const copy = el('button', 'btn btn-primary', 'Copy link'); copy.type = 'button';
      copy.addEventListener('click', async () => {
        link.select();
        try { await navigator.clipboard.writeText(d.link); copy.textContent = 'Copied'; setTimeout(() => { copy.textContent = 'Copy link'; }, 2000); }
        catch (e) { note.textContent = 'The link is selected. Copy it from the box.'; }
      });
      shown.replaceChildren(link, copy); shown.hidden = false;
    };
    const ask = (who, address, as) => api('/api/invitations', {method: 'POST', body: JSON.stringify({name: who, email: address, role: as})});
    const form = el('form', 'form-grid');
    const name = field(form, 'Their name', 'invite_name', ''); const email = field(form, 'Their email', 'invite_email', '', 'email');
    const wrap = el('div', 'field'); const label = el('label', '', 'Role'); const role = el('select', 'form-input'); role.id = 'mp-role'; label.htmlFor = role.id;
    for (const r of ['viewer', 'site_engineer', 'architect', 'accounts', 'manager']) { const o = el('option', '', roleDisplayLabel(r)); o.value = r; role.appendChild(o); }
    wrap.append(label, role); form.appendChild(wrap);
    const send = el('button', 'btn btn-primary', 'Send invitation'); send.type = 'submit'; form.appendChild(send);
    name.required = true; email.required = true;
    form.addEventListener('submit', event => {
      event.preventDefault(); event.stopPropagation();
      const who = name.value;
      shown.hidden = true; shown.replaceChildren(); note.textContent = '';   // never the last person's link under this one
      ask(who, email.value, role.value)
        .then(async d => { showLink(who, d); form.reset(); list(await api('/api/invitations')); })
        .catch(e => { note.textContent = e.message; });
    });
    const rows = el('div', 'invite-waiting');
    // The form is folded on a phone, where the list of people below it is what most visits are for.
    const fold = el('details', 'invite-fold'); fold.open = !window.matchMedia('(max-width: 740px)').matches;
    fold.append(el('summary', 'btn btn-secondary', 'Invite someone'), form);
    body.append(fold, note, shown, rows);
    const list = items => {
    rows.replaceChildren();
    if (items.length) rows.appendChild(el('h3', 'w-sub', 'Waiting for them to join'));
    for (const item of items) {
      const row = el('div', 'invite-row'); row.appendChild(el('span', '', item.name + ' (' + item.email + '), ' + roleDisplayLabel(item.role) + (item.expired ? ' · Link expired' : ' · Link works until ' + dayText(item.expires_on))));
      const again = el('button', 'btn btn-secondary btn-sm', 'Send again'); again.type = 'button';
      again.addEventListener('click', () => { again.disabled = true; ask(item.name, item.email, item.role).then(async d => { showLink(item.name, d); list(await api('/api/invitations')); }).catch(e => { note.textContent = e.message; again.disabled = false; }); });
      row.appendChild(again);
      const cancel = el('button', 'btn btn-secondary btn-sm', 'Cancel'); cancel.type = 'button';
      cancel.addEventListener('click', () => api('/api/invitations/' + Number(item.id), {method: 'DELETE'}).then(() => row.remove()).catch(e => { note.textContent = e.message; }));
      row.appendChild(cancel); rows.appendChild(row);
    }
    };
    list(waiting);
    slot.appendChild(section);
  }
  // Photos beside assignee names: any element marked data-person, and the assignee box while a task is being made.
  let photos = null, loading = false;
  window.forgetPeoplePhotos = () => { photos = null; showOwnPhoto(); };
  // The circles that stand for you, in the corner and in the menu, show your photo once there is one.
  function showOwnPhoto() {
    for (const node of document.querySelectorAll('.foot-user .avatar, #userMenuBtn .avatar, .me-who .avatar')) { delete node.dataset.photo; node.dataset.person = state.user?.username || ''; }
    decorate();
  }
  window.showOwnPhoto = showOwnPhoto;
  function picture(src) { const img = el('img', 'person-photo'); img.src = src; img.alt = ''; img.width = 24; img.height = 24; return img; }
  function decorate() {
    const marked = document.querySelectorAll('[data-person]:not([data-photo])');
    const boxes = document.querySelectorAll('[name="assignee"]:not([data-photo])');
    if ((!marked.length && !boxes.length) || !state.user) return;
    if (!photos) {
      if (!loading) { loading = true; api('/api/people-photos').then(p => { photos = p; }).catch(() => { photos = {}; }).then(() => { loading = false; decorate(); }); }
      return;
    }
    const find = name => photos[String(name || '').trim().toLowerCase()];
    for (const node of marked) { node.dataset.photo = '1'; const src = find(node.dataset.person); if (!src) continue;
      if (node.classList.contains('tp-av') || node.classList.contains('avatar')) node.replaceChildren(picture(src)); else node.prepend(picture(src)); }   // a task card's circle: the photo takes the initials' place
    for (const box of boxes) {
      box.dataset.photo = '1'; let shown = null;
      const show = () => { if (shown) shown.remove(); const src = find(box.value); shown = src ? picture(src) : null; if (shown) box.after(shown); };
      box.addEventListener('change', show); show();
    }
  }
  new MutationObserver(decorate).observe(document.body, {childList: true, subtree: true});

  function fill() {
    for (const [id, make] of [['myProfileSlot', profile], ['inviteSlot', invites]]) {
      const slot = document.getElementById(id);
      if (slot && !slot.dataset.filled) { slot.dataset.filled = '1'; make(slot); }
    }
  }
  new MutationObserver(fill).observe(document.getElementById('mainContent'), {childList: true, subtree: true});
  fill();
})();
