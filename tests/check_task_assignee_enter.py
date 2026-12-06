"""F1 regression: Enter in the task owner box must not save or close the task form.

Fictional users, project and tasks only. Runs the real app in-process through the
Screen harness, as a phone-sized manager at 360 px and 390 px.
"""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import approved_form, write
from .test_v0100_one_graph import client_for

PASSWORD = 'Fixture-Strong-Moss7!Keystone'
SHARED_NAME = 'Aster Vale'  # two accounts with this display name, so the picker uses usernames
MANAGER = 'fictional.enter.manager'
PROJECT = 'Fictional Atrium'


def _setup(admin):
    ids = {}
    for username, role, display in (
        ('aster.one', 'architect', SHARED_NAME),
        ('aster.two', 'architect', SHARED_NAME),
        (MANAGER, 'manager', 'Fictional Enter Manager'),
    ):
        r = write(admin, 'post', '/api/users', {
            'username': username, 'display_name': display, 'role': role, 'password': PASSWORD,
        })
        assert r.status_code == 200, r.text
        ids[username] = r.json()['id']
    project = approved_form(admin, 'post', '/api/projects', {'name': PROJECT}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': list(ids.values())}).is_success
    return project


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


def _task_rows(client):
    body = client.get('/api/tasks').json()
    return body if isinstance(body, list) else body.get('items', body.get('tasks', []))


def _track_writes(page):
    writes = []

    def record(request):
        path = request.url.split('?')[0].split('://', 1)[-1].split('/', 1)[-1]
        if request.method in ('POST', 'PATCH') and path.startswith('api/tasks'):
            writes.append((request.method, '/' + path))
    page.on('request', record)
    return writes


def _open_new_task(screen):
    screen.open_view('tasks')
    screen.page.get_by_role('button', name='New task').first.tap()
    dialog = screen.page.locator('#entryDialog[open]')
    expect(dialog).to_be_visible()
    return dialog


@pytest.mark.parametrize('width', [360, 390])
@pytest.mark.parametrize('owner', ['aster.one', 'aster.two'])
def test_enter_in_owner_box_does_not_save_and_save_creates_one_task(admin, browser, width, owner):  # noqa: F811
    project = _setup(admin)
    title = f'Fictional Enter probe {owner} {width}'
    with client_for(MANAGER) as manager, browser.new_context(**_phone(width)) as context:
        screen = Screen(context, manager)
        page = screen.page
        writes = _track_writes(page)
        dialog = _open_new_task(screen)
        before = len(_task_rows(manager))
        dialog.locator('#f-title').fill(title)
        dialog.locator('#tpProject').select_option(str(project))
        owner_box = dialog.locator('#tpAssignee')

        # 1. Type the username and press Enter: nothing is saved, nothing is cleared.
        owner_box.fill(owner)
        owner_box.press('Enter')
        page.wait_for_timeout(1000)
        assert writes == []
        expect(dialog).to_be_visible()
        expect(dialog.locator('#f-title')).to_have_value(title)
        expect(owner_box).to_have_value(owner)
        assert len(_task_rows(manager)) == before

        # 2. Highlight a suggestion with the arrow key and press Enter: still nothing saved.
        owner_box.fill(owner[:6])
        owner_box.press('ArrowDown')
        owner_box.press('Enter')
        page.wait_for_timeout(1000)
        assert writes == []
        expect(dialog).to_be_visible()
        expect(dialog.locator('#f-title')).to_have_value(title)
        # Headless Chromium does not open the suggestion list for ArrowDown, so the box may keep the
        # typed text. A browser that does open it fills in one of the two real usernames.
        assert owner_box.input_value() in ('aster.', 'aster.one', 'aster.two')
        assert len(_task_rows(manager)) == before

        # 3. Put the intended owner back, Tab to Save task, and activate it with Space.
        owner_box.fill(owner)
        for _ in range(80):
            page.keyboard.press('Tab')
            if page.evaluate('() => document.activeElement && document.activeElement.id') == 'saveEntry':
                break
        assert page.evaluate('() => document.activeElement && document.activeElement.id') == 'saveEntry'
        with page.expect_response(lambda r: r.request.method == 'POST' and r.url.split('?')[0].endswith('/api/tasks')):
            page.keyboard.press(' ')
        expect(dialog).to_be_hidden()
        assert writes == [('POST', '/api/tasks')]
        rows = [t for t in _task_rows(manager) if t['title'] == title]
        assert len(rows) == 1
        assert rows[0]['assignee'] == owner
        assert len(_task_rows(manager)) == before + 1
        assert not screen.errors


@pytest.mark.parametrize('width', [360, 390])
def test_enter_in_owner_box_keeps_editing_an_existing_task(admin, browser, width):  # noqa: F811
    project = _setup(admin)
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional existing drawing', 'assignee': 'aster.one',
    }).json()
    with client_for(MANAGER) as manager, browser.new_context(**_phone(width)) as context:
        screen = Screen(context, manager)
        page = screen.page
        writes = _track_writes(page)
        screen.open_view('tasks')
        page.get_by_text('Fictional existing drawing', exact=True).first.tap()
        page.locator('#senseDrawer').get_by_role('button', name='Edit task').tap()
        dialog = page.locator('#entryDialog[open]')
        expect(dialog).to_be_visible()
        owner_box = dialog.locator('#tpAssignee')
        owner_box.fill('aster.two')
        owner_box.press('Enter')
        page.wait_for_timeout(1000)
        assert writes == []
        expect(dialog).to_be_visible()
        expect(owner_box).to_have_value('aster.two')

        with page.expect_response(lambda r: r.request.method == 'PATCH' and r.url.split('?')[0].endswith(f'/api/tasks/{task["id"]}')) as saved:
            dialog.get_by_role('button', name='Save changes').tap()
        assert saved.value.ok, saved.value.text()
        assert writes == [('PATCH', f'/api/tasks/{task["id"]}')]
        assert saved.value.json().get('ticket_id')
        assert not screen.errors
