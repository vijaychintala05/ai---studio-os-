"""Finance tables in the private copy: money roles only, posted and not reversed only. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos import data_workspace as dw
from studioos.db import AccountingEntity, FinanceExpenseCategory, GLAccount, SalesInvoice, SessionLocal, User
from tests.test_chat_action_dispatch import _seed_invoice
from tests.test_v018_time_app import staff

FINANCE = {'sales_invoices', 'sales_receipts', 'supplier_bills', 'bill_payments'}


def _workspace(username):
    with SessionLocal() as db:
        return dw.build(db, db.scalar(select(User).where(User.username == username)))


def _ids(ws, table):
    return [r[0] for r in ws.conn.execute(f'SELECT id FROM "{table}"')]


def test_money_roles_get_the_finance_tables_and_others_do_not(admin):
    _seed_invoice(admin, invoice_no='INV-FIN-ROLE')
    staff(admin, 'site.fin', 'site_engineer')
    staff(admin, 'viewer.fin', 'viewer')
    staff(admin, 'architect.fin', 'architect')
    staff(admin, 'accounts.fin', 'accounts')
    for username in ('admin', 'accounts.fin'):
        ws = _workspace(username)
        try:
            assert FINANCE <= set(ws.tables), username
        finally:
            ws.close()
    for username in ('site.fin', 'viewer.fin', 'architect.fin'):
        ws = _workspace(username)
        try:
            assert not (FINANCE & set(ws.tables)), username
        finally:
            ws.close()


def test_a_reversed_invoice_is_left_out(admin):
    """A reversal of the invoice's journal removes it from the copy. The reversal row here points at the same journal
    as the original, which is enough to test the filter; the real reversal flow has its own tests."""
    from studioos.db import FinanceReversal
    _seed_invoice(admin, invoice_no='INV-FIN-REV')
    with SessionLocal() as db:
        invoice = db.scalar(select(SalesInvoice).where(SalesInvoice.invoice_number == 'INV-FIN-REV'))
        invoice_id, journal_id = invoice.id, invoice.journal_id
    ws = _workspace('admin')
    try:
        assert invoice_id in _ids(ws, 'sales_invoices')
    finally:
        ws.close()

    with SessionLocal() as db:
        ticket_id = db.scalar(select(SalesInvoice.ticket_id).where(SalesInvoice.id == invoice_id))
        db.add(FinanceReversal(original_journal_id=journal_id, reversal_journal_id=journal_id, reason='Fictional mistake', ticket_id=ticket_id))
        db.commit()

    ws = _workspace('admin')
    try:
        assert invoice_id not in _ids(ws, 'sales_invoices')
    finally:
        ws.close()


def test_money_columns_of_finance_tables_hold_no_bank_or_tax_identifiers(admin):
    ws = _workspace('admin')
    try:
        for table in FINANCE:
            names = set(ws.tables[table])
            assert not names & {'idempotency_key', 'request_key', 'journal_id', 'ticket_id', 'bank_id', 'gstin', 'pan'}, table
    finally:
        ws.close()


LOOKUPS = {'companies', 'accounts', 'expense_categories'}


def test_lookup_tables_are_for_money_roles_only(admin):
    _seed_invoice(admin, invoice_no='INV-LOOKUP-ROLE')
    staff(admin, 'site.lk', 'site_engineer')
    staff(admin, 'viewer.lk', 'viewer')
    staff(admin, 'accounts.lk', 'accounts')
    for username in ('admin', 'accounts.lk'):
        ws = _workspace(username)
        try:
            assert LOOKUPS <= set(ws.tables), username
        finally:
            ws.close()
    for username in ('site.lk', 'viewer.lk'):
        ws = _workspace(username)
        try:
            assert not (LOOKUPS & set(ws.tables)), username
        finally:
            ws.close()


def test_accounts_are_the_active_postable_chart_and_categories_match_the_forms(admin):
    entity_id, _, _ = _seed_invoice(admin, invoice_no='INV-LOOKUP-DATA')
    with SessionLocal() as db:
        expense = db.query(GLAccount).filter_by(entity_id=entity_id, kind='expense').first()
        ticket_id = db.scalar(select(SalesInvoice.ticket_id).order_by(SalesInvoice.id.desc()))
        retired_account = GLAccount(entity_id=entity_id, code='ZZ-OLD', name='Fictional closed account', kind='expense',
                                    active=False, posting_allowed=True)
        db.add(retired_account)
        for name, retired in (('Fictional travel', False), ('Fictional printing', False), ('Fictional printing', True)):
            db.add(FinanceExpenseCategory(entity_id=entity_id, name=name, category_key=name.casefold(),
                                          expense_account_id=expense.id, retired=retired, ticket_id=ticket_id))
        db.commit()
        from studioos.expense_categories import categories
        expected_categories = {(c['id'], c['name']) for c in categories(db, entity_id)}
        expected_accounts = {r.id for r in db.query(GLAccount).filter_by(active=True, posting_allowed=True)}
    ws = _workspace('admin')
    try:
        assert {tuple(r) for r in ws.conn.execute('SELECT id, name FROM expense_categories')} == expected_categories
        names = {r[0] for r in ws.conn.execute('SELECT name FROM expense_categories')}
        assert 'Fictional travel' in names and 'Fictional printing' not in names     # the newest version is retired
        assert {r[0] for r in ws.conn.execute('SELECT id FROM accounts')} == expected_accounts
        assert 'ZZ-OLD' not in repr(ws.conn.execute('SELECT * FROM accounts').fetchall())
        assert ws.conn.execute('SELECT name FROM companies').fetchall()
    finally:
        ws.close()
