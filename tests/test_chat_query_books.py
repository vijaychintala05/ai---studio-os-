"""Books catalog permission checks use fictional approved accounting data."""
import pytest

from studioos import chat_query
from studioos.db import SessionLocal, User
from tests.test_v0914_chart_of_accounts import books
from tests.test_v0100_one_graph import add_user


def test_account_catalog_and_aggregates_are_role_gated(admin):
    books(admin)
    admin_id = admin.get('/api/auth/me').json()['user']['id']
    site_id = add_user(admin, 'fictional.books.site', 'site_engineer')
    with SessionLocal() as db:
        result, _ = chat_query.query(db, db.get(User, admin_id), {
            'type': 'system.account', 'fields': ['code', 'name'], 'limit': 10})
        assert result['rows']
        for query in ({'type': 'system.account'}, {'type': 'system.account', 'aggregate': 'count'}):
            with pytest.raises(ValueError):
                chat_query.query(db, db.get(User, site_id), query)


def test_journal_catalog_not_visible_to_site(admin):
    site_id = add_user(admin, 'fictional.journals.site', 'site_engineer')
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            chat_query.query(db, db.get(User, site_id), {'type': 'system.journal', 'aggregate': 'count'})
        with pytest.raises(ValueError):
            chat_query.query(db, db.get(User, site_id), {'type': 'system.bank_line', 'aggregate': 'count'})


@pytest.mark.parametrize(('base', 'money_field'), [
    ('system.account', None), ('system.journal', None), ('system.bill', 'outstanding'),
    ('system.payment', 'amount'), ('system.invoice', 'total'), ('system.bank_line', 'amount'),
])
def test_restricted_roles_cannot_list_count_or_sum_finance_bases(admin, monkeypatch, base, money_field):
    from studioos import chat_query_records
    users = [add_user(admin, f'fictional.{role}.finance', role)
             for role in ('architect', 'site_engineer', 'viewer')]
    def forbidden_reader(*args, **kwargs):
        raise AssertionError('Restricted finance rows must not be fetched')
    monkeypatch.setattr(chat_query_records, 'rows', forbidden_reader)
    with SessionLocal() as db:
        for user_id in users:
            user = db.get(User, user_id)
            queries = [{'type': base}, {'type': base, 'aggregate': 'count'}]
            if money_field:
                queries.append({'type': base, 'aggregate': 'sum', 'sum_field': money_field})
            for request in queries:
                with pytest.raises(ValueError):
                    chat_query.query(db, user, request)


def test_account_and_journal_catalog_use_the_screen_readers(admin, monkeypatch):
    from studioos import universal_routes
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 7, 'name': 'Fictional Studio'}])
    monkeypatch.setattr(universal_routes, 'chart_of_accounts_report', lambda **kw: {'accounts': [
        {'id': 11, 'code': 'F100', 'name': 'Fictional Account', 'kind': 'asset'}]})
    monkeypatch.setattr(universal_routes, 'journal_register', lambda **kw: [
        {'id': 12, 'status': 'posted', 'source_event': 'fictional entry'}])
    with SessionLocal() as db:
        user = db.get(User, user_id)
        accounts, _ = chat_query.query(db, user, {'type': 'system.account', 'fields': ['company', 'code', 'name']})
        journals, _ = chat_query.query(db, user, {'type': 'system.journal', 'fields': ['company', 'status', 'source_event']})
    assert accounts['matched'] == journals['matched'] == 1
    assert accounts['rows'][0]['cells'] == ['Fictional Studio', 'F100', 'Fictional Account']
    assert journals['rows'][0]['cells'] == ['Fictional Studio', 'posted', 'fictional entry']


def test_invoice_catalog_uses_sales_screen_reader(admin, monkeypatch):
    from studioos import sales_routes
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(sales_routes, 'list_invoices', lambda **kw: {'invoices': [
        {'id': 3, 'journal_id': 5, 'project_id': None, 'reversed': False, 'company_name': 'Fictional Studio',
         'invoice_number': 'FICTION-100', 'invoice_date': '2026-01-01',
         'due_date': '2026-01-10', 'total_paise': 12345}]})
    with SessionLocal() as db:
        result, _ = chat_query.query(db, db.get(User, user_id), {
            'type': 'system.invoice', 'fields': ['invoice_number', 'total']})
    assert result['matched'] == 1
    assert result['rows'][0]['cells'] == ['FICTION-100', '₹123.45']


