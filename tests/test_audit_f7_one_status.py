"""Phone audit F7: one request status on every screen, and Home lists the person's returns and approvals. Fictional data only."""
from .conftest import write
from .test_v0100_one_graph import add_user, client_for


def _my_requests(client):
    home = client.get('/api/home').json()
    widget = next(w for w in home['widgets'] if w['key'] == 'my_requests')
    return {int(r['label'].split('#')[1].split(':')[0]): r for r in widget['rows'] if r['label'].startswith('Change request #')}


def _submit(client, title):
    made = write(client, 'post', '/api/tasks', {'title': title, 'task_type': 'personal', 'priority': 'High', 'visibility': 'private'})
    assert made.status_code == 200, made.text
    return made.json()['ticket_id']


def test_home_lists_requests_with_the_same_status_as_the_request_list(admin):
    add_user(admin, 'fictional.f7.architect', 'architect')
    with client_for('fictional.f7.architect') as architect:
        waiting = _submit(architect, 'Fictional F7 waiting task')
        rejected = _submit(architect, 'Fictional F7 rejected task')
    item = admin.get(f'/api/tickets/{rejected}').json()['items'][0]
    assert write(admin, 'post', f"/api/tickets/items/{item['id']}/reject", {'reason': 'Not needed'}).is_success
    with client_for('fictional.f7.architect') as architect:
        rows = _my_requests(architect)
        listed = {t['id']: t for t in architect.get('/api/tickets').json()}
    assert rows[waiting]['status'] == 'Waiting for approval' and rows[waiting]['tone'] == 'warn'
    assert rows[rejected]['status'] == 'Rejected' and rows[rejected]['tone'] == 'critical'
    assert listed[waiting]['review_status'] in ('draft', 'in_review', 'pending')
    assert listed[rejected]['review_status'] == 'rejected'


def test_home_shows_approved_task_done_and_changes_requested(admin):
    add_user(admin, 'fictional.f7.done', 'architect')
    with client_for('fictional.f7.done') as architect:
        body = {'task_type': 'personal', 'priority': 'High', 'visibility': 'team'}
        ids = {}
        for name in ('done', 'back'):
            ticket = write(architect, 'post', '/api/tasks', {**body, 'title': f'Fictional F7 {name}'}).json()['ticket_id']
            assert write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save').is_success
            ids[name] = next(t['id'] for t in architect.get('/api/tasks').json() if t['title'] == f'Fictional F7 {name}')
            # Only work sent for review can be approved or sent back, so each task is submitted first.
            review = write(architect, 'post', f"/api/tasks/{ids[name]}/submit-review", {
                'links': [{'label': 'Review evidence', 'url': f'https://example.test/fictional-f7-{name}'}], 'note': 'Fictional'})
            assert review.is_success, review.text
            assert write(admin, 'post', f"/api/tickets/{review.json()['ticket_id']}/approve-and-save").is_success
    assert write(admin, 'post', f"/api/tasks/{ids['done']}/review-decision", {'decision': 'approve', 'note': 'Good'}).is_success
    sent_back = write(admin, 'post', f"/api/tasks/{ids['back']}/review-decision", {'decision': 'request_changes', 'note': 'Fix the scale'})
    assert sent_back.is_success
    if not sent_back.json().get('applied'):
        assert write(admin, 'post', f"/api/tickets/{sent_back.json()['ticket_id']}/approve-and-save").is_success
    with client_for('fictional.f7.done') as architect:
        widget = next(w for w in architect.get('/api/home').json()['widgets'] if w['key'] == 'my_requests')
    by_label = {r['label']: r for r in widget['rows']}
    assert by_label["Fictional F7 done"]['status'] == 'Approved, task done'
    assert by_label["Fictional F7 back"]['status'] == 'Changes requested'
