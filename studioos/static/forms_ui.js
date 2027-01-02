'use strict';
// Shared form behaviour for every form, with no change needed in the screen that draws it:
//   1. Errors appear under the field that needs fixing (plain words), the field is marked invalid for screen readers,
//      the first one gets focus, and a short summary lists them when there is more than one.
//   2. A failed save shows its message inside the open dialog, next to the buttons, as well as in the toast.
//   3. Controls drawn without a visible label still get an accessible name (from the placeholder, title or field name).
//   4. A "hold Ctrl to pick several" list becomes a tick-list that works by touch. The real <select multiple> stays,
//      hidden, so the screens that read it do not change.
// Pure helpers are at the top so a test can run them without a browser.

const FU_FIELD = 'input:not([type=hidden]):not([type=submit]):not([type=button]), select, textarea';

// Plain-English text for a failed browser check. `v` is a ValidityState-like object.
function fuMessage(v, control) {
  if (!v || v.valid) return '';
  if (v.valueMissing) return control && control.type === 'checkbox' ? 'Tick this to continue.' : (control && control.tagName === 'SELECT' ? 'Choose an option.' : 'This is needed.');
  if (v.typeMismatch) return control && control.type === 'email' ? 'Enter an email address like name@example.com.' : 'Check the format.';
  if (v.tooShort) return `Use at least ${control.minLength} characters.`;
  if (v.tooLong) return `Use ${control.maxLength} characters or fewer.`;
  if (v.rangeUnderflow) return `Must be ${control.min} or more.`;
  if (v.rangeOverflow) return `Must be ${control.max} or less.`;
  if (v.stepMismatch) return 'Enter a whole number, or a value with the right number of decimals.';
  if (v.patternMismatch) return control.title || 'Check the format.';
  return control && control.validationMessage ? control.validationMessage : 'Check this field.';
}

// The words a person sees for a control: its label, else its aria-label, else its placeholder.
function fuLabelOf(control) {
  const labelled = control.labels && control.labels[0];
  // The field's own name, not the message or the hint that stands under it in the same label.
  const own = labelled?.childNodes ? [...labelled.childNodes].filter(n => !n.classList?.contains('field-error') && !n.classList?.contains('hint') && !['SMALL', 'SELECT', 'TEXTAREA', 'INPUT', 'BUTTON'].includes(n.nodeName)) : null;
  const text = labelled ? (own ? own.map(n => n.textContent).join(' ') : labelled.textContent) : (control.getAttribute('aria-label') || control.placeholder || control.name || 'This field');
  return String(text).replace(/\s+/g, ' ').replace(/\s*\*\s*$/, '').trim();
}

let fuCounter = 0;
function fuId(control) {
  if (!control.id) control.id = 'fu-' + (++fuCounter);
  return control.id;
}

function fuErrorNode(control) {
  const id = fuId(control) + '-err';
  let node = document.getElementById(id);
  if (!node) {
    node = document.createElement('div');
    node.id = id;
    node.className = 'field-error';
    node.setAttribute('role', 'alert');
    const anchor = control.hasAttribute('hidden') && control.nextElementSibling ? control.nextElementSibling : control;
    anchor.insertAdjacentElement('afterend', node);
  }
  return node;
}

function fuSetError(control, message) {
  const node = fuErrorNode(control);
  node.textContent = message;
  control.setAttribute('aria-invalid', 'true');
  const ids = new Set((control.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean));
  ids.add(node.id);
  control.setAttribute('aria-describedby', Array.from(ids).join(' '));
}

function fuClearError(control) {
  const node = control.id && document.getElementById(control.id + '-err');
  if (node) node.remove();
  control.removeAttribute('aria-invalid');
  const ids = (control.getAttribute('aria-describedby') || '').split(/\s+/).filter(id => id && id !== control.id + '-err');
  if (ids.length) control.setAttribute('aria-describedby', ids.join(' '));
  else control.removeAttribute('aria-describedby');
}

function fuClearForm(form) {
  if (!form) return;
  form.querySelectorAll('[aria-invalid="true"]').forEach(fuClearError);
  form.querySelectorAll('.field-error, .form-summary, .form-banner').forEach(node => node.remove());
}