def test_invoice_company_filter_precedes_sum(admin, monkeypatch):
    from studioos import sales_routes
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(sales_routes, 'list_invoices', lambda **kw: {'invoices': [
        {'id': 1, 'journal_id': 1, 'project_id': None, 'reversed': False, 'company_name': 'Alpha',
         'invoice_number': 'A1', 'invoice_date': '2026-01-01', 'due_date': '2026-01-10', 'total_paise': 10000},
        {'id': 2, 'journal_id': 2, 'project_id': None, 'reversed': False, 'company_name': 'Beta',
         'invoice_number': 'B1', 'invoice_date': '2026-01-01', 'due_date': '2026-01-10', 'total_paise': 90000},
    ]})
    with SessionLocal() as db:
        result, _ = chat_query.query(db, db.get(User, user_id), {
            'type': 'system.invoice', 'aggregate': 'sum', 'sum_field': 'total',
            'filters': [{'path': 'company', 'op': 'eq', 'value': 'Alpha'}]})
    assert result['matched'] == 1
    assert '100' in str(result) and '900' not in str(result)


def test_sales_screen_reader_only_lists_posted_invoices():
    from types import SimpleNamespace
    from studioos import sales_routes
    statements = []
    class EmptyRows(list):
        def all(self):
            return self
    class FakeDB:
        def scalars(self, statement):
            statements.append(str(statement.compile(compile_kwargs={'literal_binds': True})))
            return EmptyRows()
        # The list reads each invoice with what is owed in one query, so it runs its statement through execute.
        execute = scalars
    assert sales_routes.list_invoices(entity_id=None, user=SimpleNamespace(role='admin'), db=FakeDB()) == {'invoices': []}
    assert any("gl_journals.status = 'posted'" in statement for statement in statements)


def test_bills_catalog_uses_screen_outstanding_and_is_role_gated(admin, monkeypatch):
    from studioos import books_routes
    from studioos.db import AccountingEntity, Party
    from sqlalchemy import select
    _, entity = books(admin)
    admin_id = admin.get('/api/auth/me').json()['user']['id']
    site_id = add_user(admin, 'fictional.bills.site', 'site_engineer')
    with SessionLocal() as db:
        company = db.get(AccountingEntity, entity)
        supplier = db.scalar(select(Party).where(Party.kind.in_(('vendor', 'supplier', 'both'))))
        # The reader is mocked with fictional values; amounts must stay exact in the query.
        monkeypatch.setattr(books_routes, 'bill_rows', lambda *a, **kw: [{
            'id': 99, 'journal_id': 55, 'entity_id': entity, 'supplier_id': supplier.id if supplier else None,
            'invoice_number': 'FICTION-1', 'bill_date': '2026-01-01', 'due_date': '2026-01-10',
            'owed_paise': 12500, 'project_id': None, 'reversed': False}])
        result, _ = chat_query.query(db, db.get(User, admin_id), {
            'type': 'system.bill', 'fields': ['invoice_number', 'outstanding', 'company']})
        assert 'FICTION-1' in str(result) and company.name in str(result)
        assert '125' in str(result)
        grouped, _ = chat_query.query(db, db.get(User, admin_id), {
            'type': 'system.bill', 'aggregate': 'sum', 'sum_field': 'outstanding', 'group_by': 'company'})
        assert company.name in str(grouped) and '125' in str(grouped)
        with pytest.raises(ValueError):
            chat_query.query(db, db.get(User, site_id), {'type': 'system.bill', 'aggregate': 'count'})


def test_bank_line_catalog_omits_unmasked_reference(monkeypatch):
    from types import SimpleNamespace
    from studioos import chat_query_records, universal_routes
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'banks', lambda **kw: [{'id': 3, 'name': 'Fictional Bank', 'masked_identifier': '***1012'}])
    monkeypatch.setattr(universal_routes, 'statement_lines', lambda **kw: {'has_more': False, 'lines': [{
        'id': 1, 'booking_date': '2026-01-01', 'signed_amount_paise': -15000, 'statement_reference': '987654321012'}]})
    result = chat_query_records.rows(None, SimpleNamespace(role='admin'), 'system.bank_line', set(), 100)
    assert '987654321012' not in str(result)
    assert '***1012' in str(result)
    assert '-150' in str(result)


def test_bank_line_masks_malformed_stored_identifier(monkeypatch):
    from types import SimpleNamespace
    from studioos import chat_query_records, universal_routes
    monkeypatch.setattr(universal_routes, 'companies', lambda **kw: [{'id': 1, 'name': 'Example Studio'}])
    monkeypatch.setattr(universal_routes, 'banks', lambda **kw: [{'id': 3, 'name': 'Fictional Bank', 'masked_identifier': 'AB123456789012'}])
    monkeypatch.setattr(universal_routes, 'statement_lines', lambda **kw: {'has_more': False, 'lines': [{
        'id': 1, 'booking_date': '2026-01-01', 'signed_amount_paise': 100}]})
    result = chat_query_records.rows(None, SimpleNamespace(role='admin'), 'system.bank_line', set(), 100)
    assert 'AB123456789012' not in str(result)
    assert '9012' in str(result)


