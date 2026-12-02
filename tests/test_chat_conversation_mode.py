"""Conversation mode: the AI answers in plain language from records the person may see. Fictional data, fake AI only."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from studioos import providers
from studioos.db import ApprovalTicket, SessionLocal
from studioos.main import app
from tests.conftest import approved_form, write

MODEL = 'openai/gpt-oss-120b'
STAFF_PASSWORD = 'fictional-site-pass-81'
QUESTION = 'Could you tell me how things are going overall, in your own words?'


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


@pytest.fixture
def ai(admin, monkeypatch, tmp_path):
    """Groq switched on with a fake network. ai['answer'] is what the model says; ai['sent'] is what it received."""
    for name, value in {'GROQ_API_KEY': 'gsk-fictional-key', 'STUDIOOS_ALLOW_LIVE_AI': 'true', 'STUDIOOS_ENV': 'test',
                        'STUDIOOS_RATE_MODEL': MODEL, 'STUDIOOS_INPUT_USD_PER_1M': '0.15',
                        'STUDIOOS_OUTPUT_USD_PER_1M': '0.60', 'STUDIOOS_DAILY_USD_CAP': '5.00',
                        'STUDIOOS_CHAT_CONVERSATION': 'true',
                        'STUDIOOS_CHAT_TOOLS': 'false',  # Exercise the single-call fallback with these recordings.
                        'STUDIOOS_AI_USAGE_DB': str(tmp_path / 'usage.sqlite3')}.items():
        monkeypatch.setenv(name, value)
    for name in ('GROQ_MODEL', 'STUDIOOS_LIVE_TEST_ONLY', 'STUDIOOS_MAX_PROMPT_BYTES'):
        monkeypatch.delenv(name, raising=False)
    state = {'answer': {'intent': 'answer', 'reply': 'Things look steady.'}, 'sent': []}

    def fake(req, timeout=None):
        state['sent'].append(req.data.decode())
        answer = state['answer']
        return _FakeResponse(json.dumps(answer(req.data.decode()) if callable(answer) else answer))

    monkeypatch.setattr(providers.request, 'urlopen', fake)
    return state


def make_records(admin):
    ids = []
    for name, client_name in (('Fictional Lake House', 'Asha Made Up'), ('Pretend Hill Office', 'Ravi Not Real')):
        r = approved_form(admin, 'post', '/api/projects', {'name': name, 'client': client_name, 'budget': 750000})
        assert r.status_code == 200, r.text
        ids.append(r.json()['id'])
        t = approved_form(admin, 'post', '/api/tasks', {'project_id': ids[-1], 'title': f'Order tiles for {name}'})
        assert t.status_code == 200, t.text
    assert write(admin, 'post', '/api/settings/provider', {'provider': 'groq'}).status_code == 200
    return ids


def ask(client, message=QUESTION):
    r = write(client, 'post', '/api/chat', {'message': message})
    assert r.status_code == 200, r.text
    return r.json()


def tickets():
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(ApprovalTicket))


def test_answers_from_records_and_changes_nothing(admin, ai):
    make_records(admin)
    before = tickets()
    reply = ask(admin)['reply']
    assert 'Things look steady.' in reply and 'check' in reply.casefold()
    sent = ai['sent'][-1]
    assert 'Order tiles for Fictional Lake House' in sent and 'Order tiles for Pretend Hill Office' in sent
    assert len(ai['sent']) == 1                       # still one model call per message
    assert tickets() == before


def test_client_names_and_amounts_are_masked_then_restored(admin, ai):
    make_records(admin)

    def quote_budget(request_body):
        text = json.loads(request_body)['messages'][0]['content']
        assert 'Asha Made Up' not in request_body and '7,50,000' not in request_body
        placeholder = text.split('"budget": "')[1].split('"')[0]
        return {'intent': 'answer', 'reply': f'The budget is {placeholder}.'}

    ai['answer'] = quote_budget
    assert '7,50,000' in ask(admin)['reply']


def test_staff_see_only_their_projects_and_no_money(admin, ai):
    first, _second = make_records(admin)
    person = write(admin, 'post', '/api/users', {'username': 'fict_site', 'display_name': 'Fictional Site Person',
                                                 'password': STAFF_PASSWORD, 'role': 'site_engineer'})
    assert person.status_code == 200, person.text
    members = write(admin, 'put', f'/api/projects/{first}/members', {'user_ids': [person.json()['id']]})
    assert members.status_code == 200, members.text
    staff = TestClient(app)
    assert staff.post('/api/auth/login', json={'username': 'fict_site', 'password': STAFF_PASSWORD}).status_code == 200
    ask(staff)
    sent = ai['sent'][-1]
    assert 'Fictional Lake House' in sent
    assert 'Pretend Hill Office' not in sent and 'Ravi' not in sent
    assert '"budget"' not in sent and '"spent"' not in sent


def test_switched_off_by_default_no_records_sent_and_no_free_answer(admin, ai, monkeypatch):
    make_records(admin)
    monkeypatch.delenv('STUDIOOS_CHAT_CONVERSATION')
    reply = ask(admin)['reply']
    assert 'Things look steady.' not in reply
    assert 'Order tiles for' not in ai['sent'][-1]


def test_actions_still_work_in_conversation_mode(admin, ai):
    make_records(admin)
    ai['answer'] = {'intent': 'create_task', 'data': {'project': 'Fictional Lake House', 'title': 'Call the painter'}}
    before = tickets()
    body = ask(admin, 'Please remember the painter for the lake house job')
    assert tickets() == before + 1 and body['changed'] is False       # a draft, still waiting for approval


def test_many_records_stay_inside_the_request_limit(admin, ai, monkeypatch):
    make_records(admin)
    from studioos import chat_converse

    rows = [{'project': 'Fictional Lake House', 'title': f'Fictional task number {n} ' + 'x' * 120} for n in range(600)]
    text = chat_converse.records_prompt({'projects': [], 'open_tasks': rows}, 6000)
    assert len(text.encode()) <= 6000 and 'incomplete' in text


@pytest.mark.parametrize('answer', [{'intent': 'answer'}, {'intent': 'answer', 'reply': ''},
                                    {'intent': 'answer', 'reply': 5}, {'intent': 'answer', 'reply': 'x' * 4001}])
def test_malformed_answers_are_refused(answer):
    with pytest.raises(ValueError):
        providers._decode(json.dumps(answer))