// One summary at the top of the form when two or more fields need attention. Each line jumps to its field.
function fuSummary(form) {
  form.querySelectorAll(':scope > .form-summary').forEach(node => node.remove());
  const bad = Array.from(form.querySelectorAll('[aria-invalid="true"]'));
  if (bad.length < 2) return;
  const box = document.createElement('div');
  box.className = 'form-summary';
  box.setAttribute('role', 'alert');
  const title = document.createElement('strong');
  title.textContent = `${bad.length} things need fixing before this can be saved:`;
  const list = document.createElement('ul');
  for (const control of bad) {
    const item = document.createElement('li');
    const link = document.createElement('a');
    link.href = '#' + fuId(control);
    link.textContent = fuLabelOf(control);
    link.addEventListener('click', event => { event.preventDefault(); control.focus(); });
    item.append(link);
    list.append(item);
  }
  box.append(title, list);
  const head = form.querySelector(':scope > .modal-head');
  if (head) head.insertAdjacentElement('afterend', box);
  else form.prepend(box);
}

let fuFirstInvalid = null;
document.addEventListener('invalid', event => {
  const control = event.target;
  if (!(control instanceof Element) || !control.form) return;
  event.preventDefault();   // we draw the message ourselves, in the page, instead of the browser's pop-up
  fuSetError(control, fuMessage(control.validity, control));
  if (!fuFirstInvalid) {
    fuFirstInvalid = control;
    setTimeout(() => {
      const form = control.form;
      if (form) fuSummary(form);
      control.focus({preventScroll: false});
      fuFirstInvalid = null;
    }, 0);
  }
}, true);

function fuRecheck(event) {
  const control = event.target;
  if (!(control instanceof Element) || !control.matches(FU_FIELD) || control.getAttribute('aria-invalid') !== 'true') return;
  if (control.checkValidity()) {
    fuClearError(control);
    if (control.form) fuSummary(control.form);
  }
}
document.addEventListener('input', fuRecheck);
document.addEventListener('change', fuRecheck);

// A dialog that closes or a form that resets starts clean next time.
document.addEventListener('close', event => { if (event.target instanceof HTMLDialogElement) fuClearForm(event.target.querySelector('form')); }, true);
document.addEventListener('reset', event => fuClearForm(event.target), true);

// ---- Failed saves, shown where the person is looking ----
function fuBanner(message) {
  const dialog = document.querySelector('dialog[open]');
  const form = dialog && dialog.querySelector('form');
  if (!form) return;
  form.querySelectorAll(':scope > .form-banner').forEach(node => node.remove());
  const box = document.createElement('div');
  box.className = 'form-banner';
  box.setAttribute('role', 'alert');
  box.textContent = message;
  const actions = form.querySelector('.modal-actions');
  if (actions) actions.insertAdjacentElement('beforebegin', box);
  else form.append(box);
}
if (typeof notify === 'function') {
  const fuNotify = notify;
  window.notify = function (message, error, ...rest) {
    if (error && message) fuBanner(String(message));
    return fuNotify.call(this, message, error, ...rest);
  };
}
document.addEventListener('submit', event => {
  event.target.querySelectorAll?.(':scope > .form-banner').forEach(node => node.remove());
}, true);

// ---- Accessible names for controls drawn without a label ----
function fuNameFor(control) {
  if (control.labels && control.labels.length) return;
  if (control.hasAttribute('aria-label') || control.hasAttribute('aria-labelledby')) return;
  const words = control.title || control.placeholder || String(control.name || '').replace(/[._-]+/g, ' ');
  if (words) control.setAttribute('aria-label', words.replace(/^./, c => c.toUpperCase()));
}
document.addEventListener('focusin', event => {
  if (event.target instanceof Element && event.target.matches(FU_FIELD)) fuNameFor(event.target);
});

