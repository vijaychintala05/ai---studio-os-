import re
import pytest
from playwright.sync_api import Page,expect
from studioos.db import SessionLocal,Task
from studioos.mywork_routes import local_clock
from .check_screens_smoke import Screen,browser
from .conftest import approved_form

@pytest.mark.parametrize('width',[360,390])
def test_timeline_distinguishes_cancelled_from_done(admin,browser,width,monkeypatch):
    old=Page.goto
    monkeypatch.setattr(Page,'goto',lambda self,url,**kw:old(self,url,wait_until='domcontentloaded',timeout=30000))
    pid=approved_form(admin,'post','/api/projects',{'name':'Fictional timeline project'}).json()['id']
    titles=['Fictional cancelled visit','Fictional completed visit']
    ids=[approved_form(admin,'post','/api/tasks',{'project_id':pid,'title':x,'due_date':local_clock()[0].isoformat()}).json()['id'] for x in titles]
    with SessionLocal() as db:
        db.get(Task,ids[0]).status='cancelled'
        db.get(Task,ids[1]).status='done'
        db.commit()
    with browser.new_context(viewport={'width':width,'height':820},has_touch=True,is_mobile=True,service_workers='block') as ctx:
        s=Screen(ctx,admin); p=s.page; s.open_view('tasks')
        p.get_by_role('button',name='Timeline',exact=True).tap()
        p.get_by_role('button',name='Show completed (2)').tap()   # finished and cancelled tasks wait behind this
        r=[p.locator(f'.tp-timeline-table [data-record-id="{i}"]') for i in ids]
        expect(r[0].get_by_text('Cancelled',exact=False).first).to_be_visible()
        expect(r[0].get_by_role('button',name=titles[0],exact=True)).to_be_visible()
        expect(r[1].get_by_role('button',name=re.compile(titles[1]))).to_contain_text('✓')
        expect(r[0].get_by_role('img')).to_have_attribute('aria-label',re.compile('Cancelled'))
        bars=[x.locator('.tp-tl-bar') for x in r]
        fills=[x.evaluate('e=>getComputedStyle(e).fill') for x in bars]
        assert fills[0]!=fills[1],fills
        assert 'tp-tl-bar-cancelled' in bars[0].get_attribute('class')
        assert 'tp-tl-bar-done' in bars[1].get_attribute('class')
        assert bars[0].evaluate('e=>getComputedStyle(e).strokeDasharray') != 'none'
        expect(p.locator('.tp-timeline-legend').get_by_text('Cancelled',exact=True)).to_be_visible()
        assert not s.errors,sorted(s.errors)