def test_largest_supplier_question_uses_grouped_backend_amounts(admin, monkeypatch):
    from studioos import chat_query_records
    from tests.conftest import write
    original = chat_query_records.rows
    def fictional_rows(db, user, base, projects, limit):
        if base != 'system.bill':
            return original(db, user, base, projects, limit)
        return [
            {'id': 1, 'type': base, 'project_id': None, 'label': 'One', 'values': {'supplier': 'Fictional A', 'supplier_key': 'Fictional A (#1)', 'outstanding': {'amount': '20.00', 'currency': 'INR'}}},
            {'id': 2, 'type': base, 'project_id': None, 'label': 'Two', 'values': {'supplier': 'Fictional B', 'supplier_key': 'Fictional B (#2)', 'outstanding': {'amount': '50.00', 'currency': 'INR'}}},
        ]
    monkeypatch.setattr(chat_query_records, 'rows', fictional_rows)
    monkeypatch.delenv('STUDIOOS_CHAT_CARDS', raising=False)
    response = write(admin, 'post', '/api/chat', {'message': 'which supplier do we owe most'})
    assert response.status_code == 200
    assert 'Fictional B' in response.json()['reply']
    assert '50' in response.json()['reply']
    assert 'Fictional A' not in response.json()['reply']
    history = admin.get('/api/chat/history/' + response.json()['session_id']).json()
    answer = history['messages'][-1]
    assert 'Fictional B' in answer['content']
    assert not answer.get('record_cards')


def test_site_cannot_get_largest_supplier(admin):
    from tests.conftest import write
    from tests.test_v0100_one_graph import client_for
    add_user(admin, 'fictional.supplier.site', 'site_engineer')
    with client_for('fictional.supplier.site') as site:
        response = write(site, 'post', '/api/chat', {'message': 'which supplier do we owe most'})
        assert response.status_code == 200
        assert 'role' in response.json()['reply'].lower()
        assert '₹' not in response.json()['reply']


def test_largest_supplier_excludes_fully_paid_bills(admin, monkeypatch):
    from studioos import chat_query_records
    from tests.conftest import write
    monkeypatch.setattr(chat_query_records, 'rows', lambda db, user, base, projects, limit: [
        {'id': 1, 'type': base, 'project_id': None, 'label': 'Paid',
         'values': {'supplier_key': 'Fictional Paid (#1)', 'outstanding': {'amount': '0.00', 'currency': 'INR'}}}])
    response = write(admin, 'post', '/api/chat', {'message': 'which supplier do we owe most'})
    assert response.status_code == 200
    assert 'Fictional Paid' not in response.json()['reply']
    assert 'no' in response.json()['reply'].lower()


def test_supplier_payments_filter_projects_before_counting(monkeypatch):
    from types import SimpleNamespace
    from studioos import books_routes, chat_query_records
    from studioos.db import FinanceSupplierPayment

    monkeypatch.setattr(books_routes, 'bill_rows', lambda db, today, allowed_projects=None: [
        {'id': 1, 'reversed': False}])
    monkeypatch.setattr('studioos.access.visible_project_ids', lambda db, user: {10})
    visible = SimpleNamespace(bill_id=1, journal_id=11, payment_reference='Visible',
                              payment_date='2026-01-01', amount_paise=100)
    hidden = SimpleNamespace(bill_id=2, journal_id=12, payment_reference='Hidden',
                             payment_date='2026-01-01', amount_paise=500)
    class FakeDB:
        def execute(self, stmt):
            model = stmt.column_descriptions[0]['entity']
            if model is not FinanceSupplierPayment:
                return SimpleNamespace(all=lambda: [])
            sql = str(stmt.compile(compile_kwargs={'literal_binds': True}))
            records = ([(visible, 'Alpha', False)] if 'finance_supplier_payments.bill_id IN (1)' in sql
                       else [(visible, 'Alpha', False), (hidden, 'Beta', False)])
            return SimpleNamespace(all=lambda: records)
    result = chat_query_records.rows(FakeDB(), SimpleNamespace(role='manager'), 'system.payment', {10}, 100)
    assert [row['values']['payment_reference'] for row in result] == ['***ible']