// ---- Tick-list in place of "hold Ctrl to pick several" ----
function fuChoiceList(select) {
  if (select.dataset.choiceList || !select.multiple) return;
  select.dataset.choiceList = '1';
  const list = document.createElement('div');
  list.className = 'choice-list';
  list.setAttribute('role', 'group');
  const caption = select.labels && select.labels[0] ? fuLabelOf(select) : (select.getAttribute('aria-label') || 'Choices');
  list.setAttribute('aria-label', caption);
  const draw = () => {
    list.replaceChildren();
    Array.from(select.options).forEach(option => {
      const row = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = option.selected;
      box.addEventListener('change', () => {
        option.selected = box.checked;
        select.dispatchEvent(new Event('change', {bubbles: true}));
      });
      row.append(box, document.createTextNode(option.textContent));
      list.append(row);
    });
  };
  draw();
  // A screen that replaces the options later (a new company, a new period) gets a fresh list, with the ticks kept.
  new MutationObserver(draw).observe(select, {childList: true});
  select.hidden = true;
  select.insertAdjacentElement('afterend', list);
}
function fuUpgradeChoices(root) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll('select[multiple]').forEach(fuChoiceList);
  if (root.matches && root.matches('select[multiple]')) fuChoiceList(root);
}
new MutationObserver(records => {
  for (const record of records) record.addedNodes.forEach(node => { if (node.nodeType === 1) fuUpgradeChoices(node); });
}).observe(document.body, {childList: true, subtree: true});
fuUpgradeChoices(document.body);

// ---- Visible labels for inline rows ----
// A row such as "Person / Due date / Start date / Hours / Check" was drawn with placeholders and aria-labels only, so once
// someone typed, the hint was gone. A row with two or more fields gets a small visible label above each field. A row with a
// single field (a search or ask box) is left alone.
function fuLabelRow(row) {
  if (row.dataset.vLabelled) return;
  const controls = Array.from(row.querySelectorAll(':scope > input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]), :scope > select, :scope > textarea'));
  if (controls.length < 2) return;
  row.dataset.vLabelled = '1';
  row.classList.add('v-labelled');
  for (const control of controls) {
    if (control.labels && control.labels.length) continue;
    const words = control.getAttribute('aria-label') || control.title || control.placeholder;
    if (!words) continue;
    const wrap = document.createElement('label');
    wrap.className = 'v-field';
    const text = document.createElement('span');
    text.className = 'v-field-label';
    text.textContent = words;
    control.insertAdjacentElement('beforebegin', wrap);
    wrap.append(text, control);
  }
}
function fuUpgradeRows(root) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll('form.v-ask, .v-ask').forEach(fuLabelRow);
  if (root.matches && root.matches('.v-ask')) fuLabelRow(root);
}
new MutationObserver(records => {
  for (const record of records) record.addedNodes.forEach(node => { if (node.nodeType === 1) fuUpgradeRows(node); });
}).observe(document.body, {childList: true, subtree: true});
fuUpgradeRows(document.body);

// ---- A star on every required field, drawn by CSS so the label text itself never changes ----
function fuMarkRequired(root) {
  if (!root || !root.querySelectorAll) return;
  const controls = Array.from(root.querySelectorAll('input[required], select[required], textarea[required]'));
  if (root.matches && root.matches('input[required], select[required], textarea[required]')) controls.push(root);
  for (const control of controls) {
    if (control.type === 'hidden' || control.closest('table')) continue;
    const label = control.labels && control.labels[0];
    if (!label) continue;
    // A wrapped label (<label><span>Name</span><input></label>) is marked on its first span; a plain label on itself.
    const target = label.contains(control) ? label.querySelector(':scope > span') : label;
    if (!target || target.dataset.req || target.querySelector('.req-star') || /\*\s*$/.test(target.textContent)) continue;
    target.dataset.req = '1';
  }
}
new MutationObserver(records => {
  for (const record of records) record.addedNodes.forEach(node => { if (node.nodeType === 1) fuMarkRequired(node); });
}).observe(document.body, {childList: true, subtree: true});
fuMarkRequired(document.body);

