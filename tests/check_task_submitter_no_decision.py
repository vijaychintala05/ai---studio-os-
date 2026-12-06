"""Phone audit F9: the person who sent a task for review does not see Approve review or Request changes.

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
def test_submitter_does_not_see_review_decision_buttons(admin, browser, width):  # noqa: F811
    architect = 'fictional.f9.architect'
    architect_id = add_user(admin, architect, 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F9 Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [architect_id]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional F9 roof plan', 'assignee': architect,
    }).json()['id']

    def open_task(screen):
        screen.open_view('tasks')
        screen.page.get_by_text('Fictional F9 roof plan', exact=True).first.tap()
        return screen.page.locator('#senseDrawer')

    with client_for(architect) as staff, browser.new_context(**_phone(width)) as context:
        screen = Screen(context, staff)
        drawer = open_task(screen)
        drawer.get_by_placeholder('Paste evidence link', exact=False).fill('https://example.test/fictional-f9-plan')
        with screen.page.expect_response(lambda r: r.url.endswith(f'/tasks/{task}/submit-review')) as submitted:
            drawer.get_by_role('button', name='Submit for review').tap()
        assert submitted.value.ok
        ticket = submitted.value.json()['ticket_id']
        assert write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save').is_success
        assert staff.get(f'/api/tasks/{task}').json()['status'] == 'in_review'
        screen.page.reload()
        drawer = open_task(screen)
        expect(drawer.get_by_role('button', name='Approve review')).to_have_count(0)
        expect(drawer.get_by_role('button', name='Request changes')).to_have_count(0)
        assert not screen.errors

        with browser.new_context(**_phone(width)) as reviewer_context:
            reviewer = Screen(reviewer_context, admin)
            drawer = open_task(reviewer)
            expect(drawer.get_by_role('button', name='Approve review')).to_be_visible()
            expect(drawer.get_by_role('button', name='Request changes')).to_be_visible()
