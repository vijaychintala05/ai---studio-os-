"""One provider-neutral tool loop: ask, run the requested tools, send the results back, repeat.

Bounded: at most ``max_rounds`` model requests per message, and at most ``MAX_CALLS_PER_ROUND`` tool calls per
round. On the last round no tools are offered, so the model must answer. A tool that fails returns an error
result to the model; it never ends the turn with an exception.
"""
from __future__ import annotations

import json

from .agent_providers import ReplyError

MAX_CALLS_PER_ROUND = 4
LIMIT_REPLY = ('I reached the limit of lookups for one question. Try asking about one project, one person or one '
               'month at a time.')


class AgentError(RuntimeError):
    pass


def run(adapter, *, model, system, question, tools, execute, post, key, max_tokens=1200, max_rounds=4):
    """Return the model's final text. ``execute(name, args) -> str`` must never raise. ``post(url, headers, body)``
    sends one request and returns the decoded JSON reply (injected so tests and the metered caller can wrap it)."""
    url = adapter.url.format(model=model)
    headers = adapter.headers(key)
    messages = adapter.start(question)
    for round_number in range(max_rounds):
        offered = tools if round_number < max_rounds - 1 else []
        body = adapter.request(model, system, messages, offered, max_tokens)
        try:
            turn = adapter.parse(post(url, headers, body))
        except ReplyError as error:
            raise AgentError(str(error)) from None
        if not turn.calls:
            if not turn.text.strip():
                raise AgentError('The AI did not return an answer.')
            return turn.text.strip()
        if round_number == max_rounds - 1:
            break
        results = []
        for call in turn.calls[:MAX_CALLS_PER_ROUND]:
            results.append((call, _safe(execute, call.name, call.args)))
        messages = adapter.append(messages, turn, results)
    return LIMIT_REPLY


def _safe(execute, name, args) -> str:
    try:
        return execute(name, args)
    except Exception:       # a tool failure is information for the model, never a crash of the turn
        return json.dumps({'error': 'That lookup could not be run.'})
