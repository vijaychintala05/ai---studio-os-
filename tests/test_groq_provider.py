"""Groq as a chat AI provider. Fictional keys and a fake Groq reply only: no network calls."""
from __future__ import annotations

import io
import json
from urllib import error

import pytest

from studioos import providers
from tests.conftest import write

URL = 'https://api.groq.com/openai/v1/chat/completions'
KEY = 'gsk-fictional-test-key-4471'


class _FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def reply(content):
    return {'choices': [{'message': {'content': content}}], 'usage': {'prompt_tokens': 900, 'completion_tokens': 60}}


@pytest.fixture
def groq_on(monkeypatch, tmp_path):
    for name, value in {'GROQ_API_KEY': KEY, 'STUDIOOS_ALLOW_LIVE_AI': 'true', 'STUDIOOS_ENV': 'test',
                        'STUDIOOS_RATE_MODEL': 'openai/gpt-oss-120b', 'STUDIOOS_INPUT_USD_PER_1M': '0.15',
                        'STUDIOOS_OUTPUT_USD_PER_1M': '0.60', 'STUDIOOS_DAILY_USD_CAP': '1.00',
                        'STUDIOOS_AI_USAGE_DB': str(tmp_path / 'usage.sqlite3')}.items():
        monkeypatch.setenv(name, value)
    for name in ('GROQ_MODEL', 'STUDIOOS_LIVE_TEST_ONLY', 'STUDIOOS_MAX_OUTPUT_TOKENS', 'STUDIOOS_MAX_PROMPT_BYTES'):
        monkeypatch.delenv(name, raising=False)


def capture(monkeypatch, payload):
    seen = []

    def fake(req, timeout=None):
        seen.append(req)
        return _FakeResponse(payload)

    monkeypatch.setattr(providers.request, 'urlopen', fake)
    return seen


def test_groq_is_offered_in_settings(admin, monkeypatch):
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    rows = {p['id']: p for p in admin.get('/api/settings').json()['providers']}
    assert rows['groq']['configured'] is False
    assert rows['groq']['model'] == 'openai/gpt-oss-120b'


def test_save_key_activate_and_never_return_it(admin, monkeypatch):
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    saved = write(admin, 'post', '/api/settings/provider/config', {'provider': 'groq', 'api_key': KEY, 'activate': True})
    assert saved.status_code == 200, saved.text
    state = admin.get('/api/settings')
    assert state.json()['provider'] == 'groq'
    assert KEY not in state.text


def test_chat_message_goes_to_groq_with_masking_and_limits(groq_on, monkeypatch):
    seen = capture(monkeypatch, reply(json.dumps({'intent': 'query_projects', 'data': {}})))
    result = providers.extract('Show projects. Call 9876543210', [{'name': 'Lake House'}], 'groq')
    assert result['intent'] == 'query_projects'
    (req,) = seen
    assert req.full_url == URL
    assert req.get_header('Authorization') == f'Bearer {KEY}'
    assert req.get_header('User-agent') == 'StudioOS'        # Groq's front door can refuse the Python default
    body = json.loads(req.data)
    assert body['model'] == 'openai/gpt-oss-120b'
    assert body['response_format'] == {'type': 'json_object'}
    assert body['max_completion_tokens'] == 1800
    assert body['reasoning_effort'] == 'low' and body['include_reasoning'] is False
    assert 'tools' not in body
    assert '9876543210' not in req.data.decode()


def test_other_groq_models_get_no_reasoning_settings(groq_on, monkeypatch):
    monkeypatch.setenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
    monkeypatch.setenv('STUDIOOS_RATE_MODEL', 'llama-3.3-70b-versatile')
    seen = capture(monkeypatch, reply(json.dumps({'intent': 'unknown', 'data': {}})))
    providers.extract('Hello', [], 'groq')
    body = json.loads(seen[0].data)
    assert 'reasoning_effort' not in body and 'include_reasoning' not in body


def test_no_call_without_prices_for_the_model(groq_on, monkeypatch):
    monkeypatch.setenv('STUDIOOS_RATE_MODEL', 'some-other-model')
    seen = capture(monkeypatch, reply('{}'))
    with pytest.raises(RuntimeError, match='pricing'):
        providers.extract('Hello', [], 'groq')
    assert seen == []


def test_no_call_when_live_ai_is_off(groq_on, monkeypatch):
    monkeypatch.setenv('STUDIOOS_ALLOW_LIVE_AI', 'false')
    seen = capture(monkeypatch, reply('{}'))
    with pytest.raises(RuntimeError, match='Live AI is off'):
        providers.extract('Hello', [], 'groq')
    assert seen == []


def test_connection_test_button(admin, monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', KEY)
    seen = capture(monkeypatch, reply('OK'))
    body = write(admin, 'post', '/api/settings/provider/test', {'provider': 'groq'}).json()
    assert body['ok'] is True and 'Groq' in body['message']
    assert seen[0].full_url == URL and seen[0].get_header('User-agent') == 'StudioOS'


def test_connection_test_explains_a_rejected_key(admin, monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', KEY)

    def refuse(req, timeout=None):
        raise error.HTTPError(URL, 401, 'Unauthorized', {}, io.BytesIO(b''))

    monkeypatch.setattr(providers.request, 'urlopen', refuse)
    body = write(admin, 'post', '/api/settings/provider/test', {'provider': 'groq'}).json()
    assert body['ok'] is False
    assert 'Groq rejected the API key' in body['message'] and KEY not in json.dumps(body)
