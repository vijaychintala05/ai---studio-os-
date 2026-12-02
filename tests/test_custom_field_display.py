"""Extra fields a firm adds to its forms are shown by every screen, API, chat answer and the AI prompt, from one reader."""
import json

from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for
from .test_v090_app import chat
from studioos.db import SessionLocal, User
from studioos.ontology_context import build_ai_context
from studioos.providers import ontology_prompt


def add_field(admin, form_word, label):
    reply = chat(admin, f'Add an optional field {label} to {form_word}')
    assert write(admin, 'post', f"/api/tickets/{reply['ticket_id']}/approve-and-save").status_code == 200


def make(admin):
    add_field(admin, 'tasks', 'Personal task')
    add_field(admin, 'projects', 'Permit reference')
    visible = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake Villa', 'budget': '100000',
                                                            'custom': {'permit_reference': 'FICT-77'}}).json()
    hidden = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Hill Office', 'budget': '100000'}).json()
    mine = approved_form(admin, 'post', '/api/tasks', {'project_id': visible['id'], 'title': 'Order tiles',
                                                       'custom': {'personal_task': 'Yes - mine'}}).json()
    other = approved_form(admin, 'post', '/api/tasks', {'project_id': hidden['id'], 'title': 'Measure skylight',
                                                        'custom': {'personal_task': 'Secret note'}}).json()
    plain = approved_form(admin, 'post', '/api/tasks', {'project_id': visible['id'], 'title': 'Plain task'}).json()
    return visible, hidden, mine, other, plain


def test_task_and_project_apis_return_the_saved_extra_values(admin):
    visible, _, mine, _, plain = make(admin)
    tasks = {row['id']: row for row in admin.get('/api/tasks').json()}
    assert tasks[mine['id']]['custom'] == [{'name': 'personal_task', 'label': 'Personal task', 'value': 'Yes - mine'}]
    assert tasks[plain['id']]['custom'] == []                       # blank values are not shown
    projects = {row['id']: row for row in admin.get('/api/projects').json()}
    assert projects[visible['id']]['custom'] == [{'name': 'permit_reference', 'label': 'Permit reference', 'value': 'FICT-77'}]


def test_chat_answer_and_card_show_the_same_values_as_the_task_api(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    _, _, mine, _, _ = make(admin)
    answer = chat(admin, 'show tasks')
    assert 'Personal task: Yes - mine' in answer['reply']
    assert 'Personal task' in json.dumps(answer['record_cards']) and 'Yes - mine' in json.dumps(answer['record_cards'])
    api = next(row for row in admin.get('/api/tasks').json() if row['id'] == mine['id'])['custom'][0]
    assert f"{api['label']}: {api['value']}" in answer['reply']     # one source: the screen and the chat agree


def test_chat_never_adds_extra_values_for_tasks_the_person_cannot_see(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    visible, _, _, _, _ = make(admin)
    add_user(admin, 'fictional.field.architect', 'architect')
    member = next(u['id'] for u in admin.get('/api/users').json() if u['username'] == 'fictional.field.architect')
    assert write(admin, 'put', f"/api/projects/{visible['id']}/members", {'user_ids': [member]}).status_code == 200
    with client_for('fictional.field.architect') as staff:
        answer = chat(staff, 'show tasks')
        text = json.dumps(answer)
        assert 'Yes - mine' in text and 'Secret note' not in text and 'Measure skylight' not in text
        assert 'Secret note' not in json.dumps(staff.get('/api/tasks').json())


def test_the_ai_prompt_lists_the_extra_fields_and_how_to_fill_them(admin):
    with SessionLocal() as db:
        before = ontology_prompt(build_ai_context(db, db.query(User).filter_by(username='admin').one()), lambda v: v)
    assert 'data.custom' not in before
    add_field(admin, 'tasks', 'Personal task')
    with SessionLocal() as db:
        after = ontology_prompt(build_ai_context(db, db.query(User).filter_by(username='admin').one()), lambda v: v)
    assert 'data.custom' in after and '"name": "personal_task"' in after and '"label": "Personal task"' in after
    assert 'never invent one' in after
