"""Reading an AI provider's answer while it is being written.

Each ``_read_*`` function takes the provider's stream of events and returns the SAME reply dictionary the ordinary
request returns (text, tool calls, token usage), so everything after it (the agent loop, the spending records) is
unchanged. ``on_text`` is given each new piece of the answer's words as it arrives.
"""
from __future__ import annotations

import json
import re


class StreamCut(RuntimeError):
    """The stream ended before the provider said the answer was complete."""


def request_for(provider: str, url: str, body: dict) -> tuple[str, dict]:
    """The address and body that ask for the same answer as a stream."""
    if provider == 'gemini':
        return url.replace(':generateContent', ':streamGenerateContent') + '?alt=sse', body
    if provider == 'claude':
        return url, {**body, 'stream': True}
    return url, {**body, 'stream': True, 'stream_options': {'include_usage': True}}


def events(lines):
    """The JSON of each ``data:`` line. ``lines`` yields bytes, as an open connection does."""
    for line in lines:
        text = line.decode('utf-8', 'replace').strip()
        if not text.startswith('data:'):
            continue
        text = text[5:].strip()
        if text == '[DONE]':
            return
        if text:
            data = json.loads(text)
            if isinstance(data, dict):
                yield data


def _refuse(error) -> None:
    """A provider can fail after it began answering. Same wording as a refused request: its short code, never its message."""
    fields = error if isinstance(error, dict) else {}
    code = fields.get('code') if isinstance(fields.get('code'), str) else fields.get('type')
    status = fields.get('status_code') or fields.get('code')
    status = status if isinstance(status, int) else 400
    known = f' ({code})' if isinstance(code, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,40}', code) else ''
    if code in ('overloaded_error', 'rate_limit_error', 'rate_limit_exceeded'):
        status = 429
    raise RuntimeError(f'AI provider returned HTTP {status}{known}')


def _read_claude(stream, on_text) -> dict:
    blocks, arguments, usage, finished, stopped = {}, {}, {}, False, None
    for event in stream:
        kind = event.get('type')
        if kind == 'error':
            _refuse(event.get('error'))
        elif kind == 'message_start':
            usage.update((event.get('message') or {}).get('usage') or {})
        elif kind == 'content_block_start':
            blocks[event['index']] = dict(event.get('content_block') or {})
        elif kind == 'content_block_delta':
            block, delta = blocks[event['index']], event.get('delta') or {}
            if delta.get('type') == 'text_delta':
                block['text'] = block.get('text', '') + delta.get('text', '')
                on_text(delta.get('text', ''))
            elif delta.get('type') == 'input_json_delta':
                arguments[event['index']] = arguments.get(event['index'], '') + delta.get('partial_json', '')
            elif delta.get('type') == 'thinking_delta':
                block['thinking'] = block.get('thinking', '') + delta.get('thinking', '')
            elif delta.get('type') == 'signature_delta':
                block['signature'] = block.get('signature', '') + delta.get('signature', '')
        elif kind == 'message_delta':
            stopped = (event.get('delta') or {}).get('stop_reason') or stopped
            usage.update({k: v for k, v in (event.get('usage') or {}).items() if v is not None})
        elif kind == 'message_stop':
            finished = True
    if not finished:
        raise StreamCut('The AI answer was cut off')
    for index, text in arguments.items():
        try:
            blocks[index]['input'] = json.loads(text or '{}')
        except json.JSONDecodeError:        # cut short by the length limit: agent_providers explains it to the loop
            blocks[index]['input'] = text
    return {'content': [blocks[i] for i in sorted(blocks) if blocks[i].get('type') != 'text' or blocks[i].get('text')],
            'usage': usage, **({'stop_reason': stopped} if stopped else {})}


def _read_openai(stream, on_text) -> dict:
    text, calls, usage, finished = [], {}, {}, False
    for event in stream:
        if event.get('error'):
            _refuse(event['error'])
        usage = event.get('usage') or usage
        for choice in event.get('choices') or []:
            delta = choice.get('delta') or {}
            if delta.get('content'):
                text.append(delta['content'])
                on_text(delta['content'])
            for part in delta.get('tool_calls') or []:
                call = calls.setdefault(part.get('index', 0), {'id': '', 'type': 'function',
                                                               'function': {'name': '', 'arguments': ''}})
                call['id'] = part.get('id') or call['id']
                function = part.get('function') or {}
                call['function']['name'] += function.get('name') or ''
                call['function']['arguments'] += function.get('arguments') or ''
            finished = finished or bool(choice.get('finish_reason'))
    if not finished:
        raise StreamCut('The AI answer was cut off')
    message = {'role': 'assistant', 'content': ''.join(text) or None}
    if calls:
        message['tool_calls'] = [calls[i] for i in sorted(calls)]
    return {'choices': [{'message': message}], 'usage': usage}


def _read_gemini(stream, on_text) -> dict:
    parts, usage, finished = [], {}, False
    for event in stream:
        if event.get('error'):
            _refuse(event['error'])
        usage = event.get('usageMetadata') or usage
        for candidate in (event.get('candidates') or [])[:1]:
            for part in (candidate.get('content') or {}).get('parts') or []:
                plain = set(part) == {'text'}
                if plain:
                    on_text(part['text'])
                if plain and parts and set(parts[-1]) == {'text'}:
                    parts[-1] = {'text': parts[-1]['text'] + part['text']}
                else:
                    parts.append(part)          # kept whole: a thought signature must be sent back unchanged
            finished = finished or bool(candidate.get('finishReason'))
    if not finished:
        raise StreamCut('The AI answer was cut off')
    return {'candidates': [{'content': {'role': 'model', 'parts': parts}}], 'usageMetadata': usage}


READERS = {'claude': _read_claude, 'openai': _read_openai, 'gemini': _read_gemini}


def read(provider: str, lines, on_text) -> dict:
    return READERS[provider](events(lines), on_text)
