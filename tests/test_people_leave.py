"""People tab, phase 2, through the real approval path: leave on the year's policy (balances, the monthly limit,
carry-forward), comp-off from approved time, who decides leave, the team leave calendar, the request inbox and the daily
attendance status. Fictional people and dates only."""
import datetime as dt

import pytest
from sqlalchemy import create_engine, inspect, select, text

from studioos import people_leave as pl
from studioos.db import Base, SessionLocal
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.time_models import TimeEntry
from studioos.time_rules import studio_today
from studioos.work_mgmt_models import LeaveRequest
from tests.conftest import write
from tests.test_people_phase1 import propose, save, staff

Y = studio_today().year + 1          # a whole year ahead, so no day is in the past
POLICY = [{'name': 'Casual', 'yearly_days': 8, 'carry_forward_max': 0},
          {'name': 'Sick', 'yearly_days': 8, 'carry_forward_max': 0},
          {'name': 'Earned', 'yearly_days': 8, 'carry_forward_max': 6}]


def monday(year, month, nth=1):
    d = dt.date(year, month, 1)
    while d.weekday() != 0:
        d += dt.timedelta(days=1)
    return d + dt.timedelta(weeks=nth - 1)


def sunday(year, month, nth=1):
    d = dt.date(year, month, 1)
    while d.weekday() != 6:
        d += dt.timedelta(days=1)
    return d + dt.timedelta(weeks=nth - 1)


def ask(client, leave_type, a, b, **extra):
    return write(client, 'post', '/api/people/leave/ask', {'leave_type': leave_type, 'from_date': a.isoformat(),
                                                          'to_date': b.isoformat(), **extra})


def decide(reviewer, ticket_id):
    return write(reviewer, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'fictional test'})


def left(client, person_id, kind, year=Y):
    r = client.get(f'/api/people/{person_id}/leave?year={year}')
    assert r.status_code == 200, r.text
    return next(t for t in r.json()['balances']['types'] if t['type'] == kind)


@pytest.fixture
def team(admin):
    manager, manager_id = staff(admin, 'mgr.leave', 'manager')
    site, site_id = staff(admin, 'site.leave', 'site_engineer')
    arch, arch_id = staff(admin, 'arch.leave', 'architect')
    save(admin, admin, 'people_leave_policy_set', {'year': Y, 'types': POLICY, 'monthly_limit': 2})
    yield {'manager': manager, 'manager_id': manager_id, 'site': site, 'site_id': site_id, 'arch': arch, 'arch_id': arch_id}
    for c in (manager, site, arch):
        c.close()


def test_leave_request_is_decided_by_a_manager_and_counts_against_the_balance(admin, team):
    site, manager = team['site'], team['manager']
    a = monday(Y, 3)
    r = ask(site, 'Casual', a, a + dt.timedelta(days=1), reason='Fictional family function')
    assert r.status_code == 200, r.text
    ticket = r.json()['ticket_id']
    # Waiting leave already counts, so nobody can ask for the same days twice.
    assert left(site, team['site_id'], 'Casual')['waiting'] == 2
    assert 'already waiting' in ask(site, 'Sick', a, a).json()['detail']
    # The person cannot approve their own leave, and an architect cannot approve anyone's.
    assert decide(site, ticket).status_code == 403
    assert decide(team['arch'], ticket).status_code == 403
    inbox = manager.get('/api/people/requests').json()
    assert [row['ticket_id'] for row in inbox['to_decide']] == [ticket]
    assert decide(manager, ticket).status_code == 200
    with SessionLocal() as db:
        row = db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == team['site_id'])).one()
        assert (row.status, row.leave_type, row.kind, row.reviewed_by) == ('approved', 'Casual', 'leave', team['manager_id'])
    casual = left(site, team['site_id'], 'Casual')
    assert (casual['allowed'], casual['taken'], casual['waiting'], casual['left']) == (8, 2, 0, 6)
    # A manager's own leave goes to the owner.
    mine = ask(manager, 'Casual', monday(Y, 4), monday(Y, 4)).json()['ticket_id']
    assert decide(manager, mine).status_code == 403
    assert decide(admin, mine).status_code == 200