// ---- The live rupee text under every rupee field (the page already fills "data-amount-for" on typing) ----
function fuAmountEcho(root) {
  if (!root || !root.querySelectorAll) return;
  for (const control of root.querySelectorAll('input[inputmode="decimal"]')) {
    if (!control.form || !control.name || control.readOnly || control.closest('table')) continue;
    const label = control.labels && control.labels[0];
    if (!label || !label.textContent.includes('₹')) continue;
    if (typeof amountEchoNote === 'function' && amountEchoNote(control)) continue;
    const note = document.createElement('small');
    note.className = 'muted amount-echo';
    note.dataset.amountFor = control.name;
    note.setAttribute('aria-live', 'polite');
    control.insertAdjacentElement('afterend', note);
    if (typeof amountEcho === 'function') note.textContent = amountEcho(control.value);
  }
}
new MutationObserver(records => {
  for (const record of records) record.addedNodes.forEach(node => { if (node.nodeType === 1) fuAmountEcho(node); });
}).observe(document.body, {childList: true, subtree: true});
fuAmountEcho(document.body);

// ---- "Today" beside a date, when today is allowed there ----
function fuToday() {
  const now = new Date();
  return now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-' + String(now.getDate()).padStart(2, '0');
}
function fuDateShortcuts(root) {
  if (!root || !root.querySelectorAll) return;
  const today = fuToday();
  for (const control of root.querySelectorAll('input[type="date"]')) {
    if (control.dataset.today || control.readOnly || control.disabled || !control.form) continue;
    if (!control.closest('.field, label, .universal-form')) continue;
    if ((control.min && control.min > today) || (control.max && control.max < today)) continue;
    if (control.dataset.noToday !== undefined) continue;      // a last day, such as Valid until, is never meant to be today
    control.dataset.today = '1';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'date-today';
    button.textContent = 'Today';
    button.setAttribute('aria-label', 'Set to today');
    button.addEventListener('click', () => {
      control.value = today;
      control.dispatchEvent(new Event('input', {bubbles: true}));
      control.dispatchEvent(new Event('change', {bubbles: true}));
      control.focus();
    });
    control.insertAdjacentElement('afterend', button);
  }
}
new MutationObserver(records => {
  for (const record of records) record.addedNodes.forEach(node => { if (node.nodeType === 1) fuDateShortcuts(node); });
}).observe(document.body, {childList: true, subtree: true});
fuDateShortcuts(document.body);

// ---- Show / hide a password ----
function fuPasswordToggles(root) {
  if (!root || !root.querySelectorAll) return;
  for (const control of root.querySelectorAll('input[type="password"]')) {
    if (control.dataset.toggle || control.readOnly) continue;
    control.dataset.toggle = '1';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'pw-toggle';
    button.textContent = 'Show password';
    button.setAttribute('aria-pressed', 'false');
    button.addEventListener('click', () => {
      const show = control.type === 'password';
      control.type = show ? 'text' : 'password';
      button.textContent = show ? 'Hide password' : 'Show password';
      button.setAttribute('aria-pressed', String(show));
    });
    control.insertAdjacentElement('afterend', button);
  }
}
new MutationObserver(records => {
  for (const record of records) record.addedNodes.forEach(node => { if (node.nodeType === 1) fuPasswordToggles(node); });
}).observe(document.body, {childList: true, subtree: true});
fuPasswordToggles(document.body);

// ---- One saving state for every form: the button that was pressed waits for the first request it starts ----
let fuSubmit = null;
document.addEventListener('submit', event => {
  const form = event.target;
  const button = event.submitter || form.querySelector('button[type="submit"], button:not([type])');
  fuSubmit = {button, at: Date.now(), held: false};
}, true);
if (typeof api === 'function') {
  const fuApi = api;
  window.api = function (...args) {
    const request = fuApi.apply(this, args);
    const ctx = fuSubmit;
    const button = ctx && ctx.button;
    if (ctx && !ctx.held && button && button.isConnected && !button.disabled && Date.now() - ctx.at < 400) {
      ctx.held = true;
      button.disabled = true;
      button.dataset.fuHeld = '1';
      button.setAttribute('aria-busy', 'true');
      const release = () => {
        if (button.dataset.fuHeld) { button.disabled = false; button.removeAttribute('aria-busy'); delete button.dataset.fuHeld; }
      };
      request.then(release, release);
    }
    return request;
  };
}
