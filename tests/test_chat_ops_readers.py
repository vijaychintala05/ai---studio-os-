"""Project budget and workload chat reads use the normal readers."""
from types import SimpleNamespace

from studioos.chat_actions import run_ai_action
from studioos.db import SessionLocal, User
from tests.test_v098_universal_accounting import project


def test_project_budget_returns_screen_numbers(admin, monkeypatch):
    from studioos import budget_routes
    project_id = project(admin)
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(budget_routes, 'money_view', lambda **kw: {
        'contract_value_paise': 100000, 'cost_to_date_paise': 25000, 'approved_time_paise': 5000,
        'expense_basis': 'posted fictional expenses'})
    with SessionLocal() as db:
        reply = run_ai_action(db, db.get(User, user_id), 'project_budget_and_rates', {'project': 'Fictional Project A'}, 1)
    assert '1,000.00' in reply['text'] and '250.00' in reply['text']
    assert 'posted fictional expenses' in reply['text']


def test_workload_requires_inputs_and_uses_screen_reader(monkeypatch):
    from studioos import time_routes
    monkeypatch.setattr(time_routes, 'workload', lambda **kw: {
        'person_known': True, 'warnings': ['Fictional capacity warning'], 'peak_minutes': 480,
        'overloaded_days': ['2026-01-08']})
    user = SimpleNamespace(role='manager')
    ask = run_ai_action(None, user, 'time_workload_read', {}, 1)
    assert 'who' in ask['text'].lower() or 'person' in ask['text'].lower()
    reply = run_ai_action(None, user, 'time_workload_read', {'assignee': 'Fictional Worker', 'due_date': '2026-01-08'}, 1)
    assert 'Fictional capacity warning' in reply['text']
    assert '2026-01-08' in reply['text']


def test_site_role_cannot_read_project_budget():
    reply = run_ai_action(None, SimpleNamespace(role='site_engineer'), 'project_budget_and_rates', {'project': 'Fictional'}, 1)
    assert 'role' in reply['text'].lower() and '₹' not in reply['text']


def test_project_accounting_uses_posted_reader_and_requires_project(admin, monkeypatch):
    from studioos import universal_routes
    project_id = project(admin)
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(universal_routes, 'project_posted_costs', lambda **kw: {
        'posted_material_expense_net_paise': 12345, 'basis': 'Posted fictional entries only'})
    with SessionLocal() as db:
        user = db.get(User, user_id)
        assert 'which project' in run_ai_action(db, user, 'books_project_accounting', {}, 1)['text'].lower()
        result = run_ai_action(db, user, 'books_project_accounting', {'project': 'Fictional Project A'}, 1)
    assert '123.45' in result['text'] and 'Posted fictional entries only' in result['text']


def test_no_petty_cash_does_not_invent_reimbursement_balance(monkeypatch):
    class EmptyDB:
        def scalars(self, query):
            return []
    from studioos.staff_reimbursements import amount_owed
    monkeypatch.setattr('studioos.staff_reimbursements.amount_owed', lambda db, user_id: 5000)
    result = run_ai_action(EmptyDB(), SimpleNamespace(id=1, role='site_engineer'), 'my_petty_cash_and_claims', {}, 1)
    assert '50.00' in result['text']


def test_open_task_summary_excludes_other_people_private_tasks(monkeypatch):
    from studioos import chat_actions_ops, main
    from studioos.access import task_visible
    public = SimpleNamespace(id=1, title='Fictional team task', status='open', project_id=None,
                             deleted_at=None, visibility='team', created_by_id=2, assignee='', collaborators=[])
    private = SimpleNamespace(id=2, title='Fictional private task', status='open', project_id=None,
                              deleted_at=None, visibility='private', created_by_id=2, assignee='', collaborators=[])
    def screen_tasks(*, user, db):
        return [{'title': task.title, 'status': task.status} for task in (public, private)
                if task_visible(user, None, task)]
    monkeypatch.setattr(main, 'get_tasks', screen_tasks)
    user = SimpleNamespace(id=1, role='manager', username='fictional', display_name='Fictional')
    result = chat_actions_ops.handle_projects_and_tasks(None, user, 'tasks')
    assert 'Fictional team task' in result['text']
    assert 'Fictional private task' not in result['text']


