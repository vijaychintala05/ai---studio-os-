"""When the AI's lookup step fails in a known way, the same message is retried once without lookups. Fictional data and a
fake network only."""
import json

import httpx
import pytest

from studioos import provider_stream, providers
from studioos.ai_usage import last_call, usage_totals
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, ask, make_records, tickets  # noqa: F401 (fixture)
from tests.test_chat_lookups import answer, model_rounds, tool  # noqa: F401 (fixture)
from tests.test_chat_stream import ProviderBody, groq_delta

@pytest.fixture(autouse=True)
def lookups_on(ai, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_TOOLS', 'true')      # the shared fixture turns lookups off


USAGE = {'x_groq': {'usage': {'prompt_tokens': 900, 'completion_tokens': 40}}}
SECRET = 'PROVIDER-MESSAGE-MUST-NOT-LEAK'


def error_event(code='tool_use_failed'):
    return {'error': {'message': SECRET, 'type': 'invalid_request_error', 'code': code,
                      'failed_generation': 'Asha Made Up raw text ' + SECRET}}


def install_stream(monkeypatch, *bodies):
    """Each model request gets the next scripted stream; the requests are recorded."""
    sent, queue = [], list(bodies)
    real = httpx.AsyncClient

    def handle(request):
        sent.append(json.loads(request.content))
        assert last_call()['status'] == 'reserved'
        return httpx.Response(200, stream=queue.pop(0))

    monkeypatch.setattr(provider_stream.httpx, 'AsyncClient',
                        lambda **kwargs: real(transport=httpx.MockTransport(handle), **kwargs))
    return sent


def good(text):
    return ProviderBody(groq_delta(json.dumps({'intent': 'answer', 'reply': text})), USAGE, '[DONE]')


def chat_stream(client, message):
    response = write(client, 'post', '/api/chat/stream', {'message': message})
    assert response.status_code == 200
    return response.text


# ---- the failure that was seen on the NAS ----------------------------------------------------------------------------------

def test_a_failed_tool_call_in_the_stream_is_retried_without_lookups(admin, ai, monkeypatch):
    make_records(admin)
    sent = install_stream(monkeypatch, ProviderBody(error_event()), good('The chart of accounts is on the Books screen.'))
    before = tickets()
    text = chat_stream(admin, 'what are the chart of accounts available')
    assert 'The chart of accounts is on the Books screen.' in text and 'event: result' in text
    assert len(sent) == 2 and 'tools' in sent[0] and 'tools' not in sent[1]            # second try is the ordinary path
    assert 'Fictional Lake House' in sent[1]['messages'][0]['content']                 # ...which has the records in its prompt
    assert SECRET not in text and 'AI provider error' not in text
    assert usage_totals()['calls'] == 2 and last_call()['status'] == 'settled' and tickets() == before


def test_the_failed_first_call_keeps_its_full_reservation_and_both_calls_are_metered(admin, ai, monkeypatch):
    make_records(admin)
    install_stream(monkeypatch, ProviderBody(error_event()), good('Fine.'))
    chat_stream(admin, 'what are the chart of accounts available')
    assert usage_totals()['calls'] == 2          # the failed call is counted too, at its full reservation


def test_if_the_retry_also_fails_the_person_gets_a_plain_message_with_only_the_error_code(admin, ai, monkeypatch):
    make_records(admin)
    sent = install_stream(monkeypatch, ProviderBody(error_event()), ProviderBody(error_event('server_error')))
    text = chat_stream(admin, 'what are the chart of accounts available')
    assert len(sent) == 2                                                               # one retry, never more
    assert 'The AI provider stopped before finishing its reply (code: server_error)' in text
    assert SECRET not in text and 'Asha Made Up' not in text and 'raw text' not in text


def test_the_error_code_is_shown_when_there_is_nothing_to_retry(admin, ai, monkeypatch):
    make_records(admin)
    monkeypatch.setenv('STUDIOOS_CHAT_TOOLS', 'false')                                  # no lookups, so no second chance
    sent = install_stream(monkeypatch, ProviderBody(error_event('rate_limit_exceeded')))
    text = chat_stream(admin, 'how are things?')
    assert len(sent) == 1 and 'code: rate_limit_exceeded' in text and 'busy or its limit' in text
    assert SECRET not in text


@pytest.mark.parametrize('weird', [{'error': 'plain text'}, {'error': {'code': 'has spaces and <b>html</b>'}},
                                   {'type': 'error'}, {'error': {'code': 'x' * 80}}])
def test_odd_error_events_never_put_provider_text_in_the_reply(weird):
    assert provider_stream._error_code(weird) == ''


def test_error_codes_are_short_and_plain():
    assert provider_stream._error_code({'error': {'code': 'tool_use_failed', 'type': 'invalid_request_error'}}) == 'tool_use_failed'
    assert provider_stream._error_code({'type': 'error', 'error': {'type': 'overloaded_error'}}) == 'overloaded_error'


# ---- the same recovery without streaming ------------------------------------------------------------------------------------

def test_http_400_from_the_provider_in_the_lookup_step_is_retried_without_lookups(admin, model_rounds):
    make_records(admin)
    bodies = []

    def choose(number, body):
        bodies.append(body)
        if number == 1:
            raise RuntimeError('AI provider returned HTTP 400')
        return answer('The chart of accounts is on the Books screen.')

    model_rounds(choose)
    reply = ask(admin, 'what are the chart of accounts available')['reply']
    assert 'The chart of accounts is on the Books screen.' in reply
    assert 'tools' in bodies[0] and 'tools' not in bodies[1]


def test_an_invented_read_only_lookup_name_is_retried_without_lookups(admin, model_rounds):
    make_records(admin)
    bodies = []

    def choose(number, body):
        bodies.append(body)
        if number == 1:
            return tool('get_chart_of_accounts', {})
        return answer('Open the Books screen to see the chart of accounts.')

    model_rounds(choose)
    reply = ask(admin, 'what are the chart of accounts available')['reply']
    assert 'Open the Books screen' in reply and 'tools' not in bodies[1] and len(bodies) == 2


@pytest.mark.parametrize('name', ['create_draft', 'propose_record'])
def test_asking_for_a_lookup_that_writes_still_stops_the_turn(admin, model_rounds, name):
    make_records(admin)
    count = []

    def choose(number, body):
        count.append(number)
        return tool(name, {'message': 'Create a fictional record'})

    model_rounds(choose)
    before = tickets()
    reply = ask(admin, 'Could you describe my project portfolio?')['reply']
    assert 'lookup is unavailable' in reply and count == [1] and tickets() == before     # no retry


@pytest.mark.parametrize('code', [401, 403, 429, 500, 503])
def test_wrong_keys_limits_and_outages_are_not_retried(admin, model_rounds, code):
    make_records(admin)
    count = []

    def choose(number, body):
        count.append(number)
        raise RuntimeError(f'AI provider returned HTTP {code}')

    model_rounds(choose)
    reply = ask(admin, 'what tasks are open?')['reply']
    assert f'HTTP {code}' in reply and count == [1]


def test_the_spending_cap_is_not_retried(admin, model_rounds, monkeypatch):
    make_records(admin)
    count = []

    def choose(number, body):
        count.append(number)
        monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '0.000001')
        return tool('list_projects', ident=f'call_{number}')

    model_rounds(choose)
    reply = ask(admin, 'Could you describe my project portfolio?')['reply']
    assert 'budget exhausted' in reply and count == [1]


