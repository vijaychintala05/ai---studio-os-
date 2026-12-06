"""Phone audit F17: while a task save is in flight the Save button says Saving and cannot be pressed twice.

Fictional users and project only. Runs the real app in-process through the Screen harness at 360 px and 390 px.
The task request is held open by the test, so the in-flight state can be checked before it completes.
"""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


@pytest.mark.parametrize('width', [360, 390])
def test_save_button_says_saving_while_the_request_is_in_flight(admin, browser, width):  # noqa: F811
    user_id = add_user(admin, 'fictional.f17.manager', 'manager')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F17 Site'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [user_id]}).is_success
    with client_for('fictional.f17.manager') as manager, browser.new_context(**_phone(width)) as context:
        screen = Screen(context, manager)
        page = screen.page
        held = []
        page.route('**/api/tasks', lambda route: held.append(route))
        screen.open_view('tasks')
        page.get_by_role('button', name='New task').first.tap()
        dialog = page.locator('#entryDialog[open]')
        expect(dialog).to_be_visible()
        dialog.locator('#f-title').fill('Fictional F17 slow save')
        dialog.locator('#tpProject').select_option(str(project))
        dialog.locator('#tpAssignee').fill('fictional.f17.manager')
        save = dialog.locator('#saveEntry')
        save.tap()
        expect(save).to_have_text('Saving…')
        expect(save).to_be_disabled()
        assert len(held) == 1
        page.unroute('**/api/tasks')
        held[0].continue_()
        expect(dialog).to_be_hidden()
