"""Pages left open across an upgrade still ask /api/ai/config whether the new chat is on (fictional data only)."""


def test_config_says_the_new_chat_is_on(admin):
    r = admin.get('/api/ai/config')
    assert r.status_code == 200
    assert r.json() == {'v2': True}


def test_config_needs_sign_in(client):
    assert client.get('/api/ai/config').status_code == 401
