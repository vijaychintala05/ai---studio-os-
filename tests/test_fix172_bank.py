"""Bank statement: the person importing sends the statement itself as the proof, and the reconciliation screen never says
Reconciled while something is still open. Fictional data only."""
import base64
import uuid

from tests.conftest import write
from tests.test_people_phase1 import staff
from tests.test_zoho_bookkeeping import _setup_with_chart

from studioos.bank_feed import closing_row, parse_bank_csv

CSV = ('Txn Date,Particulars,Withdrawal,Deposit,Balance\n'
       '05/04/2026,NEFT FICTIONAL CLIENT,,50000.00,1050000.00\n'
       '06/04/2026,CHQ FICTIONAL VENDOR,10000.00,,1040000.00\n')


def _bank(admin):
    from sqlalchemy import select
    from studioos.db import RegisteredBank, SessionLocal
    entity = _setup_with_chart(admin)[0]
    with SessionLocal() as db:
        return db.scalar(select(RegisteredBank.id).where(RegisteredBank.entity_id == entity))


def _send(client, bank, text):
    up = write(client, 'post', '/api/intake/upload', {'filename': 'fictional-statement.csv',
               'base64': base64.b64encode(text.encode()).decode(), 'request_id': 'form-' + uuid.uuid4().hex})
    assert up.status_code == 200, up.text
    return write(client, 'post', f'/api/books/bank-feed/{bank}/import-csv', {'csv_text': text, 'evidence_intake_id': up.json()['id']})


def test_accounts_can_import_with_the_statement_itself_as_proof(admin, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path))
    bank = _bank(admin)
    before = admin.get(f'/api/books/banks/{bank}/brs').json()
    assert before['status'] == 'no_statement' and before['reconciled'] is False

    accounts = staff(admin, 'fx-bank-accounts', 'accounts')[0]
    made = _send(accounts, bank, CSV)
    assert made.status_code == 200, made.text
    assert made.json()['imported_count'] == 2
    saved = write(admin, 'post', f"/api/tickets/{made.json()['ticket_id']}/approve-and-save", {})
    assert saved.status_code == 200, saved.text

    # Both lines rest on the one kept file, and it can be opened and checked again later.
    from sqlalchemy import select
    from studioos.accounting_kernel import _statement_evidence_hash
    from studioos.db import Document, FinanceBankStatementLine, SessionLocal
    with SessionLocal() as db:
        lines = db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == bank)).all()
        assert len(lines) == 2 and len({x.evidence_document_id for x in lines}) == 1
        doc = db.get(Document, lines[0].evidence_document_id)
        assert _statement_evidence_hash(doc) == lines[0].evidence_sha256

    after = admin.get(f'/api/books/banks/{bank}/brs').json()
    assert after['bank_closing'] == {'date': '2026-04-06', 'balance_paise': 104_000_000}
    assert after['statement_balance_paise'] == 104_000_000
    assert after['lines_left'] == 2 and after['reconciled'] is False
    assert after['difference_paise'] != 0          # the opening money never reached the books, and now it shows


def test_somebody_elses_upload_is_not_a_proof(admin, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path))
    bank = _bank(admin)
    up = write(admin, 'post', '/api/intake/upload', {'filename': 'fictional-other.csv', 'base64': base64.b64encode(CSV.encode()).decode()})
    accounts = staff(admin, 'fx-bank-accounts-2', 'accounts')[0]
    r = write(accounts, 'post', f'/api/books/bank-feed/{bank}/import-csv', {'csv_text': CSV, 'evidence_intake_id': up.json()['id']})
    assert r.status_code == 422, r.text


def test_the_closing_balance_is_the_newest_line_whichever_way_the_file_runs():
    rows = parse_bank_csv(CSV)
    assert closing_row(rows)['balance_paise'] == 104_000_000
    assert closing_row(list(reversed(rows)))['balance_paise'] == 104_000_000
    one_day = parse_bank_csv(CSV.replace('06/04', '05/04'))
    assert closing_row(one_day)['balance_paise'] == 104_000_000
    assert closing_row(list(reversed(one_day)))['balance_paise'] == 104_000_000
    assert closing_row(parse_bank_csv('Date,Ref,Amount\n05/04/2026,A,10\n')) is None
