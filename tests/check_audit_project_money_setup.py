"""Phone audit F5: a project with no Books company tells the person what to do, and the owner can open the setup.

Fictional data only. Runs the real app in-process through the Screen harness at 360 px and 390 px.
"""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


@pytest.mark.parametrize('width', [360, 390])
def test_owner_opens_company_setup_from_the_project_money_tab(admin, browser, width):  # noqa: F811
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F5 Site'}).json()['id']
    with browser.new_context(**_phone(width)) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.evaluate('(id) => openProject(id, "money")', project)
        expect(page.get_by_text('Books has no company yet.')).to_be_visible()
        page.get_by_role('button', name='Set up the company in Books').tap()
        expect(page.locator('#uSetupFinanceForm')).to_be_visible()
        assert not screen.errors


@pytest.mark.parametrize('width', [360, 390])
def test_manager_is_told_the_owner_must_set_up_books(admin, browser, width):  # noqa: F811
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F5 Manager Site'}).json()['id']
    manager_id = add_user(admin, 'fictional.f5.manager', 'manager')
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [manager_id]}).is_success
    with client_for('fictional.f5.manager') as manager, browser.new_context(**_phone(width)) as context:
        screen = Screen(context, manager)
        page = screen.page
        page.evaluate('(id) => openProject(id, "money")', project)
        expect(page.get_by_text('Books has no company yet.')).to_be_visible()
        expect(page.get_by_text('Ask the owner to set it up.')).to_be_visible()
        expect(page.get_by_role('button', name='Set up the company in Books')).to_have_count(0)
        assert not screen.errors
