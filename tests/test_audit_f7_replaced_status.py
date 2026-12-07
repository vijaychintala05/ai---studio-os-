"""Phone audit F7: a request replaced by a newer submission shows as Replaced, not Rejected. Fictional data only."""
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def test_replaced_request_reads_replaced_and_keeps_its_stored_status(admin):
    architect_id = add_user(admin, 'fictional.f7.architect', 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F7 Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [architect_id]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional F7 roof plan', 'assignee': 'fictional.f7.architect',
    }).json()['id']
    with client_for('fictional.f7.architect') as architect:
        first = write(architect, 'post', f'/api/tasks/{task}/submit-review', {
            'links': ['https://example.test/fictional-f7-one'], 'note': 'First'}).json()['ticket_id']
        second = write(architect, 'post', f'/api/tasks/{task}/submit-review', {
            'links': ['https://example.test/fictional-f7-two'], 'note': 'Second'}).json()['ticket_id']
        old = architect.get(f'/api/tickets/{first}').json()
        new = architect.get(f'/api/tickets/{second}').json()
    assert old['status'] == 'rejected'
    assert old['review_status'] == 'replaced'
    assert new['items'][0]['status'] == 'pending'
    assert new['review_status'] != 'replaced'
