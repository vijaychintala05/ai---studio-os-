"""Phone audit F19/F20: time tables read as cards on a phone; dates and durations never break across lines. Fictional data only."""
import datetime as dt

import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import write
from .test_v0100_one_graph import add_user, client_for

LINES = """() => { const out = {};
  for (const td of document.querySelectorAll('.w-table-stack tbody td[data-label]')) {
    const range = document.createRange(); range.selectNodeContents(td);
    const label = td.dataset.label; const rects = [...range.getClientRects()].filter(r => r.width > 0);
    const lines = new Set(rects.map(r => Math.round(r.top))).size;
    (out[label] = out[label] || []).push(lines);
  } return {labels: out, docWidth: document.documentElement.scrollWidth, stacked: getComputedStyle(document.querySelector('.w-table-stack tr')).display}; }"""


def _day():
    day = dt.date.today() - dt.timedelta(days=3)
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day.isoformat()


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


@pytest.mark.parametrize('width', [360, 390])
def test_manager_timesheet_and_own_entries_are_cards(admin, browser, width):  # noqa: F811
    add_user(admin, f'fictional.ts.arch{width}', 'architect')
    add_user(admin, f'fictional.ts.mgr{width}', 'manager')
    with client_for(f'fictional.ts.arch{width}') as architect:
        for minutes in (95, 120):
            write(architect, 'post', '/api/time/propose', {'kind': 'time_log', 'data': {'activity': 'Fictional drawing review for the long named project',
                  'work_date': _day(), 'minutes': minutes, 'note': 'Fictional note about the site visit'}})
        entries = architect.get('/api/time/entries').json()
        write(architect, 'post', '/api/time/propose', {'kind': 'time_submit', 'data': {'entry_id': entries[0]['id']}})
        with browser.new_context(**_phone(width)) as context:
            screen = Screen(context, architect)
            screen.open_view('mytime')
            expect(screen.page.locator('.w-table-stack tbody tr').first).to_be_visible()
            screen.page.wait_for_timeout(500)
            result = screen.page.evaluate(LINES)
            assert result['stacked'] == 'block'
            assert all(n == 1 for n in result['labels'].get('Date', [1])), result
            assert all(n == 1 for n in result['labels'].get('Time', [1])), result
            assert result['docWidth'] <= width
            assert not screen.errors
    with client_for(f'fictional.ts.mgr{width}') as manager:
        with browser.new_context(**_phone(width)) as context:
            screen = Screen(context, manager)
            page = screen.page
            screen.open_view('timesheets')
            page.wait_for_timeout(800)
            expect(page.locator('.w-table-stack tbody tr')).to_have_count(1)
            result = page.evaluate(LINES)
            assert result['stacked'] == 'block'
            for label in ('Person', 'Date', 'Time'):
                assert result['labels'][label] == [1], result
            assert result['docWidth'] <= width
            for name in ('Approve', 'Send back', 'Reject'):
                box = page.get_by_role('button', name=name).first.bounding_box()
                assert box['height'] >= 36 and box['x'] >= 0 and box['x'] + box['width'] <= width
            assert not screen.errors
