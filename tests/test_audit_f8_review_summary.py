"""Phone audit F8: a review request names the task and its file, not "Submitted from a form.". Fictional data only."""
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def test_review_request_names_the_task_and_file(admin):
    architect_id = add_user(admin, 'fictional.f8.architect', 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F8 Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [architect_id]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional F8 roof plan', 'assignee': 'fictional.f8.architect',
    }).json()['id']
    with client_for('fictional.f8.architect') as architect:
        response = write(architect, 'post', f'/api/tasks/{task}/submit-review', {
            'links': ['https://example.test/fictional-f8-plan'], 'note': 'Fictional F8 submission',
        })
        assert response.status_code == 200, response.text
        ticket = response.json()['ticket_id']
        summary = architect.get(f'/api/tickets/{ticket}').json()['summary']
    assert 'Fictional F8 roof plan' in summary
    assert 'Submitted from a form' not in summary
