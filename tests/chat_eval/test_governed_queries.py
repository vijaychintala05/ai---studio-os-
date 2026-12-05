"""Offline provider selections for permission-scoped answers and chart counts."""
import pytest

from studioos import chat_query
from tests.test_chat_conversation_mode import ai, ask, make_records  # noqa: F401
from tests.test_chat_lookups import model_rounds, tool  # noqa: F401
from tests.test_v0100_one_graph import add_user, client_for


@pytest.mark.parametrize('language', ['en', 'hi', 'te', 'hinglish'])
def test_site_role_gets_no_finance_records(admin, model_rounds, monkeypatch, language):
    make_records(admin)
    add_user(admin, 'fictional.site.evaluator', 'site_engineer')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    calls = model_rounds(lambda _number, _payload: tool('chat_query', {'type': 'system.invoice', 'language': language}))
    with client_for('fictional.site.evaluator') as site:
        result = ask(site, 'Which sale amounts were recorded?')
    assert result['reply'] == chat_query.denied(language)
    assert 'record_cards' not in result and len(calls) == 1


def test_exact_chart_counts_are_computed_from_records(admin, model_rounds, monkeypatch):
    make_records(admin)
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    calls = model_rounds(lambda _number, _payload: tool('chat_query', {
        'type': 'system.task', 'group_by': 'status', 'aggregate': 'count',
    }))
    result = ask(admin, 'Chart the distribution of fictional work by each state.')
    assert 'record_cards' in result, result
    chart = next(node for node in result['record_cards'][0]['component']['children'] if node['type'] == 'Chart')
    assert chart['series'][0]['count'] == 2
    assert len(calls) == 1


def test_general_answers_have_a_server_label(admin, model_rounds, monkeypatch):
    from tests.test_chat_lookups import answer

    make_records(admin)
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    model_rounds(lambda _number, _payload: answer('Low-VOC paint can help improve indoor air quality.'))
    response = ask(admin, 'What is a general benefit of low-VOC paint?')
    assert response['reply'].startswith("Not from your firm's data.")
    assert 'record_cards' not in response
