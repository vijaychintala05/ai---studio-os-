"""The agent's proposals in the chat turn: one pending ticket, shown on the Approve card, nothing saved.
Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from studioos import providers
from studioos.db import ApprovalTicket, ApprovalTicketItem, Project, SessionLocal, User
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


def _items():
    with SessionLocal() as db:
        return db.query(ApprovalTicketItem).count()


def _admin_id():
    with SessionLocal() as db:
        return db.scalar(select(User.id).where(User.username == 'admin'))


def _assign(project_id, user_id, tool_id):
    return _tool('propose_project_members_admin',
                 {'operation': 'assign_member', 'project_id': project_id, 'user_id': user_id}, tool_id)


def test_several_steps_become_one_ticket_with_several_items(admin, world, scripted, drafts):  # noqa: F811
    replies, calls = scripted
    project_id, user_id = _ids()
    replies.append({'content': [_assign(project_id, user_id, 't1'), _assign(project_id, _admin_id(), 't2')]})
    replies.append({'content': [{'type': 'text', 'text': 'Two changes are ready to approve together.'}]})
    tickets, items = _tickets(), _items()
    r = write(admin, 'post', '/api/chat', {'message': 'Add the engineer and the admin to Fictional Lake House.'})
    assert r.status_code == 200, r.text
    assert _tickets() == tickets + 1 and _items() == items + 2
    assert r.json().get('item_id')


def test_an_identical_repeat_is_not_proposed_twice(admin, world, scripted, drafts):  # noqa: F811
    replies, calls = scripted
    project_id, user_id = _ids()
    replies.append({'content': [_assign(project_id, user_id, 't1'), _assign(project_id, user_id, 't2')]})
    replies.append({'content': [{'type': 'text', 'text': 'One change is ready.'}]})
    tickets, items = _tickets(), _items()
    r = write(admin, 'post', '/api/chat', {'message': 'Add the engineer and add him again.'})
    assert r.status_code == 200, r.text
    assert _tickets() == tickets + 1 and _items() == items + 1


def test_one_failing_step_leaves_no_half_made_ticket(admin, world, scripted, drafts, monkeypatch):  # noqa: F811
    from studioos import main
    real, seen = main._agent_draft_item, []

    def second_step_fails(*args, **kwargs):
        seen.append(1)
        if len(seen) == 2:
            raise ValueError('This step could not be drafted.')
        return real(*args, **kwargs)

    monkeypatch.setattr(main, '_agent_draft_item', second_step_fails)
    replies, calls = scripted
    project_id, user_id = _ids()
    replies.append({'content': [_assign(project_id, user_id, 't1'), _assign(project_id, _admin_id(), 't2')]})
    replies.append({'content': [{'type': 'text', 'text': 'Both are ready.'}]})
    tickets, items = _tickets(), _items()
    r = write(admin, 'post', '/api/chat', {'message': 'Add the engineer and the admin to Fictional Lake House.'})
    assert r.status_code == 200, r.text
    assert len(seen) == 2                                    # the first step really was made before the second failed
    assert 'could not be drafted' in r.json()['reply'] and 'No record changed' in r.json()['reply']
    assert _tickets() == tickets and _items() == items and not r.json().get('item_id')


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
