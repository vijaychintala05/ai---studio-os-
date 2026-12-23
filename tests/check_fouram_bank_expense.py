import pytest
from playwright.sync_api import expect
from .check_screens_smoke import Screen, browser
from .test_v0914_chart_of_accounts import books
from .test_v098_universal_accounting import propose, save, vendor
from .test_v0910_inventory_reconciliation import evidence_doc
from .test_money_pages_api import approve
from .conftest import write, approved_form
from studioos.db import SessionLocal, FinanceExpense
from sqlalchemy import select

@pytest.mark.parametrize('width',[360,390])
@pytest.mark.parametrize('with_rule',[False,True])
def test_bank_expense_handoff_uses_selected_company(admin,browser,tmp_path,monkeypatch,width,with_rule):
    _, a=books(admin)
    b=save(admin,propose(admin,'finance_setup',{
        'state_code':'29','entity_name':'Fictional Other Studio','expense_code':'5000',
        'ap_code':'2100','bank_code':'1000','bank_name':'Fictional Other Bank','bank_masked':'****1234'}))['id']
    save(admin,propose(admin,'finance_install_chart',{'entity_id':b,'standard':'india_interiors'}))
    supplier=vendor(admin)
    previous,target=(b,a) if with_rule else (a,b)
    project_a=approved_form(admin,'post','/api/projects',{'name':'Fictional A Project','company_id':a}).json()['id']
    project_b=approved_form(admin,'post','/api/projects',{'name':'Fictional B Project','company_id':b}).json()['id']
    project=project_a if target==a else project_b
    other_project=project_b if target==a else project_a
    companies=admin.get('/api/books/home').json()['companies']
    bank=next(c for c in companies if c['entity_id']==target)['banks'][0]
    opts=admin.get(f'/api/finance-ledger/entry-form/{target}').json()
    recipe=next(r for r in opts['recipes'] if r['key']=='expense')
    account=recipe['items'][0]['id']
    if with_rule:
        approve(admin,write(admin,'post','/api/books/bank-rules',{'entity_id':target,'bank_id':bank['id'],'match_text':'tempo','direction':'outflow','suggested_account_id':account,'suggested_project_id':project}))
    approve(admin,write(admin,'post',f'/api/books/bank-feed/{bank["id"]}/import-csv',{
        'csv_text':'Date,Reference,Narration,Debit,Credit\n12/11/2026,FICT-UTR-B,FICTIONAL TEMPO HIRE,500.00,\n12/11/2026,FICT-UTR-C,FICTIONAL OTHER PURCHASE,200.00,\n',
        'evidence_document_id':evidence_doc(tmp_path,monkeypatch)}))
    with browser.new_context(service_workers='block',viewport={'width':width,'height':844},is_mobile=True,has_touch=True) as context:
        screen=Screen(context,admin,timeout=20000,wait_until='domcontentloaded')
        p=screen.page
        screen.open_view('chart')
        p.locator('#coaCompany').select_option(str(previous))
        expect(p.locator('#coaCompany')).to_have_value(str(previous))
        screen.ready()
        screen.open_view('bankfeed')
        p.locator('#bfCompany').select_option(str(target))
        expect(p.locator('#bfBank')).to_have_value(str(bank['id']))
        expect(p.locator('[data-bf-line]')).to_have_count(2)
        p.get_by_role('searchbox',name='Search statement lines').fill('tempo')
        expect(p.locator('[data-bf-line]')).to_have_count(1)
        expect(p.locator('[data-bf-line]')).to_contain_text('FICTIONAL TEMPO HIRE')
        p.locator('[data-bf-line] summary').click()
        p.get_by_role('button',name='+ Record expense').click()
        form=p.locator('#moneyEntryForm')
        expect(form).to_be_visible()
        expect(form.locator('[name="amount"]')).to_have_value('500.00')
        expect(form.locator('[name="reference"]')).to_have_value('')
        expect(form.locator('[name="note"]')).to_have_value('FICTIONAL TEMPO HIRE · FICT-UTR-B')
        found=p.evaluate('state.moneyEntry.options.entity_id')
        through=form.locator('[name="paid_through_id"]').input_value()
        print(f'width={width} expected_company={target} actual_company={found} expected_bank={bank["gl_account_id"]} actual_field={through}')
        assert admin.get('/api/finance-ledger/journals/'+str(a)).json()==[]
        assert admin.get('/api/finance-ledger/journals/'+str(b)).json()==[]
        assert found==target and through==str(bank['gl_account_id']),'Wrong company or paying bank on expense handoff'

        expect(form.locator('[name="project_id"]')).to_have_value(str(project) if with_rule else '')
        expect(form.locator(f'[name="project_id"] option[value="{other_project}"]')).to_have_count(0)
        expect(form.locator('[name="date"]')).to_have_value('2026-11-12')
        if with_rule:
            expect(form.locator('[name="expense_account_id"]')).to_have_value(str(account))
        else:
            form.locator('[name="expense_account_id"]').select_option(str(account))
        form.locator('[name="vendor_id"]').select_option(str(supplier))
        with p.expect_response(lambda r:r.url.endswith('/api/finance-ledger/proposals') and r.request.method=='POST') as result:
            form.get_by_role('button',name='Send for approval',exact=True).click()
        response=result.value
        assert response.ok,response.text()
        assert admin.get('/api/finance-ledger/journals/'+str(target)).json()==[]
        assert admin.get('/api/finance-ledger/journals/'+str(previous)).json()==[]
        saved=save(admin,response.json())
        with SessionLocal() as db:
            expenses=db.scalars(select(FinanceExpense)).all()
            assert len(expenses)==1
            x=expenses[0]
            assert (x.entity_id,x.paid_through_id,x.amount_paise,x.project_id)==(target,bank['gl_account_id'],50000,project if with_rule else None)
        journals=admin.get('/api/finance-ledger/journals/'+str(target)).json()
        assert len(journals)==1
        assert sorted((line['side'],line['amount_paise']) for line in journals[0]['lines'])==[('credit',50000),('debit',50000)]
        assert admin.get('/api/finance-ledger/journals/'+str(previous)).json()==[]
