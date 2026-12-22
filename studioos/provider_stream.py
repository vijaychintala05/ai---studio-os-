"""Read provider SSE without exposing partial action JSON to chat."""
import json
import re

import anyio
import httpx
from pydantic_core import from_json

from .chat_converse import MAX_REPLY, clean_reply


class ChatStopped(Exception):
    """The person stopped the turn or left the connection."""


class ToolCallError(ValueError):
    """The model asked for a lookup in a way StudioOS will not run (unknown name, several at once, bad details)."""


class ProviderStreamError(RuntimeError):
    """The provider sent an error inside the stream. Only a short error code is kept, never its message or the text it
    was writing (that text can contain masked details); the code lets StudioOS choose a safe fallback."""

    def __init__(self, code=''):
        self.code = code
        super().__init__('The AI provider stopped before finishing its reply' + (f' (code: {code})' if code else ''))


def _error_code(event):
    error = event.get('error')
    for value in ((error.get('code'), error.get('type')) if isinstance(error, dict) else ()) + (event.get('type'),):
        if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,40}', value) and value != 'error':
            return value
    return ''


def stream_request(provider, url, body):
    body = dict(body)
    if provider == 'gemini':
        url = url.removesuffix(':generateContent') + ':streamGenerateContent?alt=sse'
    else:
        body['stream'] = True
    if provider == 'openai':
        body['stream_options'] = {'include_usage': True}
    # Groq supplies final usage in x_groq.usage without a stream option.
    return url, body


def _chunk(provider, event, usage):
    if provider in ('groq', 'openai'):
        usage.update(event.get('usage') or (event.get('x_groq') or {}).get('usage') or {})
        choice = next(iter(event.get('choices', [])), {})
        return (choice.get('delta', {}).get('content') or '', False)
    if provider == 'claude':
        usage.update(event.get('message', {}).get('usage') or event.get('usage') or {})
        delta = event.get('delta', {})
        return (delta.get('text', '') if delta.get('type') == 'text_delta' else '',
                event.get('type') == 'message_stop')
    usage.update(event.get('usageMetadata') or {})
    candidate = next(iter(event.get('candidates', [])), {})
    return (''.join(part.get('text', '') for part in candidate.get('content', {}).get('parts', [])
                    if not part.get('thought')), bool(candidate.get('finishReason')))


def _usage(provider, usage):
    keys = {
        'groq': ('prompt_tokens', 'completion_tokens'),
        'openai': ('prompt_tokens', 'completion_tokens'),
        'claude': ('input_tokens', 'output_tokens'),
        'gemini': ('promptTokenCount', 'candidatesTokenCount'),
    }[provider]
    if not all(key in usage for key in keys):
        return None
    inputs, outputs = (usage[key] for key in keys)
    if provider in ('groq', 'openai'):
        cache = (usage.get('prompt_tokens_details') or {}).get('cached_tokens', 0)
        if type(cache) is not int or cache < 0:
            return None
        return (inputs, outputs, cache, 0) if cache else (inputs, outputs)
    if provider == 'claude':
        read = usage.get('cache_read_input_tokens', 0)
        written = usage.get('cache_creation_input_tokens', 0)
        if any(type(amount) is not int or amount < 0 for amount in (inputs, read, written)):
            return None
        return (inputs + read + written, outputs, read, written) if read or written else (inputs, outputs)
    if provider == 'gemini' and type(outputs) is int:
        # Gemini counts generated reasoning separately from the visible answer.
        thoughts = usage.get('thoughtsTokenCount', 0)
        if type(thoughts) is not int or thoughts < 0:
            return None
        outputs += thoughts
    return inputs, outputs


async def _events(response):
    data = []
    async for line in response.aiter_lines():
        if not line:
            if data:
                yield '\n'.join(data)
                data.clear()
        elif line.startswith('data:'):
            data.append(line[5:].lstrip(' '))
    if data:
        yield '\n'.join(data)


def _append_lookup_delta(event, calls):
    choice = next(iter(event.get('choices', [])), {})
    for call in choice.get('delta', {}).get('tool_calls') or []:
        if call.get('index', 0) != 0:
            raise ToolCallError('The AI must request one lookup at a time.')
        current = calls.setdefault(0, {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
        current['id'] += call.get('id') or ''
        current['type'] = call.get('type') or current['type']
        for field in ('name', 'arguments'):
            current['function'][field] += (call.get('function') or {}).get(field) or ''
        if sum(map(len, (current['id'], *current['function'].values()))) > 3000:
            raise ToolCallError('The AI sent too many lookup details.')


class _Busy(Exception):
    def __init__(self, wait):
        self.wait = wait


async def read_stream(provider, url, headers, body, preview):
    """One streamed answer. A short wait named by a busy provider is waited out before anything has been shown."""
    from .providers import RATE_TRIES

    waited = 0.0
    for attempt in range(RATE_TRIES):
        try:
            return await _read_stream(provider, url, headers, body, preview, None if attempt == RATE_TRIES - 1 else waited)
        except _Busy as busy:
            wait = busy.wait
        await anyio.sleep(wait)
        waited += wait
    raise RuntimeError('AI provider returned HTTP 429')


async def _read_stream(provider, url, headers, body, preview, waited):
    raw, usage = '', {}
    calls = {}
    completed = False
    with anyio.fail_after(60):
        async with httpx.AsyncClient(timeout=25) as client:
            async with client.stream('POST', url, headers=headers, json=body) as response:
                if response.status_code == 429 and waited is not None:
                    from .providers import rate_wait
                    wait = rate_wait(response.headers, (await response.aread())[:4000].decode(errors='replace'), waited)
                    if wait is not None:
                        raise _Busy(wait)
                if not response.is_success:
                    raise RuntimeError(f'AI provider returned HTTP {response.status_code}')
                async for payload in _events(response):
                    if payload == '[DONE]':
                        completed = provider in ('groq', 'openai')
                        break
                    try:
                        event = json.loads(payload)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    if event.get('error') or event.get('type') == 'error':
                        raise ProviderStreamError(_error_code(event))
                    text, terminal = _chunk(provider, event, usage)
                    completed = completed or terminal
                    if body.get('tools'):
                        _append_lookup_delta(event, calls)
                        if calls:
                            await preview('')
                    if text:
                        raw += text
                        if len(raw) > 100_000:
                            raise ValueError('AI reply exceeded the size limit')
                        if not calls:
                            await preview(raw)
    if not completed:
        raise RuntimeError('The AI provider closed the stream before finishing its reply')
    message = {'content': raw, 'tool_calls': list(calls.values())} if body.get('tools') else raw
    return message, _usage(provider, usage)


def answer_preview(raw, masker):
    """Return only complete, masked-and-restored answer text, never action fields."""
    try:
        data = from_json(raw.strip().removeprefix('```json').removeprefix('```').lstrip(),
                         allow_partial='trailing-strings')
    except ValueError:
        return ''
    if not isinstance(data, dict) or data.get('intent') != 'answer':
        return ''
    reply = data.get('reply')
    if not isinstance(reply, str) or len(reply) > MAX_REPLY or clean_reply(reply) != reply:
        return ''
    # A privacy placeholder and the word around it can span several deltas.
    # Release through the last whitespace, after a complete placeholder.
    last_space = max(reply.rfind(' '), reply.rfind('\n'), reply.rfind('\t'))
    if reply.rfind('[') > reply.rfind(']'):
        last_space = min(last_space, reply.rfind('['))
    prefix = reply[:max(0, last_space)]
    restored = masker.unmask(prefix)
    if masker.leftovers(restored):
        return ''
    return str(restored)
