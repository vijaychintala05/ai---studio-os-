"""Regression checks for the ledger chat actions, with fictional data only."""
from types import SimpleNamespace

import pytest

from studioos.chat_actions import run_ai_action
from studioos.chat_capabilities import CAPABILITIES
from studioos import universal_routes


def test_chart_uses_screen_reader(monkeypatch):
    user = SimpleNamespace(role='admin')
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'code': '100', 'name': 'Example cash'}]})
    reply = run_ai_action(None, user, 'books_ledger_query', {'report': 'chart'}, 1)
    assert 'Example cash' in reply['text']


def test_site_cannot_read_ledger():
    reply = run_ai_action(None, SimpleNamespace(role='site_engineer'), 'ledger_reports', {'report': 'trial_balance'}, 1)
    assert 'role' in reply['text'].lower()
    assert '₹' not in reply['text']


def test_all_direct_finance_reports_refuse_site_role_via_chat(admin):
    from studioos.chat_capabilities import CAPABILITIES
    from tests.conftest import write
    from tests.test_v0100_one_graph import add_user, client_for
    add_user(admin, 'fictional.reports.site', 'site_engineer')
    with client_for('fictional.reports.site') as site:
        for capability in CAPABILITIES.values():
            response = write(site, 'post', '/api/chat', {'message': capability['examples'][0]})
            assert response.status_code == 200
            answer = response.json()
            assert 'role' in answer['reply'].lower(), capability['phrase']
            assert '₹' not in answer['reply']
            assert not answer.get('links')


@pytest.mark.parametrize(('phrase', 'reader', 'payload', 'expected'), [
    ('chart of accounts', 'chart_of_accounts_report', lambda name: {'accounts': [{'code': '100', 'name': name}]}, 'Beta row'),
    ('trial balance', 'trial_balance', lambda name: {'accounts': [{'code': '100', 'name': name, 'debit_paise': 12500, 'credit_paise': 0}]}, 'Beta row'),
    ('payables', 'payable_register', lambda name: {'bills': [{'invoice_number': name, 'outstanding_paise': 12500}], 'outstanding_total_paise': 12500}, 'Beta row'),
    ('banks', 'banks', lambda name: [{'name': name, 'masked_identifier': '***1234'}], 'Beta row'),
    ('closed periods', 'closed_periods', lambda name: [{'period': '2026-02' if name.startswith('Beta') else '2026-01'}], '2026-02'),
    ('journals', 'journal_register', lambda name: [{'id': 12, 'status': 'posted', 'source_event': name}], 'Beta row'),
    ('advances', 'supplier_advances', lambda name: {'advances': [{'id': 2 if name.startswith('Beta') else 1, 'amount_paise': 12500, 'unallocated_paise': 2500}]}, '125.00'),
    ('integrity', 'financial_integrity_report', lambda name: {'passed': False, 'findings': [{'message': name}]}, 'Beta row'),
    ('staff claims', 'staff_claims', lambda name: [{'staff': name, 'date': '2026-01-08', 'amount_paise': 12500}], 'Beta row'),
    ('reversals', 'reversal_register', lambda name: [{'original_journal_id': 12, 'reversing_journal_id': 13, 'reason': name}], 'Beta row'),
])
def test_registered_report_uses_chosen_company_through_chat(admin, monkeypatch, phrase, reader, payload, expected):
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    seen = []
    def screen_reader(**kwargs):
        seen.append(kwargs['entity_id'])
        return payload('Beta row' if kwargs['entity_id'] == 2 else 'Alpha row')
    monkeypatch.setattr(universal_routes, reader, screen_reader)
    first = write(admin, 'post', '/api/chat', {'message': 'show ' + phrase}).json()
    assert 'which company' in first['reply'].lower() and not seen
    second = write(admin, 'post', '/api/chat', {'session_id': first['session_id'], 'message': 'Beta'}).json()
    assert seen == [2]
    assert expected in second['reply'] and 'Alpha row' not in second['reply']
    assert second.get('links')


def test_company_choice_is_required(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'books_ledger_query', {'report': 'chart'}, 1)
    assert 'which company' in reply['text'].lower()


def test_no_company_books_report_offers_accounting_setup(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [])
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'books_reports', {'report': 'pnl'}, 1)
    assert 'no company' in reply['text'].lower()
    assert reply['links'][0]['view'] == 'ledger'


