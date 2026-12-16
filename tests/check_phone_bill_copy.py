import pytest
from playwright.sync_api import Page, expect
from .check_screens_smoke import Screen,browser
from .conftest import write
from .test_zoho_bookkeeping import _acc_by_code,_setup_with_chart,_approve_ticket

@pytest.mark.parametrize('width',[360,390])
def test_copy_supplier_bill_is_editable_at_phone_width(admin,browser,width,monkeypatch):
    old=Page.goto
    monkeypatch.setattr(Page,'goto',lambda self,url,**kw:old(self,url,wait_until='domcontentloaded',timeout=30000))
    entity,project,supplier=_setup_with_chart(admin)
    r=write(admin,'post','/api/books/bills',dict(entity_id=entity,supplier_id=supplier,invoice_number='FICT-COPY-01',bill_date='2026-04-10',due_date='2026-05-10',payment_terms_days=30,supply_type='intra',amount_paise=37498,lines=[dict(account_id=_acc_by_code(entity,'CEMENT').id,project_id=project,description='Fictional sample board',amount_paise=37498,tax_rate_bps=0,quantity=2.5,unit_rate_paise=14999)]))
    assert r.status_code==200,r.text
    _approve_ticket(admin,r.json()['ticket_id'])
    before=admin.get('/api/books/bills-list').json()['bills']
    with browser.new_context(viewport={'width':width,'height':820},has_touch=True,is_mobile=True,service_workers='block') as context:
        screen=Screen(context,admin)
        page=screen.page
        screen.open_view('books')
        page.get_by_role('button',name='All bills',exact=True).tap()
        drawer=page.locator('#senseDrawer')
        drawer.get_by_label('Search supplier or bill number').fill('FICT-COPY-01')
        drawer.get_by_role('button',name='Details',exact=True).tap()
        sheet=page.get_by_role('dialog',name='Bill details')
        expect(sheet.locator('summary').filter(has_text='Record a payment')).to_be_visible()
        sheet.get_by_role('button',name='Copy as new draft').tap()
        form=page.locator('#bkBillForm')
        expect(form.locator('[name=line_desc]')).to_have_value('Fictional sample board')
        expect(form.locator('[name=line_qty]')).to_have_value('2.5')
        expect(form.locator('[name=line_amount]')).to_have_value('374.98')
        number=form.locator('[name=invoice_number]')
        expect(number).to_have_value('')
        expect(drawer).to_be_hidden()
        number.tap()
        expect(number).to_be_focused()
        assert not screen.errors,sorted(screen.errors)
    assert admin.get('/api/books/bills-list').json()['bills']==before
