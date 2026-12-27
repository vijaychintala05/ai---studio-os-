"""Sign in with Google and task reminders in Google Calendar. Fictional people and addresses only.

Google is never contacted: google_connect._http is replaced by a fake that records what would be sent.
"""
import base64
import datetime as dt
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from studioos import google_connect, secret_box
from studioos.db import GoogleConnection, SessionLocal, Task, User
from studioos.main import app
from studioos.security import hash_password
from .conftest import write

PASSWORD = 'CobaltTest-Strong92!'
TODAY = dt.date(2026, 12, 10)


class FakeGoogle:
    def __init__(self):
        self.calls, self.sub, self.nonce, self.scope, self.fail = [], 'sub-asha', '', google_connect.CALENDAR_SCOPE, None

    def __call__(self, method, url, **kw):
        if self.fail and url == google_connect.TOKEN_URL:
            raise google_connect.GoogleError('refused', 400, self.fail)
        self.calls.append((method, url, kw.get('json')))
        if url == google_connect.TOKEN_URL:
            claims = {'iss': 'https://accounts.google.com', 'aud': 'client-id', 'exp': 4102444800, 'nonce': self.nonce,
                      'email_verified': True, 'sub': self.sub, 'email': 'asha@example.test'}
            body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
            return {'id_token': f'h.{body}.s', 'refresh_token': 'refresh-secret', 'access_token': 'access', 'scope': self.scope}
        return {'id': 'cal-1'} if url.endswith('/calendars') else {}

    def events(self):
        return [(m, u.rsplit('/', 1)[-1], b) for m, u, b in self.calls if '/events' in u]


@pytest.fixture
def google(client, monkeypatch, tmp_path):
    key = tmp_path / 'key'
    secret_box.create_key_file(str(key))
    monkeypatch.setenv('STUDIOOS_2FA_KEY_FILE', str(key))
    monkeypatch.setenv('STUDIOOS_GOOGLE_CLIENT_ID', 'client-id')
    monkeypatch.setenv('STUDIOOS_GOOGLE_CLIENT_SECRET', 'client-secret')
    monkeypatch.setenv('STUDIOOS_APP_URL', 'http://testserver')
    fake = FakeGoogle()
    monkeypatch.setattr(google_connect, '_http', fake)
    return fake


def make_person(username='asha', **extra):
    with SessionLocal() as db:
        u = User(username=username, display_name=username.title(), role='architect', password_hash=hash_password(PASSWORD),
                 active=True, **extra)
        db.add(u)
        db.commit()
        return u.id


def signed_in(username='asha'):
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': PASSWORD}).status_code == 200
    return c


def finish(client, google, url):
    """Play Google's part: come back to StudioOS with the state it was given."""
    q = parse_qs(urlsplit(url).query)
    google.nonce = q['nonce'][0]
    client.cookies.delete('studioos_session')   # a cross-site return does not carry the Strict session cookie
    client.cookies.delete('studioos_csrf')
    return client.get('/api/auth/google/callback', params={'code': 'one-time', 'state': q['state'][0]})


def connect(google, username='asha'):
    c = signed_in(username)
    r = write(c, 'post', '/api/auth/google/connect')
    assert r.status_code == 200, r.text
    assert 'calendar.app.created' in r.json()['url']
    return finish(c, google, r.json()['url'])


def sign_in_with_google(google):
    c = TestClient(app)
    r = c.get('/api/auth/google/start', follow_redirects=False)
    assert r.status_code == 303
    return c, finish(c, google, r.headers['location'])


def test_off_until_set_up(client):
    assert client.get('/api/auth/google/status').json() == {'sign_in': False}
    assert client.get('/api/auth/google/start', follow_redirects=False).status_code == 404


def test_connect_then_sign_in_with_google(google):
    uid = make_person()
    assert 'Google is connected' in connect(google).text
    with SessionLocal() as db:
        row = db.get(GoogleConnection, uid)
        assert row.refresh_token_enc and 'refresh-secret' not in row.refresh_token_enc
        assert db.get(User, uid).email == 'asha@example.test'   # so email notices reach them
    c, page = sign_in_with_google(google)
    assert 'Signed in.' in page.text
    assert c.get('/api/auth/me').json()['user']['username'] == 'asha'


def test_a_matching_email_address_alone_gets_nobody_in(google):
    make_person(email='asha@example.test')
    c, page = sign_in_with_google(google)
    assert 'not connected yet' in page.text
    assert c.get('/api/auth/me').status_code == 401


def test_two_factor_and_inactive_accounts_are_not_let_in_by_google(google):
    uid = make_person()
    connect(google)
    with SessionLocal() as db:
        db.get(User, uid).totp_enabled = True
        db.commit()
    c, page = sign_in_with_google(google)
    assert 'two-factor' in page.text and c.get('/api/auth/me').status_code == 401
    with SessionLocal() as db:
        u = db.get(User, uid)
        u.totp_enabled, u.active = False, False
        db.commit()
    c, page = sign_in_with_google(google)
    assert c.get('/api/auth/me').status_code == 401


def test_a_wrong_state_or_a_second_person_is_refused(google):
    make_person()
    make_person('ravi')
    c = TestClient(app)
    c.get('/api/auth/google/start', follow_redirects=False)
    assert 'did not finish' in c.get('/api/auth/google/callback', params={'code': 'x', 'state': 'forged'}).text
    connect(google)
    assert 'already connected to another' in connect(google, 'ravi').text


