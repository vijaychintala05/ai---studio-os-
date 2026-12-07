"""Phone audit F12: My Work shows the assignee's name under Responsible, not the username. Fictional data only."""
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def test_responsible_shows_display_name_not_username(admin):
    add_user(admin, 'fictional.f12.arch', 'architect')
    arch_id = [u['id'] for u in admin.get('/api/users').json() if u['username'] == 'fictional.f12.arch'][0]
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F12 Villa'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [arch_id]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional F12 drawing', 'assignee': 'fictional.f12.arch',
        'due_date': '2026-01-01',
    }).json()['id']
    with client_for('fictional.f12.arch') as arch:
        body = arch.get('/api/my-work?section=assigned&period=all').json()
    item = next(i for i in body['items'] if i['id'] == f'task:{task}')
    assert item['responsible_person'] == 'Fictional F12 Arch'
