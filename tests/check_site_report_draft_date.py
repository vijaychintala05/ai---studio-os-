from datetime import date,timedelta
import pytest
from playwright.sync_api import expect
from .check_screens_smoke import Screen,browser
from .test_sitework import site as fictional_site,home

@pytest.mark.parametrize('width',[360,390])
def test_site_report_draft_keeps_date_after_refresh(fictional_site,browser,width):
    sup,pid=fictional_site['sup'],fictional_site['pid']
    note='Fictional ceiling work on earlier date'
    with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as ctx:
        s=Screen(ctx,sup,timeout=20000,wait_until='domcontentloaded');p=s.page
        def open_report():
            s.open_view('sitework')
            expect(p.locator('[data-sw="new-report"]')).to_be_visible(timeout=20000)
            p.locator('[data-sw="new-report"]').tap()
            expect(p.locator('#swSheet[open]')).to_be_visible()
        open_report()
        date_field=p.locator('#sw-date')
        today=date.fromisoformat(date_field.input_value())
        earlier=(today-timedelta(days=2)).isoformat()
        date_field.fill(earlier)
        p.get_by_label('Work done',exact=True).fill(note);p.get_by_label('How many',exact=True).fill('4');p.get_by_label('Work planned',exact=True).fill('Fictional boards')
        p.locator('#sw-problems').fill('Fictional delivery delay')
        expect(date_field).to_have_value(earlier)
        assert home(sup,pid)['project']['reports']==[]
        p.reload(wait_until='domcontentloaded',timeout=60000)
        expect(p.locator('#mainContent :is(h1,#chatInput)').first).to_be_visible(timeout=20000)
        open_report()
        expect(p.get_by_label('Work done',exact=True)).to_have_value(note)
        expect(p.get_by_label('How many',exact=True)).to_have_value('4')
        expect(p.locator('#sw-problems')).to_have_value('Fictional delivery delay')
        actual=p.locator('#sw-date').input_value()
        print(width,'expected',earlier,'actual',actual,flush=True)
        assert home(sup,pid)['project']['reports']==[]
        assert actual==earlier,'Draft date unexpectedly reset; saving would use wrong day'
        p.locator('#sw-date').fill('')
        p.reload(wait_until='domcontentloaded',timeout=60000)
        expect(p.locator('#mainContent :is(h1,#chatInput)').first).to_be_visible(timeout=20000)
        open_report()
        expect(p.locator('#sw-date')).to_have_value('')
        expect(p.get_by_label('Work done',exact=True)).to_have_value(note)
        p.get_by_role('button',name='Save report',exact=True).tap()
        expect(p.locator('#swError')).to_contain_text('Choose today or an earlier date.')
        assert home(sup,pid)['project']['reports']==[]
        p.locator('#sw-date').fill(earlier)
        p.get_by_role('button',name='Save report',exact=True).tap()
        expect(p.locator('#swSheet[open]')).to_have_count(0,timeout=20000)
        reports=home(sup,pid)['project']['reports']
        assert len(reports)==1 and reports[0]['date']==earlier
        assert note in reports[0]['note']
        p.reload(wait_until='domcontentloaded',timeout=60000)
        expect(p.locator('#mainContent :is(h1,#chatInput)').first).to_be_visible(timeout=20000)
        open_report()
        expect(p.locator('#sw-date')).to_have_value(today.isoformat())
        expect(p.get_by_label('Work done',exact=True)).to_have_value('')
        assert len(home(sup,pid)['project']['reports'])==1
        assert not s.errors,s.errors
