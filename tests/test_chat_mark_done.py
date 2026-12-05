"""Section A, defect 39 (second half): 'mark <task> as done' drafts a status change to that task. Fictional data only."""
from studioos.db import ApprovalTicketItem, SessionLocal
from tests.conftest import write, approved_form


def send(client, message, session_id=None):
    body = {'message': message}
    if session_id:
        body['session_id'] = session_id
    r = write(client, 'post', '/api/chat', body)
    assert r.status_code == 200, r.text
    return r.json()


def fixture(admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Hinge Site', 'budget': '10000'}).json()['id']
    t = approved_form(admin, 'post', '/api/tasks', {'project_id': p, 'title': 'Buy hinges'}).json()['id']
    return p, t


def test_mark_task_as_done_drafts_a_done_update_for_that_task(client, admin):
    _, task_id = fixture(admin)
    r = send(client, 'mark Buy hinges as done')
    assert 'I can help create projects' not in r['reply'], r['reply']
    with SessionLocal() as db:
        items = db.query(ApprovalTicketItem).filter(ApprovalTicketItem.item_type == 'update_task').all()
        assert items, 'no update draft was made'
        assert items[-1].after_data.get('id') == task_id
        assert items[-1].after_data.get('status') == 'done'


def test_mark_done_with_two_matching_tasks_asks_which_one_and_changes_nothing(client, admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Two Hinge Site', 'budget': '10000'}).json()['id']
    for title in ('Buy hinges for gate', 'Buy hinges for door'):
        approved_form(admin, 'post', '/api/tasks', {'project_id': p, 'title': title})
    r = send(client, 'mark Buy hinges as done')
    assert 'Which task is done?' in r['reply'], r['reply']
    with SessionLocal() as db:
        assert not db.query(ApprovalTicketItem).filter(ApprovalTicketItem.item_type == 'update_task').count()
