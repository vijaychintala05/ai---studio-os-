"""The weekly review counts attendance and hours from People and My time, where they are kept. It used to read only the older
records, which nobody can add to any more, so it said 0 days and 0 hours for everybody. Fictional data."""
import datetime as dt

from studioos.db import SessionLocal, User
from studioos.improve_wiring import _week_from_people
from studioos.time_models import TimeEntry
from tests.conftest import write
from tests.test_v0100_one_graph import add_user, install


def _log(person, day, minutes, status):
    with SessionLocal() as db:
        db.add(TimeEntry(user_id=person, activity='Fictional site visit', work_date=day, minutes=minutes, status=status))
        db.commit()


def test_the_weekly_review_counts_logged_time_and_attendance(admin):
    install(admin, 'people')
    install(admin, 'work')
    asha = add_user(admin, 'asha.rao', 'site_engineer')
    _log(asha, '2026-11-10', 120, 'approved')
    _log(asha, '2026-11-11', 90, 'submitted')
    _log(asha, '2026-11-12', 60, 'rejected')
    _log(asha, '2026-11-17', 60, 'approved')              # the week after
    r = write(admin, 'post', '/api/improve/review-draft', {'employee_id': asha, 'week_start': '2026-11-10'})
    assert r.status_code == 200, r.text
    numbers = r.json()['facts']['numbers']
    assert numbers['hours'] == '3.50' and numbers['timesheet_entries'] == 2
    assert numbers['attendance_days'] == 2 and 'Present 2' in r.json()['facts']['text']


def test_an_older_record_counts_only_for_a_day_people_knows_nothing_about(admin):
    asha = add_user(admin, 'asha.rao', 'site_engineer')
    _log(asha, '2026-11-10', 60, 'approved')
    old = [{'data': {'employee': asha, 'attendance_date': day, 'attendance_status': 'Site visit'}} for day in ('2026-11-10', '2026-11-11')]
    with SessionLocal() as db:
        days, hours = _week_from_people(db, db.get(User, asha), dt.date(2026, 11, 9), old, [])
    assert [(d['data']['attendance_date'], d['data']['attendance_status']) for d in days] == [
        ('2026-11-10', 'Present'), ('2026-11-11', 'Site visit')]
    assert [h['data']['hours'] for h in hours] == ['1.00']