def test_monthly_limit_counts_waiting_leave_and_sick_and_loss_of_pay_are_outside_it(admin, team):
    site = team['site']
    a = monday(Y, 5)
    assert ask(site, 'Casual', a, a).status_code == 200
    assert ask(site, 'Earned', a + dt.timedelta(days=1), a + dt.timedelta(days=1)).status_code == 200
    r = ask(site, 'Casual', a + dt.timedelta(days=2), a + dt.timedelta(days=2))
    assert r.status_code == 400 and 'up to 2 days a month' in r.json()['detail'] and 'Loss of pay' in r.json()['detail']
    # Sick leave is outside the monthly limit (owner's rule), and so is loss of pay.
    assert ask(site, 'Sick', a + dt.timedelta(days=2), a + dt.timedelta(days=2)).status_code == 200
    assert ask(site, 'Loss of pay', a + dt.timedelta(days=3), a + dt.timedelta(days=3)).status_code == 200
    # A week of leave over a month end counts the days of each month separately.
    end = dt.date(Y, 6, 30)
    while end.weekday() in (5, 6):
        end -= dt.timedelta(days=1)
    r = ask(site, 'Earned', end - dt.timedelta(days=2), end)
    assert r.status_code == 400 and dt.date(Y, 6, 1).strftime('%B') in r.json()['detail']


def test_balance_adjustments_comp_off_and_carry_forward(admin, team):
    site, sid = team['site'], team['site_id']
    # The owner types in a correction; nobody else may.
    assert propose(team['manager'], 'people_leave_adjust', {'user_id': sid, 'year': Y, 'leave_type': 'Sick', 'days': -7.5,
                                                            'note': 'Fictional opening balance'}).status_code == 400
    save(admin, admin, 'people_leave_adjust', {'user_id': sid, 'year': Y, 'leave_type': 'Sick', 'days': -7.5,
                                               'note': 'Fictional opening balance'})
    assert left(site, sid, 'Sick')['left'] == 0.5
    r = ask(site, 'Sick', monday(Y, 7), monday(Y, 7))
    assert r.status_code == 400 and 'Only 0.5 days of Sick' in r.json()['detail']
    # Comp-off: a full day of approved time on a Sunday earns a day, half the hours earn half a day; draft time earns none.
    with SessionLocal() as db:
        for when, minutes, status in ((sunday(Y, 8, 2), 480, 'approved'), (sunday(Y, 8, 3), 240, 'approved'),
                                      (sunday(Y, 8, 4), 480, 'draft')):
            db.add(TimeEntry(user_id=sid, activity='Fictional site visit', work_date=when.isoformat(), minutes=minutes,
                             status=status))
        db.commit()
    comp = left(site, sid, pl.COMP_OFF)
    assert (comp['earned'], comp['left']) == (1.5, 1.5)
    assert ask(site, pl.COMP_OFF, monday(Y, 9), monday(Y, 9)).status_code == 200
    assert ask(site, pl.COMP_OFF, monday(Y, 10), monday(Y, 10) + dt.timedelta(days=1)).status_code == 400
    # Carry-forward: earned carries up to 6 days into next year; casual does not carry at all.
    save(admin, admin, 'people_leave_policy_set', {'year': Y + 1, 'types': POLICY, 'monthly_limit': 2})
    t = ask(site, 'Earned', monday(Y, 11), monday(Y, 11)).json()['ticket_id']
    assert decide(team['manager'], t).status_code == 200
    earned = left(site, sid, 'Earned', Y + 1)
    assert (earned['carried_in'], earned['allowed']) == (6, 14)
    assert left(site, sid, 'Casual', Y + 1)['carried_in'] == 0


