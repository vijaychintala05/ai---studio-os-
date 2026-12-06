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