def test_trial_balance_uses_account_totals(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'trial_balance', lambda **kw: {
        'accounts': [{'code': '100', 'name': 'Example cash', 'debit_paise': 12345, 'credit_paise': 12345}],
        'basis': 'posted GL only'})
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'ledger_reports', {'report': 'trial_balance'}, 1)
    assert '123.45' in reply['text']
    assert 'Example cash' in reply['text']
    assert 'posted GL only' in reply['text']


def test_unimplemented_registered_ledger_report_never_falls_through_to_trial_balance(monkeypatch):
    from studioos.chat_capabilities import CAPABILITIES
    monkeypatch.setitem(CAPABILITIES, ('ledger_reports', 'fictional_report'), {
        **CAPABILITIES[('ledger_reports', 'trial_balance')], 'phrase': 'fictional report'})
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    def forbidden_reader(**kwargs):
        raise AssertionError('A different report must not use the trial-balance reader')
    monkeypatch.setattr(universal_routes, 'trial_balance', forbidden_reader)
    result = run_ai_action(None, SimpleNamespace(role='admin'), 'ledger_reports', {'report': 'fictional_report'}, 1)
    assert result['gap']['reason'] == 'unsupported'
    assert 'cannot' in result['text'].lower()


def test_unimplemented_registered_books_report_never_falls_through_to_profit(monkeypatch):
    from studioos import chat_capabilities, financial_statements
    monkeypatch.setitem(chat_capabilities.CAPABILITIES, ('books_reports', 'fictional_report'), {
        **chat_capabilities.CAPABILITIES[('books_reports', 'pnl')], 'phrase': 'fictional report'})
    monkeypatch.setattr(chat_capabilities, 'normalize_books_report', lambda value: 'fictional_report')
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    def forbidden_reader(*args, **kwargs):
        raise AssertionError('A different report must not use the profit-and-loss reader')
    monkeypatch.setattr(financial_statements, 'profit_and_loss', forbidden_reader)
    result = run_ai_action(None, SimpleNamespace(role='admin'), 'books_reports', {'report': 'fictional_report'}, 1)
    assert result['gap']['reason'] == 'unsupported'
    assert 'cannot' in result['text'].lower()


def test_unsupported_books_report_does_not_run_the_reader(monkeypatch):
    from studioos import chat_capabilities, financial_statements
    monkeypatch.setitem(chat_capabilities.CAPABILITIES[('books_reports', 'pnl')], 'status', 'unsupported')
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    def forbidden_reader(*args, **kwargs):
        raise AssertionError('An unsupported report must not invoke its reader')
    monkeypatch.setattr(financial_statements, 'profit_and_loss', forbidden_reader)
    result = run_ai_action(None, SimpleNamespace(role='admin'), 'books_reports', {'report': 'pnl'}, 1)
    assert result['gap']['reason'] == 'unsupported'


def test_chart_direct_phrase_routes_before_model(monkeypatch):
    from studioos.chat_actions import chat_action_reply, is_action_message
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'code': '100', 'name': 'Example cash'}]})
    assert is_action_message('show chart of accounts')
    reply = chat_action_reply(None, SimpleNamespace(role='admin'), 'show chart of accounts', 1)
    assert 'Example cash' in reply['text']
    assert reply['links'][0]['view'] == 'chart'


def test_unknown_company_does_not_suggest_wrong_company(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'books_ledger_query', {'report': 'chart', 'company': 'Missing'}, 1)
    assert 'could not find' in reply['text'].lower()


def test_qualified_phrase_is_not_silently_stripped():
    from studioos.chat_capabilities import parse_report_request
    assert parse_report_request('show trial balance for Alpha') == (
        'ledger_reports', {'report': 'trial_balance', 'company': 'Alpha'})
    assert parse_report_request('show project costs for Alpha') == (
        'ledger_reports', {'report': 'project_costs', 'project': 'Alpha'})
    # A bank name and a company name would be ambiguous here; do not guess.
    assert parse_report_request('show bank book for Alpha') is None


def test_qualified_chart_selects_only_the_requested_company_in_chat(admin, monkeypatch):
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    seen = []
    def chart(**kw):
        seen.append(kw['entity_id'])
        return {'accounts': [{'code': '100', 'name': 'Fictional account'}]}
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', chart)
    result = write(admin, 'post', '/api/chat', {'message': 'show chart of accounts for Beta'}).json()
    assert seen == [2]
    assert 'Fictional account' in result['reply'] and 'Beta' in result['reply']


