'use strict';
/* Ordinary forms for the Custom record types screen: a formula, a document, a saved view, a reminder rule extra fields, a new record type and a link between records.
   They replace the pop-ups that asked for program text. Each one sends a change request; nothing is saved before it is approved. */

let uBuilder = null;   // {kind, document} while one of the forms is open

const UB_NUMERIC = ['integer', 'decimal', 'money', 'quantity'];
const UB_TITLES = {'new-calculation': 'New formula', 'new-document': 'New document', 'revise-document': 'Change this document', 'new-view': 'New saved view',
  'new-workflow': 'New reminder', 'extend-type': 'Add optional fields', 'new-type': 'New record type', 'link-record': 'Link this record'};
const UB_OPS = [['mul', 'multiplied by'], ['add', 'plus'], ['sub', 'minus'], ['div', 'divided by'], ['min', 'the smaller of the two'], ['max', 'the larger of the two']];
const UB_FIELD_TYPES = [['text', 'Words'], ['integer', 'Whole number'], ['decimal', 'Number with decimals'], ['money', 'Amount in ₹'], ['quantity', 'Quantity with a unit'], ['date', 'Date'],
  ['boolean', 'Yes or no'], ['enum', 'Choose from a list'], ['system.user', 'Staff member'], ['system.project', 'Project'], ['system.client', 'Client'], ['system.supplier', 'Supplier']];
const UB_ROWS = 4;

const ubFields = () => (uSelected?.ui_form?.fields || []);
const ubText = (label, name, value = '', attrs = '') => fieldRow('builder', name, {id: 'ub-' + name, label, value, attrs: attrs.replace(/\brequired ?/, ''), required: /\brequired\b/.test(attrs)});
const ubSelect = (label, name, options, o = {}) => fieldRow('builder', name, {id: 'ub-' + name, label, kind: 'select', blank: false, options, ...o});
const ubTicks = (legend, name, list, chosen) => `<fieldset class="field"><legend>${esc(legend)}</legend>${list.map(([v, l]) =>
  `<label class="checkbox-row"><input type="checkbox" name="${esc(name)}" value="${esc(v)}"${chosen.includes(v) ? ' checked' : ''}> <span>${esc(l)}</span></label>`).join('')}</fieldset>`;

function ubCalculations(typeKey) {
  return uCalculations.filter(c => c.type_key === typeKey).map(c => [c.key, c.title]);
}

function ubDocumentFields(d, fields, calcs) {
  const brand = d.branding || {};
  return ubText('Document name', 'title', d.title, 'required minlength="2" maxlength="120"') +
    ubTicks('What each line shows (1 to 12)', 'columns', fields.concat(calcs), d.columns || []) +
    (calcs.length ? ubSelect('Total at the bottom', 'total', calcs, {blank: 'No total', value: d.total_calculation}) : '') +
    ubText('Company name on it', 'company', brand.company || '', 'maxlength="300"') + ubText('Address on it', 'address', brand.address || '', 'maxlength="300"') +
    ubText('Line at the foot', 'footer', brand.footer || '', 'maxlength="300"');
}

