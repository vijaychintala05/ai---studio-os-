'use strict';

function plainChangeCopy(value) {
  // M49: a reference such as FICT-REVERSE-300 is a code somebody typed, not wording. Joined codes are kept exactly.
  const codes = /([A-Za-z0-9]+(?:[-_\/][A-Za-z0-9]+)+)/;
  return String(value ?? '').split(codes).map((part, i) => (i % 2 && /\d|[A-Z]{2}/.test(part) ? part : plainWords(part))).join('');

  function plainWords(text) {
    return text
    .replace(/\btickets\b/gi, 'change requests')
    .replace(/\bticket\b/gi, 'change request')
    .replace(/\bcommitted\b/gi, 'saved')
    .replace(/\bcommitting\b/gi, 'saving')
    .replace(/\bcommit\b/gi, 'save')
    .replace(/\breversed\b/gi, 'undone')
    .replace(/\brevers(?:al|e)\b/gi, 'undo')
    .replace(/\btransactions?\b/gi, 'entries')
    .replace(/\s+atomically\b/gi, '')
    .replace(/\bquarantin(?:e|ed)\b/gi, 'set aside')
    .replace(/\bstage a\b/gi, 'design review')
    .replace(/\bjson\b/gi, 'structured details')
    .replace(/\bportfolio sum\b/gi, 'across all projects')
    .replace(/\bknown costs\b/gi, 'expenses and orders');
  }
}

// Dialog prose may contain literal user-entered names or references. Never reword these parts.
function dialogCopy(message) {
  if (!Array.isArray(message)) return plainChangeCopy(message);
  return message.map(part =>
    part && typeof part === 'object' && Object.prototype.hasOwnProperty.call(part, 'literal')
      ? String(part.literal ?? '')
      : plainChangeCopy(part)
  ).join('');
}

