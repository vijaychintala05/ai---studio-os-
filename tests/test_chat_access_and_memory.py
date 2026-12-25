"""Chat offers each role what its screens already allow, and keeps more of a conversation. Fictional data only."""
import json

import pytest

from studioos import agent_chat, agent_drafts, roles
from studioos.privacy_mask import Masker
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_draft_wiring import _tool
from tests.test_claude_provider import ASK, FORM, ask, claude, personal_draft, say  # noqa: F401  (fixture)
from tests.test_v0100_one_graph import add_user, client_for
from tests.test_v0914_chart_of_accounts import books

CONTACTS = 'propose_project_and_work_manage'


def person(admin, role):
    books(admin)
    add_user(admin, 'fictional.' + role, role)
    return client_for('fictional.' + role)


def operations(tools, name):
    return next((sorted(t['_operations']) for t in tools if t['name'] == name), [])


@pytest.fixture
def forms(monkeypatch):
    for key in ('STUDIOOS_AGENT_CHAT', 'STUDIOOS_AGENT_DRAFTS', 'STUDIOOS_CHAT_CARDS'):
        monkeypatch.setenv(key, 'true')
    return lambda role: agent_drafts.tools_for(type('U', (), {'role': role, 'id': 1})())


def test_each_role_is_offered_what_its_screens_allow(forms):
    assert 'create_task' in operations(forms('site_engineer'), FORM)
    assert operations(forms('accounts'), FORM) == ['create_task']                      # only their own tasks, no timers or notes
    assert operations(forms('accounts'), CONTACTS) == ['create_client', 'create_vendor']
    assert operations(forms('viewer'), FORM) == [] == operations(forms('viewer'), CONTACTS)
    assert operations(forms('architect'), CONTACTS) == []


@pytest.mark.parametrize('role', ['site_engineer', 'accounts'])
def test_a_personal_task_from_the_shortcut_and_from_the_agent(admin, claude, role):
    client = person(admin, role)
    opened = write(client, 'post', '/api/chat/quick-form', {'kind': 'personal_task'})
    assert opened.status_code == 200, opened.text
    claude([_tool(FORM, {'operation': 'create_task', 'title': 'Call the bank', 'personal': True})], say('Ready.'))
    kind, after = personal_draft(ask(client, ASK))
    assert kind == 'create_task' and after['task_type'] == 'personal' and not after.get('project')


@pytest.mark.parametrize('role', ['site_engineer', 'accounts'])
def test_they_still_cannot_create_a_project_task(admin, claude, role):
    client = person(admin, role)
    project = admin.get('/api/projects').json()[0]['id']
    claude([_tool(FORM, {'operation': 'create_task', 'title': 'Check tiles', 'project_id': project})], say('I cannot do that.'))
    before = _tickets()
    ask(client, 'Create a task to check tiles')
    assert _tickets() == before
    assert write(client, 'post', '/api/chat/quick-form', {'kind': 'task'}).status_code == 403


@pytest.mark.parametrize('operation', ['create_vendor', 'create_client'])
def test_accounts_can_draft_a_new_supplier_or_client_as_on_the_books_screen(admin, claude, operation):
    client = person(admin, 'accounts')
    claude([_tool(CONTACTS, {'operation': operation, 'name': 'Fictional Stone Yard'})], say('Ready.'))
    reply = ask(client, f"Add a new {operation.split('_')[1]} called Fictional Stone Yard")
    assert reply['preview']['items'][0]['item_type'] == operation


def test_a_longer_conversation_is_remembered_within_a_fixed_size():
    turns = [{'speaker': 'user', 'content': f'Fictional turn {n} ' + 'x' * 900} for n in range(20)]
    text = agent_chat.with_history(Masker([]), 'And the next one?', {'summary': '', 'recent_messages': turns})
    assert all(f'Fictional turn {n} ' in text for n in range(15, 20))           # the newest that fit
    assert 'Fictional turn 14 ' not in text
    assert len(text) < agent_chat.MAX_HISTORY_TOTAL + 600
    short = [{'speaker': 'user', 'content': f'Fictional short turn {n}'} for n in range(8)]
    assert 'Fictional short turn 0' in agent_chat.with_history(Masker([]), 'q', {'recent_messages': short})


def test_a_task_drafted_in_chat_can_carry_a_checklist_and_repeat(admin, claude):
    books(admin)
    claude([_tool(FORM, {'operation': 'create_task', 'title': 'Call the bank', 'personal': True,
                         'checklist': ['Find the statement', 'Ask about charges'], 'repeat': 'weekly'})], say('Ready.'))
    reply = ask(admin, ASK)
    shown = json.dumps(reply['preview']['items'][0]['fields'])
    assert 'Weekly' in shown and 'frequency' not in shown.replace('"raw": {"frequency"', '')
    r = write(admin, 'post', f"/api/tickets/{reply['ticket_id']}/approve-and-save", {'confirmed': []})
    assert r.status_code == 200, r.text
    (task,) = admin.get('/api/tasks').json()
    detail = admin.get(f"/api/tasks/{task['id']}").json()
    detail = detail.get('task', detail)
    assert [row['text'] for row in detail['checklist']] == ['Find the statement', 'Ask about charges']
    assert detail['recurrence']['frequency'] == 'weekly'


def test_the_waiting_list_offers_a_way_into_each_review(admin, claude):
    books(admin)
    claude([_tool(FORM, {'operation': 'create_task', 'title': 'Call the bank', 'personal': True})], say('Ready.'))
    drafted = ask(admin, ASK)
    from studioos.chat_actions_ops import handle_tickets_and_approvals
    from studioos.db import SessionLocal, User
    from sqlalchemy import select
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.role == 'admin'))
        links = handle_tickets_and_approvals(db, owner)['links']
    assert {'label': f"Review #{drafted['ticket_id']}", 'kind': 'ticket', 'id': drafted['ticket_id']} in links
