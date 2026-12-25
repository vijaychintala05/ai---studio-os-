'use strict';
/* What the compact New task and New project forms do when used. The markup comes from fields.js (fieldChip, fcFold,
   fcTray); the values stay in the real controls, so saving, keyboard use and phone pickers work as in any form. */

const FC_FORM = 'dialog .fc, .fc-page .fc';   // a pop-up, or a page drawn the same way

function fcDateWords(iso) {
  const today = localTodayIso();
  if (iso === today) return 'Today';
  if (iso === addDaysIso(today, 1)) return 'Tomorrow';
  return dayText(iso);
}

function fcPaintChip(chip) {
  const control = chip.querySelector('select, input');
  if (!control) return;
  const chosen = String(control.value || '').trim();
  chip.classList.toggle('is-set', Boolean(chosen));
  chip.classList.toggle('is-off', control.disabled);
  if (chip.hasAttribute('data-due')) {   // the same words and colours as the due date on a board card
    const due = tpDueInfo({due_date: chosen, status: $('tpStatus')?.value});
    chip.classList.remove('tk-due-over', 'tk-due-today', 'tk-due-soon', 'tk-due-later');
    if (chosen && due.tone !== 'none') chip.classList.add('tk-due-' + due.tone);
    chip.querySelector('.fchip-value').textContent = !chosen ? '' : due.tone === 'over' ? due.text : fcDateWords(chosen);
    return;
  }
  if (chip.dataset.chip === 'text') return;   // a typed value shows itself
  chip.querySelector('.fchip-value').textContent = !chosen ? ''
    : control.tagName === 'SELECT' ? (control.selectedOptions[0].dataset.chipWords || control.selectedOptions[0].textContent.trim()) : fcDateWords(chosen);
}

function fcGrow(box) {   // the description is as tall as its text; browsers without field-sizing get more rows
  if (!CSS.supports('field-sizing', 'content')) box.rows = Math.min(8, Math.max(1, box.value.split('\n').length));
}

function fcMount(root) {
  root.querySelectorAll('.fchip').forEach(fcPaintChip);
  root.querySelectorAll('textarea.fc-brief, textarea.fc-title').forEach(fcGrow);
}

// After values were put back (a kept draft), every detail that holds one is open and every chip shows its words.
function fcReveal(root) {
  root.querySelectorAll('.fc-fold[data-fc-detail], .fchip[data-fc-detail]').forEach(part => {
    if (![...part.querySelectorAll('input:not([type="hidden"]), select, textarea')].some(el => el.value.trim())) return;
    const key = part.dataset.fcDetail;
    fcOpen.add(key);
    fcPicked(root, key, true);
    if (part.classList.contains('fchip')) part.hidden = false; else part.classList.add('is-open');
  });
  fcMount(root);
}

// A compact form in its own box over the page. The form keeps its id, so the page's own submit code saves it.
function fcDialog({id, title, body, save, onClose}) {
  const box = document.createElement('dialog');
  box.className = 'modal fc-dialog';
  box.setAttribute('aria-labelledby', id + 'Title');
  box.innerHTML = `<form id="${id}" method="dialog"><div class="modal-head"><h3 id="${id}Title">${esc(title)}</h3><button type="button" class="icon-btn" data-fc-shut aria-label="Close" title="Close">✕</button></div>
    <div class="fc-fields"><div class="fc">${body}</div></div>
    <div class="modal-actions"><button type="button" class="btn btn-secondary" data-fc-shut>Cancel</button><button type="submit" class="btn btn-primary">${esc(save)}</button></div></form>`;
  document.body.append(box);
  box.addEventListener('click', e => { if (e.target.closest('[data-fc-shut]')) box.close(); });
  box.addEventListener('close', () => { onClose?.(box); box.remove(); });
  fcStart();
  fcMount(box);
  box.showModal();
  box.querySelector('.fc-title').focus();
  return box;
}

