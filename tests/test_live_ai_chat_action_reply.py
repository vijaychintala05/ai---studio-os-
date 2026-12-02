"""A live AI may answer with a chat action (the prompt tells it to). Fake provider replies only: no network calls."""
from __future__ import annotations

import json

import pytest

from studioos import providers
from tests.conftest import write


class _FakeResponse:
    def __init__(self, content):
        self._raw = json.dumps({'choices': [{'message': {'content': content}}],
                                'usage': {'prompt_tokens': 900, 'completion_tokens': 40}}).encode()

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_a_chat_action_answer_is_kept_with_its_action_and_fields():
    out = providers._decode(json.dumps({'intent': 'chat_action', 'action': 'books_bills_due', 'fields': {'days': 7}}))
    assert out == {'intent': 'chat_action', 'action': 'books_bills_due', 'fields': {'days': 7}, 'data': {}}


@pytest.mark.parametrize('answer', [{'intent': 'chat_action'},
                                    {'intent': 'chat_action', 'action': ''},
                                    {'intent': 'chat_action', 'action': 5},
                                    {'intent': 'chat_action', 'action': 'books_bills_due', 'fields': 'all'},
                                    {'intent': 'delete_everything', 'data': {}}])
def test_malformed_or_unknown_answers_are_still_refused(answer):
    with pytest.raises(ValueError):
        providers._decode(json.dumps(answer))


def test_chat_runs_the_action_the_ai_chose(admin, monkeypatch, tmp_path):
    model = 'openai/gpt-oss-120b'
    for name, value in {'GROQ_API_KEY': 'gsk-fictional-key', 'STUDIOOS_ALLOW_LIVE_AI': 'true', 'STUDIOOS_ENV': 'test',
                        'STUDIOOS_RATE_MODEL': model, 'STUDIOOS_INPUT_USD_PER_1M': '0.15',
                        'STUDIOOS_OUTPUT_USD_PER_1M': '0.60', 'STUDIOOS_DAILY_USD_CAP': '1.00',
                        'STUDIOOS_AI_USAGE_DB': str(tmp_path / 'usage.sqlite3')}.items():
        monkeypatch.setenv(name, value)
    for name in ('GROQ_MODEL', 'STUDIOOS_LIVE_TEST_ONLY', 'STUDIOOS_MAX_PROMPT_BYTES'):
        monkeypatch.delenv(name, raising=False)
    calls = []

    def fake(req, timeout=None):
        calls.append(req)
        return _FakeResponse(json.dumps({'intent': 'chat_action', 'action': 'books_bills_due', 'fields': {}}))

    monkeypatch.setattr(providers.request, 'urlopen', fake)
    assert write(admin, 'post', '/api/settings/provider', {'provider': 'groq'}).status_code == 200
    reply = write(admin, 'post', '/api/chat', {'message': 'Anything fictional we ought to settle soon?'})
    assert reply.status_code == 200, reply.text
    assert calls, 'the fake provider was not asked'
    assert 'AI provider error' not in reply.text