def test_open_task_summary_matches_visible_personal_tasks_on_screen(admin):
    from studioos import chat_actions_ops, chat_query
    from studioos.db import SessionLocal, User
    from tests.conftest import write
    from tests.test_personal_tasks_and_panel import _approve_and_commit, _make_logged_in_user

    staff = _make_logged_in_user(admin, 'fictional_task_reader', 'site_engineer', 'Fictional Reader')
    for title, visibility in (('Fictional team task', 'team'), ('Fictional private task', 'private')):
        response = write(admin, 'post', '/api/tasks', {
            'project_id': None, 'task_type': 'personal', 'title': title, 'visibility': visibility})
        assert response.status_code == 200
        _approve_and_commit(admin, response.json()['ticket_id'])
    screen_titles = {row['title'] for row in staff.get('/api/tasks').json()}
    assert 'Fictional team task' in screen_titles and 'Fictional private task' not in screen_titles
    for row in admin.get('/api/tasks').json():
        if row['title'] in ('Fictional team task', 'Fictional private task'):
            response = write(admin, 'post', f"/api/tasks/{row['id']}/comments", {'body': row['title'] + ' comment'})
            assert response.status_code == 200
    user_id = staff.get('/api/auth/me').json()['user']['id']
    with SessionLocal() as db:
        user = db.get(User, user_id)
        answer = chat_actions_ops.handle_projects_and_tasks(db, user, 'tasks')['text']
        lookup, _ = chat_query.query(db, user, {'type': 'system.task', 'fields': ['title']})
        from studioos.chat_converse import records_for
        prompt_records = records_for(db, user, set())
        comments, _ = chat_query.query(db, user, {'type': 'system.task_comment', 'fields': ['note']})
    assert 'Fictional team task' in answer
    assert 'Fictional private task' not in answer
    assert lookup['matched'] == 1
    assert 'Fictional team task' in str(lookup)
    assert 'Fictional private task' not in str(lookup)
    assert 'Fictional team task' in str(prompt_records)
    assert 'Fictional private task' not in str(prompt_records)
    assert 'Fictional team task comment' in str(comments)
    assert 'Fictional private task comment' not in str(comments)


def test_governed_tasks_do_not_expose_another_users_private_personal_task(admin):
    from studioos import chat_query
    from studioos.db import SessionLocal, User
    from tests.conftest import write
    from tests.test_personal_tasks_and_panel import _approve_and_commit, _make_logged_in_user

    staff = _make_logged_in_user(admin, 'fictional_private_owner', 'site_engineer', 'Fictional Owner')
    response = write(staff, 'post', '/api/tasks', {
        'project_id': None, 'task_type': 'personal', 'title': 'Fictional private reminder', 'visibility': 'private'})
    assert response.status_code == 200
    _approve_and_commit(staff, response.json()['ticket_id'])
    assert not any(row['title'] == 'Fictional private reminder' for row in admin.get('/api/tasks').json())
    admin_id = admin.get('/api/auth/me').json()['user']['id']
    staff_id = staff.get('/api/auth/me').json()['user']['id']
    with SessionLocal() as db:
        admin_result, _ = chat_query.query(db, db.get(User, admin_id), {'type': 'system.task', 'fields': ['title']})
        staff_result, _ = chat_query.query(db, db.get(User, staff_id), {'type': 'system.task', 'fields': ['title']})
    assert 'Fictional private reminder' not in str(admin_result)
    assert 'Fictional private reminder' in str(staff_result)


def test_sales_summary_uses_screen_receipt_totals(monkeypatch):
    from studioos import chat_actions_finance, sales_routes
    monkeypatch.setattr(chat_actions_finance, '_first_entity', lambda db: SimpleNamespace(id=1, name='Fictional Studio'))
    monkeypatch.setattr(sales_routes, 'sales_summary', lambda **kw: {
        'collected_paise': 5000, 'unallocated_advance_paise': 2000})
    class FakeDB:
        def scalars(self, query):
            return [SimpleNamespace(id=1, name='Fictional Studio')]
    result = chat_actions_finance.handle_sales_summary(FakeDB(), SimpleNamespace(role='admin'))
    assert '50.00' in result['text'] and '20.00' in result['text']
    assert 'this month' in result['text'].lower()


def test_quotations_use_screen_reader_and_show_acceptance(monkeypatch):
    from studioos import sales_routes
    monkeypatch.setattr(sales_routes, 'list_quotes', lambda **kw: {'quotes': [
        {'quote_number': 'FICT-Q1', 'version': 2, 'accepted': True, 'total_paise': 12500},
        {'quote_number': 'FICT-Q2', 'version': 1, 'accepted': False, 'total_paise': 5000}]})
    result = run_ai_action(None, SimpleNamespace(role='admin'), 'sales_quotes_list', {}, 1)
    assert 'FICT-Q1' in result['text'] and 'accepted' in result['text'].lower()
    assert '125.00' in result['text'] and 'FICT-Q2' in result['text'] and '50.00' in result['text']


def test_period_locks_use_screen_reader_and_manager_gets_no_forbidden_button(monkeypatch):
    from studioos import period_routes, universal_routes
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    monkeypatch.setattr(period_routes, 'locks', lambda **kw: [
        {'year_month': '2026-01', 'area': 'purchases', 'open': True} for _ in range(6)])
    result = run_ai_action(None, SimpleNamespace(role='manager'), 'period_and_tax_read', {}, 1)
    assert '6' in result['text'] and 'Fictional Studio' in result['text']
    assert not result['links']
    assert result['gap']['reason'] == 'page_only'