def test_ambiguous_bank_qualifier_asks_instead_of_guessing(admin):
    from tests.conftest import write
    response = write(admin, 'post', '/api/chat', {'message': 'show bank book for Alpha'})
    assert response.status_code == 200
    assert 'bank' in response.json()['reply'].lower()
    assert 'company' in response.json()['reply'].lower()
    assert 'show bank book' in response.json()['reply'].lower()


def test_chat_company_followup(admin, monkeypatch):
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'code': '100', 'name': 'Alpha cash' if kw['entity_id'] == 1 else 'Beta cash'}]})
    first = write(admin, 'post', '/api/chat', {'message': 'show chart of accounts'})
    assert first.status_code == 200, first.text
    assert 'Which company?' in first.json()['reply']
    second = write(admin, 'post', '/api/chat', {'session_id': first.json()['session_id'], 'message': 'Alpha'})
    assert second.status_code == 200, second.text
    assert 'Alpha cash' in second.json()['reply']
    assert 'Beta cash' not in second.json()['reply']
    assert second.json()['links'][0]['view'] == 'chart'


def test_browser_routes_company_followup_to_own_chat(admin, monkeypatch):
    from tests.conftest import write
    from studioos import chat_query
    monkeypatch.setattr(chat_query, 'enabled', lambda: False)
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    first = write(admin, 'post', '/api/chat', {'message': 'show chart of accounts'}).json()
    classified = write(admin, 'post', '/api/views/classify', {
        'message': 'Alpha', 'session_id': first['session_id']})
    assert classified.status_code == 200
    assert classified.json()['kind'] == 'entry'


def test_browser_does_not_route_another_users_pending_chat(monkeypatch):
    from studioos import chat_query, views_routes
    monkeypatch.setattr(chat_query, 'enabled', lambda: False)
    monkeypatch.setattr(views_routes.gq, 'universal_types', lambda db: {})
    db = SimpleNamespace(get=lambda *args: SimpleNamespace(
        user_id=2, pending={'intent': 'chat_books_company'}))
    result = views_routes.classify(views_routes.MessageIn(message='Alpha', session_id='other'),
                                   user=SimpleNamespace(id=1), db=db)
    assert result['kind'] == 'unsure'


def test_new_question_replaces_pending_company_selection(admin, monkeypatch):
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    first = write(admin, 'post', '/api/chat', {'message': 'show chart of accounts'}).json()
    answer = write(admin, 'post', '/api/chat', {'session_id': first['session_id'], 'message': 'hi'}).json()
    assert 'hello' in answer['reply'].lower()


def test_chat_chart_matches_real_finance_reader(admin):
    from tests.conftest import write
    from tests.test_v0914_chart_of_accounts import books
    _, entity_id = books(admin)
    chart = admin.get(f'/api/finance-ledger/chart/{entity_id}').json()
    account = chart['accounts'][0]
    response = write(admin, 'post', '/api/chat', {'message': 'show chart of accounts'})
    assert response.status_code == 200, response.text
    assert account['code'] in response.json()['reply']
    assert account['name'] in response.json()['reply']
    assert response.json()['links'][0]['view'] == 'chart'


def test_payables_uses_visible_screen_reader(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'payable_register', lambda **kw: {
        'bills': [{'invoice_number': 'FICTION-1', 'outstanding_paise': 12500}],
        'direct_bills': [], 'outstanding_total_paise': 12500, 'basis': 'Unpaid bills in your projects'})
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'ledger_reports', {'report': 'payables'}, 1)
    assert 'FICTION-1' in reply['text']
    assert '125.00' in reply['text']
    assert 'Unpaid bills in your projects' in reply['text']


def test_banks_show_only_masked_identifiers(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'banks', lambda **kw: [{'name': 'Fictional bank', 'masked_identifier': '***1234'}])
    reply = run_ai_action(None, SimpleNamespace(role='accounts'), 'books_ledger_query', {'report': 'banks'}, 1)
    assert 'Fictional bank' in reply['text']
    assert '***1234' in reply['text']


def test_closed_periods_use_screen_reader(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'closed_periods', lambda **kw: [{'period': '2026-01', 'ticket_id': 7}])
    reply = run_ai_action(None, SimpleNamespace(role='manager'), 'ledger_reports', {'report': 'closed_periods'}, 1)
    assert '2026-01' in reply['text']


def test_journal_register_answers_without_inventing_totals(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'journal_register', lambda **kw: [
        {'id': 12, 'status': 'posted', 'source_event': 'fictional_entry', 'lines': []}])
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'ledger_reports', {'report': 'journals'}, 1)
    assert '12' in reply['text'] and 'posted' in reply['text']


