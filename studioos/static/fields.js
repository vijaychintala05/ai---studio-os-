'use strict';
// One way to draw a create, edit or view field for a project, task or person. Labels, field types, length limits and
// option lists come from the server's field registry (form_field_defs.py), served in /api/studio-facts, so a label is
// never retyped in a screen. Dialogs keep their own layout and ids; only the field itself is drawn here.

// The registry row for a field: {label, kind, max, required, options}, or null before the studio facts have loaded.
function fieldMeta(entity, key) {
  return state.facts?.form_fields?.[entity]?.[key] || null;
}

// What people read for a field. Before the facts load it falls back to the key in words, never to a retyped label.
function fieldLabel(entity, key) {
  const meta = fieldMeta(entity, key);
  return meta ? meta.label : String(key).replace(/_id$/, '').replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());
}

// The people a task can be given to (active, not view-only): [[name, 'Name · role'], ...]. The one list every picker uses.
function peopleChoices() {
  return (state.users || []).filter(u => u.active !== false && u.role !== 'viewer').map(u => {
    const name = u.display_name || u.username;
    return [name, `${name} · ${typeof roleDisplayLabel === 'function' ? roleDisplayLabel(u.role) : String(u.role).replaceAll('_', ' ')}`];
  });
}

// The control alone (no label, no wrapper), for places that draw their own label such as the chat card editor.
// Takes the same options as fieldRow below.
function fieldControl(entity, key, o = {}) {
  const meta = fieldMeta(entity, key) || {kind: 'text'};
  const kind = o.kind || (meta.options ? 'select' : meta.kind) || 'text';   // a field with an option list is a drop-down
  const id = o.id || 'f-' + key;
  const value = o.value == null ? '' : String(o.value);
  const required = o.required ?? meta.required ?? false;
  const max = kind === 'select' ? 0 : (o.maxlength || meta.max || (kind === 'tel' ? 20 : 0));
  const attrs = ` class="form-input${o.ctrlClass ? ' ' + o.ctrlClass : ''}" id="${esc(id)}" name="${esc(o.name || key)}"` +
    (required ? ' required' : '') + (max ? ` maxlength="${Number(max)}"` : '') +
    (o.placeholder ? ` placeholder="${esc(o.placeholder)}"` : '') + (o.attrs ? ' ' + o.attrs : '');
  if (kind === 'select') {
    const choices = (o.options || meta.options || []).map(c => Array.isArray(c) ? c : [c, c]);
    const blank = o.blank === false ? '' : `<option value="">${esc(o.blank || 'Choose…')}</option>`;
    const seen = choices.some(([v]) => String(v) === value);
    const extra = value && !seen ? `<option value="${esc(value)}" selected>${esc(value)}</option>` : '';
    return `<select${attrs}>${blank}${extra}${choices.map(([v, t]) => `<option value="${esc(v)}"${String(v) === value ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select>`;
  }
  if (kind === 'textarea') return `<textarea${attrs} rows="${Number(o.rows || 3)}">${esc(value)}</textarea>`;
  const type = ['date', 'email', 'tel', 'number', 'password'].includes(kind) ? kind : 'text';
  return `<input${attrs} type="${type}" value="${esc(value)}">`;
}

// A field as a labelled control in the shared `.field` layout.
// entity: 'project' | 'task' | 'person'; key: the registry key. Options (all optional):
//   mode      'create' (default) and 'edit' draw a control; 'view' draws the value as read-only text
//   value     the current value
//   id, name  the control's id and name (defaults f-<key>, <key>)
//   required  overrides the registry's default; placeholder, maxlength, rows, ctrlClass (an extra class on the control)
//   label     overrides the registry label (use only where a screen truly needs other words); hint is added after it
//   kind      overrides the registry kind (for example 'select' with options)
//   options   [value, ...] or [[value, text], ...] for a select; blank is the text of the empty choice (false for none)
//   chip      draw it as a chip of a compact form instead: {icon, kind, prefix, ...} (see fieldChip)
//   attrs     extra attributes for the control, as trusted markup (data-... hooks); after, markup shown under the control
function fieldRow(entity, key, o = {}) {
  const meta = fieldMeta(entity, key) || {kind: 'text'};
  const label = (o.label || fieldLabel(entity, key)) + (o.hint ? ' ' + o.hint : '');
  const id = o.id || 'f-' + key;
  if (o.mode === 'view') {
    const value = o.value == null ? '' : String(o.value);
    return `<div class="field field-view"><span class="field-view-label muted">${esc(label)}</span> <span class="field-view-value">${value ? esc(value) : '—'}</span></div>`;
  }
  const required = o.required ?? meta.required ?? false;
  const star = required ? ' <span class="req-star">*</span>' : '';
  if (o.chip) return fieldChip({id, label: esc(label) + star, control: fieldControl(entity, key, o) + (o.after || ''), ...o.chip});
  return `<div class="field"><label for="${esc(id)}">${esc(label)}${star}</label>${fieldControl(entity, key, o)}${o.after || ''}</div>`;
}

/* ---- Compact creation forms (New task, New project) ----
   One line of small controls instead of a page of boxes. Each one is the real drop-down, date box or text box: the
   words on top are painted from its value by compactform.js. A dashed edge means nothing is chosen yet. Everything
   less common waits in the "Add detail" tray, and shows by itself once it holds a value or the owner requires it. */

const fcOpen = new Set();     // details the person has added to the form that is open
const fcFolded = new Set();   // details that hold something and are folded to one line

function fcIcon(name) {
  return typeof icon === 'function' ? icon(name, 16) : '';
}

// o: id, label (trusted markup, may carry the star), icon, kind ('select' | 'date' | 'text'), control (trusted markup),
//    prefix (keep the label beside the chosen value), tone (a class), unit (shown after a typed value),
//    detail + shown (this control belongs to the Add detail tray), clear (it can be emptied with a cross),
//    mark (trusted markup shown in place of the icon), due (painted in the board's due-date colours).
function fieldChip(o) {
  const away = o.detail && !o.shown && !fcOpen.has(o.detail);
  return `<div class="fchip${o.tone ? ' ' + o.tone : ''}" data-chip="${o.kind || 'select'}"${o.prefix ? ' data-prefix' : ''}${o.detail ? ` data-fc-detail="${esc(o.detail)}"` : ''}${o.detail && o.shown ? ' data-used' : ''}${o.due ? ' data-due' : ''}${away ? ' hidden' : ''}>
    ${o.mark ? `<span class="fchip-icon">${o.mark}</span>` : o.icon ? `<span class="fchip-icon">${fcIcon(o.icon)}</span>` : '<span class="fchip-dot" aria-hidden="true"></span>'}
    <label class="fchip-name" for="${esc(o.id)}">${o.label}</label><span class="fchip-value" aria-hidden="true"></span>${o.control}${o.unit ? `<span class="fchip-unit" aria-hidden="true">${esc(o.unit)}</span>` : ''}
    ${o.detail || o.clear ? `<button type="button" class="fchip-x" data-fc-clear aria-label="Clear ${o.label.replace(/<[^>]*>|\s*\*/g, '')}"></button>` : ''}
  </div>`;
}

// A detail that needs more than one control: a labelled row that unfolds under the chips. Its button puts it away:
// an empty detail goes back to the tray, one that holds something folds to a single line (o.sum) and loses nothing.
// o.keep: the owner requires it, so it stays open.
function fcFold(key, label, html, used = false, o = {}) {
  const folded = used && !o.keep && fcFolded.has(key);
  return `<div class="fc-fold${used || fcOpen.has(key) ? ' is-open' : ''}${folded ? ' is-folded' : ''}" data-fc-detail="${esc(key)}"${used ? ' data-used' : ''}><div class="fc-fold-in">
    <div class="fc-row"><span class="fc-row-name">${esc(label)}</span><div class="fc-row-body">${html}</div>
      ${o.keep ? '' : `<button type="button" class="fc-row-sum" data-fc-unfold>${esc(o.sum || '')}</button>
      <button type="button" class="fc-close" data-fc-close aria-expanded="${!folded}" aria-label="${folded ? 'Open' : 'Close'} ${esc(label)}" title="${folded ? 'Open' : 'Close'}"></button>`}</div></div></div>`;
}

// items: [key, label, icon, used]
function fcTray(items) {
  return `<div class="fc-fold fc-tray" id="fcTray"><div class="fc-fold-in"><div class="fc-tray-in" role="group" aria-label="Details to add">${items.map(([key, label, ic, used]) =>
    `<button type="button" class="fc-pick" data-fc-add="${esc(key)}" aria-pressed="${Boolean(used || fcOpen.has(key))}">${fcIcon(ic)}<span>${esc(label)}</span></button>`).join('')}</div></div></div>`;
}

// The details people add most sit beside "Add detail", one tap away.
function fcQuick(items) {
  return items.map(([key, label, ic, used]) => `<button type="button" class="fc-add fc-quick" data-fc-add="${esc(key)}" aria-pressed="${Boolean(used || fcOpen.has(key))}">${fcIcon(ic)}<span>${esc(label)}</span></button>`).join('');
}

function fcTrayButton() {
  return `<button type="button" class="fc-add" data-fc-tray aria-expanded="false" aria-controls="fcTray">${fcIcon('plus')}<span>Add detail</span></button>`;
}

// The one thing every form is about, written large at the top with its star. attrs carries name, id and limits.
function fcLead(id, label, attrs, o = {}) {
  return `<label class="sr-only" for="${id}">${esc(label)}</label>
    <div class="fc-name${o.cls ? ' ' + o.cls : ''}">${o.before || ''}${o.tag === 'textarea'
      ? `<textarea class="form-input fc-title" id="${id}" ${attrs} rows="1" placeholder="${esc(o.placeholder || label)}">${esc(o.value || '')}</textarea>`
      : `<input class="form-input fc-title" id="${id}" ${attrs} type="text" autocomplete="off" placeholder="${esc(o.placeholder || label)}" value="${esc(o.value || '')}">`}<span class="req-star" aria-hidden="true">*</span></div>`;
}

function fcSwitch(label, on, attrs = '') {
  return `<button type="button" class="fc-switch" role="switch" aria-checked="${Boolean(on)}" ${attrs}><span>${esc(label)}</span><span class="fc-track" aria-hidden="true"></span></button>`;
}
