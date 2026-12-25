"""Claude as the chat AI: what it is sent, what it refuses, and the personal task that used to end in "HTTP 400".
Fictional keys, people and work only. A scripted stand-in plays Claude: no network calls."""
from __future__ import annotations

import io
import json
from urllib import error

import pytest

from studioos import agent_loop, providers
from studioos.agent_providers import ADAPTERS
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_draft_wiring import _tool
from tests.test_v0914_chart_of_accounts import books

URL = 'https://api.anthropic.com/v1/messages'
KEY = 'sk-ant-fictional-test-key-4471'
MODEL = 'claude-haiku-5-5'
FORM = 'propose_timer_and_work_propose'
ASK = 'Create a personal task to call the bank tomorrow'
TOOLS = [{'name': 'look', 'description': 'Look', 'parameters': {'type': 'object', 'properties': {}}}]


def refused(code=400, kind='invalid_request_error', message='Fictional provider words'):
    body = json.dumps({'type': 'error', 'error': {'type': kind, 'message': message}}).encode()
    return error.HTTPError(URL, code, 'Refused', {}, io.BytesIO(body))


class Claude:
    """Claude thinks before it answers and signs each thought for the exact instructions and tools it was written under. A
    signed thought sent back under other instructions or tools is refused with HTTP 400, as the real service does."""

    def __init__(self, *turns):
        self.turns, self.bodies = list(turns), []

    @staticmethod
    def signature(body):
        words = body.get('system')
        words = words if isinstance(words, str) else ''.join(part['text'] for part in words or [])
        tools = [{k: v for k, v in t.items() if k != 'cache_control'} for t in body.get('tools') or []]
        return str(hash((words, json.dumps(tools, sort_keys=True))))

    def __call__(self, req, timeout=None):
        body = json.loads(req.data)
        self.bodies.append(body)
        for message in body.get('messages') or []:
            for block in message['content'] if isinstance(message['content'], list) else []:
                if block.get('type') == 'thinking' and block['signature'] != self.signature(body):
                    raise refused()
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        if isinstance(turn, Exception):
            raise turn
        content = [{'type': 'thinking', 'thinking': '', 'signature': self.signature(body)}, *turn]
        return Answer({'content': content, 'stop_reason': 'tool_use' if any(b['type'] == 'tool_use' for b in turn) else 'end_turn',
                       'usage': {'input_tokens': 900, 'output_tokens': 60}})


class Answer:
    def __init__(self, payload):
        self.raw = json.dumps(payload).encode()

    def read(self):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def say(text):
    return [{'type': 'text', 'text': text}]


@pytest.fixture
def claude(monkeypatch, tmp_path):
    for name, value in {'ANTHROPIC_API_KEY': KEY, 'ANTHROPIC_MODEL': MODEL, 'STUDIOOS_PROVIDER': 'claude', 'STUDIOOS_ENV': 'test',
                        'STUDIOOS_ALLOW_LIVE_AI': 'true', 'STUDIOOS_DAILY_USD_CAP': '5', 'STUDIOOS_MAX_PROMPT_BYTES': '60000',
                        'STUDIOOS_MODEL_RATES': json.dumps({f'claude:{MODEL}': {'input': '0.10', 'output': '0.50'}}),
                        'STUDIOOS_AGENT_CHAT': 'true', 'STUDIOOS_AGENT_DRAFTS': 'true', 'STUDIOOS_CHAT_CARDS': 'true',
                        'STUDIOOS_AI_USAGE_DB': str(tmp_path / 'usage.sqlite3')}.items():
        monkeypatch.setenv(name, value)
    for name in ('STUDIOOS_LIVE_TEST_ONLY', 'STUDIOOS_MAX_OUTPUT_TOKENS', 'STUDIOOS_CLAUDE_QUICK', 'STUDIOOS_CLAUDE_PROMPT_CACHE'):
        monkeypatch.delenv(name, raising=False)

    def play(*turns):
        model = Claude(*turns)
        monkeypatch.setattr(providers.request, 'urlopen', model)
        return model

    return play


