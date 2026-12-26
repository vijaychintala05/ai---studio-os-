'use strict';
/* "+ Add new ..." on every picker in every form (One Source of Truth).
   It opens the item's own form over the one being filled in, saves it, and comes back with the new item chosen.
   Nothing typed in the first form is touched. Forms can open forms: a task can add a project, which can add a client.
   The owner's "Save and use" drafts and approves in one step; anyone else's goes to the Inbox for the owner.
   Strict CSP: zero inline styles or inline handlers. */
const QA_VALUE = '__quickadd__';

const QA_ROLES = {
  client: ['admin', 'accounts', 'manager'],
  vendor: ['admin', 'accounts', 'manager'],
  project: ['admin', 'manager'],
  account: ['admin', 'accounts'],
  item: ['admin', 'accounts'],
  person: ['admin'],
  milestone: ['admin', 'manager'],
};

const QA_LABELS = {
  client: 'client',
  vendor: 'supplier',
  project: 'project',
  account: 'account',
  item: 'item',
  person: 'person',
  milestone: 'milestone',
};

// Which pickers offer which kind. A bank picker makes a bank account, an income picker an income account.
const QA_BANK = ['paid_through_id', 'from_account_id', 'to_account_id', 'received_into_account_id', 'deposit_account_id', 'paid_from_account_id', 'bank_id'];
const QA_NAMES = {
  client: ['client_id', 'customer_id'],
  vendor: ['vendor_id', 'supplier_id'],
  project: ['project_id', 'line_project', 'jr_project', 'suggested_project_id'],
  account: [...QA_BANK, 'expense_account_id', 'line_account', 'income_account_id', 'line_income_account_id', 'jr_account', 'suggested_account_id'],
  item: ['line_item'],
  person: ['assignee', 'user_id', 'revision_assignee_id'],
  milestone: ['stage_id'],
};
const QA_PERSON_BY_ID = ['user_id', 'revision_assignee_id'];   // the others hold the person's name

function qaEntity(select) {
  return Number(
    select.form?.elements?.entity_id?.value ||
    select.form?.elements?.company_id?.value ||
    state.moneyEntry?.options?.entity_id ||
    state.sales?.companyId ||
    state.coaEntity ||
    state.bk?.home?.companies?.[0]?.entity_id
  ) || null;
}

function qaKinds(select) {
  const name = select.name || select.dataset?.ppF || '';
  if (select.id === 'tpCollabPick') return ['person'];
  if (name === 'party_id' || name === 'jr_party') {
    const label = select.labels?.[0]?.textContent || '';
    if (/vendor|supplier/i.test(label)) return ['vendor'];
    if (/client|customer/i.test(label)) return ['client'];
    return ['client', 'vendor'];   // any contact
  }
  if (select.dataset?.k === 'account') return qaEntity(select) ? ['account'] : [];
  const kind = Object.keys(QA_NAMES).find(k => QA_NAMES[k].includes(name));
  if (!kind || (kind === 'account' && !qaEntity(select)) || (kind === 'milestone' && !(select.id === 'tpMilestone' && tpState.draft?.project_id))) return [];
  return [kind];
}

function qaMay(kind, control) {
  return QA_ROLES[kind].includes(state.user?.role) && !control.closest?.(`[data-qa-form="${kind}"]`);   // never a client form inside a client form
}

function qaDecorate(select) {
  if (!select || select.disabled) return;
  if (!select.form && !select.closest?.('.pp-panel')) return;
  const values = [...select.options].map(option => option.value);
  // the site expense form has its own "Suggest a new supplier", because only the project's suppliers may be paid there
  if (values.some(value => value.startsWith(QA_VALUE) || ['new', 'suggest'].includes(value))) return;
  const kinds = qaKinds(select).filter(kind => qaMay(kind, select));
  kinds.forEach((kind, i) => {
    const option = new Option(`+ Add new ${QA_LABELS[kind]}…`, i ? `${QA_VALUE}:${kind}` : QA_VALUE);
    option.dataset.qa = kind;
    select.add(option);
  });
  if (kinds.length) select.dataset.quickadd = kinds.join(' ');
}

