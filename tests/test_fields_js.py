"""Phase 5 of REFACTOR_PLAN.md: fields.js draws create/edit/view fields from the server's registry (fictional values only)."""
import json
import shutil
import subprocess

import pytest

from tests.format_js import STATIC

needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def run(body):
    from studioos.studio_facts import studio_facts

    program = f"""
const fs = require('node:fs');
const vm = require('node:vm');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
const ctx = vm.createContext({{esc, state: {{facts: {json.dumps(studio_facts())}}}, JSON, String, Number, Array, console}});
vm.runInContext(fs.readFileSync({json.dumps(str(STATIC / 'fields.js'))}, 'utf8'), ctx);
vm.runInContext({json.dumps(body)}, ctx);
"""
    done = subprocess.run(['node', '-'], input=program, capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_labels_and_required_marks_come_from_the_registry():
    got = run("""
console.log(JSON.stringify({
  title: fieldRow('task', 'title', {placeholder: 'e.g. Fictional drawings', value: 'A <b>'}),
  assignee: fieldLabel('task', 'assignee'), end: fieldLabel('project', 'end_date'), unknown: fieldLabel('project', 'site_gate_id'),
}));""")
    assert '<label for="f-title">Task title <span class="req-star">*</span></label>' in got['title']
    assert 'name="title"' in got['title'] and 'required' in got['title'] and 'value="A &lt;b&gt;"' in got['title']
    assert 'class="field"' in got['title'] and 'class="form-input"' in got['title']
    assert got['assignee'] == 'Assignee' and got['end'] == 'Target end date' and got['unknown'] == 'Site gate'


@needs_node
def test_select_date_phone_and_textarea_kinds():
    got = run("""
console.log(JSON.stringify({
  type: fieldRow('project', 'project_type', {value: 'Commercial', blank: false}),
  prio: fieldRow('task', 'priority', {value: 'Legacy'}),
  date: fieldRow('task', 'due_date', {id: 'tpDueDate', attrs: 'data-tp-field="due_date"', value: '2026-12-05'}),
  tel: fieldRow('project', 'client_phone'),
  area: fieldRow('task', 'description', {rows: 2, value: 'Notes & more'}),
}));""")
    assert got['type'].count('<option') == 7 and '<option value="Commercial" selected>' in got['type'] and 'Choose' not in got['type']
    assert '<option value="">Choose…</option>' in got['prio'] and '<option value="Legacy" selected>Legacy</option>' in got['prio']
    assert 'id="tpDueDate"' in got['date'] and 'type="date"' in got['date'] and 'data-tp-field="due_date"' in got['date']
    assert 'type="tel"' in got['tel'] and 'maxlength="20"' in got['tel'] and 'required' not in got['tel']
    assert '<textarea' in got['area'] and 'rows="2"' in got['area'] and 'Notes &amp; more' in got['area'] and 'maxlength="2000"' in got['area']


@needs_node
def test_view_mode_is_read_only_text_and_a_missing_value_shows_a_dash():
    got = run("""
console.log(JSON.stringify([fieldRow('project', 'manager', {mode: 'view', value: 'Asha <Rao>'}), fieldRow('project', 'manager', {mode: 'view'})]));""")
    assert 'Project manager' in got[0] and 'Asha &lt;Rao&gt;' in got[0] and '<input' not in got[0]
    assert '—' in got[1]


@needs_node
def test_the_page_loads_fields_js_and_the_screens_use_it():
    index = (STATIC / 'index.html').read_text(encoding='utf-8')
    assert index.index('/static/forms.js') < index.index('/static/fields.js') < index.index('/static/taskpanel.js')
    for name, expected in (('app.js', "fieldRow('task','title'"), ('projectpanel.js', "fieldRow('project', 'start_date'"),
                           ('taskpanel.js', "fieldRow('task', 'due_date'"), ('quickadd.js', "fieldLabel('project', 'name')")):
        assert expected in (STATIC / name).read_text(encoding='utf-8'), name


# ---------------------------------------------------------------- phase 6: edit and view use the same registry

def run_with_users(body):
    users = [{'display_name': 'Asha Fictional', 'username': 'asha', 'role': 'site_engineer', 'active': True},
             {'display_name': 'Ravi Fictional', 'username': 'ravi', 'role': 'viewer', 'active': True},
             {'display_name': 'Meera Fictional', 'username': 'meera', 'role': 'architect', 'active': False},
             {'username': 'dev', 'role': 'manager'}]
    return run(f"state.users = {json.dumps(users)};\n" + body)


@needs_node
def test_one_people_list_feeds_every_assignee_picker():
    got = run_with_users("""
console.log(JSON.stringify({
  people: peopleChoices(),
  edit: fieldRow('task', 'assignee', {kind: 'select', options: peopleChoices(), blank: 'Not assigned yet', value: 'Asha Fictional'}),
  bare: fieldControl('task', 'assignee', {kind: 'select', id: 'cxe-1-assignee', name: 'value', value: 'dev', options: peopleChoices(), blank: 'Not assigned yet'}),
}));""")
    assert got['people'] == [['Asha Fictional', 'Asha Fictional · site engineer'], ['dev', 'dev · manager']]   # not viewers, not inactive
    assert '<label for="f-assignee">Assignee</label>' in got['edit'] and '<option value="Asha Fictional" selected>' in got['edit']
    assert 'Not assigned yet' in got['edit'] and 'required' not in got['edit']
    assert got['bare'].startswith('<select class="form-input" id="cxe-1-assignee" name="value"') and '<option value="dev" selected>' in got['bare']
    assert '<label' not in got['bare']


@needs_node
def test_a_ticket_may_call_the_task_project_field_by_its_ticket_key():
    got = run("console.log(JSON.stringify([fieldLabel('task', 'project'), fieldLabel('task', 'project_id'), fieldMeta('task', 'title').required]));")
    assert got == ['Project', 'Project', True]


@needs_node
def test_edit_and_view_of_the_same_field_use_the_same_label():
    got = run("""
const edit = fieldRow('project', 'end_date', {mode: 'edit', value: '2026-12-31'});
const view = fieldRow('project', 'end_date', {mode: 'view', value: '2026-12-31'});
console.log(JSON.stringify([edit, view]));""")
    assert 'Target end date' in got[0] and 'type="date"' in got[0] and 'value="2026-12-31"' in got[0]
    assert 'Target end date' in got[1] and '<input' not in got[1] and '2026-12-31' in got[1]


@needs_node
def test_screens_that_view_or_review_a_record_ask_the_registry_for_labels():
    for name, expected in (('projectpage.js', "fieldLabel('project', 'end_date')"), ('people.js', "fieldLabel('person', 'designation')"),
                           ('app.js', "fieldMeta(entity,k)?.label"), ('chat.js', "peopleChoices()")):
        assert expected in (STATIC / name).read_text(encoding='utf-8'), name
    app = (STATIC / 'app.js').read_text(encoding='utf-8')
    assert "entity:({create_project:'project'" in app


def test_no_new_hand_built_people_pickers():
    """The assignee list (active, not view-only) is peopleChoices() in fields.js; one older copy remains in universal.js."""
    import re

    found = {path.name: len(re.findall(r"u(?:ser)?\.role *!== *'viewer'", path.read_text(encoding='utf-8')))
             for path in STATIC.glob('*.js')}
    allowed = {'fields.js': 1, 'universal.js': 1, 'connectors.js': 1}
    assert {name for name, n in found.items() if n and n > allowed.get(name, 0) and not name.startswith(('graph', 'intake', 'projectpage', 'views'))} == set()