def test_advances_only_show_reader_rows(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'supplier_advances', lambda **kw: {'advances': [
        {'id': 9, 'amount_paise': 10000, 'unallocated_paise': 2500}]})
    reply = run_ai_action(None, SimpleNamespace(role='accounts'), 'books_ledger_query', {'report': 'advances'}, 1)
    assert '100.00' in reply['text'] and '25.00' in reply['text']


def test_integrity_reports_findings_without_claiming_a_pass(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'financial_integrity_report', lambda **kw: {
        'status': 'FAIL', 'passed': False, 'findings': [{'message': 'Fictional unbalanced journal'}], 'truncated': False})
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'ledger_reports', {'report': 'integrity'}, 1)
    assert 'Fictional unbalanced journal' in reply['text']
    assert 'passed' not in reply['text'].lower()


def test_staff_claims_use_finance_reader(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'staff_claims', lambda **kw: [
        {'id': 4, 'staff': 'Fictional Worker', 'date': '2026-01-08', 'amount_paise': 5000}])
    result = run_ai_action(None, SimpleNamespace(role='accounts'), 'books_ledger_query', {'report': 'staff_claims'}, 1)
    assert 'Fictional Worker' in result['text'] and '50.00' in result['text']
    denied = run_ai_action(None, SimpleNamespace(role='site_engineer'), 'books_ledger_query', {'report': 'staff_claims'}, 1)
    assert 'Fictional Worker' not in denied['text'] and '50.00' not in denied['text']


def test_reversals_use_finance_reader(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'reversal_register', lambda **kw: [
        {'original_journal_id': 12, 'reversing_journal_id': 13, 'reason': 'Fictional correction', 'ticket_id': 9}])
    result = run_ai_action(None, SimpleNamespace(role='admin'), 'books_ledger_query', {'report': 'reversals'}, 1)
    assert '12' in result['text'] and '13' in result['text'] and 'Fictional correction' in result['text']


def test_party_lookup_uses_contact_reader_and_hides_missing_names(monkeypatch):
    from studioos import books_routes, chat_actions_finance, party_access
    class FakeDB:
        def scalars(self, query):
            return [SimpleNamespace(id=7, name='Fictional Supplier')]
    monkeypatch.setattr(chat_actions_finance, 'visible_project_ids', lambda *args: None)
    monkeypatch.setattr(party_access, 'visible_party_ids', lambda *args: None)
    monkeypatch.setattr(books_routes, 'party_page', lambda **kw: {
        'party': {'name': 'Fictional Supplier', 'kind': 'vendor'}, 'owed_paise': 12500})
    user = SimpleNamespace(role='admin')
    result = run_ai_action(FakeDB(), user, 'books_ledger_query', {'report': 'parties', 'party': 'Fictional Supplier'}, 1)
    assert 'Fictional Supplier' in result['text'] and '125.00' in result['text']
    missing = run_ai_action(FakeDB(), user, 'books_ledger_query', {'report': 'parties', 'party': 'Hidden Supplier'}, 1)
    assert 'could not find' in missing['text'].lower() and 'Hidden Supplier' not in missing['text']


def test_party_balance_through_chat_matches_the_contact_screen(admin):
    from tests.conftest import write
    response = write(admin, 'post', '/api/books/vendors', {'name': 'Fictional Sand Supplier'})
    assert response.status_code == 200
    saved = write(admin, 'post', f"/api/tickets/{response.json()['ticket_id']}/approve-and-save", {})
    assert saved.status_code == 200
    party_id = saved.json()['committed_records'][0]['id']
    screen = admin.get(f'/api/books/parties/{party_id}')
    assert screen.status_code == 200
    reply = write(admin, 'post', '/api/chat', {'message': 'show party balance for Fictional Sand Supplier'})
    assert reply.status_code == 200
    from studioos.money_format import inr_with_paise
    assert screen.json()['party']['name'] in reply.json()['reply']
    assert inr_with_paise(screen.json()['owed_paise']) in reply.json()['reply']


def test_party_clarification_lists_only_visible_choices(monkeypatch):
    from studioos import chat_actions_finance, party_access
    class FakeDB:
        def scalars(self, query):
            assert 'parties.id IN (7)' in str(query.compile(compile_kwargs={'literal_binds': True}))
            return [SimpleNamespace(id=7, name='Fictional Visible Supplier')]
    monkeypatch.setattr(chat_actions_finance, 'visible_project_ids', lambda *args: {1})
    monkeypatch.setattr(party_access, 'visible_party_ids', lambda *args: {7})
    reply = run_ai_action(FakeDB(), SimpleNamespace(role='admin'), 'books_ledger_query', {'report': 'parties'}, 1)
    assert 'Fictional Visible Supplier' in reply['text']
    assert 'which contact' in reply['text'].lower()


