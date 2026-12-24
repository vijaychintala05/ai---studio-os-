"""Walk round 1: the task and project edit panels show and save what the create panels do (fictional data only).

The owner's complaint was "creation and editing are not matching": edit panels dropped fields, used other labels, or
quietly changed values. Each test below pins one of those gaps shut.
"""
import json
import pathlib
import shutil
import subprocess

import pytest
from sqlalchemy import select

from .conftest import approved_form, write
from studioos.db import CustomFieldValue, Party, Project, SessionLocal, Task

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _fn(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


def _node(script):
    result = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def _approve(client, ticket_id):
    saved = write(client, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount']})
    assert saved.status_code == 200, saved.text
    return saved.json()


def _add_field(admin, message):
    reply = write(admin, 'post', '/api/chat', {'message': message})
    assert reply.status_code == 200, reply.text
    assert reply.json()['preview']['items'][0]['item_type'] == 'field_rule_change'
    _approve(admin, reply.json()['ticket_id'])


def _project(admin, name='Fictional Lotus Villa', **extra):
    made = approved_form(admin, 'post', '/api/projects', {'name': name, **extra})
    assert made.status_code == 200, made.text
    return made.json()['id']


def _propose(admin, kind, data):
    r = write(admin, 'post', '/api/tickets/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional edit on the project page'})
    assert r.status_code == 200, r.text
    return r.json()['ticket_id']


# ------------------------------------------------------------------ backend: extra task fields can be edited (3)

def test_an_owner_added_task_field_is_shown_and_saved_when_a_task_is_edited(admin):
    _add_field(admin, 'Add a field called Site gate code to tasks')
    pid = _project(admin)
    made = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional tile layout',
                                                       'custom': {'site_gate_code': 'GATE-11'}}).json()
    detail = admin.get(f"/api/tasks/{made['id']}").json()
    assert detail['custom'] == [{'name': 'site_gate_code', 'label': 'Site gate code', 'value': 'GATE-11'}]

    r = write(admin, 'patch', f"/api/tasks/{made['id']}", {'custom': {'site_gate_code': 'GATE-12'}, 'direct_save': True})
    assert r.status_code == 200, r.text
    assert admin.get(f"/api/tasks/{made['id']}").json()['custom'][0]['value'] == 'GATE-12'

    cleared = write(admin, 'patch', f"/api/tasks/{made['id']}", {'custom': {'site_gate_code': ''}, 'direct_save': True})
    assert cleared.status_code == 200, cleared.text
    assert admin.get(f"/api/tasks/{made['id']}").json()['custom'] == []
    with SessionLocal() as db:
        rows = db.scalars(select(CustomFieldValue).where(CustomFieldValue.form == 'task',
                                                         CustomFieldValue.record_id == made['id'])).all()
        assert len(rows) <= 1   # one value per field, never a second copy

    wrong = write(admin, 'patch', f"/api/tasks/{made['id']}", {'custom': {'not_a_field': 'x'}, 'direct_save': True})
    assert wrong.status_code == 400 and 'extra fields' in wrong.text


def test_a_required_extra_task_field_cannot_be_emptied_by_an_edit(admin):
    _add_field(admin, 'Add a required field called Drawing number to tasks')
    pid = _project(admin)
    made = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional joinery drawing',
                                                       'custom': {'drawing_number': 'D-04'}}).json()
    r = write(admin, 'patch', f"/api/tasks/{made['id']}", {'custom': {'drawing_number': ' '}, 'direct_save': True})
    assert r.status_code == 400 and 'Drawing number' in r.text
    assert admin.get(f"/api/tasks/{made['id']}").json()['custom'][0]['value'] == 'D-04'


# ------------------------------------------------------------------ backend: project edit keeps create's fields (8, 11, 12)

def test_an_owner_added_project_field_can_be_edited_and_shows_on_the_project_page(admin):
    _add_field(admin, 'Add a field called Society name to projects')
    pid = _project(admin, custom={'society_name': 'Fictional Palms'})
    page = admin.get(f'/api/projects/{pid}/page').json()['project']
    assert page['custom'] == [{'name': 'society_name', 'label': 'Society name', 'value': 'Fictional Palms'}]
    _approve(admin, _propose(admin, 'update_project', {'id': pid, 'custom': {'society_name': 'Fictional Oaks'},
                                                        'project_type': 'Commercial', 'manager': 'Fictional Ravi'}))
    page = admin.get(f'/api/projects/{pid}/page').json()['project']
    assert page['custom'][0]['value'] == 'Fictional Oaks'
    assert (page['project_type'], page['manager']) == ('Commercial', 'Fictional Ravi')


