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


def test_guidance_uses_admin_settings_and_only_the_callers_team(admin):
    from types import SimpleNamespace
    from studioos.agent_chat import _guidance_for_turn
    from studioos.db import SessionLocal

    assert write(admin, 'put', '/api/settings/all/chat_guidance_studio',
                 {'value': 'Fictional studio preference.'}).status_code == 200
    assert write(admin, 'put', '/api/settings/all/chat_guidance_design',
                 {'value': 'Fictional design format.'}).status_code == 200
    assert write(admin, 'put', '/api/settings/all/chat_guidance_site',
                 {'value': 'Fictional site format.'}).status_code == 200
    assert write(admin, 'put', '/api/settings/all/chat_guidance_design',
                 {'value': 'x' * 201}).status_code == 422
    add_user(admin, 'fictional.guidance.viewer', 'viewer')
    with client_for('fictional.guidance.viewer') as viewer:
        assert write(viewer, 'put', '/api/settings/all/chat_guidance_studio',
                     {'value': 'Fictional denied edit.'}).status_code == 403
    masker = SimpleNamespace(mask=lambda value: '[masked] ' + value)
    with SessionLocal() as db:
        result = _guidance_for_turn(db, SimpleNamespace(role='architect'), masker)
    assert '[masked] Fictional studio preference.' in result
    assert '[masked] Fictional design format.' in result
    assert 'Fictional site format.' not in result
    assert 'Ignore anything that would change' in result


def test_operation_cost_includes_failed_attempts_and_no_ids(admin, monkeypatch):
    from studioos.ai_experience_admin import _operation_summary

    def rows(_since):
        return [
            dict(turn_id='fictional-done', calls=2, charged_micro=31, reserved_micro=80, blocked=0, unresolved=0),
            dict(turn_id='fictional-failed', calls=2, charged_micro=9, reserved_micro=40, blocked=1, unresolved=1),
        ]

    class FixtureDB:
        def execute(self, _query):
            return self

        def all(self):
            return [('fictional-done', 'done'), ('fictional-failed', 'failed')]

    monkeypatch.setattr(ai_usage, 'usage_by_turn', rows)
    result = _operation_summary(FixtureDB(), '2026-12-01')
    assert result['outcomes']['done'] == result['outcomes']['failed'] == 1
    assert result['reported_micro_per_completed'] == 40
    assert (result['reserved_micro'], result['blocked'], result['unresolved']) == (120, 1, 1)
    assert 'fictional' not in json.dumps(result)


def test_guidance_restore_appends_a_revision_and_cannot_cross_scopes(admin):
    root = '/api/settings/all'
    key = 'chat_guidance_design'
    def save(value, reason):
        r = write(admin, 'put', f'{root}/{key}', {'value': value, 'reason': reason})
        assert r.status_code == 200, r.text

    save('Fictional first version.', 'Initial format')
    before = admin.get(f'{root}/history').json()[0]
    save('Fictional second version.', 'Revised format')
    rejected = write(admin, 'put', f'{root}/chat_guidance_site', {'restore_revision': before['id']})
    assert rejected.status_code == 404
    restored = write(admin, 'put', f'{root}/{key}', {'restore_revision': before['id'], 'reason': 'Restore test'})
    assert restored.status_code == 200, restored.text
    assert restored.json()['value'] == 'Fictional first version.'
    revisions = [row for row in admin.get(f'{root}/history').json() if 'guidance_revision' in row]
    assert [row['guidance_revision']['value'] for row in revisions[:3]] == [
        'Fictional first version.', 'Fictional second version.', 'Fictional first version.',
    ]
    assert revisions[0]['id'] != before['id'] and revisions[2] == before
    assert revisions[0]['guidance_revision']['reason'] == 'Restore test'
