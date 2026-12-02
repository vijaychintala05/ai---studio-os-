"""Passkey (WebAuthn) sign-in for staff. Fictional people and a pretend authenticator only."""
import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from studioos.db import Audit, LoginAttempt, SessionLocal, User, now
from studioos.main import app
from studioos.passkey_models import Passkey, PasskeyChallenge
from .conftest import write
from .passkey_authenticator import ORIGIN, RP_ID, SoftAuthenticator

ADMIN_PW = os.environ['STUDIOOS_ADMIN_PASSWORD']
SAME = 'That passkey could not be used. Try again, or sign in another way.'


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', RP_ID)
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_ORIGINS', ORIGIN)


def register(admin, device=None, label='Fictional phone', password=ADMIN_PW):
    device = device or SoftAuthenticator()
    r = write(admin, 'post', '/api/auth/passkeys/register/options', {'password': password})
    assert r.status_code == 200, r.text
    r = write(admin, 'post', '/api/auth/passkeys/register/verify',
              {'credential': device.register(r.json()), 'label': label})
    return device, r


def remove(client, passkey_id):
    return client.delete(f'/api/auth/passkeys/{passkey_id}', headers={'X-CSRF-Token': client.cookies.get('studioos_csrf', '')})


def sign_in_options():
    anon = TestClient(app)
    r = anon.post('/api/auth/passkey/login/options')
    assert r.status_code == 200, r.text
    return anon, r.json()


def sign_in(device, **kw):
    anon, options = sign_in_options()
    return anon, anon.post('/api/auth/passkey/login/verify', json={'credential': device.sign_in(options, **kw)})


def test_passkeys_are_off_until_configured(client, monkeypatch):
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', '')
    assert client.get('/api/auth/passkey/status').json() == {'available': False, 'passwordless': False}
    assert client.post('/api/auth/passkey/login/options').status_code == 503


def test_register_then_sign_in_without_a_password(admin):
    assert admin.get('/api/auth/passkey/status').json() == {'available': True, 'passwordless': False}
    device, r = register(admin)
    assert r.status_code == 200, r.text
    assert r.json()['label'] == 'Fictional phone'
    anon, r = sign_in(device)
    assert r.status_code == 200, r.text
    assert r.json()['user']['username'] == 'admin'
    assert anon.get('/api/auth/me').status_code == 200            # the session works
    assert 'studioos_session' in anon.cookies
    with SessionLocal() as db:
        actions = [e.action for e in db.scalars(select(Audit))]
        assert 'passkey_added' in actions and 'passkey_login' in actions
        assert db.scalar(select(Passkey.last_used_at)) is not None


def test_registering_needs_the_password(admin):
    r = write(admin, 'post', '/api/auth/passkeys/register/options', {'password': 'not-the-password'})
    assert r.status_code == 403
    assert admin.get('/api/auth/passkeys').json() == []


def test_registering_needs_a_signed_in_person(client):
    assert client.post('/api/auth/passkeys/register/options', json={'password': 'x'}).status_code == 401


def test_a_device_without_fingerprint_or_pin_cannot_be_added(admin):
    _device, r = register(admin, SoftAuthenticator(user_verified=False))
    assert r.status_code == 400
    assert admin.get('/api/auth/passkeys').json() == []


@pytest.mark.parametrize('kw', [{'origin': 'https://evil.example'}, {'rp_id': 'evil.example'}])
def test_wrong_address_is_refused(admin, kw):
    device, _ = register(admin)
    _anon, r = sign_in(device, **kw)
    assert r.status_code == 401 and r.json()['detail'] == SAME


def test_a_challenge_works_once(admin):
    device, _ = register(admin)
    anon, options = sign_in_options()
    body = {'credential': device.sign_in(options)}
    assert anon.post('/api/auth/passkey/login/verify', json=body).status_code == 200
    replay = TestClient(app).post('/api/auth/passkey/login/verify', json=body)
    assert replay.status_code == 401 and replay.json()['detail'] == SAME


def test_an_expired_challenge_is_refused(admin):
    device, _ = register(admin)
    anon, options = sign_in_options()
    with SessionLocal() as db:
        db.execute(update(PasskeyChallenge).where(PasskeyChallenge.purpose == 'login')
                   .values(expires_at=now() - timedelta(minutes=1)))
        db.commit()
    r = anon.post('/api/auth/passkey/login/verify', json={'credential': device.sign_in(options)})
    assert r.status_code == 401


def test_a_made_up_challenge_is_refused(admin):
    device, _ = register(admin)
    _anon, options = sign_in_options()
    _anon, r = sign_in(device, challenge='AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA')
    assert r.status_code == 401


