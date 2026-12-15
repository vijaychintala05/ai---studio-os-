"""Owner decision D2 (9 Dec 2026): leave_requests is the one place of record for leave.

New leave is saved there, the calendar and the workload read it, and older work_leave rows keep counting until they are
cancelled (retire, never delete). Fictional data only.
"""
from sqlalchemy import select

from studioos.db import SessionLocal
from studioos.time_models import WorkLeave
from studioos.time_rules import leave_dates
from studioos.work_mgmt_models import LeaveRequest
from tests.conftest import write
from tests.test_v018_time_app import propose, save, staff, team, workday  # noqa: F401  (team is a fixture)


def _requests(user_id):
    with SessionLocal() as db:
        return [(r.kind, r.from_date, r.status) for r in db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == user_id))]


def _counted(user_id):
    with SessionLocal() as db:
        return leave_dates(db, user_id)


def test_new_leave_is_saved_in_leave_requests_as_approved_and_counts(admin, team):
    day = workday(3)
    save(admin, team['site'], 'leave_record', {'user_id': team['site_id'], 'start_date': day, 'end_date': day, 'kind': 'sick'})
    assert _requests(team['site_id']) == [('sick', day, 'approved')]
    with SessionLocal() as db:
        assert db.scalar(select(WorkLeave.id)) is None            # nothing new in the old table
    assert day in _counted(team['site_id'])
    assert propose(team['site'], 'time_log', {'activity': 'Site visit', 'work_date': day, 'minutes': 60}).status_code == 400


def test_a_pending_work_hub_request_does_not_count_until_it_is_approved(admin, team):
    day = workday(4)
    made = write(team['site'], 'post', '/api/work-mgmt/leave', {'kind': 'holiday', 'from_date': day, 'to_date': day})
    assert made.status_code == 200, made.text
    assert day not in _counted(team['site_id'])
    lid = made.json()['leave']['id']
    assert write(admin, 'patch', f'/api/work-mgmt/leave/{lid}', {'status': 'approved'}).status_code == 200
    assert day in _counted(team['site_id'])


def test_every_kind_in_the_one_list_is_accepted_by_both_doors_and_others_are_refused(admin, team):
    day = workday(5)
    for kind in ('leave', 'sick', 'holiday', 'other'):
        assert write(team['site'], 'post', '/api/work-mgmt/leave', {'kind': kind, 'from_date': day, 'to_date': day}).status_code == 200
        assert propose(team['site'], 'leave_record', {'user_id': team['site_id'], 'start_date': day, 'end_date': day, 'kind': kind}).status_code == 200
    assert write(team['site'], 'post', '/api/work-mgmt/leave', {'kind': 'vacation', 'from_date': day, 'to_date': day}).status_code == 422
    assert propose(team['site'], 'leave_record', {'user_id': team['site_id'], 'start_date': day, 'end_date': day, 'kind': 'vacation'}).status_code == 400


def test_an_older_work_leave_row_still_counts_and_can_be_cancelled(admin, team):
    day = workday(6)
    with SessionLocal() as db:
        old = WorkLeave(user_id=team['site_id'], start_date=day, end_date=day, kind='leave')
        db.add(old); db.commit(); old_id = old.id
    assert day in _counted(team['site_id'])
    cal = team['site'].get('/api/time/calendar').json()['leave']
    assert [(l['id'], l['source']) for l in cal] == [(old_id, 'work_leave')]
    save(admin, team['site'], 'leave_cancel', {'leave_id': old_id})
    assert day not in _counted(team['site_id'])


def test_cancelling_new_leave_marks_it_cancelled_and_frees_the_day(admin, team):
    day = workday(2)
    save(admin, team['site'], 'leave_record', {'user_id': team['site_id'], 'start_date': day, 'end_date': day})
    cal = team['site'].get('/api/time/calendar').json()['leave']
    assert [l['source'] for l in cal] == ['leave_requests']
    save(admin, team['site'], 'leave_cancel', {'leave_id': cal[0]['id'], 'source': 'leave_requests'})
    assert _requests(team['site_id']) == [('leave', day, 'cancelled')]
    assert day not in _counted(team['site_id'])
    # a cancelled leave cannot be cancelled twice
    assert propose(team['site'], 'leave_cancel', {'leave_id': cal[0]['id'], 'source': 'leave_requests'}).status_code == 400


def test_someone_else_cannot_see_or_cancel_my_leave(admin, team):
    day = workday(2)
    save(admin, team['site'], 'leave_record', {'user_id': team['site_id'], 'start_date': day, 'end_date': day})
    assert team['manager'].get('/api/time/calendar').json()['leave'][0]['user_id'] == team['site_id']   # managers see the team
    other, _ = staff(admin, 'other.site.fict', 'site_engineer')
    try:
        assert other.get('/api/time/calendar').json()['leave'] == []
        lid = team['site'].get('/api/time/calendar').json()['leave'][0]['id']
        assert propose(other, 'leave_cancel', {'leave_id': lid, 'source': 'leave_requests'}).status_code in (400, 403)
    finally:
        other.close()


def test_a_second_cancellation_of_the_same_leave_is_refused_while_the_first_waits(admin, team):
    """Finding 17: only one cancellation request may wait for the same leave."""
    day = workday(5)
    save(admin, team['site'], 'leave_record', {'user_id': team['site_id'], 'start_date': day, 'end_date': day})
    lid = team['site'].get('/api/time/calendar').json()['leave'][0]['id']
    first = propose(team['site'], 'leave_cancel', {'leave_id': lid, 'source': 'leave_requests'})
    assert first.status_code == 200, first.text
    second = propose(team['site'], 'leave_cancel', {'leave_id': lid, 'source': 'leave_requests'})
    assert second.status_code == 400
    assert 'already' in second.text.lower()
    assert day in _counted(team['site_id'])                       # nothing changed until a decision
