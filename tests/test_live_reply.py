"""An answer is shown while it is written, and what is shown can never outlive or outrank the saved answer.
Scripted provider streams, fictional data, no network."""
from __future__ import annotations

import io
import json

import pytest
from sqlalchemy import select, update

from studioos import ai_turns, live_reply, provider_stream, providers, turn_worker
from studioos.agent_providers import ADAPTERS
from studioos.ai_turn_models import AiTurn, AiTurnEvent
from studioos.db import ChatMessage, SessionLocal
from tests.conftest import write
from tests.test_agent_work_notes import drafts, model  # noqa: F401  (fixtures)
from tests.test_data_workspace import world  # noqa: F401


def _lines(*events, done=False):
    text = ''.join(f'data: {json.dumps(e)}\n\n' for e in events) + ('data: [DONE]\n\n' if done else '')
    return io.BytesIO(text.encode())


CLAUDE = [
    {'type': 'message_start', 'message': {'usage': {'input_tokens': 40, 'output_tokens': 1}}},
    {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
    {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': 'Let me '}},
    {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': 'look. ₹'}},
    {'type': 'content_block_start', 'index': 1, 'content_block': {'type': 'tool_use', 'id': 't1', 'name': 'query', 'input': {}}},
    {'type': 'content_block_delta', 'index': 1, 'delta': {'type': 'input_json_delta', 'partial_json': '{"sql": '}},
    {'type': 'content_block_delta', 'index': 1, 'delta': {'type': 'input_json_delta', 'partial_json': '"SELECT 1"}'}},
    {'type': 'message_delta', 'delta': {'stop_reason': 'tool_use'}, 'usage': {'output_tokens': 9}},
    {'type': 'message_stop'}]
OPENAI = [
    {'choices': [{'delta': {'role': 'assistant', 'content': 'Let me '}}]},
    {'choices': [{'delta': {'content': 'look. ₹'}}]},
    {'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': 't1', 'function': {'name': 'query', 'arguments': '{"sql": '}}]}}]},
    {'choices': [{'delta': {'tool_calls': [{'index': 0, 'function': {'arguments': '"SELECT 1"}'}}]}}]},
    {'choices': [{'delta': {}, 'finish_reason': 'tool_calls'}]},
    {'choices': [], 'usage': {'prompt_tokens': 40, 'completion_tokens': 9}}]
GEMINI = [
    {'candidates': [{'content': {'parts': [{'text': 'Let me '}]}}]},
    {'candidates': [{'content': {'parts': [{'text': 'look. ₹'}]}}]},
    {'candidates': [{'content': {'parts': [{'functionCall': {'name': 'query', 'args': {'sql': 'SELECT 1'}},
                                            'thoughtSignature': 'keep-me'}]}, 'finishReason': 'STOP'}],
     'usageMetadata': {'promptTokenCount': 40, 'candidatesTokenCount': 9}}]
STREAMS = {'claude': CLAUDE, 'openai': OPENAI, 'groq': OPENAI, 'gemini': GEMINI}


@pytest.mark.parametrize('provider', sorted(STREAMS))
def test_a_stream_becomes_the_same_reply_as_an_ordinary_request(provider):
    said = []
    reply = provider_stream.read(provider, _lines(*STREAMS[provider], done=provider in ('openai', 'groq')), said.append)
    turn = ADAPTERS[provider].parse(reply)
    assert ''.join(said) == turn.text == 'Let me look. ₹'
    assert [(c.name, c.args) for c in turn.calls] == [('query', {'sql': 'SELECT 1'})]
    assert providers._provider_usage(provider, reply)[:2] == (40, 9)
    if provider == 'gemini':
        assert turn.raw['parts'][-1]['thoughtSignature'] == 'keep-me'


@pytest.mark.parametrize('provider', sorted(STREAMS))
def test_a_stream_that_breaks_off_is_never_taken_for_an_answer(provider):
    with pytest.raises(RuntimeError, match='cut off'):
        provider_stream.read(provider, _lines(*STREAMS[provider][:2]), lambda _: None)


