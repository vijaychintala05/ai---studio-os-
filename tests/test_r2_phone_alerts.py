"""Phone alerts (web push). Fictional data only. The push service is replaced by a fake: nothing leaves the machine.

Covers: alerts are off until the key is set; only real push services are accepted; an alert goes out for Needs-action and
Urgent only; the push carries no text; held (quiet-hours) alerts wait; a dead phone is forgotten; nothing is pushed twice.
"""
import base64
import datetime as dt

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes

from studioos import notifications, web_push
from studioos.db import NotificationEvent, NotificationPush, PushSubscription, SessionLocal, User
from studioos.security import hash_password
from .conftest import write

APPLE = 'https://web.push.apple.com/QfictionalDeviceToken123'
PASSWORD = 'CobaltTest-Strong92!'


@pytest.fixture(autouse=True)
def _fresh_database(client):
    yield


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv('STUDIOOS_VAPID_PRIVATE_KEY', web_push.new_private_key())


def make_user(db, username, role='staff'):
    user = User(username=username, display_name=username.title(), role=role, password_hash=hash_password(PASSWORD), active=True)
    db.add(user)
    db.flush()
    return user


def fake_service(status=201, log=None):
    def handler(request):
        if log is not None:
            log.append(request)
        return httpx.Response(status)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_alerts_are_off_without_a_key(monkeypatch):
    monkeypatch.delenv('STUDIOOS_VAPID_PRIVATE_KEY', raising=False)
    assert not web_push.configured()
    assert web_push.public_key() == ''
    assert web_push.ping(APPLE) == 0


def test_only_real_push_services_are_accepted():
    assert web_push.endpoint_allowed(APPLE)
    assert web_push.endpoint_allowed('https://fcm.googleapis.com/fcm/send/abc')
    assert web_push.endpoint_allowed('https://updates.push.services.mozilla.com/wpush/v2/abc')
    for bad in ('http://web.push.apple.com/x', 'https://evil.example/x', 'https://web.push.apple.com.evil.example/x',
                'https://127.0.0.1/x', 'https://user@web.push.apple.com/x', 'https://web.push.apple.com:8443/x', ''):
        assert not web_push.endpoint_allowed(bad), bad


def test_the_signed_header_verifies_with_the_public_key(key):
    header = web_push._vapid_header(APPLE, dt.datetime.now(dt.timezone.utc))
    token = header.split('t=')[1].split(',')[0]
    head, claims, sig = token.split('.')
    raw = web_push._unb64(sig)
    assert len(raw) == 64
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), web_push._unb64(web_push.public_key()))
    public.verify(utils.encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big')),
                  f'{head}.{claims}'.encode(), ec.ECDSA(hashes.SHA256()))
    assert base64.urlsafe_b64decode(claims + '==')  .count(b'web.push.apple.com') == 1


def test_urgent_alert_is_pushed_once_with_no_text(key):
    sent = []
    with SessionLocal() as db:
        u = make_user(db, 'fictional_push')
        web_push.subscribe(db, u.id, APPLE)
        (event_id,) = notifications.send(db, [u.id], kind='test', urgency='urgent', title='Task due today', body='Secret detail')
        db.commit()
        assert db.get(NotificationEvent, event_id).channel == 'push'
        assert web_push.deliver_due(db, client=fake_service(log=sent)) == 1
        assert web_push.deliver_due(db, client=fake_service(log=sent)) == 0   # never twice
        assert len(sent) == 1
        request = sent[0]
        assert request.content == b'' and request.headers['authorization'].startswith('vapid t=')
        assert request.headers['urgency'] == 'high'
        assert db.get(NotificationPush, event_id).reached is True


def test_normal_alerts_and_people_without_alerts_stay_in_the_inbox(key):
    with SessionLocal() as db:
        a, b = make_user(db, 'fictional_a'), make_user(db, 'fictional_b')
        web_push.subscribe(db, a.id, APPLE)
        (normal,) = notifications.send(db, [a.id], kind='test', urgency='normal', title='Holiday on Monday')
        (no_phone,) = notifications.send(db, [b.id], kind='test', urgency='urgent', title='Data safety check')
        db.commit()
        assert db.get(NotificationEvent, normal).channel == 'inbox'
        assert db.get(NotificationEvent, no_phone).channel == 'inbox'


