import re
import pytest
from playwright.sync_api import Page,expect
from sqlalchemy import select
from studioos.db import FinanceExpense,SessionLocal
from .check_screens_smoke import Screen,browser
from .test_chat_v2_pilot_flows import one_company,world,model,drafts,_call,_text,_expense_args,_lake_house,_counts,_login

@pytest.mark.parametrize('width',[360,390])
def test_site_chat_to_owner_approval(admin,one_company,model,drafts,tmp_path,monkeypatch,browser,width):
    for key,value in {'STUDIOOS_CHAT_V2':'true','STUDIOOS_TURN_WORKER':'inline','STUDIOOS_AI_USAGE_DB':str(tmp_path/'usage.sqlite')}.items():
        monkeypatch.setenv(key,value)
    old=Page.goto
    monkeypatch.setattr(Page,'goto',lambda self,url,**kw:old(self,url,wait_until='domcontentloaded',timeout=30000))
    project,_=_lake_house()
    site=_login('site.dw')
    queue,_=model
    queue.extend([_call('draft_action',_expense_args(project,23456),'expense1'),_text('Your draft is ready for review.')])
    before=_counts()
    opt=dict(viewport={'width':width,'height':820},has_touch=True,is_mobile=True,service_workers='block')
    with browser.new_context(**opt) as sc,browser.new_context(**opt) as oc:
        s=Screen(sc,site); p=s.page
        prompt='Record a ₹234.56 expense for cement at Fictional Lake House, paid from my pocket.'
        def open_chat():
            p.get_by_role('button',name='Search',exact=True).tap()
            p.locator('#ovQuery').fill('Ask Sensy')
            p.get_by_role('dialog',name='Search').get_by_role('button',name='Ask Sensy',exact=True).tap()
            expect(p.locator('#chatInput')).to_be_visible()
        open_chat()
        p.go_back()
        expect(p.get_by_role('heading',name='Home',exact=True)).to_be_visible()
        open_chat()
        p.locator('#chatInput').fill(prompt)
        with p.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/ai/turns')) as submitted:
            p.locator('#chatSend').tap()
        assert submitted.value.ok,submitted.value.text()
        p.get_by_role('button',name='Open change request',exact=True).tap()
        staff=p.locator('#ticketReview')
        expect(staff).to_be_visible()
        expect(staff.get_by_role('button',name='Approve and save',exact=True)).to_have_count(0)
        assert _counts()==before

        o=Screen(oc,admin); q=o.page
        q.get_by_role('navigation',name='Main tabs').get_by_role('button',name=re.compile('Inbox')).tap()
        q.get_by_role('button',name=re.compile(r'Change request #\d+.*234\.56')).first.tap()
        review=q.locator('#ticketReview')
        expect(review.get_by_text('₹234.56',exact=True).first).to_be_visible()
        act=review.locator('[data-action=approve-save-change]')
        for cb in review.locator('input[name=change-check]').all():
            if cb.is_visible(): cb.check()
        act.tap()
        with q.expect_response(lambda r:r.request.method=='POST' and '/approve-and-save' in r.url) as result:
            q.get_by_role('button',name='Approve now',exact=True).tap()
        assert result.value.ok,result.value.text()
        assert _counts()['FinanceExpense']==before['FinanceExpense']+1
        assert _counts()['GLJournal']==before['GLJournal']+1
        with SessionLocal() as db:
            assert len(db.scalars(select(FinanceExpense).where(FinanceExpense.project_id==project,FinanceExpense.amount_paise==23456)).all()) == 1
        p.reload(wait_until='domcontentloaded')
        expect(p.get_by_role('button',name=re.compile(r'Change request #\d+ Saved.*234\.56'))).to_be_visible(timeout=7000)
