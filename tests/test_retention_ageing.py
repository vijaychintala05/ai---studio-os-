"""Ageing buckets follow the approved normal and retention due dates, without changing balances."""
from studioos.db import GLAccount, SessionLocal, SalesReceipt, FinanceDirectBill, FinanceDirectBillPayment
from .test_quote_invoiced_once import _accepted_quote
from .test_m2_bill_form import _setup_company_and_vendor
from .test_retention import _post


def _report(admin, entity, kind, day):
    response = admin.get(f'/api/books/reports/{kind}-ageing?entity_id={entity}&as_of={day}')
    assert response.is_success, response.text
    return response.json()


def _check(admin, entity, kind, day, **expected):
    data = _report(admin, entity, kind, day)
    actual = {key: value for key, value in data['ageing'].items() if value}
    assert actual == expected, data
    total = sum(expected.values())
    total_key = 'total_receivable_paise' if kind == 'ar' else 'total_payable_paise'
    row_key = 'by_client' if kind == 'ar' else 'by_supplier'
    assert data[total_key] == total
    for key, amount in data['ageing'].items():
        assert sum(row[key] for row in data[row_key]) == amount
    assert sum(row['total_paise'] for row in data[row_key]) == total


def test_invoice_retention_ages_from_its_own_date_with_partial_receipt(admin):
    entity, invoice = _accepted_quote(admin)
    _post(admin, '/api/sales/invoices', {**invoice('FICT-RET-REPORT'), 'retention_paise': 5000, 'retention_due_date': '2027-06-30'})
    _check(admin, entity, 'ar', '2026-12-15', not_due=50000)
    _check(admin, entity, 'ar', '2026-12-16', not_due=5000, current=45000)
    _check(admin, entity, 'ar', '2027-06-30', not_due=5000, over_90=45000)
    _check(admin, entity, 'ar', '2027-07-01', current=5000, over_90=45000)
    inv=admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]
    with SessionLocal() as db:
        bank=db.query(GLAccount).filter_by(entity_id=entity,kind='bank').first().id
    _post(admin,'/api/sales/receipts',{'invoice_id':inv['id'],'deposit_account_id':bank,'amount_paise':47000,'tds_paise':0,'receipt_date':'2026-12-20','reference':'FICT-RET-RECEIPT'})
    _check(admin, entity,'ar','2026-12-19',not_due=5000,current=45000)
    _check(admin, entity,'ar','2026-12-20',not_due=3000)
    _check(admin, entity,'ar','2027-07-01',current=3000)
    receipt=admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]
    assert receipt['owed_paise']==3000
    with SessionLocal() as db:
        receipt_id=db.query(SalesReceipt.id).filter_by(invoice_id=inv['id']).scalar()
    _post(admin,'/api/universal/proposals',{'kind':'sales_reverse_receipt','evidence':'Fictional duplicate receipt','data':{'receipt_id':receipt_id,'reason':'Fictional duplicate receipt'}})
    _check(admin, entity,'ar','2026-12-20',not_due=5000,current=45000)
    _check(admin, entity,'ar','2027-07-01',current=5000,over_90=45000)


def test_supplier_retention_uses_own_due_date(admin):
    entity,vid,exp,_,project=_setup_company_and_vendor(admin)
    _post(admin,'/api/books/bills',{'entity_id':entity,'supplier_id':vid,'invoice_number':'FICT-RET-REPORT','bill_date':'2026-09-05','due_date':'2026-09-15','payment_terms_days':10,'amount_paise':30000,'retention_paise':3000,'retention_due_date':'2027-03-31','lines':[{'account_id':exp,'project_id':project,'description':'Fictional carpenter','amount_paise':30000}]})
    _check(admin, entity,'ap','2026-09-15',not_due=30000)
    _check(admin, entity,'ap','2026-10-01',not_due=3000,current=27000)
    _check(admin, entity,'ap','2027-03-31',not_due=3000,over_90=27000)
    _check(admin, entity,'ap','2027-04-01',current=3000,over_90=27000)
    with SessionLocal() as db:
        bill_id=db.query(FinanceDirectBill.id).filter_by(entity_id=entity,invoice_number='FICT-RET-REPORT').scalar()
        bank=db.query(GLAccount.id).filter_by(entity_id=entity,kind='bank').scalar()
    _post(admin,'/api/universal/proposals',{'kind':'finance_direct_bill_payment','evidence':'Fictional payment','data':{'bill_id':bill_id,'paid_through_id':bank,'amount_paise':29000,'payment_reference':'FICT-RET-BILL-PAY','payment_date':'2026-10-02','idempotency_key':'fict-ret-bill-pay'}})
    _check(admin, entity,'ap','2026-10-01',not_due=3000,current=27000)
    _check(admin, entity,'ap','2026-10-02',not_due=1000)
    _check(admin, entity,'ap','2027-04-01',current=1000)
    with SessionLocal() as db:
        payment_id=db.query(FinanceDirectBillPayment.id).filter_by(bill_id=bill_id).scalar()
    _post(admin,'/api/universal/proposals',{'kind':'finance_reverse_direct_bill_payment','evidence':'Fictional duplicated payment','data':{'payment_id':payment_id,'reason':'Fictional duplicated payment'}})
    _check(admin, entity,'ap','2026-10-02',not_due=3000,current=27000)
    _check(admin, entity,'ap','2027-04-01',current=3000,over_90=27000)
