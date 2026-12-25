"""Metered chat using real limits, fictional data and a scripted provider transport."""
import json

import pytest
from sqlalchemy import func, select

from studioos import providers
from studioos.db import ProjectMember, SessionLocal
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_draft_wiring import _admin_id, _ids, _tool
from tests.test_data_workspace import world  # noqa: F401


@pytest.fixture
def metered(monkeypatch):
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    monkeypatch.setenv('STUDIOOS_PROVIDER', 'claude')
    monkeypatch.setenv('STUDIOOS_ALLOW_LIVE_AI', 'true')
    monkeypatch.setenv('STUDIOOS_ENV', 'test')  # the real-use gate only opens in the live or test environment
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '10')
    monkeypatch.setenv('STUDIOOS_MAX_PROMPT_BYTES', '30000')
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', '{"claude:fictional-review":{"input":1,"output":1}}')
    monkeypatch.setattr(providers, 'resolve_credentials', lambda *a, **k: ('fictional-key', 'fictional-review', ''))
    script = []
    requests = []

    def post(url, headers, body):
        requests.append(len(json.dumps(body, ensure_ascii=False).encode()))
        return {'id': 'fictional-reply', 'usage': {'input_tokens': 100, 'output_tokens': 20},
                'content': script.pop(0)(body)}

    monkeypatch.setattr(providers, '_post_json', post)
    return script, requests


def _result(body):
    return json.loads(body['messages'][-1]['content'][0]['content'])['untrusted_records']


def test_metered_chat_describes_and_queries_without_a_ticket(admin, world, metered):
    script, requests = metered

    def describe(body):
        assert 'tasks' in _result(body)['table_names']
        return [_tool('describe_data', {'tables': ['tasks']}, 't2')]

    def query(body):
        schema = _result(body)
        assert 'tasks' in str(schema) and 'status' in str(schema)
        return [_tool('query', {'sql': 'SELECT COUNT(*) AS open_tasks FROM tasks WHERE status = \'open\''}, 't3')]

    def answer(body):
        count = _result(body)['rows'][0][0]
        assert count == 1
        return [{'type': 'text', 'text': f'{count} task is open.'}]

    script.extend([lambda _: [_tool('describe_data', {})], describe, query, answer])
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'How many tasks are open?'})
    assert r.status_code == 200
    assert r.json()['reply'] == '1 task is open.', (r.json()['reply'], requests)
    assert len(requests) == 4 and max(requests) <= 30_000
    assert _tickets() == before


def test_metered_chat_lookup_then_draft_saves_only_after_approval(admin, world, metered):
    script, requests = metered
    project_id, _ = _ids()
    user_id = _admin_id()

    def lookup_and_open(body):
        assert 'propose_project_members_admin' not in {t['name'] for t in body['tools']}     # not before the form is opened
        return [_tool('query', {'sql': "SELECT id FROM projects WHERE name = 'Fictional Lake House'"}, 't2'),
                _tool('open_form', {'forms': ['project_members_admin']}, 't3')]

    def draft(body):
        assert 'propose_project_members_admin' in {t['name'] for t in body['tools']}
        results = {c['tool_use_id']: json.loads(c['content'])
                   for c in body['messages'][-1]['content'] if c.get('type') == 'tool_result'}
        assert results['t2']['untrusted_records']['rows'] == [[project_id]]
        assert 'Nothing has been saved' in results['t3']['status']
        return [_tool('propose_project_members_admin',
                      {'operation': 'assign_member', 'project_id': project_id, 'user_id': user_id}, 't4')]

    def membership_count():
        with SessionLocal() as db:
            return db.scalar(select(func.count()).select_from(ProjectMember).where(
                ProjectMember.project_id == project_id, ProjectMember.user_id == user_id))

    script.extend([
        lambda _: [_tool('describe_data', {'tables': ['projects']})],
        lookup_and_open,
        draft,
        lambda _: [{'type': 'text', 'text': 'Ready for approval.'}],
    ])
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Add me to Fictional Lake House.'})
    assert r.status_code == 200
    assert r.json().get('item_id'), (r.json()['reply'], requests)
    assert len(requests) == 4 and max(requests) <= 30_000
    assert _tickets() == before + 1 and membership_count() == 0
    saved = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
    assert saved.is_success, saved.text
    assert membership_count() == 1


def test_metered_chat_respects_a_lower_configured_limit(admin, world, metered, monkeypatch):
    script, requests = metered
    monkeypatch.setenv('STUDIOOS_MAX_PROMPT_BYTES', '1000')
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'How many tasks are open?'})
    assert 'exceeds configured text-only byte limit' in r.json()['reply']
    assert requests == [] and _tickets() == before


@pytest.mark.parametrize(('provider', 'reply'), [
    ('openai', {'choices': [{'message': {'content': 'Fictional answer.'}}],
                'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}),
    ('gemini', {'candidates': [{'content': {'parts': [{'text': 'Fictional answer.'}]}}],
                'usageMetadata': {'promptTokenCount': 100, 'candidatesTokenCount': 20}}),
])
def test_other_adapters_pass_usage_to_meter(admin, world, metered, monkeypatch, provider, reply):
    _, requests = metered
    monkeypatch.setenv('STUDIOOS_PROVIDER', provider)
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', json.dumps(
        {f'{provider}:fictional-review': {'input': 1, 'output': 1}}))

    def post(url, headers, body):
        requests.append(body)
        return reply

    monkeypatch.setattr(providers, '_post_json', post)
    result = write(admin, 'post', '/api/chat', {'message': 'How many tasks are open?'})
    assert result.json()['reply'] == 'Fictional answer.'
    assert len(requests) == 1


def test_a_change_request_still_fits_after_large_lookups(admin, world, metered):
    """Seen with a live model: "Create a project ..." was refused at the size limit after a few lookups."""
    script, requests = metered
    sent = []

    def turn(name, args, ident):
        def play(body):
            sent.append({t['name'] for t in body['tools']})
            # a live model sends its thinking notes back with every lookup, which takes room too
            return [{'type': 'thinking', 'thinking': 'Fictional notes. ' * 120, 'signature': 's'}, _tool(name, args, ident)]
        return play

    def ask(body):
        sent.append({t['name'] for t in body['tools']})
        return [{'type': 'text', 'text': 'Which company is this for?'}]

    script.extend([turn('describe_data', {'tables': ['projects', 'parties', 'companies', 'tasks']}, 't1'),
                   turn('describe_data', {'tables': ['users', 'sales_invoices']}, 't2'), ask])
    r = write(admin, 'post', '/api/chat', {'message': 'Create a project called Fictional Villa for client Fictional Asha, budget 50 lakh'})
    assert r.json()['reply'] == 'Which company is this for?', (r.json()['reply'], requests)
    assert max(requests) <= 30_000
    assert {'query', 'describe_data', 'open_form', 'propose_project_and_work_manage'} <= sent[-1]
