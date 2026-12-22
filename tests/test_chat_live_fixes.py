"""Fixes found by driving the chat with a live AI (CHAT_PARITY rounds). Fictional data only."""
from __future__ import annotations

import io
import json

from studioos import providers


def test_chat_ai_calls_name_the_client_so_groq_does_not_refuse_them(monkeypatch):
    seen = {}

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=0):
        seen['agent'] = req.get_header('User-agent')
        return Reply(json.dumps({'choices': []}).encode())

    monkeypatch.setattr(providers.request, 'urlopen', fake_urlopen)
    providers._post_json('https://api.groq.com/openai/v1/chat/completions', {'Authorization': 'Bearer fictional'}, {})
    assert seen['agent'] == 'StudioOS'       # Python's own default is refused by Groq with HTTP 403


def test_a_reply_that_promises_a_draft_but_made_none_is_not_shown(admin, monkeypatch):
    """Found with a live model: typed "Add a supplier Asahad False Ceiling, phone ..." and the reply said
    "Here's the draft ... Ready for you to review and approve" although no proposal (and no ticket) existed."""
    from studioos import agent_chat

    assert agent_chat.claims_a_draft_without_one("Here's the draft for the new vendor. Ready for you to review and approve.", {})
    assert agent_chat.claims_a_draft_without_one("I've drafted this: New supplier.", {'proposals': []})
    assert not agent_chat.claims_a_draft_without_one("Here's the draft.", {'proposals': [{'ticket_id': 1}]})
    assert not agent_chat.claims_a_draft_without_one('We have 3 projects.', {})
    assert agent_chat.claims_a_draft_without_one('Drafted. Please check the card below and approve it.', {})
    assert not agent_chat.claims_a_draft_without_one('What is the supplier called?', {})


from tests.conftest import write  # noqa: E402
from tests.test_agent_chat_wiring import scripted  # noqa: E402,F401  (fixture)
from tests.test_data_workspace import world  # noqa: E402,F401  (fixture and fictional data)


def test_chat_never_says_a_draft_is_waiting_when_the_model_made_none(admin, world, scripted, monkeypatch):  # noqa: F811
    from studioos.db import ApprovalTicket, SessionLocal

    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')        # without cards the ordinary chat makes the draft
    replies, calls = scripted
    replies.append({'content': [{'type': 'text', 'text': "Here's the draft: supplier Fictional Ceilings, phone 9000000000. "
                                                          'Ready for you to review and approve.'}]})
    with SessionLocal() as db:
        before = db.query(ApprovalTicket).count()
    r = write(admin, 'post', '/api/chat', {'message': 'Add a supplier Fictional Ceilings, phone 9000000000'})
    assert r.status_code == 200, r.text
    reply = r.json()['reply']
    assert 'not drafted anything' in reply and 'Ready for you' not in reply
    assert not r.json().get('pending')
    with SessionLocal() as db:
        assert db.query(ApprovalTicket).count() == before


def test_the_agent_is_told_what_the_persons_role_cannot_do():
    """Found with a live model: a viewer typed "add a supplier Test Paints" and was asked for the supplier's phone and
    email, as if chat could do it. The screens refuse a viewer, so chat must too, before collecting details."""
    from types import SimpleNamespace

    from studioos import agent_chat

    viewer = agent_chat.role_note(SimpleNamespace(role='viewer'), has_forms=False)
    assert 'viewer' in viewer and 'Nothing can be changed' in viewer and 'Do not ask them for details' in viewer
    engineer = agent_chat.role_note(SimpleNamespace(role='site_engineer'), has_forms=True)
    assert 'site engineer' in engineer and 'Offer only what open_form lists' in engineer