function ubBody(b) {
  const fields = ubFields().map(f => [f.key, f.label]);
  if (b.kind === 'new-calculation') {
    const nums = ubFields().filter(f => UB_NUMERIC.includes(f.primitive)).map(f => [f.key, f.label]);
    return ubText('Name', 'title', '', 'required minlength="2" maxlength="120" placeholder="Line total"') + ubSelect('Take', 'left', nums, {required: true}) + ubSelect('Then', 'op', UB_OPS) +
      ubSelect('With', 'right', nums.concat([['', 'A fixed number…']]), {value: nums[0][0]}) + ubText('Fixed number, if you chose that', 'constant', '', 'inputmode="decimal" placeholder="1.18"') +
      ubSelect('The answer is', 'output', [['decimal', 'A number'], ['money', 'An amount in ₹']]);
  }
  if (b.kind === 'new-document') {
    return ubText('Document name', 'title', '', 'required minlength="2" maxlength="120" placeholder="Site inspection report"') +
      fieldRow('builder', 'request', {id: 'ub-request', label: 'What is it for?', kind: 'textarea', required: true, maxlength: 2000, attrs: 'minlength="12"'}) +
      ubTicks('What each line shows (1 to 12)', 'columns', fields.concat(ubCalculations(uSelected.key)), fields.slice(0, 8).map(f => f[0]));
  }
  if (b.kind === 'revise-document') {
    const d = b.document.definition, known = b.document.fields;
    return ubDocumentFields(d, known, ubCalculations(d.type_key));
  }
  if (b.kind === 'new-view') {
    return ubText('Name', 'title', '', 'required minlength="2" maxlength="120"') + ubTicks('Columns to show', 'columns', fields, fields.slice(0, 3).map(f => f[0])) +
      ubSelect('Only records where (optional)', 'filter_field', ubFields().filter(f => ['text', 'integer', 'decimal', 'date', 'enum'].includes(f.primitive)).map(f => [f.key, f.label]), {blank: 'Show every record'}) +
      ubSelect('Is', 'filter_op', [['eq', 'exactly'], ['contains', 'containing (words only)'], ['gte', 'on or after, or at least'], ['lte', 'on or before, or at most']]) + ubText('This value', 'filter_value', '', 'placeholder="Dates like 2026-12-31"');
  }
  if (b.kind === 'new-workflow') {
    return ubText('Name', 'title', '', 'required minlength="2" maxlength="50" placeholder="Check new records"') + ubSelect('When', 'event', [['record_created', 'A new record is approved'], ['record_updated', 'A record is changed'], ['daily', 'Checked once a day']]) +
      ubText('Message', 'message', '', 'required minlength="5" maxlength="400" placeholder="Review this record"') +
      ubSelect('Only when this field', 'filter_field', ubFields().map(f => [f.key, f.label]), {blank: 'Any record'}) +
      ubSelect('Is', 'filter_op', [['eq', 'exactly'], ['ne', 'anything but'], ['before_today', 'a date already past'], ['empty', 'left empty'], ['not_empty', 'filled in']]) + ubText('This value', 'filter_value') +
      ubText('Also prepare this task for approval (optional)', 'task_title', '', 'maxlength="200" placeholder="Follow up"') +
      ubText('Task due in how many days', 'task_days', '3', 'inputmode="numeric"') +
      '<p class="muted">A task needs “Checked once a day”, a field to test, and a record that belongs to a project. It waits in Change requests until approved.</p>';
  }
  if (b.kind === 'link-record') {
    return ubSelect('Kind of link', 'relation', b.relations.map(x => [x.key, ubRelationName(x)]), {id: 'uLinkRelation', required: true}) +
      ubSelect('Link it to', 'target', b.targets.map(t => [t.id, t.label]), {blank: 'Choose…', required: true});
  }
  if (b.kind === 'new-type') {
    return ubText('Name', 'title', '', 'required minlength="2" maxlength="120" placeholder="Equipment"') + ubFieldRows(8, true);
  }
  return ubFieldRows(UB_ROWS, false);
}

const ubRelationName = x => `${String(x.key).replace(/_/g, ' ')} (${String(x.target_type).replace(/^system\./, '').replace(/_/g, ' ')})`;

function ubFieldRows(count, mayRequire) {
  return Array.from({length: count}, (_, i) => `<fieldset class="field"><legend>Field ${i + 1}${i ? ' (optional)' : ''}</legend>` + ubText('Name', 'field_name_' + i, '', `maxlength="60"${i ? '' : ' required'}`) +
    ubSelect('Holds', 'field_type_' + i, UB_FIELD_TYPES) + ubText('Choices or units, separated by commas', 'field_list_' + i, '', 'placeholder="Only for a list or a quantity"') +
    (mayRequire ? `<label class="checkbox-row"><input type="checkbox" name="field_must_${i}"> <span>Must be filled in</span></label>` : '') + '</fieldset>').join('');
}

function uBuilderHtml() {
  if (!uBuilder) return '';
  return `<section class="panel section-gap" id="uBuilderPanel"><div class="panel-head"><div><div class="panel-title">${esc(UB_TITLES[uBuilder.kind])}</div><div class="panel-sub">Sends a change request. Nothing changes until it is approved.</div></div>` +
    `<button type="button" class="btn btn-secondary btn-sm" data-u="close-builder">Close</button></div><div class="panel-body"><form id="uBuilderForm" class="g-form">${ubBody(uBuilder)}<div><button type="submit" class="btn btn-primary">Send for approval</button></div></form></div></section>`;
}

// What a record can be linked to. The server lists only what this person may see.
async function ubLoadTargets(b, relation) {
  const target = b.relations.find(x => x.key === relation).target_type;
  b.targets = await api('/api/graph/targets/' + encodeURIComponent(target));
}