// Text typed in an "add" box but not added yet survives the form drawing itself again. The box being added is spent.
function fcKeepTyped(host) {
  const typed = [...host.querySelectorAll('.tp-inline-add:not([data-spent]) :is(input, select)[id]')].filter(el => el.value).map(el => [el.id, el.value]);
  return () => typed.forEach(([id, value]) => {
    const el = document.getElementById(id);
    if (el && (el.tagName !== 'SELECT' || [...el.options].some(o => o.value === value))) el.value = value;
  });
}
document.addEventListener('click', e => {
  const line = e.target.closest?.('.tp-inline-add .btn')?.closest('.tp-inline-add');
  if (!line) return;
  line.dataset.spent = '';
  setTimeout(() => delete line.dataset.spent, 0);
}, true);

// The title is as wide as its words, so its star sits beside them; the rest of the line still starts typing.
document.addEventListener('mousedown', e => {
  if (e.target.classList?.contains('fc-name')) { e.preventDefault(); e.target.querySelector('input, textarea').focus(); }
});

// Each opening of a form starts compact.
function fcStart() {
  fcOpen.clear();
  fcFolded.clear();
}

function fcToggleTray(form, open) {
  const button = form.querySelector('[data-fc-tray]');
  if (!button) return;   // a form with only a few details shows them all in its bar
  form.querySelector('#fcTray').classList.toggle('is-open', open);
  button.setAttribute('aria-expanded', String(open));
}

function fcHolds(part) {   // something the person would lose sight of
  return part.hasAttribute('data-used') || Boolean(part.querySelector('.tp-list-row, .tp-chip'))
    || [...part.querySelectorAll('input:not([type="checkbox"]), textarea')].some(el => el.value.trim() && el.value !== el.defaultValue);
}

function fcSummary(part) {   // what a folded detail holds, in one line
  const set = part.querySelector('.fc-row-sum');
  if (set.textContent && !part.querySelector('[data-pp-f]')) return;
  set.textContent = [...part.querySelectorAll('.fc-row-body :is(input, select, textarea, .pp-choice-btn.active)')].map(el =>
    el.tagName === 'BUTTON' ? el.textContent : el.tagName === 'SELECT' ? (el.value && el.selectedOptions[0]?.textContent) : el.value).filter(Boolean).join(', ');
}

function fcSetFolded(part, folded) {
  const key = part.dataset.fcDetail, close = part.querySelector('[data-fc-close]');
  if (folded) { fcFolded.add(key); fcSummary(part); } else fcFolded.delete(key);
  part.classList.toggle('is-folded', folded);
  close.setAttribute('aria-expanded', String(!folded));
  close.title = folded ? 'Open' : 'Close';
  close.setAttribute('aria-label', `${close.title} ${part.querySelector('.fc-row-name').textContent}`);
}

function fcPicked(form, key, on) {
  form.querySelectorAll(`[data-fc-add="${CSS.escape(key)}"]`).forEach(b => b.setAttribute('aria-pressed', String(on)));
}

function fcPutAway(form, part) {   // an empty detail leaves the form
  const key = part.dataset.fcDetail;
  fcOpen.delete(key);
  fcFolded.delete(key);
  fcPicked(form, key, false);
  form.querySelectorAll(`[data-fc-detail="${CSS.escape(key)}"]`).forEach(p => p.classList.contains('fchip') ? p.hidden = true : p.classList.remove('is-open', 'is-folded'));
  (form.querySelector(`.fc-quick[data-fc-add="${CSS.escape(key)}"]`) || form.querySelector('[data-fc-tray]'))?.focus();
}

