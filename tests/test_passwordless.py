"""Passwords switched off for staff (STUDIOOS_PASSWORDLESS=true). Fictional people only."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos.db import Base, Config, SessionLocal, User, engine, init_db
from studioos.main import app
from studioos.passkey_models import Passkey
from .conftest import write
from .passkey_authenticator import ORIGIN, RP_ID, SoftAuthenticator

ADMIN_PW = os.environ['STUDIOOS_ADMIN_PASSWORD']
PW = 'a-long-fictional-pass-7'
OFF = 'Passwords are switched off. Sign in with your passkey.'


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', RP_ID)
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_ORIGINS', ORIGIN)


def passkey_for(client, password):
    device = SoftAuthenticator()
    options = write(client, 'post', '/api/auth/passkeys/register/options', {'password': password}).json()
    assert write(client, 'post', '/api/auth/passkeys/register/verify',
                 {'credential': device.register(options), 'label': 'Fictional phone'}).status_code == 200
    return device


def sign_in(device):
    anon = TestClient(app)
    options = anon.post('/api/auth/passkey/login/options').json()
    return anon, anon.post('/api/auth/passkey/login/verify', json={'credential': device.sign_in(options)})


def add_user(admin, username, with_password=True):
    body = {'username': username, 'display_name': username.title(), 'role': 'architect'}
    if with_password:
        body['password'] = PW
    return write(admin, 'post', '/api/users', body)


def test_status_tells_the_screen_whether_passwords_are_off(admin, monkeypatch):
    assert admin.get('/api/auth/passkey/status').json() == {'available': True, 'passwordless': False}
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    assert admin.get('/api/auth/passkey/status').json() == {'available': True, 'passwordless': True}


def test_password_sign_in_is_refused_and_a_passkey_works(admin, monkeypatch):
    device = passkey_for(admin, ADMIN_PW)
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    r = TestClient(app).post('/api/auth/login', json={'username': 'admin', 'password': ADMIN_PW})
    assert r.status_code == 403 and r.json()['detail'] == OFF
    anon, r = sign_in(device)
    assert r.status_code == 200 and anon.get('/api/auth/me').status_code == 200


def test_going_back_brings_passwords_back(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    assert TestClient(app).post('/api/auth/login', json={'username': 'admin', 'password': ADMIN_PW}).status_code == 403
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'false')
    assert TestClient(app).post('/api/auth/login', json={'username': 'admin', 'password': ADMIN_PW}).status_code == 200


def test_forgot_change_and_reset_password_are_off(admin, monkeypatch):
    uid = add_user(admin, 'fict_raj').json()['id']
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    forgot = {'username': 'fict_raj', 'code': '123456', 'recovery_code': 'abcdef12', 'new_password': 'another-long-pass-1'}
    assert TestClient(app).post('/api/auth/forgot-password', json=forgot).status_code == 403
    assert write(admin, 'post', '/api/auth/change-password',
                 {'current_password': ADMIN_PW, 'new_password': 'another-long-pass-2'}).status_code == 409
    assert write(admin, 'post', f'/api/users/{uid}/reset-password', {'new_password': 'another-long-pass-3'}).status_code == 409


def test_a_password_cannot_confirm_an_action_but_a_passkey_can(admin, monkeypatch):
    device = passkey_for(admin, ADMIN_PW)
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    body = {'name': 'Fictional key', 'scope': 'read', 'days': 30}
    assert write(admin, 'post', '/api/connector-tokens', {**body, 'password': ADMIN_PW}).status_code == 403
    options = write(admin, 'post', '/api/auth/passkey/confirm/options').json()
    assert write(admin, 'post', '/api/connector-tokens', {**body, 'passkey': device.sign_in(options)}).status_code == 200


def test_the_admin_does_not_need_an_authenticator_app_when_passwords_are_off(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_REQUIRE_ADMIN_2FA', 'true')
    assert admin.get('/api/auth/me').json()['two_factor_setup_required'] is True
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    assert admin.get('/api/auth/me').json()['two_factor_setup_required'] is False


def test_new_people_get_a_link_not_a_password(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    assert add_user(admin, 'fict_a', with_password=True).status_code == 400          # no password is accepted
    r = add_user(admin, 'fict_b', with_password=False)
    assert r.status_code == 200 and r.json()['enrolment_link'].startswith(ORIGIN + '/static/enrol.html#')
    names = [f['name'] for f in admin.get('/api/form-fields').json()['forms']['person']['fields']]
    assert 'username' in names and 'password' not in names


def test_the_add_person_form_still_has_a_password_while_passwords_are_on(admin):
    names = [f['name'] for f in admin.get('/api/form-fields').json()['forms']['person']['fields']]
    assert 'password' in names


@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.delenv('STUDIOOS_ADMIN_PASSWORD', raising=False)
    monkeypatch.setenv('STUDIOOS_SETUP_CODE', 'fictional-setup-code-48213')
    Base.metadata.drop_all(engine)
    init_db()
    with TestClient(app) as c:
        yield c


def test_owner_setup_makes_a_passkey_link_when_passwords_are_off(fresh, monkeypatch):
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    owner = {'setup_code': 'fictional-setup-code-48213', 'username': 'meera', 'display_name': 'Meera Rao'}
    assert fresh.post('/api/auth/setup', json={**owner, 'password': 'quiet-granite-window-71'}).status_code == 400
    r = fresh.post('/api/auth/setup', json=owner)
    assert r.status_code == 200, r.text
    token = r.json()['enrolment_link'].split('#', 1)[1]
    assert fresh.get('/api/auth/me').status_code == 401                                # not signed in yet
    device = SoftAuthenticator()
    options = fresh.post('/api/auth/enrol/options', json={'token': token}).json()
    done = fresh.post('/api/auth/enrol/verify', json={'token': token, 'credential': device.register(options)})
    assert done.status_code == 200 and done.json()['user']['role'] == 'admin'
    assert sign_in(device)[1].status_code == 200


def test_the_owner_is_created_with_no_password_when_none_is_given(monkeypatch):
    from sqlalchemy import delete
    from studioos.security import ensure_admin
    from studioos.auth_routes import NO_PASSWORD
    Base.metadata.drop_all(engine)
    init_db()
    monkeypatch.delenv('STUDIOOS_ADMIN_PASSWORD', raising=False)
    monkeypatch.delenv('STUDIOOS_SETUP_CODE', raising=False)
    with pytest.raises(RuntimeError):
        ensure_admin()                                                            # passwords on: still needs one
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    ensure_admin()
    with SessionLocal() as db:
        owner = db.scalar(select(User))
        assert owner.role == 'admin' and owner.password_hash == NO_PASSWORD
    monkeypatch.setenv('STUDIOOS_ADMIN_PASSWORD', ADMIN_PW)
    Base.metadata.drop_all(engine)
    init_db()


# ---- readiness before switching off ------------------------------------------------------------------------

def test_readiness_lists_people_without_two_passkeys(admin):
    from studioos import passkey_readiness as R
    add_user(admin, 'fict_c')
    with SessionLocal() as db:
        found = R.staff_problems(db)
    assert len(found) == 2 and all('needs 2' in line for line in found)
    passkey_for(admin, ADMIN_PW)
    passkey_for(admin, ADMIN_PW)
    with SessionLocal() as db:
        found = R.staff_problems(db)
    assert len(found) == 1 and 'fict_c' in found[0]


def test_a_new_installation_with_only_the_owner_is_let_through(admin):
    from studioos import passkey_readiness as R
    with SessionLocal() as db:
        assert R.staff_problems(db) == []


def test_start_up_refuses_until_everyone_is_ready_then_remembers(admin, monkeypatch):
    from studioos import passkey_readiness as R
    add_user(admin, 'fict_d')
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    with pytest.raises(RuntimeError) as error:
        R.ensure_ready_at_start()
    assert 'fict_d' in str(error.value) and 'passkey_preflight' in str(error.value)
    with SessionLocal() as db:
        assert db.get(Config, 'passwordless_checked:staff') is None
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'false')                           # passkeys are added while passwords still work
    passkey_for(admin, ADMIN_PW), passkey_for(admin, ADMIN_PW)
    other = TestClient(app)
    other.post('/api/auth/login', json={'username': 'fict_d', 'password': PW})
    passkey_for(other, PW), passkey_for(other, PW)
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    R.ensure_ready_at_start()                                                      # now fine
    with SessionLocal() as db:
        assert db.get(Config, 'passwordless_checked:staff') is not None
    assert write(admin, 'post', '/api/users', {'username': 'fict_e', 'display_name': 'Fict E', 'role': 'architect'}).status_code == 200
    R.ensure_ready_at_start()                                                      # a later hire does not block a restart
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'false')
    R.ensure_ready_at_start()                                                      # switching back clears the memory
    with SessionLocal() as db:
        assert db.get(Config, 'passwordless_checked:staff') is None


def test_start_up_refuses_when_the_staff_address_is_not_set(admin, monkeypatch):
    from studioos import passkey_readiness as R
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', '')
    with pytest.raises(RuntimeError, match='STUDIOOS_WEBAUTHN_RP_ID'):
        R.ensure_ready_at_start()


def test_the_preflight_command(admin, capsys):
    from studioos.passkey_preflight import main
    add_user(admin, 'fict_f')
    assert main(['--scope', 'staff']) == 1
    out = capsys.readouterr().out
    assert 'fict_f' in out and 'NOT ready' in out
