"""Phone audit F15: adding time on a phone saves in one step, with no change request to approve.

Fictional architect only. Runs the real app in-process through the Screen harness at 360 px and 390 px.
"""
import datetime as dt

import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .test_v0100_one_graph import add_user, client_for


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


def _weekday_in_the_past():
    day = dt.date.today() - dt.timedelta(days=3)
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day.isoformat()


@pytest.mark.parametrize('width', [360, 390])
def test_add_time_saves_in_one_step(admin, browser, width):  # noqa: F811
    add_user(admin, 'fictional.f15.phone', 'architect')
    with client_for('fictional.f15.phone') as architect, browser.new_context(**_phone(width)) as context:
        screen = Screen(context, architect)
        page = screen.page
        screen.open_view('mytime')
        form = page.locator('form[data-gk-submit="add"]')
        expect(form).to_be_visible()
        form.locator('[name="activity"]').fill('Fictional phone visit')
        form.locator('[name="work_date"]').fill(_weekday_in_the_past())
        form.locator('[name="hours"]').fill('1.5')
        assert form.get_by_role('button', name='Save time entry').count() == 1
        with page.expect_response(lambda r: r.url.endswith('/api/time/propose')) as response:
            form.get_by_role('button', name='Save time entry').tap()
        assert response.value.ok
        assert response.value.json()['direct_saved'] is True
        expect(page.get_by_text('Fictional phone visit').first).to_be_visible()
        assert [e for e in architect.get('/api/time/entries').json() if e['activity'] == 'Fictional phone visit']
        assert not screen.errors
