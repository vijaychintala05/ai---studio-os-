'use strict';
/* One account form. Making an account (Chart of accounts, and New account in the + menu) and changing one
   (accountedit.js) use these fields, labels and limits. The limits are the server's (OpenAccountIn and UpdateAccountIn
   in books_routes.py; a test keeps them equal), and the account types always come from the server's one list
   (chart_rules.ACCOUNT_TYPES, sent as account_types). Loaded before chart.js. */

const ACCOUNT_LIMITS = {name: 180, code: 30, masked_identifier: 40, description: 300};

function accountTypeOptions(types, selected = '', nature = '') {
  return (types || []).filter(t => !nature || t.nature === nature)
    .map(t => `<option value="${esc(t.key)}"${t.key === selected ? ' selected' : ''}>${esc(t.label)} (${esc(t.nature)})</option>`).join('');
}

function accountParentOptions(parents, selected = '', noneLabel = 'None (top-level account)') {
  return `<option value="">${esc(noneLabel)}</option>` + (parents || []).map(a => {
    const id = Number(a.id);
    return `<option value="${id}"${String(id) === String(selected ?? '') ? ' selected' : ''}>${esc(a.label || a.name)}</option>`;
  }).join('');
}

/* The fields of the New account form. opts: types, parents, companies (a company picker when given), noneLabel. */
function accountCreateFieldsHtml(opts = {}) {
  const L = ACCOUNT_LIMITS;
  const companies = opts.companies || [];
  return (companies.length ? `<label class="g-field"><span>Company *</span><select name="entity_id" class="form-input" required>${companies.map(c => `<option value="${Number(c.id)}">${esc(c.name)}</option>`).join('')}</select></label>` : '') +
    `<label class="g-field"><span>Account name *</span><input name="name" class="form-input" required minlength="2" maxlength="${L.name}" placeholder="e.g. HDFC Current Account or Lighting Materials"></label>` +
    `<label class="g-field"><span>Account type *</span><select name="account_type" class="form-input" required>${accountTypeOptions(opts.types)}</select></label>` +
    `<label class="g-field"><span>Sub-account of (optional)</span><select name="parent_id" class="form-input">${accountParentOptions(opts.parents, '', opts.noneLabel)}</select></label>` +
    `<label class="g-field"><span>Account code (optional)</span><input name="code" class="form-input" maxlength="${L.code}" pattern="[A-Za-z0-9_\\-]{2,30}" title="2 to 30 letters, digits, hyphens or underscores" placeholder="Made for you if left empty"></label>` +
    `<label class="g-field"><span>Masked bank number (bank accounts only)</span><input name="masked_identifier" class="form-input" maxlength="${L.masked_identifier}" placeholder="XXXX1234"></label>` +
    `<label class="g-field"><span>Description (optional)</span><input name="description" class="form-input" maxlength="${L.description}" placeholder="What this account tracks"></label>` +
    `<label class="g-field"><span>Group only (no entries)?</span><select name="is_group" class="form-input"><option value="false">No, entries are posted to it</option><option value="true">Yes, it only groups other accounts</option></select></label>`;
}

/* The server's rules for an account code, so a code it would refuse is named before anything is sent. A new
   account's code (kind 'new') is 2 to 30 letters, digits, hyphens or underscores; a changed code is 1 to 30 letters,
   digits, dots, dashes or underscores, starting with a letter or digit. Empty is fine for both. */
function accountCodeProblem(code, kind) {
  const c = String(code ?? '').trim();
  if (!c) return '';
  if (kind === 'new') return /^[A-Za-z0-9_-]{2,30}$/.test(c) ? '' : 'Account code must be 2 to 30 letters, digits, hyphens or underscores, with no spaces.';
  return /^[A-Za-z0-9][A-Za-z0-9._-]{0,29}$/.test(c) ? '' : 'A code is 1 to 30 letters, digits, dots, dashes or underscores, with no spaces.';
}

/* True when entries are posted to the account itself (a group only sums its sub-accounts). */
function accountHasEntries(a) {
  return Boolean(a) && !a.is_group && (Number(a.debit_paise) > 0 || Number(a.credit_paise) > 0);
}

/* The same fields for changing an account, filled in with what it holds now. Things the server keeps fixed for a
   system account (its type, its place and staying active) are shown but cannot be changed. */