async function uOpenBuilder(kind, docKey) {
  if (!['revise-document', 'new-type'].includes(kind) && !uSelected) throw new Error('Choose a record type first.');
  if (kind === 'new-calculation' && !ubFields().some(f => UB_NUMERIC.includes(f.primitive))) throw new Error('This record type has no number to calculate with.');
  if (['new-document', 'revise-document'].includes(kind)) uCalculations = await api('/api/universal/calculations');
  let doc = null;
  if (kind === 'revise-document') {
    doc = await api('/api/universal/documents/' + encodeURIComponent(docKey) + '/definition');
    const type = await api('/api/universal/types/' + encodeURIComponent(doc.definition.type_key));
    doc.fields = type.ui_form.fields.map(f => [f.key, f.label]);
  }
  const next = {kind, document: doc};
  if (kind === 'link-record') {
    next.recordId = docKey;
    next.relations = uRelations.filter(x => x.source_type === uSelected.key && x.status === 'active');
    if (!next.relations.length) throw new Error('This record type has no links set up yet.');
    await ubLoadTargets(next, next.relations[0].key);
  }
  uBuilder = next;
  uNotice = '';
  render();
  document.getElementById('uBuilderPanel')?.scrollIntoView({block: 'start'});
}

/* What the filled form asks for: {kind, data, evidence}. Throws a plain sentence when something is missing. */
function uBuilderRequest(b, get, all) {
  const say = n => String(get(n) || '').trim(), title = say('title');
  if (b.kind === 'new-calculation') {
    const right = say('right') ? {field: say('right')} : {constant: say('constant').replace(/,/g, '')};
    if (right.constant !== undefined && !/^-?\d+(\.\d+)?$/.test(right.constant)) throw new Error('Enter the fixed number, like 1.18.');
    const money = say('output') === 'money';
    return {kind: 'metadata_calculation', evidence: 'Formula set up on the Custom record types screen',
      data: {key: plainKey(title, 'formula'), type_key: uSelected.key, title, expression: {op: say('op'), args: [{field: say('left')}, right]}, output: money ? 'money' : 'decimal', currency: money ? 'INR' : null}};
  }
  if (b.kind === 'new-view') {
    const columns = all('columns');
    if (!columns.length || columns.length > 18) throw new Error('Tick 1 to 18 columns.');
    const field = ubFields().find(f => f.key === say('filter_field')), value = say('filter_value');
    if (field && !value) throw new Error('Enter the value to look for.');
    if (field && field.primitive === 'integer' && !/^-?\d+$/.test(value)) throw new Error('Enter a whole number to look for.');
    return {kind: 'metadata_view', evidence: 'Saved view set up on the Custom record types screen',
      data: {key: plainKey(title, 'view'), type_key: uSelected.key, title, columns, filters: field ? [{field: field.key, op: say('filter_op'), value: field.primitive === 'integer' ? Number(value) : value}] : []}};
  }
  if (b.kind === 'new-workflow') {
    const field = ubFields().find(f => f.key === say('filter_field')), op = say('filter_op') || 'eq', task = say('task_title');
    let condition = null;
    if (field) {
      condition = {field: field.key, op};
      if (!['before_today', 'empty', 'not_empty'].includes(op)) {
        const value = say('filter_value');
        if (!value) throw new Error('Enter the value to look for.');
        condition.value = field.primitive === 'boolean' ? /^(yes|true)$/i.test(value) : value;
      }
    }
    let action = 'notify';
    if (task) {
      const days = say('task_days') || '3';
      if (say('event') !== 'daily') throw new Error('A task can be prepared only by a rule checked once a day.');
      if (!condition) throw new Error('Choose a field to test, so the rule does not make a task for every record.');
      if (!/^\d{1,2}$/.test(days) || Number(days) > 60) throw new Error('Enter the days as a number from 0 to 60.');
      action = {propose: 'open_task', title: task, due_in_days: Number(days)};
    }
    return {kind: 'metadata_workflow', evidence: 'Reminder set up on the Custom record types screen',
      data: {key: plainKey(title, 'reminder'), type_key: uSelected.key, event: say('event'), condition, message: say('message'), action}};
  }
  if (b.kind === 'link-record') {
    if (!say('target')) throw new Error('Choose what to link it to.');
    return {kind: 'metadata_edge', evidence: 'Link made on the Custom record types screen', data: {relation_key: say('relation'), source_id: b.recordId, target_id: Number(say('target'))}};
  }
  if (['extend-type', 'new-type'].includes(b.kind)) {
    const fields = [];
    for (let i = 0; i < 8; i++) {
      const name = say('field_name_' + i), type = say('field_type_' + i), list = say('field_list_' + i).split(',').map(x => x.trim()).filter(Boolean);
      if (!name) continue;
      if (['enum', 'quantity'].includes(type) && !list.length) throw new Error(`Enter the ${type === 'enum' ? 'choices' : 'units'} for “${name}”, separated by commas.`);
      const spec = {name: plainFieldKey(name), type: type.startsWith('system.') ? 'reference' : type, meaning: name, required: b.kind === 'new-type' && say('field_must_' + i) === 'on'};
      if (type.startsWith('system.')) spec.target = type;
      if (type === 'enum') spec.options = list;
      if (type === 'quantity') spec.units = list;
      fields.push(spec);
    }
    if (!fields.length) throw new Error('Name at least one field.');
    if (b.kind === 'new-type') return {kind: 'metadata_type', evidence: 'Record type set up on the Custom record types screen', data: {key: plainFieldKey(title), title, fields}};
    return {kind: 'metadata_type_extend', evidence: 'Fields added on the Custom record types screen', data: {type_key: uSelected.key, fields}};
  }
  const columns = all('columns');
  if (!columns.length || columns.length > 12) throw new Error('Tick 1 to 12 things to show.');
  if (b.kind === 'revise-document') {
    const was = b.document.definition, definition = {...was, title, columns, total_calculation: say('total') || null};
    delete definition.version;                                    // everything the form does not show stays as it was
    const branding = {...(was.branding || {})};
    ['company', 'address', 'footer'].forEach(k => { if (say(k)) branding[k] = say(k); else delete branding[k]; });
    if (Object.keys(branding).length) definition.branding = branding; else delete definition.branding;
    return {kind: 'metadata_document_revision', evidence: 'Document changed on the Custom record types screen', data: {template_key: b.document.key, expected_version: b.document.version, definition}};
  }
  return {kind: 'metadata_document', evidence: 'Document asked for: ' + say('request').slice(0, 2000), columns, request: say('request'), key: plainKey(title, 'document'), title};
}

