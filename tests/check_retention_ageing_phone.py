"""Exact app report and CSV agree with approved retention terms; fictional data."""
import csv
import io
import pytest
from playwright.sync_api import expect
from .check_screens_smoke import Screen,browser
from .test_quote_invoiced_once import _accepted_quote
from .test_m2_bill_form import _setup_company_and_vendor
from .test_retention import _post

@pytest.mark.parametrize('width',[360,390])
@pytest.mark.parametrize('kind',['ar','ap'])
def test_retention_ageing_phone(admin,browser,width,kind):
    if kind=='ar':
        entity,invoice=_accepted_quote(admin)
        _post(admin,'/api/sales/invoices',{**invoice('FICT-RET-UI'),'retention_paise':5000,'retention_due_date':'2027-06-30'})
        total,held,late=50000,5000,45000
        asof='2027-01-05'
    else:
        entity,vid,exp,_,project=_setup_company_and_vendor(admin)
        _post(admin,'/api/books/bills',{'entity_id':entity,'supplier_id':vid,'invoice_number':'FICT-RET-UI','bill_date':'2026-09-05','due_date':'2026-09-15','payment_terms_days':10,'amount_paise':30000,'retention_paise':3000,'retention_due_date':'2027-03-31','lines':[{'account_id':exp,'project_id':project,'description':'Fictional carpentry','amount_paise':30000}]})
        total,held,late=30000,3000,27000
        asof='2026-10-01'
    endpoint=f'/api/books/reports/{kind}-ageing?entity_id={entity}&as_of={asof}'
    result=admin.get(endpoint)
    assert result.is_success,result.text
    report=result.json()
    buckets=report['ageing']
    actual_late=sum(v for k,v in buckets.items() if k!='not_due')
    with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as ctx:
        s=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        p=s.page
        p.reload(wait_until='domcontentloaded')
        expect(p.locator('#mainContent :is(h1,#chatInput)').first).to_be_visible(timeout=20000)
        s.open_view('reports')
        expect(p.locator('#reportPicker')).to_be_visible()
        p.locator('#reportPicker').select_option(kind)
        expect(p.locator('#rpTo')).to_be_visible()
        p.locator('#rpTo').fill(asof)
        p.locator('#rpTo').dispatch_event('change')
        body=p.locator('#rpReportBody')
        expect(body).to_contain_text(f'as of {asof}',timeout=20000)
        tiles=body.locator('.v-tile')
        shown={t.locator('.v-tile-label').inner_text():t.locator('.v-tile-value').inner_text() for t in tiles.all()}
        print(kind,width,'date',asof,'API',buckets,'UI',shown,flush=True)
        assert not s.errors,s.errors
    csvr=admin.get(f'/api/books/reports/export.csv?kind={kind}-ageing&entity_id={entity}&as_of={asof}')
    assert csvr.is_success,csvr.text
    rows=list(csv.reader(io.StringIO(csvr.text)))
    print('csv total row:',rows[-1],flush=True)
    assert sum(buckets.values())==total
    assert (buckets['not_due'],actual_late)==(held,late),f'Expected ₹{held/100:.2f} not due and ₹{late/100:.2f} overdue; actual {buckets}, UI {shown}, CSV {rows[-1]}'
    assert shown['Not due yet'].replace('₹','').replace(',','').strip() in {f'{held/100:.2f}',f'{held/100:g}'}
    assert shown['Overdue'].replace('₹','').replace(',','').strip() in {f'{late/100:.2f}',f'{late/100:g}'}
    assert rows[-1][1]==f'{held/100:.2f}' and rows[-1][-1]==f'{total/100:.2f}'
