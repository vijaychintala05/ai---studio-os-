"""Boxes that read StudioOS itself, plain words for accounts and tax sections, and task moves that wait for a yes. Fictional data only."""
import datetime as dt
from types import SimpleNamespace

from sqlalchemy import select

from studioos import bookkeeping_find, live_reports, project_question, tax_engine
from studioos.db import FinanceExpense, FinancePurchaseOrder, GLAccount, Project, ProjectMember, SessionLocal, Task, User
from studioos.money_format import account_label
from studioos.tickets import waiting_task_moves
from tests.conftest import approved_form, write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_v063_section3 import staff_client
from tests.test_v098_universal_accounting import finance_setup, propose, save


def person(role):
    return SimpleNamespace(id=0, role=role, username=f'fict_{role}')


def test_a_box_is_offered_only_to_the_roles_that_may_read_it():
    owner, designer = ({r['key'] for r in live_reports.listed(person(role))} for role in ('admin', 'architect'))
    assert {'live_client_dues', 'live_supplier_dues', 'live_bank_balances', 'leave_waiting', 'attendance_this_month'} <= owner
    assert not {k for k in designer if 'dues' in k or 'bank' in k or 'expenses' in k}
    assert live_reports.answer(person('admin'), 'Expenses this month by project') == 'live_expenses_by_project'
    assert live_reports.answer(person('architect'), 'Expenses this month by project') is None


def test_every_box_runs_on_an_empty_studio_and_refuses_the_wrong_role(admin):
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.username == 'admin'))
        for box in live_reports.listed(owner):
            out = live_reports.run(db, owner, box['key'])
            assert out['live'] and out['matched'] == len(out['rows']) and out['title'], box['key']
        for key, role in (('live_bank_balances', 'architect'), ('no_such_box', 'admin')):
            try:
                live_reports.run(db, person(role), key)
            except ValueError as error:
                assert 'not open to your role' in str(error)
            else:
                raise AssertionError(key)


def test_an_expense_recorded_this_month_is_in_the_box(admin, monkeypatch):
    company = finance_setup(admin)
    from tests.test_access_sweep import expense_data
    save(admin, propose(admin, 'finance_expense', expense_data(admin, company, note='Fictional tea', amount_paise=12_300)))
    with SessionLocal() as db:
        day = dt.date.fromisoformat(db.scalar(select(FinanceExpense.date)))
        monkeypatch.setattr(live_reports, 'local_today', lambda: day)
        rows = live_reports.LIVE['live_expenses_by_account'][2](db, db.scalar(select(User).where(User.username == 'admin')))
        assert [r['values'] for r in rows['rows']] == [['₹123']]
        monkeypatch.setattr(live_reports, 'local_today', lambda: day + dt.timedelta(days=40))
        assert live_reports.LIVE['live_expenses_by_account'][2](db, db.scalar(select(User).where(User.username == 'admin')))['rows'] == []


def test_an_account_made_by_the_program_shows_its_name_only():
    assert account_label(SimpleNamespace(code='STAFF_OWED_8', name='Owed to staff')) == 'Owed to staff'
    assert account_label(SimpleNamespace(code='5000', name='Materials')) == '5000 Materials'


def test_tds_is_named_under_the_law_of_the_bills_day():
    assert tax_engine.tds_words('194C', '2026-04-01') == 'section 393 (earlier 194C)'
    assert tax_engine.tds_words('194J_TECH', '2026-12-01') == 'section 393 (earlier 194J)'
    assert tax_engine.tds_words('194C', '2026-03-31') == 'section 194C'


def test_a_role_without_money_is_told_so_however_profit_is_asked(admin):
    with SessionLocal() as db:
        for words in ('How much profit on Fictional House?', 'show project profit', 'What profit are we making'):
            assert 'does not include' in project_question.answer(db, person('architect'), words)['text'], words
        assert project_question.answer(db, person('architect'), 'Create a task to check the profit sheet') is None
        assert project_question.answer(db, person('admin'), 'show project profit') is None      # the usual reader answers the owner


def test_moving_a_task_again_takes_back_the_request_still_waiting(admin):
    assert approved_form(admin, 'post', '/api/projects', {'name': 'Fictional House', 'budget': '100000'}).status_code == 200
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id))
    assert approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional tiling'}).status_code == 200
    with SessionLocal() as db:
        task = db.scalar(select(Task.id))
    uid, staff = staff_client(admin, 'fictsite', 'site_engineer')
    with SessionLocal() as db:
        db.add(ProjectMember(project_id=pid, user_id=uid))
        db.commit()
    r = write(staff, 'post', f'/api/tasks/{task}/transition', {'status': 'done'})
    assert r.status_code == 200 and not r.json()['applied'], r.text
    with SessionLocal() as db:
        assert waiting_task_moves(db) == {task: 'done'}
    assert next(t for t in staff.get('/api/tasks').json() if t['id'] == task)['waiting_status'] == 'done'
    assert write(staff, 'post', f'/api/tasks/{task}/transition', {'status': 'blocked'}).json()['applied']      # they change their mind
    with SessionLocal() as db:
        assert waiting_task_moves(db) == {} and db.get(Task, task).status == 'blocked'


def test_an_order_is_found_by_its_number(admin):
    entity_id, vendor_id, _, _, project_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        db.add(FinancePurchaseOrder(entity_id=entity_id, supplier_id=vendor_id, project_id=project_id, po_number='FICT-PO-9', amount_paise=100_000,
                                    status='approved', ticket_id=1))
        db.flush()
        owner = db.scalar(select(User).where(User.username == 'admin'))
        found = bookkeeping_find.find_money(db, owner, 'FICT-PO')
        assert [h['title'] for h in found] == ['Purchase order FICT-PO-9'] and '1,000' in found[0]['detail']
        assert bookkeeping_find.find_money(db, person('architect'), 'FICT-PO') == []
        db.rollback()


def test_a_site_expense_asks_the_kind_of_cost(admin, monkeypatch):
    from studioos.site_expense import account_for_kind, site_kinds
    entity_id, *_ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        db.add_all([GLAccount(entity_id=entity_id, code=c, name=n, kind='expense', active=True, posting_allowed=True)
                    for c, n in (('F1', 'Fictional Transport'), ('F2', 'Bad Debts'), ('F3', 'Office Rent'))])
        db.flush()
        names = {k['name']: k['id'] for k in site_kinds(db, entity_id)}
        assert 'Fictional Transport' in names and not {'Bad Debts', 'Office Rent'} & set(names)
        usual = db.scalar(select(GLAccount.id).where(GLAccount.kind == 'expense', GLAccount.entity_id == entity_id))
        assert account_for_kind(db, usual, None) == usual and account_for_kind(db, usual, names['Fictional Transport']) == names['Fictional Transport']
        rent = db.scalar(select(GLAccount.id).where(GLAccount.code == 'F3'))
        try:
            account_for_kind(db, usual, rent)
        except ValueError as error:
            assert 'kind of cost' in str(error)
        else:
            raise AssertionError('Office rent is not a site cost')
        db.rollback()


def test_the_first_steps_see_the_accounts_once_they_are_there(admin):
    from studioos.home_routes import first_steps
    entity_id, *_ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        db.query(GLAccount).filter(GLAccount.kind == 'income').update({'kind': 'expense'})
        assert first_steps(db)['accounts'] is False and first_steps(db)['company'] is True
        db.add(GLAccount(entity_id=entity_id, code='FINC', name='Fictional design fees', kind='income', active=True, posting_allowed=True))
        db.flush()
        assert first_steps(db)['accounts'] is True and first_steps(db)['opening'] is False
        db.rollback()