function requestDialog(message, {initial, action = 'Continue', cancel = 'Cancel', facts, maxLength, type, hint, validate, required} = {}) {
  const dialog = document.getElementById('actionDialog');
  if (dialog.open) return Promise.resolve(null);
  const title = document.getElementById('actionDialogTitle');
  const holder = document.getElementById('actionDialogField');
  title.textContent = dialogCopy(message);
  holder.replaceChildren();
  document.getElementById('actionDialogSubmit').textContent = action;
  document.getElementById('actionDialogCancel').textContent = cancel;
  if (facts?.length) {
    const list = document.createElement('ul');
    list.className = 'dialog-facts';
    facts.forEach(fact => { const row = document.createElement('li'); row.textContent = dialogCopy(fact); list.appendChild(row); });
    holder.appendChild(list);
  }
  let field;
  if (initial !== undefined) {
    field = document.createElement(type === 'textarea' || /^[\[{]|\n/.test(initial) ? 'textarea' : 'input');
    field.className = 'form-input';
    if (type && type !== 'textarea') field.type = type;
    if (required) field.required = true;
    field.setAttribute('aria-labelledby', title.id);
    if (maxLength !== undefined) field.maxLength = maxLength;
    field.value = initial;
    holder.appendChild(field);
    if (hint) {
      const note = document.createElement('small');
      note.className = 'muted field-hint';
      note.id = 'actionDialogHint';
      note.textContent = hint;
      field.setAttribute('aria-describedby', note.id);
      holder.appendChild(note);
    }
  }
  dialog.returnValue = '';
  // Check the answer before the dialog closes, and say what is wrong next to the box instead of closing on it.
  const form = dialog.querySelector('form');
  const check = event => {
    if (!field || !validate || event.submitter?.value !== 'continue') return;
    const problem = validate(field.value);
    if (problem) {
      event.preventDefault();
      if (typeof fuSetError === 'function') fuSetError(field, problem);
      field.focus();
    }
  };
  const clear = () => { if (typeof fuClearError === 'function' && field) fuClearError(field); };
  form.addEventListener('submit', check);
  if (field) field.addEventListener('input', clear);
  return new Promise(resolve => {
    dialog.addEventListener('close', () => {
      form.removeEventListener('submit', check);
      resolve(dialog.returnValue === 'continue' ? (field ? field.value : true) : null);
      holder.replaceChildren();
    }, {once: true});
    dialog.showModal();
    (field || document.getElementById('actionDialogCancel')).focus();
  });
}

function askText(message, initial = '', action = 'Continue') {
  return requestDialog(message, {initial, action});
}

// A reason of at least 5 characters, as the Books screens ask for when undoing or setting aside. Null if cancelled.
function askReason(message, action = 'Continue') {
  return requestDialog(message, {
    initial: '', action, type: 'textarea', required: true, maxLength: 400,
    hint: 'A few words are enough (at least 5 characters). This is kept with the change.',
    validate: value => (value.trim().length < 5 ? 'Write at least 5 characters.' : ''),
  }).then(value => (value === null ? null : value.trim()));
}

// A calendar date as YYYY-MM-DD, picked with the date control. Null if cancelled.
function askDate(message, {value = '', action = 'Continue'} = {}) {
  return requestDialog(message, {
    initial: value, action, type: 'date', required: true,
    validate: picked => (/^\d{4}-\d{2}-\d{2}$/.test(picked) ? '' : 'Pick a date.'),
  });
}

// A few boxes asked together. Resolves to {name: value}, or null if cancelled. A mistake is said in place and nothing typed is lost.
function askFields(title, fieldsHtml, action = 'Continue', check = () => '') {
  return new Promise(resolve => {
    const box = document.createElement('dialog');
    let result = null;
    box.className = 'modal ask-fields';
    box.setAttribute('aria-labelledby', 'askFieldsTitle');
    box.innerHTML = `<form method="dialog"><div class="modal-head"><h3 id="askFieldsTitle">${esc(title)}</h3></div><div class="form-grid">${fieldsHtml}</div>
      <p class="form-problem" role="alert" hidden></p><div class="modal-actions"><button type="button" class="btn btn-secondary" data-ask-cancel>Cancel</button><button type="submit" class="btn btn-primary">${esc(action)}</button></div></form>`;
    box.querySelector('[data-ask-cancel]').addEventListener('click', () => box.close());
    box.querySelector('form').addEventListener('submit', event => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(event.target)), problem = check(values), note = box.querySelector('.form-problem');
      note.textContent = problem;
      note.hidden = !problem;
      if (problem) return;
      result = values;
      box.close();
    });
    box.addEventListener('close', () => { box.remove(); resolve(result); });
    document.body.append(box);
    box.showModal();
    box.querySelector('input,textarea,select')?.focus();
  });
}

async function askConfirm(message, action = 'Continue') {
  return (await requestDialog(message, {action})) === true;
}

// The server found something unusual in a form before sending it. The person reads it and goes back or sends it anyway.
async function askSendAnyway(facts) {
  return (await requestDialog('Check this before you send it', {action: 'Send anyway', cancel: 'Go back', facts})) === true;
}

function plainRequestError(status, detail) {
  // F18: a gateway timeout can come after the server already saved the change, so say so before a retry.
  if (status === 502 || status === 503 || status === 504) return 'The connection timed out. The change may already be saved, so refresh before you try again.';
  if (status >= 500) return 'StudioOS could not finish the request. Try again in a moment.';
  if (Array.isArray(detail)) {
    const named = detail.map(issue => {
      const name = issue?.loc?.at(-1);
      if (typeof name !== 'string') return '';
      const box = document.getElementById('f-' + name) || document.getElementById('mp-' + name) || document.querySelector(`form [name="${CSS.escape(name)}"]`);
      const label = box && typeof fuLabelOf === 'function' ? fuLabelOf(box) : box?.labels?.[0]?.textContent?.trim();
      if (!label) return '';
      const most = issue.ctx?.max_length, least = issue.ctx?.min_length;
      return label + (most ? ` (at most ${most} characters)` : least > 1 ? ` (at least ${least} characters)` : '');
    }).filter(Boolean);
    const fields = [...new Set(named)];
    return fields.length ? 'Check ' + fields.join(', ') + ' and try again.' : 'One of the boxes is too long or not in the right form. Check them and try again.';
  }
  const reason = typeof detail === 'string' ? plainChangeCopy(detail).trim() : '';
  if (status === 401) return reason || 'Check your sign-in details and try again.';
  if (status === 403) return reason ? reason + ' Ask the owner if you need access.' : 'Ask the owner if you need access.';
  if (status === 404) return 'This could not be found. Refresh and try again.';
  if (status === 429) return reason || 'Wait a few minutes and try again.';
  return reason ? reason.replace(/[.!?]$/, '') + '. Check the details and try again.'
                : 'StudioOS could not finish the request. Check the details and try again.';
}

