"""Admin-made one-time passkey sign-in links, and the server recovery command. Fictional people only."""
import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from studioos.db import Audit, LoginAttempt, SessionLocal, User, now
from studioos.main import app
from studioos.passkey_models import EnrolmentLink, Passkey
from .conftest import write
from .passkey_authenticator import ORIGIN, RP_ID, SoftAuthenticator

ADMIN_PW = os.environ['STUDIOOS_ADMIN_PASSWORD']
BAD = 'This sign-in link is not valid or has expired. Ask the Admin for a new one.'
PW = 'a-long-fictional-pass-9'


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', RP_ID)
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_ORIGINS', ORIGIN)


def make_person(admin, username='fict_leela'):
    r = write(admin, 'post', '/api/users', {'username': username, 'display_name': username.title(),
                                            'role': 'architect', 'password': PW})
    assert r.status_code == 200, r.text
    return r.json()['id']


def link_for(admin, user_id, purpose='first_passkey', reason='Fictional reason'):
    r = write(admin, 'post', f'/api/users/{user_id}/enrolment-link', {'reason': reason, 'purpose': purpose})
    assert r.status_code == 200, r.text
    assert r.json()['link'].startswith(ORIGIN + '/static/enrol.html#')
    return r.json()['link'].split('#', 1)[1]


def use_link(token, device=None, label='Fictional phone'):
    anon = TestClient(app)
    device = device or SoftAuthenticator()
    options = anon.post('/api/auth/enrol/options', json={'token': token})
    if options.status_code != 200:
        return anon, device, options
    r = anon.post('/api/auth/enrol/verify', json={'token': token, 'credential': device.register(options.json()), 'label': label})
    return anon, device, r


def sign_in(device, **kw):
    anon = TestClient(app)
    options = anon.post('/api/auth/passkey/login/options').json()
    return anon, anon.post('/api/auth/passkey/login/verify', json={'credential': device.sign_in(options, **kw)})


def test_a_person_makes_their_first_passkey_with_an_admin_link(admin):
    uid = make_person(admin)
    token = link_for(admin, uid)
    info = TestClient(app).post('/api/auth/enrol/info', json={'token': token})
    assert info.status_code == 200 and info.json()['purpose'] == 'first_passkey'
    anon, device, r = use_link(token)
    assert r.status_code == 200, r.text
    assert r.json()['user']['username'] == 'fict_leela'
    assert anon.get('/api/auth/me').status_code == 200              # signed in by finishing the link
    assert sign_in(device)[1].status_code == 200                    # and the passkey works later
    with SessionLocal() as db:
        actions = [a.action for a in db.scalars(select(Audit))]
        assert 'passkey_link_created' in actions and 'passkey_added' in actions


def test_a_link_works_once(admin):
    token = link_for(admin, make_person(admin))
    assert use_link(token)[2].status_code == 200
    again = TestClient(app).post('/api/auth/enrol/options', json={'token': token})
    assert again.status_code == 400 and again.json()['detail'] == BAD


def test_an_expired_link_is_refused(admin):
    token = link_for(admin, make_person(admin))
    with SessionLocal() as db:
        db.execute(update(EnrolmentLink).values(expires_at=now() - timedelta(minutes=1)))
        db.commit()
    r = TestClient(app).post('/api/auth/enrol/info', json={'token': token})
    assert r.status_code == 400 and r.json()['detail'] == BAD


def test_a_made_up_link_gets_the_same_answer(admin):
    r = TestClient(app).post('/api/auth/enrol/info', json={'token': 'not-a-real-link-at-all-0123456789'})
    assert r.status_code == 400 and r.json()['detail'] == BAD


def test_only_the_hash_of_a_link_is_stored(admin):
    token = link_for(admin, make_person(admin))
    with SessionLocal() as db:
        row = db.scalar(select(EnrolmentLink))
        assert token not in row.token_hash and len(row.token_hash) == 64


def test_a_new_link_cancels_the_old_one(admin):
    uid = make_person(admin)
    old, new = link_for(admin, uid), link_for(admin, uid)
    assert TestClient(app).post('/api/auth/enrol/info', json={'token': old}).status_code == 400
    assert TestClient(app).post('/api/auth/enrol/info', json={'token': new}).status_code == 200


def test_a_bad_registration_does_not_spend_the_link(admin):
    token = link_for(admin, make_person(admin))
    anon = TestClient(app)
    options = anon.post('/api/auth/enrol/options', json={'token': token}).json()
    bad = SoftAuthenticator().register(options, origin='https://evil.example')
    assert anon.post('/api/auth/enrol/verify', json={'token': token, 'credential': bad}).status_code == 400
    assert use_link(token)[2].status_code == 200                    # the same link still works


