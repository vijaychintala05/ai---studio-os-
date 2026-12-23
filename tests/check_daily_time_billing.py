import pytest
from playwright.sync_api import expect
from studioos.db import SessionLocal,Task
from studioos.accounting_kernel import trial_balance
from .check_screens_smoke import Screen,browser
from .test_quote_invoiced_once import _accepted_quote
from .test_v018_time_app import save,workday

@pytest.mark.parametrize('width',[360,390])
def test_approved_time_invoice_once(admin,browser,width):
    entity,invoice=_accepted_quote(admin)
    data=invoice('FICT-HOURS')
    pid=data['project_id']
    with SessionLocal() as db:
        t=Task(project_id=pid,title='Fictional design');db.add(t);db.commit();tid=t.id
    save(admin,admin,'time_log',{'task_id':tid,'work_date':workday(),'minutes':150})
    eid=admin.get('/api/time/entries').json()[0]['id']
    save(admin,admin,'time_submit',{'entry_id':eid})
    save(admin,admin,'time_approve',{'entry_id':eid})
    save(admin,admin,'time_log',{'task_id':tid,'work_date':workday(1),'minutes':60})
    waiting=lambda:admin.get(f'/api/sales/unbilled-time?project_id={pid}').json()['people']
    invoices=lambda:admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices']
    assert waiting()[0]['hours']==2.5
    with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as ctx:
        s=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded');p=s.page
        def new_invoice():
            s.open_view('sales')
            p.locator('[data-sales-action="invoices"]').tap()
            p.locator('[data-sales-action="invoice"]').tap()
            f=p.locator('[data-sales-form="invoice"]')
            expect(f).to_be_visible()
            f.locator('[name="client_id"]').select_option(str(data['client_id']))
            f.locator('[name="project_id"]').select_option(str(pid))
            return f
        f=new_invoice()
        expect(f.locator('[data-sales-time]')).to_contain_text('2.5 h')
        f.locator('[name="bill_time"]').check()
        row=f.locator('[data-sales-line][data-time-ids]')
        expect(row).to_have_count(1)
        expect(row.locator('[name="quantity"]')).to_have_value('2.5')
        row.locator('[name="rate"]').fill('400')
        row.locator('[name="line_income_account_id"]').select_option(str(data['lines'][0]['income_account_id']))
        row.locator('[name="gst"]').select_option('0')
        f.locator('[name="number"]').fill('FICT-HOURS')
        f.locator('[name="site_state"]').select_option('29')
        with p.expect_response(lambda r:'/api/sales/invoices' in r.url and r.request.method=='POST') as resp:
            f.get_by_role('button',name='Send for approval',exact=True).tap()
        assert resp.value.ok,resp.value.text()
        assert invoices()==[] and waiting()[0]['entry_ids']==[eid]
        approve=p.get_by_role('button',name='Approve & Post')
        expect(approve).to_be_visible(timeout=20000)
        approve.tap()
        p.wait_for_function("!document.querySelector('[data-sales-form=invoice]') || document.querySelector('[data-sales-form=invoice]').hidden",timeout=30000)
        p.wait_for_timeout(12000)
        invs=invoices()
        assert len(invs)==1,invs
        assert invs[0]['subtotal_paise']==100000 and invs[0]['total_paise']==100000,invs
        assert waiting()==[]
        with SessionLocal() as db:
            t=trial_balance(db,entity)
            assert t['total_debit_paise']==t['total_credit_paise']==100000,t
        p.reload(wait_until='domcontentloaded',timeout=60000)
        expect(p.locator('#mainContent :is(h1,#chatInput)').first).to_be_visible(timeout=20000)
        f=new_invoice()
        expect(f.locator('[name="bill_time"]')).to_have_count(0)
        print(width,'approved 2.5 h × ₹400 = ₹1,000; unapproved hour excluded; billed once',flush=True)
        assert len(invoices())==1
        assert not s.errors,s.errors

@pytest.mark.parametrize('width',[360,390])
def test_stale_project_hours_not_shown(admin,browser,width):
    from .conftest import approved_form
    entity,invoice=_accepted_quote(admin)
    a=invoice('FICT-HOURS')['project_id']
    b=approved_form(admin,'post','/api/projects',{'name':'Fictional Other Site','budget':'1000'}).json()['id']
    for pid,minutes in ((a,150),(b,60)):
        with SessionLocal() as db:
            t=Task(project_id=pid,title=f'Fictional design {pid}');db.add(t);db.commit();tid=t.id
        save(admin,admin,'time_log',{'task_id':tid,'work_date':workday(),'minutes':minutes})
        eid=next(e['id'] for e in admin.get('/api/time/entries').json() if e['task_id']==tid)
        save(admin,admin,'time_submit',{'entry_id':eid})
        save(admin,admin,'time_approve',{'entry_id':eid})
    with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as ctx:
        s=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded');p=s.page
        s.open_view('sales');p.locator('[data-sales-action="invoices"]').tap();p.locator('[data-sales-action="invoice"]').tap()
        f=p.locator('[data-sales-form="invoice"]')
        expect(f).to_be_visible()
        pending=[]
        def delay(route):
            if f'project_id={a}' in route.request.url: pending.append(route)
            else: s.relay(route)
        p.route('**/api/sales/unbilled-time?*',delay)
        f.locator('[name="project_id"]').select_option(str(a))
        p.wait_for_timeout(500)
        assert len(pending)==1
        f.locator('[name="project_id"]').select_option(str(b))
        expect(f.locator('[data-sales-time]')).to_contain_text('1 h')
        with p.expect_response(lambda r:f'/api/sales/unbilled-time?project_id={a}' in r.url):
            s.relay(pending.pop())
        p.wait_for_timeout(300)
        expect(f.locator('[data-sales-time]')).to_contain_text('1 h')
        expect(f.locator('[data-sales-time]')).not_to_contain_text('2.5 h')
        f.locator('[name="bill_time"]').check()
        expect(f.locator('[data-sales-line][data-time-ids] [name="quantity"]')).to_have_value('1')
        f.locator('[name="project_id"]').select_option('')
        expect(f.locator('[name="bill_time"]')).to_have_count(0)
        expect(f.locator('[data-sales-line][data-time-ids]')).to_have_count(0)
        expect(f.locator('[data-sales-line]')).to_have_count(1)
        print(width,'late project A response ignored; B 1 h retained; clear project resets line',flush=True)
        assert not s.errors,s.errors
