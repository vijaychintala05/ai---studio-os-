"""Wave 4 reliability tests: closed-period reversal guard, bank un-reconcile awareness, paid invoice reversal guard."""
from __future__ import annotations

import pytest

from studioos.accounting_kernel import _reconciled, _reverse_posted
from studioos.db import (
    AccountingEntity, ApprovalTicket, ChatSession, ClosedAccountingPeriod, Document, RegisteredBank,
    FinanceBankReconciliation, FinanceBankStatementLine, FinanceBankUnreconcile,
    GLAccount, GLJournal, GLLine, SessionLocal, User,
)


def _seed_ticket(db) -> int:
    u = db.query(User).filter_by(username='admin').one()
    db.add(ChatSession(id='wave4-test', user_id=u.id))
    db.flush()
    t = ApprovalTicket(session_id='wave4-test', submitter_id=u.id, status='committed', summary='test')
    db.add(t)
    db.flush()
    return t.id


def test_reconciled_excludes_unmatched_reconciliations(admin):
    with SessionLocal() as db:
        tid = _seed_ticket(db)
        ent = AccountingEntity(name='Fictional Reconcile Co', created_ticket_id=tid)
        db.add(ent)
        db.flush()
        a1 = GLAccount(entity_id=ent.id, code='1000', name='Bank', kind='bank')
        db.add(a1)
        db.flush()
        ba = RegisteredBank(entity_id=ent.id, gl_account_id=a1.id, display_name='Main Bank', masked_identifier='XXXX1234')
        db.add(ba)
        db.flush()
        doc = Document(name='stmt.csv', relative_path='stmt.csv', doc_type='csv')
        db.add(doc)
        db.flush()
        stmt = FinanceBankStatementLine(
            bank_id=ba.id, booking_date='2026-10-05', statement_reference='REF-1',
            signed_amount_paise=1000, evidence_document_id=doc.id, evidence_sha256='0' * 64, ticket_id=tid,
        )
        db.add(stmt)
        j = GLJournal(entity_id=ent.id, source_event='TEST', event_key='test:1', source_id=1, entry_date='2026-10-05', status='posted', ticket_id=tid)
        db.add(j)
        db.flush()
        rec = FinanceBankReconciliation(statement_line_id=stmt.id, journal_id=j.id, ticket_id=tid)
        db.add(rec)
        db.flush()
        assert _reconciled(db, j.id) is True
        db.add(FinanceBankUnreconcile(reconciliation_id=rec.id, reason='Wrong match', ticket_id=tid))
        db.flush()
        assert _reconciled(db, j.id) is False


def test_reverse_posted_blocks_closed_period_original_entry_date(admin):
    with SessionLocal() as db:
        tid = _seed_ticket(db)
        ent = AccountingEntity(name='Fictional Closed Period Co', created_ticket_id=tid)
        db.add(ent)
        db.flush()
        a1 = GLAccount(entity_id=ent.id, code='1000', name='Bank', kind='bank')
        a2 = GLAccount(entity_id=ent.id, code='5000', name='Expense', kind='expense')
        db.add_all([a1, a2])
        db.flush()
        j = GLJournal(entity_id=ent.id, source_event='TEST', event_key='test:closed', source_id=1, entry_date='2026-08-15', status='posted', ticket_id=tid)
        db.add(j)
        db.flush()
        db.add_all([
            GLLine(journal_id=j.id, account_id=a2.id, side='debit', amount_paise=1000),
            GLLine(journal_id=j.id, account_id=a1.id, side='credit', amount_paise=1000),
        ])
        db.add(ClosedAccountingPeriod(entity_id=ent.id, year_month='2026-08', ticket_id=tid))
        db.flush()
        with pytest.raises(ValueError, match='closed'):
            _reverse_posted(db, j.id, 'Should fail in closed month', ticket_id=tid)
