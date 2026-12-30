"""Joining by invitation, signing in with the email, finishing the profile and resetting a password by email. Fictional data only."""
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos import email_notices
from studioos.db import Audit, Invitation, PasswordReset, SessionLocal, User, now
from studioos.main import app

from tests.conftest import write

PASSWORD = 'fictional-long-password'
NEW_PASSWORD = 'another-fictional-password'
ADDRESS = 'https://studio.example.test'


@pytest.fixture
def mail(monkeypatch):
    monkeypatch.setenv('STUDIOOS_APP_URL', ADDRESS)
    email_notices.OUTBOX.clear()
    return email_notices.OUTBOX


def invite(admin, email='meena@example.test', name='Meena'):
    r = write(admin, 'post', '/api/invitations', {'email': email, 'name': name, 'role': 'architect'})
    assert r.status_code == 200, r.text
    return r.json()


def join(admin, **kwargs):
    token = invite(admin, **kwargs)['link'].split('#')[1]
    guest = TestClient(app)
    r = guest.post('/api/auth/invite/accept', json={'token': token, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    return guest, r.json()['user']


def sign_in(name, password=PASSWORD):
    return TestClient(app).post('/api/auth/login', json={'username': name, 'password': password})


def reset_token(outbox):
    return outbox[-1]['text'].split('/static/reset.html#')[1].split()[0]


def test_joining_needs_only_a_password_and_the_email_signs_in(admin):
    _, person = join(admin)
    assert person['username'] == 'meena' and person['display_name'] == 'Meena'
    for typed in ('meena', 'meena@example.test', 'MEENA@Example.test'):
        assert sign_in(typed).status_code == 200, typed
    assert sign_in('meena@example.test', 'wrong-password-entirely').status_code == 401


def test_two_people_with_the_same_email_start_get_different_usernames(admin):
    _, first = join(admin)
    _, second = join(admin, email='meena@other.example.test', name='Meena Rao')
    assert first['username'] == 'meena' and second['username'] == 'meena2'


def test_an_email_two_accounts_share_signs_in_nobody(admin):
    join(admin)
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == 'admin')).email = 'meena@example.test'
        db.commit()
    assert sign_in('meena@example.test').status_code == 401
    assert sign_in('meena').status_code == 200


def test_wrong_passwords_by_email_and_by_username_share_one_lock(admin):
    join(admin)
    for typed in ('meena', 'meena@example.test') * 3:
        assert sign_in(typed, 'wrong-password-entirely').status_code == 401
    assert sign_in('meena').status_code == 429


def test_nobody_can_add_another_accounts_email_as_their_own(admin):
    join(admin)
    assert write(admin, 'post', '/api/auth/email', {'email': 'MEENA@example.test'}).status_code == 409


def test_the_profile_is_asked_for_until_a_phone_number_is_saved(admin):
    guest, _ = join(admin)
    assert guest.get('/api/auth/me').json()['profile_needed'] is True
    assert write(guest, 'put', '/api/me/profile', {'display_name': 'Meena', 'phone': '9876543210'}).status_code == 200
    assert guest.get('/api/auth/me').json()['profile_needed'] is False   # no photo, and that is fine
    assert sign_in('meena').json()['profile_needed'] is False


def test_the_invitation_email_says_whether_it_left(admin, mail, monkeypatch):
    answer = invite(admin)
    assert answer['sent'] is True and answer['outcome'] == 'sent'
    assert mail[-1]['to'] == 'meena@example.test' and f'{ADDRESS}/static/invite.html#' in mail[-1]['text']
    assert 'Join StudioOS' in mail[-1]['html']

    def refuse(self, *args, **kwargs):
        raise OSError('refused')
    monkeypatch.setattr(email_notices.MemorySender, 'send', refuse)
    assert invite(admin)['outcome'] == 'failed'
    monkeypatch.delenv('STUDIOOS_APP_URL')
    assert invite(admin)['outcome'] == 'not_set_up'


def test_an_expired_invitation_stays_listed_and_can_be_sent_again(admin):
    invite(admin)
    with SessionLocal() as db:
        db.scalar(select(Invitation)).expires_at = now() - dt.timedelta(minutes=1)
        db.commit()
    assert [(x['email'], x['expired']) for x in admin.get('/api/invitations').json()] == [('meena@example.test', True)]
    invite(admin)
    assert [x['expired'] for x in admin.get('/api/invitations').json()] == [False]


