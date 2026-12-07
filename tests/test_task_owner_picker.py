"""Task owner choices and their approved My Work assignments, using fictional users."""
from pathlib import Path
import shutil
import subprocess

import pytest

from .conftest import approved_form, write
from .test_v0100_one_graph import client_for


@pytest.mark.skipif(shutil.which('node') is None, reason='Node is not installed')
def test_task_owner_picker_values():
    subprocess.run(['node', Path(__file__).with_name('check_task_owner_picker.cjs')], check=True)


def test_approved_owner_selection_and_reassignment(admin):
    usernames = ['aster.one', 'aster.two']
    ids = []
    for username in usernames:
        r = write(admin, 'post', '/api/users', {
            'username': username, 'display_name': 'Aster Vale', 'role': 'architect',
            'password': 'Fixture-Strong-Moss7!Keystone',
        })
        assert r.status_code == 200, r.text
        ids.append(r.json()['id'])
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Atrium'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': ids}).status_code == 200
    members = admin.get(f'/api/tasks/form-options?project_id={pid}').json()['project_context']['members']
    assert {p['username'] for p in members if p['display_name'] == 'Aster Vale'} == set(usernames)
    saved = approved_form(admin, 'post', '/api/tasks', {
        'title': 'Fictional drawing', 'project_id': pid, 'assignee': usernames[0],
    }).json()
    task_id = saved['id']
    for i, owner in enumerate(usernames):
        if i:
            change = write(admin, 'patch', f'/api/tasks/{task_id}', {'assignee': owner})
            assert change.status_code == 200, change.text
            ticket = change.json()['ticket_id']
            result = write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save', {
                'confirmed': ['duplicate', 'amount'], 'note': 'Reviewed fictional reassignment',
            })
            assert result.status_code == 200, result.text
        for username in usernames:
            with client_for(username) as architect:
                response = architect.get('/api/my-work?section=assigned&period=all')
                assert response.status_code == 200, response.text
                assigned = {item['id'] for item in response.json()['items']}
                assert (f'task:{task_id}' in assigned) == (username == owner)
