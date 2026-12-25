"""The agent's tool loop, for each provider's wire format, with a scripted model. No live AI is called.
Fictional data only."""
from __future__ import annotations

import json

import pytest

from studioos import agent_chat, agent_loop, agent_tools, data_workspace
from studioos.agent_providers import ADAPTERS, ReplyError
from studioos.privacy_mask import Masker
from tests.test_data_workspace import _workspace, world  # noqa: F401  (fixture and fictional data)


class Script:
    """Replies in order. Records every request body it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.bodies = []

    def __call__(self, url, headers, body):
        self.bodies.append(json.dumps(body, ensure_ascii=False))
        return self.replies.pop(0)


def anthropic_call(name, args, ident='t1'):
    return {'content': [{'type': 'tool_use', 'id': ident, 'name': name, 'input': args}]}


def anthropic_text(text):
    return {'content': [{'type': 'text', 'text': text}]}


def openai_call(name, args, ident='c1'):
    return {'choices': [{'message': {'content': None, 'tool_calls': [
        {'id': ident, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}}]}


def openai_text(text):
    return {'choices': [{'message': {'content': text}}]}


def gemini_call(name, args):
    return {'candidates': [{'content': {'role': 'model', 'parts': [{'functionCall': {'name': name, 'args': args}}]}}]}


def gemini_text(text):
    return {'candidates': [{'content': {'role': 'model', 'parts': [{'text': text}]}}]}


def run_loop(provider, replies, executor=None, max_rounds=4):
    script = Script(replies)
    calls = []

    def execute(name, args):
        calls.append((name, args))
        return executor(name, args) if executor else json.dumps({'ok': True})

    text = agent_loop.run(ADAPTERS[provider], model='m', system='S', question='How many tasks?',
                          tools=agent_tools.TOOLS, execute=execute, post=script, key='k', max_rounds=max_rounds)
    return text, script, calls


@pytest.mark.parametrize('provider,call,text', [
    ('claude', anthropic_call, anthropic_text),
    ('openai', openai_call, openai_text),
    ('gemini', gemini_call, gemini_text),
])
def test_one_tool_then_answer(provider, call, text):
    text_out, script, calls = run_loop(provider, [call('describe_data', {}), text('Two tasks are open.')])
    assert text_out == 'Two tasks are open.'
    assert calls == [('describe_data', {})]
    assert len(script.bodies) == 2
    # the second request carries the tool result back to the model
    assert 'ok' in script.bodies[1] and script.bodies[1] != script.bodies[0]


def test_anthropic_request_shape_offers_tools_and_system():
    _, script, _ = run_loop('claude', [anthropic_text('Done.')])
    body = json.loads(script.bodies[0])
    assert body['system'] == 'S' and body['model'] == 'm'
    assert {t['name'] for t in body['tools']} == {'describe_data', 'sample', 'show', 'query'}
    assert all('input_schema' in t for t in body['tools'])


def test_openai_request_shape_offers_function_tools():
    _, script, _ = run_loop('openai', [openai_text('Done.')])
    body = json.loads(script.bodies[0])
    assert body['messages'][0] == {'role': 'system', 'content': 'S'}
    assert body['tools'][0]['type'] == 'function' and 'parameters' in body['tools'][0]['function']


def test_gemini_result_is_sent_as_a_function_response():
    _, script, _ = run_loop('gemini', [gemini_call('query', {'sql': 'SELECT 1'}), gemini_text('One.')])
    second = json.loads(script.bodies[1])
    response_part = second['contents'][-1]['parts'][0]
    assert response_part['functionResponse']['name'] == 'query'


def test_the_loop_stops_at_the_round_limit_and_forbids_calls_on_the_last_round():
    replies = [anthropic_call('describe_data', {}, ident=f't{i}') for i in range(4)]
    text, script, _ = run_loop('claude', replies, max_rounds=4)
    assert text == agent_loop.LIMIT_REPLY
    last = json.loads(script.bodies[-1])
    # Anthropic needs the tools listed once earlier turns hold tool blocks; the model is just told not to call
    assert last['tools'] and last['tool_choice'] == {'type': 'none'}
    assert 'tool_choice' not in json.loads(script.bodies[0])


@pytest.mark.parametrize('provider,call,check', [
    ('openai', openai_call, lambda b: b['tool_choice'] == 'none'),
    ('gemini', gemini_call, lambda b: b['toolConfig']['functionCallingConfig']['mode'] == 'NONE'),
])
def test_other_providers_forbid_calls_on_the_last_round(provider, call, check):
    replies = [call('describe_data', {}) for _ in range(2)]
    _, script, _ = run_loop(provider, replies, max_rounds=2)
    assert check(json.loads(script.bodies[-1]))


def test_every_tool_call_gets_a_result_even_beyond_the_per_round_limit():
    many = {'content': [{'type': 'tool_use', 'id': f't{i}', 'name': 'describe_data', 'input': {}} for i in range(6)]}
    text, script, calls = run_loop('claude', [many, anthropic_text('Done.')])
    assert text == 'Done.' and len(calls) == agent_loop.MAX_CALLS_PER_ROUND
    sent = json.loads(script.bodies[1])['messages'][-1]['content']
    assert [r['tool_use_id'] for r in sent] == [f't{i}' for i in range(6)]


def test_a_failing_tool_returns_an_error_to_the_model_and_the_turn_goes_on():
    def boom(name, args):
        raise RuntimeError('database detail that must not leak')

    text, script, _ = run_loop('openai', [openai_call('query', {'sql': 'x'}), openai_text('I could not check that.')],
                               executor=boom)
    assert text == 'I could not check that.'
    assert 'database detail' not in script.bodies[1]
    assert 'could not be run' in script.bodies[1]


def test_unknown_tool_is_refused_not_run(world):  # noqa: F811
    from studioos.db import SessionLocal
    from sqlalchemy import select
    from studioos.db import User
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'manager.dw'))
        ws = data_workspace.build(db, user)
    try:
        result = json.loads(agent_tools.executor(ws, Masker([]))('delete_everything', {}))
        assert 'error' in result
    finally:
        ws.close()


def test_a_bad_reply_shape_is_an_agent_error_not_a_crash():
    with pytest.raises(agent_loop.AgentError):
        run_loop('claude', [{'nothing': True}])


def test_an_empty_final_answer_is_an_error():
    with pytest.raises(agent_loop.AgentError):
        run_loop('openai', [{'choices': [{'message': {'content': '  '}}]}])


def test_bad_tool_arguments_are_a_reply_error():
    with pytest.raises(ReplyError):
        ADAPTERS['openai'].parse({'choices': [{'message': {'tool_calls': [
            {'id': 'c', 'type': 'function', 'function': {'name': 'query', 'arguments': '{not json'}}]}}]})


def test_the_model_never_sees_a_real_client_name(world, admin):  # noqa: F811
    from studioos.db import SessionLocal
    from sqlalchemy import select
    from studioos.db import User
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'manager.dw'))
        script = Script([anthropic_text('Mehta is the client.')])
        masker_names = ['Fictional Client Mehta']
        ws = data_workspace.build(db, user)
        try:
            text = agent_loop.run(
                ADAPTERS['claude'], model='m', system='S', question='Who is the client?',
                tools=agent_tools.TOOLS, execute=agent_tools.executor(ws, Masker(masker_names)),
                post=script, key='k')
        finally:
            ws.close()
    assert 'Fictional Client Mehta' not in script.bodies[0]
    assert text


def test_a_placeholder_in_the_model_query_is_restored_before_it_runs(world):  # noqa: F811
    from studioos.db import SessionLocal
    from sqlalchemy import select
    from studioos.db import User
    masker = Masker(['Fictional Client Mehta'])
    placeholder = masker.mask_values('Fictional Client Mehta')
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'manager.dw'))
        ws = data_workspace.build(db, user)
    try:
        run = agent_tools.executor(ws, masker)
        result = json.loads(run('query', {'sql': f"SELECT name FROM parties WHERE name = '{placeholder}'"}))
        assert 'error' not in result
    finally:
        ws.close()


def test_agent_is_off_by_default_and_never_for_a_change(monkeypatch):
    monkeypatch.delenv('STUDIOOS_AGENT_CHAT', raising=False)
    assert agent_chat.enabled('claude', 'How many tasks are open?') is False
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    assert agent_chat.enabled('claude', 'How many tasks are open?') is True
    assert agent_chat.enabled('claude', 'Create a task for Fictional Lake House') is False
    assert agent_chat.enabled('demo', 'How many tasks are open?') is False


def test_end_to_end_answer_from_the_private_copy(world, monkeypatch):  # noqa: F811
    from studioos.db import SessionLocal
    from sqlalchemy import select
    from studioos.db import User
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    script = Script([
        anthropic_call('query', {'sql': "SELECT COUNT(*) FROM tasks WHERE status NOT IN ('done','closed','cancelled')"}),
        anthropic_text('One task is open.'),
    ])
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'manager.dw'))
        answer, blocks = agent_chat.answer(db, user, 'How many tasks are open?', 'claude', model='m', key='k', post=script)
    assert answer == 'One task is open.' and blocks == []
    assert 'untrusted_records' in script.bodies[1]   # the result came back wrapped as data


def test_an_older_lookup_result_is_shortened_rather_than_failing_on_size():
    """A long request used to stop at the size limit. The newest result stays whole; older ones are left out."""
    from studioos import agent_loop, agent_providers

    adapter = agent_providers.ADAPTERS['claude']
    replies = [[{'type': 'tool_use', 'id': 't1', 'name': 'query', 'input': {}}],
               [{'type': 'tool_use', 'id': 't2', 'name': 'query', 'input': {}}],
               [{'type': 'text', 'text': 'Done.'}]]
    sent = []

    def post(url, headers, body):
        sent.append(body)
        return {'content': replies.pop(0)}

    results = iter(['FIRST ' + 'x' * 3000, 'SECOND ' + 'y' * 3000])
    text = agent_loop.run(adapter, model='claude-haiku-5-5', system='s', question='q', tools=[],
                          execute=lambda *a: next(results), post=post, key='k',
                          fits=lambda body: len(str(body['messages'])) < 5000)
    assert text == 'Done.'
    last = str(sent[-1]['messages'])
    assert 'SECOND ' in last and 'FIRST ' not in last and 'left out to make room' in last
