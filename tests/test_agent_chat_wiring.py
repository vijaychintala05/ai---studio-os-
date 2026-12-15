"""The agent inside the chat turn: on only with STUDIOOS_AGENT_CHAT=true, questions only, and never a change.
Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

import pytest

from studioos import providers
from studioos.db import ApprovalTicket, SessionLocal
from tests.conftest import write
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)


@pytest.fixture
def scripted(monkeypatch):
    replies = []
    calls = []

    def fake_post(url, headers, body):
        calls.append(url)
        return replies.pop(0)

    monkeypatch.setenv('STUDIOOS_PROVIDER', 'claude')
    monkeypatch.setattr(providers, 'resolve_credentials', lambda provider, db=None: ('fictional-key', 'claude-haiku-5-5', ''))
    monkeypatch.setattr(providers, '_post_json', fake_post)
    monkeypatch.setattr(providers, '_metered_live_request', lambda name, model, body, call: call()[0])
    return replies, calls


def _tickets():
    with SessionLocal() as db:
        return db.query(ApprovalTicket).count()


def test_switch_off_keeps_the_current_chat_and_the_agent_never_runs(admin, world, scripted, monkeypatch):  # noqa: F811
    from studioos import agent_chat
    monkeypatch.delenv('STUDIOOS_AGENT_CHAT', raising=False)
    replies, calls = scripted
    monkeypatch.setattr(agent_chat, 'answer', lambda *a, **k: pytest.fail('the agent must not run while the switch is off'))
    replies.append({'content': [{'type': 'text', 'text': '{"intent": "unknown", "data": {}}'}]})
    r = write(admin, 'post', '/api/chat', {'message': 'How many tasks are open?'})
    assert r.status_code == 200


def test_switch_on_answers_a_question_from_the_private_copy(admin, world, scripted, monkeypatch):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    replies, calls = scripted
    replies.append({'content': [{'type': 'tool_use', 'id': 't1', 'name': 'query', 'input': {
        'sql': "SELECT COUNT(*) FROM tasks WHERE status NOT IN ('done','closed','cancelled')"}}]})
    replies.append({'content': [{'type': 'text', 'text': 'Two tasks are open, one on each project.'}]})
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'How many tasks are open?'})
    assert r.status_code == 200, r.text
    assert 'Two tasks are open' in r.json()['reply']
    assert len(calls) == 2
    assert _tickets() == before          # a question never creates a change request


def test_a_change_request_never_reaches_the_agent(admin, world, scripted, monkeypatch):  # noqa: F811
    from studioos import agent_chat
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    replies, calls = scripted
    monkeypatch.setattr(agent_chat, 'answer', lambda *a, **k: pytest.fail('a change must not reach the agent'))
    replies.append({'content': [{'type': 'text', 'text': '{"intent": "unknown", "data": {}}'}]})
    write(admin, 'post', '/api/chat', {'message': 'Create a task to check the paint for Fictional Lake House.'})


def test_a_model_failure_changes_nothing_and_says_so(admin, world, scripted, monkeypatch):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    replies, calls = scripted
    replies.append({'nothing': True})          # not a reply the adapter understands
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'How many tasks are open?'})
    assert r.status_code == 200
    reply = r.json()['reply']
    assert 'No record changed' in reply or 'No business record changed' in reply or 'could not' in reply
    assert _tickets() == before
