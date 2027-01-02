"""Messages the Admin sends to everyone: who may send, who gets one, read marks, one reminder, taking it back. Fictional data only."""
import datetime as dt
import uuid

import pytest
from sqlalchemy import create_engine, inspect, select, text

from studioos import announcements as A
from studioos import notifications, web_push
from studioos.announcement_models import Announcement
from studioos.db import Base, NotificationEvent, ProjectMember, SessionLocal, User, now
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.time_rules import studio_now, studio_today
from .conftest import approved_form, write
from .gk_harness import assert_wired, needs_node, run
from .test_people_phase1 import staff


def send(client, **extra):
    return write(client, 'post', '/api/announcements', {
        'request_key': uuid.uuid4().hex, 'title': 'Office closes early today', 'body': 'Fictional note: please leave by five.',
        'audience': {'kind': 'all'}, **extra})


@pytest.fixture
def team(admin):
    manager, manager_id = staff(admin, 'mgr.say', 'manager')
    site, site_id = staff(admin, 'site.say', 'site_engineer')
    with SessionLocal() as db:       # nobody's quiet hours hold a message back while these tests run at night
        for uid in db.scalars(select(User.id)).all():
            notifications.set_quiet_hours(db, db.get(User, uid), 3, 3)
        db.commit()
    yield {'manager': manager, 'manager_id': manager_id, 'site': site, 'site_id': site_id}
    manager.close()
    site.close()


def bell(client):
    return [i['title'] for i in client.get('/api/notifications/mine').json()['items']]


def test_only_the_admin_sends_and_everyone_gets_it(admin, team):
    for who in ('manager', 'site'):
        assert send(team[who]).status_code == 403
        assert team[who].get('/api/announcements').status_code == 403
    r = send(admin)
    assert r.status_code == 200, r.text
    assert (r.json()['state'], r.json()['people']) == ('sent', 2)            # the sender does not get their own message
    assert bell(admin) == []
    for client in (team['manager'], team['site']):
        assert bell(client) == ['Office closes early today']


def test_sending_twice_makes_one_message(admin, team):
    key = uuid.uuid4().hex
    assert send(admin, request_key=key).json()['id'] == send(admin, request_key=key).json()['id']
    assert len(bell(team['site'])) == 1


def test_a_role_a_project_team_or_chosen_people(admin, team):
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Villa', 'budget': '1000'}).json()['id']
    with SessionLocal() as db:
        db.add(ProjectMember(project_id=project, user_id=team['site_id']))
        db.commit()
    assert send(admin, title='To managers', audience={'kind': 'role', 'role': 'manager'}).json()['people'] == 1
    assert send(admin, title='To the team', audience={'kind': 'project', 'project_id': project}).json()['people'] == 1
    assert send(admin, title='To one person', audience={'kind': 'people', 'user_ids': [team['site_id']]}).json()['people'] == 1
    assert bell(team['manager']) == ['To managers']
    assert bell(team['site']) == ['To one person', 'To the team']


@pytest.mark.parametrize('bad', [
    {'title': 'Pay ₹2,40,000 today'}, {'title': ' '}, {'body': ' '}, {'urgency': 'loud'}, {'audience': {'kind': 'nobody'}},
    {'audience': {'kind': 'people', 'user_ids': []}}, {'audience': {'kind': 'project', 'project_id': 987654321}},
    {'send_at': '2020-01-01T10:00'}, {'pin_until': '2020-01-01'}])
def test_a_message_that_cannot_go_is_refused_and_nothing_is_kept(admin, team, bad):
    assert send(admin, **bad).status_code == 400
    with SessionLocal() as db:
        assert db.scalar(select(Announcement.id)) is None and db.scalar(select(NotificationEvent.id)) is None


def test_three_normal_messages_a_day_and_urgent_is_not_limited(admin, team):
    for _ in range(A.NORMAL_PER_DAY):
        assert send(admin).status_code == 200
    assert send(admin).status_code == 429
    assert send(admin, urgency='urgent').status_code == 200