def test_bank_book_asks_for_bank_and_uses_selected_company(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'banks', lambda **kw: [{'id': 7, 'name': 'Fictional Bank', 'masked_identifier': '***1234'}])
    monkeypatch.setattr(universal_routes, 'bank_book', lambda **kw: {
        'bank': 'Fictional Bank', 'book_net_paise': 5000, 'movements': [{'journal_id': 8, 'side': 'debit', 'amount_paise': 5000}], 'note': 'Book entries only'})
    user = SimpleNamespace(role='accounts')
    ask = run_ai_action(None, user, 'books_ledger_query', {'report': 'bank_book'}, 1)
    assert 'which bank' in ask['text'].lower()
    result = run_ai_action(None, user, 'books_ledger_query', {'report': 'bank_book', 'bank': 'Fictional Bank'}, 1)
    assert '50.00' in result['text'] and 'Book entries only' in result['text']
    missing = run_ai_action(None, user, 'books_ledger_query', {'report': 'bank_book', 'bank': 'Other Bank'}, 1)
    assert 'could not find' in missing['text'].lower()


def test_bank_book_followup_in_chat(admin, monkeypatch):
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'banks', lambda **kw: [{'id': 7, 'name': 'Fictional Bank', 'masked_identifier': '***1234'}])
    monkeypatch.setattr(universal_routes, 'bank_book', lambda **kw: {'bank': 'Fictional Bank', 'book_net_paise': 5000, 'movements': [], 'note': 'Book entries only'})
    first = write(admin, 'post', '/api/chat', {'message': 'show bank book'})
    assert 'which bank' in first.json()['reply'].lower()
    second = write(admin, 'post', '/api/chat', {'session_id': first.json()['session_id'], 'message': 'Fictional Bank'})
    assert '50.00' in second.json()['reply']


def test_company_clarification_preserves_requested_bank(admin, monkeypatch):
    from tests.conftest import write
    from studioos.main import _action_reply
    from studioos.db import ChatSession, SessionLocal
    from sqlalchemy import select
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    monkeypatch.setattr(universal_routes, 'banks', lambda **kw: [{'id': 7, 'name': 'Fictional Bank'}])
    monkeypatch.setattr(universal_routes, 'bank_book', lambda **kw: {'bank': 'Fictional Bank', 'book_net_paise': 5000, 'movements': []})
    first = write(admin, 'post', '/api/chat', {'message': 'show bank book'})
    session_id = first.json()['session_id']
    # A model may supply the bank before the company; the server must retain it.
    with SessionLocal() as db:
        session = db.scalar(select(ChatSession).where(ChatSession.id == session_id))
        action = run_ai_action(db, SimpleNamespace(role='admin'), 'books_ledger_query', {'report': 'bank_book', 'bank': 'Fictional Bank'}, 1)
        _action_reply(db, session, action)
    second = write(admin, 'post', '/api/chat', {'session_id': session_id, 'message': 'Alpha'})
    assert '50.00' in second.json()['reply']


def test_general_ledger_requires_account_and_uses_reader(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'id': 7, 'code': '100', 'name': 'Example cash'}]})
    monkeypatch.setattr(universal_routes, 'general_ledger_report', lambda **kw: {
        'account_code': '100', 'account_name': 'Example cash', 'opening_signed_debit_paise': 0,
        'debit_paise': 5000, 'credit_paise': 0, 'closing_signed_debit_paise': 5000,
        'entries': [{'journal_id': 8, 'posted_date_utc': '2026-01-01', 'side': 'debit', 'amount_paise': 5000}],
        'basis': 'Posted GL lines only'})
    user = SimpleNamespace(role='admin')
    ask = run_ai_action(None, user, 'ledger_reports', {'report': 'general_ledger'}, 1)
    assert 'which account' in ask['text'].lower()
    result = run_ai_action(None, user, 'ledger_reports', {'report': 'general_ledger', 'account': '100'}, 1)
    assert 'Example cash' in result['text'] and '50.00' in result['text']
    assert 'Posted GL lines only' in result['text']