document.addEventListener('submit', async e => {
  if (e.target.id !== 'uBuilderForm') return;
  e.preventDefault();
  const form = new FormData(e.target), btn = e.target.querySelector('button[type="submit"]');
  if (btn.disabled) return;
  try {
    const ask = uBuilderRequest(uBuilder, n => form.get(n), n => form.getAll(n).map(String));
    btn.disabled = true;
    if (ask.kind === 'metadata_document') {
      const advice = await api('/api/universal/documents/suggest', {method: 'POST', body: JSON.stringify({type_key: uSelected.key, key: ask.key, title: ask.title, request_text: ask.request, provider: 'demo'})});
      ask.data = {...advice.template, columns: ask.columns};   // the person's own ticks win
    }
    const r = await api('/api/universal/proposals', {method: 'POST', body: JSON.stringify({kind: ask.kind, data: ask.data, evidence: ask.evidence})});
    uBuilder = null;
    uNotice = `Change request #${r.ticket_id} is waiting for approval.`;
    render();
  } catch (err) { btn.disabled = false; notify(err.message, true); }
});

document.addEventListener('change', async e => {
  if (e.target.id !== 'uLinkRelation' || !uBuilder) return;
  const b = uBuilder, relation = e.target.value;
  try {
    await ubLoadTargets(b, relation);
    if (uBuilder !== b) return;
    render();
    const again = document.getElementById('uLinkRelation');
    if (again) again.value = relation;
  } catch (err) { notify(err.message, true); }
});

// A test on a field with fixed choices offers those choices, so nobody types one from memory.
document.addEventListener('change', e => {
  if (e.target.name !== 'filter_field' || !e.target.closest('#uBuilderForm')) return;
  const field = ubFields().find(f => f.key === e.target.value), box = document.querySelector('#uBuilderForm [name="filter_value"]');
  if (!box) return;
  const choices = field?.primitive === 'enum' ? field.options : field?.primitive === 'boolean' ? ['Yes', 'No'] : null;
  const next = document.createElement(choices ? 'select' : 'input');
  next.className = 'form-input'; next.name = 'filter_value'; next.id = box.id;
  if (choices) for (const c of ['', ...choices]) next.add(new Option(c || 'Choose…', c));
  box.replaceWith(next);
});
