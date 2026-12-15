"""One provider-neutral tool loop: ask, run the requested tools, send the results back, repeat.

Bounded: at most ``max_rounds`` model requests per message, and at most ``MAX_CALLS_PER_ROUND`` tool calls per
round. On the last round the model may not call a tool, so it must answer. A tool that fails returns an error
result to the model; it never ends the turn with an exception.
"""
from __future__ import annotations

import json

from .agent_providers import ReplyError

MAX_CALLS_PER_ROUND = 4
MAX_ROUNDS = 4
# With drafts on, opening a form takes one round of its own (agent_drafts.open_form_tool), so one more is allowed.
MAX_ROUNDS_WITH_FORMS = 5
# AI Chat V2 only: one more round, so the last tool round can be kept for the proposal (see ``reserve``).
V2_MAX_ROUNDS_WITH_FORMS = 6
# With drafts on, the last round that may still call a tool is kept for the proposal (or a question to the person): by
# then only the names ``reserve`` accepts are run. Without this a model that spends its last tool round opening a form
# or reading one more table can never propose, and then has to say so (or, worse, claim a draft that does not exist).
RESERVED_NOTE = ('\n\nThis is your last round for tools. Only propose_ tools and draft_action will run now. '
                 'If you cannot propose, say plainly what is missing. Never say a draft is ready unless a propose_ tool '
                 'just answered that it is.')
RESERVED_REFUSAL = 'No more lookups are possible. Propose now, or answer the person in words.'
LIMIT_REPLY = ('I reached the limit of lookups for one question. Try asking about one project, one person or one '
               'month at a time.')


class AgentError(RuntimeError):
    pass


def run(adapter, *, model, system, question, tools, execute, post, key, max_tokens=1200, max_rounds=MAX_ROUNDS,
        reserve=None):
    """Return the model's final text. ``execute(name, args) -> str`` must never raise. ``post(url, headers, body)``
    sends one request and returns the decoded JSON reply (injected so tests and the metered caller can wrap it).

    ``tools`` is read again for every request, so ``execute`` may add to it during the turn (a form the agent opens).

    ``reserve`` (optional) is a function ``name -> bool``. When given, the last round that may call tools only runs
    the tools it accepts (the proposals), so one round is always left for the proposal itself."""
    url = adapter.url.format(model=model)
    headers = adapter.headers(key)
    messages = adapter.start(question)
    for round_number in range(max_rounds):
        last_round = round_number == max_rounds - 1
        reserved_round = reserve is not None and max_rounds >= 3 and round_number == max_rounds - 2
        body = adapter.request(model, system + (RESERVED_NOTE if reserved_round else ''), messages, tools, max_tokens, allow_calls=not last_round)
        try:
            turn = adapter.parse(post(url, headers, body))
        except ReplyError as error:
            raise AgentError(str(error)) from None
        if not turn.calls:
            if not turn.text.strip():
                raise AgentError('The AI did not return an answer.')
            return turn.text.strip()
        if last_round:
            break
        results = []
        for number, call in enumerate(turn.calls):
            if reserved_round and not reserve(call.name):
                results.append((call, json.dumps({'error': RESERVED_REFUSAL})))
            elif number < MAX_CALLS_PER_ROUND:
                results.append((call, _safe(execute, call.name, call.args)))
            else:       # every call needs a result or the provider rejects the next request
                results.append((call, json.dumps({'error': 'Too many lookups at once. Ask for fewer.'})))
        messages = adapter.append(messages, turn, results)
    return LIMIT_REPLY


def _safe(execute, name, args) -> str:
    try:
        return execute(name, args)
    except Exception:       # a tool failure is information for the model, never a crash of the turn
        return json.dumps({'error': 'That lookup could not be run.'})
