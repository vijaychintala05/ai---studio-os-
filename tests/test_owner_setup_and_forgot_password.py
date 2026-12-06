"""First-time owner setup on screen, and "Forgot password" using two-factor. Fictional data only."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos import totp
from studioos.db import Audit, Base, SessionLocal, User, engine, init_db
from studioos.main import app

from tests.conftest import write

CODE = 'fictional-setup-code-48213'
OWNER = {'setup_code': CODE, 'username': 'meera', 'display_name': 'Meera Rao',
         'password': 'quiet-granite-window-71'}
NEW_PASSWORD = 'amber-terrace-lantern-93'


@pytest.fixture
def fresh(monkeypatch):
    """A StudioOS with no accounts, waiting for its owner."""
    monkeypatch.delenv('STUDIOOS_ADMIN_PASSWORD', raising=False)
    monkeypatch.setenv('STUDIOOS_SETUP_CODE', CODE)
    Base.metadata.drop_all(engine)
    init_db()
    with TestClient(app) as c:
        yield c


def users():
    with SessionLocal() as db:
        return [(u.username, u.role) for u in db.scalars(select(User)).all()]


def sign_in(client, username, password, otp=''):
    return client.post('/api/auth/login', json={'username': username, 'password': password, 'otp': otp})


# ---- first-time setup -------------------------------------------------------

def test_fresh_install_says_setup_is_needed(fresh):
    assert fresh.get('/api/auth/setup').json() == {'needed': True}


def test_owner_chooses_own_username_and_password(fresh):
    r = fresh.post('/api/auth/setup', json=OWNER)
    assert r.status_code == 200, r.text
    assert r.json()['user']['username'] == 'meera'
    assert users() == [('meera', 'admin')]
    assert fresh.get('/api/auth/me').status_code == 200          # signed in straight away
    assert sign_in(TestClient(app), 'meera', OWNER['password']).status_code == 200
    assert fresh.get('/api/auth/setup').json() == {'needed': False}


def test_wrong_setup_code_creates_nothing_and_is_throttled(fresh, monkeypatch):
    monkeypatch.setenv('STUDIOOS_LOGIN_MAX_PER_IP', '3')
    for _ in range(3):
        assert fresh.post('/api/auth/setup', json={**OWNER, 'setup_code': 'wrong-code-000000'}).status_code == 403
    assert fresh.post('/api/auth/setup', json=OWNER).status_code == 429
    assert users() == []


def test_setup_works_only_once(fresh):
    assert fresh.post('/api/auth/setup', json=OWNER).status_code == 200
    again = TestClient(app).post('/api/auth/setup', json={**OWNER, 'username': 'intruder'})
    assert again.status_code == 409
    assert users() == [('meera', 'admin')]


@pytest.mark.parametrize('change', [{'password': 'short'}, {'password': 'meera-meera-meera'},
                                    {'username': 'a b'}, {'username': 'ab'}])
def test_setup_refuses_weak_or_bad_details(fresh, change):
    assert fresh.post('/api/auth/setup', json={**OWNER, **change}).status_code in (400, 422)
    assert users() == []


def test_live_setup_needs_a_16_character_owner_password(fresh, monkeypatch):
    monkeypatch.setattr('studioos.auth_routes.environment', lambda: 'production')
    r = fresh.post('/api/auth/setup', json={**OWNER, 'password': 'thirteen-char'})
    assert r.status_code == 400 and '16' in r.json()['detail']
    assert users() == []


def test_setup_is_closed_without_a_setup_code(client, monkeypatch):
    monkeypatch.delenv('STUDIOOS_SETUP_CODE', raising=False)
    assert client.get('/api/auth/setup').json() == {'needed': False}
    assert client.post('/api/auth/setup', json=OWNER).status_code == 409


@pytest.mark.parametrize('code', ['', 'too-short'])
def test_start_still_refuses_with_no_password_and_no_usable_code(monkeypatch, code):
    monkeypatch.delenv('STUDIOOS_ADMIN_PASSWORD', raising=False)
    monkeypatch.setenv('STUDIOOS_SETUP_CODE', code)
    Base.metadata.drop_all(engine)
    init_db()
    with pytest.raises(RuntimeError, match='STUDIOOS_SETUP_CODE'):
        with TestClient(app):
            pass


# ---- forgot password --------------------------------------------------------

def turn_on_two_factor(client):
    """Returns (secret, recovery codes) for the signed-in person."""
    password = os.environ['STUDIOOS_ADMIN_PASSWORD']
    setup = write(client, 'post', '/api/auth/2fa/setup', {'password': password})
    assert setup.status_code == 200, setup.text
    secret = setup.json()['secret']
    # The previous step is used so the current one stays free. If the 30-second step rolls over between reading the
    # clock and the request, that code is two steps old and is refused, so read the clock again and retry once.
    for _attempt in range(2):
        done = write(client, 'post', '/api/auth/2fa/enable', {'code': totp.code_at(secret, totp.current_step() - 1)})
        if done.status_code == 200:
            break
    assert done.status_code == 200, done.text
    return secret, done.json()['recovery_codes']


def reset(secret, recovery, **change):
    body = {'username': 'admin', 'code': totp.code_at(secret, totp.current_step()),
            'recovery_code': recovery, 'new_password': NEW_PASSWORD, **change}
    return TestClient(app).post('/api/auth/forgot-password', json=body)


def test_forgot_password_with_phone_code_and_recovery_code(admin):
    secret, codes = turn_on_two_factor(admin)
    r = reset(secret, codes[0])
    assert r.status_code == 200, r.text
    assert admin.get('/api/auth/me').status_code == 401          # everyone signed out
    assert sign_in(TestClient(app), 'admin', os.environ['STUDIOOS_ADMIN_PASSWORD']).status_code == 401
    assert sign_in(TestClient(app), 'admin', NEW_PASSWORD, codes[1]).status_code == 200
    with SessionLocal() as db:
        assert len(db.scalar(select(User).where(User.username == 'admin')).recovery_code_hashes) == 8
        assert db.scalar(select(Audit).where(Audit.action == 'forgot_password_reset'))


def test_a_recovery_code_works_only_once(admin):
    secret, codes = turn_on_two_factor(admin)
    assert reset(secret, codes[0]).status_code == 200
    again = reset(secret, codes[0], new_password='second-new-password-55',
                  code=totp.code_at(secret, totp.current_step() + 1))
    assert again.status_code == 403


@pytest.mark.parametrize('change', [{'code': '000000'}, {'recovery_code': 'aaaa-bbbb-cccc'},
                                    {'username': 'nobody'}])
def test_forgot_password_refusals_look_the_same_and_change_nothing(admin, change):
    secret, codes = turn_on_two_factor(admin)
    r = reset(secret, codes[0], **change)
    assert r.status_code == 403
    assert r.json()['detail'].startswith('Those details do not match')
    assert sign_in(TestClient(app), 'admin', os.environ['STUDIOOS_ADMIN_PASSWORD'], codes[1]).status_code == 200
    assert reset(secret, codes[0]).status_code == 200            # the unused code was not spent


def test_forgot_password_is_refused_without_two_factor(admin):
    r = TestClient(app).post('/api/auth/forgot-password', json={
        'username': 'admin', 'code': '123456', 'recovery_code': 'aaaa-bbbb-cccc', 'new_password': NEW_PASSWORD})
    assert r.status_code == 403
    assert sign_in(TestClient(app), 'admin', os.environ['STUDIOOS_ADMIN_PASSWORD']).status_code == 200


def test_forgot_password_weak_password_does_not_spend_codes(admin):
    secret, codes = turn_on_two_factor(admin)
    assert reset(secret, codes[0], new_password='admin-admin-admin').status_code == 400
    assert reset(secret, codes[0]).status_code == 200


def test_forgot_password_is_throttled(admin, monkeypatch):
    secret, codes = turn_on_two_factor(admin)
    monkeypatch.setenv('STUDIOOS_LOGIN_MAX_PER_USER', '3')
    for _ in range(3):
        assert reset(secret, 'aaaa-bbbb-cccc').status_code == 403
    assert reset(secret, codes[0]).status_code == 429
