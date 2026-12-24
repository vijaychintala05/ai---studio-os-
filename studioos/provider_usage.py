"""Token counts from an AI provider's reply, and the error for a lookup the model asked for wrongly."""


class ToolCallError(ValueError):
    """The model asked for a lookup in a way StudioOS will not run (unknown name, several at once, bad details)."""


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