// A name box with a list of people (task owner, project manager) offers the same choice at the end of its list.
const QA_NEW_PERSON = '+ Add new person…';
function qaDecorateNames(list) {
  if (list.dataset.quickadd || !['tpPeopleList', 'ppMgrList'].includes(list.id) || !qaMay('person', list)) return;
  list.dataset.quickadd = 'person';
  list.append(new Option('', QA_NEW_PERSON));
}

function qaExtractInnerFields(html) {
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  const innerForm = tpl.content.querySelector('form');
  if (!innerForm) return html;
  innerForm.querySelectorAll('button[type="submit"]').forEach(btn => btn.closest('.section-gap, .money-form-actions')?.remove() || btn.remove());
  return innerForm.innerHTML;
}

// What most people need stays in view; the rest folds away, so adding from another form stays quick.
const QA_FIRST = {
  client: ['name', 'phone', 'gst_treatment', 'gstin'],
  vendor: ['name', 'phone', 'gst_treatment', 'gstin'],
  account: ['entity_id', 'name', 'account_type', 'masked_identifier'],
};
function qaFoldRest(host, kind) {
  const grid = host.querySelector(kind === 'person' ? '.form-grid' : '.g-form');
  if (!grid || !(QA_FIRST[kind] || kind === 'person')) return;
  const field = name => grid.querySelector(`[name="${name}"]`)?.closest('.g-field');
  // a person needs a name, a sign-in and a role (the first two sections) and whatever the owner made required
  const first = kind === 'person' ? [...grid.children].filter((el, i) => i < 2 || el.querySelector(':required')) : QA_FIRST[kind].map(field).filter(Boolean);
  const rest = [...grid.children].filter(el => !first.includes(el));
  if (!rest.length) return;
  const more = document.createElement('details');
  more.className = 'qa-more';
  more.innerHTML = `<summary>More details</summary><div class="${kind === 'person' ? 'form-grid' : 'g-form'}"></div>`;
  more.lastElementChild.append(...rest);
  grid.append(...first);
  grid.after(more);
}

async function qaBuildBodyHtml(kind, select) {
  if (kind === 'client' && typeof senseClientFormHtml === 'function') {
    return qaExtractInnerFields(senseClientFormHtml());
  }
  if (kind === 'vendor' && typeof bkVendorFormHtml === 'function') {
    return qaExtractInnerFields(bkVendorFormHtml());
  }
  if (kind === 'account' && typeof senseAccountFormHtml === 'function') {
    if (!state.bk?.journalOpts) {
      try { state.bk.journalOpts = await api('/api/books/journal-options'); } catch (_) {}
    }
    if (state.bk?.journalOpts?.companies?.length) {
      return qaExtractInnerFields(senseAccountFormHtml(state.bk.journalOpts));
    }
  }
  if (kind === 'item') {
    const units = state.bk?.billOpts?.units || (await api('/api/books/items')).units;
    return `<div class="g-form">${bkItemFieldsHtml(units)}</div>`;
  }
  if (kind === 'milestone') {
    return `<div class="g-form"><label class="g-field"><span>Milestone *</span><input class="form-input" name="name" required minlength="2" maxlength="200" placeholder="e.g. Design sign-off"></label></div>
      <label class="fc-check"><input type="checkbox" name="client_visible"> Show it to the client</label>`;
  }
  if (kind === 'person') {
    await loadCreateFormOptions(true);
    return formMarkup('user');
  }
  return `<div class="field"><label for="qa-name">Name *</label><input class="form-input" id="qa-name" name="name" required maxlength="180"></div>`;
}

