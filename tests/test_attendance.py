"""Checking in from a phone: the 100 m office rule, the selfie, lateness, approval, part-time days, reminders and deleting old
places. Fictional people and places only."""
import base64
import datetime as dt
import uuid
import zlib

import pytest
from sqlalchemy import create_engine, inspect, select, text

from studioos import attendance as A
from studioos import people_core, people_leave
from studioos.attendance_models import CheckIn, CheckInDecision, CheckInEvidence
from studioos.db import Base, NotificationEvent, SessionLocal, User
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.people_models import PersonJob
from studioos.time_models import WorkHoliday
from studioos.time_rules import studio_today
from studioos.work_mgmt_models import LeaveRequest
from .conftest import write
from .gk_harness import assert_wired, needs_node, run
from .test_people_phase1 import refused, save, staff

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
OFFICE = {'latitude': 12.9716, 'longitude': 77.5946}
NEAR = {'latitude': 12.9720, 'longitude': 77.5946}          # about 44 m away
FAR = {'latitude': 12.9816, 'longitude': 77.5946}           # about 1.1 km away
THURSDAY = dt.date(2027, 3, 4)


def _chunk(kind, data):
    return len(data).to_bytes(4, 'big') + kind + data + zlib.crc32(kind + data).to_bytes(4, 'big')


SELFIE = base64.b64encode(b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', (1).to_bytes(4, 'big') * 2 + b'\x08\x02\x00\x00\x00')
                          + _chunk(b'IDAT', zlib.compress(b'\x00\x10\x20\x30')) + _chunk(b'IEND', b'')).decode()


def at(day, hour, minute=0):
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST).astimezone(dt.timezone.utc)


def body(place=NEAR, **extra):
    return {'request_key': uuid.uuid4().hex, 'tapped_at': dt.datetime.now(dt.timezone.utc).isoformat(), 'accuracy_m': 12, **place, **extra}


def tap(client, place=NEAR, **extra):
    return write(client, 'post', '/api/attendance/check-in', body(place, **extra))


@pytest.fixture
def team(admin):
    r = write(admin, 'put', '/api/attendance/office', {**OFFICE})
    assert r.status_code == 200, r.text
    manager, manager_id = staff(admin, 'mgr.att', 'manager')
    site, site_id = staff(admin, 'site.att', 'site_engineer')
    yield {'manager': manager, 'manager_id': manager_id, 'site': site, 'site_id': site_id}
    manager.close()
    site.close()


def direct(db, uid, day, hour, minute=0, place=NEAR, **extra):
    """A check-in at a chosen time, through the same rules."""
    return A.check_in(db, db.get(User, uid), request_key=uuid.uuid4().hex, tapped_at=at(day, hour, minute), accuracy_m=12, **place, **extra)


@pytest.fixture
def clock(monkeypatch):
    def set_to(day, hour, minute=0):
        monkeypatch.setattr(A, 'now', lambda: at(day, hour, minute))
        monkeypatch.setattr(A, 'studio_today', lambda: day)
    return set_to


# ---------------------------------------------------------------- setting up

def test_check_in_is_off_until_the_admin_saves_the_office(admin):
    site, _ = staff(admin, 'site.off', 'site_engineer')
    try:
        assert site.get('/api/attendance/today').json()['on'] is False
        assert tap(site).status_code == 409
        assert write(site, 'put', '/api/attendance/office', OFFICE).status_code == 403
        assert write(admin, 'put', '/api/attendance/office', {}).status_code == 400
        for bad in ({'radius_m': 10}, {'start': '25:00'}, {'late_after': 999}, {'latitude': 95.0}):
            assert write(admin, 'put', '/api/attendance/office', {**OFFICE, **bad}).status_code == 400, bad
        on = write(admin, 'put', '/api/attendance/office', OFFICE).json()
        assert on['on'] and on['setup'] == {'radius_m': 100, 'start': '10:00', 'late_after': 30}
        assert write(admin, 'put', '/api/attendance/office', {'start': '09:30'}).json()['setup']['start'] == '09:30'     # the place is kept
        assert write(admin, 'put', '/api/attendance/office', {'on': False}).json()['on'] is False
    finally:
        site.close()


