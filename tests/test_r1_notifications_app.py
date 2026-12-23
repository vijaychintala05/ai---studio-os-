"""R1 notification core, database and API. Fictional data only.

Covers: a person sees only their own alerts; a held alert appears only when due; read receipts are per person;
quiet hours are per person and validated; titles with money are refused before anything is stored.
"""
import datetime as dt

import pytest

from studioos import notifications
from studioos.db import NotificationEvent, NotificationRead, SessionLocal, User
from studioos.security import hash_password
from .conftest import write

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
PASSWORD = 'CobaltTest-Strong92!'


@pytest.fixture(autouse=True)
def _fresh_database(client):
    # Every test here starts with an empty, initialised database (the shared client fixture does that).
    yield


def ist(hour, minute=0, day=4):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=IST).astimezone(dt.timezone.utc)


def make_user(db, username, role='staff'):
    user = User(username=username, display_name=username.title(), role=role, password_hash=hash_password(PASSWORD), active=True)
    db.add(user)
    db.flush()
    return user


def login(client, username):
    r = client.post('/api/auth/login', json={'username': username, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    return client


def test_send_queues_one_event_per_active_recipient_and_skips_inactive():
    with SessionLocal() as db:
        a = make_user(db, 'fictional_asha')
        b = make_user(db, 'fictional_ravi')
        gone = make_user(db, 'fictional_gone')
        gone.active = False
        db.flush()
        ids = notifications.send(db, [a.id, b.id, gone.id, a.id], kind='test', urgency='normal', title='Time to check in', at=ist(11))
        db.commit()
        assert len(ids) == 2
        assert {e.recipient_id for e in db.query(NotificationEvent).all()} == {a.id, b.id}


def test_a_night_normal_alert_is_held_until_seven_am_and_not_shown_before():
    with SessionLocal() as db:
        a = make_user(db, 'fictional_night')
        notifications.send(db, [a.id], kind='test', urgency='normal', title='Holiday on Monday', at=ist(22))
        db.commit()
        before = notifications.inbox(db, a, at=ist(23))
        assert before['items'] == []
        after = notifications.inbox(db, a, at=ist(7, 0, day=5))
        assert len(after['items']) == 1 and after['items'][0]['held'] is True


def test_an_urgent_alert_breaks_quiet_hours():
    with SessionLocal() as db:
        a = make_user(db, 'fictional_urgent')
        notifications.send(db, [a.id], kind='test', urgency='urgent', title='Data safety check', at=ist(23))
        db.commit()
        shown = notifications.inbox(db, a, at=ist(23, 1))
        assert len(shown['items']) == 1 and shown['items'][0]['held'] is False


def test_a_person_never_sees_another_persons_alerts():
    with SessionLocal() as db:
        a = make_user(db, 'fictional_one')
        b = make_user(db, 'fictional_two')
        notifications.send(db, [a.id], kind='test', urgency='normal', title='Only for one', at=ist(11))
        db.commit()
        assert notifications.inbox(db, b, at=ist(12))['items'] == []


def test_mark_read_is_per_person_and_not_for_someone_elses_alert():
    with SessionLocal() as db:
        a = make_user(db, 'fictional_reader')
        b = make_user(db, 'fictional_other')
        (event_id,) = notifications.send(db, [a.id], kind='test', urgency='normal', title='Read me', at=ist(11))
        db.commit()
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as err:
            notifications.mark_read(db, b, event_id, at=ist(12))
        assert err.value.status_code == 404
        notifications.mark_read(db, a, event_id, at=ist(12))
        db.commit()
        assert db.query(NotificationRead).filter_by(user_id=a.id, event_id=event_id).count() == 1
        assert notifications.inbox(db, a, at=ist(12))['unread'] == 0


def test_money_in_a_title_is_refused_and_nothing_is_stored():
    with SessionLocal() as db:
        a = make_user(db, 'fictional_money')
        with pytest.raises(ValueError, match='amounts'):
            notifications.send(db, [a.id], kind='test', urgency='normal', title='Payment of ₹2,40,000 waiting', at=ist(11))
        assert db.query(NotificationEvent).count() == 0


def test_quiet_hours_are_per_person_and_validated(admin):
    r = write(admin, 'put', '/api/notifications/quiet-hours', {'quiet_start': 24, 'quiet_end': 7})
    assert r.status_code == 422
    r = write(admin, 'put', '/api/notifications/quiet-hours', {'quiet_start': 7, 'quiet_end': 7})
    assert r.status_code == 200   # no quiet hours: the bell has always offered this
    r = write(admin, 'put', '/api/notifications/quiet-hours', {'quiet_start': 23, 'quiet_end': 6})
    assert r.status_code == 200
    assert admin.get('/api/notifications/quiet-hours').json() == {'quiet_start': 23, 'quiet_end': 6}


def test_api_inbox_and_read_for_the_signed_in_person(client):
    with SessionLocal() as db:
        u = make_user(db, 'fictional_api', role='staff')
        due_now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
        notifications.send(db, [u.id], kind='test', urgency='urgent', title='Task due today', link='/tasks/1', at=due_now)
        db.commit()
    login(client, 'fictional_api')
    mine = client.get('/api/notifications/mine').json()
    assert mine['unread'] == 1 and mine['items'][0]['title'] == 'Task due today'
    event_id = mine['items'][0]['id']
    assert write(client, 'post', f'/api/notifications/{event_id}/read').status_code == 200
    assert client.get('/api/notifications/mine').json()['unread'] == 0
