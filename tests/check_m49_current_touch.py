import pytest
from tests.check_screens_smoke import Screen, browser, expect
from tests.test_integrity_direct_bills import _bill, _assert_clean
from tests.test_zoho_bookkeeping import _setup_with_chart, _acc_by_code
from tests.test_v098_universal_accounting import propose, save

@pytest.mark.parametrize('width',[360,390])
def test_reference_reversal(admin,browser,width):
    entity,project,supplier=_setup_with_chart(admin)
    bill=_bill(admin,entity,supplier,project,_acc_by_code(entity,'CEMENT'),number='FICT-M49')
    for i,(ref,amount) in enumerate([('FICT-REVERSE-300',30000),('fictional reverse payment',45000)]):
        save(admin,propose(admin,'finance_direct_bill_payment',{'bill_id':bill,'paid_through_id':_acc_by_code(entity,'1000').id,'amount_paise':amount,'payment_reference':ref,'payment_date':'2026-04-15','idempotency_key':f'fict-m49-{i}'}))
    _assert_clean(admin,entity,2265000)
    with browser.new_context(service_workers='block',viewport={'width':width,'height':844},is_mobile=True,has_touch=True) as ctx:
        s=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        p=s.page
        s.open_view('paid')
        for i,(ref,amount) in enumerate([('FICT-REVERSE-300',30000),('fictional reverse payment',45000)]):
            row=p.locator('#mainContent tr').filter(has_text=ref)
            expect(row).to_have_count(1)
            row.get_by_text('Actions',exact=True).tap()
            row.get_by_role('button',name='Reverse payment').tap()
            d=p.locator('#actionDialog')
            expect(d).to_be_visible()
            title=d.locator('#actionDialogTitle').inner_text()
            print(width,ref,title)
            assert ref in title
            d.locator('textarea,input.form-input').fill('Fictional duplicate payment')
            with p.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/universal/proposals')) as draft:
                d.get_by_role('button',name='Draft reversal').tap()
            assert draft.value.ok,draft.value.text()
            _assert_clean(admin,entity,2265000+(30000 if i else 0))
            save(admin,draft.value.json())
            _assert_clean(admin,entity,2265000+(30000 if not i else 75000))
            p.reload(wait_until='domcontentloaded',timeout=60000)
            s.open_view('paid')
            expect(p.locator('#mainContent tr').filter(has_text=ref)).to_have_count(0)
        assert not s.errors,sorted(s.errors)

@pytest.mark.parametrize('width',[360,390])
def test_detail_references_remain_literal_when_cancelling(admin,browser,width):
    from tests.conftest import write
    from tests.test_m3_invoices import _setup_sales_accounts
    from tests.test_pdf_templates import approve

    entity,project,supplier=_setup_with_chart(admin)
    bill=_bill(admin,entity,supplier,project,_acc_by_code(entity,'CEMENT'),number='FICT-M49-DETAIL')
    ref='reverse / committed (ref)'
    bank=_acc_by_code(entity,'1000').id
    save(admin,propose(admin,'finance_direct_bill_payment',{'bill_id':bill,'paid_through_id':bank,'amount_paise':30000,'payment_reference':ref,'payment_date':'2026-04-15','idempotency_key':'fict-m49-detail'}))
    sa=_setup_sales_accounts(entity)
    r=write(admin,'post','/api/sales/invoices',{'entity_id':entity,'client_id':sa['client_id'],'project_id':project,'invoice_number':'FICT-M49-INV','invoice_date':'2026-11-10','due_date':'2026-11-20','supply_type':'intra','ar_account_id':sa['ar_id'],'cgst_account_id':sa['cgst_id'],'sgst_account_id':sa['sgst_id'],'lines':[{'income_account_id':sa['rev_id'],'description':'Fictional fee','sac_hsn':'998391','quantity':1,'rate_paise':100000,'tax_rate_bps':1800}]})
    assert r.is_success,r.text
    approve(admin,r.json()['ticket_id'])
    inv=admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]['id']
    inv_ref='fictional reverse receipt, ref!'
    r=write(admin,'post','/api/sales/receipts',{'invoice_id':inv,'deposit_account_id':bank,'amount_paise':50000,'tds_paise':0,'receipt_date':'2026-11-12','reference':inv_ref})
    assert r.is_success,r.text
    approve(admin,r.json()['ticket_id'])
    with browser.new_context(service_workers='block',viewport={'width':width,'height':844},is_mobile=True,has_touch=True) as ctx:
        s=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        p=s.page
        posted=[]
        p.on('request',lambda request:posted.append(request.url) if request.method=='POST' and request.url.endswith('/api/universal/proposals') else None)
        for view,kind,record,ref in [('paid','bill',bill,'reverse / committed (ref)'),('sales','invoice',inv,inv_ref)]:
            p.evaluate('(view) => switchView(view)',view)
            expect(p.locator('.loading:visible')).to_have_count(0,timeout=20000)
            if view=='sales':
                p.get_by_role('tab',name='Invoices',exact=False).tap()
            opener=p.locator(f'#mainContent [data-dp-open][data-dp-kind="{kind}"][data-dp-id="{record}"]').first
            expect(opener).to_be_visible()
            opener.tap()
            sheet=p.locator('#dpSheet')
            btn=sheet.locator('[data-dp-undo]').filter(has_text='Reverse')
            expect(btn).to_have_count(1)
            expect(btn).to_have_attribute('data-ref',ref)
            btn.tap()
            dialog=p.locator('#actionDialog')
            expect(dialog).to_be_visible()
            expect(dialog.locator('#actionDialogTitle')).to_contain_text(ref)
            dialog.get_by_role('button',name='Cancel').tap()
            expect(dialog).not_to_be_visible()
            expect(btn).to_be_visible()
            sheet.locator('button[data-dp-close]').tap()
        assert posted==[]
        _assert_clean(admin,entity,2310000)
        assert admin.get(f'/api/sales/invoices/{inv}/payment-history').json()['owed_paise']==68000
        assert not s.errors,sorted(s.errors)