def test_general_ledger_empty_entries_are_explained_through_chat(admin, monkeypatch):
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Fictional Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'id': 7, 'code': '100', 'name': 'Fictional cash'}]})
    monkeypatch.setattr(universal_routes, 'general_ledger_report', lambda **kw: {
        'account_code': '100', 'account_name': 'Fictional cash', 'opening_signed_debit_paise': 0,
        'debit_paise': 0, 'credit_paise': 0, 'closing_signed_debit_paise': 0,
        'entries': [], 'basis': 'Posted GL lines only'})
    first = write(admin, 'post', '/api/chat', {'message': 'show general ledger'}).json()
    answer = write(admin, 'post', '/api/chat', {
        'session_id': first['session_id'], 'message': '100'}).json()
    assert 'no entries' in answer['reply'].lower()
    assert any(link.get('view') == 'ledger' for link in answer['links'])


def test_general_ledger_account_followup(admin, monkeypatch):
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'id': 7, 'code': '100', 'name': 'Example cash'}]})
    monkeypatch.setattr(universal_routes, 'general_ledger_report', lambda **kw: {
        'account_code': '100', 'account_name': 'Example cash', 'opening_signed_debit_paise': 0,
        'debit_paise': 5000, 'credit_paise': 0, 'closing_signed_debit_paise': 5000,
        'entries': [], 'basis': 'Posted GL lines only'})
    first = write(admin, 'post', '/api/chat', {'message': 'show general ledger'})
    assert 'which account' in first.json()['reply'].lower()
    second = write(admin, 'post', '/api/chat', {'session_id': first.json()['session_id'], 'message': '100'})
    assert '50.00' in second.json()['reply']


def test_general_ledger_rejects_account_from_another_company(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'id': 7, 'code': '100', 'name': 'Alpha cash'}] if kw['entity_id'] == 1 else
                    [{'id': 8, 'code': '200', 'name': 'Beta cash'}]})
    monkeypatch.setattr(universal_routes, 'general_ledger_report', lambda **kw: (_ for _ in ()).throw(AssertionError('reader must not run')))
    reply = run_ai_action(None, SimpleNamespace(role='admin'), 'ledger_reports',
                          {'report': 'general_ledger', 'company': 'Alpha', 'account': 'Beta cash'}, 1)
    assert 'could not find' in reply['text'].lower()
    assert 'Beta cash' not in reply['text']


def test_project_costs_followup_uses_visible_project(admin, monkeypatch):
    from tests.conftest import write
    from tests.test_v098_universal_accounting import project
    project_id = project(admin)
    seen = []
    def reader(**kw):
        seen.append(kw['project_id'])
        return {'posted_material_expense_net_paise': 12345, 'entries': [], 'orders': [],
                'basis': 'Posted expense GL lines only'}
    monkeypatch.setattr(universal_routes, 'project_posted_costs', reader)
    first = write(admin, 'post', '/api/chat', {'message': 'show project costs'})
    assert 'which project' in first.json()['reply'].lower()
    second = write(admin, 'post', '/api/chat', {'session_id': first.json()['session_id'], 'message': 'Fictional Project A'})
    assert '123.45' in second.json()['reply']
    assert 'Posted expense GL lines only' in second.json()['reply']
    assert seen == [project_id]


def test_project_costs_hide_inaccessible_and_missing_projects_the_same_way(admin, monkeypatch):
    from studioos import chat_actions_finance
    from tests.conftest import approved_form, write
    from tests.test_v098_universal_accounting import project
    visible_id = project(admin)
    hidden = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Hidden Project', 'budget': '100000'})
    assert hidden.status_code == 200
    monkeypatch.setattr(chat_actions_finance, 'visible_project_ids', lambda db, user: {visible_id})
    def forbidden_reader(**kwargs):
        raise AssertionError('An inaccessible project must not reach the cost reader')
    monkeypatch.setattr(universal_routes, 'project_posted_costs', forbidden_reader)
    answers = []
    for name in ('Fictional Hidden Project', 'Fictional Missing Project'):
        response = write(admin, 'post', '/api/chat', {'message': f'show project costs for {name}'})
        assert response.status_code == 200
        answers.append(response.json()['reply'])
    assert answers[0] == answers[1]
    assert 'could not find' in answers[0].lower()
    assert 'Fictional Hidden Project' not in answers[0]