# ------------------------------------------------------------------ the task panel (browser code, run in node)

TASK_FIELDS = [
    {'name': 'project_id', 'label': 'Project', 'type': 'project', 'required': True, 'locked': True},
    {'name': 'title', 'label': 'Task title', 'type': 'text', 'required': True, 'locked': True},
    {'name': 'assignee', 'label': 'Owner', 'type': 'person', 'required': False},
    {'name': 'due_date', 'label': 'Due date', 'type': 'date', 'required': False},
    {'name': 'priority', 'label': 'Priority', 'type': 'select', 'maxlength': 20, 'required': False, 'extra': True,
     'options': ['Low', 'Medium', 'High', 'Critical']},
    {'name': 'start_date', 'label': 'Start date', 'type': 'date', 'maxlength': 30, 'required': False, 'extra': True},
    {'name': 'description', 'label': 'Description', 'type': 'textarea', 'maxlength': 2000, 'required': False, 'extra': True},
    {'name': 'site_gate_code', 'label': 'Site gate code', 'type': 'text', 'maxlength': 500, 'required': False,
     'extra': True, 'custom': True},
]

SAVED_TASK = {
    'id': 7, 'task_code': 'TSK-0007', 'project_id': 1, 'project': 'Fictional Villa', 'is_personal': False,
    'title': 'Fictional skirting detail', 'description': '', 'task_type': 'design', 'visibility': 'project',
    'assignee': 'Fictional Site Lead', 'collaborators': [], 'start_date': '', 'due_date': '2026-12-20',
    'estimated_minutes': None, 'priority': 'Urgent', 'status': 'open', 'tags': ['joinery'], 'checklist': [],
    'review_requirement': 'none', 'reviewer': '', 'client_reviewer': '', 'attachments': [], 'links': [],
    'recurrence': None, 'reminders': [], 'type_fields': {}, 'dependencies': [],
    'subtasks': [{'id': 8, 'title': 'Fictional saved subtask', 'status': 'open'}],
    'custom': [{'name': 'site_gate_code', 'label': 'Site gate code', 'value': 'GATE-11'}],
}


def _task_harness(role, fields, body):
    forms = _js('forms.js')
    reg = _fn(forms, 'function regControl', 'function extraCreateFields')
    return f"""
const fs = require('fs'), vm = require('vm');
const ctx = {{
  console, document: {{addEventListener() {{}}}},
  state: {{user: {{role: {json.dumps(role)}, display_name: 'Fictional Site Lead', username: 'site.lead', id: 3}},
          projects: [{{id: 1, name: 'Fictional Villa'}}, {{id: 2, name: 'Fictional Loft'}}]}},
  esc: s => String(s ?? '').replace(/[&<>"]/g, c => ({{'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}})[c]),
  pill: t => t, dayText: s => String(s ?? ''), localTodayIso: () => '2026-12-14', notify() {{}}, $: () => null,
  api: async () => ({{}}), formRequestKey: () => 'fictional-key-123',
}};
const FIELDS = {json.dumps(fields)};
ctx.createFields = type => type === 'task' ? FIELDS : [];
vm.createContext(ctx);
require({json.dumps(str(STATIC.parents[1] / "tests" / "format_loader.cjs"))})(ctx);
vm.runInContext({json.dumps(reg)}, ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(STATIC / 'taskpanel.js'))}, 'utf8'), ctx);
vm.runInContext(`
tpState.options = {{task_types: [{{key: 'general', label: 'General', fields: []}}, {{key: 'design', label: 'Design', fields: []}},
  {{key: 'personal', label: 'Personal', fields: [{{key: 'visibility', label: 'Visibility', type: 'select', options: ['private', 'team']}}]}}],
  people: [{{display_name: 'Fictional Site Lead', username: 'site.lead', role: 'site_engineer'}}],
  priorities: ['Low', 'Medium', 'High', 'Critical'], can_create_project_task: false}};
${{{json.dumps(body)}}}
`, ctx);
"""


def _edit(role='site_engineer', fields=TASK_FIELDS, task=SAVED_TASK, after=''):
    body = f"""
const task = {json.dumps(task)};
tpState.editTaskId = task.id;
tpResetDraft({{prefill: task, projectId: task.project_id, personal: task.is_personal}});
{after}
const html = tpRenderPanel();
let payload = null, error = null;
try {{ payload = tpBuildPayload(); }} catch (e) {{ error = e.message; }}
console.log(JSON.stringify({{html, payload, error, mode: tpState.draft.mode}}));
"""
    return _node(_task_harness(role, fields, body))