def ask(client, message, **more):
    r = write(client, 'post', '/api/chat', {'message': message, **more})
    assert r.status_code == 200, r.text
    return r.json()


def loop(model, tools=None, execute=lambda name, args: '{}', **more):
    def post(url, headers, body):
        return providers._post_json(url, headers, body)
    return agent_loop.run(ADAPTERS['claude'], model=MODEL, system='S', question='q', tools=TOOLS if tools is None else tools,
                          execute=execute, post=post, key=KEY, **more)


# ---- the 400 ---------------------------------------------------------------------------------------------------------------

def test_opening_a_form_part_way_does_not_end_in_a_400(admin, claude):
    """The fault that was reported: Claude opened the form (a new tool), and its earlier signed thought was then refused."""
    books(admin)
    model = claude([_tool('open_form', {'forms': ['timer_and_work_propose']})],
                   [_tool(FORM, {'operation': 'create_task', 'title': 'Call the bank', 'personal': True}, 't2')],
                   say('I drafted it for you to check.'))
    reply = ask(admin, 'Put calling the bank on my own list')
    assert 'HTTP 400' not in reply['reply'] and personal_draft(reply)[0] == 'create_task', reply['reply']
    assert FORM not in [t['name'] for t in model.bodies[0]['tools']] and FORM in [t['name'] for t in model.bodies[1]['tools']]
    replayed = model.bodies[1]['messages'][1]['content']
    assert [b['type'] for b in replayed] == ['tool_use']                                  # the call stays, the old thought goes


def test_thoughts_are_kept_while_nothing_changed(claude):
    model = claude([_tool('look', {})], say('Done.'))
    assert loop(model) == 'Done.'
    assert [b['type'] for b in model.bodies[1]['messages'][1]['content']] == ['thinking', 'tool_use']


@pytest.mark.parametrize('reserve', [None, lambda name: True])
def test_the_notes_on_the_last_rounds_do_not_end_in_a_400(claude, reserve):
    model = claude(*[[_tool('look', {}, f't{n}')] for n in range(3)], say('Done.'))
    assert loop(model, max_rounds=4, reserve=reserve) == 'Done.'
    assert model.bodies[-1]['tool_choice'] == {'type': 'none'}


def test_any_other_400_hands_over_to_the_ordinary_chat(admin, claude):
    books(admin)
    model = claude(refused(), say(json.dumps({'intent': 'create_task', 'data': {'title': 'Call the bank'}})))
    reply = ask(admin, ASK)
    assert 'HTTP 400' not in reply['reply'] and personal_draft(reply)[0] == 'create_task', reply['reply']
    assert len(model.bodies) == 2 and 'tools' not in model.bodies[1]


def test_half_a_form_is_never_acted_on(claude, monkeypatch):
    ran = []
    monkeypatch.setattr(providers, '_post_json', lambda *a: {'stop_reason': 'max_tokens', 'content': [_tool('look', {'title': 'Call'})]})
    with pytest.raises(agent_loop.AgentError, match='cut off'):
        loop(None, execute=lambda name, args: ran.append(name) or '{}')
    assert ran == []


def test_the_reason_is_kept_short_and_never_repeats_the_providers_words(claude):
    claude(refused())
    with pytest.raises(RuntimeError) as caught:
        providers._post_json(URL, {}, {})
    assert str(caught.value) == 'AI provider returned HTTP 400 (invalid_request_error)'
    assert 'New menu' in providers.friendly_ai_error(caught.value)


def test_an_empty_account_is_named_in_plain_words(claude):
    claude(refused(message='Your credit balance is too low to access the Anthropic API.'))
    with pytest.raises(RuntimeError) as caught:
        providers._post_json(URL, {}, {})
    assert 'run out of credit' in providers.friendly_ai_error(caught.value)


# ---- a personal task, start to finish ----------------------------------------------------------------------------------------

def personal_draft(reply):
    item = reply['preview']['items'][0]
    return item['item_type'], item['after']


