"""People tab, phase 1, through the real approval path: one person's record with a dated job history, the work calendar
(states, half days, leave policy), cost per productive hour, and who sees what. Fictional people and amounts only."""
import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from studioos import people_core as core
from studioos.db import Base
from studioos.main import app
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.time_rules import studio_today
from tests.conftest import write

PASSWORD = 'FictionalStaffPassword2026'
YEAR = studio_today().year


def propose(client, kind, data, url='/api/people/propose'):
    return write(client, 'post', url, {'kind': kind, 'data': data})


def save(owner, client, kind, data, url='/api/people/propose'):
    r = propose(client, kind, data, url)
    assert r.status_code == 200, r.text
    if r.json().get('direct_saved'):
        return r.json()
    s = write(owner, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'fictional test'})
    assert s.status_code == 200, s.text
    return s.json()


def refused(owner, client, kind, data, url='/api/people/propose'):
    """The draft is refused, or it fails when the owner tries to save it. Returns the plain-English reason."""
    r = propose(client, kind, data, url)
    if r.status_code != 200:
        return r.json()['detail']
    s = write(owner, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'fictional test'})
    assert s.status_code != 200, s.text
    return s.text


def staff(admin, username, role, **extra):
    r = write(admin, 'post', '/api/users', {'username': username, 'display_name': username.title(), 'role': role,
                                            'password': PASSWORD, **extra})
    assert r.status_code == 200, r.text
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': PASSWORD}).status_code == 200
    return c, r.json()['id']


@pytest.fixture
def team(admin):
    manager, manager_id = staff(admin, 'mgr.people', 'manager', designation='Studio lead', department='Design')
    site, site_id = staff(admin, 'site.people', 'site_engineer', designation='Site supervisor', department='Execution')
    viewer, viewer_id = staff(admin, 'view.people', 'viewer')
    yield {'manager': manager, 'manager_id': manager_id, 'site': site, 'site_id': site_id, 'viewer': viewer, 'viewer_id': viewer_id}
    for c in (manager, site, viewer):
        c.close()


def test_pure_rules():
    assert core.check_states(['TS', 'KA', 'TS'][:2]) == ['KA', 'TS']
    with pytest.raises(ValueError):
        core.check_states(['XX'])
    with pytest.raises(ValueError):
        core.check_states(['KA', 'KA'])
    assert core.check_states([]) == []
    assert core.check_leave_types([{'name': 'Casual', 'yearly_days': 12}]) == [{'name': 'Casual', 'yearly_days': 12, 'carry_forward_max': None}]
    with pytest.raises(ValueError):
        core.check_leave_types([{'name': 'Casual', 'yearly_days': 400}])
    assert core.manager_chain_has({1: 2, 2: 3, 3: None}, 1, 3)
    assert not core.manager_chain_has({1: 2, 2: 1}, 1, 9)        # a loop ends the walk instead of running forever
    # 2027: 365 days, 52 Sundays (Jan 3 is the first). One full holiday, one half holiday, one holiday on a Sunday.
    days = core.calendar_days(2027, off_weekdays={6}, full_holidays={'2027-01-26', '2027-01-03'}, half_holidays={'2027-10-29'})
    assert days == 365 - 52 - 1 - 0.5
    assert core.productive_month_minutes(working_days=240, leave_days=24, daily_minutes=480) == 216 * 480 // 12
    assert core.cost_per_productive_hour(3_000_000, 600) == 300_000     # Rs 30,000 a month over 10 hours = Rs 3,000 an hour
    assert core.cost_per_productive_hour(100, 0) is None


