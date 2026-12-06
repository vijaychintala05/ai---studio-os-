"""Phone audit F21: a saved change request says Saved everywhere, with one colour meaning. Fictional data only.

Runs the real app in-process through the Screen harness at 360 px and 390 px.
"""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import write


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


@pytest.mark.parametrize('width', [360, 390])
def test_saved_request_reads_saved_in_the_list_filter_and_detail(admin, browser, width):  # noqa: F811
    made = write(admin, 'post', '/api/projects', {'name': f'Fictional F21 Saved {width}'})
    assert made.status_code == 200, made.text
    saved_ticket = made.json()['ticket_id']
    assert write(admin, 'post', f'/api/tickets/{saved_ticket}/approve-and-save').is_success
    waiting = write(admin, 'post', '/api/projects', {'name': f'Fictional F21 Waiting {width}'})
    assert waiting.status_code == 200, waiting.text
    waiting_ticket = waiting.json()['ticket_id']
    with browser.new_context(**_phone(width)) as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tickets')
        expect(page.get_by_role('tab', name='Saved')).to_have_count(0)   # filters are buttons, not tabs
        expect(page.locator('.sense-filter-pill', has_text='Saved')).to_have_count(1)
        expect(page.locator('.sense-filter-pill', has_text='Approved')).to_have_count(0)
        saved_row = page.locator(f'.sense-queue-item[data-id="{saved_ticket}"]')
        waiting_row = page.locator(f'.sense-queue-item[data-id="{waiting_ticket}"]')
        expect(saved_row.locator('.tag')).to_have_text('Saved')
        assert 'good' in saved_row.locator('.tag').get_attribute('class')
        assert 'warn' in waiting_row.locator('.tag').get_attribute('class')
        saved_row.tap()
        header = page.locator('#ticketReview .panel-title')
        expect(header).to_contain_text('Saved')
        expect(page.locator('#ticketReview')).not_to_contain_text('Waiting for approval')
        assert not screen.errors
