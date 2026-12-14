'use strict';
/* Unified "+ Add new ..." on every record picker across all forms (One Source of Truth).
   Opens the canonical full creation form (client, vendor, project, or account) right over
   the current form, drafts via the standard approval endpoint, and once approved fills the
   new record directly into the parent form without losing any typed fields.
   Strict CSP: zero inline styles or inline handlers. */
const QA_VALUE = '__quickadd__';

const QA_ROLES = {
  client: ['admin', 'accounts', 'manager'],
  vendor: ['admin', 'accounts'],
  project: ['admin', 'manager'],
  account: ['admin', 'accounts'],
};

const QA_LABELS = {
  client: 'client',
  vendor: 'supplier',
  project: 'project',
  account: 'account',
};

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

function qaKind(select) {
  if (select.closest?.('.qa-dialog')) return null; // never recurse inside the quick-add modal itself
  const name = select.name || select.dataset?.ppF || '';
  if (name === 'client_id' || name === 'customer_id') return 'client';
  if (name === 'vendor_id' || name === 'supplier_id') return 'vendor';
  if (name === 'project_id' || name === 'line_project' || name === 'jr_project') return 'project';
  if (
    ['expense_account_id', 'paid_through_id', 'line_account', 'income_account_id', 'line_income_account_id', 'jr_account'].includes(name) ||
    select.dataset?.k === 'account'
  ) {
    return qaEntity(select) ? 'account' : null;
  }
  if (name === 'party_id') {
    const label = select.labels?.[0]?.textContent || '';
    if (/vendor|supplier/i.test(label)) return 'vendor';
    if (/client|customer/i.test(label)) return 'client';
  }
  return null;
}

function qaDecorate(select) {
  if (!select || select.disabled) return;
  if (!select.form && !select.closest?.('.pp-panel')) return;
  const values = [...select.options].map(option => option.value);
  // keep pickers that already have a dedicated inline mechanism (e.g. site expense vendor suggest)
  if (values.some(value => [QA_VALUE, 'new', 'suggest', '__new__'].includes(value))) return;
  const kind = qaKind(select);
  if (!kind || !QA_ROLES[kind].includes(state.user?.role)) return;
  select.add(new Option(`+ Add new ${QA_LABELS[kind]}…`, QA_VALUE));
  select.dataset.quickadd = kind;
}

function qaExtractInnerFields(html) {
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  const innerForm = tpl.content.querySelector('form');
  if (!innerForm) return html;
  innerForm.querySelectorAll('button[type="submit"]').forEach(btn => btn.closest('.section-gap')?.remove() || btn.remove());
  return innerForm.innerHTML;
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
  if (kind === 'project') {
    const opts = (typeof ppFormState !== 'undefined' && ppFormState.options) || state.projectFormOptions ||
      await api('/api/projects/progressive-options').catch(() => ({}));
    const companies = opts.companies || [];
    const stages = opts.stages || ['Enquiry', 'Proposal', 'Design and planning', 'Execution'];
    const ptypes = opts.project_types || studioProjectTypes();
    const services = opts.service_types || ['To be decided', 'Architecture', 'Interior design', 'Turnkey'];
    const compOpts = companies.map(c => `<option value="${Number(c.id)}">${esc(c.name)}</option>`).join('');
    return `<div class="g-form">` +
      `<label class="g-field"><span>${esc(fieldLabel('project', 'name'))} *</span><input name="name" class="form-input" required maxlength="200" placeholder="e.g. Sharma Residence"></label>` +
      (compOpts ? `<label class="g-field"><span>Company</span><select name="company_id" class="form-input">${compOpts}</select></label>` : '') +
      `<label class="g-field"><span>${esc(fieldLabel('project', 'project_type'))}</span><select name="project_type" class="form-input">${ptypes.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join('')}</select></label>` +
      `<label class="g-field"><span>Service type</span><select name="service_type" class="form-input">${services.map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('')}</select></label>` +
      `<label class="g-field"><span>Stage</span><select name="stage" class="form-input">${stages.map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('')}</select></label>` +
      `<label class="g-field"><span>${esc(fieldLabel('project', 'location'))}</span><input name="location" class="form-input" maxlength="200" placeholder="City / address"></label>` +
      `</div>`;
  }
  return `<div class="field"><label for="qa-name">Name *</label><input class="form-input" id="qa-name" name="name" required maxlength="180"></div>`;
}

