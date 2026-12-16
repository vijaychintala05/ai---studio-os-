"""People tab, phase 3, through the real approval path: half-day leave, leave pro-rated for a person who joined during
the year, comp-off that lapses, and attendance fixes a manager approves. Fictional people and dates only."""
import datetime as dt

import pytest
from sqlalchemy import create_engine, inspect, select, text

from studioos import people_leave as pl
from studioos.db import Base, SessionLocal
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.people_models import AttendanceCorrection
from studioos.time_models import TimeEntry
from studioos.time_rules import leave_dates, studio_today
from studioos.work_mgmt_models import LeaveRequest
from tests.conftest import write
from tests.test_people_leave import POLICY, Y, ask, decide, left, monday, sunday
from tests.test_people_phase1 import propose, save, staff


@pytest.fixture
def team(admin):
    manager, manager_id = staff(admin, 'mgr.p3', 'manager')
    site, site_id = staff(admin, 'site.p3', 'site_engineer')
    arch, arch_id = staff(admin, 'arch.p3', 'architect')
    save(admin, admin, 'people_leave_policy_set', {'year': Y, 'types': POLICY, 'monthly_limit': 2, 'comp_off_expiry_days': 30})
    yield {'manager': manager, 'manager_id': manager_id, 'site': site, 'site_id': site_id, 'arch': arch, 'arch_id': arch_id}
    for c in (manager, site, arch):
        c.close()


def fix(client, user_id, day, status='present', note='Fictional site visit, forgot to log time'):
    return write(client, 'post', '/api/people/attendance/fix', {'user_id': user_id, 'date': day.isoformat(), 'status': status,
                                                               'note': note})


def test_half_day_leave_counts_half_and_leaves_the_other_half_for_work(admin, team):
    site, sid, manager = team['site'], team['site_id'], team['manager']
    a = monday(Y, 3)
    r = ask(site, 'Casual', a, a, half_day='first')
    assert r.status_code == 200, r.text
    assert left(site, sid, 'Casual')['waiting'] == 0.5
    # The same half twice is refused; the other half of the day may be asked for.
    assert 'already waiting' in ask(site, 'Casual', a, a, half_day='first').json()['detail']
    other = ask(site, 'Sick', a, a, half_day='second')
    assert other.status_code == 200, other.text
    # A half day is one full working day only.
    assert 'one day' in ask(site, 'Casual', a + dt.timedelta(days=1), a + dt.timedelta(days=2), half_day='first').json()['detail']
    assert 'not a full working day' in ask(site, 'Casual', sunday(Y, 3), sunday(Y, 3), half_day='first').json()['detail']
    assert ask(site, 'Casual', a + dt.timedelta(days=1), a + dt.timedelta(days=1), half_day='middle').status_code == 400
    assert decide(manager, r.json()['ticket_id']).status_code == 200
    with SessionLocal() as db:
        row = db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == sid, LeaveRequest.half_day == 'first')).one()
        assert (row.from_date, row.leave_type) == (a.isoformat(), 'Casual')
        assert a.isoformat() not in leave_dates(db, sid)         # time can still be logged for the other half
    reviewed = manager.get(f"/api/tickets/{r.json()['ticket_id']}").json()['items'][0]
    assert reviewed['review_details']['user_id'] and reviewed['review_details']['half_day'] == 'first half'
    calendar = site.get('/api/time/calendar').json()['leave']
    assert any(item['start_date'] == a.isoformat() and item['half_day'] == 'first' for item in calendar)
    team_leave = site.get(f"/api/people/leave?month={a:%Y-%m}").json()['leave']
    assert any(item['from_date'] == a.isoformat() and item['half_day'] == 'first' for item in team_leave)
    casual = left(site, sid, 'Casual')
    assert (casual['taken'], casual['left']) == (0.5, 7.5)
    day = next(d for d in site.get(f'/api/people/{sid}/leave?year={Y}&month={a.isoformat()[:7]}').json()['attendance']['days']
               if d['date'] == a.isoformat())
    assert (day['status'], day['label']) == ('half_leave', 'Half-day leave: Casual, first half')
    # A full day over an approved half day is refused.
    assert 'half-day leave' in ask(site, 'Earned', a, a).json()['detail']
    data = manager.get(f"/api/tickets/{other.json()['ticket_id']}").json()['items'][0]
    bad = write(manager, 'patch', f"/api/tickets/items/{data['id']}", {'after': {**data['after'], 'half_day': 'morning'}})
    assert bad.status_code == 422
    assert 'first half' in bad.json()['detail']
    unchanged = manager.get(f"/api/tickets/{other.json()['ticket_id']}").json()['items'][0]
    assert unchanged['after']['half_day'] == 'second'
    cancelled = write(site, 'post', f'/api/people/leave/{row.id}/cancel', {})
    assert cancelled.is_success, cancelled.text
    cancel = manager.get(f"/api/tickets/{cancelled.json()['ticket_id']}").json()['items'][0]
    assert cancel['title'] == 'Cancel leave'
    assert cancel['review_details']['from_date'] == a.isoformat()
    assert cancel['review_details']['half_day'] == 'first half'



