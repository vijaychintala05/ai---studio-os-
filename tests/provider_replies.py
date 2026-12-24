"""Stand-in for the AI provider in chat tests: scripted replies, no network."""
import json

from studioos import providers
from studioos.ai_usage import last_call


class Reply:
    def __init__(self, text='', usage=(900, 52), error='', calls=()):
        self.text, self.usage, self.error, self.calls = text, usage, error, calls


def use_provider(monkeypatch, *replies):
    """Each model request gets the next reply (the last one repeats). Returns the list of requests sent."""
    sent, queue = [], list(replies)

    def post(url, headers, body):
        sent.append(json.loads(json.dumps(body)))
        assert last_call()['status'] == 'reserved'
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if reply.error:
            raise RuntimeError(reply.error)
        message = {'role': 'assistant', 'content': reply.text or None}
        if reply.calls:
            message['tool_calls'] = [{'id': i, 'type': 'function', 'function': {'name': n, 'arguments': a}} for i, n, a in reply.calls]
        return {'choices': [{'message': message}],
                'usage': {'prompt_tokens': reply.usage[0], 'completion_tokens': reply.usage[1]}}

    monkeypatch.setattr(providers, '_post_json', post)
    return sent