function qaCollectPayload(kind, form, select, requestKey) {
  const val = n => String(form.elements[n]?.value ?? '').trim();
  const name = val('name');
  if (name.length < 2) throw new Error(`Enter a ${QA_LABELS[kind]} name (at least 2 characters).`);
  if (kind === 'client') {
    return {
      url: '/api/books/clients',
      label: name,
      body: {
        name,
        gst_treatment: val('gst_treatment') || 'unregistered',
        gstin: val('gstin'),
        pan: val('pan'),
        state_code: val('state_code'),
        phone: val('phone'),
        email: val('email'),
        payment_terms_days: Number(val('payment_terms_days') || defaultTermsDays()),
        billing_address: val('billing_address'),
        request_key: requestKey,
      },
    };
  }
  if (kind === 'vendor') {
    return {
      url: '/api/books/vendors',
      label: name,
      body: {
        name,
        gst_treatment: val('gst_treatment') || 'unregistered',
        gstin: val('gstin'),
        pan: val('pan'),
        state_code: val('state_code'),
        phone: val('phone'),
        email: val('email'),
        trade: val('trade'),
        payment_terms_days: Number(val('payment_terms_days') || defaultTermsDays()),
        default_tds_section: val('default_tds_section'),
        billing_address: val('billing_address'),
        bank_ifsc: val('bank_ifsc'),
        bank_masked_number: val('bank_masked_number'),
        request_key: requestKey,
      },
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
        is_group: false,
        request_key: requestKey,
      },
    };
  }
  return {
    url: '/api/projects',
    label: name,
    body: {
      name,
      company_id: val('company_id') ? Number(val('company_id')) : qaEntity(select),
      project_type: val('project_type') || 'Residential',
      service_type: val('service_type') || 'To be decided',
      stage: val('stage') || 'Enquiry',
      location: val('location'),
      request_key: requestKey,
    },
  };
}

function qaSyncCachesAfterCreate(kind, record, label, form) {
  if (!record?.id) return;
  const val = n => String(form.elements[n]?.value ?? '').trim();
  const stateCode = val('state_code') || (val('gstin').length >= 2 ? val('gstin').slice(0, 2) : null);
  if (kind === 'client') {
    if (typeof ppFormState !== 'undefined' && ppFormState.options?.clients && !ppFormState.options.clients.some(c => Number(c.id) === Number(record.id))) {
      ppFormState.options.clients.push({id: record.id, name: label});
    }
    if (state.sales?.options?.clients && !state.sales.options.clients.some(c => Number(c.id) === Number(record.id))) {
      state.sales.options.clients.push({id: record.id, name: label, state_code: stateCode});
    }
  } else if (kind === 'vendor') {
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
    if (Array.isArray(state.projects) && !state.projects.some(p => Number(p.id) === Number(record.id))) {
      state.projects.push({id: record.id, name: label, company_id: val('company_id') ? Number(val('company_id')) : null});
    }
  }
  if (state.bk) { state.bk.home = null; state.bk.journalOpts = null; }
  if (state.rp) { state.rp.opts = null; }
  if (state.coa) { state.coa = null; }
}

