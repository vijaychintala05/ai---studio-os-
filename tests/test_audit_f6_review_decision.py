"""Phone audit F6: an owner's Approve review finishes the review in one step. Fictional data only."""
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def _in_review_task(admin):
    architect_id = add_user(admin, 'fictional.f6d.architect', 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F6 Decision'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [architect_id]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional F6 decision plan', 'assignee': 'fictional.f6d.architect',
    }).json()['id']
    with client_for('fictional.f6d.architect') as architect:
        ticket = write(architect, 'post', f'/api/tasks/{task}/submit-review', {
            'links': ['https://example.test/fictional-f6d'], 'note': 'Fictional'}).json()['ticket_id']
    assert write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save').is_success
    return task


def test_owner_approve_review_completes_the_task_without_a_second_approval(admin):
    task = _in_review_task(admin)
    response = write(admin, 'post', f'/api/tasks/{task}/review-decision', {'decision': 'approve'})
    assert response.status_code == 200, response.text
    assert response.json()['applied'] is True
    assert admin.get(f'/api/tasks/{task}').json()['status'] == 'done'


def test_architect_approve_review_still_waits_for_an_approver(admin):
    task = _in_review_task(admin)
    with client_for('fictional.f6d.architect') as architect:
        response = write(architect, 'post', f'/api/tasks/{task}/review-decision', {'decision': 'approve'})
        assert response.status_code == 200, response.text
        assert response.json()['applied'] is False
        assert architect.get(f'/api/tasks/{task}').json()['status'] == 'in_review'
