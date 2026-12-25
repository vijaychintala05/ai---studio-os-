"""The daily site report on a phone, two days running: workers by trade, a plan, how it went, a carried line and a correction.
Fictional data only."""
import os

import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .test_site_daily_report import body
from .test_sitework import home, ok, save, site as fictional_site  # noqa: F401 (fixture)


def _shot(page, name):
    if os.environ.get('SHOT_DIR'):
        page.screenshot(path=os.path.join(os.environ['SHOT_DIR'], name + '.png'))


@pytest.mark.parametrize('width', [360, 1280])
def test_a_plan_is_answered_carried_and_corrected(fictional_site, browser, width):  # noqa: F811
    import datetime as dt

    from studioos.sitework_rules import _today
    sup, pid = fictional_site['sup'], fictional_site['pid']
    day = _today() - dt.timedelta(days=1)
    ok(save(sup, 'report', body(pid, day.isoformat(), plan_date=_today().isoformat(), plan=[{'text': 'Fix boards'}, {'text': 'Wiring', 'trade': 'Electrician'}])))
    with browser.new_context(viewport={'width': width, 'height': 800}, service_workers='block') as ctx:
        s = Screen(ctx, sup)
        p = s.page
        s.open_view('sitework')
        p.locator('[data-sw="new-report"]').click()
        box = p.locator('#swSheet')
        planned = box.locator('[data-row="planned"]')
        expect(planned).to_have_count(2)
        _shot(p, f'form-top-{width}')
        assert box.locator('.sw-sheet-body').evaluate('e => e.scrollWidth <= e.clientWidth')
        planned.nth(0).get_by_label('Done', exact=True).check()
        planned.nth(1).get_by_label('Not done', exact=True).check()
        box.get_by_role('button', name='Save report').click()
        expect(box.locator('#swError')).to_have_text('Say why it is not finished.')
        planned.nth(1).get_by_label('Why').fill('No cable')
        planned.nth(1).get_by_role('button', name='Add to the next plan').click()
        expect(box.get_by_label('Work planned', exact=True)).to_have_value('Wiring')
        box.get_by_label('Needs a task', exact=False).check()
        box.get_by_role('button', name='Same as', exact=False).click()
        expect(box.locator('#swTotal')).to_have_text('Total on site: 6')
        box.get_by_role('button', name='Add another trade').click()
        box.get_by_label('Trade', exact=True).last.scroll_into_view_if_needed()
        rows = box.locator('[data-row="worker"]')
        rows.nth(2).get_by_label('Trade').fill('Painter')
        rows.nth(2).get_by_label('How many').fill('3')
        expect(box.locator('#swTotal')).to_have_text('Total on site: 9')
        _shot(p, f'form-workers-{width}')
        box.locator('#swPlanRows').scroll_into_view_if_needed()
        _shot(p, f'form-plan-{width}')
        box.get_by_role('button', name='Save report').click()
        expect(box).to_be_hidden()
        row = home(sup, pid)['project']['reports'][0]
        assert row['people'] == 9 and [x['outcome'] for x in row['work']] == ['done', 'not_done'] and row['plan'][0]['plan_line_id'] == row['work'][1]['plan_line_id']
        p.locator('.sw-tabs [data-key="reports"]').click()
        _shot(p, f'reports-{width}')
        expect(p.get_by_text('Needs a task: Wiring')).to_be_visible()
        p.get_by_role('button', name='Correct this report').first.click()
        expect(planned).to_have_count(2)
        box.locator('[data-row="worker"]').nth(2).get_by_label('How many').fill('1')
        box.get_by_role('button', name='Save the corrected report').click()
        expect(box).to_be_hidden()
        rows = home(sup, pid)['project']['reports']
        assert len(rows) == 2 and rows[0]['people'] == 7 and [x['outcome'] for x in rows[0]['work']] == ['done', 'not_done']
        p.locator('.sw-tabs [data-key="today"]').click()
        p.locator('[data-sw="new-report"]').click()                       # a second report the same day has to say which it is
        box.get_by_label('Work done', exact=True).fill('Fictional sweep')
        box.get_by_label('Nobody on site').check()
        box.get_by_label('Work planned', exact=True).fill('Fictional paint')
        box.get_by_role('button', name='Save report').click()
        expect(box.locator('#swError')).to_contain_text('replace the saved report or add another')
        assert not s.errors, sorted(s.errors)
