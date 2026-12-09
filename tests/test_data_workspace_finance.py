"""Finance tables in the private copy: money roles only, posted and not reversed only. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos import data_workspace as dw
from studioos.db import SalesInvoice, SessionLocal, User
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