function fcClearChip(form, chip) {
  const control = chip.querySelector('select, input'), key = chip.dataset.fcDetail;
  control.value = control.tagName === 'SELECT' ? control.options[0].value : '';
  const same = key ? [...form.querySelectorAll(`.fchip[data-fc-detail="${CSS.escape(key)}"]`)] : [];
  const empty = key && same.every(c => { const el = c.querySelector('select, input'); return c === chip || !el.value; });
  if (empty) fcOpen.delete(key);   // before the form is told, because it may draw itself again
  control.dispatchEvent(new Event('input', {bubbles: true}));
  control.dispatchEvent(new Event('change', {bubbles: true}));
  const now = form.isConnected ? form : document.querySelector(FC_FORM);
  if (empty && chip.isConnected) fcPutAway(now, chip); else if (chip.isConnected) control.focus();
}

document.addEventListener('click', e => {
  const form = e.target.closest?.(FC_FORM);
  if (!form) return;
  const clear = e.target.closest('[data-fc-clear]');
  if (clear) { fcClearChip(form, clear.closest('.fchip')); return; }
  const fold = e.target.closest('[data-fc-close], [data-fc-unfold]');
  if (fold) {
    const part = fold.closest('.fc-fold');
    if (part.classList.contains('is-folded')) { fcSetFolded(part, false); part.querySelector('.fc-row-body :is(input, select, textarea, button)')?.focus(); }
    else if (fcHolds(part)) { fcSetFolded(part, true); part.querySelector('[data-fc-close]').focus(); }
    else fcPutAway(form, part);
    return;
  }
  const tray = e.target.closest('[data-fc-tray]');
  if (tray) { fcToggleTray(form, tray.getAttribute('aria-expanded') !== 'true'); return; }
  const pick = e.target.closest('[data-fc-add]');
  if (!pick) return;
  const key = pick.dataset.fcAdd;
  const parts = [...form.querySelectorAll(`[data-fc-detail="${CSS.escape(key)}"]`)];
  const show = pick.getAttribute('aria-pressed') !== 'true';
  if (!show && !parts.some(fcHolds)) {
    fcToggleTray(form, false);
    fcPutAway(form, parts[0]);
    return;
  }
  fcOpen.add(key);
  fcPicked(form, key, true);
  parts.filter(part => part.classList.contains('is-folded')).forEach(part => fcSetFolded(part, false));
  parts.forEach(part => part.classList.contains('fchip') ? part.hidden = false : part.classList.add('is-open'));
  fcToggleTray(form, false);
  parts[0]?.querySelector('input:not(:disabled), select:not(:disabled), textarea, button')?.focus();
  parts[0]?.scrollIntoView({block: 'nearest'});
});

for (const name of ['input', 'change']) {
  document.addEventListener(name, e => {
    if (!e.target.closest?.(FC_FORM)) return;
    const chip = e.target.closest('.fchip');
    if (chip) fcPaintChip(chip);
    if (e.target.matches('textarea.fc-brief, textarea.fc-title')) fcGrow(e.target);
  });
}

document.addEventListener('keydown', e => {
  const form = e.target.closest?.('dialog form');
  if (!form || !form.querySelector('.fc, [data-qa-fields]')) return;
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {   // save from anywhere in the form
    e.preventDefault();
    const save = form.querySelector('.modal-actions [type="submit"], .sw-sheet-foot [type="submit"]');
    if (!save.disabled) form.requestSubmit(save);
    return;
  }
  // A date being typed shows the box itself, so every digit can be seen; leaving it shows the day in words again.
  if (e.target.type === 'date' && /^[\d]$|^Arrow|^Backspace$|^Delete$/.test(e.key)) e.target.closest('.fchip')?.classList.add('is-typing');
});
document.addEventListener('focusout', e => e.target.closest?.('.fchip')?.classList.remove('is-typing'));

// Compact controls drawn straight onto a page, not in a pop-up, show their words as soon as they appear. Screens draw
// themselves in several ways, so the page is watched. Each chip is painted once; painting changes its own words.
new MutationObserver(() => document.querySelectorAll('.fc-page .fchip:not([data-painted])').forEach(chip => {
  chip.dataset.painted = '';
  fcPaintChip(chip);
})).observe(document.documentElement, {childList: true, subtree: true});