def test_tasks_reach_the_calendar_once_and_leave_when_done(google):
    uid = make_person()
    connect(google)
    with SessionLocal() as db:
        t = Task(title='Check the fictional tiling', assignee='Asha', due_date='2026-12-14')
        db.add(t)
        db.commit()
        tid = t.id
        assert google_connect.sync_due(db, TODAY) == 1
        (method, _, body), = google.events()
        assert method == 'POST' and body['id'] == f'studioos{tid}' and body['start'] == {'date': '2026-12-14'}
        assert body['reminders']['overrides'] == [{'method': 'popup', 'minutes': 900}]
        assert google_connect.sync_due(db, TODAY) == 0   # nothing changed, nothing sent
        db.get(Task, tid).due_date = '2026-12-18'
        db.commit()
        assert google_connect.sync_due(db, TODAY) == 1 and google.events()[-1][0] == 'PUT'
        db.get(Task, tid).status = 'done'
        db.commit()
        assert google_connect.sync_due(db, TODAY) == 1 and google.events()[-1][:2] == ('DELETE', f'studioos{tid}')
        assert db.get(GoogleConnection, uid).synced == {}


def test_access_withdrawn_at_google_asks_the_person_to_connect_again(google):
    uid = make_person()
    connect(google)
    google.fail = 'invalid_grant'
    with SessionLocal() as db:
        assert google_connect.sync_due(db, TODAY) == 0
        assert 'Connect Google again' in db.get(GoogleConnection, uid).problem


def test_disconnect_forgets_google(google):
    uid = make_person()
    connect(google)
    c = signed_in()
    r = c.delete('/api/auth/google/connection', headers={'X-CSRF-Token': c.cookies.get('studioos_csrf', '')})
    assert r.json()['connected'] is False, r.text
    assert ('POST', google_connect.REVOKE_URL, None) in google.calls
    with SessionLocal() as db:
        assert db.get(GoogleConnection, uid) is None


# ------------------------------------------------------------------ my profile and invitations

def put(c, url, data):
    return c.put(url, json=data, headers={'X-CSRF-Token': c.cookies.get('studioos_csrf', '')})


def test_a_person_saves_their_own_profile_and_photo_but_cannot_take_anothers_name(client):
    make_person()
    make_person('ravi')
    c = signed_in()
    r = put(c, '/api/me/profile', {'display_name': 'Asha Rao', 'phone': '9876543210', 'about': 'Fictional architect'})
    assert r.status_code == 200, r.text
    assert c.get('/api/me/profile').json()['display_name'] == 'Asha Rao'
    assert put(c, '/api/me/profile', {'display_name': 'Ravi'}).status_code == 409
    png = base64.b64encode(b'\x89PNG\r\n\x1a\nfictional').decode()
    assert put(c, '/api/me/profile/photo', {'photo_base64': png}).json()['photo'].startswith('data:image/png')
    assert put(c, '/api/me/profile/photo', {'photo_base64': base64.b64encode(b'<svg>').decode()}).status_code == 400


def test_the_name_stays_while_open_tasks_use_it(client):
    make_person()
    c = signed_in()
    assert put(c, '/api/me/profile', {'display_name': 'Asha Rao'}).status_code == 200
    with SessionLocal() as db:
        db.add(Task(title='Fictional drawing', assignee='Asha Rao'))
        db.commit()
    assert put(c, '/api/me/profile', {'display_name': 'Asha R'}).status_code == 409


def test_the_owner_invites_and_the_link_works_once(admin):
    r = write(admin, 'post', '/api/invitations', {'email': 'meena@example.test', 'name': 'Meena', 'role': 'architect'})
    assert r.status_code == 200, r.text
    token = r.json()['link'].split('#')[1]
    guest = TestClient(app)
    assert guest.post('/api/auth/invite/info', json={'token': token}).json()['name'] == 'Meena'
    body = {'token': token, 'username': 'meena', 'password': PASSWORD}
    assert guest.post('/api/auth/invite/accept', json=body).status_code == 200
    assert guest.get('/api/auth/me').json()['user']['role'] == 'architect'
    assert TestClient(app).post('/api/auth/invite/accept', json={**body, 'username': 'meena2'}).status_code == 404
    assert guest.get('/api/invitations').status_code == 403


def test_the_invitation_page_uses_the_sign_in_design_and_asks_the_password_twice(client):
    """A new person's first page looks like the sign-in screen, and every file it names is served without signing in."""
    page = client.get('/static/invite.html')
    assert page.status_code == 200 and 'class="auth-card"' in page.text and 'sense-logo-login' in page.text and 'id="inviteRepeat"' in page.text
    assert 'style="' not in page.text and '<script>' not in page.text
    for path in re.findall(r'(?:href|src)="(/static/[^"]+)"', page.text):
        assert client.get(path).status_code == 200, path


def test_nobody_is_invited_as_admin(admin):
    r = write(admin, 'post', '/api/invitations', {'email': 'x@example.test', 'name': 'Xavier', 'role': 'admin'})
    assert r.status_code == 400


def test_a_photo_is_listed_under_the_names_tasks_use(client):
    make_person()
    c = signed_in()
    png = base64.b64encode(b'\x89PNG\r\n\x1a\nfictional').decode()
    assert put(c, '/api/me/profile/photo', {'photo_base64': png}).status_code == 200
    assert c.get('/api/people-photos').json()['asha'].startswith('data:image/png')
    assert TestClient(app).get('/api/people-photos').status_code == 401
