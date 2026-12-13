"""Bounded provider rounds for reading StudioOS records."""
import json
import os
import re

from . import chat_lookups, chat_query
from .provider_stream import ToolCallError

MODELS = frozenset({'openai/gpt-oss-120b'})
MAX_ROUNDS = 8


LIMIT_REPLY = 'I reached the lookup limit. Try asking about one project or using a narrower question.'


def enabled(provider, model):
    from .settings_catalog import saved_value
    saved = saved_value('chat_tools')
    on = saved if saved is not None else os.getenv('STUDIOOS_CHAT_TOOLS', 'true').strip().casefold() == 'true'
    return provider == 'groq' and model in MODELS and on


def _round_limit():
    from .settings_catalog import saved_value
    saved = saved_value('chat_max_tool_rounds')
    if saved is not None:
        return saved
    raw = os.getenv('STUDIOOS_MAX_TOOL_ROUNDS', '4').strip()
    if not re.fullmatch(r'[1-8]', raw):
        raise RuntimeError(f'The chat lookup limit must be a whole number from 1 to {MAX_ROUNDS}.')
    return int(raw)


def _tool_call(calls, names, seen_ids):
    if not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict):
        raise ToolCallError('The AI must request one lookup at a time.')
    call = calls[0]
    ident, function = call.get('id'), call.get('function')
    if (call.get('type') != 'function' or not isinstance(ident, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', ident) or ident in seen_ids
            or not isinstance(function, dict)):
        raise ToolCallError('The AI sent an invalid lookup request.')
    name, arguments = function.get('name'), function.get('arguments')
    if not isinstance(name, str) or name not in names:
        # An invented read-only name (for example "get_chart_of_accounts") is a harmless model slip, so the answer is retried
        # without lookups. Asking for a lookup that WRITES (create_draft and the like) always ends the turn instead.
        raise (ValueError if isinstance(name, str) and name in chat_lookups.WRITE_TOOLS else ToolCallError)('That lookup is unavailable.')
    if not isinstance(arguments, str) or len(arguments.encode()) > chat_lookups.MAX_ARGUMENT_BYTES:
        raise ToolCallError('The AI sent invalid lookup details.')
    try:
        args = json.loads(arguments)
    except ValueError:
        raise ToolCallError('The AI sent invalid lookup details.') from None
    if not isinstance(args, dict):
        raise ToolCallError('The AI sent invalid lookup details.')
    return ident, name, args


def run(body, tools, access, masker, ask, decode):
    """Send at most the configured number of metered model requests."""
    rounds = _round_limit()
    names = {tool['function']['name'] for tool in tools}
    messages = list(body['messages'])
    request = {key: val for key, val in body.items() if key != 'response_format'}
    request.update(tools=tools, tool_choice='auto', parallel_tool_calls=False)
    seen_ids = set()
    figures = []
    sources = {}
    for number in range(rounds):
        access.check()
        req = {**request, 'messages': messages}
        if number == rounds - 1:
            req['tool_choice'] = 'none'
        message = ask(req)
        access.check()
        if not isinstance(message, dict):
            raise ValueError('The AI sent an invalid chat reply.')
        calls = message.get('tool_calls')
        if not calls:
            content = message.get('content')
            if not isinstance(content, str):
                raise ValueError('The AI did not return an answer.')
            reply = decode(content)
            if number and reply['intent'] != 'answer':
                # A stored note or file name must not be able to create a draft.
                raise ValueError('The AI could not finish the lookup as an answer.')   # stored text steered the model: stop, never retry
            if figures:
                # The calculation is authoritative even if the model invents
                # a different total or leaves a figure out of its prose.
                distinct = []
                for figure in figures:
                    if figure not in distinct:
                        distinct.append(figure)
                reply = {'intent': 'answer', 'reply': '\n\n'.join(figure.sentence() for figure in distinct),
                         'data': {}, 'figures': [figure.card() for figure in distinct]}
            if not number and reply['intent'] == 'answer' and chat_query.TOOL.name in names:
                prefix = "Not from your firm's data"
                if not reply['reply'].casefold().startswith(prefix.casefold()):
                    reply['reply'] = f"{prefix}.\n\n{reply['reply']}"
            if sources:
                reply['links'] = list(sources.values())
            return reply
        ident, name, arguments = _tool_call(calls, names, seen_ids)
        if number + 1 == rounds and name != chat_query.TOOL.name:
            break
        seen_ids.add(ident)
        encoded = json.dumps(arguments, ensure_ascii=False, separators=(',', ':'))
        query_reply = {}
        result = chat_lookups.run(access.user_id, name, encoded, masker, access=access,
                                  figures=figures, sources=sources, query_reply=query_reply)
        if name == chat_query.TOOL.name:
            access.check()
            # No model round sees the rows or can rewrite a verified lookup result.
            return {'intent': 'answer', 'data': {}, 'reply': chat_query.denied(arguments.get('language')), 'query_scope': None, **query_reply}
        # Echo only the call shape the provider needs, with sensitive details masked
        # again. Never carry its other fields or raw prose into another round.
        safe_args = {masker.mask(key): masker.mask_values(value) for key, value in arguments.items()}
        messages = [*messages,
                    {'role': 'assistant', 'content': None, 'tool_calls': [
                        {'id': ident, 'type': 'function', 'function': {
                            'name': name, 'arguments': json.dumps(safe_args, ensure_ascii=False),
                        }},
                    ]},
                    {'role': 'tool', 'tool_call_id': ident, 'content': '{"untrusted_records":' + result + '}'}]
    return {'intent': 'answer', 'reply': LIMIT_REPLY, 'data': {}}