def test_a_form_opened_on_the_last_lookup_round_can_still_be_proposed(admin, world, scripted, monkeypatch):  # noqa: F811
    """Found with a live model (Groq returned HTTP 400 "Tool choice is none, but model called a tool"): three lookups and
    open_form used the 5 rounds a message gets, so the proposal round was switched off. One extra round is granted
    when a form has just been opened."""
    from studioos.db import ApprovalTicket, SessionLocal

    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    replies, calls = scripted

    def tool(tool_name, **args):
        return {'content': [{'type': 'tool_use', 'id': f't{len(replies)}', 'name': tool_name, 'input': args}]}

    replies += [tool('describe_data', tables=['parties']), tool('describe_data', tables=['projects']),
                tool('describe_data', tables=['tasks']), tool('open_form', forms=['project_and_work_manage']),
                tool('propose_project_and_work_manage', operation='create_vendor', name='Fictional Ceilings', phone='9000000000'),
                {'content': [{'type': 'text', 'text': 'Drafted. Please check the card below and approve it.'}]}]
    with SessionLocal() as db:
        before = db.query(ApprovalTicket).count()
    r = write(admin, 'post', '/api/chat', {'message': 'Add a supplier Fictional Ceilings, phone 9000000000'})
    assert r.status_code == 200, r.text
    assert 'limit of lookups' not in r.json()['reply'], r.json()['reply']
    with SessionLocal() as db:
        assert db.query(ApprovalTicket).count() == before + 1


# ---- leave through chat (parity with the People screen) --------------------------------------------------------------
from tests.test_people_leave import Y, decide, monday, team  # noqa: E402,F401  (fixture and fictional dates)


def _scripted_leave(replies, **fields):
    def tool(tool_name, **args):
        return {'content': [{'type': 'tool_use', 'id': f'l{len(replies)}', 'name': tool_name, 'input': args}]}

    replies += [tool('open_form', forms=['people_leave_draft']),
                tool('propose_people_leave_draft', **fields),
                {'content': [{'type': 'text', 'text': 'Drafted. Please check the card below and approve it.'}]}]


def test_a_site_engineer_asks_for_leave_in_chat_and_a_manager_approves_it(admin, team, scripted, monkeypatch):  # noqa: F811
    """Before: chat answered "Changes are made on screen" and the AI promised leave it had no tool for."""
    from studioos.db import SessionLocal
    from studioos.work_mgmt_models import LeaveRequest

    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    replies, calls = scripted
    day = monday(Y, 3)
    _scripted_leave(replies, operation='request_leave', leave_type='Casual', from_date=day.isoformat(),
                    to_date=day.isoformat(), reason='Family function')
    r = write(team['site'], 'post', '/api/chat', {'message': 'I need casual leave on that Monday for a family function'})
    assert r.status_code == 200, r.text
    ticket_id = r.json().get('ticket_id')
    assert ticket_id, r.json()
    with SessionLocal() as db:
        assert db.query(LeaveRequest).filter(LeaveRequest.user_id == team['site_id']).count() == 0   # a draft saves nothing
    assert decide(team['manager'], ticket_id).status_code == 200
    with SessionLocal() as db:
        rows = db.query(LeaveRequest).filter(LeaveRequest.user_id == team['site_id']).all()
        assert len(rows) == 1 and str(rows[0].from_date) == day.isoformat()     # for the person who asked, not anyone else


def test_chat_leave_for_someone_else_is_refused_like_the_screen(admin, team, scripted, monkeypatch):  # noqa: F811
    from studioos.db import ApprovalTicket, SessionLocal

    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    day = monday(Y, 3, 2)
    screen = write(team['site'], 'post', '/api/people/leave/ask', {'leave_type': 'Casual', 'from_date': day.isoformat(),
                                                                    'to_date': day.isoformat(), 'user_id': team['arch_id']})
    with SessionLocal() as db:
        before = db.query(ApprovalTicket).count()
    replies, calls = scripted
    _scripted_leave(replies, operation='request_leave', leave_type='Casual', from_date=day.isoformat(),
                    to_date=day.isoformat(), user_id=team['arch_id'])
    r = write(team['site'], 'post', '/api/chat', {'message': 'Book casual leave for the architect on that Monday'})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        made = db.query(ApprovalTicket).count() - before
    assert (screen.status_code == 200) == (made > 0), (screen.status_code, screen.text, made, r.json())