async function qaOpen(select, kind) {
  const label = QA_LABELS[kind] || kind;
  const box = document.createElement('dialog');
  box.className = 'modal qa-dialog';
  box.innerHTML = `<form method="dialog" novalidate data-qa-form="${esc(kind)}">
    <div class="qa-head"><h3>New ${esc(label)}</h3><p class="muted">Fill in the details below. Once saved, this ${esc(label)} will be selected in your form automatically.</p></div>
    <div data-qa-fields><div class="loading">Loading form…</div></div>
    <p class="muted" role="status" aria-live="polite">Drafted first — nothing is saved until approved.</p>
    <div class="cx-actions">
      <button type="button" class="btn btn-secondary" data-qa="close">Cancel</button>
      <button type="submit" class="btn btn-primary" disabled>Create draft</button>
    </div></form>`;
  document.body.append(box);
  const form = box.querySelector('form');
  const fieldsHost = box.querySelector('[data-qa-fields]');
  const status = box.querySelector('[role="status"]');
  const submit = box.querySelector('[type="submit"]');
  const requestKey = typeof formRequestKey === 'function' ? formRequestKey() : ('qa-' + Date.now());
  let ticket = null;
  let draftedLabel = '';

  box.querySelector('[data-qa="close"]').addEventListener('click', () => box.close());
  box.addEventListener('close', () => box.remove());
  box.showModal();

  try {
    fieldsHost.innerHTML = await qaBuildBodyHtml(kind, select);
    if (kind === 'account') {
      const ent = qaEntity(select);
      if (ent && form.elements.entity_id) form.elements.entity_id.value = String(ent);
      if (form.elements.account_type) {
        if (select.name === 'income_account_id' || select.name === 'line_income_account_id') {
          form.elements.account_type.value = 'income';
        } else if (select.name === 'paid_through_id') {
          form.elements.account_type.value = 'bank';
        } else {
          form.elements.account_type.value = 'expense';
        }
      }
    }
    submit.disabled = false;
    fieldsHost.querySelector('input, select')?.focus();
  } catch (err) {
    status.textContent = err.message || 'Could not load form.';
    return;
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    event.stopPropagation();
    submit.disabled = true;
    try {
      if (!ticket) {
        const spec = qaCollectPayload(kind, form, select, requestKey);
        draftedLabel = spec.label;
        const res = await api(spec.url, {method: 'POST', body: JSON.stringify(spec.body)});
        ticket = res.ticket_id;
        fieldsHost.querySelectorAll('input, select, textarea').forEach(el => { el.disabled = true; });
        if (state.user?.role === 'admin') {
          submit.textContent = 'Approve and use';
          status.textContent = `Draft #${ticket} is ready. Approve it now to return to your form with ${draftedLabel} selected, or cancel to approve later in Inbox.`;
        } else {
          submit.hidden = true;
          status.textContent = `Draft #${ticket} is in the Inbox. Ask the owner to approve it before selecting ${draftedLabel}.`;
        }
      } else {
        const saved = await api(`/api/tickets/${Number(ticket)}/approve-and-save`, {
          method: 'POST',
          body: JSON.stringify({confirmed: [], note: 'Approved while filling in a form'}),
        });
        const record = (saved.committed_records || [])[0];
        if (record?.id) {
          qaSyncCachesAfterCreate(kind, record, draftedLabel, form);
          const beforeOpt = select.querySelector(`option[value="${QA_VALUE}"]`);
          const existing = [...select.options].find(o => o.value === String(record.id));
          if (!existing) select.add(new Option(draftedLabel, String(record.id)), beforeOpt);
          select.value = String(record.id);
          if (select.id === 'ppClient' && typeof ppFormState !== 'undefined' && ppFormState.draft) {
            ppFormState.draft.client_id = String(record.id);
          }
          if (select.dataset?.k === 'account' && state.moneyEntry?.items) {
            const rowEl = select.closest('[data-i]');
            if (rowEl && state.moneyEntry.items[Number(rowEl.dataset.i)]) {
              state.moneyEntry.items[Number(rowEl.dataset.i)].account = String(record.id);
            }
          }
          if (select.closest?.('#moneyEntryForm') && state.moneyEntry?.values && select.name) {
            state.moneyEntry.values[select.name] = String(record.id);
          }
          select.dispatchEvent(new Event('change', {bubbles: true}));
        }
        notify(`${draftedLabel} saved and selected.`);
        box.close();
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  });
}

// Capture phase: parent form change handlers never see the "+ Add new ..." sentinel value
document.addEventListener('change', event => {
  const select = event.target;
  if (select?.tagName !== 'SELECT' || select.value !== QA_VALUE) return;
  event.stopImmediatePropagation();
  const prev = select.dataset.qaPrev || '';
  select.value = prev;
  qaOpen(select, select.dataset.quickadd);
}, true);

document.addEventListener('focusin', event => {
  const select = event.target;
  if (select?.tagName === 'SELECT' && select.dataset.quickadd && select.value !== QA_VALUE) {
    select.dataset.qaPrev = select.value;
  }
}, true);

new MutationObserver(() => document.querySelectorAll('select').forEach(qaDecorate))
  .observe(document.body, {childList: true, subtree: true});