def test_got_it_read_marks_and_one_reminder(admin, team):
    mid = send(admin, needs_ack=True).json()['id']
    assert [m['id'] for m in team['site'].get('/api/announcements/mine').json()['messages']] == [mid]
    assert write(team['site'], 'post', f'/api/announcements/{mid}/got-it').status_code == 200
    assert write(team['site'], 'post', f'/api/announcements/{mid}/got-it').status_code == 200        # a second tap is harmless
    assert team['site'].get('/api/announcements/mine').json()['messages'] == []
    assert team['site'].get('/api/notifications/mine').json()['unread'] == 0
    people = {p['id']: p for p in admin.get('/api/announcements').json()['messages'][0]['people']}
    assert people[team['site_id']]['got_it'] and not people[team['manager_id']]['read']
    assert write(admin, 'post', f'/api/announcements/{mid}/remind').json()['people'] == 1            # the manager; the site engineer tapped it and the Admin sent it
    assert write(admin, 'post', f'/api/announcements/{mid}/remind').status_code == 409
    assert len(bell(team['manager'])) == 2 and len(bell(team['site'])) == 1


def test_a_message_for_someone_else_is_not_found(admin, team):
    mid = send(admin, needs_ack=True, audience={'kind': 'role', 'role': 'manager'}).json()['id']
    assert team['site'].get('/api/announcements/mine').json()['messages'] == []
    assert write(team['site'], 'post', f'/api/announcements/{mid}/got-it').status_code == 404
    assert write(team['manager'], 'post', f'/api/announcements/{mid}/recall').status_code == 403


def test_taking_it_back_removes_it_and_stops_a_held_alert(admin, team, monkeypatch):
    monkeypatch.setenv('STUDIOOS_VAPID_PRIVATE_KEY', web_push.new_private_key())
    with SessionLocal() as db:
        web_push.subscribe(db, team['site_id'], 'https://web.push.apple.com/QfictionalDevice')
        db.commit()
    monkeypatch.setattr(web_push, 'deliver_due', lambda db: 0)                     # nothing leaves the machine
    mid = send(admin, needs_ack=True).json()['id']
    with SessionLocal() as db:
        event = db.scalar(select(NotificationEvent).where(NotificationEvent.recipient_id == team['site_id']))
        assert (event.urgency, event.channel) == ('normal', 'push')                # a normal message still reaches the phone
    assert write(admin, 'post', f'/api/announcements/{mid}/recall').status_code == 200
    assert bell(team['site']) == [] and team['site'].get('/api/announcements/mine').json()['messages'] == []
    monkeypatch.undo()
    monkeypatch.setenv('STUDIOOS_VAPID_PRIVATE_KEY', web_push.new_private_key())
    monkeypatch.setattr(web_push, 'ping', lambda *a, **k: pytest.fail('a message that was taken back was pushed'))
    with SessionLocal() as db:
        assert web_push.deliver_due(db) == 0


def test_a_planned_message_waits_for_its_time_and_can_be_cancelled(admin, team):
    later = (studio_now() + dt.timedelta(hours=30)).replace(tzinfo=None, microsecond=0).isoformat()
    first, second = send(admin, send_at=later).json(), send(admin, send_at=later, title='Second plan').json()
    assert first['state'] == 'planned' and bell(team['site']) == []
    assert write(admin, 'post', f"/api/announcements/{second['id']}/recall").status_code == 200
    with SessionLocal() as db:
        assert A.send_due(db) == 0
        assert A.send_due(db, now() + dt.timedelta(hours=31)) == 2
        db.commit()
        assert A.send_due(db, now() + dt.timedelta(hours=32)) == 0
        assert [a.title for a in db.scalars(select(Announcement).where(Announcement.sent_at.is_not(None)))] == ['Office closes early today']


def test_it_stays_on_home_until_the_chosen_day(admin, team):
    mid = send(admin, pin_until=studio_today().isoformat()).json()['id']
    assert len(team['site'].get('/api/announcements/mine').json()['messages']) == 1
    with SessionLocal() as db:
        db.get(Announcement, mid).pin_until = (studio_today() - dt.timedelta(days=1)).isoformat()
        db.commit()
    assert team['site'].get('/api/announcements/mine').json()['messages'] == []


