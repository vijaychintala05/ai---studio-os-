import base64
import pytest
from playwright.sync_api import expect
from sqlalchemy import select
from studioos.db import SessionLocal
from studioos.attendance_models import CheckIn,CheckInEvidence
from .check_screens_smoke import Screen,browser,ORIGIN
from .test_attendance import team,NEAR,FAR,SELFIE
from .test_people_phase1 import staff

@pytest.mark.parametrize('width',[360,390])
def test_phone_attendance(admin,browser,team,width):
    site=team['site']
    other,otherid=staff(admin,'fictional.offsite','site_engineer')
    try:
        with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block',permissions=['geolocation'],geolocation={**NEAR,'accuracy':12}) as ctx:
            a=Screen(ctx,site,timeout=20000,wait_until='domcontentloaded')
            p=a.page
            a.open_view('attendance')
            expect(p.get_by_role('heading',name='Attendance',exact=True)).to_be_visible()
            with p.expect_response(lambda r:r.url.endswith('/api/attendance/check-in') and r.request.method=='POST') as response:
                p.locator('#mainContent [data-at-in]').tap()
            assert response.value.ok,response.value.text()
            expect(p.locator('#mainContent').get_by_text('Waiting for approval',exact=True)).to_be_visible()
            assert site.get('/api/attendance/today').json()['me']['state']=='waiting'
            assert not a.errors,a.errors
            with SessionLocal() as db:
                ev=db.scalar(select(CheckInEvidence))
                assert ev.photo is None
            with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block',permissions=['geolocation'],geolocation={**FAR,'accuracy':12}) as oc:
                os=Screen(oc,other,timeout=20000,wait_until='domcontentloaded')
                op=os.page
                os.open_view('attendance')
                op.locator('#mainContent [data-at-in]').tap()
                expect(op.get_by_role('button',name='Take a selfie',exact=True)).to_be_visible()
                assert other.get('/api/attendance/today').json()['me'] is None
                # An unreadable image must not send a check-in, and the person can retry.
                with op.expect_file_chooser() as bad:
                    op.get_by_role('button',name='Take a selfie',exact=True).tap()
                bad.value.set_files({'name':'unreadable.png','mimeType':'image/png','buffer':b'fictional unreadable image'})
                expect(op.get_by_text('The selfie could not be read. Take it again.',exact=True)).to_be_visible()
                assert other.get('/api/attendance/today').json()['me'] is None
                expect(op.get_by_role('button',name='Take a selfie',exact=True)).to_be_visible()
                # Upload only a fictional generated test image, not a person's photo.
                with op.expect_file_chooser() as fc:
                    op.get_by_role('button',name='Take a selfie',exact=True).tap()
                with op.expect_response(lambda r:r.url.endswith('/api/attendance/check-in') and r.request.method=='POST') as photo:
                    fc.value.set_files({'name':'fictional.png','mimeType':'image/png','buffer':base64.b64decode(SELFIE)})
                assert photo.value.ok,photo.value.text()
                expect(op.locator('#mainContent').get_by_text('Waiting for approval',exact=True)).to_be_visible()
                assert not os.errors,os.errors
                with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as ac:
                    owner=Screen(ac,admin,timeout=20000,wait_until='domcontentloaded')
                    q=owner.page
                    owner.open_view('attendance')
                    q.get_by_role('tab',name='To approve (2)',exact=True).click()
                    rows=q.locator('.at-list li')
                    expect(rows).to_have_count(2)
                    near=rows.filter(has_text='Site.Att')
                    far=rows.filter(has_text='Fictional.Offsite')
                    expect(near.get_by_text('In the office',exact=True)).to_be_visible()
                    expect(near.locator('img')).to_have_count(0)
                    expect(far.get_by_text('Outside the office',exact=True)).to_be_visible()
                    expect(far.locator('img')).to_be_visible()
                    for row in (near,far):
                        with q.expect_response(lambda r:r.url.endswith('/api/attendance/decide') and r.request.method=='POST') as r:
                            row.get_by_role('button',name='Approve',exact=True).tap()
                        assert r.value.ok,r.value.text()
                    assert admin.get('/api/attendance/board').json()['waiting']==[]
                    assert not owner.errors,owner.errors
                for current,client in ((a,site),(os,other)):
                    current.page.reload(wait_until='domcontentloaded',timeout=60000)
                    expect(current.page.locator('#mainContent :is(h1,#chatInput)').first).to_be_visible(timeout=20000)
                    current.open_view('attendance')
                    expect(current.page.locator('#mainContent').get_by_text('Approved',exact=True)).to_be_visible()
                    assert client.get('/api/attendance/today').json()['me']['state']=='approved'
                with SessionLocal() as db:
                    assert len(db.scalars(select(CheckIn)).all())==2
                print(width,'office one-tap; outside fictional image; owner approval and employee reload correct')
    finally:
        other.close()
