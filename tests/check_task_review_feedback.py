"""Touch-screen review feedback on fictional tasks and real approval tickets."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


@pytest.mark.parametrize('width', [360, 390])
def test_request_changes_feedback(admin, browser, width):
    architect = 'fictional.feedback.architect'
    user_id = add_user(admin, architect, 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Drawing Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [user_id]}).is_success
    titles = ['Fictional roof plan', 'Fictional wall detail']
    other, chosen = [
        approved_form(admin, 'post', '/api/tasks', {
            'project_id': project, 'title': title, 'assignee': architect,
        }).json()['id'] for title in titles
    ]

    def open_task(screen):
        screen.open_view('tasks')
        screen.page.get_by_text(titles[1], exact=True).first.tap()
        return screen.page.locator('#senseDrawer')

    def approve(response):
        assert response.ok
        ticket = response.json()['ticket_id']
        assert write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save').is_success

    phone = dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')
    with client_for(architect) as staff, browser.new_context(**phone) as context:
        screen = Screen(context, staff)
        drawer = open_task(screen)
        drawer.get_by_placeholder('Paste evidence link', exact=False).fill('https://example.test/fictional-plan')
        with screen.page.expect_response(lambda r: r.url.endswith(f'/tasks/{chosen}/submit-review')) as submission:
            drawer.get_by_role('button', name='Submit for review').tap()
        approve(submission.value)

        with browser.new_context(**phone) as reviewer_context:
            reviewer = Screen(reviewer_context, admin)
            drawer = open_task(reviewer)
            request = drawer.get_by_role('button', name='Request changes')
            decisions = []
            reviewer.page.on('request', lambda r: decisions.append(r.url) if r.url.endswith('/review-decision') else None)
            request.tap()
            dialog = reviewer.page.locator('#actionDialog[open]')
            field = dialog.get_by_role('textbox')
            field.fill('Discard this draft')
            dialog.get_by_role('button', name='Cancel').tap()
            request.tap()
            expect(field).to_have_value('')
            assert not decisions
            note = 'Move <b>wall</b> at ' + 'A' * 100
            field.fill(note)
            with reviewer.page.expect_response(lambda r: r.url.endswith(f'/tasks/{chosen}/review-decision')) as decision:
                dialog.get_by_role('button', name='Request changes').tap()
            assert staff.get(f'/api/tasks/{chosen}').json()['status'] == 'in_review'
            approve(decision.value)
            assert len(decisions) == 1

        screen.page.reload()
        drawer = open_task(screen)
        expect(drawer.locator('.tp-drawer-hero .tp-status-pill')).to_have_text('In progress', ignore_case=True)
        feedback = drawer.get_by_text(note, exact=True)
        expect(feedback).to_be_visible()
        expect(drawer.get_by_text('Changes requested', exact=True)).to_be_visible()
        drawer.locator('.sense-drawer-body').evaluate('(body, y) => body.scrollTop += y', feedback.bounding_box()['y'] - 400)
        expect(feedback).to_be_in_viewport(ratio=1)
        box = feedback.bounding_box()
        assert box and 0 <= box['x'] and box['x'] + box['width'] <= width + 1
        assert not staff.get(f'/api/tasks/{other}').json()['review_history']