def test_a_reset_link_works_once_and_signs_out_everywhere(admin, mail):
    guest, _ = join(admin)
    mail.clear()
    other = TestClient(app)
    assert other.get('/api/auth/reset/status').json() == {'email': True}
    assert other.post('/api/auth/reset/request', json={'email': 'Meena@example.test'}).status_code == 200
    token = reset_token(mail)
    assert mail[-1]['to'] == 'meena@example.test' and mail[-1]['text'].count(ADDRESS) == 1
    assert other.post('/api/auth/reset/info', json={'token': token}).json()['name'] == 'Meena'
    assert other.post('/api/auth/reset/accept', json={'token': token, 'password': 'short'}).status_code == 400
    assert other.post('/api/auth/reset/accept', json={'token': token, 'password': NEW_PASSWORD}).status_code == 200
    assert other.get('/api/auth/me').status_code == 401        # setting a password does not sign anyone in
    assert guest.get('/api/auth/me').status_code == 401        # and ends the sessions there were
    assert sign_in('meena@example.test').status_code == 401
    assert sign_in('meena@example.test', NEW_PASSWORD).status_code == 200
    assert other.post('/api/auth/reset/accept', json={'token': token, 'password': PASSWORD}).status_code == 404
    with SessionLocal() as db:
        assert db.scalar(select(Audit.id).where(Audit.action == 'forgot_password_reset'))


def test_the_answer_does_not_say_whether_an_account_exists(admin, mail):
    join(admin)
    mail.clear()
    guest = TestClient(app)
    known = guest.post('/api/auth/reset/request', json={'email': 'meena@example.test'})
    unknown = guest.post('/api/auth/reset/request', json={'email': 'nobody@example.test'})
    assert known.json() == unknown.json() and len(mail) == 1


def test_one_address_cannot_be_flooded(admin, mail):
    join(admin)
    mail.clear()
    for _ in range(6):
        assert TestClient(app).post('/api/auth/reset/request', json={'email': 'meena@example.test'}).status_code == 200
    assert len(mail) == 3


@pytest.mark.parametrize('change', ['newer_link', 'expired', 'email_changed', 'password_changed', 'inactive'])
def test_an_old_reset_link_stops_working(admin, mail, change):
    join(admin)
    mail.clear()
    guest = TestClient(app)
    guest.post('/api/auth/reset/request', json={'email': 'meena@example.test'})
    token = reset_token(mail)
    if change == 'newer_link':
        guest.post('/api/auth/reset/request', json={'email': 'meena@example.test'})
    else:
        with SessionLocal() as db:
            person = db.scalar(select(User).where(User.username == 'meena'))
            if change == 'expired':
                db.scalar(select(PasswordReset)).expires_at = now() - dt.timedelta(seconds=1)
            elif change == 'email_changed':
                person.email = 'someone@example.test'
            elif change == 'password_changed':
                person.password_hash = person.password_hash + 'x'
            else:
                person.active = False
            db.commit()
    assert guest.post('/api/auth/reset/accept', json={'token': token, 'password': NEW_PASSWORD}).status_code == 404


def test_without_email_the_screen_is_told_and_nothing_is_sent(admin, monkeypatch):
    monkeypatch.delenv('STUDIOOS_APP_URL', raising=False)
    guest = TestClient(app)
    assert guest.get('/api/auth/reset/status').json() == {'email': False}
    assert guest.post('/api/auth/reset/request', json={'email': 'meena@example.test'}).status_code == 400


def test_passkey_only_mode_sends_no_reset_link(admin, mail, monkeypatch):
    monkeypatch.setenv('STUDIOOS_PASSWORDLESS', 'true')
    guest = TestClient(app)
    assert guest.get('/api/auth/reset/status').json() == {'email': False}
    assert guest.post('/api/auth/reset/request', json={'email': 'meena@example.test'}).status_code == 403


def test_the_reset_page_is_served_without_signing_in(client):
    page = client.get('/static/reset.html')
    assert page.status_code == 200 and 'style="' not in page.text and '<script>' not in page.text
    assert client.get('/static/reset.js').status_code == 200
