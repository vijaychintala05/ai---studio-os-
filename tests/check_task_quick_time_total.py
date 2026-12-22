"""UX-M48: direct quick time saves refresh the still-open task drawer on phones."""
import pytest
from playwright.sync_api import expect
from sqlalchemy import select

from .check_screens_smoke import Screen, browser  # noqa: F401
from .conftest import approved_form, write
from .test_v0100_one_graph import client_for
from studioos.db import SessionLocal
from studioos.time_models import TimeEntry

PASSWORD = 'Fixture-Strong-Moss7!Keystone'
ARCHITECT = 'fictional.m48.architect'


@pytest.mark.parametrize('width', [360, 390])
@pytest.mark.parametrize('fail_refresh', [False, True])
def test_quick_time_save_updates_open_drawer_once(admin, browser, width, fail_refresh):
    user = write(admin, 'post', '/api/users', {
        'username': ARCHITECT, 'display_name': 'Fictional M48 Architect',
        'role': 'architect', 'password': PASSWORD,
    })
    assert user.status_code == 200, user.text
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional M48 Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [user.json()['id']]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': f'Fictional M48 drawing review {width}', 'assignee': ARCHITECT,
    }).json()

    with client_for(ARCHITECT) as architect, browser.new_context(
        viewport={'width': width, 'height': 844}, has_touch=True, is_mobile=True, service_workers='block'
    ) as context:
        screen = Screen(context, architect)
        page = screen.page
        refresh_state = {'saved': False, 'failed_read': False}
        page.on('response', lambda response: refresh_state.update(saved=True)
                if response.request.method == 'PATCH'
                and response.url.endswith(f'/api/tasks/{task["id"]}') and response.ok else None)
        if fail_refresh:
            def fail_post_save_read(route):
                if refresh_state['saved'] and route.request.method == 'GET' and not refresh_state['failed_read']:
                    refresh_state['failed_read'] = True
                    route.fulfill(status=503, content_type='application/json',
                                  body='{"detail":"Fictional follow-up read unavailable"}')
                else:
                    route.fallback()
            page.route(f'**/api/tasks/{task["id"]}', fail_post_save_read)
        screen.open_view('tasks')
        page.locator(f'[data-record-type="task"][data-record-id="{task["id"]}"]').tap()
        drawer = page.locator('#senseDrawer')
        expect(drawer.get_by_text('Time logged', exact=True)).to_be_visible()
        expect(drawer.get_by_text('0 min', exact=True)).to_be_visible()
        with page.expect_response(lambda response: response.request.method == 'PATCH'
                                 and response.url.endswith(f'/api/tasks/{task["id"]}')) as saved:
            drawer.get_by_role('button', name='+1 hr').tap()
        assert saved.value.ok, saved.value.text()
        assert saved.value.json().get('direct_saved') is True
        if fail_refresh:
            status = page.locator('#toasts .toast[role="status"]')
            expect(status.filter(has_text='Added 1 h to My time as a draft. The task total could not be refreshed')).to_be_visible()
            assert refresh_state['failed_read'] is True
            assert 'try again' not in status.inner_text().lower()
            expect(drawer.get_by_text('0 min', exact=True)).to_be_visible()
        else:
            expect(drawer.get_by_text('1 h', exact=True)).to_be_visible()
        expect(drawer).to_be_visible()
        with SessionLocal() as db:
            entries = db.scalars(select(TimeEntry).where(TimeEntry.task_id == task['id'])).all()
            assert len(entries) == 1
            assert entries[0].minutes == 60
        unexpected_errors = screen.errors - ({f'503 GET /api/tasks/{task["id"]}'} if fail_refresh else set())
        assert not unexpected_errors


@pytest.mark.parametrize('width', [360, 390])
def test_late_older_time_refresh_does_not_replace_newer_total(admin, browser, width):
    user = write(admin, 'post', '/api/users', {
        'username': ARCHITECT, 'display_name': 'Fictional M48 Architect',
        'role': 'architect', 'password': PASSWORD,
    })
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional M48 Race Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [user.json()['id']]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': f'Fictional M48 out of order {width}', 'assignee': ARCHITECT,
    }).json()

    with client_for(ARCHITECT) as architect, browser.new_context(
        viewport={'width': width, 'height': 844}, has_touch=True, is_mobile=True, service_workers='block'
    ) as context:
        screen = Screen(context, architect)
        page = screen.page
        screen.open_view('tasks')
        page.locator(f'[data-record-type="task"][data-record-id="{task["id"]}"]').tap()
        drawer = page.locator('#senseDrawer')
        page.evaluate('''taskId => {
          const originalApi = window.api;
          let firstReadStarted;
          const firstReadCaptured = new Promise(resolve => { firstReadStarted = resolve; });
          window.api = async (path, options = {}) => {
            if (path === `/api/tasks/${taskId}` && options.method === 'PATCH'
                && JSON.parse(options.body || '{}').add_time_minutes === 120) await firstReadCaptured;
            const result = await originalApi(path, options);
            if (path === `/api/tasks/${taskId}` && !options.method && result.time_spent_minutes === 60) {
              firstReadStarted();
              await new Promise(resolve => setTimeout(resolve, 700));
            }
            return result;
          };
        }''', task['id'])
        first_patch = lambda response: response.request.method == 'PATCH' and response.url.endswith(f'/api/tasks/{task["id"]}')
        with page.expect_response(first_patch) as first:
            drawer.get_by_role('button', name='+1 hr').tap()
        assert first.value.ok
        with page.expect_response(first_patch) as second:
            drawer.get_by_role('button', name='+2 hrs').tap()
        assert second.value.ok
        expect(drawer.get_by_text('3 h', exact=True)).to_be_visible()
        page.wait_for_timeout(800)
        expect(drawer.get_by_text('3 h', exact=True)).to_be_visible()
        with SessionLocal() as db:
            entries = db.scalars(select(TimeEntry).where(TimeEntry.task_id == task['id'])).all()
            assert sorted(entry.minutes for entry in entries) == [60, 120]
        assert not screen.errors