def test_a_refusal_in_the_middle_keeps_the_code_the_loop_and_the_person_need():
    with pytest.raises(RuntimeError, match=r'HTTP 400 \(tool_use_failed\)'):
        provider_stream.read('groq', _lines({'error': {'code': 'tool_use_failed', 'message': 'private text'}}), lambda _: None)
    with pytest.raises(RuntimeError, match='HTTP 429') as caught:
        provider_stream.read('claude', _lines({'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'private text'}}),
                             lambda _: None)
    assert 'private' not in str(caught.value)


def test_each_provider_is_asked_for_a_stream_in_its_own_way():
    url, body = provider_stream.request_for('gemini', 'https://x/models/m:generateContent', {'a': 1})
    assert url.endswith(':streamGenerateContent?alt=sse') and body == {'a': 1}
    assert provider_stream.request_for('claude', 'u', {})[1] == {'stream': True}
    assert provider_stream.request_for('groq', 'u', {})[1]['stream_options'] == {'include_usage': True}


# ---- the whole path: a stored turn, shown while it runs ----------------------------------------------------------------

@pytest.fixture
def streaming(monkeypatch, model, drafts):  # noqa: F811
    """The scripted model answers as a stream, in pieces of a few letters. ``during`` runs in the middle of a reply."""
    monkeypatch.setenv('STUDIOOS_CHAT_STREAM', 'on')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setattr(live_reply, 'EVERY_SECONDS', 0)
    replies, bodies = model
    hooks = {'during': None}

    def post(provider, url, headers, body, on_text):
        bodies.append(body)
        reply = replies.pop(0)
        text = ''.join(b.get('text', '') for b in reply['content'])
        for i in range(0, len(text), 5):
            on_text(text[i:i + 5])
            if hooks['during'] and i:
                hooks.pop('during')()
                hooks['during'] = None
        return reply

    monkeypatch.setattr(providers, '_post_stream', post)
    return replies, bodies, hooks


def _send(client, message, ident='live-request-1'):
    r = write(client, 'post', '/api/ai/turns', {'message': message, 'client_request_id': ident})
    assert r.status_code == 202, r.text
    return r.json()


def _events(turn_id):
    with SessionLocal() as db:
        return [(e.kind, e.payload, e.scope) for e in
                db.scalars(select(AiTurnEvent).where(AiTurnEvent.turn_id == turn_id).order_by(AiTurnEvent.seq))]


def _text(words):
    return {'content': [{'type': 'text', 'text': words}]}


def test_words_and_steps_arrive_before_the_saved_answer(admin, world, streaming, monkeypatch):  # noqa: F811
    replies, _, _ = streaming
    replies.extend([{'content': [{'type': 'tool_use', 'id': 'c1', 'name': 'query', 'input': {'sql': 'SELECT name FROM projects'}}]},
                    _text('There are two fictional projects.')])
    written = []
    real = ai_turns.emit
    monkeypatch.setattr(ai_turns, 'emit', lambda db, t, kind, payload, scope='': written.append((kind, dict(payload), scope))
                        or real(db, t, kind, payload, scope))
    turn = _send(admin, 'Which projects do we have?')
    assert turn['status'] == 'done'
    words = [p for k, p, _ in written if k == 'text_delta']
    assert ''.join(p['text'] for p in words) == 'There are two fictional projects.' and {p['round'] for p in words} == {2}
    assert all(scope for kind, _, scope in written if kind == 'text_delta')         # withheld when access changes
    assert {'state': 'running', 'step': 'Checking your records…'} in [p for k, p, _ in written if k == 'status']
    kinds = [k for k, _, _ in written]
    assert kinds.index('text_delta') < kinds.index('text_final') < kinds.index('done')
    stored = [p for k, p, _ in _events(turn['turn_id']) if k == 'text_delta']
    assert stored and not any(stored)            # the preview's words are cleared when the turn ends


def test_a_question_back_is_not_shown_and_then_withdrawn(admin, world, streaming, monkeypatch):  # noqa: F811
    replies, _, _ = streaming
    replies.extend([_text('Which project would you like?'),
                    {'content': [{'type': 'tool_use', 'id': 'c1', 'name': 'query', 'input': {'sql': 'SELECT title FROM tasks'}}]},
                    _text('Two tasks are late.')])
    shown = []
    real = live_reply.LiveReply._write
    monkeypatch.setattr(live_reply.LiveReply, '_write', lambda self, k, p, s: shown.append(str(p.get('text', ''))) or real(self, k, p, s))
    _send(admin, 'Which tasks are late?')
    assert ''.join(shown) == 'Two tasks are late.'


def test_stop_in_the_middle_saves_nothing_and_keeps_none_of_the_words(admin, world, streaming):  # noqa: F811
    replies, bodies, hooks = streaming
    replies.append(_text('A long fictional answer that the person does not want to read to the end.'))

    def stop():
        with SessionLocal() as db:
            db.execute(update(AiTurn).values(cancel_requested=True))
            db.commit()
    hooks['during'] = stop
    turn = _send(admin, 'Tell me a long story')
    assert turn['status'] == 'cancelled' and turn['reply_message_id'] is None
    with SessionLocal() as db:
        assert not db.scalars(select(ChatMessage).where(ChatMessage.session_id == turn['session_id'],
                                                        ChatMessage.speaker == 'assistant')).all()
    assert not any(p for k, p, _ in _events(turn['turn_id']) if k == 'text_delta')
    assert len(bodies) == 1


def test_a_preview_that_cannot_be_written_never_costs_the_answer(admin, world, streaming, monkeypatch):  # noqa: F811
    replies, _, _ = streaming
    replies.append(_text('The fictional answer.'))
    real = ai_turns.emit

    def broken(db, turn_id, kind, payload, scope=''):
        if kind == 'text_delta':
            raise OSError('disk is busy')
        return real(db, turn_id, kind, payload, scope)
    monkeypatch.setattr(ai_turns, 'emit', broken)
    turn = _send(admin, 'Say something')
    assert turn['status'] == 'done'
    assert [p['reply']['reply'] for k, p, _ in _events(turn['turn_id']) if k == 'text_final'] == ['The fictional answer.']


def test_a_hidden_value_is_never_shown_half_written(monkeypatch):
    sent = []
    live = live_reply.LiveReply('t', 'w', 's')
    monkeypatch.setattr(live, '_check', lambda: None)
    monkeypatch.setattr(live, '_write', lambda kind, payload, scope: sent.append(payload['text']))
    monkeypatch.setattr(live_reply, 'EVERY_SECONDS', 0)
    live.unmask = lambda text: text.replace('[PHONE_1]', '98765 43210')
    live.begin()
    for piece in ('Call [PH', 'ONE', '_1] now. See [1', '] and [', 'x'):
        live.text(piece)
    live.end()
    assert ''.join(sent) == 'Call 98765 43210 now. See [1] and [x'
    assert not any('[PH' in s for s in sent)


def test_words_written_under_other_access_are_withheld(admin, world, streaming):  # noqa: F811
    replies, _, _ = streaming
    replies.append(_text('The fictional answer.'))
    turn = _send(admin, 'Say something')
    with SessionLocal() as db:
        row = db.get(AiTurn, turn['turn_id'])
        db.execute(update(AiTurnEvent).where(AiTurnEvent.turn_id == row.id, AiTurnEvent.kind == 'text_delta')
                   .values(payload={'text': 'private'}, scope='another-scope'))
        db.commit()
    page = admin.get(f"/api/ai/turns/{turn['turn_id']}/events").json()
    assert 'private' not in json.dumps(page) and any(e['kind'] == 'access_changed' for e in page['events'])


def test_streaming_can_be_switched_off(admin, world, streaming, monkeypatch):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_CHAT_STREAM', 'off')
    replies, _, _ = streaming
    replies.append(_text('In one piece.'))
    turn = _send(admin, 'Say something')
    assert turn['status'] == 'done' and not [1 for k, _, _ in _events(turn['turn_id']) if k == 'text_delta']
    assert turn_worker.mode() == 'inline'


def test_the_fixed_part_of_the_instructions_can_be_reused_by_claude(monkeypatch):
    from studioos import agent_chat, settings_catalog
    monkeypatch.setattr(settings_catalog, 'saved_value', lambda key: True if key == 'ai_prompt_cache' else None)
    monkeypatch.setattr('studioos.ai_usage.model_prices', lambda *a: {'input': 1, 'output': 1, 'cache_read': 1, 'cache_write': 1})
    prompt = agent_chat.system_prompt(drafts=False) + agent_chat._day_note()
    blocks = providers._claude_system('m', prompt, agent_chat.CHANGES_BELOW)
    assert ''.join(b['text'] for b in blocks) == prompt
    assert blocks[0]['cache_control'] and 'Today is' not in blocks[0]['text'] and 'cache_control' not in blocks[1]


def test_a_savepoint_does_not_lock_the_turn_for_the_whole_answer(admin):
    """On PostgreSQL the lock blocked the live text, the heartbeat and Stop until the AI had finished."""
    seen = []

    class Session:
        nested = True

        def in_nested_transaction(self):
            return self.nested

        def execute(self, statement):
            seen.append(statement)
            return self

        def first(self):
            return None

    session, check = Session(), turn_worker._commit_guard('turn', 'worker')
    check(session)
    assert seen == []
    session.nested = False
    with pytest.raises(turn_worker.TurnStopped):       # the real commit is still checked
        check(session)
    assert len(seen) == 1