def test_bills_due_this_week_shows_rows_without_other_buckets(monkeypatch):
    from studioos import books_routes, chat_actions_finance
    from studioos.chat_actions import chat_action_reply
    monkeypatch.setattr(chat_actions_finance, '_first_entity', lambda db: SimpleNamespace(id=1))
    monkeypatch.setattr(books_routes, 'bills_due', lambda **kw: {
        'today': '2026-01-01', 'overdue': [{'supplier_name': 'Overdue supplier', 'invoice_number': 'OLD', 'owed_paise': 100}],
        'due_this_week': [{'supplier_name': 'Fictional Tiles', 'invoice_number': 'WEEK-1', 'due_date': '2026-01-04', 'owed_paise': 12500}],
        'due_later': []})
    reply = chat_action_reply(None, SimpleNamespace(role='admin'), 'bills due this week', 1)
    assert 'Fictional Tiles' in reply['text'] and 'WEEK-1' in reply['text'] and '125.00' in reply['text']
    assert 'Overdue supplier' not in reply['text']


def test_finance_action_history_is_hidden_after_role_change(admin, monkeypatch):
    from studioos.db import SessionLocal, User
    from studioos.main import chat_history
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'code': '100', 'name': 'Fictional private account'}]})
    first = write(admin, 'post', '/api/chat', {'message': 'show chart of accounts'}).json()
    assert 'Fictional private account' in first['reply']
    same_role = admin.get(f"/api/chat/history/{first['session_id']}").json()
    assert 'Fictional private account' in str(same_role)
    assert 'CHAT-ACTION-SCOPE' not in str(same_role)
    user_id = admin.get('/api/auth/me').json()['user']['id']
    with SessionLocal() as db:
        user = db.get(User, user_id)
        downgraded = SimpleNamespace(id=user.id, role='site_engineer', username=user.username,
                                     display_name=user.display_name, active=user.active)
        history = chat_history(first['session_id'], user=downgraded, db=db)
    assert 'Fictional private account' not in str(history)


def test_finance_action_answer_not_reused_as_model_context(admin, monkeypatch):
    from studioos.context_manager import context_for_model
    from studioos.db import ChatSession, SessionLocal
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {
        'accounts': [{'code': '100', 'name': 'Fictional private account'}]})
    first = write(admin, 'post', '/api/chat', {'message': 'show chart of accounts'}).json()
    user_id = admin.get('/api/auth/me').json()['user']['id']
    with SessionLocal() as db:
        session = db.get(ChatSession, first['session_id'])
        context = context_for_model(db, session, user_id, session.memory_scope_hash)
    assert 'Fictional private account' not in str(context)


def test_profit_report_asks_which_company_and_resumes(admin, monkeypatch):
    from studioos import financial_statements
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    calls = []
    def pnl(db, entity_id, **kwargs):
        calls.append(entity_id)
        return {'total_income_paise': 12345, 'total_expense_paise': 0, 'net_profit_paise': 12345}
    monkeypatch.setattr(financial_statements, 'profit_and_loss', pnl)
    first = write(admin, 'post', '/api/chat', {'message': 'show profit and loss'}).json()
    assert 'which company' in first['reply'].lower() and not calls
    second = write(admin, 'post', '/api/chat', {'session_id': first['session_id'], 'message': 'Beta'}).json()
    assert calls == [2] and '123.45' in second['reply'] and 'Beta' in second['reply']


def test_books_trial_balance_company_followup(admin, monkeypatch):
    from studioos import accounting_kernel
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    calls = []
    def trial(db, entity_id):
        calls.append(entity_id)
        return {'accounts': [{'debit_paise': 12345, 'credit_paise': 12345}]}
    monkeypatch.setattr(accounting_kernel, 'trial_balance', trial)
    first = write(admin, 'post', '/api/chat', {'message': 'show books trial balance'}).json()
    assert 'which company' in first['reply'].lower()
    second = write(admin, 'post', '/api/chat', {'session_id': first['session_id'], 'message': 'Beta'}).json()
    assert calls == [2] and '123.45' in second['reply'] and 'Beta' in second['reply']


def test_profit_report_respects_named_company(admin, monkeypatch):
    from studioos import financial_statements
    from tests.conftest import write
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [
        {'id': 1, 'name': 'Alpha'}, {'id': 2, 'name': 'Beta'}])
    calls = []
    def pnl(db, entity_id, **kwargs):
        calls.append(entity_id)
        return {'total_income_paise': 5000, 'total_expense_paise': 0, 'net_profit_paise': 5000}
    monkeypatch.setattr(financial_statements, 'profit_and_loss', pnl)
    result = write(admin, 'post', '/api/chat', {'message': 'show profit and loss for Beta'}).json()
    assert calls == [2] and 'Beta' in result['reply'] and '50.00' in result['reply']


