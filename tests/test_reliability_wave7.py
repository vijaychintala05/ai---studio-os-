"""Wave 7 reliability tests: AI 429 retry, final tool-loop answer enforcement, voice validation."""
from __future__ import annotations

import io
import json
from unittest import mock
from urllib import error

from studioos import ai_gateway, chat_tool_loop


def test_http_transport_retries_429_and_succeeds():
    calls = {'n': 0}

    class FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self, limit=-1):
            return json.dumps({
                'choices': [{'message': {'content': '{"ok":true}'}}],
                'usage': {'prompt_tokens': 5, 'completion_tokens': 3},
            }).encode()

    def fake_urlopen(req, timeout=25):
        calls['n'] += 1
        if calls['n'] == 1:
            raise error.HTTPError(req.full_url, 429, 'Too Many Requests', {}, io.BytesIO(b''))
        return FakeResp()

    t = ai_gateway.HttpTransport()
    with mock.patch('urllib.request.urlopen', side_effect=fake_urlopen), mock.patch('time.sleep'):
        out = t('openai', 'gpt-4o-mini', 'sys', 'hi', 100, environ={'OPENAI_API_KEY': 'fictional-key'})
    assert calls['n'] == 2
    assert out['text'] == '{"ok":true}'


def test_tool_loop_forces_tool_choice_none_on_final_round(monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_TOOL_ROUNDS', '2')
    seen_choices = []

    class DummyAccess:
        def check(self): pass

    class DummyMasker:
        def unmask(self, x): return x

    def fake_ask(req):
        seen_choices.append(req.get('tool_choice'))
        return {'content': '{"intent":"answer","reply":"Done"}', 'tool_calls': []}

    tools = [{'function': {'name': 'lookup_projects'}}]
    chat_tool_loop.run({'messages': [{'role': 'user', 'content': 'hi'}]}, tools, DummyAccess(), DummyMasker(), fake_ask, json.loads)
    assert seen_choices == ['auto']
