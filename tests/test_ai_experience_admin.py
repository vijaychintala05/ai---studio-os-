"""Routing keeps the configured model unless an admin selects an independently priced option."""
import json
import sqlite3

from studioos import ai_usage, providers
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, ask, make_records  # noqa: F401 (fixture)
from tests.test_v0100_one_graph import add_user, client_for

URL = '/api/settings/ai-experience'


def test_optional_route_uses_the_independent_price_and_admin_quality_shows_usage(admin, ai, monkeypatch):
    make_records(admin)
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', json.dumps({
        'groq:fictional-fast': {'input': '0.10', 'output': '0.20'},
        'groq:fictional-strong': {'input': '0.90', 'output': '1.20'},
    }))
    first = ask(admin, 'Could you help with the layout?')
    assert ai_usage.last_call()['model'] == 'openai/gpt-oss-120b'
    assert write(admin, 'post', URL + '/routing', {'fast_model': 'fictional-unpriced'}).status_code == 422
    response = write(admin, 'post', URL + '/routing', {'fast_model': 'fictional-fast', 'strong_model': 'fictional-strong'})
    assert response.status_code == 200, response.text
    for question, model, price in (
        ('Could you tell me about the site?', 'fictional-fast', 98),
        ('Could you compare the two drawing options?', 'fictional-strong', 858),
    ):
        ask(admin, question)
        assert json.loads(ai['sent'][-1])['model'] == model
        assert ai_usage.last_call()['charged_micro'] == price
    assert write(admin, 'post', '/api/chat/feedback', {
        'message_id': first['message_id'], 'rating': 'down', 'reason': 'Please include the next step.',
    }).status_code == 200
    quality = admin.get(URL).json()
    assert len(quality['usage']) == 3
    assert quality['feedback'] == {'down': 1}
    assert quality['reasons'][0]['reason'] == 'Please include the next step.'
    assert all('raw_output' not in row and 'error' not in row for row in quality['usage'])
    add_user(admin, 'fictional.viewer', 'viewer')
    with client_for('fictional.viewer') as viewer:
        assert viewer.get(URL).status_code == 403
        assert write(viewer, 'post', URL + '/routing', {'fast_model': 'fictional-fast'}).status_code == 403


def test_cache_reads_and_writes_settle_reported_usage_and_keep_full_reservation(admin, ai, monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'fictional provider key')
    monkeypatch.setenv('ANTHROPIC_MODEL', 'fictional-claude')
    monkeypatch.setenv('STUDIOOS_CLAUDE_PROMPT_CACHE', 'true')
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', json.dumps({'claude:fictional-claude': {
        'input': '1', 'output': '2', 'cache_read': '0.1', 'cache_write': '1.25',
    }}))

    def respond(_url, _headers, body):
        fixed, dynamic = body['system']
        assert fixed['cache_control'] == {'type': 'ephemeral'}
        assert 'Fictional Lake House' not in fixed['text']
        assert 'Fictional Lake House' in dynamic['text'] and 'cache_control' not in dynamic
        return {'content': [{'type': 'text', 'text': '{"intent":"unknown","data":{}}'}],
                'usage': {'input_tokens': 100, 'output_tokens': 20,
                          'cache_creation_input_tokens': 600, 'cache_read_input_tokens': 200}}

    monkeypatch.setattr(providers, '_post_json', respond)
    providers.extract('What should we check next?', [{'name': 'Fictional Lake House'}], 'claude')
    call = ai_usage.last_call()
    assert call['input_tokens'] == 900 and call['output_tokens'] == 20
    assert call['charged_micro'] == 910 and call['reserved_micro'] > 910


def test_existing_usage_ledger_gets_the_latency_column_without_losing_rows(tmp_path, monkeypatch):
    path = tmp_path / 'fictional-usage.sqlite3'
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(path))
    with sqlite3.connect(path) as db:
        db.execute(ai_usage._SCHEMA.replace(',\n        elapsed_ms INTEGER', ''))
        db.execute('''INSERT INTO ai_calls(day,provider,model,reserved_micro,status,created_at)
                      VALUES ('2026-01-01','groq','fictional',10,'reserved','2026-01-01T00:00:00+00:00')''')
    assert ai_usage.usage_report('2026-01-01')[0]['reserved_micro'] == 10
    with sqlite3.connect(path) as db:
        assert 'elapsed_ms' in {row[1] for row in db.execute('PRAGMA table_info(ai_calls)')}
