"""J9 and J10: reminders from the overdue answer, due dates from the due list, and an end-of-day recap. Fictional data."""
from .test_v0914_chart_of_accounts import approve, chat


def test_recap_says_what_was_saved_and_what_is_waiting(admin):
    assert approve(admin, chat(admin, 'Create a project called Fictional Recap House')).status_code == 200
    chat(admin, 'Create a project called Fictional Waiting House')
    text = chat(admin, 'recap my day')['reply']
    assert 'Saved today: 1' in text and 'Still waiting: 1' in text, text
    assert 'Fictional Recap House' in text and 'Fictional Waiting House' in text, text


def test_recap_with_nothing_done(admin):
    assert 'Nothing was saved today' in chat(admin, 'recap my day')['reply']


def test_a_task_due_date_can_be_changed_by_the_words_the_button_fills_in(admin):
    assert approve(admin, chat(admin, 'Create a project called Fictional Date House')).status_code == 200
    made = chat(admin, 'Create task: Order fictional tiles in Fictional Date House due today')
    assert approve(admin, made).status_code == 200, made['reply']
    listed = chat(admin, 'show tasks due today')
    buttons = [x for x in listed.get('links', []) if x.get('kind') == 'say']
    assert buttons and buttons[0]['label'].startswith('Change date'), listed
    reply = chat(admin, buttons[0]['text'] + '20 December 2027')
    items = (reply.get('preview') or {}).get('items') or []
    assert items and items[0]['item_type'] == 'update_task' and items[0]['after'].get('due_date') == '2027-12-20', reply['reply']


def test_recap_leaves_out_projects_the_person_can_no_longer_see(admin, monkeypatch):
    from studioos import chat_actions
    from studioos.db import SessionLocal, User

    assert approve(admin, chat(admin, 'Create a project called Fictional Hidden House')).status_code == 200
    made = chat(admin, 'Create task: Order fictional bricks in Fictional Hidden House due today')
    assert made.get('preview'), made['reply']
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == 'admin').one()
        assert 'fictional bricks' in chat_actions._recap(db, user)['text']
        monkeypatch.setattr(chat_actions, 'visible_project_ids', lambda db, user: set())
        assert 'fictional bricks' not in chat_actions._recap(db, user)['text']
