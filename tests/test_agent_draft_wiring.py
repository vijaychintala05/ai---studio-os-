"""The agent's proposals in the chat turn: one pending ticket, shown on the Approve card, nothing saved.
Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from studioos import providers
from studioos.db import ApprovalTicket, Project, SessionLocal, User
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets, scripted  # noqa: F401  (fixture)
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)


@pytest.fixture
def drafts(monkeypatch):
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')


def _ids():
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.name == 'Fictional Lake House'))
        user = db.scalar(select(User).where(User.username == 'site.dw'))
        return project.id, user.id


def _tool(name, args, tool_id='t1'):
    return {'type': 'tool_use', 'id': tool_id, 'name': name, 'input': args}


def test_a_proposal_becomes_one_pending_ticket_and_nothing_is_saved(admin, world, scripted, drafts):  # noqa: F811
    replies, calls = scripted
    project_id, user_id = _ids()
    replies.append({'content': [_tool('propose_project_members_admin',
                                      {'operation': 'assign_member', 'project_id': project_id, 'user_id': user_id})]})
    replies.append({'content': [{'type': 'text', 'text': 'Ready for you to check and approve on the card.'}]})
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Add the site engineer to Fictional Lake House.'})
    assert r.status_code == 200, r.text
    body = r.json()
    assert 'Ready for you to check' in body['reply']
    assert body.get('item_id')
    assert _tickets() == before + 1
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket).order_by(ApprovalTicket.id.desc()))
        assert ticket.committed_at is None and ticket.reversed_at is None   # proposed, not saved


def test_two_proposals_in_one_turn_make_only_one_ticket(admin, world, scripted, drafts):  # noqa: F811
    replies, calls = scripted
    project_id, user_id = _ids()
    args = {'operation': 'assign_member', 'project_id': project_id, 'user_id': user_id}
    replies.append({'content': [_tool('propose_project_members_admin', args, 't1'),
                                _tool('propose_project_members_admin', args, 't2')]})
    replies.append({'content': [{'type': 'text', 'text': 'One change is ready.'}]})
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Add the engineer and add him again.'})
    assert r.status_code == 200, r.text
    assert _tickets() == before + 1


def test_an_invalid_proposal_makes_no_ticket_and_the_model_asks(admin, world, scripted, drafts):  # noqa: F811
    replies, calls = scripted
    project_id, _ = _ids()
    replies.append({'content': [_tool('propose_project_members_admin',
                                      {'operation': 'assign_member', 'project_id': project_id, 'user_id': 'someone'})]})
    replies.append({'content': [{'type': 'text', 'text': 'Which person should I add?'}]})
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Add someone to Fictional Lake House.'})
    assert r.status_code == 200, r.text
    assert 'Which person' in r.json()['reply']
    assert _tickets() == before
    assert not r.json().get('item_id')


def test_drafts_off_keeps_a_change_request_away_from_the_agent(admin, world, scripted, monkeypatch):  # noqa: F811
    from studioos import agent_chat
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.delenv('STUDIOOS_AGENT_DRAFTS', raising=False)
    monkeypatch.setattr(agent_chat, 'answer', lambda *a, **k: pytest.fail('change must not reach the agent'))
    replies, _ = scripted
    replies.append({'content': [{'type': 'text', 'text': '{"intent": "unknown", "data": {}}'}]})
    write(admin, 'post', '/api/chat', {'message': 'Add the engineer to Fictional Lake House.'})