def test_a_personal_task_is_drafted_without_asking_for_a_project_and_saves(admin, claude):
    books(admin)
    model = claude([_tool(FORM, {'operation': 'create_task', 'title': 'Call the bank', 'personal': True})], say('Ready for you to check.'))
    before = _tickets()
    reply = ask(admin, ASK)
    kind, after = personal_draft(reply)
    assert kind == 'create_task' and after['task_type'] == 'personal' and not after.get('project')
    assert after['assignee'] and 'personal' in after['tags']
    assert _tickets() == before + 1 and admin.get('/api/tasks').json() == []               # only a draft so far
    assert len(model.bodies) == 2                                                          # the form was open from the start
    r = write(admin, 'post', f"/api/tickets/{reply['ticket_id']}/approve-and-save", {'confirmed': []})
    assert r.status_code == 200, r.text
    (task,) = admin.get('/api/tasks').json()
    assert task['title'] == 'Call the bank' and task['project_id'] is None


def test_a_project_in_view_does_not_turn_a_personal_task_into_a_project_task(admin, claude):
    project_id, _ = books(admin)
    model = claude([_tool(FORM, {'operation': 'create_task', 'title': 'Call the bank', 'personal': True, 'project_id': project_id})], say('Ready.'))
    _, after = personal_draft(ask(admin, ASK, project_id=project_id))
    assert after['task_type'] == 'personal' and not after.get('project')
    assert 'Fictional Project A' not in model.bodies[0]['messages'][-1]['content']


def test_a_task_with_no_project_and_not_personal_is_still_asked_about(admin, claude):
    books(admin)
    before = _tickets()
    model = claude([_tool(FORM, {'operation': 'create_task', 'title': 'Check tiles'})], say('Which project is it for?'))
    reply = ask(admin, 'Create a task to check tiles')
    assert 'Which project' in reply['reply'] and _tickets() == before
    assert 'Which project is this task for?' in json.dumps(model.bodies[1]['messages'][-1])


@pytest.mark.parametrize('data', [{'title': 'Call the bank'}, {'title': 'Call the bank', 'task_type': 'Personal task', 'project': 'Fictional Project A'}])
def test_the_ordinary_chat_drafts_a_personal_task_too(admin, claude, monkeypatch, data):
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'false')
    books(admin)
    claude(say(json.dumps({'intent': 'create_task', 'data': data})))
    reply = ask(admin, ASK)
    kind, after = personal_draft(reply)
    assert kind == 'create_task' and after['task_type'] == 'personal' and not after.get('project') and after['assignee']


def test_a_viewer_still_cannot_draft_one(admin, claude):
    from tests.test_v0100_one_graph import add_user, client_for
    books(admin)
    add_user(admin, 'fictional.viewer', 'viewer')
    claude([_tool(FORM, {'operation': 'create_task', 'title': 'Call the bank', 'personal': True})], say('Your role cannot do that.'))
    before = _tickets()
    ask(client_for('fictional.viewer'), ASK)
    assert _tickets() == before


@pytest.mark.parametrize('message,form', [
    (ASK, ['timer_and_work_propose']), ('remind me to pay the electrician', ['timer_and_work_propose']),
    ('add a new vendor', ['project_and_work_manage']), ('How many tasks are open?', []), ('What did the client say?', []), ('', []),
])
def test_only_a_plain_request_opens_its_form_early(message, form):
    from studioos.agent_drafts import forms_asked_for
    assert forms_asked_for(message) == form


# ---- quicker answers -----------------------------------------------------------------------------------------------------------

def test_the_fixed_part_is_marked_for_reuse_only_when_its_price_is_known(admin, claude, monkeypatch):
    books(admin)
    monkeypatch.setenv('STUDIOOS_CLAUDE_PROMPT_CACHE', 'true')
    model = claude(say('Done.'))
    ask(admin, ASK)
    assert isinstance(model.bodies[-1]['system'], str) and 'cache_control' not in json.dumps(model.bodies[-1])
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', json.dumps({f'claude:{MODEL}': {
        'input': '0.10', 'output': '0.50', 'cache_read': '0.01', 'cache_write': '0.125'}}))
    ask(admin, ASK)
    body = model.bodies[-1]
    assert body['system'][0]['cache_control'] == {'type': 'ephemeral'}
    marked = [i for i, t in enumerate(body['tools']) if 'cache_control' in t]
    assert marked == [len(body['tools']) - 2] and body['tools'][-1]['name'] == FORM        # the opened form comes after the mark