def test_period_only_question_does_not_log_an_unasked_tax_gap(monkeypatch):
    from studioos import period_routes, universal_routes
    from studioos.chat_actions import chat_action_reply
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    monkeypatch.setattr(period_routes, 'locks', lambda **kw: [])
    result = chat_action_reply(None, SimpleNamespace(role='manager'), 'show period locks', 1)
    assert 'period locks' in result['text'].lower()
    assert 'tax' not in result['text'].lower()
    assert 'gap' not in result


def test_unbilled_expenses_do_not_treat_all_expenses_as_unbilled():
    from studioos.chat_actions_finance import handle_sales_unbilled_expenses
    class FakeDB:
        def scalars(self, query):
            raise AssertionError('must not infer unbilled expenses from all expenses')
    result = handle_sales_unbilled_expenses(FakeDB(), SimpleNamespace(role='admin'))
    assert 'client' in result['text'].lower()
    assert result['links'][0]['view'] == 'sales'


def test_bills_due_without_company_links_to_accounting_setup(monkeypatch):
    from studioos import chat_actions_finance
    monkeypatch.setattr(chat_actions_finance, '_first_entity', lambda db: None)
    result = run_ai_action(None, SimpleNamespace(role='admin'), 'books_bills_due', {}, 1)
    assert 'no company' in result['text'].lower()
    assert result['links'][0]['view'] == 'ledger'


def test_unknown_finance_report_is_not_silently_treated_as_profit_and_loss(monkeypatch):
    from studioos import chat_actions_finance
    monkeypatch.setattr(chat_actions_finance, '_first_entity', lambda db: SimpleNamespace(id=1, name='Fictional Studio'))
    result = chat_actions_finance.handle_books_report(None, SimpleNamespace(role='admin'), 'cash_flow')
    assert 'profit & loss' not in result['text'].lower()
    assert result['links'][0]['view'] == 'reports'


def test_books_trial_balance_uses_real_reader_account_shape(monkeypatch):
    from studioos import accounting_kernel, chat_actions_finance, universal_routes
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    monkeypatch.setattr(accounting_kernel, 'trial_balance', lambda db, entity: {
        'accounts': [{'debit_paise': 10000, 'credit_paise': 10000}]})
    result = chat_actions_finance.handle_books_report(None, SimpleNamespace(role='admin'), 'trial balance')
    assert '100.00' in result['text']


def test_profit_and_loss_dates_match_data_reader(monkeypatch):
    from datetime import date
    from studioos import chat_actions_finance, financial_statements, universal_routes
    seen = {}
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    monkeypatch.setattr(chat_actions_finance, 'local_today', lambda: date(2026, 12, 3))
    def reader(db, entity, **kwargs):
        seen.update(kwargs)
        return {'total_income_paise': 10000, 'total_expense_paise': 0, 'net_profit_paise': 10000}
    monkeypatch.setattr(financial_statements, 'profit_and_loss', reader)
    result = chat_actions_finance.handle_books_report(None, SimpleNamespace(role='admin'), 'pnl')
    assert seen == {'date_from': '2026-04-01', 'date_to': '2026-12-03'}
    assert '2026-04-01 to 2026-12-03' in result['text']


def test_budget_project_followup_in_chat(admin, monkeypatch):
    from studioos import budget_routes
    from tests.conftest import write
    project(admin)
    monkeypatch.setattr(budget_routes, 'money_view', lambda **kw: {
        'contract_value_paise': 100000, 'cost_to_date_paise': 25000, 'approved_time_paise': 5000,
        'expense_basis': 'posted fictional expenses'})
    first = write(admin, 'post', '/api/chat', {'message': 'show project budget'})
    assert 'which project' in first.json()['reply'].lower()
    second = write(admin, 'post', '/api/chat', {'session_id': first.json()['session_id'], 'message': 'Fictional Project A'})
    assert '250.00' in second.json()['reply']


def test_workload_followups_in_chat(admin, monkeypatch):
    from studioos import time_routes
    from tests.conftest import write
    monkeypatch.setattr(time_routes, 'workload', lambda **kw: {
        'person_known': True, 'warnings': ['Fictional capacity warning'], 'peak_minutes': 480, 'overloaded_days': []})
    first = write(admin, 'post', '/api/chat', {'message': 'check team workload'})
    assert 'who' in first.json()['reply'].lower()
    second = write(admin, 'post', '/api/chat', {'session_id': first.json()['session_id'], 'message': 'Fictional Worker'})
    assert 'date' in second.json()['reply'].lower()
    third = write(admin, 'post', '/api/chat', {'session_id': first.json()['session_id'], 'message': '2026-01-08'})
    assert 'Fictional capacity warning' in third.json()['reply']
