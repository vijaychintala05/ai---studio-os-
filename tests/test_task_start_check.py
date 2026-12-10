"""A task being started (in progress or in review) needs someone to do it and a due date. The check warns the approver on
the draft; it never blocks (the owner chose "warn, don't block" for budgets; the same style is used here). Fictional data."""
from sqlalchemy import select

from studioos.db import SessionLocal, Task
from studioos.ticket_intelligence import START_STATUSES, review_flags, start_check_flags
from tests.conftest import approved_form, write
from tests.test_v090_app import project


def _flags(data, kind='update_task'):
    with SessionLocal() as db:
        return review_flags(db, kind, data)


def test_the_statuses_that_count_as_started_are_one_list():
    assert START_STATUSES == ('in_progress', 'in_review')


def test_starting_a_task_without_someone_or_a_date_is_flagged(admin):
    project(admin)
    pid = next(p['id'] for p in admin.get('/api/projects').json())
    bare = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional shutters'}).json()['id']
    flags = _flags({'id': bare, 'status': 'in_progress'})
    assert any('assignee' in f for f in flags) and any('due date' in f for f in flags)
    assert not any('assignee' in f or 'due date' in f for f in _flags({'id': bare, 'status': 'blocked'}))   # not a start
    assert not any('assignee' in f for f in _flags({'id': bare, 'status': 'in_progress', 'assignee': 'Ravi', 'due_date': '2026-12-20'}))


def test_the_task_already_holds_what_the_change_does_not_say(admin):
    project(admin)
    pid = next(p['id'] for p in admin.get('/api/projects').json())
    full = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional doors', 'assignee': 'Ravi',
                                                       'due_date': '2026-12-20'}).json()['id']
    assert start_check_flags(None, {'id': full, 'status': 'in_progress'}, existing=Task(assignee='Ravi', due_date='2026-12-20')) == []
    assert _flags({'id': full, 'status': 'in_progress'}) == [] or not any(
        'assignee' in f or 'due date' in f for f in _flags({'id': full, 'status': 'in_progress'}))


def test_a_new_task_started_at_once_is_checked_and_a_personal_task_is_not(admin):
    assert any('assignee' in f for f in _flags({'title': 'Fictional new task', 'status': 'in_progress'}, 'create_task'))
    assert _flags({'title': 'My own reminder', 'status': 'in_progress', 'task_type': 'personal'}, 'create_task') == []


def test_the_warning_reaches_the_draft_and_does_not_block_approval(admin):
    project(admin)
    pid = next(p['id'] for p in admin.get('/api/projects').json())
    made = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional skirting'}).json()['id']
    r = write(admin, 'post', '/api/tickets/proposals', {'kind': 'update_task', 'data': {'id': made, 'status': 'in_progress'},
                                                        'evidence': 'Fictional site call'})
    assert r.status_code == 200, r.text
    ticket = admin.get(f"/api/tickets/{r.json()['ticket_id']}").json()
    flags = [f for item in ticket['items'] for f in item['flags']]
    assert any('assignee' in f for f in flags)
    saved = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    assert saved.status_code == 200, saved.text                      # a warning, never a block
    with SessionLocal() as db:
        assert db.scalar(select(Task.status).where(Task.id == made)) == 'in_progress'
