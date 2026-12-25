"""What the person tells the agent is kept: project notes, task comments and new tasks, each as a pending ticket,
and the agent sees the conversation's recent turns. Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos import agent_chat, providers
from studioos.db import ApprovalTicket, ApprovalTicketItem, Project, SessionLocal, SiteReport, Task, TaskComment
from studioos.main import app
from studioos.privacy_mask import Masker
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)
from tests.test_v018_time_app import PASSWORD


@pytest.fixture
def drafts(monkeypatch):
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')


@pytest.fixture
def model(monkeypatch):
    """A scripted Claude: replies are queued by the test, request bodies are kept so the test can read them."""
    replies, bodies = [], []

    def fake_post(url, headers, body):
        bodies.append(body)
        return replies.pop(0)

    monkeypatch.setenv('STUDIOOS_PROVIDER', 'claude')
    monkeypatch.setattr(providers, 'resolve_credentials',
                        lambda provider, db=None: ('fictional-key', 'claude-haiku-5-5', ''))
    monkeypatch.setattr(providers, '_post_json', fake_post)
    monkeypatch.setattr(providers, '_metered_live_request', lambda name, model, body, call: call()[0])
    return replies, bodies


def _tool(args, tool_id='t1'):
    return {'type': 'tool_use', 'id': tool_id, 'name': 'propose_timer_and_work_propose', 'input': args}


def _text(text):
    return {'content': [{'type': 'text', 'text': text}]}


def _lake_house():
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.name == 'Fictional Lake House'))
        task = db.scalar(select(Task).where(Task.title == 'Fictional paint check'))
        return project.id, task.id


def _newest_item():
    with SessionLocal() as db:
        item = db.scalar(select(ApprovalTicketItem).order_by(ApprovalTicketItem.id.desc()))
        return item.item_type, dict(item.after_data or {}), item.ticket_id


def _approve(client, ticket_id):
    r = write(client, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {})
    assert r.status_code == 200, r.text


def _login(username):
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': PASSWORD}).status_code == 200
    return c


def test_a_fact_about_a_project_becomes_a_note_that_is_saved_only_on_approval(admin, world, model, drafts):  # noqa: F811
    replies, _ = model
    project_id, _ = _lake_house()
    replies.append({'content': [_tool({'operation': 'project_note', 'project_id': project_id,
                                       'note': 'Client prefers matte finish in the living room.'})]})
    replies.append(_text('I drafted a project note for you to approve.'))
    tickets = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Fictional Lake House client wants matte finish in the living room.'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id') and _tickets() == tickets + 1
    kind, data, ticket_id = _newest_item()
    assert kind == 'site_update'
    assert data == {'project': project_id, 'note': 'Client prefers matte finish in the living room.'}
    with SessionLocal() as db:
        assert not db.scalar(select(SiteReport).where(SiteReport.note.contains('matte finish')))   # not saved yet
    _approve(admin, ticket_id)
    with SessionLocal() as db:
        report = db.scalar(select(SiteReport).where(SiteReport.note.contains('matte finish')))
        assert report is not None and report.project_id == project_id


def test_a_remark_about_a_task_becomes_a_task_comment(admin, world, model, drafts):  # noqa: F811
    replies, _ = model
    project_id, task_id = _lake_house()
    replies.append({'content': [_tool({'operation': 'task_comment', 'task_id': task_id, 'project_id': project_id,
                                       'note': 'Second coat needed on the north wall.'})]})
    replies.append(_text('A comment on the paint check is ready to approve.'))
    r = write(admin, 'post', '/api/chat', {'message': 'The paint check needs a second coat on the north wall.'})
    assert r.status_code == 200, r.text
    kind, data, ticket_id = _newest_item()
    assert kind == 'task_comment'
    assert data == {'id': task_id, 'project': project_id, 'note': 'Second coat needed on the north wall.'}
    _approve(admin, ticket_id)
    with SessionLocal() as db:
        assert db.scalar(select(TaskComment).where(TaskComment.task_id == task_id,
                                                   TaskComment.note == 'Second coat needed on the north wall.'))


def test_work_to_be_done_becomes_a_new_task(admin, world, model, drafts):  # noqa: F811
    replies, _ = model
    project_id, _ = _lake_house()
    replies.append({'content': [_tool({'operation': 'create_task', 'project_id': project_id,
                                       'title': 'Order fictional matte paint samples', 'due_date': '2026-12-20'})]})
    replies.append(_text('A new task is ready to approve.'))
    r = write(admin, 'post', '/api/chat', {'message': 'Someone needs to order matte paint samples by the 20th.'})
    assert r.status_code == 200, r.text
    kind, data, ticket_id = _newest_item()
    assert kind == 'create_task'
    assert data['project'] == project_id and data['title'] == 'Order fictional matte paint samples'
    assert 'Fictional Lake House' in r.json()['preview']['items'][0]['line']      # the card names the project, not its number
    _approve(admin, ticket_id)
    with SessionLocal() as db:
        task = db.scalar(select(Task).where(Task.title == 'Order fictional matte paint samples'))
        assert task is not None and task.project_id == project_id and task.due_date == '2026-12-20'


def test_a_bad_note_makes_no_ticket_and_the_model_is_told_what_is_wrong(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    project_id, _ = _lake_house()
    replies.append({'content': [_tool({'operation': 'project_note', 'project_id': project_id, 'note': 'x'})]})
    replies.append(_text('What should the note say?'))
    tickets = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Note this for Fictional Lake House.'})
    assert r.status_code == 200, r.text
    assert _tickets() == tickets and not r.json().get('item_id')
    assert 'do not look right' in json.dumps(bodies[-1]['messages'][-1])


def test_a_site_engineer_cannot_add_a_project_task_but_can_add_notes(world, model, drafts):  # noqa: F811
    replies, bodies = model
    project_id, _ = _lake_house()
    site = _login('site.dw')
    replies.append({'content': [{'type': 'tool_use', 'id': 't0', 'name': 'open_form',
                                 'input': {'forms': ['timer_and_work_propose']}}]})
    replies.append({'content': [_tool({'operation': 'create_task', 'project_id': project_id,
                                       'title': 'Fictional task an engineer may not plan'})]})
    replies.append(_text('Only a manager or an architect can add that task.'))
    tickets = _tickets()
    r = write(site, 'post', '/api/chat', {'message': 'Add a task to fix the fictional gate.'})
    assert r.status_code == 200, r.text
    assert _tickets() == tickets
    tools = {t['name']: t for t in bodies[1]['tools']}       # the form's fields arrive once it is opened
    operations = tools['propose_timer_and_work_propose']['input_schema']['properties']['operation']['enum']
    assert 'create_task' in operations and 'project_note' in operations and 'task_comment' in operations   # own tasks only
    assert 'only add tasks of their own' in json.dumps(bodies[-1]['messages'][-1])


def test_the_agent_sees_the_earlier_turns_of_the_same_conversation(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_text('Noted. Which project is this for?'))
    first = write(admin, 'post', '/api/chat', {'message': 'The fictional client wants a skylight in the study.'})
    assert first.status_code == 200, first.text
    replies.append(_text('Fictional Lake House, thanks.'))
    second = write(admin, 'post', '/api/chat', {'message': 'Fictional Lake House.',
                                               'session_id': first.json()['session_id']})
    assert second.status_code == 200, second.text
    sent = [(m['role'], m['content']) for m in bodies[-1]['messages']]
    assert sent == [('user', 'The fictional client wants a skylight in the study.'),
                    ('assistant', 'Noted. Which project is this for?'),
                    ('user', 'Fictional Lake House.')]         # real turns, not one pasted block
    assert len(bodies[0]['messages']) == 1                     # a new conversation has nothing earlier to show


def test_a_new_conversation_does_not_see_another_conversation(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_text('Noted.'))
    assert write(admin, 'post', '/api/chat', {'message': 'The fictional client wants a skylight.'}).status_code == 200
    replies.append(_text('Hello.'))
    assert write(admin, 'post', '/api/chat', {'message': 'What is open on Fictional Lake House?'}).status_code == 200
    assert 'skylight' not in json.dumps(bodies[-1]['messages'][0])


def test_earlier_turns_are_masked_like_the_message():
    masker = Masker(['Fictional Client Mehta'])
    history = {'summary': '', 'recent_messages': [
        {'id': 1, 'speaker': 'user', 'content': 'Fictional Client Mehta wants oak floors.'},
        {'id': 2, 'speaker': 'assistant', 'content': 'Which room?'}]}
    turns = agent_chat.earlier_turns(masker, history)
    assert turns == [('user', '[CLIENT_1] wants oak floors.'), ('assistant', 'Which room?')]
    assert masker.mask('The study, for Fictional Client Mehta.') == 'The study, for [CLIENT_1].'      # the same placeholder
    assert agent_chat.earlier_turns(masker, None) == []


def test_with_the_switches_off_nothing_changes(admin, world, model, monkeypatch):  # noqa: F811
    monkeypatch.delenv('STUDIOOS_AGENT_CHAT', raising=False)
    monkeypatch.setattr(agent_chat, 'answer', lambda *a, **k: pytest.fail('the agent must not run while off'))
    replies, _ = model
    replies.append(_text('{"intent": "unknown", "data": {}}'))
    r = write(admin, 'post', '/api/chat', {'message': 'Fictional Lake House client wants matte finish.'})
    assert r.status_code == 200, r.text


def test_the_older_chat_path_does_not_list_or_accept_the_agent_only_forms():
    from studioos import chat_structured_drafts as structured

    class Admin:
        role = 'admin'

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('STUDIOOS_CHAT_CARDS', 'true')
        older = structured.schemas('timer_and_work_propose', Admin(), lambda model: [])
        agent = structured.schemas('timer_and_work_propose', Admin(), lambda model: [], agent=True)
        assert set(older) == {'transition'}
        assert {'project_note', 'task_comment', 'create_task'} <= set(agent)
        with pytest.raises(ValueError):
            structured.prepare('timer_and_work_propose', {'operation': 'project_note', 'project_id': 1,
                                                          'note': 'Fictional note'}, 'src')


def test_earlier_turns_stay_inside_their_room_and_keep_the_newest():
    masker = Masker([])
    history = {'summary': 'S' * 5000, 'recent_messages': [
        {'id': i, 'speaker': 'user', 'content': f'turn{i} ' + 'x' * 2000} for i in range(20)]}
    turns = agent_chat.earlier_turns(masker, history, room=9000)
    text = '\n'.join(words for _, words in turns)
    assert 'turn19' in text and 'turn16' in text and 'turn1 ' not in text
    assert sum(len(words) for _, words in turns) < 9000 + 200
    short = agent_chat.earlier_turns(masker, {'summary': 'Older notes.', 'recent_messages': history['recent_messages'][:1]})
    assert short[0][0] == 'user' and short[0][1].startswith(agent_chat.HISTORY_INTRO) and 'Older notes.' in short[0][1]
