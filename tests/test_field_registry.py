"""Phase 4 of REFACTOR_PLAN.md: the field registry (studioos/form_field_defs.py) is the one definition of the create forms."""
import pathlib
import re

from studioos import form_field_defs as defs
from studioos import form_fields, tickets, task_panel

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'

# What the three form definitions said before the registry (copied from the old form_field_defs.py), so nothing drifted.
OLD_PROJECT = {'start_date': ('Start date', 'date', 30), 'end_date': ('Target end date', 'date', 30),
               'project_code': ('Project code', 'text', 40), 'project_type': ('Project type', 'text', 60),
               'manager': ('Project manager', 'text', 150), 'description': ('Description', 'textarea', 2000)}
OLD_TASK = {'priority': ('Priority', 'select', 20), 'start_date': ('Start date', 'date', 30),
            'description': ('Description', 'textarea', 2000)}
OLD_PERSON = {'email': ('Email', 'email', 200), 'phone': ('Phone', 'tel', 20), 'designation': ('Designation', 'text', 100),
              'department': ('Department', 'text', 100), 'joining_date': ('Joining date', 'date', 30)}
OLD_PROJECT_TICKET = {'name', 'client', 'client_phone', 'location', 'amount_paise', 'stage', 'company_id', 'client_id', 'custom',
                      'service_type', 'cost_centre', 'contract_value_paise', 'contract_status', 'budget_status'} | set(OLD_PROJECT)
OLD_TASK_TICKET_FORM = {'project', 'title', 'assignee', 'due_date', 'progress', 'custom'} | set(OLD_TASK)


def test_the_extra_columns_are_exactly_what_they_were():
    assert defs.PROJECT_FIELDS == OLD_PROJECT
    assert defs.TASK_FIELDS == OLD_TASK
    assert defs.PERSON_FIELDS == OLD_PERSON
    assert list(defs.PROJECT_FIELDS) == list(OLD_PROJECT)          # order is the order on the form


def test_approval_tickets_allow_the_same_keys_as_before():
    assert tickets.ALLOWED_FIELDS['create_project'] == OLD_PROJECT_TICKET | {'project_plan', 'milestones'}   # first milestones, added on the New project form
    binding = {'workflow_key', 'workflow_version'}
    assert tickets.ALLOWED_FIELDS['create_task'] == OLD_TASK_TICKET_FORM | task_panel.EXTRA_TASK_TICKET_FIELDS | binding
    assert binding.isdisjoint(tickets.ALLOWED_FIELDS['update_task'])


def test_form_specs_come_from_the_registry(admin):
    from studioos.db import SessionLocal

    with SessionLocal() as db:
        specs = form_fields.form_specs(db)
    task = {field['name']: field for field in specs['task']['fields']}
    assert task['title']['label'] == 'Task title' and task['assignee']['label'] == 'Assignee'
    assert task['title']['required'] and task['title']['locked'] and not task['assignee']['required']
    assert task['priority']['type'] == 'select' and list(task['priority']['options']) == list(form_fields.PRIORITIES)
    project = {field['name']: field for field in specs['project']['fields']}
    assert project['project_type']['type'] == 'select' and list(project['project_type']['options']) == list(form_fields.PROJECT_TYPES)
    assert project['name']['label'] == 'Project name' and project['client_phone']['type'] == 'tel'
    assert [field['name'] for field in specs['project']['fields']][:3] == ['name', 'location', 'client_phone']
    assert specs['person']['fields'][0]['name'] == 'username'
    api = admin.get('/api/form-fields').json()['forms']
    assert [f['label'] for f in api['task']['fields']] == [f['label'] for f in specs['task']['fields']]


def test_every_extra_field_with_an_option_list_names_a_list_the_server_has():
    known = {'project_types', 'priorities'}
    used = {row['options'] for rows in defs.REGISTRY.values() for row in rows if row['options']}
    assert used and used <= known


def test_each_form_label_has_one_wording_on_every_screen():
    """The owner chose 'Task title' and 'Assignee'. Older wordings of the same field must not come back."""
    banned = [r'Task name(?!s)', r'Assignee \(Primary owner\)', r'>Assigned to<', r"field\('Assigned to'", r"'assignee': 'Assigned to'"]
    sources = list(STATIC.glob('*.js')) + list((STATIC.parent).glob('*.py'))
    for path in sources:
        text = path.read_text(encoding='utf-8')
        for pattern in banned:
            assert not re.search(pattern, text), f'{path.name} uses an old label: {pattern}'
    assert defs.label_of('task', 'project') == 'Project' and defs.label_of('task', 'title') == 'Task title'


def test_the_registry_is_pure_data():
    text = (pathlib.Path(defs.__file__)).read_text(encoding='utf-8')
    assert not re.search(r'^\s*(?:import|from)\s', text, re.M), 'graph_core loads this file by path, so it may import nothing'


# ---------------------------------------------------------------- phase 5: phone numbers end to end

def test_a_project_saves_the_client_phone_as_ten_digits(admin):
    from .conftest import approved_form
    from studioos.db import Project, SessionLocal

    made = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Phone Villa', 'client_phone': '+91 98765 43210'})
    assert made.status_code == 200, made.text
    with SessionLocal() as db:
        project = db.get(Project, made.json()['id'])
        assert project.client_phone == '9876543210'


def test_a_project_refuses_a_phone_that_is_not_an_indian_mobile(admin):
    from .conftest import write

    for bad in ('12345', '+44 9876543210', 'call me'):
        refused = write(admin, 'post', '/api/projects', {'name': 'Fictional Bad Phone', 'client_phone': bad})
        assert refused.status_code in (400, 422), (bad, refused.status_code, refused.text)