function accountEditFieldsHtml(account, opts = {}) {
  const L = ACCOUNT_LIMITS;
  const a = account || {};
  const fixed = a.locked ? ' disabled' : '';
  // An account with entries keeps its type (the server refuses the change, as past reports would change too).
  const typeFixed = a.locked || accountHasEntries(a) ? ' disabled' : '';
  const parents = (opts.parents || []).filter(p => Number(p.id) !== Number(a.id) && (!a.nature || !p.nature || p.nature === a.nature));
  return `<label class="g-field"><span>Account name *</span><input name="name" class="form-input" required minlength="2" maxlength="${L.name}" value="${esc(a.name || '')}"></label>` +
    `<label class="g-field"><span>Account type *</span><select name="account_type" class="form-input" required${typeFixed}>${accountTypeOptions(opts.types, a.account_type || '', a.nature || '')}</select></label>` +
    `<label class="g-field"><span>Sub-account of (optional)</span><select name="parent_id" class="form-input"${fixed}>${accountParentOptions(parents, a.parent ?? '', opts.noneLabel)}</select></label>` +
    `<label class="g-field"><span>Account code (optional)</span><input name="display_code" class="form-input" maxlength="${L.code}" pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{0,29}" title="1 to 30 letters, digits, dots, dashes or underscores" value="${esc(a.display_code || a.code || '')}"></label>` +
    `<label class="g-field"><span>Description (optional)</span><input name="description" class="form-input" maxlength="${L.description}" value="${esc(a.description || '')}"></label>` +
    (a.is_bank ? `<label class="g-field"><span>Masked bank number</span><input name="masked_identifier" class="form-input" maxlength="${L.masked_identifier}" placeholder="XXXX1234" value="${esc(a.masked_identifier || '')}"></label>` : '') +
    accountGroupFieldHtml(a) +
    `<label class="g-field"><span>State</span><select name="is_active" class="form-input"${fixed}><option value="true"${a.active !== false ? ' selected' : ''}>Active</option><option value="false"${a.active === false ? ' selected' : ''}>Archived</option></select></label>` +
    (!a.locked && accountHasEntries(a) ? '<p class="muted" data-account-has-entries>This account has entries, so its type stays as it is. To use another type, open a new account and move the entries.</p>' : '') +
    (a.locked ? '<p class="muted" data-account-locked>This is a system account. Its name, code and description can change; its type, its place in the chart and its state stay as they are.</p>' : '');
}

/* Group only can change while nothing depends on it: not for a system or bank account, not once entries are posted to
   it, and a group with sub-accounts stays a group. The server checks the same. */
function accountGroupFixedWhy(a) {
  if (a.locked) return 'This is a system account, so it stays as it is.';
  if (a.is_bank) return 'A bank or card account takes entries, so it is never group-only.';
  if (!a.is_group && (Number(a.debit_paise) > 0 || Number(a.credit_paise) > 0)) return 'This account has entries, so it cannot become group-only.';
  if (a.is_group && a.has_sub_accounts) return 'This group has sub-accounts, so it stays a group. Move them out first.';
  return '';
}

function accountGroupFieldHtml(a) {
  const why = accountGroupFixedWhy(a);
  return `<label class="g-field"><span>Group only (no entries)?</span><select name="is_group" class="form-input"${why ? ' disabled' : ''}>` +
    `<option value="false"${a.is_group ? '' : ' selected'}>No, entries are posted to it</option><option value="true"${a.is_group ? ' selected' : ''}>Yes, it only groups other accounts</option></select></label>` +
    (why ? `<p class="muted" data-account-group-fixed>${esc(why)}</p>` : '');
}

/* Only what was changed on the edit form, in the server's field names. An emptied description is sent as empty, so it
   is cleared; an emptied code goes back to the account's own code. */
function accountEditChanges(account, values) {
  const a = account || {};
  const out = {};
  const text = k => (values[k] === undefined ? undefined : String(values[k]).trim());
  const name = text('name');
  if (name !== undefined && name !== String(a.name || '')) out.name = name;
  const code = text('display_code');
  if (code !== undefined && code !== String(a.display_code || a.code || '')) {
    const problem = accountCodeProblem(code, 'change');
    if (problem) throw new Error(problem);
    out.display_code = code;
  }
  const desc = text('description');
  if (desc !== undefined && desc !== String(a.description || '')) out.description = desc;
  const mask = text('masked_identifier');
  if (a.is_bank && mask !== undefined && mask !== String(a.masked_identifier || '')) {
    if (mask.length < 2) throw new Error('Enter a masked bank number (for example XXXX1234).');
    if (mask.length > 4 && /^[0-9]+$/.test(mask)) throw new Error('Do not store full bank account numbers; use a masked number like XXXX1234.');
    out.masked_identifier = mask;
  }
  const group = text('is_group');
  if (group && !accountGroupFixedWhy(a) && (group === 'true') !== Boolean(a.is_group)) out.is_group = group === 'true';
  if (!a.locked) {
    const type = text('account_type');
    if (type && type !== String(a.account_type || '') && !accountHasEntries(a)) out.account_type = type;
    const parent = text('parent_id');
    if (parent !== undefined && String(parent) !== String(a.parent ?? '')) out.parent_id = parent ? Number(parent) : null;
    const active = text('is_active');
    if (active && (active === 'true') !== (a.active !== false)) out.is_active = active === 'true';
  }
  return out;
}
