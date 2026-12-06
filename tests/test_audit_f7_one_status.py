"""Phone audit F7: one request status on every screen, and Home lists the person's returns and approvals. Fictional data only."""
from .conftest import write
from .test_v0100_one_graph import add_user, client_for


def _my_requests(client):
    home = client.get('/api/home').json()
    widget = next(w for w in home['widgets'] if w['key'] == 'my_requests')
    return {int(r['label'].split()[0].lstrip('#')): r for r in widget['rows']}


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
