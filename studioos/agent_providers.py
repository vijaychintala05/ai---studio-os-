"""Tool-calling adapters for each AI provider, behind one small interface.

Each adapter builds the request body, reads the reply into plain turns (text and tool calls), and formats a tool
result for the next request. The loop in ``agent_loop`` knows nothing about a provider's wire format.
Requests are plain JSON posted by the caller; no adapter sends anything itself.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class Call:
    id: str
    name: str
    args: dict


@dataclass
class Turn:
    text: str = ''
    calls: list[Call] = field(default_factory=list)
    raw: dict = field(default_factory=dict)   # the provider's own assistant message, replayed unchanged
    cut: bool = False    # the provider stopped at the length limit


class ReplyError(ValueError):
    """The provider's reply had a shape the adapter does not understand."""


def _args(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value or '{}')
        except json.JSONDecodeError:
            raise ReplyError('The AI sent tool arguments that are not valid JSON.') from None
        if isinstance(parsed, dict):
            return parsed
    raise ReplyError('The AI sent tool arguments in an unknown form.')


CACHE_MARK = {'type': 'ephemeral'}
LEFT_OUT = '{"note": "left out to make room; look it up again if needed"}'


def _merged(turns) -> list[tuple[str, str]]:
    """The conversation as strictly alternating turns that begin with the person: what every provider accepts."""
    out: list[tuple[str, str]] = []
    for role, text in turns:
        if out and out[-1][0] == role:
            out[-1] = (role, out[-1][1] + '\n\n' + text)
        elif out or role == 'user':
            out.append((role, text))
    return out


class Anthropic:
    name = 'claude'
    url = 'https://api.anthropic.com/v1/messages'

    def headers(self, key):
        return {'x-api-key': key, 'anthropic-version': '2023-06-01'}

    def request(self, model, system, messages, tools, max_tokens, allow_calls=True):
        from .providers import claude_cache_on, claude_speed
        body = {'model': model, 'max_tokens': max_tokens, 'system': system, 'messages': messages, **claude_speed(model)}
        cached = claude_cache_on(model)     # the form list is marked here; main._agent_reply marks the fixed rules
        if tools:
            body['tools'] = [{'name': t['name'], 'description': t['description'],
                              'input_schema': t['parameters']} for t in tools]
            if cached:  # up to the last tool that every message has; an opened form comes after it
                steady = [i for i, t in enumerate(tools) if not t.get('opened')]
                if steady:
                    body['tools'][steady[-1]]['cache_control'] = dict(CACHE_MARK)
            if not allow_calls:     # tools stay listed (earlier turns hold tool blocks); the model just may not call
                body['tool_choice'] = {'type': 'none'}
        return body

    def start(self, text, earlier=()):
        return [{'role': role, 'content': words} for role, words in _merged([*earlier, ('user', text)])]

    def parse(self, reply) -> Turn:
        blocks = reply.get('content')
        if not isinstance(blocks, list):
            raise ReplyError('The AI reply had no content.')
        if reply.get('stop_reason') == 'max_tokens' and any(b.get('type') == 'tool_use' for b in blocks):
            raise ReplyError('The AI reply was cut off before its form was complete.')   # never act on half a form
        text = ''.join(b.get('text', '') for b in blocks if b.get('type') == 'text')
        calls = [Call(b['id'], b['name'], _args(b.get('input', {})))
                 for b in blocks if b.get('type') == 'tool_use']
        return Turn(text=text, calls=calls, raw={'role': 'assistant', 'content': blocks},
                    cut=reply.get('stop_reason') == 'max_tokens')

    def append(self, messages, turn, results):
        out = [*messages, turn.raw]
        out.append({'role': 'user', 'content': [
            {'type': 'tool_result', 'tool_use_id': call.id, 'content': result} for call, result in results]})
        return out

    def make_room(self, messages):
        """Older lookup results replaced by a short note; the newest stays whole."""
        answered = [i for i, m in enumerate(messages)
                    if m['role'] == 'user' and isinstance(m['content'], list)]
        return [{**m, 'content': [{**b, 'content': LEFT_OUT} if b.get('type') == 'tool_result' else b
                                  for b in m['content']]} if i in answered[:-1] else m
                for i, m in enumerate(messages)]

    def rules_changed(self, messages):
        """Leave out Claude's private thinking notes from earlier rounds. Each note is tied to the exact instructions and tool
        list it was written under. Opening a form or adding a last-round note changes those, and Claude then refuses the
        whole request with HTTP 400. Its words and its tool calls stay."""
        return [{**m, 'content': [b for b in m['content'] if b.get('type') not in ('thinking', 'redacted_thinking')]}
                if m['role'] == 'assistant' and isinstance(m['content'], list) else m for m in messages]