@needs_node
def test_a_site_engineer_editing_a_project_task_keeps_it_a_project_task():
    out = _edit()
    assert out['error'] is None, out['error']
    assert out['mode'] == 'project'
    assert out['payload']['task_type'] == 'design'
    assert 'personal' not in out['payload']['tags']


@needs_node
def test_the_project_cannot_be_changed_in_edit_and_the_panel_says_so():
    html = _edit(role='admin')['html']
    project_select = _fn(html, 'id="tpProject"', '>')
    assert 'disabled' in project_select
    assert 'data-tp-action="mode"' not in html          # no Personal task switch on a saved task
    assert 'stays in its project' in html


@needs_node
def test_a_saved_urgent_priority_shows_as_chosen_in_edit():
    html = _edit()['html']
    assert '<option value="Urgent" class="fc-dot tp-tone-critical" selected>Urgent</option>' in _fn(html, 'id="tpPriority"', '</select>')
    assert _edit()['payload']['priority'] == 'Urgent'


@needs_node
def test_edit_hides_the_sample_task_and_offers_no_remove_on_a_saved_subtask():
    out = _edit(after="tpState.draft.subtasks.push({title: 'Fictional new subtask'});")
    html = out['html']
    assert 'copy-sample' not in html
    saved_row = _fn(html, 'Fictional saved subtask', '</div>')
    assert 'rm-subtask' not in saved_row
    assert 'rm-subtask' in html
    assert out['payload']['subtasks'] == [{'title': 'Fictional new subtask'}]   # a saved subtask is not sent again


@needs_node
def test_extra_task_fields_are_filled_in_edit_and_only_changes_are_sent():
    same = _edit()
    assert 'value="GATE-11"' in same['html']
    assert 'custom' not in same['payload']
    changed = _edit(after="tpState.draft.custom.site_gate_code = 'GATE-12';")
    assert changed['payload']['custom'] == {'site_gate_code': 'GATE-12'}
    cleared = _edit(after="tpState.draft.custom.site_gate_code = '';")
    assert cleared['payload']['custom'] == {'site_gate_code': ''}


@needs_node
def test_the_task_panel_reads_labels_and_required_rules_from_the_form_fields():
    out = _edit(role='admin')
    html = out['html']
    assert 'Task title' in _fn(html, 'for="f-title"', '</label>')
    owner_label = _fn(html, 'for="tpAssignee"', '</label>')
    assert 'Owner' in owner_label and 'req-star' not in owner_label
    assert 'Task name' not in html and 'Assignee (Primary owner)' not in html
    assert 'required' not in _fn(html, 'id="tpAssignee"', '>')
    required_due = [dict(f, required=True) if f['name'] == 'due_date' else f for f in TASK_FIELDS]
    blank_due = dict(SAVED_TASK, due_date='')
    strict = _edit(role='admin', fields=required_due, task=blank_due)
    assert 'required' in _fn(strict['html'], 'id="tpDueDate"', '>')
    assert strict['error'] == 'Fill in the required fields: Due date.'


@needs_node
def test_the_task_panel_loads_the_owner_rules_itself():
    opener = _fn(_js('taskpanel.js'), 'async function openTaskPanel', '\n}\n')
    assert 'loadCreateFormOptions' in opener
    assert "typeof extraCreateFields === 'function'" not in _js('taskpanel.js')


# ------------------------------------------------------------------ the project panels (browser code, run in node)

PROJECT_FIELDS = [
    {'name': 'name', 'label': 'Project name', 'type': 'text', 'required': True, 'locked': True},
    {'name': 'location', 'label': 'Location', 'type': 'text', 'required': False},
    {'name': 'client_phone', 'label': 'Client phone', 'type': 'tel', 'required': False},
    {'name': 'start_date', 'label': 'Start date', 'type': 'date', 'maxlength': 30, 'required': False, 'extra': True},
    {'name': 'end_date', 'label': 'Target end date', 'type': 'date', 'maxlength': 30, 'required': False, 'extra': True},
    {'name': 'project_code', 'label': 'Project code', 'type': 'text', 'maxlength': 40, 'required': False, 'extra': True},
    {'name': 'project_type', 'label': 'Project type', 'type': 'select', 'maxlength': 60, 'required': False, 'extra': True,
     'options': ['Residential', 'Commercial']},
    {'name': 'manager', 'label': 'Project manager', 'type': 'text', 'maxlength': 150, 'required': False, 'extra': True},
    {'name': 'description', 'label': 'Description', 'type': 'textarea', 'maxlength': 2000, 'required': False, 'extra': True},
    {'name': 'society_name', 'label': 'Society name', 'type': 'text', 'maxlength': 500, 'required': False,
     'extra': True, 'custom': True},
]

