"""Streaming uses the normal chat, access and spending checks. Network is stubbed."""
import asyncio
import json

import anyio
import httpx
import pytest
from sqlalchemy import select

from studioos import provider_stream
from studioos.ai_usage import last_call
from studioos.db import ChatMessage, SessionLocal
from studioos.main import app
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, make_records, tickets  # noqa: F401 (fixture)


class ProviderBody(httpx.AsyncByteStream):
    def __init__(self, *events, pause=False):
        self.events = events
        self.pause = pause
        self.closed = False

    async def __aiter__(self):
        for event in self.events:
            yield ('data: ' + (event if isinstance(event, str) else json.dumps(event)) + '\n\n').encode()
        if self.pause:
            await anyio.sleep_forever()

    async def aclose(self):
        self.closed = True


def groq_delta(text):
    return {'choices': [{'delta': {'content': text}}]}


def use_provider(monkeypatch, body):
    async_client = httpx.AsyncClient

    def handle(request):
        assert last_call()['status'] == 'reserved'
        assert json.loads(request.content)['stream'] is True
        return httpx.Response(200, stream=body() if callable(body) else body)

    monkeypatch.setattr(provider_stream.httpx, 'AsyncClient',
                        lambda **kwargs: async_client(transport=httpx.MockTransport(handle), **kwargs))


def test_groq_chat_stream_sends_answer_and_settles_usage(admin, ai, monkeypatch):
    make_records(admin)
    body = ProviderBody(
        groq_delta('{"intent":"answer","reply":"The client is [CLI'),
        groq_delta('ENT_1] for the project'),
        groq_delta('."}'),
        {'x_groq': {'usage': {'prompt_tokens': 890, 'completion_tokens': 45}}},
        '[DONE]',
    )
    use_provider(monkeypatch, body)
    before = tickets()
    response = write(admin, 'post', '/api/chat/stream', {'message': 'Who is the client on the first site?'})
    assert response.status_code == 200
    assert response.headers['x-accel-buffering'] == 'no'
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['content-type'].startswith('text/event-stream')
    assert 'gzip' not in response.headers.get('content-encoding', '')
    assert 0 <= response.text.find('event: answer') < response.text.index('event: result')
    assert 'Asha Made Up' in response.text and '[CLI' not in response.text
    assert tickets() == before
    call = last_call()
    assert (call['status'], call['input_tokens'], call['output_tokens']) == ('settled', 890, 45)
    assert body.closed


@pytest.mark.parametrize('finish', [True, False])
def test_only_complete_action_json_can_make_a_draft(admin, ai, monkeypatch, finish):
    make_records(admin)
    data = '{"intent":"create_task","data":{"project":"Fictional Lake House","title":"Check the drawings"'
    events = [groq_delta(data)]
    if finish:
        events.extend([groq_delta('}}'), {'usage': {'prompt_tokens': 890, 'completion_tokens': 45}}, '[DONE]'])
    use_provider(monkeypatch, ProviderBody(*events))
    before = tickets()
    response = write(admin, 'post', '/api/chat/stream', {'message': 'Add a task to check the drawings'})
    assert 'event: answer' not in response.text
    assert tickets() == before + int(finish)
    assert last_call()['status'] == ('settled' if finish else 'unknown_billing')


def test_disconnect_closes_provider_and_does_not_create_a_draft(admin, ai, monkeypatch):
    make_records(admin)
    body = ProviderBody(groq_delta('{"intent":"answer","reply":"I can check those plans and'), pause=True)
    use_provider(monkeypatch, body)
    before = tickets()

    async def disconnect():
        sent_request = False
        sent_answer = anyio.Event()
        sent_headers = []
        message = json.dumps({'message': 'Could you advise on this plan?'}).encode()
        csrf = admin.cookies.get('studioos_csrf')
        cookies = '; '.join(f'{key}={value}' for key, value in admin.cookies.items()).encode()
        scope = {
            'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'}, 'method': 'POST',
            'http_version': '1.1', 'scheme': 'http', 'path': '/api/chat/stream', 'root_path': '',
            'query_string': b'', 'client': ('127.0.0.1', 12345), 'server': ('testserver', 80),
            'headers': [(b'host', b'testserver'), (b'content-type', b'application/json'),
                        (b'x-csrf-token', csrf.encode()), (b'cookie', cookies)],
        }

        async def receive():
            nonlocal sent_request
            if not sent_request:
                sent_request = True
                return {'type': 'http.request', 'body': message, 'more_body': False}
            await sent_answer.wait()
            return {'type': 'http.disconnect'}

        async def send(event):
            if event['type'] == 'http.response.start':
                sent_headers.append(event['status'])
            if b'event: answer' in event.get('body', b''):
                sent_answer.set()

        with anyio.fail_after(5):
            await app(scope, receive, send)
        assert sent_headers == [200] and sent_answer.is_set()

    asyncio.run(disconnect())
    assert body.closed
    assert tickets() == before
    call = last_call()
    assert call['status'] == 'unknown_billing' and call['charged_micro'] == 0 < call['reserved_micro']
    with SessionLocal() as db:
        last = db.scalar(select(ChatMessage).order_by(ChatMessage.id.desc()))
        assert last.speaker == 'user'


def test_stream_uses_existing_auth_and_csrf(admin):
    response = admin.post('/api/chat/stream', json={'message': 'Could you help?'})
    assert response.status_code == 403


@pytest.mark.parametrize(('provider', 'events', 'usage'), [
    ('openai', [
        groq_delta('A partial answer'),
        {'choices': [], 'usage': {'prompt_tokens': 20, 'completion_tokens': 5}},
        '[DONE]',
    ], (20, 5)),
    ('claude', [
        {'type': 'message_start', 'message': {'usage': {'input_tokens': 20, 'output_tokens': 1}}},
        {'type': 'content_block_delta', 'delta': {'type': 'thinking_delta', 'thinking': 'internal'}},
        {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': 'A partial answer'}},
        {'type': 'message_delta', 'usage': {'output_tokens': 5}},
        {'type': 'message_stop'},
    ], (20, 5)),
    ('gemini', [
        {'candidates': [{'content': {'parts': [{'text': 'internal', 'thought': True},
                                             {'text': 'A partial answer'}]}}]},
        {'candidates': [{'finishReason': 'STOP'}], 'usageMetadata': {
            'promptTokenCount': 20, 'candidatesTokenCount': 5, 'thoughtsTokenCount': 3,
        }},
    ], (20, 8)),
])
def test_other_provider_streams_count_usage_and_exclude_reasoning(monkeypatch, provider, events, usage):
    url = 'https://provider.test/model:generateContent'
    url, payload = provider_stream.stream_request(provider, url, {'model': 'fictional'})
    async_client = httpx.AsyncClient

    def handle(request):
        assert str(request.url) == url
        data = json.loads(request.content)
        if provider == 'gemini':
            assert url.endswith(':streamGenerateContent?alt=sse')
            assert 'stream' not in data
        else:
            assert data['stream'] is True
        if provider == 'openai':
            assert data['stream_options'] == {'include_usage': True}
        return httpx.Response(200, stream=ProviderBody(*events))

    monkeypatch.setattr(provider_stream.httpx, 'AsyncClient',
                        lambda **kwargs: async_client(transport=httpx.MockTransport(handle), **kwargs))
    updates = []

    async def preview(value):
        updates.append(value)

    assert asyncio.run(provider_stream.read_stream(provider, url, {}, payload, preview)) == ('A partial answer', usage)
    assert updates == ['A partial answer']
