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
        'openai:fictional-fast': {'input': '0.10', 'output': '0.20'},
        'openai:fictional-strong': {'input': '0.90', 'output': '1.20'},
    }))
    first = ask(admin, 'Could you help with the layout?')
    assert ai_usage.last_call()['model'] == 'gpt-4o-mini'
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
                      VALUES ('2026-01-01','openai','fictional',10,'reserved','2026-01-01T00:00:00+00:00')''')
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


def test_owner_brief_is_gated_current_at_read_and_prepared_once(admin, monkeypatch):
    from datetime import datetime
    from sqlalchemy import select
    from studioos import chat_alerts, chat_briefing, improve_wiring, mywork_routes
    from studioos.db import JobRun, SessionLocal, SummaryDelivery

    time = datetime(2027, 1, 14, 9)
    today = time.date()
    monkeypatch.setattr(improve_wiring, '_studio_local', lambda now: time)
    monkeypatch.setattr(chat_alerts, 'local_today', lambda: today)
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.delenv('STUDIOOS_CHAT_SCHEDULED_BRIEF', raising=False)
    output = {'text': 'Fictional first brief'}
    def safe_brief(db, user, **kwargs):
        assert kwargs['allow_ai'] is False
        return {'text': output['text']}
    monkeypatch.setattr(mywork_routes, 'build_brief_for_user', safe_brief)
    owner_id = admin.get('/api/auth/me').json()['user']['id']
    viewer_id = add_user(admin, 'fictional.brief.viewer', 'viewer')
    retry_url = '/api/rhythm/run/' + chat_briefing.JOB
    alerts_url = '/api/chat/alerts'
    key = 'scheduled_owner_brief'

    def configure(name, value):
        result = write(admin, 'put', '/api/settings/all/' + name, {'value': value})
        assert result.status_code == 200, result.text

    def alerts(client):
        return {card['key']: card for card in client.get(alerts_url).json()['alerts']}

    configure('chat_brief_owner_id', owner_id)
    configure('chat_brief_hour', 9)
    configure('chat_brief_paused', False)
    assert write(admin, 'post', retry_url).json()['outcome'] == 'paused'
    assert key not in alerts(admin)

    monkeypatch.setenv('STUDIOOS_CHAT_SCHEDULED_BRIEF', 'true')
    configure('chat_brief_owner_id', viewer_id)
    assert write(admin, 'post', retry_url).json()['outcome'] == 'reviewer_unavailable'
    configure('chat_brief_owner_id', owner_id)
    with SessionLocal() as db:
        assert not chat_briefing.schedule_due(db, time.replace(hour=8))
        assert chat_briefing.schedule_due(db, time)
    assert admin.get(URL).json()['briefing']['can_retry']
    assert write(admin, 'post', retry_url).json()['outcome'] == 'ok'
    assert write(admin, 'post', retry_url).json()['outcome'] == 'already_prepared'
    with SessionLocal() as db:
        assert not chat_briefing.schedule_due(db, time)
        rows = db.scalars(select(SummaryDelivery).where(SummaryDelivery.summary_key == chat_briefing.DELIVERY_KEY)).all()
        assert len(rows) == 1 and rows[0].channels == {'in_app': 'kept'}
        assert 'Fictional first brief' not in rows[0].text
        assert len(db.scalars(select(JobRun).where(JobRun.job == chat_briefing.JOB)).all()) == 1
    assert alerts(admin)[key]['text'] == output['text']
    with client_for('fictional.brief.viewer') as viewer:
        assert write(viewer, 'post', retry_url).status_code == 403
        assert key not in alerts(viewer)
    assert not any(item['summary'] == chat_briefing.DELIVERY_KEY
                   for item in admin.get('/api/improve/summaries/mine').json()['summaries'])
    output['text'] = 'Fictional revised brief'
    assert alerts(admin)[key]['text'] == output['text']
    assert admin.get(URL).json()['briefing']['runs'] == [{'on': today.isoformat(), 'outcome': 'ok'}]
    configure('chat_brief_paused', True)
    assert key not in alerts(admin)
    configure('chat_brief_paused', False)



def test_revoked_reviewer_cannot_retry_or_open_prepared_brief(admin, monkeypatch):
    from datetime import date
    from studioos import chat_briefing
    from studioos.db import SessionLocal, User

    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_SCHEDULED_BRIEF', 'true')
    today = date(2027, 1, 14)
    owner_id = admin.get('/api/auth/me').json()['user']['id']
    for key, value in (('chat_brief_owner_id', owner_id), ('chat_brief_paused', False)):
        response = write(admin, 'put', '/api/settings/all/' + key, {'value': value})
        assert response.status_code == 200, response.text
    assert chat_briefing.run(today, requested_by=owner_id)['outcome'] == 'ok'
    with SessionLocal() as db:
        db.get(User, owner_id).active = False
        db.commit()
    assert chat_briefing.run(today, requested_by=owner_id)['outcome'] == 'reviewer_unavailable'
    with SessionLocal() as db:
        owner = db.get(User, owner_id)
        assert chat_briefing.card(db, owner, today) is None


def test_automation_scope_retry_and_live_recovery(admin, monkeypatch):
    from datetime import datetime
    from sqlalchemy import select
    from studioos import chat_automations as auto, improve_wiring, mywork_routes
    from studioos.db import SessionLocal, SummaryDelivery, User, JobRun

    time = datetime(2027, 1, 14, 10)
    monkeypatch.setattr(improve_wiring, '_studio_local', lambda now: time)
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.delenv('STUDIOOS_CHAT_AUTOMATIONS', raising=False)
    owner = admin.get('/api/auth/me').json()['user']['id']
    member = add_user(admin, 'fictional.auto.staff', 'architect')
    job = 'ask_auto_staff'
    url = '/api/rhythm/run/' + job

    def configure(key, value):
        result = write(admin, 'put', '/api/settings/all/' + key, {'value': value})
        assert result.status_code == 200, result.text

    configure('chat_brief_owner_id', owner)
    configure('chat_auto_staff_recipient', member)
    configure('chat_brief_hour', 9)
    assert auto.tick(time) == []
    monkeypatch.setenv('STUDIOOS_CHAT_AUTOMATIONS', 'true')
    assert write(admin, 'post', url, {}).json()['outcome'] == 'paused'
    configure('chat_auto_staff_paused', False)
    assert auto.tick(time.replace(hour=8)) == []

    def fail(*args, **kwargs):
        raise ValueError('fictional private detail')

    monkeypatch.setattr(mywork_routes, 'build_brief_for_user', fail)
    assert auto.tick(time) == [{'job': job, 'outcome': 'failed'}]
    assert auto.tick(time) == []
    data = {'text': 'Fictional first summary'}

    def read(db, user, **kwargs):
        assert user.id == member and kwargs['allow_ai'] is False
        return data

    monkeypatch.setattr(mywork_routes, 'build_brief_for_user', read)
    with client_for('fictional.auto.staff') as staff:
        assert write(staff, 'post', url, {}).status_code == 403
    assert write(admin, 'post', url, {}).json()['outcome'] == 'ok'
    assert write(admin, 'post', url, {}).json()['outcome'] == 'already_prepared'
    data['text'] = 'Fictional updated summary'
    with SessionLocal() as db:
        viewer = db.get(User, member)
        assert auto.cards(db, viewer, time.date())[0]['text'] == data['text']
        assert not auto.cards(db, db.get(User, owner), time.date())
        rows = db.scalars(select(SummaryDelivery).where(SummaryDelivery.user_id == member,
                          SummaryDelivery.summary_key.startswith('ask-auto:'))).all()
        assert len(rows) == 1 and rows[0].text == auto.MARKER
        assert not any('fictional' in row.detail for row in db.scalars(select(JobRun).where(JobRun.job == job)))
        assert not any(row['summary'].startswith('ask-auto:') for row in improve_wiring.my_summaries(db, viewer))
    configure('chat_auto_staff_paused', True)
    with SessionLocal() as db:
        assert not auto.cards(db, db.get(User, member), time.date())
    configure('chat_auto_staff_paused', False)
    configure('chat_brief_owner_id', member)
    assert write(admin, 'post', url, {}).json()['outcome'] == 'paused'
    with SessionLocal() as db:
        assert not auto.cards(db, db.get(User, member), time.date())


def test_automation_event_replay_and_cancelled_source(admin, monkeypatch):
    from datetime import datetime
    from studioos import chat_alerts, chat_automations as auto
    from studioos.db import SessionLocal, User

    local = datetime(2027, 1, 14, 9, 5)
    owner = admin.get('/api/auth/me').json()['user']['id']
    for env in ('STUDIOOS_CHAT_V2', 'STUDIOOS_CHAT_AUTOMATIONS', 'STUDIOOS_CHAT_LEAVE_CONFLICTS'):
        monkeypatch.setenv(env, 'true')
    for key, val in [('chat_brief_owner_id', owner), ('chat_auto_leave_paused', False)]:
        assert write(admin, 'put', '/api/settings/all/' + key, {'value': val}).status_code == 200
    source = [{'key': 'approved_leave_conflicts', 'text': 'Fictional conflict'}]
    monkeypatch.setattr(chat_alerts, '_approved_leave_conflicts', lambda *a: source[0])
    assert auto.tick(local)[0]['outcome'] == 'ok'
    assert auto.tick(local.replace(minute=13)) == []
    assert auto.tick(local.replace(minute=16))[0]['outcome'] == 'already_prepared'
    source[0] = None
    with SessionLocal() as db:
        assert auto.cards(db, db.get(User, owner), local.date()) == []
    assert auto.tick(local.replace(minute=31))[0]['outcome'] == 'clear'


def test_a_not_helpful_answer_is_shown_with_its_question_and_hidden_values(admin):
    from studioos.db import ChatMessage, SessionLocal
    reply = write(admin, 'post', '/api/chat', {'message': 'Hello, my number is 9876543210'})
    assert reply.status_code == 200, reply.text
    with SessionLocal() as db:
        answer = db.query(ChatMessage).filter(ChatMessage.speaker != 'user').order_by(ChatMessage.id.desc()).first().id
    assert write(admin, 'post', '/api/chat/feedback', {'message_id': answer, 'rating': 'down'}).status_code == 200
    row = admin.get(URL).json()['reasons'][0]
    assert row['question'].startswith('Hello') and '9876543210' not in row['question'] and row['answer']


def test_the_person_is_told_the_admin_can_read_it():
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'chat.js').read_text(encoding='utf-8')
    form = page[page.index('class="cx-feedback-form"'):page.index('Save feedback</button>')]
    assert "rating === 'down'" in form and 'The Admin can now read this question and answer' in form


def test_only_the_admin_reads_the_answers_marked_not_helpful(admin):
    from studioos.roles import ALL_ROLES
    for role in [r for r in ALL_ROLES if r != 'admin']:
        add_user(admin, f'fictional.{role}', role)
        with client_for(f'fictional.{role}') as person:
            assert person.get(URL).status_code == 403, role