def test_job_change_is_dated_and_the_opening_job_stays(admin, team):
    sid = team['site_id']
    before = admin.get(f'/api/people/{sid}').json()
    assert before['person']['designation'] == 'Site supervisor'
    assert before['jobs'][-1]['opening'] is True
    save(admin, team['manager'], 'person_job_change', {'user_id': sid, 'effective_from': '2020-01-01',
                                                        'designation': 'Senior site supervisor', 'manager_id': team['manager_id'],
                                                        'reason': 'Fictional promotion'})
    after = admin.get(f'/api/people/{sid}').json()
    assert after['person']['designation'] == 'Senior site supervisor'
    assert after['person']['department'] == 'Execution'                 # unchanged fields carry forward
    assert after['person']['manager_name'] == 'Mgr.People'
    assert [j['designation'] for j in after['jobs']] == ['Senior site supervisor', 'Site supervisor']
    # A change dated in the future is kept but not in force yet.
    later = (studio_today() + dt.timedelta(days=30)).isoformat()
    save(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': later, 'department': 'Projects'})
    assert admin.get(f'/api/people/{sid}').json()['person']['department'] == 'Execution'
    # The owner's people list shows the job in force, not the one saved when the login was made.
    row = next(u for u in admin.get('/api/users').json() if u['id'] == sid)
    assert row['designation'] == 'Senior site supervisor'
    # Same date twice, nothing changing, and a loop in who reports to whom are refused in plain English.
    assert 'already exists' in refused(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2020-01-01', 'department': 'X'})
    assert 'Nothing changes' in refused(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2021-01-01', 'department': 'Execution'})
    assert 'loop' in refused(admin, admin, 'person_job_change', {'user_id': team['manager_id'], 'effective_from': '2021-01-01', 'manager_id': sid})
    assert 'own manager' in refused(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2021-02-01', 'manager_id': sid})
    # Someone outside the manager roles cannot draft a People change at all.
    assert propose(team['site'], 'person_job_change', {'user_id': sid, 'effective_from': '2021-01-01', 'designation': 'Boss'}).status_code == 403


def test_profile_rules_and_who_sees_what(admin, team):
    sid = team['site_id']
    save(admin, team['manager'], 'person_profile_set', {'user_id': sid, 'employee_code': 'FIC-001', 'employment_type': 'permanent',
                                                         'emergency_contact_name': 'Fictional Kin', 'emergency_contact_phone': '+91 90000 00000'})
    assert 'already belongs' in refused(admin, admin, 'person_profile_set', {'user_id': team['manager_id'], 'employee_code': 'FIC-001'})
    assert 'last working day' in refused(admin, admin, 'person_profile_set', {'user_id': sid, 'status': 'exited'})
    save(admin, admin, 'staff_salary_set',
         {'user_id': sid, 'monthly_salary_paise': 4_160_000, 'effective_from': '2020-01-01', 'reason': 'Fictional joining pay'},
         url='/api/time/propose')

    own = team['site'].get(f'/api/people/{sid}').json()
    assert own['emergency_contact']['name'] == 'Fictional Kin' and 'jobs' in own and 'work' in own
    assert 'cost' not in own and 'salary' not in own and 'pay_history' not in own     # a site engineer never sees a cost
    assert team['site'].get(f"/api/people/{team['manager_id']}").status_code == 404

    mgr = team['manager'].get(f'/api/people/{sid}').json()
    assert mgr['emergency_contact']['phone'] == '+91 90000 00000'
    assert mgr['cost']['hourly_cost_paise'] == 20_000                  # Rs 41,600 / 208 hours = Rs 200 an hour, as before
    assert 'salary' not in mgr and 'pay_history' not in mgr            # salary stays the owner's alone

    owner = admin.get(f'/api/people/{sid}').json()
    assert owner['pay_history'][0]['reason'] == 'Fictional joining pay'
    assert owner['salary']['monthly_salary_paise'] == 4_160_000
    assert owner['cost']['leave_policy_set'] is False and owner['cost']['state_set'] is False

    # Staff and viewers see only themselves.
    v = team['viewer'].get('/api/people').json()['people']
    assert [p['id'] for p in v] == [team['viewer_id']]
    assert team['viewer'].get(f'/api/people/{sid}').status_code == 404
    assert [p['id'] for p in team['site'].get('/api/people').json()['people']] == [sid]
    assert len(team['manager'].get('/api/people').json()['people']) >= 4

    # Leaving the firm does not switch the login off in phase 1; the owner is told.
    save(admin, admin, 'person_profile_set', {'user_id': sid, 'status': 'exited', 'last_working_day': '2020-12-31'})
    row = next(p for p in admin.get('/api/people').json()['people'] if p['id'] == sid)
    assert row['status_label'] == 'Left the firm' and row['login_still_on'] is True
    assert 'login_still_on' not in next(p for p in team['manager'].get('/api/people').json()['people'] if p['id'] == sid)


def test_states_holidays_leave_policy_and_productive_hours(admin, team):
    sid = team['site_id']
    cal = admin.get(f'/api/people/calendar?year={YEAR}').json()
    assert cal['firm_states'] == [] and cal['leave_policy'] is None           # owner decisions 5 and 7 start empty
    # A state holiday needs the state first; only the owner sets states and the leave policy.
    assert 'states you employ' in refused(admin, admin, 'holiday_add', {'date': f'{YEAR}-11-01', 'name': 'Fictional state day', 'state': 'KA'},
                                          url='/api/time/propose')
    assert propose(team['manager'], 'people_states_set', {'states': ['KA']}).status_code == 400
    save(admin, admin, 'people_states_set', {'states': ['TS', 'KA']})
    assert [s['code'] for s in admin.get(f'/api/people/calendar?year={YEAR}').json()['firm_states']] == ['KA', 'TS']
    save(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2020-01-01', 'work_state': 'KA'})
    assert 'still used' in refused(admin, admin, 'people_states_set', {'states': ['TS']})
    assert 'states you employ' in refused(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2020-02-01', 'work_state': 'MH'})

    # Find two weekdays in the year that are not Sundays.
    days = [d for d in (dt.date(YEAR, 11, n) for n in range(2, 20)) if d.weekday() != 6][:2]
    save(admin, admin, 'holiday_add', {'date': days[0].isoformat(), 'name': 'Fictional state day', 'state': 'KA'}, url='/api/time/propose')
    save(admin, admin, 'holiday_add', {'date': days[1].isoformat(), 'name': 'Fictional half day', 'half_day': True}, url='/api/time/propose')
    cal = admin.get(f'/api/people/calendar?year={YEAR}').json()
    assert cal['working_days']['KA'] == cal['working_days']['TS'] - 1
    assert cal['working_days']['firm'] == cal['working_days']['TS']
    assert {h['name']: h['half_day'] for h in cal['holidays']} == {'Fictional state day': False, 'Fictional half day': True}
    # The state holiday is a day off for people in that state only; a half day is still a working day for logging time.
    from studioos.db import SessionLocal
    from studioos.time_rules import holiday_dates
    with SessionLocal() as db:
        assert days[0].isoformat() in holiday_dates(db, sid)
        assert days[0].isoformat() not in holiday_dates(db, team['manager_id'])
        assert days[1].isoformat() not in holiday_dates(db, sid)

    save(admin, admin, 'staff_salary_set', {'user_id': sid, 'monthly_salary_paise': 4_160_000, 'effective_from': '2020-01-01'},
         url='/api/time/propose')
    before = admin.get(f'/api/people/{sid}').json()['cost']
    assert propose(team['manager'], 'people_leave_policy_set', {'year': YEAR, 'types': []}).status_code == 400
    save(admin, admin, 'people_leave_policy_set', {'year': YEAR, 'types': [{'name': 'Fictional leave', 'yearly_days': 12, 'carry_forward_max': 6}]})
    after = admin.get(f'/api/people/{sid}').json()['cost']
    assert after['leave_policy_set'] is True and after['paid_leave_days'] == 12
    assert after['productive_hours_a_month'] < before['productive_hours_a_month']
    assert after['cost_per_productive_hour_paise'] > before['cost_per_productive_hour_paise']
    expected_minutes = core.productive_month_minutes(working_days=after['working_days'], leave_days=12, daily_minutes=after['daily_minutes'])
    assert after['cost_per_productive_hour_paise'] == core.cost_per_productive_hour(4_160_000, expected_minutes)
    assert after['hourly_cost_paise'] == 20_000                       # the 208-hour cost stays as built, beside the new one
    assert admin.get(f'/api/people/calendar?year={YEAR}').json()['leave_policy'][0]['carry_forward_max'] == 6


def test_people_changes_are_never_undone_by_hiding(admin):
    from studioos.ticket_reversal import TIME_UNDO_BLOCKED
    from studioos.people_rules import PEOPLE_TYPES
    assert PEOPLE_TYPES <= TIME_UNDO_BLOCKED


def test_v89_upgraded_schema_matches_fresh_schema(tmp_path):
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    upgraded = create_engine(f'sqlite:///{tmp_path / "upgraded.db"}')
    try:
        Base.metadata.create_all(fresh)
        apply_migrations(upgraded)
        # Make the upgraded database look like v88: the new columns gone and the v89 marker not there.
        with upgraded.begin() as conn:
            conn.execute(text('ALTER TABLE work_holidays DROP COLUMN state'))
            conn.execute(text('ALTER TABLE work_holidays DROP COLUMN half_day'))
            conn.execute(text('ALTER TABLE staff_salaries DROP COLUMN reason'))
            conn.execute(text('DROP TABLE people_jobs'))
            conn.execute(text('DROP TABLE people_profiles'))
            conn.execute(text('DROP TABLE people_leave_policies'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 89'))
        apply_migrations(upgraded)
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
        assert LATEST_VERSION >= 89
        f, u = inspect(fresh), inspect(upgraded)
        for table in ('work_holidays', 'staff_salaries', 'people_jobs', 'people_profiles', 'people_leave_policies'):
            assert {c['name'] for c in f.get_columns(table)} == {c['name'] for c in u.get_columns(table)}, table
    finally:
        fresh.dispose()
        upgraded.dispose()


def test_team_creation_requires_admin_ticket_and_keeps_departments(admin, team):
    kind = 'people_team_create'
    data = {'name': 'Concept Studio', 'lead_id': team['manager_id'], 'member_ids': [team['site_id']]}
    assert propose(team['manager'], kind, data).status_code == 400
    assert propose(team['site'], kind, data).status_code == 403
    draft = propose(admin, kind, data)
    assert draft.status_code == 200, draft.text
    assert admin.get('/api/people').json()['teams'] == []
    result = write(admin, 'post', f"/api/tickets/{draft.json()['ticket_id']}/approve-and-save",
                   {'confirmed': [], 'note': 'Fictional team'})
    assert result.status_code == 200, result.text
    saved = team['manager'].get('/api/people').json()['teams'][0]
    assert saved['name'] == data['name'] and saved['lead_id'] == data['lead_id']
    assert set(saved['member_ids']) == {team['site_id'], team['manager_id']}
    assert propose(admin, kind, dict(data, name=' concept  STUDIO ')).status_code == 400
    assert propose(admin, kind, dict(data, name='Design')).status_code == 400
    assert propose(admin, kind, dict(data, name='Other', member_ids=[999999])).status_code == 400
    save(admin, admin, kind, dict(data, name='Site review'))
    assert len(admin.get('/api/people').json()['teams']) == 2
    own = team['site'].get('/api/people').json()
    assert own['teams'] == [] and own['people'][0]['department'] == 'Execution'
    assert 'work' not in own['people'][0]
    assert 'work' not in team['site'].get('/api/people?include_work=true').json()['people'][0]
    roster = admin.get('/api/people?include_work=true').json()['people']
    person = next(p for p in roster if p['id'] == team['site_id'])
    assert person['work'] == admin.get(f"/api/people/{person['id']}").json()['work']


def test_people_team_upgrade_matches_fresh(tmp_path):
    fresh = create_engine(f'sqlite:///{tmp_path / "new.db"}')
    upgraded = create_engine(f'sqlite:///{tmp_path / "old.db"}')
    for engine in (fresh, upgraded):
        Base.metadata.create_all(engine)
        apply_migrations(engine)
    with upgraded.begin() as conn:
        conn.execute(text('DROP TABLE people_team_members'))
        conn.execute(text('DROP TABLE people_teams'))
        conn.execute(text('DELETE FROM schema_migrations WHERE version >= 113'))
    apply_migrations(upgraded)
    for table in ('people_teams', 'people_team_members'):
        for method in ('get_columns', 'get_foreign_keys', 'get_unique_constraints', 'get_pk_constraint'):
            assert str(getattr(inspect(fresh), method)(table)) == str(getattr(inspect(upgraded), method)(table))
