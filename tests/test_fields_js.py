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
