"""What a screen asks before a money form goes for approval, and the choices that keep the books right. Fictional data only."""
import datetime as dt

from sqlalchemy import select

from studioos import chart_of_accounts, fixed_assets, send_checks
from studioos.db import ApprovalTicketItem, FinancePurchaseOrder, GLAccount, GLJournal, Party, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_quote_invoiced_once import _accepted_quote


def asked(kind, data):
    with SessionLocal() as db:
        return ' '.join(send_checks.questions(db, kind, data))


def test_a_transfer_that_empties_an_account_is_asked_about(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        cash = GLAccount(entity_id=entity_id, code='FCASH', name='Fictional Cash Box', kind='cash', active=True, posting_allowed=True)
        db.add(cash); db.commit()
        data = {'entity_id': entity_id, 'from_account_id': cash.id, 'amount_paise': 500_000, 'transfer_date': dt.date.today().isoformat()}
    assert 'Fictional Cash Box holds ₹0. This transfer of ₹5,000 would take it to −₹5,000.' in asked('finance_transfer', data)
    assert 'holds' not in asked('finance_transfer', {**data, 'amount_paise': 0})


def test_money_dated_before_the_books_or_last_year_is_asked_about(admin, monkeypatch):
    entity_id, *_ = _setup_company_and_vendor(admin)
    monkeypatch.setattr(chart_of_accounts, 'local_today', lambda: dt.date(2026, 12, 26))
    data = {'entity_id': entity_id, 'date': '2025-03-01', 'amount_paise': 45_000}
    assert 'earlier financial year (24-25)' in asked('finance_expense', data)
    assert asked('finance_expense', {**data, 'date': '2026-05-01'}) == ''
    with SessionLocal() as db:      # the books begin on 1 December 2026
        db.add(GLJournal(entity_id=entity_id, ticket_id=1, source_event='OPENING_BALANCES', source_id=entity_id, event_key='fict-open',
                         policy_version=1, status='posted', entry_date='2026-12-01'))
        db.flush()
        said = send_checks.questions(db, 'finance_transfer', {'entity_id': entity_id, 'transfer_date': '2026-11-20'})
        db.rollback()
    assert 'before your books begin (1 Dec 2026)' in said[0] and 'counted twice' in said[0]


def test_old_gst_rates_and_missing_addresses_are_named(admin):
    entity_id, invoice = _accepted_quote(admin)
    body = invoice('FICT-ADDR-1')
    said = asked('sales_invoice', {**body, 'lines': [{**body['lines'][0], 'tax_rate_bps': 2800}]})
    assert 'GST at 28% ended for most goods and services' in said and 'should carry both addresses' in said
    assert 'GST at' not in asked('sales_invoice', body) or body['lines'][0].get('tax_rate_bps') in (1200, 2800)
    with SessionLocal() as db:
        db.get(Party, body['client_id']).billing_address = '1 Fictional Street, Bengaluru'
        db.commit()
    assert 'the client’s address' not in asked('sales_invoice', body)


def test_a_task_that_starts_late_is_asked_about(admin, monkeypatch):
    monkeypatch.setattr(chart_of_accounts, 'local_today', lambda: dt.date(2026, 12, 26))
    assert 'has already passed' in asked('create_task', {'title': 'Fictional task', 'due_date': '2026-12-10'})
    assert asked('create_task', {'title': 'Fictional task', 'due_date': '2026-12-26'}) == ''


def test_a_bill_for_an_order_is_the_projects_cost(admin):
    entity_id, vendor_id, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        po = FinancePurchaseOrder(entity_id=entity_id, supplier_id=vendor_id, project_id=proj_id, po_number='FICT-PO-9', amount_paise=100_000,
                                  status='approved', ticket_id=1)
        db.add(po); db.commit(); po_id = po.id
    assert next(p for p in admin.get('/api/books/bill-options').json()['purchase_orders'] if p['id'] == po_id)['project_id'] == proj_id
    r = write(admin, 'post', '/api/books/bills', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'po_id': po_id, 'invoice_number': 'FICT-PO-BILL', 'bill_date': '2026-09-05',
        'due_date': '2026-09-15', 'payment_terms_days': 10, 'amount_paise': 60_000,
        'lines': [{'account_id': exp_id, 'project_id': None, 'description': 'Laminate', 'amount_paise': 60_000}]})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        item = db.scalar(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == r.json()['ticket_id']))
        assert item.after_data['lines'][0]['project_id'] == proj_id


def test_a_fixed_asset_needs_the_right_kind_of_accounts(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        made = {n: GLAccount(entity_id=entity_id, code=c, name=n, kind=k, active=True, posting_allowed=True) for c, n, k in (
            ('F1', 'Fictional Bank', 'bank'), ('F2', 'Fictional Equipment', 'asset'), ('F3', 'Fictional Bad Debts', 'expense'),
            ('F4', 'Fictional Depreciation', 'expense'), ('F5', 'Fictional Accumulated Depreciation', 'asset'))}
        db.add_all(made.values()); db.commit()
        ids = {n: a.id for n, a in made.items()}
    body = {'entity_id': entity_id, 'name': 'Fictional Laptop', 'purchase_date': '2026-12-01', 'cost_paise': 6_000_000, 'method': 'slm', 'life_months': 36,
            'asset_account_id': ids['Fictional Equipment'], 'expense_account_id': ids['Fictional Depreciation'], 'accum_account_id': ids['Fictional Accumulated Depreciation']}
    for key, name in (('asset_account_id', 'Fictional Bank'), ('accum_account_id', 'Fictional Bad Debts')):
        r = write(admin, 'post', '/api/books/fixed-assets', {**body, key: ids[name]})
        assert r.status_code == 422 and name in r.json()['detail'], r.text
    with SessionLocal() as db:
        assert 'usually has an expense account of its own' in ' '.join(fixed_assets.account_doubts(db, {**body, 'expense_account_id': ids['Fictional Bad Debts']}))
        assert 'Accumulated Depreciation' not in ' '.join(fixed_assets.account_doubts(db, body))
    assert write(admin, 'post', '/api/books/fixed-assets', body).status_code == 200
