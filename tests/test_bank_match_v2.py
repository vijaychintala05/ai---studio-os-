"""Plan step 16: one match for several statement lines and several entries, with adjustments. Fictional data."""
from sqlalchemy import select, func
from studioos.db import SessionLocal, FinanceBankMatch, FinanceBankMatchPart
from tests.conftest import write
from tests.test_bank_reconciliation_batch import prepared, count_matches


def _lines(admin, bank):
    return admin.get(f'/api/finance-ledger/bank-statement-lines/{bank}').json()['lines']


def _draft(admin, bank, **kw):
    return write(admin, 'post', '/api/books/bank-matches', {'bank_id': bank, **kw})


def _expense_account(admin, entity_of_bank):
    chart = admin.get(f'/api/finance-ledger/chart/{entity_of_bank}').json()['accounts']
    return next(a for a in chart if a.get('nature') == 'expense' and not a.get('is_group') and a.get('active', True))


def test_many_lines_to_many_entries_match_to_the_paisa(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    lines = [p['statement_line_id'] for p in pairs]
    journals = [p['journal_id'] for p in pairs]
    bad = _draft(admin, bank, statement_line_ids=lines, journal_ids=journals[:1])
    assert bad.status_code == 422 and 'paisa' in bad.text
    r = _draft(admin, bank, statement_line_ids=lines, journal_ids=journals)
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceBankMatch)) == 1
        assert db.scalar(select(func.count()).select_from(FinanceBankMatchPart)) == 4
    assert count_matches() == 0
    shown = _lines(admin, bank)
    assert all(l['matched'] for l in shown if l['id'] in lines)
    again = _draft(admin, bank, statement_line_ids=lines[:1], journal_ids=journals[:1])
    assert again.status_code == 422 and 'already' in again.text
    old = write(admin, 'post', f'/api/finance-ledger/banks/{bank}/reconciliation-draft', {'matches': pairs})
    assert old.status_code == 422


def test_adjustment_posts_a_bank_charge_and_undo_frees_the_lines(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    ent = next(e['id'] for e in admin.get('/api/finance-ledger/entities').json() if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))
    exp = _expense_account(admin, ent)
    lines = [p['statement_line_id'] for p in pairs]
    r = _draft(admin, bank, statement_line_ids=lines, journal_ids=[pairs[0]['journal_id']],
               adjustments=[{'account_id': exp['id'], 'side': 'debit', 'amount_paise': 999}], note='Fictional bank charge')
    assert r.status_code == 200, r.text
    ap = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
    assert ap.status_code == 200, ap.text
    with SessionLocal() as db:
        m = db.scalar(select(FinanceBankMatch))
        assert m.adjustment_journal_id is not None
        mid = m.id
    u = write(admin, 'post', '/api/books/bank-matches/undo', {'match_id': mid, 'reason': 'Fictional undo'})
    assert u.status_code == 200, u.text
    assert write(admin, 'post', f'/api/tickets/{u.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    free = _draft(admin, bank, statement_line_ids=lines[:1], journal_ids=[pairs[0]['journal_id']])
    assert free.status_code == 200, free.text