def test_payment_reference_masks_long_bank_identifiers(monkeypatch):
    from types import SimpleNamespace
    from studioos import books_routes, chat_query_records
    from studioos.db import FinanceSupplierPayment
    monkeypatch.setattr('studioos.access.visible_project_ids', lambda db, user: None)
    monkeypatch.setattr(books_routes, 'bill_rows', lambda db, today, allowed_projects=None: [
        {'id': 1, 'reversed': False}])
    payment = SimpleNamespace(journal_id=11, payment_reference='TRANSFER 123456789012',
                              payment_date='2026-01-01', amount_paise=100)
    class FakeDB:
        def execute(self, stmt):
            rows = [(payment, 'Alpha', False)] if stmt.column_descriptions[0]['entity'] is FinanceSupplierPayment else []
            return SimpleNamespace(all=lambda: rows)
    result = chat_query_records.rows(FakeDB(), SimpleNamespace(role='admin'), 'system.payment', set(), 100)
    assert '123456789012' not in str(result)
    assert '9012' in str(result)


def test_supplier_payment_catalog_can_filter_by_company():
    from studioos.chat_query_records import FIELDS
    assert FIELDS['system.payment'][1]['company'] == 'text'


def test_supplier_payment_catalog_uses_party_screen_reader(monkeypatch):
    from types import SimpleNamespace
    from studioos import books_routes, chat_query_records
    monkeypatch.setattr('studioos.access.visible_project_ids', lambda db, user: {10})
    monkeypatch.setattr(books_routes, 'bill_rows', lambda db, today, allowed_projects=None: [
        {'id': 1, 'reversed': False}])
    payment = SimpleNamespace(journal_id=11, payment_reference='Fictional-1234',
                              payment_date='2026-01-01', amount_paise=100)
    monkeypatch.setattr(books_routes, 'supplier_payment_rows', lambda db, bills, limit, truncate: [
        (payment, 'Fictional Studio', False)])
    result = chat_query_records.rows(None, SimpleNamespace(role='admin'), 'system.payment', {10}, 100)
    assert result[0]['values']['company'] == 'Fictional Studio'
    assert result[0]['values']['payment_reference'] == '***1234'


def test_shared_payment_reader_chunks_large_visible_bill_sets():
    from types import SimpleNamespace
    from studioos.books_routes import supplier_payment_rows
    sizes = []
    class FakeDB:
        def execute(self, statement):
            values = statement.compile().params.values()
            sizes.extend(len(value) for value in values if isinstance(value, list))
            return SimpleNamespace(all=lambda: [])
    bills = [{'id': number} for number in range(1, 2002)]
    assert supplier_payment_rows(FakeDB(), bills, limit=5000) == []
    assert len(sizes) >= 6 and max(sizes) <= 900


def test_shared_payment_reader_requires_a_posted_journal():
    from types import SimpleNamespace
    from studioos.books_routes import supplier_payment_rows
    statements = []
    class FakeDB:
        def execute(self, statement):
            statements.append(str(statement.compile(compile_kwargs={'literal_binds': True})))
            return SimpleNamespace(all=lambda: [])
    supplier_payment_rows(FakeDB(), [{'id': 1}], limit=10)
    assert statements and all("gl_journals.status = 'posted'" in statement for statement in statements)


def test_supplier_payment_company_filter_precedes_sum(admin, monkeypatch):
    from studioos import chat_query_records
    admin_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(chat_query_records, 'rows', lambda db, user, base, projects, limit: [
        {'id': 1, 'type': base, 'label': 'One', 'values': {'company': 'Alpha', 'amount': {'amount': '1.00', 'currency': 'INR'}}},
        {'id': 2, 'type': base, 'label': 'Two', 'values': {'company': 'Beta', 'amount': {'amount': '9.00', 'currency': 'INR'}}},
    ])
    with SessionLocal() as db:
        result, _ = chat_query.query(db, db.get(User, admin_id), {
            'type': 'system.payment', 'aggregate': 'sum', 'sum_field': 'amount',
            'filters': [{'path': 'company', 'op': 'eq', 'value': 'Alpha'}]})
    assert result['matched'] == 1
    assert '9.00' not in str(result)
    assert '1.00' in str(result) or '1.0' in str(result)


def test_supplier_payment_company_and_amount_use_real_posted_reader(admin):
    from studioos.db import AccountingEntity
    from tests.test_books_party import books as post_fictional_payment
    _, _, company_id = post_fictional_payment(admin)
    admin_id = admin.get('/api/auth/me').json()['user']['id']
    with SessionLocal() as db:
        company = db.get(AccountingEntity, company_id).name
        result, _ = chat_query.query(db, db.get(User, admin_id), {
            'type': 'system.payment', 'fields': ['company', 'payment_reference', 'amount'],
            'filters': [{'path': 'company', 'op': 'eq', 'value': company}]})
    assert result['matched'] == 1
    assert company in str(result)
    assert '₹20,000.00' in result['rows'][0]['cells']
    assert 'FICT-BOOKS-PAY' not in str(result)
    assert 'SPAY' in str(result)