SAVED_PROJECT = {
    'id': 5, 'name': 'Fictional Lotus Villa', 'stage': 'Execution', 'location': 'Fictional Nagar',
    'project_code': 'PRJ-2026-005', 'cost_centre': 'CC-PRJ-2026-005', 'project_type': 'Commercial',
    'service_type': 'Turnkey', 'manager': 'Fictional Ravi', 'start_date': '2026-11-01', 'end_date': '2027-03-31',
    'description': 'Fictional scope', 'client_id': 4, 'client_name': 'Fictional Asha', 'company_id': 2,
    'company_name': 'Fictional Studio LLP', 'budget_status': 'not_decided', 'approved_budget_paise': None,
    'contract_value_paise': 2500000, 'contract_status': 'estimated',
    'custom': [{'name': 'society_name', 'label': 'Society name', 'value': 'Fictional Palms'}],
}


def _project_harness(body, controls=None):
    forms = _js('forms.js')
    reg = _fn(forms, 'function regControl', 'function extraCreateFields')
    options = {'companies': [{'id': 2, 'name': 'Fictional Studio LLP'}, {'id': 3, 'name': 'Fictional Builds'}],
               'clients': [{'id': 4, 'name': 'Fictional Asha'}], 'managers': [{'display_name': 'Fictional Ravi'}],
               'stages': ['Enquiry', 'Execution'], 'service_types': ['To be decided', 'Turnkey'],
               'project_types': ['Residential', 'Commercial'],
               'controls': controls or {'budget_from_invoice_only': True, 'default_project_stage': 'Enquiry'},
               'next_project_code': 'PRJ-2026-009', 'next_cost_centre': 'CC-PRJ-2026-009'}
    return f"""
const fs = require('fs'), vm = require('vm');
const ctx = {{
  console, document: {{addEventListener() {{}}}}, state: {{}}, notify() {{}}, $: () => null,
  esc: s => String(s ?? '').replace(/[&<>"]/g, c => ({{'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}})[c]),
  inr: n => 'Rs ' + n,
}};
const FIELDS = {json.dumps(PROJECT_FIELDS)};
ctx.createFields = type => type === 'project' ? FIELDS : [];
vm.createContext(ctx);
require({json.dumps(str(STATIC.parents[1] / "tests" / "format_loader.cjs"))})(ctx);
vm.runInContext({json.dumps(reg)}, ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(STATIC / 'projectpanel.js'))}, 'utf8'), ctx);
vm.runInContext(`ppFormState.options = {json.dumps(options)};
${{{json.dumps(body)}}}`, ctx);
"""


def _controls(html):
    import re
    return {m.group(1): m.group(0) for m in re.finditer(r'<(?:input|select|textarea)[^>]*id="([^"]+)"[^>]*>', html)}


@needs_node
def test_the_project_edit_panel_shows_the_owners_extra_fields_and_the_same_limits():
    out = _node(_project_harness(f"""
ppResetProjectDraft({{}});
ppFormState.draft.contract_status = 'estimated';
const create = ppRenderProjectPanel();
ppResetProjectDraft({{prefill: {json.dumps(SAVED_PROJECT)}, editId: 5}});
const edit = ppRenderProjectPanel();
console.log(JSON.stringify({{create, edit}}));
"""))
    create, edit = _controls(out['create']), _controls(out['edit'])
    assert set(create) - {'ppMsNew'} <= set(edit)     # a saved project gets its milestones in Work plan or from a task
    assert 'maxlength="150"' in create['ppManager'] and 'maxlength="150"' in edit['ppManager']
    assert 'f-society_name' in create and 'value="Fictional Palms"' in edit['f-society_name']
    assert 'Finalised contract value' in out['edit']
    assert 'readonly' in edit['ppCode']


@needs_node
def test_the_project_edit_sends_only_what_changed_including_extra_fields():
    out = _node(_project_harness(f"""
ppResetProjectDraft({{prefill: {json.dumps(SAVED_PROJECT)}, editId: 5}});
const none = ppBuildProjectUpdate();
const d = ppFormState.draft;
d.manager = 'Fictional Kavya'; d.contract_status = 'finalised'; d.contract_value = '30,00,000';
d.custom.society_name = 'Fictional Oaks';
console.log(JSON.stringify({{none, some: ppBuildProjectUpdate()}}));
"""))
    assert out['none'] == {'id': 5}
    assert out['some'] == {'id': 5, 'manager': 'Fictional Kavya', 'contract_status': 'finalised',
                           'contract_value_paise': 300000000, 'custom': {'society_name': 'Fictional Oaks'}}


