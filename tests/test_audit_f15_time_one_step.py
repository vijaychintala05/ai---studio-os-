"""Phone audit F15: time saves in one step and a manager's decision needs no owner approval. Fictional data only."""
import datetime as dt

from .conftest import write
from .test_v0100_one_graph import add_user, client_for


def _weekday_in_the_past():
    day = dt.date.today() - dt.timedelta(days=3)
    while day.weekday() >= 5:   # Saturday and Sunday can be the weekly day off
        day -= dt.timedelta(days=1)
    return day.isoformat()


def _propose(client, kind, data):
    response = write(client, 'post', '/api/time/propose', {'kind': kind, 'data': data})
    assert response.status_code == 200, response.text
    return response.json()


def _entries(client):
    return client.get('/api/time/entries').json()


def test_own_time_and_a_managers_decision_save_in_one_step(admin):
    add_user(admin, 'fictional.f15.architect', 'architect')
    add_user(admin, 'fictional.f15.manager', 'manager')
    with client_for('fictional.f15.architect') as architect, client_for('fictional.f15.manager') as manager:
        logged = _propose(architect, 'time_log', {'activity': 'Fictional site visit', 'work_date': _weekday_in_the_past(), 'minutes': 90})
        assert logged['direct_saved'] is True
        entry = next(e for e in _entries(architect) if e['activity'] == 'Fictional site visit')
        assert entry['status'] == 'draft'

        submitted = _propose(architect, 'time_submit', {'entry_id': entry['id']})
        assert submitted['direct_saved'] is True
        assert next(e for e in _entries(architect) if e['id'] == entry['id'])['status'] == 'submitted'

        sent_back = _propose(manager, 'time_send_back', {'entry_id': entry['id'], 'reason': 'Add the site name'})
        assert sent_back['direct_saved'] is True
        again = next(e for e in _entries(architect) if e['id'] == entry['id'])
        assert again['status'] == 'draft'
        assert again['decision_reason'] == 'Add the site name'
        work = architect.get('/api/my-work?section=assigned&period=all').json()['items']
        sent_back_item = next(i for i in work if i['id'] == f'timesheet:{entry["id"]}')
        assert 'sent back' in sent_back_item['title']
        assert 'Add the site name' in sent_back_item['impact']

        assert _propose(architect, 'time_submit', {'entry_id': entry['id']})['direct_saved'] is True
        approved = _propose(manager, 'time_approve', {'entry_id': entry['id']})
        assert approved['direct_saved'] is True
        assert next(e for e in _entries(architect) if e['id'] == entry['id'])['status'] == 'approved'


def test_the_architect_cannot_decide_on_their_own_time(admin):
    add_user(admin, 'fictional.f15.solo', 'architect')
    with client_for('fictional.f15.solo') as architect:
        _propose(architect, 'time_log', {'activity': 'Fictional solo work', 'work_date': _weekday_in_the_past(), 'minutes': 60})
        entry = next(e for e in _entries(architect) if e['activity'] == 'Fictional solo work')
        _propose(architect, 'time_submit', {'entry_id': entry['id']})
        response = write(architect, 'post', '/api/time/propose', {'kind': 'time_approve', 'data': {'entry_id': entry['id']}})
        assert response.status_code in (200, 400, 403)
        assert next(e for e in _entries(architect) if e['id'] == entry['id'])['status'] == 'submitted'


def test_retrying_time_submission_uses_one_ticket_for_the_same_draft(admin):
    logged = _propose(admin, 'time_log', {
        'activity': 'Fictional measuring', 'work_date': _weekday_in_the_past(), 'minutes': 18,
    })
    entry_id = logged['committed_records'][0]['id']
    first = _propose(admin, 'time_submit', {'entry_id': entry_id})
    retry = _propose(admin, 'time_submit', {'entry_id': entry_id})
    assert first['ticket_id'] == retry['ticket_id']
    assert retry['state'] == 'committed'
    _propose(admin, 'time_send_back', {'entry_id': entry_id, 'reason': 'Check the duration'})
    again = _propose(admin, 'time_submit', {'entry_id': entry_id})
    assert again['ticket_id'] != first['ticket_id']
    assert again['state'] == 'committed'


def test_old_time_submission_cannot_resubmit_a_returned_entry(admin):
    from studioos.db import SessionLocal, User
    from studioos.main import _manual_draft

    logged = _propose(admin, 'time_log', {
        'activity': 'Fictional site checks', 'work_date': _weekday_in_the_past(), 'minutes': 18,
    })
    entry_id = logged['committed_records'][0]['id']
    # Recreate a previously duplicated approval as it existed before request deduplication.
    with SessionLocal() as db:
        owner = db.get(User, _entries(admin)[0]['user_id'])
        stale = _manual_draft(db, owner, 'time_submit', {'entry_id': entry_id})['ticket_id']
    _propose(admin, 'time_submit', {'entry_id': entry_id})
    _propose(admin, 'time_send_back', {'entry_id': entry_id, 'reason': 'Check the drawing'})
    result = write(admin, 'post', f'/api/tickets/{stale}/approve-and-save')
    assert result.status_code == 422, result.text
    entry = next(item for item in _entries(admin) if item['id'] == entry_id)
    assert entry['status'] == 'draft'
    assert entry['decision_reason'] == 'Check the drawing'


def test_manual_time_request_key_replays_only_the_same_intent(admin):
    add_user(admin, 'fictional.m69.replay', 'architect')
    with client_for('fictional.m69.replay') as architect:
        payload = {'kind': 'time_log', 'request_key': 'form-' + 'a' * 32,
                   'data': {'activity': 'Fictional site visit', 'work_date': _weekday_in_the_past(), 'minutes': 90}}
        first = write(architect, 'post', '/api/time/propose', payload)
        replay = write(architect, 'post', '/api/time/propose', payload)
        assert first.is_success and replay.is_success
        assert first.json()['direct_saved'] and replay.json()['direct_saved']
        assert first.json()['ticket_id'] == replay.json()['ticket_id']
        changed = write(architect, 'post', '/api/time/propose', {**payload, 'data': {**payload['data'], 'minutes': 120}})
        assert changed.status_code == 409
        assert [e['minutes'] for e in _entries(architect)] == [90]
        new_entry = write(architect, 'post', '/api/time/propose', {**payload, 'request_key': 'form-' + 'b' * 32})
        assert new_entry.is_success and new_entry.json()['direct_saved']
        assert new_entry.json()['ticket_id'] != first.json()['ticket_id']
        assert [e['minutes'] for e in _entries(architect)] == [90, 90]


def test_concurrent_manual_time_retries_share_one_ticket(admin):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    add_user(admin, 'fictional.m69.concurrent', 'architect')
    payload = {'kind': 'time_log', 'request_key': 'form-' + 'c' * 32,
               'data': {'activity': 'Fictional site measurement', 'work_date': _weekday_in_the_past(), 'minutes': 45}}
    gate = Barrier(2)
    def attempt(client):
        gate.wait(timeout=10)
        return write(client, 'post', '/api/time/propose', payload)
    with client_for('fictional.m69.concurrent') as a, client_for('fictional.m69.concurrent') as b, ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt, client) for client in (a, b)]
        results = [f.result(timeout=30) for f in futures]
        assert all(r.is_success and r.json()['direct_saved'] for r in results), [r.text for r in results]
        assert len({r.json()['ticket_id'] for r in results}) == 1
        assert [e['minutes'] for e in _entries(a)] == [45]
