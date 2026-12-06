"""Phone audit F6: sending a task for review again replaces the earlier open request. Fictional data only."""
import pytest

from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for

REPLACED = 'Replaced by a newer submission for review.'


def _review_task(admin):
    architect_id = add_user(admin, 'fictional.f6.architect', 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F6 Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [architect_id]}).is_success
    return approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional roof plan', 'assignee': 'fictional.f6.architect',
    }).json()['id']


def _submit(architect, task, label):
    response = write(architect, 'post', f'/api/tasks/{task}/submit-review', {
        'links': [f'https://example.test/fictional-plan-{label}'], 'note': f'Fictional submission {label}',
    })
    assert response.status_code == 200, response.text
    return response.json()['ticket_id']


def _item(admin, ticket):
    return admin.get(f'/api/tickets/{ticket}').json()['items'][0]


@pytest.mark.parametrize('first_state', ['returned', 'pending'])
def test_a_new_submission_closes_the_earlier_open_request(admin, first_state):
    task = _review_task(admin)
    with client_for('fictional.f6.architect') as architect:
        first = _submit(architect, task, 'one')
        if first_state == 'returned':
            returned = write(admin, 'post', f'/api/tickets/items/{_item(admin, first)["id"]}/return',
                             {'note': 'Move the stair'})
            assert returned.status_code == 200, returned.text
        second = _submit(architect, task, 'two')

    assert second != first
    old = admin.get(f'/api/tickets/{first}').json()
    assert old['items'][0]['status'] == 'rejected'
    assert old['items'][0]['note'] == REPLACED
    assert old['can_approve'] is False
    assert old['state'] == 'decided'
    assert admin.get(f'/api/tickets/{first}').json()['status'] == 'rejected'
    assert _item(admin, second)['status'] == 'pending'


def test_the_owner_approves_only_the_newest_submission(admin):
    task = _review_task(admin)
    with client_for('fictional.f6.architect') as architect:
        first = _submit(architect, task, 'one')
        second = _submit(architect, task, 'two')
    newest = admin.get(f'/api/tickets/{second}').json()
    fingerprints = {i['id']: i['review_fingerprint'] for i in newest['items']}
    saved = write(admin, 'post', f'/api/tickets/{second}/approve-and-save', {
        'confirmed': [], 'review_fingerprints': fingerprints, 'note': 'Fictional F6 approval',
    })
    assert saved.status_code == 200, saved.text
    assert admin.get(f'/api/tickets/{first}').json()['items'][0]['status'] == 'rejected'


def test_an_approved_and_saved_submission_is_not_changed(admin):
    task = _review_task(admin)
    with client_for('fictional.f6.architect') as architect:
        first = _submit(architect, task, 'one')
    fingerprints = {i['id']: i['review_fingerprint'] for i in admin.get(f'/api/tickets/{first}').json()['items']}
    saved = write(admin, 'post', f'/api/tickets/{first}/approve-and-save', {
        'confirmed': [], 'review_fingerprints': fingerprints, 'note': 'Fictional F6 approval',
    })
    assert saved.status_code == 200, saved.text
    with client_for('fictional.f6.architect') as architect:
        _submit(architect, task, 'two')
    kept = admin.get(f'/api/tickets/{first}').json()
    assert kept['status'] == 'committed'
    assert kept['items'][0]['status'] == 'approved'
