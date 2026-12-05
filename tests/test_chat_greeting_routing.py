"""Greetings and vague questions use chat rather than report construction."""
from tests.conftest import write


def test_greetings_and_vague_questions_go_to_chat_when_ai_is_off(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
    monkeypatch.setenv('STUDIOOS_CHAT_CONVERSATION', 'false')
    for text in ('hi', 'hello', "what's happening?"):
        classified = write(admin, 'post', '/api/views/classify', {'message': text})
        assert classified.status_code == 200 and classified.json()['kind'] == 'entry'
        response = write(admin, 'post', '/api/chat', {'message': text})
        assert response.status_code == 200
        assert 'could not turn that into a report' not in response.json()['reply'].lower()
        assert response.json()['reply'].strip()


def test_conversation_off_is_explained_when_model_returns_answer(admin, monkeypatch):
    from studioos import main
    monkeypatch.setenv('STUDIOOS_CHAT_CONVERSATION', 'false')
    monkeypatch.setattr(main, 'extract', lambda *args, **kwargs: {'intent': 'answer', 'reply': 'unavailable'})
    response = write(admin, 'post', '/api/chat', {'message': 'Could you help me with this unusual request?'})
    assert 'off' in response.json()['reply'].lower()