def test_the_agent_is_told_to_propose_at_once_when_it_has_every_detail():
    """Found with a live model: it opened the leave form with every detail given, then asked "If everything looks
    correct, I'll draft it", an extra step because the approval card already is the confirmation."""
    from studioos import agent_chat

    assert 'call its propose_ tool at once' in agent_chat.SYSTEM_DRAFTS
    assert 'the card the proposal makes is the confirmation' in agent_chat.SYSTEM_DRAFTS


def test_the_last_request_tells_the_model_tools_are_off():
    """Found with a live model: it kept looking things up for all five requests, then called a tool on the last one
    (tools off) and the provider answered HTTP 400 "Tool choice is none, but model called a tool"."""
    from types import SimpleNamespace

    from studioos import agent_loop

    systems = []

    class Adapter:
        url = 'https://example.invalid/{model}'

        def headers(self, key):
            return {}

        def start(self, text):
            return [text]

        def request(self, model, system, messages, tools, max_tokens, allow_calls=True):
            systems.append((system, allow_calls))
            return {}

        def parse(self, reply):
            call = SimpleNamespace(name='describe_data', args={})
            return SimpleNamespace(calls=[call] if len(systems) < 3 else [], text='Done.')

        def append(self, messages, turn, results):
            return messages

    agent_loop.run(Adapter(), model='m', system='S', question='q', tools=[], execute=lambda n, a: '{}',
                   post=lambda u, h, b: {}, key='k', max_rounds=3)
    assert [flag for _s, flag in systems] == [True, True, False]
    assert systems[-1][0].startswith('S') and 'tools are now switched off' in systems[-1][0]
    assert 'switched off' not in systems[0][0]


def test_a_proposal_on_the_last_request_still_runs_for_openai_style_models():
    """Found with gpt-oss on Groq: it asked for propose_ on the last request, which had tools off, and Groq answered
    HTTP 400. On that request only propose_ tools stay callable."""
    from types import SimpleNamespace

    from studioos import agent_loop
    from studioos.agent_providers import OpenAI

    ran, seen_tools = [], []

    class Adapter(OpenAI):
        def request(self, model, system, messages, tools, max_tokens, allow_calls=True):
            seen_tools.append(([t['name'] for t in tools], allow_calls))
            return {}

        def parse(self, reply):
            if len(seen_tools) < 2:
                return SimpleNamespace(calls=[SimpleNamespace(name='describe_data', args={})], text='')
            return SimpleNamespace(calls=[SimpleNamespace(name='propose_x', args={'a': 1})], text='')

        def append(self, messages, turn, results):
            return messages

    tools = [{'name': 'describe_data'}, {'name': 'propose_x'}]
    text = agent_loop.run(Adapter(), model='m', system='S', question='q', tools=tools,
                          execute=lambda n, a: ran.append(n) or '{}', post=lambda u, h, b: {}, key='k', max_rounds=2,
                          closing_prefix='propose_', closing_text='DONE')
    assert text == 'DONE' and ran == ['describe_data', 'propose_x']
    assert seen_tools[-1] == (['propose_x'], True)


def test_a_provider_refusal_on_the_last_request_gives_the_plain_limit_message():
    """The model asked for yet another lookup on the last request and Groq answered HTTP 400. The person should read the
    plain "limit of lookups" sentence, not "AI provider returned HTTP 400"."""
    from types import SimpleNamespace

    from studioos import agent_loop

    class Adapter:
        url = 'https://example.invalid/{model}'

        def headers(self, key):
            return {}

        def start(self, text):
            return [text]

        def request(self, *args, **kwargs):
            return {}

        def parse(self, reply):
            return SimpleNamespace(calls=[SimpleNamespace(name='describe_data', args={})], text='')

        def append(self, messages, turn, results):
            return messages

    sent = []

    def post(url, headers, body):
        sent.append(1)
        if len(sent) == 2:
            raise RuntimeError('AI provider returned HTTP 400')
        return {}

    text = agent_loop.run(Adapter(), model='m', system='S', question='q', tools=[], execute=lambda n, a: '{}', post=post,
                          key='k', max_rounds=2)
    assert text == agent_loop.LIMIT_REPLY
