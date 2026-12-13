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
LIMIT_REPLY = ('I reached the limit of lookups for one question. Try asking about one project, one person or one '
               'month at a time.')


class AgentError(RuntimeError):
    pass


def run(adapter, *, model, system, question, tools, execute, post, key, max_tokens=1200, max_rounds=MAX_ROUNDS):
    """Return the model's final text. ``execute(name, args) -> str`` must never raise. ``post(url, headers, body)``
    sends one request and returns the decoded JSON reply (injected so tests and the metered caller can wrap it).

    ``tools`` is read again for every request, so ``execute`` may add to it during the turn (a form the agent opens)."""
    url = adapter.url.format(model=model)
    headers = adapter.headers(key)
    messages = adapter.start(question)
    for round_number in range(max_rounds):
        last_round = round_number == max_rounds - 1
        body = adapter.request(model, system, messages, tools, max_tokens, allow_calls=not last_round)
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
            if number < MAX_CALLS_PER_ROUND:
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
