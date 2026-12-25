/* "My profile" on the My account screen, and "Invite by email" on Team and roles. Fills the empty slots those screens leave. */
(function () {
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; };
  function field(form, label, name, value, type) {
    const wrap = el('div', 'field'); const l = el('label', '', label); const input = el(type === 'area' ? 'textarea' : 'input', 'form-input');
    if (type && type !== 'area') input.type = type;
    input.id = 'mp-' + name; input.name = name; input.value = value || ''; l.htmlFor = input.id;
    wrap.append(l, input); form.appendChild(wrap); return input;
  }
  function panel(title, sub) {
    const section = el('section', 'panel'); const head = el('div', 'panel-head'); const words = el('div');
    words.append(el('div', 'panel-title', title), el('div', 'panel-sub', sub)); head.appendChild(words);
    const body = el('div', 'panel-body'); section.append(head, body); return [section, body];
  }
  // A picture from a phone is large, so it is made small here before it is sent.
  async function small(file) {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, 256 / Math.max(bitmap.width, bitmap.height));
    const canvas = el('canvas'); canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', 0.85).split(',')[1];
  }
  async function profile(slot) {
    let me; try { me = await api('/api/me/profile'); } catch (e) { return; }
    const [section, body] = panel('My profile', 'Your name, photo and details.');
    const note = el('p'); note.setAttribute('role', 'status');
    const photo = el('img', 'profile-photo'); photo.alt = 'Your photo'; photo.width = 96; photo.height = 96; photo.hidden = !me.photo; if (me.photo) photo.src = me.photo;
    const pick = el('input'); pick.type = 'file'; pick.accept = 'image/jpeg,image/png'; pick.setAttribute('aria-label', 'Choose a photo');
    pick.addEventListener('change', async () => {
      if (!pick.files[0]) return;
      try {
        const saved = await api('/api/me/profile/photo', {method: 'PUT', body: JSON.stringify({photo_base64: await small(pick.files[0])})});
        photos = null; photo.src = saved.photo; photo.hidden = false; note.textContent = 'Photo saved.';
      } catch (e) { note.textContent = e.message || 'That picture could not be read.'; }
    });
    const form = el('form', 'form-grid');
    const inputs = {display_name: field(form, 'Name', 'display_name', me.display_name), phone: field(form, 'Phone', 'phone', me.phone, 'tel'),
      date_of_birth: field(form, 'Date of birth', 'date_of_birth', me.date_of_birth, 'date'), address: field(form, 'Address', 'address', me.address, 'area'),
      about: field(form, 'About me', 'about', me.about, 'area')};
    const save = el('button', 'btn btn-primary', 'Save profile'); save.type = 'submit'; form.appendChild(save);
    form.addEventListener('submit', event => {
      event.preventDefault(); event.stopPropagation();
      const data = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value]));
      api('/api/me/profile', {method: 'PUT', body: JSON.stringify(data)}).then(saved => { state.user.display_name = saved.display_name; updateIdentity(); note.textContent = 'Saved.'; }).catch(e => { note.textContent = e.message; });
    });
    body.append(el('p', 'muted', 'Signed in as ' + me.username + (me.email ? ', ' + me.email : '')), photo, pick, form, note);
    slot.appendChild(section);
  }
  async function invites(slot) {
    if (!state.user || state.user.role !== 'admin') return;
    let waiting; try { waiting = await api('/api/invitations'); } catch (e) { return; }
    const [section, body] = panel('Invite by email', 'They get a link and make their own account.');
    const note = el('p'); note.setAttribute('role', 'status');
    const form = el('form', 'form-grid');
    const name = field(form, 'Their name', 'invite_name', ''); const email = field(form, 'Their email', 'invite_email', '', 'email');
    const wrap = el('div', 'field'); const label = el('label', '', 'Role'); const role = el('select', 'form-input'); role.id = 'mp-role'; label.htmlFor = role.id;
    for (const r of ['viewer', 'site_engineer', 'architect', 'accounts', 'manager']) { const o = el('option', '', r.replace('_', ' ')); o.value = r; role.appendChild(o); }
    wrap.append(label, role); form.appendChild(wrap);
    const send = el('button', 'btn btn-primary', 'Send invitation'); send.type = 'submit'; form.appendChild(send);
    name.required = true; email.required = true;
    form.addEventListener('submit', event => {
      event.preventDefault(); event.stopPropagation();
      api('/api/invitations', {method: 'POST', body: JSON.stringify({name: name.value, email: email.value, role: role.value})})
        .then(d => { note.textContent = d.sent ? 'Invitation emailed.' : 'Email is not set up, so send them this link yourself: ' + d.link; form.reset(); })
        .catch(e => { note.textContent = e.message; });
    });
    body.append(form, note);
    for (const item of waiting) {
      const row = el('p', '', 'Waiting: ' + item.name + ' (' + item.email + ') ');
      const cancel = el('button', 'btn btn-secondary btn-sm', 'Cancel'); cancel.type = 'button';
      cancel.addEventListener('click', () => api('/api/invitations/' + Number(item.id), {method: 'DELETE'}).then(() => row.remove()).catch(e => { note.textContent = e.message; }));
      row.appendChild(cancel); body.appendChild(row);
    }
    slot.appendChild(section);
  }
  // Photos beside assignee names: any element marked data-person, and the assignee box while a task is being made.
  let photos = null, loading = false;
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
    for (const node of marked) { node.dataset.photo = '1'; const src = find(node.dataset.person); if (src) node.prepend(picture(src)); }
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
