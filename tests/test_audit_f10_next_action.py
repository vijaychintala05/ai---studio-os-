"""Phone audit F10: My Work tells an architect where to start, not a bare "Start". Fictional data only."""
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def test_open_task_next_action_says_where_to_start(admin):
    add_user(admin, 'fictional.f10.arch', 'architect')
    arch_id = [u['id'] for u in admin.get('/api/users').json() if u['username'] == 'fictional.f10.arch'][0]
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F10 Villa'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [arch_id]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional F10 drawing', 'assignee': 'fictional.f10.arch',
        'due_date': '2026-01-01',
    }).json()['id']
    with client_for('fictional.f10.arch') as arch:
        body = arch.get('/api/my-work?section=assigned&period=all').json()
    item = next(i for i in body['items'] if i['id'] == f'task:{task}')
    assert item['next_action'] == 'Open the task and mark it In progress'
