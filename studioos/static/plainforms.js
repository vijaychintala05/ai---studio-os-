'use strict';
/* Ordinary forms for the two edits that used to show raw code: a change request whose details are nested (imported rows,
   a record's own fields) and a proposed design for a new kind of record. Each form is a "plan": a list of boxes, each
   knowing where its value belongs. Saving copies the original and puts the typed values back in place, so anything not
   shown stays as it was. Strict CSP: no inline styles or handlers. Loaded after app.js. */

const pfWords = key => String(key).replace(/_paise$/, '').replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());

function pfSaved(value) {
  if (value === null || value === undefined || value === '') return '—';
  if (Array.isArray(value)) return value.length ? value.length + ' saved' : 'None';
  if (typeof value === 'object') return Object.keys(value).length ? 'Saved details' : 'None';
  return String(value);
}

/* Every value inside a proposed change, however deep, as one box each. A row of a list can be removed. */
function nestedPlan(data) {
  const rows = [];
  let n = 0;
  const walk = (value, path, label, name) => {
    const container = value !== null && typeof value === 'object';
    if (IMMUTABLE_ITEM_KEYS.has(name) || (container && !Object.keys(value).length)) {
      rows.push({kind: 'readonly', label, display: pfSaved(value)});
      return;
    }
    if (!container) {
      const type = typeof value === 'boolean' ? 'boolean' : typeof value === 'number' ? (String(name).endsWith('_paise') ? 'amount' : 'number') : 'text';
      rows.push({key: 'pf' + (n++), path, kind: type, value, label});
      return;
    }
    if (Array.isArray(value)) {
      value.forEach((entry, i) => {
        const title = label + ' ' + (i + 1);
        rows.push({kind: 'open', label: title, removeKey: 'pf' + (n++), path: [...path, i]});
        walk(entry, [...path, i], entry !== null && typeof entry === 'object' ? '' : 'Value', name);
        rows.push({kind: 'close'});
      });
      return;
    }
    if (label) rows.push({kind: 'open', label});
    for (const [key, inner] of Object.entries(value)) walk(inner, [...path, key], pfWords(key), key);
    if (label) rows.push({kind: 'close'});
  };
  walk(data || {}, [], '', '');
  rows.nested = true;
  rows.data = data || {};
  return rows;
}

/* Money typed as a sentence, edited in rupees with its accounts by name. The server sends the boxes (entry_fields); a box
   whose value the sentence did not give starts empty. */
function typedEntryPlan(item) {
  const data = JSON.parse(JSON.stringify(item.after || {}));
  data.slots = data.slots || {};
  data.accounts = data.accounts || {};
  const rows = item.entry_fields.map((f, i) => {
    const row = {key: 'pf' + i, path: f.key.split('.'), label: f.label, value: f.raw ?? null};
    if (f.key === 'project_id') {
      const choices = (state.projects || []).map(p => ({value: Number(p.id), label: p.name}));
      return {...row, kind: 'pick', choices: [{value: null, label: 'Office (no project)'}, ...choices]};
    }
    if (f.type === 'choice') return {...row, kind: 'pick', choices: f.raw == null ? [{value: null, label: 'Choose…'}, ...f.choices] : f.choices};
    if (f.type === 'money') return {...row, kind: 'amount', optional: f.raw == null};
    if (f.type === 'decimal') return {...row, kind: 'number', optional: true};
    return {...row, kind: f.type === 'date' ? 'day' : 'text'};
  });
  rows.nested = true;
  rows.data = data;
  rows.finish = after => {
    for (const group of ['slots', 'accounts']) for (const [key, value] of Object.entries(after[group])) if (value === null) delete after[group][key];
    return after;
  };
  return rows;
}

function pfPick(f) {
  const known = f.choices.some(c => String(c.value) === String(f.value));
  const choices = known || f.value == null ? f.choices : [{value: f.value, label: 'The account chosen now'}, ...f.choices];
  return pfSelect(f, choices.map(c => [c.value ?? '', c.label]), f.value ?? '');
}

function pfSelect(f, choices, chosen) {
  return `<div class="field"><label for="${esc(f.key)}">${esc(f.label)}</label><select class="form-input" id="${esc(f.key)}" name="${esc(f.key)}">` +
    choices.map(([value, text]) => `<option value="${esc(value)}"${String(value) === String(chosen) ? ' selected' : ''}>${esc(text)}</option>`).join('') + '</select></div>';
}

