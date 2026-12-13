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


def test_exclude_undo_import_and_restore(admin, tmp_path, monkeypatch):
    from studioos.db import FinanceBankLineExclusion
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    lines = [p['statement_line_id'] for p in pairs]
    ticket = next(l['ticket_id'] for l in _lines(admin, bank) if l['id'] == lines[0])
    r = write(admin, 'post', '/api/books/bank-lines/exclude', {'bank_id': bank, 'undo_import_ticket_id': ticket, 'reason': 'Fictional wrong file'})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    feed = admin.get(f'/api/books/bank-feed/{bank}').json()
    assert not [l for l in feed['uncategorised'] if l['id'] in lines]
    assert _draft(admin, bank, statement_line_ids=lines, journal_ids=[p['journal_id'] for p in pairs]).status_code == 422
    with SessionLocal() as db:
        ex = list(db.scalars(select(FinanceBankLineExclusion.id)))
    assert len(ex) == len(lines)
    back = write(admin, 'post', '/api/books/bank-lines/restore', {'exclusion_ids': ex, 'reason': 'Fictional restore'})
    assert write(admin, 'post', f'/api/tickets/{back.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    assert [l for l in admin.get(f'/api/books/bank-feed/{bank}').json()['uncategorised'] if l['id'] in lines]


def test_categorise_posts_and_matches_in_one_ticket(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    ent = next(e['id'] for e in admin.get('/api/finance-ledger/entities').json() if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))
    exp = _expense_account(admin, ent)
    line = pairs[0]['statement_line_id']
    r = write(admin, 'post', '/api/books/bank-lines/categorise', {'bank_id': bank, 'statement_line_id': line, 'account_id': exp['id'], 'record_as': 'charges'})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    assert next(l for l in _lines(admin, bank) if l['id'] == line)['matched'] is True


def test_rules_v2_all_any_and_approve_all(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    ent = next(e['id'] for e in admin.get('/api/finance-ledger/entities').json() if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))
    exp = _expense_account(admin, ent)
    rule = {'entity_id': ent, 'bank_id': bank, 'suggested_account_id': exp['id'], 'direction': 'outflow', 'record_as': 'charges'}
    # ALL: wording contains FX-B and amount over 500 paise -> only FX-B2 (999)
    r = write(admin, 'post', '/api/books/bank-rules', {**rule, 'criteria': [{'field': 'reference', 'op': 'contains', 'value': 'FX-B'}, {'field': 'amount', 'op': '>', 'value': 500}], 'match_all': True})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    feed = admin.get(f'/api/books/bank-feed/{bank}').json()
    hits = {l['id'] for l in feed['uncategorised'] if l['rule_suggestion']}
    assert hits == {pairs[1]['statement_line_id']}
    bad = write(admin, 'post', '/api/books/bank-rules', {**rule, 'criteria': [{'field': 'colour', 'op': 'is', 'value': 'x'}]})
    assert bad.status_code == 422
    t = write(admin, 'post', f'/api/books/bank-feed/{bank}/approve-suggested', {})
    assert t.status_code == 200 and t.json()['line_count'] == 1, t.text
    assert write(admin, 'post', f'/api/tickets/{t.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    assert next(l for l in _lines(admin, bank) if l['id'] == pairs[1]['statement_line_id'])['matched']
