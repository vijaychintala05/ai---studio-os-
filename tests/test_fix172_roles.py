"""Found by using StudioOS: accounts could not finish a task given to them, and a person's role could not be changed."""
from sqlalchemy import select

from studioos.db import Audit, LoginSession, SessionLocal, Task, User
from tests.conftest import write
from tests.test_fix172_work import _project, _task
from tests.test_people_phase1 import staff


def test_accounts_can_move_only_a_task_given_to_them(admin):
    pid = _project()
    books, _ = staff(admin, 'fict.books', 'accounts')
    mine, other = _task(pid, 'Fictional GST papers', assignee='fict.books'), _task(pid, 'Fictional drawing')
    moved = write(books, 'post', f'/api/tasks/{mine}/transition', {'status': 'done'})
    assert moved.status_code == 200, moved.text
    if not moved.json()['applied']:                                          # it still goes through a second person
        assert write(admin, 'post', f"/api/tickets/{moved.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    refused = write(books, 'post', f'/api/tasks/{other}/transition', {'status': 'done'})
    assert refused.status_code == 403 and 'given to' in refused.json()['detail']
    with SessionLocal() as db:
        assert (db.get(Task, mine).status, db.get(Task, other).status) == ('done', 'open')


def test_a_viewer_still_cannot_move_a_task_given_to_them(admin):
    pid = _project()
    viewer, _ = staff(admin, 'fict.view', 'viewer')
    tid = _task(pid, assignee='fict.view')
    assert write(viewer, 'post', f'/api/tasks/{tid}/transition', {'status': 'done'}).status_code == 403


def test_only_the_owner_changes_a_role_and_the_person_signs_in_again(admin):
    boss, boss_id = staff(admin, 'fict.boss', 'manager')
    site, site_id = staff(admin, 'fict.site', 'site_engineer')
    url, body = f'/api/users/{site_id}/role', {'role': 'architect', 'reason': 'Now draws full time'}
    assert write(boss, 'patch', url, body).status_code == 403
    assert write(site, 'patch', url, body).status_code == 403
    assert write(admin, 'patch', url, {**body, 'role': 'admin'}).status_code == 403
    assert write(admin, 'patch', url, {**body, 'role': 'chief'}).status_code == 400
    assert write(admin, 'patch', url, {**body, 'reason': 'x'}).status_code == 422
    done = write(admin, 'patch', url, body)
    assert done.status_code == 200 and done.json()['role'] == 'architect', done.text
    assert write(admin, 'patch', url, body).status_code == 409
    assert site.get('/api/auth/me').status_code == 401                       # the old role stops at once
    with SessionLocal() as db:
        assert db.get(User, site_id).role == 'architect' and db.get(User, boss_id).role == 'manager'
        assert not db.scalar(select(LoginSession).where(LoginSession.user_id == site_id))
        note = db.scalar(select(Audit.description).where(Audit.action == 'role'))
        assert note == 'Role of fict.site changed from site_engineer to architect: Now draws full time'


def test_the_owner_account_keeps_its_role(admin):
    with SessionLocal() as db:
        owner = db.scalar(select(User.id).where(User.role == 'admin'))
    assert write(admin, 'patch', f'/api/users/{owner}/role', {'role': 'viewer', 'reason': 'Fictional try'}).status_code in (403, 409)