function pfInput(f, shown, attrs = 'type="text"', note = '') {
  return `<div class="field"><label for="${esc(f.key)}">${esc(f.label)}</label><input class="form-input" id="${esc(f.key)}" name="${esc(f.key)}" ${attrs} value="${esc(shown)}">${note}</div>`;
}

function nestedMarkup(plan) {
  return plan.map(f => {
    if (f.kind === 'close') return '</fieldset>';
    if (f.kind === 'open') {
      return `<fieldset class="pf-group"><legend>${esc(f.label)}</legend>` +
        (f.removeKey ? `<label class="pf-remove"><input type="checkbox" name="${esc(f.removeKey)}" value="yes"> Remove this one</label>` : '');
    }
    if (f.kind === 'note') return `<p class="muted">${esc(f.label)}</p>`;
    if (f.kind === 'readonly') return `<div class="field"><label>${esc(f.label)}</label><div class="muted">${esc(f.display)} (cannot be changed here)</div></div>`;
    if (f.kind === 'boolean') return pfSelect(f, [['true', 'Yes'], ['false', 'No']], f.value);
    if (f.kind === 'choice') return pfSelect(f, f.choices.map(c => [c, pfWords(c)]), f.value);
    if (f.kind === 'pick') return pfPick(f);
    if (f.kind === 'day') return pfInput(f, f.value ?? '', 'type="date"');
    if (f.kind === 'amount') return pfInput({...f, label: f.label + ' (₹)'}, f.value === null ? '' : String(f.value / 100), 'type="text" inputmode="decimal"');
    if (f.kind === 'number') return pfInput(f, f.value ?? '', 'type="text" inputmode="decimal"');
    if (f.kind === 'list') return pfInput(f, (f.value || []).join(', '), 'type="text"', '<small class="muted">Separate with commas.</small>');
    const text = f.value ?? '';
    if (/\n/.test(text) || String(text).length > 80) {
      return `<div class="field"><label for="${esc(f.key)}">${esc(f.label)}</label><textarea class="form-input" rows="4" id="${esc(f.key)}" name="${esc(f.key)}">${esc(text)}</textarea></div>`;
    }
    return pfInput(f, text);
  }).join('');
}

function pfRead(f, raw) {
  const text = String(raw ?? '').replace(/\r\n/g, '\n');
  if (f.kind === 'boolean') return text === 'true';
  if (f.kind === 'list') {
    const items = text.split(',').map(part => part.trim()).filter(Boolean);
    return items.length ? items : (f.value === null ? null : []);
  }
  if (f.kind === 'pick') {
    if (text === String(f.value ?? '')) return f.value;
    return (f.choices.find(c => String(c.value ?? '') === text) || {value: null}).value;
  }
  if (f.kind === 'amount') {
    if (f.optional && !text.trim()) return null;
    const paise = rupeesToPaise(text);
    if (paise === null) throw new Error(f.label + ': enter rupees with up to two decimal places, such as 999.50.');
    return paise;
  }
  if (f.kind === 'number') {
    if (!text.trim()) {
      if (f.optional) return null;
      throw new Error(f.label + ': enter a number.');
    }
    const value = Number(text.trim());
    if (!Number.isFinite(value)) throw new Error(f.label + ': enter a number.');
    return value;
  }
  return f.value === null && !text ? null : text;
}

/* The original with the typed values put back, then any row marked for removal taken out (last row first). */
function collectNested(plan, values) {
  const after = JSON.parse(JSON.stringify(plan.data));
  const at = path => path.reduce((node, step) => node[step], after);
  for (const f of plan) {
    if (f.path && f.key) at(f.path.slice(0, -1))[f.path[f.path.length - 1]] = pfRead(f, values[f.key]);
  }
  const removed = plan.filter(f => f.removeKey && values[f.removeKey]).map(f => f.path);
  for (const path of removed.reverse()) at(path.slice(0, -1)).splice(path[path.length - 1], 1);
  return plan.finish ? plan.finish(after) : after;
}

const PF_FIELD_TYPES = ['text', 'integer', 'decimal', 'date', 'boolean', 'timestamp', 'jsonb'];
const PF_ROLES = ['admin', 'manager', 'member', 'site', 'viewer'];

