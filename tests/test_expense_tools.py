"""Plan step 22: split a bill across projects, copy an expense, add many at once. Fictional data."""
import pytest
from studioos import expense_tools as et
from studioos.db import FinanceExpense, SessionLocal
from sqlalchemy import select, func
from tests.conftest import approved_form, write
from tests.test_finance_expense import expense_data
from tests.test_money_document_dates import draft
from tests.test_v098_universal_accounting import finance_setup, save


def test_split_maths_refuses_what_does_not_add_up():
    common = {'total_paise': 10_000, 'date': '2026-08-31', 'note': 'x'}
    ok = et.split_payloads(common, [{'project_id': 1, 'amount_paise': 6_000}, {'project_id': 2, 'amount_paise': 4_000}], 'batch-0001')
    assert [p['amount_paise'] for p in ok] == [6_000, 4_000] and ok[0]['request_key'] != ok[1]['request_key']
    for shares, why in (([{'project_id': 1, 'amount_paise': 6_000}, {'project_id': 2, 'amount_paise': 3_999}], 'add up'),
                        ([{'project_id': 1, 'amount_paise': 5_000}, {'project_id': 1, 'amount_paise': 5_000}], 'twice')):
        with pytest.raises(ValueError, match=why):
            et.split_payloads(common, shares, 'batch-0001')
    with pytest.raises(ValueError):
        et.split_payloads({**common, 'lines': []}, [{'project_id': 1, 'amount_paise': 5_000}, {'project_id': 2, 'amount_paise': 5_000}], 'batch-0001')
    with pytest.raises(ValueError):
        et.bulk_payloads([{'request_key': 'x'}], 'batch-0001')


def test_bulk_and_clone_make_ordinary_expenses(admin):
    company = finance_setup(admin)
    base = expense_data(admin, company, amount_paise=12_345)
    first = save(admin, draft(admin, 'finance_expense', base).json())
    clone = write(admin, 'post', f"/api/books/expenses/{first['id']}/clone", {'date': '2026-09-02', 'request_key': 'fictional-clone-0001'})
    assert clone.status_code == 200, clone.text
    assert write(admin, 'post', f"/api/tickets/{clone.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    one = {k: v for k, v in base.items() if k != 'request_key'}
    r = write(admin, 'post', '/api/books/expenses/bulk', {'batch_key': 'fictional-batch-1', 'expenses': [{**one, 'date': '2026-09-03'}, {**one, 'date': '2026-09-04', 'amount_paise': 500}]})
    assert r.status_code == 200 and r.json()['expense_count'] == 2, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    again = write(admin, 'post', '/api/books/expenses/bulk', {'batch_key': 'fictional-batch-1', 'expenses': [{**one, 'date': '2026-09-03'}]})
    assert again.status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 4
    bad = write(admin, 'post', '/api/books/expenses/bulk', {'batch_key': 'fictional-batch-2', 'expenses': [{**one, 'date': '2026-09-03'}, {**one, 'amount_paise': -5}]})
    assert bad.status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 4


def test_split_posts_one_expense_per_project(admin):
    from studioos.db import Project
    company = finance_setup(admin)
    ids = []
    for name in ('Fictional Project A', 'Fictional Project B'):
        assert approved_form(admin, 'post', '/api/projects', {'name': name, 'budget': '1000000'}).status_code == 200
        with SessionLocal() as db:
            ids.append(db.scalar(select(Project.id).where(Project.name == name)))
    base = expense_data(admin, company)
    common = {k: v for k, v in base.items() if k not in ('request_key', 'amount_paise')} | {'total_paise': 10_001}
    r = write(admin, 'post', '/api/books/expenses/split', {'common': common, 'batch_key': 'fictional-split-1',
              'shares': [{'project_id': ids[0], 'amount_paise': 6_001}, {'project_id': ids[1], 'amount_paise': 4_000}]})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    with SessionLocal() as db:
        rows = db.scalars(select(FinanceExpense).order_by(FinanceExpense.id)).all()
        assert sorted((e.project_id, e.amount_paise) for e in rows) == sorted([(ids[0], 6_001), (ids[1], 4_000)])


def test_filters_import_and_inbox_matching(admin):
    from studioos.db import IntakeItem
    company = finance_setup(admin)
    base = expense_data(admin, company, amount_paise=12_345)
    first = save(admin, draft(admin, 'finance_expense', base).json())
    me = admin.get('/api/auth/me').json()['user']['id']
    got = admin.get(f'/api/books/expenses?entity_id={company}&submitted_by={me}&date_from=2026-08-01&date_to=2026-08-31&q=site').json()['expenses']
    assert [e['id'] for e in got] == [first['id']] and got[0]['submitted_by']
    assert admin.get(f'/api/books/expenses?entity_id={company}&submitted_by={me + 99}').json()['expenses'] == []
    assert admin.get(f'/api/books/expenses?entity_id={company}&billing=unbilled').json()['expenses'] == []
    assert len(admin.get(f'/api/books/expenses?entity_id={company}&billing=non_billable').json()['expenses']) == 1
    assert admin.get(f'/api/books/expenses?entity_id={company}&billing=weird').status_code == 422
    # inbox: a message whose text shows the amount is suggested; one that shows another amount is not
    with SessionLocal() as db:
        db.add(IntakeItem(source='email', filename='bill.pdf', text='Total payable Rs 123.45 only', status='new'))
        db.add(IntakeItem(source='email', filename='other.pdf', text='Total payable 1,234.50', status='new'))
        db.commit()
    m = admin.get(f'/api/books/expenses/inbox-matches?entity_id={company}').json()['matches']
    assert len(m) == 1 and [c['filename'] for c in m[0]['candidates']] == ['bill.pdf']
    # CSV import
    sh = {'entity_id': company, 'paid_through_id': base['paid_through_id'], 'expense_account_id': base['expense_account_id'], 'vendor_id': base['vendor_id'], 'batch_key': 'fictional-import-1'}
    csv = 'date,amount,note\n2026-09-01,"1,200.50",Fictional tea\n2026-09-02,300,Fictional cab\n'
    p = write(admin, 'post', '/api/books/expenses/import', {**sh, 'csv_text': csv, 'preview': True})
    assert p.status_code == 200 and p.json()['total_paise'] == 150_050
    bad = write(admin, 'post', '/api/books/expenses/import', {**sh, 'csv_text': 'date,amount\n2026-09-01,-5\n', 'preview': True})
    assert bad.status_code == 422
    r = write(admin, 'post', '/api/books/expenses/import', {**sh, 'csv_text': csv})
    assert r.status_code == 200 and r.json()['expense_count'] == 2, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 3
