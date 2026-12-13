"""A bank line or book entry can be matched again after an un-match (v93, fictional data only).

Before: finance_bank_reconciliations kept one row per statement line and per journal for ever (both UNIQUE), so after
an un-match the line came back as "To match" with the same suggestion, but approving the match always failed with
"Statement line or journal already reconciled"."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text

from studioos.db import Base, FinanceBankReconciliation, SessionLocal
from studioos.migrations import LATEST_VERSION, apply_migrations

from .conftest import write
from .test_m2_bank_feed import evidence_doc
from .test_m2_bill_form import _setup_company_and_vendor


def _ok(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save',
                 {'confirmed': [], 'note': 'ok'}).status_code == 200


def _paid_line(admin, tmp_path, monkeypatch):
    entity_id, vendor_id, acc1, _, proj_id = _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    _ok(admin, write(admin, 'post', '/api/books/bills', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-RM-1', 'bill_date': '2026-11-10',
        'due_date': '2026-12-10', 'payment_terms_days': 30, 'amount_paise': 50_000,
        'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional item', 'amount_paise': 50_000}]}))
    due = admin.get('/api/books/bills-due').json()
    bill_id = (due['overdue'] + due['due_this_week'] + due['due_later'])[0]['bill_id']
    bank_acc = next(a['id'] for a in due['paying_accounts'][str(entity_id)] if a['bank_id'] == bank_id)
    _ok(admin, write(admin, 'post', '/api/books/pay-selected', {
        'entity_id': entity_id, 'paid_through_id': bank_acc, 'payment_date': '2026-11-12',
        'payment_reference': 'UTR-RM-1', 'items': [{'kind': 'direct_bill', 'bill_id': bill_id, 'amount_paise': 50_000}]}))
    _ok(admin, write(admin, 'post', f'/api/books/bank-feed/{bank_id}/import-csv', {
        'csv_text': 'Date,Reference,Debit,Credit\n2026-11-12,UTR-RM-1,500.00,\n',
        'evidence_document_id': evidence_doc(tmp_path, monkeypatch)}))
    line = admin.get(f'/api/books/bank-feed/{bank_id}').json()['uncategorised'][0]
    return bank_id, line['id'], line['match_suggestions'][0]['journal_id']


def _match(admin, line_id, journal_id):
    return write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reconcile_bank', 'evidence': 'Fictional bank match',
        'data': {'statement_line_id': line_id, 'journal_id': journal_id}})


def test_a_line_can_be_matched_again_after_an_unmatch(admin, tmp_path, monkeypatch):
    bank_id, line_id, journal_id = _paid_line(admin, tmp_path, monkeypatch)
    _ok(admin, _match(admin, line_id, journal_id))
    assert _match(admin, line_id, journal_id).status_code == 422          # a live match is still the only one
    with SessionLocal() as db:
        first = db.query(FinanceBankReconciliation).one().id
    _ok(admin, write(admin, 'post', '/api/books/bank-unreconcile', {'reconciliation_id': first, 'reason': 'Fictional wrong match'}))
    lines = admin.get(f'/api/finance-ledger/bank-statement-lines/{bank_id}').json()['lines']
    assert [x['matched_journal_id'] for x in lines if x['id'] == line_id] == [None]

    _ok(admin, _match(admin, line_id, journal_id))                       # refused before v93
    assert admin.get(f'/api/books/bank-feed/{bank_id}').json()['uncategorised'] == []
    lines = admin.get(f'/api/finance-ledger/bank-statement-lines/{bank_id}').json()['lines']
    assert [x['matched_journal_id'] for x in lines if x['id'] == line_id] == [journal_id]
    with SessionLocal() as db:
        assert db.query(FinanceBankReconciliation).count() == 2        # the un-matched one stays as history
    assert _match(admin, line_id, journal_id).status_code == 422


def test_v93_upgrade_keeps_every_match_and_its_guards(tmp_path):
    db_path = tmp_path / 'upgraded.db'
    upgraded = create_engine(f'sqlite:///{db_path}')
    try:
        apply_migrations(upgraded)
        with upgraded.begin() as conn:
            # The table as it was at v92: both columns UNIQUE, guarded against any change, with one match in it.
            conn.execute(text('DROP TABLE finance_bank_reconciliations'))
            conn.execute(text('CREATE TABLE finance_bank_reconciliations (id INTEGER NOT NULL PRIMARY KEY, '
                              'statement_line_id INTEGER NOT NULL UNIQUE, journal_id INTEGER NOT NULL UNIQUE, '
                              'ticket_id INTEGER NOT NULL, created_at DATETIME)'))
            for op in ('UPDATE', 'DELETE'):
                conn.execute(text(f"CREATE TRIGGER guard_finance_bank_reconciliations_{op.lower()} BEFORE {op} ON "
                                  "finance_bank_reconciliations BEGIN SELECT RAISE(ABORT, 'immutable'); END"))
            conn.execute(text("INSERT INTO finance_bank_reconciliations VALUES (7, 3, 11, 5, '2026-11-12 10:00:00')"))
            conn.execute(text('DELETE FROM schema_migrations WHERE version > 92'))
        apply_migrations(upgraded)
        insp = inspect(upgraded)
        assert not [i for i in insp.get_indexes('finance_bank_reconciliations') if i['unique']]
        assert not insp.get_unique_constraints('finance_bank_reconciliations')
        assert {i['name'] for i in insp.get_indexes('finance_bank_reconciliations')} >= {
            'ix_finance_bank_reconciliations_statement_line_id', 'ix_finance_bank_reconciliations_journal_id'}
        with upgraded.begin() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION == 93
            assert conn.execute(text('SELECT id, statement_line_id, journal_id, ticket_id FROM finance_bank_reconciliations')).all() == [(7, 3, 11, 5)]
            conn.execute(text('PRAGMA foreign_keys=OFF'))   # fictional ids with no statement line behind them
            conn.execute(text("INSERT INTO finance_bank_reconciliations (id, statement_line_id, journal_id, ticket_id, created_at) "
                              "VALUES (8, 3, 11, 6, '2026-11-13 10:00:00')"))   # matched again: allowed now
        for sql in ('UPDATE finance_bank_reconciliations SET journal_id = 12 WHERE id = 7',
                    'DELETE FROM finance_bank_reconciliations WHERE id = 7'):
            with pytest.raises(Exception):
                with upgraded.begin() as conn:
                    conn.execute(text(sql))
        apply_migrations(upgraded)                                        # running it again changes nothing
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT COUNT(*) FROM finance_bank_reconciliations')) == 2
    finally:
        upgraded.dispose()


def test_fresh_schema_has_no_unique_rule_on_bank_matches(tmp_path):
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    try:
        Base.metadata.create_all(fresh)
        insp = inspect(fresh)
        assert not [i for i in insp.get_indexes('finance_bank_reconciliations') if i['unique']]
        assert not insp.get_unique_constraints('finance_bank_reconciliations')
    finally:
        fresh.dispose()
