"""Phone audit F7: Home lists the person's own requests with the same status words as the request list. Fictional data only."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import write
from .test_v0100_one_graph import add_user, client_for


@pytest.mark.parametrize('width', [360, 390])
def test_home_shows_returns_and_outcomes(admin, browser, width):  # noqa: F811
    add_user(admin, f'fictional.f7.arch{width}', 'architect')
    with client_for(f'fictional.f7.arch{width}') as architect:
        body = {'task_type': 'personal', 'priority': 'High', 'visibility': 'private'}
        kept = write(architect, 'post', '/api/tasks', {**body, 'title': f'Fictional F7 kept {width}'}).json()['ticket_id']
        dropped = write(architect, 'post', '/api/tasks', {**body, 'title': f'Fictional F7 dropped {width}'}).json()['ticket_id']
        item = admin.get(f'/api/tickets/{dropped}').json()['items'][0]
        assert write(admin, 'post', f"/api/tickets/items/{item['id']}/reject", {'reason': 'Not needed'}).is_success
        with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block') as context:
            screen = Screen(context, architect)
            page = screen.page
            screen.open_view('home')
            panel = page.locator('.home-grid .panel', has_text='Your requests')
            expect(panel.locator('li', has_text=f'#{kept} ').locator('.tag')).to_have_text('Waiting for approval')
            expect(panel.locator('li', has_text=f'#{dropped} ').locator('.tag')).to_have_text('Rejected')
            assert 'critical' in panel.locator('li', has_text=f'#{dropped} ').locator('.tag').get_attribute('class')
            assert not screen.errors
