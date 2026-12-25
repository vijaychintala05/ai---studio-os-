"""The agent receives a short list of forms and opens only the ones a message needs, so every request stays well under
the prompt size limit (ai_usage.reserve). Before this, an Admin's first request was about 29,500 bytes against the
default 30,000, and any lookup round was refused. Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

import json

from studioos import agent_drafts, agent_loop
from studioos.db import SessionLocal, User
from tests.conftest import write
from tests.test_agent_work_notes import _lake_house, _login, _newest_item, _text, _tool, drafts, model  # noqa: F401
from tests.test_agent_chat_wiring import _tickets
from tests.test_data_workspace import world  # noqa: F401

DEFAULT_LIMIT = 30_000


def _size(body):
    return len(json.dumps(body, ensure_ascii=False).encode('utf-8'))


def _open(*forms, call_id='o1'):
    return {'type': 'tool_use', 'id': call_id, 'name': agent_drafts.OPEN_FORM, 'input': {'forms': list(forms)}}


def test_an_admin_first_request_lists_forms_without_their_fields(admin, world, model, drafts):  # noqa: F811
    # A request that may change something: a plain question is offered reading tools only (test_sensy_answers.py).
    replies, bodies = model
    replies.append(_text('Which task should I change?'))
    r = write(admin, 'post', '/api/chat', {'message': 'Fictional Lake House client wants a teak railing.'})
    assert r.status_code == 200, r.text
    names = [t['name'] for t in bodies[0]['tools']]
    assert agent_drafts.OPEN_FORM in names
    always = {'propose_work_hub_change', 'propose_bulk_task_reassignment', 'propose_task_distribution'}   # small, always offered
    assert not [n for n in names if n.startswith(agent_drafts.PREFIX) and n not in always]
    opener = next(t for t in bodies[0]['tools'] if t['name'] == agent_drafts.OPEN_FORM)
    forms = opener['input_schema']['properties']['forms']['items']['enum']
    assert 'timer_and_work_propose' in forms and 'supplier_bill_draft' in forms
    # Room left for lookups: under three quarters of the default limit (about 29,500 bytes before forms were opened on
    # demand; the chat's own lookups and project tools bring the first request to about 19,000).
    assert _size(bodies[0]) < DEFAULT_LIMIT * 3 // 4


def test_an_opened_form_is_offered_next_and_the_draft_waits_for_approval(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    project_id, _ = _lake_house()
    replies.append({'content': [_open('timer_and_work_propose')]})
    replies.append({'content': [_tool({'operation': 'project_note', 'project_id': project_id,
                                       'note': 'Client wants a fictional teak railing.'})]})
    replies.append(_text('A project note is ready to approve.'))
    tickets = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Fictional Lake House client wants a teak railing.'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id') and _tickets() == tickets + 1
    kind, data, _ = _newest_item()
    assert kind == 'site_update' and data == {'project': project_id, 'note': 'Client wants a fictional teak railing.'}
    assert 'propose_timer_and_work_propose' not in [t['name'] for t in bodies[0]['tools']]
    assert 'propose_timer_and_work_propose' in [t['name'] for t in bodies[1]['tools']]
    assert 'Form ready' in json.dumps(bodies[1]['messages'][-1])
    assert all(_size(body) < DEFAULT_LIMIT * 3 // 4 for body in bodies), [_size(body) for body in bodies]


def test_a_lookup_an_opened_form_a_proposal_and_an_answer_fit_in_one_message(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    project_id, _ = _lake_house()
    replies.append({'content': [{'type': 'tool_use', 'id': 'q1', 'name': 'describe_data', 'input': {}},
                                _open('timer_and_work_propose', call_id='o2')]})
    replies.append({'content': [{'type': 'tool_use', 'id': 'q2', 'name': 'query',
                                 'input': {'sql': "select id from projects where name = 'Fictional Lake House'"}}]})
    replies.append({'content': [_tool({'operation': 'project_note', 'project_id': project_id,
                                       'note': 'Fictional skirting to match the doors.'})]})
    replies.append(_text('A project note is ready to approve.'))
    r = write(admin, 'post', '/api/chat', {'message': 'Note that the Lake House skirting should match the doors.'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id')
    assert len(bodies) == 4 <= agent_loop.MAX_ROUNDS_WITH_FORMS
    assert all(_size(body) < DEFAULT_LIMIT for body in bodies)


def test_only_the_person_s_own_forms_can_be_opened(world, drafts):  # noqa: F811
    with SessionLocal() as db:
        site = db.query(User).filter(User.username == 'site.dw').one()
        forms = {t['name']: t for t in agent_drafts.strip_internal(agent_drafts.tools_for(site))}
    assert forms and 'propose_supplier_bill_draft' not in forms
    opener = agent_drafts.open_form_tool(site, forms)
    assert 'supplier_bill_draft' not in opener['parameters']['properties']['forms']['items']['enum']
    tools = []
    assert 'error' in agent_drafts.open_forms({'forms': ['supplier_bill_draft']}, forms, tools) and tools == []
    assert 'error' in agent_drafts.open_forms({}, forms, tools) and tools == []
    result = agent_drafts.open_forms({'forms': ['timer_and_work_propose', 'supplier_bill_draft']}, forms, tools)
    assert [t['name'] for t in tools] == ['propose_timer_and_work_propose']
    assert result['not_available'] == ['supplier_bill_draft']
    agent_drafts.open_forms({'forms': 'timer_and_work_propose'}, forms, tools)     # opening twice adds it once
    assert [t['name'] for t in tools] == ['propose_timer_and_work_propose']


def test_with_drafts_off_there_is_no_form_list(admin, world, model, monkeypatch):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'false')
    replies, bodies = model
    replies.append(_text('There are two open tasks.'))
    r = write(admin, 'post', '/api/chat', {'message': 'How many open tasks does Fictional Lake House have?'})
    assert r.status_code == 200, r.text
    assert bodies and agent_drafts.OPEN_FORM not in [t['name'] for t in bodies[0]['tools']]
