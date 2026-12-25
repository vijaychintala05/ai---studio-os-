"""One provider-neutral tool loop: ask, run the requested tools, send the results back, repeat.

Bounded by ``max_rounds`` (plus one optional legacy form round) and ``MAX_CALLS_PER_ROUND``.
The final request is answer-only unless the legacy caller enables closing proposals. A tool that fails returns an error
result to the model; it never ends the turn with an exception.
"""
from __future__ import annotations

import json
import logging

from .agent_providers import ReplyError

log = logging.getLogger('studioos.agent')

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
# Sent with the last request of a turn, when tools are switched off, so the model answers instead of asking for one more lookup.
LAST_ROUND_NOTE = ("\n\nThis is your last request for this message: tools are now switched off. Do not call any tool. "
                   "Answer in words from what the tools already returned. If something is still missing, say exactly what "
                   "and ask the person for it.")
LIMIT_REPLY = ('I reached the limit of lookups for one question. Try asking about one project, one person or one '
               'month at a time.')


class AgentError(RuntimeError):
    pass


def run(adapter, *, model, system, question, tools, execute, post, key, max_tokens=1200, max_rounds=MAX_ROUNDS,
        reserve=None, earlier=(), question_back=None):
    """Return the model's final text. ``execute(name, args) -> str`` must never raise. ``post(url, headers, body)``
    sends one request and returns the decoded JSON reply (injected so tests and the metered caller can wrap it).

    ``tools`` is read again for every request, so ``execute`` may add to it during the turn (a form the agent opens).

    With a reserve predicate, the last-but-one round is kept for the proposal.

    ``earlier`` holds the conversation so far as (role, text) turns. ``question_back(text)`` returns a note when a reply
    asks the person something it could have looked up; the model is then told to look first, once."""
    url = adapter.url.format(model=model)
    headers = adapter.headers(key)
    messages = adapter.start(question, earlier) if earlier else adapter.start(question)
    round_number = 0
    looked = sent_back = False
    sent_under = None       # the instructions and tools of the previous request
    while round_number < max_rounds:
        last_round = round_number == max_rounds - 1
        reserved_round = reserve is not None and max_rounds >= 3 and round_number == max_rounds - 2

        rules = system + (LAST_ROUND_NOTE if last_round else RESERVED_NOTE if reserved_round else '')
        now = (rules, json.dumps(tools, sort_keys=True))
        if sent_under not in (None, now) and hasattr(adapter, 'rules_changed'):
            messages = adapter.rules_changed(messages)
        sent_under = now
        try:
            turn = adapter.parse(post(url, headers, adapter.request(model, rules, messages, tools, max_tokens,
                                                                    allow_calls=not last_round)))
        except ReplyError as error:
            raise AgentError(str(error)) from None
        except RuntimeError as error:
            if 'HTTP 400' not in str(error):
                raise
            log.warning('request refused by the provider (round %s): %s', round_number + 1, str(error)[:200])
            if last_round:
                return LIMIT_REPLY      # it had already used every lookup; say so plainly
            raise AgentError(str(error)) from None      # the ordinary chat answers instead of showing the person a code
        if not turn.calls:
            if not turn.text.strip():
                raise AgentError('The AI did not return an answer.')
            note = question_back(turn.text) if question_back and not (looked or sent_back or last_round) else None
            if note:
                sent_back = True
                round_number += 1
                messages = [*messages, turn.raw, *adapter.start(note)]
                continue
            return turn.text.strip()
        looked = True
        if last_round:
            break
        round_number += 1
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
        log.exception('lookup %s failed', name)     # the person sees only a plain sentence; the server log keeps the cause
        return json.dumps({'error': 'That lookup could not be run.'})