# ---------------------------------------------------------------- checking in

def test_in_the_office_the_place_is_enough_and_no_selfie_is_kept(team):
    r = tap(team['site'], photo=SELFIE)
    assert r.status_code == 200, r.text
    assert (r.json()['me']['in_office'], r.json()['me']['state']) == (True, 'waiting')
    with SessionLocal() as db:
        kept = db.scalar(select(CheckInEvidence))
        assert 40 <= kept.distance_m <= 50 and kept.photo is None


def test_outside_the_office_a_selfie_is_needed(team):
    r = tap(team['site'], FAR)
    assert r.status_code == 422 and 'selfie' in r.json()['detail']
    assert tap(team['site'], FAR, photo='bm90IGEgcGhvdG8=').status_code == 400
    r = tap(team['site'], FAR, photo=SELFIE)
    assert r.status_code == 200, r.text
    assert r.json()['me']['in_office'] is False


def test_a_vague_place_never_counts_as_the_office(team):
    assert tap(team['site'], accuracy_m=2000).status_code == 422


def test_a_second_tap_and_a_resent_tap_make_one_check_in(team):
    one = body()
    assert write(team['site'], 'post', '/api/attendance/check-in', one).status_code == 200
    assert write(team['site'], 'post', '/api/attendance/check-in', one).status_code == 200      # the phone sent it twice
    r = tap(team['site'])
    assert r.status_code == 409 and 'already' in r.json()['detail']
    with SessionLocal() as db:
        assert len(db.scalars(select(CheckIn)).all()) == 1


def test_late_is_after_half_past_ten_by_the_time_of_the_tap(team, clock):
    clock(THURSDAY, 12)
    with SessionLocal() as db:
        assert direct(db, team['site_id'], THURSDAY, 10, 30).late is False
        late = direct(db, team['manager_id'], THURSDAY, 10, 31)
        assert late.late is True and A.one(late, None)['sent_later'] is True                    # it arrived at noon
        db.rollback()


def test_a_check_in_saved_without_signal_counts_for_its_own_day_but_not_after_two_days(team, clock):
    clock(THURSDAY + dt.timedelta(days=1), 9)
    with SessionLocal() as db:
        assert direct(db, team['site_id'], THURSDAY, 9, 50).work_date == '2027-03-04'
        with pytest.raises(ValueError, match='48 hours'):
            direct(db, team['site_id'], THURSDAY - dt.timedelta(days=3), 10)
        db.rollback()


# ---------------------------------------------------------------- deciding

def test_only_the_admin_decides_and_it_stays_waiting_until_then(admin, team):
    tap(team['site'], FAR, photo=SELFIE)
    waiting = admin.get('/api/attendance/board').json()['waiting']
    assert [(w['name'], w['photo']) for w in waiting] == [('Site.Att', True)]
    assert team['manager'].get('/api/attendance/board').json()['waiting'] == []                 # a manager sees who is in, not the queue
    assert team['site'].get('/api/attendance/board').status_code == 403
    ids = [waiting[0]['id']]
    for who in ('manager', 'site'):
        assert write(team[who], 'post', '/api/attendance/decide', {'ids': ids, 'approve': True}).status_code == 403
    assert write(admin, 'post', '/api/attendance/decide', {'ids': ids, 'approve': True}).json() == {'decided': 1}
    assert write(admin, 'post', '/api/attendance/decide', {'ids': ids, 'approve': False, 'reason': 'Changed my mind'}).json() == {'decided': 0}
    assert team['site'].get('/api/attendance/today').json()['me']['state'] == 'approved'


