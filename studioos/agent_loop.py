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
# Sent with the last request of a turn, when tools are switched off. Some models (gpt-oss on Groq) call a tool anyway and the
# provider then answers HTTP 400 "Tool choice is none, but model called a tool"; saying so in words stops that.
LAST_ROUND_NOTE = ("\n\nThis is your last request for this message: tools are now switched off. Do not call any tool. "
                   "Answer in words from what the tools already returned. If something is still missing, say exactly what "
                   "and ask the person for it.")
BAD_CALL_NOTE = ('\n\nYour last tool call was refused because a required field was missing or wrong. Call the tool again '
                 'and give every required field.')
LIMIT_REPLY = ('I reached the limit of lookups for one question. Try asking about one project, one person or one '
               'month at a time.')


class AgentError(RuntimeError):
    pass


def run(adapter, *, model, system, question, tools, execute, post, key, max_tokens=1200, max_rounds=MAX_ROUNDS,
        reserve=None, extra_round_after=None, closing_prefix=None, closing_text=''):
    """Return the model's final text. ``execute(name, args) -> str`` must never raise. ``post(url, headers, body)``
    sends one request and returns the decoded JSON reply (injected so tests and the metered caller can wrap it).

    ``tools`` is read again for every request, so ``execute`` may add to it during the turn (a form the agent opens).

    ``extra_round_after`` names a tool (``open_form``). If the model has just called it when the last round arrives, one
    more round is granted so the model can use what it opened: otherwise it asks for the form on the last-but-one round,
    is then forbidden to call the proposal tool and either errors (Groq: HTTP 400 "Tool choice is none") or says a
    draft is ready when none exists.

    ``closing_prefix`` / ``closing_text``: on the last request only tools whose name starts with the prefix (the
    ``propose_`` tools) stay callable, for models whose adapter sets ``closing_proposals`` (OpenAI and Groq). Without
    this, gpt-oss still asks for the proposal on the last request, which is switched off, and Groq refuses the whole
    request (HTTP 400). If it does propose, the proposal is run and ``closing_text`` is the reply, with no further
    request.

    With a reserve predicate, keep the bounded V2 proposal round. Legacy closing options do not apply."""
    url = adapter.url.format(model=model)
    headers = adapter.headers(key)
    messages = adapter.start(question)
    round_number = 0
    opened_last_round = False
    while round_number < max_rounds:
        last_round = round_number == max_rounds - 1
        reserved_round = reserve is not None and max_rounds >= 3 and round_number == max_rounds - 2
        if last_round and opened_last_round and extra_round_after and reserve is None:
            max_rounds += 1             # once: the next round is the last, and it ends the turn
            last_round = False
            opened_last_round = False
            extra_round_after = None    # a form opened at any earlier round counts: the model may not have proposed yet
        closing = ([t for t in tools if t['name'].startswith(closing_prefix)]
                   if last_round and reserve is None and closing_prefix and getattr(adapter, 'closing_proposals', False) else [])

        def build(extra=''):
            if closing:
                return adapter.request(model, system + LAST_ROUND_NOTE.replace('Do not call any tool.', 'Only a propose_ tool may be called.') + extra,
                                       messages, closing, max_tokens, allow_calls=True)
            note = LAST_ROUND_NOTE if last_round else RESERVED_NOTE if reserved_round else ''
            return adapter.request(model, system + note + extra, messages, tools, max_tokens, allow_calls=not last_round)

        body = build()
        retried = False
        while True:
            try:
                turn = adapter.parse(post(url, headers, body))
                break
            except ReplyError as error:
                raise AgentError(str(error)) from None
            except RuntimeError as error:
                if 'tool_use_failed' in str(error) and not retried:
                    # The provider checks the model's tool call against the tool's schema and refuses the whole request when a
                    # required field is missing. That is the model's slip, not the person's: say so and ask once more.
                    retried = True
                    log.warning('provider refused a malformed tool call; retrying once (round %s)', round_number + 1)
                    body = build(BAD_CALL_NOTE)
                    continue
                if last_round and 'HTTP 400' in str(error):
                    log.warning('last request refused by the provider: %s', str(error)[:200])
                    return LIMIT_REPLY      # the model insisted on another lookup after tools were switched off; say so plainly
                raise
        if not turn.calls:
            if not turn.text.strip():
                raise AgentError('The AI did not return an answer.')
            return turn.text.strip()
        if last_round and closing:
            ran = [call for call in turn.calls[:MAX_CALLS_PER_ROUND] if call.name.startswith(closing_prefix)]
            for call in ran:
                _safe(execute, call.name, call.args)
            if ran:
                return closing_text
        if last_round:
            break
        opened_last_round = opened_last_round or (bool(extra_round_after) and any(call.name == extra_round_after for call in turn.calls))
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