def test_the_ai_cannot_write_a_message(admin):
    with SessionLocal() as db:
        db.info.update(write_source='ai:fictional', ai_origin=True)
        db.add(Announcement(request_key='fictional-ai-key', title='x', body='x', audience={'kind': 'all'}, send_at=now(), created_by_id=1))
        with pytest.raises(PermissionError):
            db.flush()
        db.rollback()


def test_v111_upgrade_matches_a_fresh_database(tmp_path):
    fresh, upgraded = (create_engine(f'sqlite:///{tmp_path / name}') for name in ('fresh.db', 'upgraded.db'))
    try:
        Base.metadata.create_all(fresh)
        apply_migrations(upgraded)
        with upgraded.begin() as conn:      # make it look like v110
            conn.execute(text('DROP TABLE announcement_acks'))
            conn.execute(text('DROP TABLE announcements'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 111'))
        apply_migrations(upgraded)
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION >= 111
        for table in ('announcements', 'announcement_acks'):
            assert {c['name'] for c in inspect(fresh).get_columns(table)} == {c['name'] for c in inspect(upgraded).get_columns(table)}
    finally:
        fresh.dispose()
        upgraded.dispose()


@needs_node
def test_the_screen_counts_people_and_sends_the_choice():
    run(['announce.js'], r"""
(async () => {
  globalThis.tpRoleLabel = r => r;
  state.view = 'announcements';
  replies['/api/announcements'] = {normal_per_day: 3, roles: ['manager', 'site_engineer'], projects: [{id: 5, name: 'Fictional Villa', user_ids: [2]}],
    people: [{id: 1, name: 'Fictional Owner', role: 'admin', phone: true}, {id: 2, name: 'Fictional Ravi', role: 'site_engineer', phone: false}],
    messages: [{id: 9, title: '<b>Old</b>', body: 'x', urgency: 'normal', needs_ack: true, by: 'Fictional Owner', send_at: 'then', state: 'sent', reminded: false,
      people: [{id: 2, name: 'Fictional Ravi', read: false, got_it: false}]}]};
  const page = await settle(GK_SCREENS.announcements.view);
  assert.match(page, /Goes to 2 people/); assert.match(page, /Fictional Ravi has not turned on phone alerts/);
  assert.match(page, /&lt;b>Old/); assert.match(page, /Not read yet: Fictional Ravi/);
  const form = values => ({values, querySelectorAll: () => []});
  await assert.rejects(GK_SCREENS.announcements.submit.send(form({title: 'Hi', body: 'x', kind: 'role', role: '', urgency: 'normal'})), /Choose who/);
  state.gk.data['an:all'] = {value: replies['/api/announcements']};
  replies['/api/announcements'] = {state: 'sent', people: 1};
  await GK_SCREENS.announcements.submit.send(form({title: 'Hi', body: 'x', kind: 'project', project_id: '5', urgency: 'urgent', needs_ack: 'yes', send_at: '', pin_until: ''}));
  const sent = calls.filter(c => c[1] === 'POST').pop()[2];
  assert.deepEqual([sent.audience.kind, sent.audience.project_id, sent.urgency, sent.needs_ack, sent.send_at], ['project', 5, 'urgent', true, null]);
})();
""")


def test_the_page_loads_the_screen():
    assert_wired('announce.js', 'announcements', accounts=False)


def test_the_admin_sees_whose_phone_alerts_are_not_on_without_their_addresses(admin, team):
    from studioos.db import PushSubscription
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.role == 'admin'))
        db.add(PushSubscription(user_id=user_id, endpoint='https://web.push.apple.com/fictional-health-test', failures=2))
        db.commit()
    reply = admin.get('/api/announcements')
    people = {p['id']: p for p in reply.json()['people']}
    assert people[user_id]['devices'] == 1 and people[user_id]['failing'] is True and people[user_id]['last_reached'] is None
    assert all(p['devices'] == 0 and p['failing'] is False for i, p in people.items() if i != user_id)
    assert 'fictional-health-test' not in reply.text
    with SessionLocal() as db:
        db.query(PushSubscription).filter_by(user_id=user_id).delete()
        db.commit()