def test_a_refusal_needs_a_reason_tells_the_person_and_lets_them_try_again(admin, team):
    tap(team['site'])
    ids = [admin.get('/api/attendance/board').json()['waiting'][0]['id']]
    assert write(admin, 'post', '/api/attendance/decide', {'ids': ids, 'approve': False}).status_code == 400
    assert write(admin, 'post', '/api/attendance/decide', {'ids': ids, 'approve': False, 'reason': 'Wrong day, fictional'}).status_code == 200
    with SessionLocal() as db:
        note = db.scalar(select(NotificationEvent).where(NotificationEvent.recipient_id == team['site_id']))
        assert note.title == 'Your check-in was not accepted' and 'Wrong day' in note.body
    assert tap(team['site']).json()['me']['state'] == 'waiting'


def test_the_selfie_is_only_for_the_admin_and_the_person(admin, team):
    tap(team['site'], FAR, photo=SELFIE)
    url = f"/api/attendance/checkins/{admin.get('/api/attendance/board').json()['waiting'][0]['id']}/photo"
    for client in (admin, team['site']):
        r = client.get(url)
        assert r.status_code == 200 and 'no-store' in r.headers['cache-control']
    assert team['manager'].get(url).status_code == 404


def test_the_month_shows_waiting_then_present_and_a_waiting_day_is_not_present(admin, team, clock, monkeypatch):
    monkeypatch.setattr('studioos.time_rules.studio_today', lambda: THURSDAY)
    clock(THURSDAY, 12)

    def status():
        with SessionLocal() as db:
            days = people_leave.attendance(db, db.get(User, team['site_id']), '2027-03')['days']
            return next((d['status'], d['label']) for d in days if d['date'] == THURSDAY.isoformat())
    assert status()[0] == 'no_time'
    with SessionLocal() as db:
        row = direct(db, team['site_id'], THURSDAY, 10, 45)
        db.commit()
        checkin_id = row.id
    assert status() == ('waiting', 'Checked in 10:45, waiting for approval')
    with SessionLocal() as db:
        A.decide(db, db.scalar(select(User).where(User.role == 'admin')), [checkin_id], True)
        db.commit()
    assert status() == ('present', 'Checked in 10:45 (late)')


# ---------------------------------------------------------------- part-time staff

def test_the_working_days_line_is_read_and_written_the_same_way():
    week = people_core.work_week('Wed 10:00-14:00, Mon 09:30-13:00, late after 15 min')
    assert week == {'days': {0: ('09:30', '13:00'), 2: ('10:00', '14:00')}, 'late_after': 15}
    assert people_core.work_week_text(week) == 'Mon 09:30-13:00, Wed 10:00-14:00, late after 15 min'
    for bad in ('', 'late after 15 min', 'Mon 14:00-10:00', 'Mon 10:00-14:00, Mon 15:00-16:00', 'Someday 10:00-14:00', 'Mon 10:00-25:00', 'Mon 10:00-14:00, late after 900 min'):
        with pytest.raises(ValueError):
            people_core.work_week(bad)


def test_part_time_days_are_approved_and_used_for_start_leave_and_days_off(admin, team):
    change = {'user_id': team['site_id'], 'effective_from': '2027-03-01', 'work_week': 'Mon 14:00-18:00, Thu 14:00-18:00'}
    assert 'end after' in refused(admin, team['manager'], 'person_job_change', {**change, 'work_week': 'Mon 18:00-14:00'})
    save(admin, team['manager'], 'person_job_change', change)
    with SessionLocal() as db:
        user, place = db.get(User, team['site_id']), A.office(db)
        assert A.hours_for(db, user, THURSDAY, place) == {'start': '14:00', 'late_by': '14:30'}
        assert A.hours_for(db, user, THURSDAY + dt.timedelta(days=1), place) is None
        assert A.hours_for(db, user, dt.date(2027, 2, 26), place) == {'start': '10:00', 'late_by': '10:30'}     # before the change
        week = people_leave.day_weights(db, dt.date(2027, 3, 1), dt.date(2027, 3, 7), None, team['site_id'])
        assert sum(week.values()) == 4                                                                    # two full days of leave, not six


