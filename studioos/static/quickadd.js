/* "+ Add new ..." on record pickers, so a missing client, vendor, project or expense account can be created from the same
   place. It only drafts through the normal endpoints; the record is saved when a person presses Approve (here or in the
   Inbox). No inline code: the page's Content Security Policy allows only files from this site. */
const QA_VALUE = '__quickadd__';
const QA_KINDS = {
  client: {label: 'client', roles: ['admin', 'accounts'], url: '/api/books/clients', body: name => ({name})},
  vendor: {label: 'vendor', roles: ['admin', 'accounts'], url: '/api/books/vendors', body: name => ({name})},
  project: {label: 'project', roles: ['admin', 'manager'], url: '/api/projects', body: name => ({name})},
  account: {label: 'expense account', roles: ['admin', 'accounts'], url: '/api/books/accounts',
    body: (name, select) => ({name, account_type: 'expense', entity_id: qaEntity(select)})},
};

function qaEntity(select) {
  return Number(select.form?.elements?.entity_id?.value || select.form?.elements?.company_id?.value) || null;
}

function qaKind(select) {
  const name = select.name;
  if (name === 'client_id') return 'client';
  if (name === 'vendor_id' || name === 'supplier_id') return 'vendor';
  if (name === 'project_id') return 'project';
  if (name === 'expense_account_id') return qaEntity(select) ? 'account' : null;
  if (name === 'party_id') {
    const label = select.labels?.[0]?.textContent || '';
    if (/vendor|supplier/i.test(label)) return 'vendor';
    if (/client|customer/i.test(label)) return 'client';
  }
  return null;
}

function qaDecorate(select) {
  if (!select.form || select.disabled) return;
  const values = [...select.options].map(option => option.value);
  // these pickers already have their own way to name something new
  if (values.some(value => [QA_VALUE, 'new', 'suggest', '__new__'].includes(value))) return;
  const kind = qaKind(select);
  if (!kind || !QA_KINDS[kind].roles.includes(state.user?.role)) return;
  select.add(new Option(`+ Add new ${QA_KINDS[kind].label}…`, QA_VALUE));
  select.dataset.quickadd = kind;
}

function qaOpen(select, kind) {
  const spec = QA_KINDS[kind];
  const box = document.createElement('dialog');
  box.className = 'modal';
  box.innerHTML = `<form method="dialog" novalidate><h3>New ${esc(spec.label)}</h3>
    <div class="field"><label for="qa-name">Name</label><input class="form-input" id="qa-name" maxlength="180"></div>
    <p class="muted" role="status">It is drafted first. Nothing is saved until it is approved.</p>
    <div class="cx-actions"><button type="button" class="btn btn-secondary" data-qa="close">Close</button>
    <button type="submit" class="btn btn-primary">Create draft</button></div></form>`;
  document.body.append(box);
  const status = box.querySelector('[role="status"]'), submit = box.querySelector('[type="submit"]');
  const input = box.querySelector('#qa-name');
  let ticket = null;
  box.querySelector('[data-qa="close"]').addEventListener('click', () => box.close());
  box.addEventListener('close', () => box.remove());
  box.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    event.stopPropagation();
    const name = input.value.trim();
    if (name.length < 2) { status.textContent = 'Type a name first.'; return; }
    submit.disabled = true;
    try {
      if (!ticket) {
        ticket = (await api(spec.url, {method: 'POST', body: JSON.stringify(spec.body(name, select))})).ticket_id;
        input.disabled = true;
        if (state.user?.role === 'admin') {
          submit.textContent = 'Approve and use';
          status.textContent = `Draft #${ticket} is ready. Approve it here, or close this and approve it later in the Inbox.`;
        } else {
          submit.hidden = true;
          status.textContent = `Draft #${ticket} is in the Inbox. Ask the owner to approve it before selecting ${name}.`;
        }
      } else {
        const saved = await api(`/api/tickets/${Number(ticket)}/approve-and-save`,
          {method: 'POST', body: JSON.stringify({confirmed: [], note: 'Approved while filling in a form'})});
        const record = (saved.committed_records || [])[0];
        if (record?.id) {
          select.add(new Option(name, String(record.id)), select.querySelector(`option[value="${QA_VALUE}"]`));
          select.value = String(record.id);
          select.dispatchEvent(new Event('change', {bubbles: true}));
        }
        notify(`${name} is saved.`);
        box.close();
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
  box.showModal();
}

// capture phase: the screen's own change handlers must never see the "add new" value
document.addEventListener('change', event => {
  const select = event.target;
  if (select?.tagName !== 'SELECT' || select.value !== QA_VALUE) return;
  event.stopImmediatePropagation();
  select.value = '';
  qaOpen(select, select.dataset.quickadd);
}, true);

new MutationObserver(() => document.querySelectorAll('form select').forEach(qaDecorate))
  .observe(document.body, {childList: true, subtree: true});
