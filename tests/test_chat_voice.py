"""The voice route submits only bounded audio, meters it, and keeps no recording."""
import io
import wave

from sqlalchemy import func, select

from studioos import chat_voice
from studioos.ai_usage import last_call
from studioos.db import ChatMessage, IntakeItem, SessionLocal
from tests.test_chat_conversation_mode import ai  # noqa: F401 (fixture)


def clip(seconds=1, rate=16_000):
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        audio.writeframes(b'\x00\x00' * round(rate * seconds))
    return out.getvalue()


def send_voice(admin, data, language='hi'):
    return admin.post('/api/chat/voice', params={'language': language}, content=data,
                      headers={'Content-Type': 'audio/wav', 'X-CSRF-Token': admin.cookies.get('studioos_csrf')})


def test_voice_transcription_is_opt_in_and_charges_the_minimum_duration(admin, ai, monkeypatch):
    async def provider(_key, data, hint):
        assert hint == 'hi'
        assert last_call()['status'] == 'reserved' and last_call()['reserved_micro'] == 1000
        assert chat_voice.canonical_audio(data)[1] == 1
        return {'text': 'Fictional Hindi transcript', 'duration': 1}

    monkeypatch.setattr(chat_voice, 'transcribe', provider)
    assert send_voice(admin, clip()).status_code == 503
    monkeypatch.setenv('STUDIOOS_CHAT_VOICE', 'true')
    monkeypatch.setenv('STUDIOOS_WHISPER_USD_PER_HOUR', '0.36')
    response = send_voice(admin, clip())
    assert response.json() == {'text': 'Fictional Hindi transcript'}
    assert response.headers['cache-control'] == 'no-store'
    settled = last_call()
    assert settled['status'] == 'settled' and settled['charged_micro'] == settled['reserved_micro'] == 1000
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(IntakeItem)) == 0
        assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_voice_rejects_invalid_recordings_and_stays_inside_daily_cap(admin, ai, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_VOICE', 'true')
    monkeypatch.setenv('STUDIOOS_WHISPER_USD_PER_HOUR', '0.36')
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '0.0009')

    async def fail(*_):
        raise AssertionError('The provider must not be called')

    monkeypatch.setattr(chat_voice, 'transcribe', fail)
    assert send_voice(admin, clip(rate=8000)).status_code == 422
    assert send_voice(admin, clip(), language='invalid').status_code == 422
    assert send_voice(admin, b'\x00' * (chat_voice.MAX_BYTES + 1)).status_code == 413
    assert send_voice(admin, clip()).status_code == 429
    assert last_call() is None