function qaCollectPayload(kind, form, select, requestKey) {
  const val = n => String(form.elements[n]?.value ?? '').trim();
  const name = val('name');
  if (kind === 'person') {
    const values = Object.fromEntries(new FormData(form).entries());
    regCollect('user', values);
    return {url: '/api/users', label: values.display_name || values.username, body: values};
  }
  if (kind === 'project') {
    const body = ppBuildProjectPayload();
    return {url: '/api/projects', label: body.name, body: {...body, request_key: requestKey}};
  }
  if (name.length < 2) throw new Error(`Enter a ${QA_LABELS[kind]} name (at least 2 characters).`);
  if (kind === 'client' || kind === 'vendor') {
    const values = partyFormValues(form, kind);
    if (typeof partyGstinMissing === 'function' && partyGstinMissing(values)) throw new Error(partyGstinMissing(values));
    return {
      url: kind === 'client' ? '/api/books/clients' : '/api/books/vendors',
      label: name,
      body: {...values, payment_terms_days: values.payment_terms_days ?? defaultTermsDays(), request_key: requestKey},
    };
  }
  if (kind === 'account') {
    const code = val('code');
    const entId = Number(val('entity_id')) || qaEntity(select);
    if (!entId) throw new Error('Choose a company first.');
    return {
      url: '/api/books/accounts',
      label: code ? `${code} · ${name}` : name,
      body: {
        entity_id: entId,
        account_type: val('account_type') || 'expense',
        name,
        code: code || null,
        masked_identifier: val('masked_identifier') || null,
        parent_id: val('parent_id') ? Number(val('parent_id')) : null,
        description: val('description'),
        is_group: val('is_group') === 'true',
        request_key: requestKey,
      },
    };
  }
  if (kind === 'milestone') {
    return {url: '/api/work/propose', label: name, body: {kind: 'work_stage', data: {project_id: Number(tpState.draft.project_id), name, client_visible: form.elements.client_visible.checked}, request_key: requestKey}};
  }
  return {
    url: '/api/finance-ledger/proposals',
    label: `${name} (${val('unit')})`,
    body: {kind: 'finance_item', data: {name, unit: val('unit')}, evidence: 'Item list'},
  };
}

function qaSyncCachesAfterCreate(kind, record, label, form) {
  if (!record?.id) return;
  const push = (list, row) => { if (Array.isArray(list) && !list.some(r => Number(r.id) === Number(row.id))) list.push(row); };
  const money = state.moneyEntry?.options?.recipes || [];
  const val = n => String(form.elements[n]?.value ?? '').trim();
  const stateCode = val('state_code') || (val('gstin').length >= 2 ? val('gstin').slice(0, 2) : null);
  if (kind === 'client') {
    money.forEach(r => push(r.customers, {id: record.id, name: label}));
    money.filter(r => r.key.startsWith('client')).forEach(r => push(r.parties, {id: record.id, name: label}));
    if (typeof ppFormState !== 'undefined' && ppFormState.options?.clients && !ppFormState.options.clients.some(c => Number(c.id) === Number(record.id))) {
      ppFormState.options.clients.push({id: record.id, name: label});
    }
    if (state.sales?.options?.clients && !state.sales.options.clients.some(c => Number(c.id) === Number(record.id))) {
      state.sales.options.clients.push({id: record.id, name: label, state_code: stateCode});
    }
  } else if (kind === 'vendor') {
    money.filter(r => !r.key.startsWith('client')).forEach(r => push(r.parties, {id: record.id, name: label}));
    if (state.bk?.billOpts?.vendors && !state.bk.billOpts.vendors.some(v => Number(v.id) === Number(record.id))) {
      state.bk.billOpts.vendors.push({
        id: record.id, name: label,
        payment_terms_days: Number(val('payment_terms_days') || defaultTermsDays()),
        default_tds_section: val('default_tds_section'),
      });
    }
  } else if (kind === 'account') {
    const code = val('code');
    const accName = val('name');
    const accType = val('account_type') || 'expense';
    const entId = Number(val('entity_id')) || null;
    if (state.moneyEntry?.options?.recipes) {
      const exp = state.moneyEntry.options.recipes.find(r => r.key === 'expense');
      if (exp) {
        if (['bank', 'cash'].includes(accType)) {
          if (exp.paid_through && !exp.paid_through.some(a => Number(a.id) === Number(record.id))) {
            exp.paid_through.push({id: record.id, name: accName});
          }
        } else if (exp.items && !exp.items.some(a => Number(a.id) === Number(record.id))) {
          exp.items.push({id: record.id, name: accName, code: code || '', account_type_label: accType.replace(/_/g, ' ')});
        }
      }
    }
    if (state.bk?.billOpts?.accounts && entId && !state.bk.billOpts.accounts.some(a => Number(a.id) === Number(record.id))) {
      state.bk.billOpts.accounts.push({id: record.id, entity_id: entId, code: code || '', name: accName});
    }
  } else if (kind === 'project') {
    const row = {id: record.id, name: label, company_id: Number(ppFormState.draft?.company_id) || null};
    for (const list of [state.projects, state.sales?.options?.projects, state.bk?.billOpts?.projects, state.wm?.options?.projects]) push(list, row);
  } else if (kind === 'item') {
    push(state.bk?.billOpts?.items, {id: record.id, name: val('name'), unit: val('unit')});
  } else if (kind === 'milestone') {
    push(tpState.options?.project_context?.milestones, {id: record.id, name: label, suggested_due_date: ''});
  } else if (kind === 'person') {
    push(state.users, record);
    push(state.wm?.options?.people, {id: record.id, name: record.display_name, role: record.role});
    if (typeof tpState !== 'undefined') push(tpState.options?.people, record);
    if (typeof ppFormState !== 'undefined') push(ppFormState.options?.managers, record);
  }
  if (state.bk) { state.bk.home = null; if (!document.getElementById('bkJournalForm')) state.bk.journalOpts = null; }
  if (state.rp) { state.rp.opts = null; }
  if (state.coa) { state.coa = null; }
}