const ROLE_MENU = {
  site_engineer: ['home', 'assistant', 'projects', 'inbox', 'mywork', 'tickets', 'work', 'today', 'mytime', 'myclaims', 'tasks', 'site', 'sitework', 'documents', 'people', 'attendance', 'leave', 'workcalendar', 'person', 'account'],
  architect: ['home', 'assistant', 'projects', 'inbox', 'mywork', 'tickets', 'work', 'today', 'mytime', 'myclaims', 'tasks', 'site', 'sitework', 'documents', 'savedviews', 'people', 'attendance', 'leave', 'workcalendar', 'person', 'account'],
  accounts: ['home', 'assistant', 'projects', 'inbox', 'mywork', 'tickets', 'chart', 'ledger', 'books', 'expenses', 'orders', 'bills', 'billsdue', 'paid', 'contacts', 'bankfeed', 'monthend', 'myclaims', 'findetail', 'taxrules', 'periodclose', 'moneyfiles', 'sales', 'receipts', 'reports', 'taxtools', 'budget', 'activity', 'people', 'attendance', 'leave', 'workcalendar', 'person', 'account'],
  viewer: ['home', 'assistant', 'projects', 'tasks', 'documents', 'account'],
};

function applyRoleMenu() {
  // The left menu follows the same role rules, but nav.js builds it from one map (navRefresh), so there is nothing to hide here.
}

function markCurrentNavigation() {
  const links = [...document.querySelectorAll('#sidebar .nav-link[data-view]')];
  const active = links.find(link => link.classList.contains('active') && !link.hidden);
  links.forEach(link => {
    if (link === active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  document.querySelectorAll('.nav-icon,.stat-icon,.empty-big,.activity-symbol,.message-avatar').forEach(
    icon => icon.setAttribute('aria-hidden', 'true'));
}

const ENTRY_DRAFT_TYPES = new Set(['cost', 'siteexpense', 'task', 'payment']);

function entryDraftKey(type) {
  return 'studioos-entry-draft:' + state.user?.username + ':' + type;
}

function rememberEntryDraft(event) {
  const dialog = document.getElementById('entryDialog');
  const type = dialog.dataset.type;
  if (!dialog.open || !state.user || !ENTRY_DRAFT_TYPES.has(type) || !event.target.closest('#entryForm')) return;
  const form = document.getElementById('entryForm');
  const values = Object.fromEntries(new FormData(form).entries());
  try {
    localStorage.setItem(entryDraftKey(type), JSON.stringify({values, requestKey: dialog.dataset.requestKey}));
  } catch (_) { /* The current form remains available if storage is full or disabled. */ }
}

function restoreEntryDraft(dialog, skipField) {
  const type = dialog.dataset.type;
  if (!state.user || !ENTRY_DRAFT_TYPES.has(type)) return false;
  try {
    const draft = JSON.parse(localStorage.getItem(entryDraftKey(type)) || 'null');
    if (!draft) return false;
    let restored = false;
    for (const [name, value] of Object.entries(draft.values)) {
      if (name === skipField) continue;
      const field = document.getElementById('entryForm').elements[name];
      if (field && (field.tagName !== 'SELECT' || [...field.options].some(option => option.value === value))) {
        field.value = value;
        if (String(value || '').trim()) restored = true;
      }
    }
    if (draft.requestKey) dialog.dataset.requestKey = draft.requestKey;
    return restored;
  } catch (_) { return false; /* Ignore an unreadable draft. */ }
}

function clearEntryDraft(type) {
  if (!state.user || !ENTRY_DRAFT_TYPES.has(type)) return;
  try { localStorage.removeItem(entryDraftKey(type)); } catch (_) {}
}

document.addEventListener('input', rememberEntryDraft);
document.addEventListener('change', rememberEntryDraft);
