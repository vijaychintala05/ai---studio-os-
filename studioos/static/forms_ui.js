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
  const text = labelled ? labelled.textContent : (control.getAttribute('aria-label') || control.placeholder || control.name || 'This field');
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
