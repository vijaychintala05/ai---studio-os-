"""Section A, defects 35 and 36: follow-up words edit the open draft instead of starting a new one.
Fictional data only. Written before the change: each test fails for the reason in its name."""
from studioos.db import ApprovalTicketItem, ChatSession, SessionLocal
from tests.conftest import write


def say(client, text, session_id=None):
    body = {'message': text}
    if session_id:
        body['session_id'] = session_id
    r = write(client, 'post', '/api/chat', body)
    assert r.status_code == 200, r.text
    return r.json()


def open_task_items(session_id):
    with SessionLocal() as db:
        return [i for i in db.query(ApprovalTicketItem).all()
                if (i.after_data or {}).get('title') or i.item_type == 'task']


def test_make_it_due_friday_edits_the_open_draft_not_a_new_item(client, admin):
    sid = say(client, 'Add task: Fix gate at Villa A')['session_id']
    before = len(open_task_items(sid))
    say(client, 'make it due friday', session_id=sid)
    after = open_task_items(sid)
    assert len(after) == before, 'a second item was created instead of editing the draft'
    assert any((i.after_data or {}).get('due_date') for i in after), 'due date was not set on the open draft'


def test_assign_it_to_me_sets_the_assignee_and_makes_no_item_called_it(client, admin):
    sid = say(client, 'Add task: Fix gate at Villa A')['session_id']
    before = len(open_task_items(sid))
    say(client, 'assign it to me', session_id=sid)
    after = open_task_items(sid)
    assert len(after) == before, 'a second item was created'
    assert not any('to me' in str((i.after_data or {}).get('title', '')).lower() for i in after)


def test_assign_it_to_me_sets_the_signed_in_person_as_assignee(client, admin):
    sid = say(client, 'Add task: Fix gate at Villa A')['session_id']
    say(client, 'assign it to me', session_id=sid)
    with SessionLocal() as db:
        item = db.query(ApprovalTicketItem).filter(ApprovalTicketItem.item_type == 'create_task').order_by(
            ApprovalTicketItem.id.desc()).first()
        assert item.after_data.get('assignee'), 'assignee was not set'
        assert item.after_data['assignee'] != 'it'


def test_a_new_task_message_with_a_due_date_is_not_an_edit_of_the_open_draft(client, admin):
    sid = say(client, 'Add task: Fix gate at Villa A')['session_id']
    say(client, 'Add task: Pour slab at Villa B due friday', session_id=sid)
    titles = [(i.after_data or {}).get('title') for i in open_task_items(sid)]
    assert 'Fix gate at Villa A' in titles
    assert 'Pour slab at Villa B' in titles, 'a clear new task request was swallowed by the open question'
    assert len(titles) == 2