@pytest.mark.parametrize('model,switch,sent', [
    (MODEL, 'true', {'output_config': {'effort': 'low'}}), (MODEL, 'false', {}),
    ('claude-haiku-4-5', 'true', {}), ('claude-opus-5-5', 'true', {'output_config': {'effort': 'low'}}), ('fictional', 'true', {}),
])
def test_quicker_answers_is_a_switch_and_skips_models_that_refuse_it(admin, monkeypatch, model, switch, sent):
    monkeypatch.setenv('STUDIOOS_CLAUDE_QUICK', switch)
    assert providers.claude_speed(model) == sent


def test_thinking_gets_the_whole_reply_limit_the_owner_set(admin, claude, monkeypatch):
    books(admin)
    monkeypatch.setenv('STUDIOOS_MAX_OUTPUT_TOKENS', '2500')
    model = claude(say('Done.'))
    ask(admin, ASK)
    assert model.bodies[0]['max_tokens'] == 2500


# ---- the ordinary chat and the Settings buttons ----------------------------------------------------------------------------------

def test_a_message_goes_to_claude_with_masking_and_limits(admin, claude):
    model = claude(say(json.dumps({'intent': 'query_projects', 'data': {}})))
    assert providers.extract('Show projects. Call 9876543210', [{'name': 'Lake House'}], 'claude')['intent'] == 'query_projects'
    (body,) = model.bodies
    assert body['model'] == MODEL and body['max_tokens'] == 1800 and 'tools' not in body and 'temperature' not in body
    assert '9876543210' not in json.dumps(body)


def test_no_call_without_a_price_or_with_live_ai_off(admin, claude, monkeypatch):
    model = claude(say('{}'))
    monkeypatch.setenv('STUDIOOS_ALLOW_LIVE_AI', 'false')
    with pytest.raises(RuntimeError, match='Live AI is off'):
        providers.extract('Hello', [], 'claude')
    monkeypatch.setenv('STUDIOOS_ALLOW_LIVE_AI', 'true')
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', '{}')
    with pytest.raises(RuntimeError, match='pricing'):
        providers.extract('Hello', [], 'claude')
    assert model.bodies == []


def test_the_connection_test_works_and_explains_a_rejected_key(admin, claude):
    claude(say('OK'))
    body = write(admin, 'post', '/api/settings/provider/test', {'provider': 'claude'}).json()
    assert body['ok'] is True and 'Claude' in body['message']
    claude(refused(401, 'authentication_error'))
    body = write(admin, 'post', '/api/settings/provider/test', {'provider': 'claude'}).json()
    assert body['ok'] is False and 'rejected the API key' in body['message'] and KEY not in json.dumps(body)


# ---- Groq is gone ------------------------------------------------------------------------------------------------------------------

def test_groq_is_no_longer_offered_and_an_old_choice_of_it_breaks_nothing(admin, monkeypatch):
    from studioos.db import Config, SessionLocal
    settings = admin.get('/api/settings').json()
    assert 'groq' not in json.dumps(settings).lower()
    assert write(admin, 'post', '/api/settings/provider', {'provider': 'groq'}).status_code == 400
    assert write(admin, 'post', '/api/settings/provider/config', {'provider': 'groq', 'api_key': 'fictional-key'}).status_code == 400
    with SessionLocal() as db:                       # an installation that had picked it before the update
        row = db.get(Config, 'provider') or Config(key='provider')
        row.value = 'groq'
        db.add(row)
        db.commit()
    assert admin.get('/api/settings').json()['provider'] == 'demo'
    assert 'AI provider' not in ask(admin, 'Show projects')['reply']
