import datetime as dt
import pytest
from playwright.sync_api import expect
from sqlalchemy import select
from .check_screens_smoke import Screen, browser
from .test_people_leave import team, POLICY, left
from .test_people_phase1 import save as people_save
from .test_v018_time_app import log, save as time_save, workday
from studioos.db import SessionLocal
from studioos.time_rules import studio_today
from studioos.work_mgmt_models import LeaveRequest

def phone(width):
    return dict(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block')

@pytest.mark.parametrize('width',[360,390])
def test_leave_conflict_and_correction(admin,team,browser,width):
    site,manager,sid=team['site'],team['manager'],team['site_id']
    today=studio_today()
    people_save(admin,admin,'people_leave_policy_set',{'year':today.year,'types':POLICY,'monthly_limit':2})
    day=workday(2)
    eid=log(admin,site,minutes=60,date=day,activity='Fictional approved site visit')
    time_save(admin,site,'time_submit',{'entry_id':eid})
    time_save(admin,manager,'time_approve',{'entry_id':eid})
    valid=today+dt.timedelta(days=1)
    while valid.weekday()==6:
        valid+=dt.timedelta(days=1)
    if valid.year != today.year:
        people_save(admin,admin,'people_leave_policy_set',{'year':valid.year,'types':POLICY,'monthly_limit':2})
    fixed=valid.isoformat()
    reason='Fictional personal appointment'
    with browser.new_context(**phone(width)) as ctx:
        screen=Screen(ctx,site,timeout=20000,wait_until='domcontentloaded')
        screen.open_view('leave')
        page=screen.page
        form=page.locator('form[data-gk-submit="ask"]')
        expect(form).to_be_visible(timeout=20000)
        form.locator('[name=from_date]').fill(day)
        form.locator('[name=to_date]').fill(day)
        form.locator('[name=leave_type]').select_option('Casual')
        form.locator('[name=reason]').fill(reason)
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/people/leave/ask')) as blocked:
            form.get_by_role('button',name='Ask for leave').tap()
        assert blocked.value.status==400,blocked.value.text()
        expect(form.get_by_role('alert')).to_contain_text('Time is already logged')
        expect(page.locator('#toasts .toast.error')).to_have_count(0)
        assert len(site.get('/api/people/requests').json()['mine'])==0
        expect(form.locator('[name=from_date]')).to_have_value(day)
        expect(form.locator('[name=to_date]')).to_have_value(day)
        expect(form.locator('[name=reason]')).to_have_value(reason)
        expect(form.locator('[name=leave_type]')).to_have_value('Casual')
        form.locator('[name=from_date]').fill(fixed)
        form.locator('[name=to_date]').fill(fixed)
        form.locator('[name=half_day]').select_option('second')
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/people/leave/ask')) as sent:
            form.get_by_role('button',name='Ask for leave').tap()
        assert sent.value.ok,sent.value.text()
        expect(form.get_by_role('alert')).to_have_count(0)
        tid=sent.value.json()['ticket_id']
        expect(page.locator('#senseDrawer')).to_be_visible()
        expect(page.locator('#senseDrawer').get_by_role('button',name='Approve & Post')).to_have_count(0)
        with SessionLocal() as db:
            assert not list(db.scalars(select(LeaveRequest).where(LeaveRequest.user_id==sid)))
        assert left(site,sid,'Casual',valid.year)['waiting']==0.5
        assert not screen.errors,sorted(screen.errors)
    with browser.new_context(**phone(width)) as ctx:
        screen=Screen(ctx,manager,timeout=20000,wait_until='domcontentloaded')
        screen.open_view('leave')
        page=screen.page
        page.get_by_role('tab',name='To decide').tap()
        page.get_by_role('button',name='Review',exact=True).tap()
        drawer=page.locator('#senseDrawer')
        expect(drawer).to_contain_text('second half',ignore_case=True)
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith(f'/api/tickets/{tid}/approve-and-save')) as approved:
            drawer.get_by_role('button',name='Approve & Post').tap()
        assert approved.value.ok,approved.value.text()
        assert not screen.errors,sorted(screen.errors)
    with SessionLocal() as db:
        rows=list(db.scalars(select(LeaveRequest).where(LeaveRequest.user_id==sid)))
        assert [(r.status,r.from_date,r.to_date,r.half_day) for r in rows]==[('approved',fixed,fixed,'second')]
    assert left(site,sid,'Casual',valid.year)['taken']==0.5
    assert left(site,sid,'Casual',valid.year)['waiting']==0
    row=next(e for e in site.get('/api/time/entries').json() if e['id']==eid)
    assert row['status']=='approved' and row['minutes']==60
    with browser.new_context(**phone(width)) as ctx:
        screen=Screen(ctx,manager,timeout=20000,wait_until='domcontentloaded')
        screen.open_view('leave')
        page=screen.page
        page.get_by_role('tab',name='Team calendar').tap()
        if valid.strftime('%Y-%m')!=today.strftime('%Y-%m'):
            page.get_by_role('button',name='Later →').tap()
        expect(page.get_by_text('Casual, second half',exact=True)).to_be_visible(timeout=20000)
        assert not screen.errors,sorted(screen.errors)