def test_a_held_alert_waits_for_quiet_hours_to_end(key):
    sent = []
    IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
    night = (dt.datetime.now(dt.timezone.utc).astimezone(IST) + dt.timedelta(days=2)).replace(hour=23, minute=0).astimezone(dt.timezone.utc)
    with SessionLocal() as db:
        u = make_user(db, 'fictional_night')
        web_push.subscribe(db, u.id, APPLE)
        (event_id,) = notifications.send(db, [u.id], kind='test', urgency='needs_action', title='Please check the plan', at=night)
        db.commit()
        event = db.get(NotificationEvent, event_id)
        assert event.held and event.channel == 'push'
        assert web_push.deliver_due(db, client=fake_service(log=sent)) == 0 and not sent   # due only after quiet hours end


def test_a_phone_that_removed_the_app_is_forgotten(key):
    with SessionLocal() as db:
        u = make_user(db, 'fictional_gone')
        web_push.subscribe(db, u.id, APPLE)
        notifications.send(db, [u.id], kind='test', urgency='urgent', title='Task due today')
        db.commit()
        assert web_push.deliver_due(db, client=fake_service(status=410)) == 0
        assert db.query(PushSubscription).count() == 0


def test_api_subscribe_status_and_test(client, key):
    with SessionLocal() as db:
        make_user(db, 'fictional_api_push')
        db.commit()
    client.post('/api/auth/login', json={'username': 'fictional_api_push', 'password': PASSWORD})
    status = client.get('/api/notifications/push/status').json()
    assert status['configured'] and status['public_key'] and status['subscribed'] is False
    assert write(client, 'post', '/api/notifications/push/test').status_code == 409
    assert write(client, 'post', '/api/notifications/push/subscribe', {'endpoint': 'https://evil.example/x'}).status_code == 400
    assert write(client, 'post', '/api/notifications/push/subscribe', {'endpoint': APPLE}).status_code == 200
    assert client.get('/api/notifications/push/status').json()['subscribed'] is True
    assert write(client, 'post', '/api/notifications/push/unsubscribe', {'endpoint': APPLE}).status_code == 200
    assert client.get('/api/notifications/push/status').json()['subscribed'] is False


def test_subscribe_refused_when_not_set_up(client, monkeypatch):
    monkeypatch.delenv('STUDIOOS_VAPID_PRIVATE_KEY', raising=False)
    with SessionLocal() as db:
        make_user(db, 'fictional_nokey')
        db.commit()
    client.post('/api/auth/login', json={'username': 'fictional_nokey', 'password': PASSWORD})
    r = write(client, 'post', '/api/notifications/push/subscribe', {'endpoint': APPLE})
    assert r.status_code == 409 and 'not set up' in r.json()['detail']


def test_the_app_can_be_installed_and_the_worker_handles_pushes(client):
    manifest = client.get('/manifest.webmanifest')
    assert manifest.status_code == 200 and manifest.headers['content-type'].startswith('application/manifest+json')
    assert manifest.json()['display'] == 'standalone'
    assert client.get('/static/icon-192.png').status_code == 200 and client.get('/static/icon-180.png').status_code == 200
    page = client.get('/').text
    assert 'rel="manifest"' in page and 'apple-touch-icon' in page and '/static/notify.js' in page
    worker = client.get('/sw.js').text
    assert "addEventListener('push'" in worker and "addEventListener('notificationclick'" in worker


def test_the_push_contact_is_the_staff_address_when_there_is_no_public_host(key, monkeypatch):
    import json
    monkeypatch.delenv('STUDIOOS_VAPID_SUBJECT', raising=False)
    monkeypatch.delenv('STUDIOOS_PUBLIC_HOST', raising=False)
    monkeypatch.setenv('STUDIOOS_APP_URL', 'https://app.example.com')
    token = web_push._vapid_header(APPLE, dt.datetime.now(dt.timezone.utc)).split('t=')[1].split(',')[0]
    assert json.loads(web_push._unb64(token.split('.')[1]))['sub'] == 'https://app.example.com'


def test_the_page_keeps_phone_alerts_on():
    import subprocess
    from pathlib import Path
    subprocess.run(['node', '--test', str(Path(__file__).with_name('phone_alerts_default.test.cjs'))], check=True)
