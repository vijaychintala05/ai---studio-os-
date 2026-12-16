"""The page asks /api/ai/config whether the new chat is on. It always answers for a signed-in person and never errors (fictional data only)."""


def test_config_says_off_by_default(admin, monkeypatch):
    monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    r = admin.get('/api/ai/config')
    assert r.status_code == 200
    assert r.json() == {'v2': False}


def test_config_says_on_when_switched_on(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    r = admin.get('/api/ai/config')
    assert r.status_code == 200
    assert r.json() == {'v2': True}


def test_config_needs_sign_in(client, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    assert client.get('/api/ai/config').status_code == 401


def test_turn_api_still_hidden_when_off(admin, monkeypatch):
    monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    assert admin.get('/api/ai/turns/nothing').status_code == 404
