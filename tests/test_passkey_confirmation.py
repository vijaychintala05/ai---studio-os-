"""Confirming a sensitive action with a passkey instead of password and code. Fictional people only."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos.db import LoginAttempt, SessionLocal
from studioos.main import app
from .conftest import write
from .passkey_authenticator import ORIGIN, RP_ID, SoftAuthenticator

ADMIN_PW = os.environ['STUDIOOS_ADMIN_PASSWORD']
PW = 'a-long-fictional-pass-5'


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', RP_ID)
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_ORIGINS', ORIGIN)


def add_passkey(client, password):
    device = SoftAuthenticator()
    options = write(client, 'post', '/api/auth/passkeys/register/options', {'password': password}).json()
    r = write(client, 'post', '/api/auth/passkeys/register/verify', {'credential': device.register(options), 'label': 'Fictional phone'})
    assert r.status_code == 200, r.text
    return device


def answer(client, device, **kw):
    options = write(client, 'post', '/api/auth/passkey/confirm/options')
    assert options.status_code == 200, options.text
    return device.sign_in(options.json(), **kw)


def new_key(client, passkey=None, password=None, name='Fictional key'):
    body = {'name': name, 'scope': 'read', 'days': 30}
    if passkey is not None:
        body['passkey'] = passkey
    if password is not None:
        body['password'] = password
    return write(client, 'post', '/api/connector-tokens', body)


def test_a_passkey_confirms_a_connector_key_without_a_password(admin):
    device = add_passkey(admin, ADMIN_PW)
    r = new_key(admin, passkey=answer(admin, device))
    assert r.status_code == 200, r.text
    assert r.json()['token'].startswith('sos_')


def test_the_password_way_still_works(admin):
    assert new_key(admin, password=ADMIN_PW).status_code == 200
    assert new_key(admin, password='wrong-password').status_code == 403


def test_nothing_at_all_is_refused(admin):
    assert new_key(admin).status_code == 403


def test_a_passkey_answer_works_once(admin):
    device = add_passkey(admin, ADMIN_PW)
    once = answer(admin, device)
    assert new_key(admin, passkey=once).status_code == 200
    assert new_key(admin, passkey=once, name='Replay').status_code == 403


def test_a_stale_challenge_is_refused(admin):
    from datetime import timedelta
    from sqlalchemy import update
    from studioos.db import now
    from studioos.passkey_models import PasskeyChallenge
    device = add_passkey(admin, ADMIN_PW)
    stale = answer(admin, device)
    with SessionLocal() as db:
        db.execute(update(PasskeyChallenge).where(PasskeyChallenge.purpose == 'confirm')
                   .values(expires_at=now() - timedelta(minutes=1)))
        db.commit()
    assert new_key(admin, passkey=stale).status_code == 403


@pytest.mark.parametrize('kw', [{'origin': 'https://evil.example'}, {'rp_id': 'evil.example'}])
def test_a_wrong_address_is_refused(admin, kw):
    device = add_passkey(admin, ADMIN_PW)
    assert new_key(admin, passkey=answer(admin, device, **kw)).status_code == 403


def test_a_counter_that_goes_backwards_is_refused(admin):
    device = add_passkey(admin, ADMIN_PW)
    assert new_key(admin, passkey=answer(admin, device, count=7)).status_code == 200
    assert new_key(admin, passkey=answer(admin, device, count=4), name='Cloned').status_code == 403


def test_a_login_challenge_cannot_confirm_an_action(admin):
    device = add_passkey(admin, ADMIN_PW)
    options = TestClient(app).post('/api/auth/passkey/login/options').json()
    assert new_key(admin, passkey=device.sign_in(options)).status_code == 403


def test_someone_elses_passkey_does_not_count(admin):
    write(admin, 'post', '/api/users', {'username': 'fict_dev', 'display_name': 'Fict Dev', 'role': 'architect', 'password': PW})
    other = TestClient(app)
    other.post('/api/auth/login', json={'username': 'fict_dev', 'password': PW})
    their_device = add_passkey(other, PW)
    mine = add_passkey(admin, ADMIN_PW)
    options = write(admin, 'post', '/api/auth/passkey/confirm/options').json()
    assert new_key(admin, passkey=their_device.sign_in(options)).status_code == 403
    assert new_key(admin, passkey=answer(admin, mine)).status_code == 200


def test_confirming_needs_a_passkey_and_a_sign_in(admin):
    assert write(admin, 'post', '/api/auth/passkey/confirm/options').status_code == 409
    assert TestClient(app).post('/api/auth/passkey/confirm/options').status_code == 401


def test_a_removed_passkey_cannot_confirm(admin):
    first = add_passkey(admin, ADMIN_PW)
    add_passkey(admin, ADMIN_PW)
    options = write(admin, 'post', '/api/auth/passkey/confirm/options').json()
    stale = first.sign_in(options)
    ids = [p['id'] for p in admin.get('/api/auth/passkeys').json()]
    admin.delete(f'/api/auth/passkeys/{ids[0]}', headers={'X-CSRF-Token': admin.cookies.get('studioos_csrf', '')})
    assert new_key(admin, passkey=stale).status_code == 403


def test_a_person_with_no_password_can_confirm_with_a_passkey(admin):
    r = write(admin, 'post', '/api/users', {'username': 'fict_ila', 'display_name': 'Fict Ila', 'role': 'architect'})
    token = r.json()['enrolment_link'].split('#', 1)[1]
    person, device = TestClient(app), SoftAuthenticator()
    options = person.post('/api/auth/enrol/options', json={'token': token}).json()
    assert person.post('/api/auth/enrol/verify', json={'token': token, 'credential': device.register(options)}).status_code == 200
    assert new_key(person, password='anything-at-all-1').status_code == 403
    assert new_key(person, passkey=answer(person, device)).status_code == 200


def test_a_passkey_can_confirm_adding_another_passkey(admin):
    device = add_passkey(admin, ADMIN_PW)
    r = write(admin, 'post', '/api/auth/passkeys/register/options', {'passkey': answer(admin, device)})
    assert r.status_code == 200, r.text
    second = SoftAuthenticator()
    done = write(admin, 'post', '/api/auth/passkeys/register/verify', {'credential': second.register(r.json()), 'label': 'Fictional laptop'})
    assert done.status_code == 200
    assert len(admin.get('/api/auth/passkeys').json()) == 2


def test_two_factor_codes_can_be_replaced_with_a_passkey(admin):
    from studioos import totp
    from studioos.db import User
    device = add_passkey(admin, ADMIN_PW)
    setup = write(admin, 'post', '/api/auth/2fa/setup', {'password': ADMIN_PW}).json()
    from studioos.auth_routes import _secret_or_503
    with SessionLocal() as db:
        secret = _secret_or_503(db.scalar(select(User).where(User.username == 'admin')), pending=True)
    code = totp.code_at(secret, int(__import__('time').time()) // 30) if hasattr(totp, 'code_at') else None
    if code is None:
        pytest.skip('totp helper has no code generator')
    assert write(admin, 'post', '/api/auth/2fa/enable', {'code': code}).status_code == 200
    r = write(admin, 'post', '/api/auth/2fa/recovery-codes', {'passkey': answer(admin, device)})
    assert r.status_code == 200 and len(r.json()['recovery_codes']) > 0


def test_failed_passkey_confirmations_are_counted(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_LOGIN_MAX_PER_USER', '2')
    device = add_passkey(admin, ADMIN_PW)
    for _ in range(2):
        assert new_key(admin, passkey=answer(admin, device, origin='https://evil.example')).status_code == 403
    assert new_key(admin, passkey=answer(admin, device)).status_code == 429
    with SessionLocal() as db:
        assert db.scalar(select(LoginAttempt).where(LoginAttempt.key_type == 'verify-usr')) is not None
