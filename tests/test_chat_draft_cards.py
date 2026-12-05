"""Section B, defect 23: a bare 'Add task:' makes no draft; chat asks for the task first. Fictional data only."""
from studioos.db import ApprovalTicketItem, SessionLocal
from tests.conftest import write, approved_form


def test_bare_add_task_makes_no_draft_and_asks_what_the_task_is(client, admin):
    r = write(client, 'post', '/api/chat', {'message': 'Add task:'})
    assert r.status_code == 200, r.text
    assert 'What is the task?' in r.json()['reply'], r.json()['reply']
    with SessionLocal() as db:
        assert db.query(ApprovalTicketItem).count() == 0, 'a draft with no task name was created'


def test_an_unknown_project_name_is_not_replaced_by_a_similar_one(client, admin):
    from tests.conftest import approved_form
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Alpha Site', 'budget': '10000'})
    write(client, 'post', '/api/chat', {'message': 'Add task: Fix gate at Fictional Zeta Site'})
    with SessionLocal() as db:
        wrong = [i for i in db.query(ApprovalTicketItem).filter(ApprovalTicketItem.item_type == 'create_task').all()
                 if (i.after_data or {}).get('project') == 'Fictional Alpha Site']
        assert not wrong, 'the task was silently given a different project'


def test_a_personal_task_does_not_ask_for_a_project(client, admin):
    r = write(client, 'post', '/api/chat', {'message': 'Add personal task: renew my driving licence'})
    assert r.status_code == 200, r.text
    assert 'project' not in (r.json().get('questions') or []), r.json()


def test_card_field_labels_match_the_task_form(client, admin):
    from tests.conftest import approved_form
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Label Site', 'budget': '10000'})
    r = write(client, 'post', '/api/chat', {'message': 'Add task: Fix gate at Fictional Label Site'}).json()
    item = (r.get('preview') or {}).get('items', [{}])[0]
    labels = {f['key']: f['label'] for f in item.get('fields', [])}
    assert labels.get('title') == 'Task title', labels


def test_approve_is_off_while_a_required_detail_is_still_missing(client, admin):
    r = write(client, 'post', '/api/chat', {'message': 'Add task: Fix gate at Fictional Nowhere Site'})
    assert r.status_code == 200, r.text
    preview = r.json().get('preview') or {}
    assert preview.get('can_approve') is False, preview.get('can_approve')


def test_a_follow_up_answer_does_not_repeat_the_drafted_opening(client, admin):
    from tests.conftest import approved_form
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Repeat Site', 'budget': '10000'})
    first = write(client, 'post', '/api/chat', {'message': 'Add task: Fix gate'}).json()
    sid = first['session_id']
    second = write(client, 'post', '/api/chat', {'message': 'Fictional Repeat Site', 'session_id': sid}).json()
    assert "I've drafted this" not in second.get('reply', ''), second.get('reply')


def test_the_missing_title_is_a_tracked_question_and_the_answer_drafts_the_task(client, admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Untitled Site', 'budget': '10000'})
    assert p.status_code == 200, p.text
    first = write(client, 'post', '/api/chat', {'message': 'Add task:'}).json()
    assert first['pending'] is True and first.get('questions'), first
    sid = first['session_id']
    second = write(client, 'post', '/api/chat', {'message': 'Check the finishes', 'session_id': sid}).json()
    assert second['pending'] is True and 'project' in second['reply'].lower(), second
    write(client, 'post', '/api/chat', {'message': 'Fictional Untitled Site', 'session_id': sid})
    with SessionLocal() as db:
        item = db.query(ApprovalTicketItem).filter_by(item_type='create_task').one()
        assert item.after_data.get('title'), item.after_data
        assert item.status == 'pending'