def test_leave_is_pro_rated_for_someone_who_joined_during_the_year(admin):
    early, early_id = staff(admin, 'join.early', 'architect', joining_date=f'{Y}-07-10')
    late, late_id = staff(admin, 'join.late', 'architect', joining_date=f'{Y}-07-20')
    try:
        save(admin, admin, 'people_leave_policy_set', {'year': Y, 'types': POLICY})
        save(admin, admin, 'people_leave_policy_set', {'year': Y + 1, 'types': POLICY})
        save(admin, admin, 'people_leave_policy_set', {'year': Y - 1, 'types': POLICY})
        # Joined by the 15th: July counts, 6 months of 8 days is 4. After the 15th: 5 months is 3.33, so 3.
        casual = left(early, early_id, 'Casual')
        assert (casual['allowed'], casual['this_year_days'], casual['prorated_from']) == (4, 4, f'{Y}-07-10')
        assert left(late, late_id, 'Casual')['allowed'] == 3
        # The year before they joined has nothing; the next year is the full policy plus what earned leave carries.
        assert left(early, early_id, 'Casual', Y - 1)['allowed'] == 0
        nxt = left(early, early_id, 'Earned', Y + 1)
        assert (nxt['allowed'], nxt['carried_in'], nxt['prorated_from']) == (12, 4, None)
        assert 'Only 4 days of Casual' in ask(early, 'Casual', monday(Y, 9), monday(Y, 9) + dt.timedelta(days=4)).json()['detail']
    finally:
        early.close()
        late.close()


def test_comp_off_lapses_after_the_policy_days(admin, team):
    site, sid = team['site'], team['site_id']
    earned_on = sunday(Y, 3, 2)
    with SessionLocal() as db:
        db.add(TimeEntry(user_id=sid, activity='Fictional weekend pour', work_date=earned_on.isoformat(), minutes=480,
                         status='approved'))
        db.commit()
    comp = left(site, sid, pl.COMP_OFF)
    assert (comp['earned'], comp['left'], comp['expiry_days'], comp['expired']) == (1, 1, 30, 0)
    # Used before it was earned, or after it lapsed: refused. Within 30 days: fine.
    before = ask(site, pl.COMP_OFF, earned_on - dt.timedelta(days=6), earned_on - dt.timedelta(days=6))
    assert before.status_code == 400 and 'within 30 days' in before.json()['detail']
    late = earned_on + dt.timedelta(days=36)
    assert 'within 30 days' in ask(site, pl.COMP_OFF, late, late).json()['detail']
    assert ask(site, pl.COMP_OFF, earned_on + dt.timedelta(days=8), earned_on + dt.timedelta(days=8)).status_code == 200
    with SessionLocal() as db:
        spans = pl._spans(db, sid, Y)
        assert pl.comp_off_ledger(db, sid, Y, spans, today=earned_on + dt.timedelta(days=45))['expired'] == 0
        unused = [s for s in spans if s[2] != pl.COMP_OFF]
        gone = pl.comp_off_ledger(db, sid, Y, unused, today=earned_on + dt.timedelta(days=45))
        assert gone['expired'] == 2
        soon = pl.comp_off_ledger(db, sid, Y, unused, today=earned_on + dt.timedelta(days=20))
        assert soon['expiring'] == [{'earned_on': earned_on.isoformat(), 'lapses_on': (earned_on + dt.timedelta(days=30)).isoformat(),
                                     'days': 1.0}]
    # The owner's policy form checks the number.
    assert 'from 1 to 365' in propose(admin, 'people_leave_policy_set', {'year': Y + 2, 'types': POLICY,
                                                                          'comp_off_expiry_days': 0}).json()['detail']
    cal = admin.get(f'/api/people/calendar?year={Y}').json()
    assert cal['comp_off_expiry_days'] == 30


