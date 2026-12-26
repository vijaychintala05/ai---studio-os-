"""Touch-screen review feedback on fictional tasks and real approval tickets."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def open_tasks(screen):
    """Open Tasks and wait for the list to stop redrawing.

    Opening a screen does not wait for the last background load, which draws the list again; a tap that lands on that
    redraw is lost, and this file used to fail now and then because of it.
    """
    screen.open_view('tasks')
    screen.page.evaluate("""() => new Promise(done => {
        const observer = new MutationObserver(() => wait());
        let timer;
        const wait = () => { clearTimeout(timer); timer = setTimeout(() => { observer.disconnect(); done(); }, 500); };
        observer.observe(document.getElementById('mainContent'), {childList: true, subtree: true});
        wait();
    })""")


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
        open_tasks(screen)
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
        drawer.get_by_text('ask someone to review this anyway', exact=False).tap()   # this task needs no review, so the box is folded
        drawer.get_by_placeholder('Paste evidence link', exact=False).fill('https://example.test/fictional-plan')
        with screen.page.expect_response(lambda r: r.url.endswith(f'/tasks/{chosen}/submit-review')) as submission:
            drawer.get_by_role('button', name='Submit for review').tap()
        expect(drawer.get_by_role('status').filter(has_text='Waiting for someone')).to_be_visible()
        expect(drawer.get_by_role('button', name='Submit for review')).to_have_count(0)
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
            assert decision.value.ok and decision.value.json()['applied'] is True
            assert staff.get(f'/api/tasks/{chosen}').json()['status'] == 'in_progress'
            assert len(decisions) == 1
            expect(drawer.locator('.tp-drawer-hero .tp-status-pill')).to_have_text('In progress', ignore_case=True)
            expect(request).to_have_count(0)

        screen.page.reload()
        drawer = open_task(screen)
        expect(drawer.locator('.tp-drawer-hero .tp-status-pill')).to_have_text('In progress', ignore_case=True)
        feedback = drawer.get_by_text(note, exact=True)
        expect(feedback).to_be_visible()
        expect(drawer.get_by_text('Changes requested', exact=True)).to_be_visible()
        feedback.scroll_into_view_if_needed()   # the panel is a bottom sheet on phones now, so scroll to the note instead of a fixed distance
        expect(feedback).to_be_in_viewport(ratio=1)
        box = feedback.bounding_box()
        assert box and 0 <= box['x'] and box['x'] + box['width'] <= width + 1
        assert not staff.get(f'/api/tasks/{other}').json()['review_history']


@pytest.mark.parametrize('width', [360, 390])
def test_task_resubmission_shows_only_explicit_current_evidence(admin, browser, width):
    architect = 'fictional.evidence.architect'
    user_id = add_user(admin, architect, 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Design Studio'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [user_id]}).is_success
    title = 'Fictional revised drawing'
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': title, 'assignee': architect,
        'review_requirement': 'internal', 'reviewer': 'Studio Admin',
    }).json()['id']

    def approve(response):
        assert response.ok, response.text()
        ticket = response.json()['ticket_id']
        assert write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save').is_success
        return ticket

    def drawer(screen):
        open_tasks(screen)
        screen.page.get_by_text(title, exact=True).first.tap()
        return screen.page.locator('#senseDrawer')

    def send(screen, detail):
        with screen.page.expect_response(lambda res: res.url.endswith(f'/tasks/{task}/submit-review')) as sent:
            detail.get_by_role('button', name='Submit for review').tap()
        return sent.value

    phone = dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')
    r1 = 'https://example.test/fictional-drawing-r1'
    r2 = 'https://example.test/fictional-drawing-r2'
    with client_for(architect) as staff, browser.new_context(**phone) as sc, browser.new_context(**phone) as rc:
        worker = Screen(sc, staff)
        details = drawer(worker)
        details.get_by_placeholder('Paste evidence link', exact=False).fill(r1)
        approve(send(worker, details))
        reviewer = Screen(rc, admin)
        rev = drawer(reviewer)
        region = rev.get_by_role('region', name='Evidence for this submission')
        expect(region.get_by_role('link', name=r1)).to_be_visible()
        rev.get_by_role('button', name='Request changes').tap()
        dialog = reviewer.page.locator('#actionDialog[open]')
        dialog.get_by_role('textbox').fill('Fictional: adjust stair width')
        with reviewer.page.expect_response(lambda res: res.url.endswith(f'/tasks/{task}/review-decision')) as sent:
            dialog.get_by_role('button', name='Request changes').tap()
        assert sent.value.ok and sent.value.json()['applied'] is True

        worker.page.reload()
        details = drawer(worker)
        expect(details.get_by_text('Fictional: adjust stair width', exact=True)).to_be_visible()
        no_evidence = send(worker, details)
        assert no_evidence.status == 400 and 'evidence' in no_evidence.text().lower()
        details.get_by_placeholder('Paste evidence link', exact=False).fill(r2)
        ticket = approve(send(worker, details))
        stored = admin.get(f'/api/tickets/{ticket}').json()['items'][0]['after']
        assert [row['url'] for row in stored['review_history'][-1]['evidence']['links']] == [r2]
        assert {row['url'] for row in stored['links']} == {r1, r2}

        reviewer.page.reload()
        rev = drawer(reviewer)
        region = rev.get_by_role('region', name='Evidence for this submission')
        expect(region.get_by_role('link', name=r2)).to_be_visible()
        expect(region.get_by_role('link', name=r1)).to_have_count(0)