@needs_node
def test_a_required_extra_project_field_blocks_create_and_edit_when_empty():
    fields = [dict(f, required=True) if f['name'] == 'society_name' else f for f in PROJECT_FIELDS]
    script = _project_harness(f"""
const errors = [];
ppResetProjectDraft({{}}); ppFormState.draft.name = 'Fictional Fern House';
try {{ ppBuildProjectPayload(); }} catch (e) {{ errors.push(e.message); }}
ppResetProjectDraft({{prefill: {json.dumps(SAVED_PROJECT)}, editId: 5}}); ppFormState.draft.custom.society_name = '';
try {{ ppBuildProjectUpdate(); }} catch (e) {{ errors.push(e.message); }}
console.log(JSON.stringify(errors));
""").replace(json.dumps(PROJECT_FIELDS), json.dumps(fields), 1)
    assert _node(script) == ['Fill in the required fields: Society name.'] * 2


@needs_node
def test_the_project_create_panel_sends_extra_fields():
    out = _node(_project_harness("""
ppResetProjectDraft({});
const html = ppRenderProjectPanel();
ppFormState.draft.name = 'Fictional Fern House';
ppFormState.draft.custom.society_name = 'Fictional Grove';
console.log(JSON.stringify({html, payload: ppBuildProjectPayload()}));
"""))
    assert 'id="f-society_name"' in out['html']
    assert out['payload']['custom'] == {'society_name': 'Fictional Grove'}


@needs_node
def test_task_done_filter_does_not_include_cancelled_or_closed_work():
    got = _node(_task_harness('site_engineer', TASK_FIELDS, """
const tasks = [{id: 1, status: 'done'}, {id: 2, status: 'cancelled'}, {id: 3, status: 'closed'}, {id: 4, status: 'open'}];
const ids = status => tpApplyInlineFilters(tasks, {status}, 'project').map(t => t.id);
console.log(JSON.stringify({done: ids('done'), cancelled: ids('cancelled'), closed: ids('closed')}));
"""))
    assert got == {'done': [1], 'cancelled': [2], 'closed': [3]}


@needs_node
def test_legacy_urgent_tasks_appear_under_critical_and_sort_equally():
    got = _node(_task_harness('site_engineer', TASK_FIELDS, """
const tasks = [
  {id: 1, status: 'open', priority: 'High'},
  {id: 2, status: 'open', priority: 'Urgent'},
  {id: 3, status: 'open', priority: 'Critical'},
];
const filter = tpApplyInlineFilters(tasks, {priority: 'Critical'}, 'project').map(t => t.id);
const sort = tpApplyInlineFilters(tasks, {sort: 'priority'}, 'project').map(t => t.id);
console.log(JSON.stringify({filter, sort}));
"""))
    assert got == {'filter': [2, 3], 'sort': [2, 3, 1]}


@needs_node
def test_timer_start_rejects_both_targets_instead_of_discarding_activity():
    js = _js('newwork.js')
    marker = "document.addEventListener('submit', async e => {\n  if (e.target.id !== 'nwTimerForm') return;"
    body = _fn(js, marker, "\ndocument.addEventListener('click'")
    got = _node("""
const calls = [], notices = [];
let submit;
const document = {addEventListener: (_type, fn) => {submit = fn;}};
const FormData = class {constructor(form) {this.values = form.values;} get(key) {return this.values[key];}};
const state = {nw: {time: null}};
const nwApi = async (url, payload) => calls.push({url, payload});
const notify = (message, error) => notices.push({message, error});
let renders = 0;
const render = () => {renders++;};
""" + body + """
(async () => {
  const send = values => submit({target: {id: 'nwTimerForm', values, querySelector: () => ({disabled: false})}, preventDefault() {}});
  await send({task_id: '7', activity: 'Fictional site visit'});
  await send({task_id: '', activity: ''});
  const rejected = {calls: calls.length, renders, notices: notices.length};
  await send({task_id: '7', activity: ''});
  await send({task_id: '', activity: 'Fictional site visit'});
  console.log(JSON.stringify({rejected, payloads: calls.map(x => x.payload)}));
})();
""")
    assert got == {'rejected': {'calls': 0, 'renders': 0, 'notices': 2},
                   'payloads': [{'task_id': 7}, {'activity': 'Fictional site visit'}]}