def test_bills_due_does_not_ignore_supplier_qualifier():
    from studioos.chat_actions import chat_action_reply
    result = chat_action_reply(None, SimpleNamespace(role='admin'), 'show bills due for Fictional Supplier', 1)
    assert result is None or 'Fictional Supplier' in result['text'] or 'cannot' in result['text'].lower()


def test_this_week_does_not_include_next_calendar_week(monkeypatch):
    from studioos import books_routes, chat_actions_finance
    from studioos.chat_actions import chat_action_reply
    monkeypatch.setattr(chat_actions_finance, '_first_entity', lambda db: SimpleNamespace(id=1))
    monkeypatch.setattr(books_routes, 'bills_due', lambda **kw: {
        'today': '2026-01-01', 'overdue': [], 'due_later': [], 'due_this_week': [
            {'supplier_name': 'Fictional A', 'invoice_number': 'A', 'due_date': '2026-01-04', 'owed_paise': 100},
            {'supplier_name': 'Fictional B', 'invoice_number': 'B', 'due_date': '2026-01-05', 'owed_paise': 200}]})
    result = chat_action_reply(None, SimpleNamespace(role='admin'), 'show bills due this week', 1)
    assert 'Fictional A' in result['text'] and 'Fictional B' not in result['text']


def test_bank_book_preserves_negative_balance_and_uses_canonical_rupees(monkeypatch):
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'banks', lambda **kw: [{'id': 7, 'name': 'Fictional Bank'}])
    monkeypatch.setattr(universal_routes, 'bank_book', lambda **kw: {
        'bank': 'Fictional Bank', 'movements': [], 'book_net_paise': -123456789})
    result = run_ai_action(None, SimpleNamespace(role='admin'), 'books_ledger_query',
                           {'report': 'bank_book', 'bank': 'Fictional Bank'}, 1)
    assert '-₹12,34,567.89' in result['text']


@pytest.mark.parametrize('capability', [key for key, data in CAPABILITIES.items() if data['status'] == 'chat'])
def test_every_chat_report_has_a_behavioral_regression(capability, request, monkeypatch):
    """A new chat claim must have a passing fictional-data handler check."""
    checks = {
        ('books_ledger_query', 'chart'): (test_chart_uses_screen_reader, False),
        ('ledger_reports', 'trial_balance'): (test_trial_balance_uses_account_totals, False),
        ('ledger_reports', 'payables'): (test_payables_uses_visible_screen_reader, False),
        ('books_ledger_query', 'banks'): (test_banks_show_only_masked_identifiers, False),
        ('ledger_reports', 'closed_periods'): (test_closed_periods_use_screen_reader, False),
        ('ledger_reports', 'journals'): (test_journal_register_answers_without_inventing_totals, False),
        ('books_ledger_query', 'advances'): (test_advances_only_show_reader_rows, False),
        ('ledger_reports', 'integrity'): (test_integrity_reports_findings_without_claiming_a_pass, False),
        ('books_ledger_query', 'bank_book'): (test_bank_book_asks_for_bank_and_uses_selected_company, False),
        ('ledger_reports', 'general_ledger'): (test_general_ledger_requires_account_and_uses_reader, False),
        ('ledger_reports', 'project_costs'): (test_project_costs_followup_uses_visible_project, True),
        ('books_ledger_query', 'staff_claims'): (test_staff_claims_use_finance_reader, False),
        ('books_ledger_query', 'reversals'): (test_reversals_use_finance_reader, False),
        ('books_ledger_query', 'parties'): (lambda admin, _: test_party_balance_through_chat_matches_the_contact_screen(admin), True),
        ('books_ledger_query', 'account_page'): (lambda admin, _: __import__('tests.test_chart_chat_step12', fromlist=['x']).test_account_page_read_in_chat(admin), True),
        ('books_ledger_query', 'watchlist'): (lambda admin, _: __import__('tests.test_chart_chat_step12', fromlist=['x']).test_watchlist_read_in_chat(admin), True),
        ('books_reports', 'pnl'): (test_profit_report_respects_named_company, True),
        ('books_reports', 'trial_balance'): (test_books_trial_balance_company_followup, True),
    }
    assert capability in checks, f'Add a behavioral handler check for {capability}'
    check, needs_admin = checks[capability]
    if needs_admin:
        check(request.getfixturevalue('admin'), monkeypatch)
    else:
        check(monkeypatch)