// The same picker after the form under it was drawn again.
function qaFind(control) {
  if (control.isConnected) return control;
  if (control.id && document.getElementById(control.id)) return document.getElementById(control.id);
  return [...document.querySelectorAll('form [name]')].find(el => el.name === control.name && el.tagName === control.tagName) || null;
}

function qaPut(control, value, label, data = {}) {
  if (!control) return;
  if (control.tagName === 'SELECT') {
    if (![...control.options].some(o => o.value === value)) {
      const option = Object.assign(new Option(label, value), {});
      Object.assign(option.dataset, data);
      control.add(option, control.querySelector(`option[value="${QA_VALUE}"]`));
    }
  }
  control.value = value;
}

// Puts the new item into the form that asked for it, and offers it on that form's other rows too.
function qaUse(control, kind, value, label, data) {
  const target = qaFind(control);
  if (!target) return;
  const rows = target.form && target.tagName === 'SELECT' ? [...target.form.querySelectorAll('select')].filter(s => s !== target && s.name && s.name === target.name) : [];
  for (const other of rows) { const keep = other.value; qaPut(other, value, label, data); other.value = keep; }
  qaPut(target, value, label, data);
  if (target.dataset?.k === 'account' && state.moneyEntry?.items) {
    const row = state.moneyEntry.items[Number(target.closest('[data-i]')?.dataset.i)];
    if (row) row.account = value;
  }
  if (target.closest?.('#moneyEntryForm') && state.moneyEntry?.values && target.name) state.moneyEntry.values[target.name] = value;
  if (target.tagName === 'INPUT') target.dispatchEvent(new Event('input', {bubbles: true}));
  target.dispatchEvent(new Event('change', {bubbles: true}));
  const after = qaFind(target);
  if (after && target.id !== 'tpCollabPick' && after.value !== value) qaPut(after, value, label, data);   // the change drew the form again from its own list
  after?.focus({preventScroll: true});
}

// The name of the form underneath, for "back to …".
function qaParentName(control) {
  const box = control.closest('dialog');
  const title = box?.querySelector('h3')?.textContent.trim();
  return title && box.open ? title.replace(/ · .*/, '').toLowerCase().replace(/^create /, 'new ') : 'your form';
}

