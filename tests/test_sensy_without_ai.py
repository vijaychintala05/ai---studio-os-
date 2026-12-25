"""When the AI service cannot be reached, Sensy says so and still lists records for a plain request. Fictional data only."""
import pytest

from studioos import providers
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets, scripted  # noqa: F401
from tests.test_data_workspace import world  # noqa: F401
from tests.test_v0100_one_graph import add_user, client_for


@pytest.fixture
def down(scripted, monkeypatch):  # noqa: F811
    for name in ('STUDIOOS_AGENT_CHAT', 'STUDIOOS_AGENT_DRAFTS', 'STUDIOOS_CHAT_CARDS'):
        monkeypatch.setenv(name, 'true')

    def refuse(*_):
        raise RuntimeError('HTTP 503 from the AI provider')
    monkeypatch.setattr(providers, '_post_json', refuse)


def ask(client, words):
    r = write(client, 'post', '/api/chat', {'message': words})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_plain_list_still_comes_from_the_records(admin, world, down):  # noqa: F811
    before = _tickets()
    said = ask(admin, 'Show tasks')
    assert said['reply'].startswith('Sensy could not be reached') and 'Showing' in said['reply']
    assert _tickets() == before          # a list never makes a change request


def test_anything_else_says_what_happened_and_guesses_nothing(admin, world, down):  # noqa: F811
    reply = ask(admin, 'Why is the lake house running late?')['reply']
    assert reply.startswith('Sensy could not answer.') and 'problem on its side' in reply and 'No record changed' in reply


def test_the_list_keeps_to_what_the_person_may_see(admin, world, down):  # noqa: F811
    add_user(admin, 'fictional.no.projects', 'architect')
    client = client_for('fictional.no.projects')
    try:
        reply = ask(client, 'Show tasks')['reply']
    finally:
        client.close()
    assert 'Showing' not in reply and 'could not find matching records' in reply
