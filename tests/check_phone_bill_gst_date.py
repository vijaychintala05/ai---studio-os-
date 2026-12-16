import pytest
from playwright.sync_api import Page,expect
from studioos.db import SessionLocal
from studioos.period_models import PartyTaxProfile
from .check_screens_smoke import Screen,browser
from .test_zoho_bookkeeping import _setup_with_chart
from .test_bill_reverse_charge import _vendor

@pytest.mark.parametrize('width',[360,390])
def test_bill_date_updates_guidance(admin,browser,width,monkeypatch):
    old=Page.goto
    monkeypatch.setattr(Page,'goto',lambda self,url,**kw:old(self,url,wait_until='domcontentloaded',timeout=30000))
    _setup_with_chart(admin)
    supplier=_vendor('Fictional two-rate plywood supplier',treatment='unregistered')
    with SessionLocal() as db:
        db.add(PartyTaxProfile(party_id=supplier,registration_type='composition',effective_from='2026-11-01',created_by='fixture'))
        db.commit()
    correct=admin.get(f'/api/books/suppliers/{supplier}/gst-treatment?date=2026-09-12')
    assert correct.status_code == 200
    assert correct.json()['registration']=='unregistered'
    with browser.new_context(viewport={'width':width,'height':820},has_touch=True,is_mobile=True,service_workers='block') as ctx:
        s=Screen(ctx,admin); p=s.page; s.open_view('books')
        p.get_by_role('button',name='+ Supplier bill',exact=True).tap()
        f=p.locator('#senseDrawer #bkBillForm')
        d=f.locator('[name=bill_date]'); hint=f.locator('#bkGstNote')
        d.fill('2026-11-12')
        f.locator('[name=supplier_id]').select_option(str(supplier))
        expect(hint).to_contain_text('Composition supplier:')
        f.locator('[name=invoice_number]').fill('FICTIONAL-NOT-SUBMITTED')
        d.fill('2026-09-12')
        f.locator('[name=invoice_number]').tap()
        expect(d).to_have_value('2026-09-12')
        expect(f.locator('[name=invoice_number]')).to_have_value('FICTIONAL-NOT-SUBMITTED')
        assert not s.errors, sorted(s.errors)
        expect(hint).to_contain_text('Unregistered supplier:',timeout=2200)