# ---- the safety checks still apply to the retried answer --------------------------------------------------------------------

def test_a_money_answer_from_the_retry_still_cannot_invent_a_figure(admin, model_rounds):
    make_records(admin)

    def choose(number, body):
        if number == 1:
            raise RuntimeError('AI provider returned HTTP 400')
        return answer('The budget for Fictional Lake House is ₹9,99,999 and Pretend Hill Office is ₹1,11,111.')

    model_rounds(choose)
    reply = ask(admin, 'What is the budget for Fictional Lake House?')['reply']
    assert '9,99,999' not in reply and '1,11,111' not in reply


def test_the_retry_sees_no_lookup_results_and_creates_nothing_extra(admin, model_rounds):
    make_records(admin)
    seen = []

    def choose(number, body):
        seen.append(json.dumps(body))
        if number == 1:
            return tool('get_chart_of_accounts', {})
        return answer('Open the Books screen.')

    model_rounds(choose)
    before = tickets()
    ask(admin, 'what are the chart of accounts available')
    assert '"role": "tool"' not in seen[1] and 'untrusted_records' not in seen[1] and tickets() == before


def test_the_lookup_instructions_name_the_rule_about_invented_lookups():
    from studioos.chat_converse import lookups_prompt
    text = lookups_prompt(finance=True)
    assert 'by their exact names, and never invent one' in text and 'chart of accounts' in text
