"""The new chat is the only chat: the server file fixes it on, and it never ends in a dead end the old chat avoided."""
import re
from pathlib import Path

from studioos import agent_chat, agent_loop

from .conftest import write
from .test_agent_chat_wiring import scripted  # noqa: F401  (fixture)
from .test_chat_everyday_money import PROJECT, books, chat

ROOT = Path(__file__).resolve().parents[1]


def test_the_server_file_runs_only_the_new_chat():
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    assert re.search(r'^      STUDIOOS_CHAT_V2: "true"$', compose, re.M)
    for name in ('env.live.example', 'env.test.example'):
        assert 'STUDIOOS_CHAT_V2=' not in (ROOT / name).read_text(encoding='utf-8'), name


def _agent_on(monkeypatch, answer):
    for name in ('AGENT_CHAT', 'AGENT_DRAFTS', 'CHAT_CARDS', 'CHAT_V2'):
        monkeypatch.setenv('STUDIOOS_' + name, 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'off')
    monkeypatch.setattr(agent_chat, 'answer', answer)


def test_new_chat_still_drafts_an_expense_when_the_assistant_runs_out_of_lookups(admin, scripted, monkeypatch):  # noqa: F811
    books(admin)
    _agent_on(monkeypatch, lambda *a, **k: (agent_loop.LIMIT_REPLY, []))
    assert chat(admin, f'Spent 5000 cash on cement for {PROJECT}').get('item_id')


def test_new_chat_still_drafts_an_expense_when_the_assistant_fails(admin, scripted, monkeypatch):  # noqa: F811
    books(admin)

    def fail(*a, **k):
        raise agent_loop.AgentError('no answer')

    _agent_on(monkeypatch, fail)
    assert chat(admin, f'Spent 5000 cash on cement for {PROJECT}').get('item_id')


def test_new_chat_never_says_a_draft_is_ready_when_none_was_made(admin, scripted, monkeypatch):  # noqa: F811
    for name in ('AGENT_CHAT', 'AGENT_DRAFTS', 'CHAT_CARDS', 'CHAT_V2'):
        monkeypatch.setenv('STUDIOOS_' + name, 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'off')
    replies, _ = scripted
    replies.append({'content': [{'type': 'text', 'text': "Here's the draft: supplier Fictional Ceilings. "
                                                          'Ready for you to review and approve.'}]})
    reply = write(admin, 'post', '/api/chat', {'message': 'Add a supplier Fictional Ceilings'}).json()['reply']
    assert 'not drafted anything' in reply and 'Ready for you' not in reply, reply


def test_new_chat_still_answers_whats_pending_when_the_assistant_fails(monkeypatch):
    from studioos import main, providers
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')

    def fail(*a, **k):
        raise agent_loop.AgentError('no answer')

    monkeypatch.setattr(agent_chat, 'answer', fail)
    monkeypatch.setattr(providers, 'resolve_credentials', lambda provider: ('k', 'm', None))
    assert main._agent_reply(None, None, "What's pending?", 'openai', None, 1) is None
