"""On-demand transcription. StudioOS keeps the recording in memory only."""
import io
import os
import struct
import wave

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
import httpx

from . import ai_usage
from .data_safety import environment
from .providers import resolve_credentials
from .security import current_user

router = APIRouter()
MODEL = 'whisper-large-v3'
URL = 'https://api.groq.com/openai/v1/audio/transcriptions'
SAMPLE_RATE = 16_000
MAX_SECONDS = 30
MAX_BYTES = SAMPLE_RATE * MAX_SECONDS * 2 + 4096
LANGUAGES = frozenset({'', 'en', 'hi', 'te'})


def enabled():
    return (environment() in ('production', 'test')
            and os.getenv('STUDIOOS_ALLOW_LIVE_AI', '').strip().lower() == 'true'
            and _voice_switch())


def _voice_switch():
    from .settings_catalog import saved_value
    saved = saved_value('chat_voice')
    return saved if saved is not None else os.getenv('STUDIOOS_CHAT_VOICE', '').strip().lower() == 'true'


def canonical_audio(data):
    """Accept bounded mono PCM and discard file metadata before sending it."""
    try:
        with wave.open(io.BytesIO(data), 'rb') as recording:
            if (recording.getframerate(), recording.getsampwidth(), recording.getnchannels()) != (SAMPLE_RATE, 2, 1):
                raise ValueError
            count = recording.getnframes()
            if not SAMPLE_RATE // 4 <= count <= SAMPLE_RATE * MAX_SECONDS:
                raise ValueError
            pcm = recording.readframes(count)
            if len(pcm) != count * 2:
                raise ValueError
    except (wave.Error, EOFError, ValueError, struct.error):
        raise HTTPException(422, 'Record between a quarter second and 30 seconds of audio.') from None
    clean = io.BytesIO()
    with wave.open(clean, 'wb') as out:
        out.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
        out.writeframes(pcm)
    return clean.getvalue(), count / SAMPLE_RATE


async def transcribe(key, audio, language):
    fields = {'model': MODEL, 'response_format': 'verbose_json', 'temperature': '0'}
    if language:
        fields['language'] = language
    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.post(URL, headers={'Authorization': f'Bearer {key}'}, data=fields,
                                     files={'file': ('speech.wav', audio, 'audio/wav')})
        response.raise_for_status()
        return response.json()


@router.post('/api/chat/voice')
async def chat_voice(request: Request, language: str = '', _user=Depends(current_user)):
    if not enabled():
        raise HTTPException(503, 'Server voice input is off. Use browser voice input or type your message.')
    language = request.headers.get('X-StudioOS-Language', language)
    if language not in LANGUAGES:
        raise HTTPException(422, 'Choose a supported language hint.')
    ctype = (request.headers.get('content-type') or '').split(';', 1)[0].strip().lower()
    if ctype != 'audio/wav':
        raise HTTPException(415, 'Send a WAV voice recording.')
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, 'The recording is too large. Record up to 30 seconds.')
        data.extend(chunk)
    audio, duration = canonical_audio(data)
    key, _, _ = resolve_credentials('groq')
    if not key:
        raise HTTPException(503, 'Server voice input is unavailable. Try browser voice input.')
    try:
        with ai_usage.billing_context(user_id=_user.id, purpose='voice'):
            call_id = ai_usage.reserve_audio('groq', MODEL, duration)
    except RuntimeError as error:
        raise HTTPException(429, 'The StudioOS AI limit or voice price needs attention. Try browser voice input.') from error
    try:
        result = await transcribe(key, audio, language)
        seconds = result.get('duration')
        if type(seconds) not in (int, float) or not 0 <= seconds <= duration + 0.5:
            raise ValueError('Missing or invalid provider duration')
        text = result.get('text')
        if not isinstance(text, str):
            raise ValueError('Missing transcription')
        # The provider can round a clip's reported duration, but it cannot
        # authorize a bill beyond the duration StudioOS sent.
        ai_usage.settle_audio(call_id, min(max(seconds, 0.0), duration))
        return JSONResponse({'text': text.strip()[:5000]})
    except BaseException as error:
        ai_usage.fail_closed(call_id, 'Voice transcription ended without a confirmed charge')
        if not isinstance(error, Exception):
            raise
        raise HTTPException(502, 'Could not transcribe the recording. Try browser voice input or type your message.') from None
