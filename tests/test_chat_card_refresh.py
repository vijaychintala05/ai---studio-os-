"""A record card in the chat follows the record: after a change is approved it shows today's data, not a stale copy."""
import json

from .conftest import write
from .test_v090_app import chat, project
from .test_v092_app import task
from .test_v0100_one_graph import add_user, client_for


def progress_cell(cards):
    return json.dumps(cards)


def shown(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    project(admin)
    task(admin, 'Bathroom tiling')
    return chat(admin, 'show tasks')


def change_and_approve(admin, sid=''):
    draft = chat(admin, 'Tiling at Mehta Villa is 60% done.', sid)
    assert write(admin, 'post', f"/api/tickets/{draft['ticket_id']}/approve-and-save").status_code == 200


def test_after_an_approved_change_history_shows_the_new_data_not_an_error(admin, monkeypatch):
    first = shown(admin, monkeypatch)
    assert 'progress: 0' in first['reply']
    change_and_approve(admin)
    history = admin.get(f"/api/chat/history/{first['session_id']}").json()
    card = next(m for m in history['messages'] if m.get('record_cards'))
    assert 'progress: 60' in card['content'] and card['refreshed'] is True
    assert 'no longer available' not in json.dumps(history['messages'])
    assert '60' in progress_cell(card['record_cards'])


def test_refresh_endpoint_returns_todays_cards_with_working_buttons(admin, monkeypatch):
    first = shown(admin, monkeypatch)
    sid, message_id = first['session_id'], first['message_id']
    quiet = write(admin, 'post', '/api/chat/refresh-cards', {'session_id': sid}).json()['messages'][0]
    assert quiet['id'] == message_id and quiet['refreshed'] is False and 'progress: 0' in quiet['reply']
    change_and_approve(admin)
    fresh = write(admin, 'post', '/api/chat/refresh-cards', {'session_id': sid}).json()['messages'][0]
    assert fresh['id'] == message_id and fresh['refreshed'] is True
    assert 'progress: 60' in fresh['reply'] and fresh['record_cards'] and fresh['record_summary']
    buttons = [n for n in fresh['record_cards'][0]['component']['children'] if n.get('type') == 'Button']
    assert {b['action'] for b in buttons} == {'complete', 'due_date', 'reassign', 'comment'}
    token = next(b for b in buttons if b['action'] == 'complete')
    used = write(admin, 'post', '/api/chat/card-action', {'token': token['token'], 'card_id': message_id, 'action': 'complete'})
    assert used.status_code == 200 and used.json()['preview']['items'][0]['after']['status'] == 'done'


def test_a_finished_task_card_has_no_buttons_after_refresh(admin, monkeypatch):
    first = shown(admin, monkeypatch)
    draft = chat(admin, 'Tiling at Mehta Villa is 100% done.')
    assert write(admin, 'post', f"/api/tickets/{draft['ticket_id']}/approve-and-save").status_code == 200
    fresh = write(admin, 'post', '/api/chat/refresh-cards', {'session_id': first['session_id']}).json()['messages'][0]
    nodes = fresh['record_cards'][0]['component']['children']
    assert not [n for n in nodes if n.get('type') == 'Button' and n['action'] != 'comment']


def test_refresh_is_private_off_by_the_switch_and_rechecks_access(admin, monkeypatch):
    first = shown(admin, monkeypatch)
    sid = first['session_id']
    add_user(admin, 'fictional.other.staff', 'architect')
    with client_for('fictional.other.staff') as other:
        assert write(other, 'post', '/api/chat/refresh-cards', {'session_id': sid}).status_code == 404
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
    assert write(admin, 'post', '/api/chat/refresh-cards', {'session_id': sid}).json() == {'messages': []}
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    assert write(admin, 'post', '/api/chat/refresh-cards', {'session_id': 'x' * 200}).status_code == 422


def test_a_lookup_from_before_the_person_lost_access_is_not_refreshed(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    project(admin)
    task(admin, 'Bathroom tiling')
    pid = next(p['id'] for p in admin.get('/api/projects').json())
    staff = add_user(admin, 'fictional.card.staff', 'architect')
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [staff]}).status_code == 200
    with client_for('fictional.card.staff') as person:
        first = chat(person, 'show tasks')
        assert 'Bathroom tiling' in first['reply']
        assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': []}).status_code == 200
        fresh = write(person, 'post', '/api/chat/refresh-cards', {'session_id': first['session_id']}).json()['messages'][0]
        assert fresh['record_cards'] == [] and 'Bathroom tiling' not in json.dumps(fresh)


def test_finishing_the_last_open_task_says_so_in_plain_words(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    project(admin)
    task(admin, 'Bathroom tiling')
    from studioos.db import SessionLocal, Task

    with SessionLocal() as db:
        db.query(Task).update({'assignee': 'admin'})
        db.commit()
    asked = chat(admin, 'What tasks are open for me?')
    assert asked['record_cards']
    with SessionLocal() as db:
        db.query(Task).update({'status': 'done'})
        db.commit()
    fresh = write(admin, 'post', '/api/chat/refresh-cards', {'session_id': asked['session_id']}).json()['messages'][-1]
    assert fresh['record_cards'] == [] and 'Nothing matches this lookup any more' in fresh['reply']
    assert 'could not find matching records' not in fresh['reply']
    history = admin.get(f"/api/chat/history/{asked['session_id']}").json()['messages']
    assert any('Nothing matches this lookup any more' in m['content'] for m in history)