def test_passkey_only_person_has_no_password_at_all(admin):
    r = write(admin, 'post', '/api/users', {'username': 'fict_noor', 'display_name': 'Fict Noor', 'role': 'architect'})
    assert r.status_code == 200, r.text
    assert r.json()['enrolment_link'].startswith(ORIGIN + '/static/enrol.html#')
    for guess in ('', 'x', PW, '!no-password-passkey-only', ADMIN_PW):
        assert TestClient(app).post('/api/auth/login', json={'username': 'fict_noor', 'password': guess}).status_code == 401
    token = r.json()['enrolment_link'].split('#', 1)[1]
    _anon, device, done = use_link(token)
    assert done.status_code == 200
    assert sign_in(device)[1].status_code == 200


def test_passkey_only_person_needs_passkeys_to_be_set_up(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', '')
    r = write(admin, 'post', '/api/users', {'username': 'fict_zed', 'display_name': 'Fict Zed', 'role': 'architect'})
    assert r.status_code == 503
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.username == 'fict_zed')) is None     # nothing half-created


def test_a_recovery_link_replaces_every_old_passkey(admin):
    uid = make_person(admin)
    _a, old_device, first = use_link(link_for(admin, uid))
    assert first.status_code == 200
    signed_in_elsewhere = first                                       # a session from the first link
    _anon, new_device, r = use_link(link_for(admin, uid, 'recovery', 'Lost phone'))
    assert r.status_code == 200, r.text
    assert sign_in(old_device)[1].status_code == 401                  # old device no longer works
    assert sign_in(new_device)[1].status_code == 200
    with SessionLocal() as db:
        rows = list(db.scalars(select(Passkey).where(Passkey.subject_id == uid)))
        assert len(rows) == 2 and sum(1 for p in rows if p.revoked_at is None) == 1   # old one kept, not deleted
    assert signed_in_elsewhere.status_code == 200


def test_a_recovery_link_signs_the_person_out_elsewhere(admin):
    uid = make_person(admin)
    elsewhere = TestClient(app)
    assert elsewhere.post('/api/auth/login', json={'username': 'fict_leela', 'password': PW}).status_code == 200
    assert elsewhere.get('/api/auth/me').status_code == 200
    assert use_link(link_for(admin, uid, 'recovery'))[2].status_code == 200
    assert elsewhere.get('/api/auth/me').status_code == 401


def test_only_the_admin_makes_links(admin):
    uid = make_person(admin)
    other = TestClient(app)
    other.post('/api/auth/login', json={'username': 'fict_leela', 'password': PW})
    r = write(other, 'post', f'/api/users/{uid}/enrolment-link', {'reason': 'Fictional', 'purpose': 'first_passkey'})
    assert r.status_code == 403
    assert TestClient(app).post(f'/api/users/{uid}/enrolment-link', json={'reason': 'x y z'}).status_code == 401


def test_the_owner_account_is_not_managed_by_a_web_link(admin):
    with SessionLocal() as db:
        owner = db.scalar(select(User.id).where(User.username == 'admin'))
    r = write(admin, 'post', f'/api/users/{owner}/enrolment-link', {'reason': 'Fictional reason', 'purpose': 'recovery'})
    assert r.status_code in (403, 409)


def test_a_switched_off_person_cannot_use_a_link(admin):
    uid = make_person(admin)
    token = link_for(admin, uid)
    write(admin, 'patch', f'/api/users/{uid}/active', {'active': False, 'reason': 'Fictional leaving'})
    assert TestClient(app).post('/api/auth/enrol/info', json={'token': token}).status_code == 400


def test_wrong_link_tries_are_limited(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_LOGIN_MAX_PER_IP', '2')
    anon = TestClient(app)
    for _ in range(2):
        assert anon.post('/api/auth/enrol/info', json={'token': 'not-a-real-link-at-all-0123456789'}).status_code == 400
    assert anon.post('/api/auth/enrol/info', json={'token': 'not-a-real-link-at-all-0123456789'}).status_code == 429
    with SessionLocal() as db:
        assert db.scalar(select(LoginAttempt).where(LoginAttempt.key_type == 'pk-ip')) is not None


def test_the_server_command_makes_a_link_for_the_owner(admin):
    from studioos.passkey_recover import make_link
    url = make_link('admin', 'Fictional lock-out', 'recovery')
    assert url.startswith(ORIGIN + '/static/enrol.html#')
    token = url.split('#', 1)[1]
    _anon, device, r = use_link(token)
    assert r.status_code == 200 and r.json()['user']['username'] == 'admin'
    with SessionLocal() as db:
        assert any(a.actor == 'server-command' and a.action == 'passkey_link_created' for a in db.scalars(select(Audit)))


def test_the_server_command_refuses_unknown_people_and_missing_setup(admin, monkeypatch):
    from studioos.passkey_recover import make_link
    with pytest.raises(SystemExit):
        make_link('nobody_here', '', 'recovery')
    monkeypatch.setenv('STUDIOOS_WEBAUTHN_RP_ID', '')
    with pytest.raises(SystemExit):
        make_link('admin', '', 'recovery')


def test_the_link_page_files_follow_the_page_rules():
    from pathlib import Path
    static = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
    html = (static / 'enrol.html').read_text(encoding='utf-8')
    assert 'style=' not in html and 'onclick' not in html
    import re
    assert not re.search(r'<script(?![^>]*\bsrc=)', html)           # no inline scripts