async function qaOpen(control, kind) {
  const label = QA_LABELS[kind];
  const owner = state.user?.role === 'admin';
  // A manager's new client travels with the new project, so both reach the owner as one request.
  const withProject = kind === 'client' && control.id === 'ppClient' && !owner && !ppFormState.editId;
  const parent = qaParentName(control);
  const box = document.createElement('dialog');
  const titleId = 'qaTitle' + (document.querySelectorAll('.qa-dialog').length + 1);
  box.className = 'modal qa-dialog';
  box.setAttribute('aria-labelledby', titleId);
  box.innerHTML = `<form method="dialog" novalidate data-qa-form="${esc(kind)}">
    <div class="modal-head"><h3 id="${titleId}">New ${esc(label)}</h3><button type="button" class="icon-btn" data-qa="close" aria-label="Close" title="Close">✕</button></div>
    <div class="qa-fields" data-qa-fields><div class="loading">Loading form…</div></div>
    <p class="qa-note" role="status" aria-live="polite">${owner ? '' : withProject ? 'Sent for approval together with the project.' : 'The owner approves it before it can be chosen.'}</p>
    <div class="modal-actions">
      <button type="button" class="btn btn-secondary" data-qa="close">Back to ${esc(parent)}</button>
      <button type="submit" class="btn btn-primary" disabled>${owner ? 'Save and use' : withProject ? 'Use this client' : 'Send for approval'}</button>
    </div></form>`;
  document.body.append(box);
  const form = box.querySelector('form');
  const fieldsHost = box.querySelector('[data-qa-fields]');
  const status = box.querySelector('[role="status"]');
  const submit = box.querySelector('[type="submit"]');
  const requestKey = typeof formRequestKey === 'function' ? formRequestKey() : ('qa-' + Date.now());
  const openDetails = typeof fcOpen !== 'undefined' ? [...fcOpen] : [];   // the details unfolded in the form underneath
  const confirmed = [];
  let ticket = null;
  let made = null;
  let used = false;
  const say = (text, wrong = false) => { status.textContent = text; status.classList.toggle('is-wrong', wrong); if (wrong) status.scrollIntoView({block: 'nearest'}); };

  // Escape, ✕ and Cancel ask before typed details are thrown away, as the big forms do.
  let edited = false;
  const mayClose = async () => !edited || ticket || await askConfirm('Close without saving? What you typed is lost.', 'Close without saving');
  ['input', 'change'].forEach(type => box.addEventListener(type, e => { if (e.isTrusted) edited = true; }));
  box.querySelectorAll('[data-qa="close"]').forEach(b => b.addEventListener('click', async () => { if (await mayClose()) box.close(); }));
  box.addEventListener('cancel', event => {
    if (event.target !== box || !edited || ticket) return;
    event.preventDefault();
    mayClose().then(yes => { if (yes) box.close(); });
  });
  box.addEventListener('close', event => {
    if (event.target !== box) return;
    box.remove();
    if (kind === 'project') { ppFormState.host = null; ppFormState.draft = null; }
    if (typeof fcOpen !== 'undefined') { fcOpen.clear(); openDetails.forEach(key => fcOpen.add(key)); }
    if (ticket && !used && owner) notify(`${made.label} is waiting in your Inbox.`);
    if (!used) qaFind(control)?.focus({preventScroll: true});
  });
  box.showModal();

  try {
    if (kind === 'project') await ppMountIn(fieldsHost);   // the New project form itself, not a shorter copy
    else fieldsHost.innerHTML = await qaBuildBodyHtml(kind, control);
    if (!box.isConnected) return;
    if (kind === 'person') applyCreateRequirements('user', form);
    qaFoldRest(fieldsHost, kind);
    if (kind === 'client' && control.id === 'ppClient' && ppFormState.draft) {   // a name already known from chat, or typed a moment ago
      const known = {name: ppFormState.draft.client_new, phone: ppFormState.draft.client_phone, ...(ppFormState.draft.client_details || {})};
      for (const [key, value] of Object.entries(known)) if (value != null && form.elements[key]) form.elements[key].value = value;
    }
    if (kind === 'account') {
      const ent = qaEntity(control);
      if (ent && form.elements.entity_id) form.elements.entity_id.value = String(ent);
      if (form.elements.account_type) {
        form.elements.account_type.value = /income/.test(control.name) ? 'income' : QA_BANK.includes(control.name) ? 'bank' : 'expense';
      }
    }
    submit.disabled = false;
    fieldsHost.querySelector('[name="name"], input:not([type="hidden"]), select')?.focus();
  } catch (err) {
    say(err.message || 'Could not load form.', true);
    return;
  }

  const finish = (value, data) => {
    used = true;
    const {label: text} = made;
    box.close();
    qaUse(control, kind, String(value), text, data);
  };

  form.addEventListener('submit', async event => {
    event.preventDefault();
    event.stopPropagation();
    if (submit.disabled) return;
    if (!ticket) {   // this form skips the browser's own check, so show the same inline errors for what is missing
      const missing = Array.from(form.elements).filter(c => c.willValidate && !c.checkValidity());
      missing.forEach(c => { const fold = c.closest('details'); if (fold) fold.open = true; });
      if (missing.length) { missing.forEach(c => c.dispatchEvent(new Event('invalid', {cancelable: true}))); return; }
    }
    const word = submit.textContent;
    submit.disabled = true;
    submit.setAttribute('aria-busy', 'true');
    say('');
    try {
      if (!ticket) {
        made = qaCollectPayload(kind, form, control, requestKey);
        if (withProject) {
          const {request_key: _key, ...details} = made.body;
          Object.assign(ppFormState.draft, {client_id: '__new__', client_new: made.label, client_phone: details.phone || '', client_details: details});
          used = true;
          box.close();
          ppSyncProjectPanel();
          $('ppClient')?.focus({preventScroll: true});
          return;
        }
        const res = await api(made.url, {method: 'POST', body: JSON.stringify(made.body)});
        if (kind === 'person') {   // staff accounts are the owner's own action and need no second approval
          qaSyncCachesAfterCreate(kind, res, made.label, form);
          finish(QA_PERSON_BY_ID.includes(control.name) ? res.id : res.display_name);
          if (res.enrolment_link && typeof passkeyLinkDialog === 'function') passkeyLinkDialog(res.display_name, res.enrolment_link, res.enrolment_expires_at, false);
          else notify(`${made.label} added and selected.`);
          return;
        }
        ticket = res.ticket_id;
        fieldsHost.inert = true;   // what was sent is what gets approved
        if (!owner) {
          used = true;
          box.close();
          notify(`${made.label} was sent to the owner. You can choose it here once it is approved.`);
          qaFind(control)?.focus({preventScroll: true});
          return;
        }
      }
      const saved = await api(`/api/tickets/${Number(ticket)}/approve-and-save`, {
        method: 'POST',
        body: JSON.stringify({confirmed, note: 'Approved while filling in a form'}),
      });
      const wanted = {client: 'party', vendor: 'party', project: 'project', item: 'finance_item'}[kind];
      const records = saved.committed_records || [];
      const row = records.find(r => r.type === wanted) || records[records.length - 1];
      const record = {id: row?.id};
      if (!record.id) throw new Error(`${made.label} was saved. Open this form again to choose it.`);
      qaSyncCachesAfterCreate(kind, record, made.label, form);
      const text = made.label;
      finish(record.id, kind === 'item' ? {unit: form.elements.unit.value} : {});
      notify(`${text} saved and selected.`);
    } catch (error) {
      const check = error.data?.needs_confirmation;
      if (check && !confirmed.includes(check)) {
        confirmed.push(check);
        submit.textContent = 'Save it anyway';
        say(check === 'duplicate' ? `There may already be a ${label} like this. Go back to choose it, or save this one anyway.` : error.message, true);
      } else say(error.message, true);
    } finally {
      submit.disabled = false;
      submit.removeAttribute('aria-busy');
      if (!submit.textContent) submit.textContent = word;
    }
  });
}