def _past_working_day(site_id, back=3):
    with SessionLocal() as db:
        d = studio_today() - dt.timedelta(days=back)
        while pl.day_weights(db, d, d, pl._state(db, site_id))[d.isoformat()] != 2:
            d -= dt.timedelta(days=1)
        return d


def test_attendance_fix_is_approved_by_a_manager_and_shows_in_attendance(admin, team):
    site, sid, manager, arch = team['site'], team['site_id'], team['manager'], team['arch']
    day = _past_working_day(sid)
    r = fix(site, sid, day)
    assert r.status_code == 200, r.text
    ticket = r.json()['ticket_id']
    assert 'already waiting' in fix(site, sid, day).json()['detail']
    # Not the person, not an architect: a manager decides.
    assert decide(site, ticket).status_code == 403
    assert decide(arch, ticket).status_code == 403
    inbox = manager.get('/api/people/requests').json()
    assert [(x['kind'], x['date'], x['fix']) for x in inbox['to_decide']] == [('attendance', day.isoformat(), 'Present')]
    assert decide(manager, ticket).status_code == 200
    with SessionLocal() as db:
        assert db.scalars(select(AttendanceCorrection.status).where(AttendanceCorrection.user_id == sid)).all() == ['present']
    month = site.get(f'/api/people/{sid}/leave?month={day.isoformat()[:7]}').json()
    row = next(d for d in month['attendance']['days'] if d['date'] == day.isoformat())
    assert row['status'] == 'present' and row['label'].startswith('Present (fixed: Fictional site visit')
    assert month['fix_statuses']['absent'] == 'Absent'
    # A later fix for the same day wins. A manager may ask for someone else; an architect may not.
    assert fix(arch, sid, day, 'absent').status_code == 400
    t2 = fix(manager, sid, day, 'half_day', 'Fictional: left at noon').json()['ticket_id']
    assert decide(admin, t2).status_code == 200
    row = next(d for d in site.get(f'/api/people/{sid}/leave?month={day.isoformat()[:7]}').json()['attendance']['days']
               if d['date'] == day.isoformat())
    assert row['status'] == 'half_day'


def test_attendance_fixes_that_are_refused(admin, team):
    site, sid = team['site'], team['site_id']
    today = studio_today()
    assert 'today or a day before' in fix(site, sid, today + dt.timedelta(days=2)).json()['detail']
    assert 'last 62 days' in fix(site, sid, today - dt.timedelta(days=90)).json()['detail']
    off = today - dt.timedelta(days=1)
    with SessionLocal() as db:
        while pl.day_weights(db, off, off, pl._state(db, sid))[off.isoformat()] != 0:
            off -= dt.timedelta(days=1)
    assert 'weekly off or holiday' in fix(site, sid, off).json()['detail']
    day = _past_working_day(sid, 2)
    assert 'present, present half the day, or absent' in fix(site, sid, day, 'late').json()['detail']
    assert 'note' in fix(site, sid, day, note='').json()['detail'].lower()
    with SessionLocal() as db:
        db.add(LeaveRequest(user_id=sid, kind='leave', from_date=day.isoformat(), to_date=day.isoformat(),
                            status='approved', leave_type='Fictional'))
        db.commit()
    assert 'has approved leave' in fix(site, sid, day).json()['detail']


def test_v92_upgraded_schema_matches_fresh_schema(tmp_path):
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    upgraded = create_engine(f'sqlite:///{tmp_path / "upgraded.db"}')
    try:
        Base.metadata.create_all(fresh)
        apply_migrations(upgraded)
        with upgraded.begin() as conn:      # make it look like v91
            conn.execute(text('ALTER TABLE leave_requests DROP COLUMN half_day'))
            conn.execute(text('ALTER TABLE people_leave_policies DROP COLUMN comp_off_expiry_days'))
            conn.execute(text('DROP TABLE people_attendance_corrections'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 92'))
        apply_migrations(upgraded)
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
        assert LATEST_VERSION >= 92
        f, u = inspect(fresh), inspect(upgraded)
        for table in ('leave_requests', 'people_leave_policies', 'people_attendance_corrections'):
            assert {c['name'] for c in f.get_columns(table)} == {c['name'] for c in u.get_columns(table)}, table
    finally:
        fresh.dispose()
        upgraded.dispose()