# ---------------------------------------------------------------- reminders

def reminders(day, hour, minute=0):
    with SessionLocal() as db:
        A.send_reminders(db, dt.datetime(day.year, day.month, day.day, hour, minute))
        db.commit()
        names = {u.id: u.username for u in db.scalars(select(User))}
        return [(names[e.recipient_id], e.title, e.body) for e in db.scalars(select(NotificationEvent).order_by(NotificationEvent.id))]


def test_the_morning_reminder_and_one_list_of_who_is_late_or_missing(admin, team, clock):
    clock(THURSDAY, 10, 40)
    assert reminders(THURSDAY, 9, 59) == []
    assert sorted(n for n, _, _ in reminders(THURSDAY, 10, 0)) == ['mgr.att', 'site.att']             # never the Admin
    with SessionLocal() as db:
        direct(db, team['manager_id'], THURSDAY, 10, 40)
        db.commit()
    assert len(reminders(THURSDAY, 10, 30)) == 2
    lists = [n for n in reminders(THURSDAY, 10, 41) if n[1] == 'Some people are late or not in']
    assert len(lists) == 2 and {b for _, _, b in lists} == {'Not checked in: Site.Att. Late: Mgr.Att'}
    assert len(reminders(THURSDAY, 10, 50)) == 4                                                       # each once a day


def test_nobody_is_chased_on_a_sunday_a_holiday_or_leave(admin, team):
    with SessionLocal() as db:
        db.add(WorkHoliday(holiday_date='2027-03-05', name='Fictional Festival', created_by='admin'))
        for uid in (team['site_id'], team['manager_id']):
            db.add(LeaveRequest(user_id=uid, kind='leave', from_date='2027-03-04', to_date='2027-03-04', reason='', status='approved'))
        db.commit()
    for day in (THURSDAY, THURSDAY + dt.timedelta(days=1), THURSDAY + dt.timedelta(days=3)):
        assert reminders(day, 10, 40) == [], day


def test_the_admin_hears_at_eleven_and_five_only_while_check_ins_wait(admin, team, clock):
    clock(THURSDAY, 10, 5)
    with SessionLocal() as db:
        for uid in (team['site_id'], team['manager_id']):
            direct(db, uid, THURSDAY, 10)
        db.commit()
    assert [n for n in reminders(THURSDAY, 10, 59)] == []
    waiting = reminders(THURSDAY, 11)
    assert [(n, b) for n, _, b in waiting] == [(waiting[0][0], '2 check-ins to approve.')]
    with SessionLocal() as db:
        A.decide(db, db.scalar(select(User).where(User.role == 'admin')), list(db.scalars(select(CheckIn.id))), True)
        db.commit()
    assert len(reminders(THURSDAY, 17)) == 1


# ---------------------------------------------------------------- what is kept

def test_places_and_selfies_go_after_fifty_days_and_the_check_in_stays(admin, team, clock):
    clock(THURSDAY, 10, 5)
    with SessionLocal() as db:
        direct(db, team['site_id'], THURSDAY, 10, place=FAR, photo=SELFIE)
        db.commit()
        assert A.forget_old_places(db, at(THURSDAY, 10, 5) + dt.timedelta(days=49)) == 0
        assert A.forget_old_places(db, at(THURSDAY, 10, 5) + dt.timedelta(days=51)) == 1
        db.commit()
        assert db.scalar(select(CheckInEvidence.checkin_id)) is None and db.scalar(select(CheckIn.id)) is not None
        assert A.waiting(db)[0]['photo'] is False