/* The parts of a proposed design a person may change. Field names and when a field is required stay as they are: the
   server takes those only through a separate request with an impact plan. */
function designPlan(design) {
  const rows = [];
  let n = 0;
  const box = (path, kind, value, label, extra = {}) => rows.push({key: 'pf' + (n++), path, kind, value, label, ...extra});
  box(['table_name'], 'text', design.table_name, 'Short name (small letters and _ only)');
  box(['description'], 'text', design.description ?? null, 'What this kind of record is');
  box(['purpose'], 'text', design.purpose ?? null, 'What it will be used for');
  box(['record_unit'], 'text', design.record_unit ?? null, 'What one record stands for');
  const standard = (design.fields || []).filter(f => f.universal);
  if (standard.length) rows.push({kind: 'note', label: `${standard.length} standard fields (number, dates, project, status and so on) are added to every kind of record and cannot be changed.`});
  (design.fields || []).forEach((field, i) => {
    if (field.universal) return;
    const at = ['fields', i];
    rows.push({kind: 'open', label: 'Field: ' + pfWords(field.name), removeKey: 'pf' + (n++), path: at});
    box([...at, 'description'], 'text', field.description, 'Description');
    box([...at, 'meaning'], 'text', field.meaning, 'What it means');
    box([...at, 'type'], 'choice', field.type, 'Kind of value', {choices: PF_FIELD_TYPES});
    box([...at, 'allowed_values'], 'list', field.allowed_values ?? null, 'Allowed choices (leave empty for any)');
    if (field.type === 'integer' || field.type === 'decimal') {
      box([...at, 'min'], 'number', field.min ?? null, 'Smallest allowed', {optional: true});
      box([...at, 'max'], 'number', field.max ?? null, 'Largest allowed', {optional: true});
    }
    box([...at, 'unique'], 'boolean', field.unique, 'Must be different on every record');
    box([...at, 'change_requires_approval'], 'boolean', field.change_requires_approval, 'Changing it needs approval');
    const roles = [...new Set([...PF_ROLES, ...(field.editable_roles || [])])];
    box([...at, 'editable_roles'], 'list', field.editable_roles, `Who may edit it (${roles.join(', ')})`);
    rows.push({kind: 'close'});
  });
  rows.nested = true;
  rows.data = design;
  // The field list is repeated in the design's dictionary and examples, so they follow the fields.
  rows.finish = after => {
    const names = new Set(after.fields.map(f => f.name));
    after.dictionary = after.fields.map(f => ({...(design.dictionary || []).find(entry => entry.field === f.name), field: f.name, type: f.type,
      description: f.description, required_level: f.required_level, editable_roles: f.editable_roles, change_requires_approval: f.change_requires_approval}));
    after.sample_records = (after.sample_records || []).map(row => Object.fromEntries(Object.entries(row).filter(([key]) => names.has(key))));
    return after;
  };
  return rows;
}

function openDesignEditor(holding) {
  const plan = designPlan(holding.proposal || {});
  const dialog = $('entryDialog');
  dialog.classList.remove('tp-dialog', 'pp-dialog');
  dialog.dataset.type = 'new-type-design';
  state.designEdit = {id: holding.id, plan};
  $('modalTitle').textContent = 'Edit the proposed design';
  $('modalFields').innerHTML = `<div class="form-grid">${nestedMarkup(plan)}</div><p class="notice fail" id="ticketEditError" role="alert" tabindex="-1" hidden></p><p class="muted">Approval still records the design only.</p>`;
  $('saveEntry').textContent = 'Save changes';
  $('saveEntry').disabled = false;
  dialog.showModal();
}

async function saveDesignEdit(values) {
  const button = $('saveEntry'), error = $('ticketEditError'), edit = state.designEdit;
  if (button.disabled) return;
  error.hidden = true;
  try {
    const design = collectNested(edit.plan, values);
    button.disabled = true;
    await api(`/api/new-types/${Number(edit.id)}/proposal`, {method: 'PATCH', body: JSON.stringify({design, recompile: true})});
    $('entryDialog').close();
    state.newTypes = await api('/api/new-types/inbox');
    state.newTypeDetail = await api('/api/new-types/' + Number(edit.id));
    render();
    notify('Design saved.');
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
    error.focus();
  } finally {
    button.disabled = false;
  }
}
