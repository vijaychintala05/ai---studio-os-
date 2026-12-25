"""Chat failures seen on the test copy: a refused request ended the whole turn with a code (HTTP 400), the
Books report tool demanded a field the report name already implies, and a project in view narrowed company-wide questions
("Show my projects" listed one project). Scripted model, fictional data only."""
from __future__ import annotations

import io
import json
from types import SimpleNamespace
from urllib import error

import pytest

from studioos import agent_loop, agent_reports, providers
from tests.conftest import write
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)


class Adapter:
    url = 'https://example.invalid/{model}'

    def __init__(self):
        self.systems = []

    def headers(self, key):
        return {}

    def start(self, text):
        return [text]

    def request(self, model, system, messages, tools, max_tokens, allow_calls=True):
        self.systems.append(system)
        return {}

    def parse(self, reply):
        return SimpleNamespace(calls=[], text=reply['text'])

    def append(self, messages, turn, results):
        return messages


def test_a_refused_request_hands_over_at_once_instead_of_being_sent_again():
    """This used to be sent a second time with a note, which only helped with Groq (it checked the form itself). Groq is gone; the
    same request would only be refused again, so the ordinary chat takes over."""
    sent = []

    def post(url, headers, body):
        sent.append(1)
        raise RuntimeError('AI provider returned HTTP 400 (invalid_request_error)')

    with pytest.raises(agent_loop.AgentError):
        agent_loop.run(Adapter(), model='m', system='S', question='q', tools=[], execute=lambda n, a: '{}', post=post, key='k')
    assert len(sent) == 1


@pytest.mark.parametrize('code', [401, 429, 500])
def test_any_other_provider_error_is_still_told_to_the_person(code):
    def post(url, headers, body):
        raise RuntimeError(f'AI provider returned HTTP {code}')

    with pytest.raises(RuntimeError, match=str(code)) as caught:
        agent_loop.run(Adapter(), model='m', system='S', question='q', tools=[], execute=lambda n, a: '{}', post=post, key='k')
    assert not isinstance(caught.value, agent_loop.AgentError)


def test_the_provider_error_code_is_kept_and_its_message_is_not(monkeypatch):
    body = json.dumps({'error': {'code': 'tool_use_failed', 'message': 'secret client name Fictional Pvt Ltd'}}).encode()

    def refuse(req, timeout=0):
        raise error.HTTPError('u', 400, 'Bad', {}, io.BytesIO(body))

    monkeypatch.setattr(providers.request, 'urlopen', refuse)
    with pytest.raises(RuntimeError) as caught:
        providers._post_json('https://example.invalid', {}, {})
    assert str(caught.value) == 'AI provider returned HTTP 400 (tool_use_failed)'


def test_a_failing_lookup_is_logged_for_the_server_and_plain_for_the_model(caplog):
    def boom(name, args):
        raise ValueError('table missing')

    with caplog.at_level('ERROR', logger='studioos.agent'):
        result = agent_loop._safe(boom, 'query', {})
    assert json.loads(result) == {'error': 'That lookup could not be run.'}
    assert 'lookup query failed' in caplog.text and 'table missing' in caplog.text


def test_the_books_report_tool_does_not_demand_the_action_and_infers_it():
    admin = SimpleNamespace(role='admin')
    tool = agent_reports.tool_for(admin)
    assert tool['parameters']['required'] == ['report']
    assert agent_reports._actions_for(admin, 'gst_summary') == ['books_reports']      # one action offers it: no need to say which
    assert len(agent_reports._actions_for(admin, 'trial_balance')) == 2              # two do: the model must choose
    assert agent_reports._actions_for(admin, 'not_a_report') == []
    asked = agent_reports.run(None, admin, {'report': 'trial_balance'}, 0)
    assert 'books_reports' in asked['error'] and 'ledger_reports' in asked['error']


@pytest.mark.parametrize('message', ['Show my projects', 'Open company gst details', 'Show pending approvals', 'list all projects'])
def test_company_wide_questions_are_not_narrowed_to_the_project_in_view(message):
    from studioos import main
    assert main._PORTFOLIO_WIDE.search(message)


@pytest.mark.parametrize('message', ['Show my open tasks', 'What is overdue?', 'Who is on site today?'])
def test_questions_about_the_project_in_view_are_still_narrowed(message):
    from studioos import main
    assert not main._PORTFOLIO_WIDE.search(message)


def test_the_project_in_view_is_not_added_to_show_my_projects(admin, world, monkeypatch):  # noqa: F811
    from studioos import agent_chat, main
    seen = []
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_PROVIDER', 'claude')
    monkeypatch.setattr(providers, 'resolve_credentials', lambda provider, db=None: ('fictional-key', 'claude-haiku-5-5', ''))
    monkeypatch.setattr(main, '_agent_reply', lambda db, user, msg, *a, **k: seen.append(msg) or ('ok', [], None, {}))
    with __import__('studioos.db', fromlist=['SessionLocal']).SessionLocal() as db:
        from studioos.db import Project
        pid = db.query(Project).filter(Project.name == 'Fictional Lake House').one().id
    write(admin, 'post', '/api/chat', {'message': 'Show my projects', 'project_id': pid})
    write(admin, 'post', '/api/chat', {'message': 'Show my open tasks', 'project_id': pid})
    assert seen == ['Show my projects', 'Show my open tasks for Fictional Lake House']   # company-wide left alone; the rest narrowed