def test_a_check_in_cannot_be_changed_and_the_ai_cannot_write_one(admin, team):
    tap(team['site'])
    with SessionLocal() as db:
        row = db.scalar(select(CheckIn))
        row.late = not row.late          # whatever the time is when this runs
        with pytest.raises(PermissionError):
            db.flush()
        db.rollback()
        checkin_id = db.scalar(select(CheckIn.id))
        db.info.update(write_source='ai:fictional', ai_origin=True)
        db.add(CheckInDecision(checkin_id=checkin_id, approved=True, decided_by=1))
        with pytest.raises(PermissionError):
            db.flush()
        db.rollback()


def test_v112_upgrade_matches_a_fresh_database(tmp_path):
    fresh, upgraded = (create_engine(f'sqlite:///{tmp_path / name}') for name in ('fresh.db', 'upgraded.db'))
    tables = ('people_checkin_decisions', 'people_checkin_evidence', 'people_checkins')
    try:
        Base.metadata.create_all(fresh)
        apply_migrations(upgraded)
        with upgraded.begin() as conn:      # make it look like v111
            for table in tables:
                conn.execute(text(f'DROP TABLE {table}'))
            conn.execute(text('ALTER TABLE people_jobs DROP COLUMN work_week'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 112'))
        apply_migrations(upgraded)
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION >= 112
        for table in (*tables, PersonJob.__tablename__):
            assert {c['name'] for c in inspect(fresh).get_columns(table)} == {c['name'] for c in inspect(upgraded).get_columns(table)}, table
    finally:
        fresh.dispose()
        upgraded.dispose()


def test_the_page_may_ask_for_its_place_and_nobody_else_may(admin):
    assert 'geolocation=(self)' in admin.get('/').headers['permissions-policy']
    assert studio_today()                       # the firm's day, not the phone's


# ---------------------------------------------------------------- the screen

TODAY = r"""
globalThis.navigator = {geolocation: {getCurrentPosition: ok => ok({coords: {latitude: globalThis.lat, longitude: 77.5946, accuracy: 10}})}};
const base = {on: true, today: '2027-03-04', me: null, keep_days: 50, hours: {start: '10:00', late_by: '10:30'}, can_decide: true, sees_board: true, reminded: false,
  office: {latitude: 12.9716, longitude: 77.5946, radius_m: 100}, setup: {radius_m: 100, start: '10:00', late_after: 30}};
"""


@needs_node
def test_in_the_office_one_tap_sends_and_away_from_it_a_selfie_is_asked_for():
    run(['attendance.js'], TODAY + r"""
(async () => {
  state.view = 'attendance';
  const posts = () => calls.filter(c => c[0] === '/api/attendance/check-in');
  replies['/api/attendance/check-in'] = {...base, me: {at: '10:02', state: 'waiting'}};
  state.gk.data['at:today'] = {value: base};
  globalThis.lat = 12.9720;
  await atCheckIn();
  assert.equal(posts().length, 1); assert.equal('photo' in posts()[0][2], false); assert.ok(posts()[0][2].request_key.length >= 12);
  state.gk.data['at:today'] = {value: base};
  globalThis.lat = 12.9816;
  await atCheckIn();
  assert.equal(posts().length, 1, 'nothing is sent before the selfie');
  assert.match(atCard(base), /Take a selfie/);
  await atSend(state.gk.ui.atTap, 'c2VsZmll');
  assert.equal(posts()[1][2].photo, 'c2VsZmll'); assert.match(atCard(base), /Check in</);
  replies['/api/attendance/check-in'] = {queued: true};
  state.gk.data['at:today'] = {value: {...base}};
  await atSend({request_key: 'fictional-key-1', tapped_at: '2027-03-04T04:30:00Z', latitude: 1, longitude: 1, accuracy_m: 5});
  assert.match(atCard(state.gk.data['at:today'].value), /saved on this phone/);
})();
""")


@needs_node
def test_the_admin_sees_the_queue_the_board_and_the_office_form():
    run(['attendance.js'], TODAY + r"""
(async () => {
  replies['/api/attendance/today'] = base;
  replies['/api/attendance/board'] = {day: '2027-03-04', waiting: [
      {id: 1, name: '<i>Asha', day: '2027-03-04', at: '10:01', in_office: true, late: false, distance_m: 20, photo: false},
      {id: 2, name: 'Ravi', day: '2027-03-04', at: '10:45', in_office: false, late: true, distance_m: 5230, photo: true, sent_later: true},
      {id: 3, name: 'Meera', day: '2027-03-04', at: '10:03', in_office: true, late: false, distance_m: 9, photo: false}],
    people: [{name: 'Ravi', state: 'in', start: '10:00', checkin: {at: '10:45', in_office: false, late: true, state: 'waiting'}}, {name: 'Kiran', state: 'missing', start: '10:00'}, {name: 'Tara', state: 'off'}]};
  const page = await settle(GK_SCREENS.attendance.view);
  assert.match(page, /Approve all 2 from the office/); assert.match(page, /&lt;i>Asha/); assert.match(page, /5\.2 km from the office/);
  assert.match(page, /checkins\/2\/photo/); assert.doesNotMatch(page, /checkins\/1\/photo/);
  assert.match(page, /1 in, 1 not checked in, 0 on leave, 1 off/); assert.match(page, /Office area in metres/);
  replies['/api/attendance/decide'] = {decided: 2};
  await GK_SCREENS.attendance.click.approveOffice();
  assert.equal(JSON.stringify(calls.find(c => c[0] === '/api/attendance/decide')[2]), JSON.stringify({ids: [1, 3], approve: true, reason: ''}));
})();
""")


@needs_node
def test_part_time_days_are_written_as_one_line():
    run(['people.js'], r"""
assert.equal(peWeekText({}), null);
assert.equal(peWeekText({wd_Mon: 'yes', ws_Mon: '10:00', we_Mon: '14:00', wd_Fri: 'yes', ws_Fri: '09:30', we_Fri: '13:00', week_late: '15'}), 'Mon 10:00-14:00, Fri 09:30-13:00, late after 15 min');
assert.throws(() => peWeekText({wd_Mon: 'yes', ws_Mon: '14:00', we_Mon: '10:00'}), /later end time/);
const form = peWeekFields('Mon 10:00-14:00, late after 15 min');
assert.match(form, /name="wd_Mon" value="yes" checked/); assert.doesNotMatch(form, /name="wd_Tue" value="yes" checked/);
""")


def test_the_page_loads_the_screen():
    assert_wired('attendance.js', 'attendance')


@needs_node
def test_selfie_decodes_data_url_and_keeps_jpeg_resize_and_read_error():
    run(['attendance.js'], r"""
(async () => {
  const input = 'data:image/png;base64,fictional';
  let mode = 'ok', canvas;
  globalThis.FileReader = class {
    readAsDataURL(file) {
      if (mode === 'read') { this.onerror(); return; }
      if (mode === 'abort') { this.onabort(); return; }
      this.result = input; this.onload();
    }
  };
  globalThis.Image = class {
    constructor() { this.width = 1440; this.height = 720; }
    set src(value) {
      assert.equal(value, input);
      if (mode === 'image') this.onerror(); else this.onload();
    }
  };
  document.createElement = () => (canvas = {
    getContext: () => ({drawImage() { if (mode === 'canvas') throw new Error('fictional'); }}),
    toDataURL: (format, quality) => {
      assert.equal(format, 'image/jpeg'); assert.equal(quality, 0.7);
      return 'data:image/jpeg;base64,converted';
    },
  });
  assert.equal(await atSelfie({}), 'converted');
  assert.equal(canvas.width, 720); assert.equal(canvas.height, 360);
  for (const error of ['read', 'abort', 'image', 'canvas']) {
    mode = error;
    await assert.rejects(atSelfie({}), /The selfie could not be read/);
  }
})();
""")
