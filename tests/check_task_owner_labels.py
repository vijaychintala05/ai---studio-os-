"""Phone audit F11: Assignee suggestions show the name and role, with the username as secondary text.

Fictional users and project only. Runs the real app in-process through the Screen harness at 360 px and 390 px.
"""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import approved_form, write

PASSWORD = 'Fixture-Strong-Moss7!Keystone'


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


@pytest.mark.parametrize('width', [360, 390])
def test_assignee_suggestions_show_name_role_and_username(admin, browser, width):  # noqa: F811
    for username, role, display in (
        ('fict_f11_architect', 'architect', 'Fictional Architect Ravi'),
        ('fict_f11_manager', 'manager', 'Fictional Manager Lena'),
        ('fict_f11_twin_a', 'architect', 'Fictional Twin Name'),
        ('fict_f11_twin_b', 'architect', 'Fictional Twin Name'),
    ):
        r = write(admin, 'post', '/api/users', {
            'username': username, 'display_name': display, 'role': role, 'password': PASSWORD,
        })
        assert r.status_code == 200, r.text
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F11 Studio'}).json()['id']
    ids = [u['id'] for u in admin.get('/api/users').json() if u['username'].startswith('fict_f11_')]
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': ids}).is_success

    with browser.new_context(**_phone(width)) as context:
        screen = Screen(context, admin)
        screen.open_view('tasks')
        screen.page.get_by_role('button', name='New task').first.tap()
        expect(screen.page.locator('#entryDialog[open]')).to_be_visible()
        labels = screen.page.locator('#tpPeopleList option').evaluate_all(
            '(opts) => opts.map(o => [o.value, o.label])')
        by_value = {value: label for value, label in labels}
        assert by_value['Fictional Architect Ravi'] == 'Architect · fict_f11_architect'
        assert by_value['Fictional Manager Lena'] == 'Manager · fict_f11_manager'
        assert 'fict_f11_twin_a' in by_value and 'fict_f11_twin_b' in by_value
        assert 'Fictional Twin Name' in by_value['fict_f11_twin_a']
        assert 'Architect' in by_value['fict_f11_twin_a'] and 'fict_f11_twin_a' in by_value['fict_f11_twin_a']
        assert not screen.errors
