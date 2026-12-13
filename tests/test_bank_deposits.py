"""Plan step 18: banking receipts held in Undeposited Funds together. Fictional data."""
from sqlalchemy import select, func
from studioos.accounting_kernel import _post_lines
from studioos.bank_periods import undeposited_account
from studioos.db import FinanceDeposit, GLAccount, GLLine, RegisteredBank, SessionLocal
from tests.conftest import write
from tests.test_v098_universal_accounting import save
from tests.test_zoho_bookkeeping import _setup_with_chart


def test_deposit_moves_receipts_to_the_bank_once(admin):
    entity, _, _ = _setup_with_chart(admin)
    t = write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': 'Fictional Deposit Bank', 'account_type': 'bank', 'masked_identifier': 'XXXX4321'})
    assert t.status_code == 200, t.text
    save(admin, t.json())
    with SessionLocal() as db:
        bank = db.scalar(select(RegisteredBank).where(RegisteredBank.entity_id == entity))
        undep = undeposited_account(db, entity)
        assert undep is not None, 'the standard chart should hold an Undeposited Funds account'
        income = db.scalar(select(GLAccount).where(GLAccount.entity_id == entity, GLAccount.kind == 'income'))
        ticket_id = t.json()['ticket_id']
        js = []
        for n, amt in enumerate((50_000, 25_000)):
            j = _post_lines(db, entity_id=entity, event_kind='TEST_RECEIPT', event_key=f'fictional-receipt-{n}', source_id=n + 1,
                            lines=[(undep.id, 'debit', amt, None), (income.id, 'credit', amt, None)], ticket_id=ticket_id, policy_version=1, entry_date='2026-05-01')
            js.append(j.id)
        db.commit()
        bank_id, bank_gl, undep_id = bank.id, bank.gl_account_id, undep.id
    d = write(admin, 'post', '/api/books/deposits', {'bank_id': bank_id, 'receipt_journal_ids': js, 'note': 'Fictional deposit slip'})
    assert d.status_code == 200, d.text
    assert write(admin, 'post', f"/api/tickets/{d.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    with SessionLocal() as db:
        dep = db.scalar(select(FinanceDeposit))
        assert dep.total_paise == 75_000
        side = {l.account_id: (l.side, l.amount_paise) for l in db.scalars(select(GLLine).where(GLLine.journal_id == dep.journal_id))}
        assert side == {bank_gl: ('debit', 75_000), undep_id: ('credit', 75_000)}
    again = write(admin, 'post', '/api/books/deposits', {'bank_id': bank_id, 'receipt_journal_ids': js[:1]})
    assert again.status_code == 422 and 'already' in again.text
    assert write(admin, 'post', '/api/books/deposits', {'bank_id': bank_id, 'receipt_journal_ids': [999999]}).status_code == 422


def test_a_card_account_is_a_liability_kind_of_account(admin):
    entity, _, _ = _setup_with_chart(admin)
    t = write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': 'Fictional Card', 'account_type': 'bank', 'masked_identifier': 'XXXX9999', 'kind': 'card'})
    assert t.status_code == 200, t.text
    save(admin, t.json())
    with SessionLocal() as db:
        b = db.scalar(select(RegisteredBank).where(RegisteredBank.display_name == 'Fictional Card'))
        assert b.kind == 'card' and db.get(GLAccount, b.gl_account_id).kind == 'credit_card'
        from studioos.chart_of_accounts import chart_rows
        row = chart_rows(db, entity)[b.gl_account_id]
        assert row['nature'] == 'liability' and row['account_type'] == 'credit_card'
    bad = write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': 'Fictional Odd', 'account_type': 'bank', 'masked_identifier': 'XXXX1', 'kind': 'cheque'})
    assert bad.status_code == 422
