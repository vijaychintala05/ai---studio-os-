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
    return [name, `${name} · ${String(u.role).replaceAll('_', ' ')}`];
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
  return `<div class="field"><label for="${esc(id)}">${esc(label)}${star}</label>${fieldControl(entity, key, o)}${o.after || ''}</div>`;
}