class OpenAI:
    """OpenAI chat format."""
    name = 'openai'
    url = 'https://api.openai.com/v1/chat/completions'

    def headers(self, key):
        return {'Authorization': f'Bearer {key}'}

    def request(self, model, system, messages, tools, max_tokens, allow_calls=True):
        body = {'model': model, 'max_completion_tokens': max_tokens, 'temperature': 0,
                'messages': [{'role': 'system', 'content': system}, *messages]}
        if tools:
            body['tools'] = [{'type': 'function', 'function': {
                'name': t['name'], 'description': t['description'], 'parameters': t['parameters']}} for t in tools]
            body['tool_choice'] = 'auto' if allow_calls else 'none'
            if allow_calls:
                body['parallel_tool_calls'] = True
        return body

    def start(self, text, earlier=()):
        return [{'role': role, 'content': words} for role, words in _merged([*earlier, ('user', text)])]

    def parse(self, reply) -> Turn:
        try:
            message = reply['choices'][0]['message']
        except (KeyError, IndexError, TypeError):
            raise ReplyError('The AI reply had no message.') from None
        calls = [Call(c['id'], c['function']['name'], _args(c['function'].get('arguments', '{}')))
                 for c in (message.get('tool_calls') or [])]
        return Turn(text=message.get('content') or '', calls=calls, raw=message,
                    cut=reply['choices'][0].get('finish_reason') == 'length')

    def append(self, messages, turn, results):
        out = [*messages, turn.raw]
        out.extend({'role': 'tool', 'tool_call_id': call.id, 'content': result} for call, result in results)
        return out


class Gemini:
    name = 'gemini'
    url = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'

    def headers(self, key):
        return {'x-goog-api-key': key}

    def request(self, model, system, messages, tools, max_tokens, allow_calls=True):
        body = {'systemInstruction': {'parts': [{'text': system}]}, 'contents': messages,
                'generationConfig': {'maxOutputTokens': max_tokens, 'temperature': 0}}
        if tools:
            body['tools'] = [{'functionDeclarations': [
                {'name': t['name'], 'description': t['description'], 'parameters': t['parameters']} for t in tools]}]
            if not allow_calls:
                body['toolConfig'] = {'functionCallingConfig': {'mode': 'NONE'}}
        return body

    def start(self, text, earlier=()):
        return [{'role': 'user' if role == 'user' else 'model', 'parts': [{'text': words}]}
                for role, words in _merged([*earlier, ('user', text)])]

    def parse(self, reply) -> Turn:
        try:
            parts = reply['candidates'][0]['content']['parts']
        except (KeyError, IndexError, TypeError):
            raise ReplyError('The AI reply had no content.') from None
        text = ''.join(p.get('text', '') for p in parts if 'text' in p)
        # Gemini has no call ids: the name identifies the reply to match the result.
        calls = [Call(f'gemini-{i}', p['functionCall']['name'], _args(p['functionCall'].get('args', {})))
                 for i, p in enumerate(parts) if 'functionCall' in p]
        return Turn(text=text, calls=calls, raw={'role': 'model', 'parts': parts},
                    cut=reply['candidates'][0].get('finishReason') == 'MAX_TOKENS')

    def append(self, messages, turn, results):
        out = [*messages, turn.raw]
        out.append({'role': 'user', 'parts': [
            {'functionResponse': {'name': call.name, 'response': {'result': result}}} for call, result in results]})
        return out


ADAPTERS = {'claude': Anthropic(), 'openai': OpenAI(), 'gemini': Gemini()}