def test_requests_that_cannot_be_leave(admin, team):
    site, sid = team['site'], team['site_id']
    sat = monday(Y, 3) + dt.timedelta(days=5)
    assert 'weekly offs or holidays' in ask(site, 'Casual', sat + dt.timedelta(days=1), sat + dt.timedelta(days=1)).json()['detail']
    assert 'one calendar year' in ask(site, 'Casual', dt.date(Y, 12, 31), dt.date(Y + 1, 1, 1)).json()['detail']
    assert 'Choose one of the leave types' in ask(site, 'Fictional sabbatical', monday(Y, 3), monday(Y, 3)).json()['detail']
    r = ask(site, 'Casual', monday(Y, 3), monday(Y, 3), user_id=team['arch_id'])
    assert r.status_code == 400 and 'only for yourself' in r.json()['detail']
    with SessionLocal() as db:
        db.add(TimeEntry(user_id=sid, activity='Fictional drawing', work_date=monday(Y, 2).isoformat(), minutes=60, status='draft'))
        db.commit()
    assert 'Time is already logged' in ask(site, 'Casual', monday(Y, 2), monday(Y, 2)).json()['detail']
    # No policy for a year: only comp-off and loss of pay may be asked for.
    r = ask(site, 'Casual', monday(Y + 3, 3), monday(Y + 3, 3))
    assert r.status_code == 400 and 'has not set the leave policy' in r.json()['detail']


def test_team_calendar_attendance_and_who_sees_what(admin, team):
    site, sid, arch = team['site'], team['site_id'], team['arch']
    a = monday(Y, 3)
    decide(team['manager'], ask(site, 'Sick', a, a).json()['ticket_id'])
    ask(site, 'Casual', a + dt.timedelta(days=2), a + dt.timedelta(days=2))          # still waiting
    month = f'{Y}-03'
    own = {(r['from_date'], r['state']): r['leave_type'] for r in site.get(f'/api/people/leave?month={month}').json()['leave']}
    assert own == {(a.isoformat(), 'approved'): 'Sick', ((a + dt.timedelta(days=2)).isoformat(), 'waiting'): 'Casual'}
    seen = arch.get(f'/api/people/leave?month={month}').json()['leave']
    assert [(r['name'], r['leave_type'], r['state']) for r in seen] == [('Site.Leave', 'On leave', 'approved')]
    # Balances and attendance are for the person and managers only.
    assert arch.get(f'/api/people/{sid}/leave').status_code == 404
    out = team['manager'].get(f'/api/people/{sid}/leave?year={Y}&month={month}').json()
    by_day = {d['date']: d for d in out['attendance']['days']}
    assert by_day[a.isoformat()]['status'] == 'leave' and by_day[a.isoformat()]['label'] == 'Sick'
    assert by_day[(a + dt.timedelta(days=6)).isoformat()]['status'] == 'off'
    assert by_day[(a + dt.timedelta(days=1)).isoformat()]['status'] == 'future'
    assert out['leave_types'] == ['Casual', 'Sick', 'Earned', 'Comp-off', 'Loss of pay']
    mine = site.get('/api/people/requests').json()
    assert {r['status'] for r in mine['mine']} == {'approved', 'waiting'} and mine['to_decide'] == []
    assert set(mine['claims']) == {'pending', 'approved', 'rejected', 'paid'}
    assert mine['claims']['approved'] == []
    # Cancelling approved leave is a draft too; the owner saves it and the day is free again.
    leave_id = next(r['leave_id'] for r in mine['mine'] if r['status'] == 'approved')
    t = write(site, 'post', f'/api/people/leave/{leave_id}/cancel').json()['ticket_id']
    assert decide(admin, t).status_code == 200
    assert left(site, sid, 'Sick')['taken'] == 0


def test_monthly_limit_is_checked():
    with pytest.raises(ValueError):
        from studioos.people_rules import _monthly_limit
        _monthly_limit({'monthly_limit': 0})


def test_v91_upgraded_schema_matches_fresh_schema(tmp_path):
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    upgraded = create_engine(f'sqlite:///{tmp_path / "upgraded.db"}')
    try:
        Base.metadata.create_all(fresh)
        apply_migrations(upgraded)
        with upgraded.begin() as conn:      # make it look like v90
            conn.execute(text('ALTER TABLE leave_requests DROP COLUMN leave_type'))
            conn.execute(text('ALTER TABLE people_leave_policies DROP COLUMN monthly_limit'))
            conn.execute(text('DROP TABLE people_leave_adjustments'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 91'))
        apply_migrations(upgraded)
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
        assert LATEST_VERSION >= 91
        f, u = inspect(fresh), inspect(upgraded)
        for table in ('leave_requests', 'people_leave_policies', 'people_leave_adjustments'):
            assert {c['name'] for c in f.get_columns(table)} == {c['name'] for c in u.get_columns(table)}, table
    finally:
        fresh.dispose()
        upgraded.dispose()