def test_an_unknown_passkey_gets_the_same_answer(admin):
    register(admin)
    _anon, r = sign_in(SoftAuthenticator())            # never registered
    assert r.status_code == 401 and r.json()['detail'] == SAME


def test_a_counter_that_goes_backwards_is_refused(admin):
    device, _ = register(admin)
    assert sign_in(device, count=5)[1].status_code == 200
    _anon, r = sign_in(device, count=3)
    assert r.status_code == 401


def test_a_wrong_user_handle_is_refused(admin):
    device, _ = register(admin)
    _anon, r = sign_in(device, handle=b'someone-else')
    assert r.status_code == 401


def test_a_disabled_person_cannot_sign_in(admin):
    write(admin, 'post', '/api/users', {'username': 'fict_asha', 'display_name': 'Fict Asha',
                                        'role': 'architect', 'password': 'a-long-fictional-pass-1'})
    other = TestClient(app)
    assert other.post('/api/auth/login', json={'username': 'fict_asha', 'password': 'a-long-fictional-pass-1'}).status_code == 200
    device, r = register(other, password='a-long-fictional-pass-1')
    assert r.status_code == 200
    with SessionLocal() as db:
        db.execute(update(User).where(User.username == 'fict_asha').values(active=False))
        db.commit()
    _anon, r = sign_in(device)
    assert r.status_code == 401 and r.json()['detail'] == SAME


def test_removing_a_passkey(admin):
    device, first = register(admin)
    # the only passkey cannot be removed
    assert remove(admin, first.json()['id']).status_code == 409
    second, r = register(admin, label='Fictional laptop')
    assert r.status_code == 200
    assert remove(admin, first.json()['id']).status_code == 200
    assert [p['label'] for p in admin.get('/api/auth/passkeys').json()] == ['Fictional laptop']
    assert sign_in(device)[1].status_code == 401          # the removed one no longer works
    assert sign_in(second)[1].status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(Passkey).where(Passkey.id == first.json()['id'])).revoked_at is not None   # kept, not deleted
        assert 'passkey_removed' in [e.action for e in db.scalars(select(Audit))]


def test_nobody_can_remove_someone_elses_passkey(admin):
    _device, first = register(admin)
    write(admin, 'post', '/api/users', {'username': 'fict_ravi', 'display_name': 'Fict Ravi',
                                        'role': 'architect', 'password': 'a-long-fictional-pass-2'})
    other = TestClient(app)
    other.post('/api/auth/login', json={'username': 'fict_ravi', 'password': 'a-long-fictional-pass-2'})
    assert remove(other, first.json()['id']).status_code == 404


def test_the_same_passkey_cannot_be_added_twice(admin):
    device, _ = register(admin)
    _device, r = register(admin, device)
    assert r.status_code in (400, 409)
    assert len(admin.get('/api/auth/passkeys').json()) == 1


def test_a_registration_challenge_cannot_be_used_by_another_person(admin):
    write(admin, 'post', '/api/users', {'username': 'fict_mira', 'display_name': 'Fict Mira',
                                        'role': 'architect', 'password': 'a-long-fictional-pass-3'})
    other = TestClient(app)
    other.post('/api/auth/login', json={'username': 'fict_mira', 'password': 'a-long-fictional-pass-3'})
    options = write(admin, 'post', '/api/auth/passkeys/register/options', {'password': ADMIN_PW}).json()
    stolen = SoftAuthenticator().register(options)
    r = write(other, 'post', '/api/auth/passkeys/register/verify', {'credential': stolen, 'label': 'x'})
    assert r.status_code == 400


def test_failed_passkey_attempts_are_limited(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_LOGIN_MAX_PER_IP', '2')
    device, _ = register(admin)
    for _ in range(2):
        assert sign_in(device, origin='https://evil.example')[1].status_code == 401
    _anon, r = sign_in_options_again()
    assert r.status_code == 429
    with SessionLocal() as db:
        assert db.scalar(select(LoginAttempt).where(LoginAttempt.key_type == 'pk-ip')) is not None


def sign_in_options_again():
    anon = TestClient(app)
    return anon, anon.post('/api/auth/passkey/login/options')


def test_passwords_still_work_next_to_passkeys(admin):
    register(admin)
    r = TestClient(app).post('/api/auth/login', json={'username': 'admin', 'password': ADMIN_PW})
    assert r.status_code == 200


def test_passkey_tables_are_created_by_the_upgrade(client):
    from sqlalchemy import inspect
    from studioos.db import engine
    assert {'passkeys', 'passkey_challenges', 'enrolment_links'} <= set(inspect(engine).get_table_names())
