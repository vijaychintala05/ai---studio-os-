"""Section B, defect 23: a bare 'Add task:' makes no draft; chat asks for the task first. Fictional data only."""
from studioos.db import ApprovalTicketItem, SessionLocal
from tests.conftest import write


def test_bare_add_task_makes_no_draft_and_asks_what_the_task_is(client, admin):
    r = write(client, 'post', '/api/chat', {'message': 'Add task:'})
    assert r.status_code == 200, r.text
    assert 'What is the task?' in r.json()['reply'], r.json()['reply']
    with SessionLocal() as db:
        assert db.query(ApprovalTicketItem).count() == 0, 'a draft with no task name was created'