// Capture phase: parent form change handlers never see the "+ Add new ..." sentinel value
document.addEventListener('change', event => {
  const select = event.target;
  if (select?.tagName !== 'SELECT' || !select.value.startsWith(QA_VALUE)) return;
  event.stopImmediatePropagation();
  const kind = select.selectedOptions[0].dataset.qa;
  select.value = select.dataset.qaPrev || '';
  qaOpen(select, kind);
}, true);

document.addEventListener('input', event => {
  const box = event.target;
  if (box?.tagName === 'SELECT' && box.value.startsWith(QA_VALUE)) { event.stopImmediatePropagation(); return; }
  if (box?.tagName !== 'INPUT' || !box.list?.dataset.quickadd) return;
  if (box.value !== QA_NEW_PERSON) { box.dataset.qaPrev = box.value; return; }
  event.stopImmediatePropagation();
  box.value = '';
  box.dispatchEvent(new Event('input', {bubbles: true}));
  qaOpen(box, 'person');
}, true);

document.addEventListener('focusin', event => {
  const select = event.target;
  if (select?.tagName === 'SELECT' && select.dataset.quickadd && !select.value.startsWith(QA_VALUE)) {
    select.dataset.qaPrev = select.value;
  }
}, true);

function qaDecorateAll() {
  document.querySelectorAll('select').forEach(qaDecorate);
  document.querySelectorAll('datalist').forEach(qaDecorateNames);
}
new MutationObserver(qaDecorateAll).observe(document.body, {childList: true, subtree: true});
