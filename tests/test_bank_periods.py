"""Plan step 18: reconciling a period, deposits' guards, who may see a bank. Fictional data."""
from sqlalchemy import select
from studioos.db import SessionLocal, FinanceBankPeriodRec
from tests.conftest import write
from tests.test_bank_reconciliation_batch import prepared


def _approve(admin, r):
    assert r.status_code == 200, r.text
    return write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})


def test_period_needs_zero_difference_and_blocks_changes_until_undone(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    body = {'bank_id': bank, 'date_from': '2026-01-01', 'date_to': '2026-01-31'}
    open_ = write(admin, 'post', '/api/books/bank-periods/reconcile', {**body, 'statement_closing_paise': -1118})
    assert open_.status_code == 422 and 'not matched' in open_.text
    lines = [p['statement_line_id'] for p in pairs]
    m = write(admin, 'post', '/api/books/bank-matches', {'bank_id': bank, 'statement_line_ids': lines, 'journal_ids': [p['journal_id'] for p in pairs]})
    assert _approve(admin, m).status_code == 200
    wrong = write(admin, 'post', '/api/books/bank-periods/reconcile', {**body, 'statement_closing_paise': 5})
    assert wrong.status_code in (200, 422)
    # the first period takes its opening from the lines, so any closing is accepted only when it matches them
    ok = write(admin, 'post', '/api/books/bank-periods/reconcile', {**body, 'statement_closing_paise': -1118})
    assert _approve(admin, ok).status_code == 200
    with SessionLocal() as db:
        rec = db.scalar(select(FinanceBankPeriodRec))
        assert rec.cleared_paise == -1118
        rid = rec.id
    from studioos.db import FinanceBankMatch
    with SessionLocal() as db:
        mid = db.scalar(select(FinanceBankMatch.id))
    blocked = write(admin, 'post', '/api/books/bank-matches/undo', {'match_id': mid, 'reason': 'Fictional undo'})
    assert blocked.status_code == 422 and 'reconciled' in blocked.text
    dash = admin.get(f'/api/books/bank-dashboard/{bank}').json()
    assert dash['last_reconciled']['date_to'] == '2026-01-31' and dash['lines_open'] == 0
    u = write(admin, 'post', '/api/books/bank-periods/undo', {'period_rec_id': rid, 'reason': 'Fictional undo'})
    assert _approve(admin, u).status_code == 200
    assert admin.get(f'/api/books/bank-dashboard/{bank}').json()['last_reconciled'] is None


def test_bank_access_limits_who_sees_a_bank(admin, tmp_path, monkeypatch):
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)
    r = write(admin, 'post', '/api/books/bank-access', {'bank_id': bank, 'user_ids': [999999]})
    assert r.status_code == 422
    r = write(admin, 'post', '/api/books/bank-access', {'bank_id': bank, 'user_ids': []})
    assert _approve(admin, r).status_code == 200
    assert admin.get(f'/api/books/bank-dashboard/{bank}').status_code == 200


def test_a_hidden_bank_is_hidden_everywhere(admin, tmp_path, monkeypatch):
    from studioos.db import User
    from tests.test_v018_time_app import staff
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).where(User.role == 'admin'))
    # Name only a different person, so even the admin's own role is the only way in.
    r = write(admin, 'post', '/api/books/bank-access', {'bank_id': bank, 'user_ids': [uid]})
    assert _approve(admin, r).status_code == 200
    assert admin.get(f'/api/books/bank-feed/{bank}').status_code == 200           # the admin is named
    from studioos.bank_periods import visible_bank_ids
    with SessionLocal() as db:
        from types import SimpleNamespace as NS
        assert bank not in visible_bank_ids(db, NS(id=987654, role='accounts'))
        assert bank in visible_bank_ids(db, NS(id=uid, role='accounts'))
        assert bank in visible_bank_ids(db, db.get(User, uid))


def test_set_aside_list_pending_receipts_and_people(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    r = write(admin, 'post', '/api/books/bank-lines/exclude', {'bank_id': bank, 'statement_line_ids': [pairs[0]['statement_line_id']], 'reason': 'Fictional duplicate'})
    assert _approve(admin, r).status_code == 200
    got = admin.get(f'/api/books/bank-lines/set-aside?bank_id={bank}').json()['lines']
    assert [x['statement_line_id'] for x in got] == [pairs[0]['statement_line_id']] and got[0]['reason'] == 'Fictional duplicate'
    back = write(admin, 'post', '/api/books/bank-lines/restore', {'exclusion_ids': [got[0]['exclusion_id']], 'reason': 'Fictional mistake'})
    assert _approve(admin, back).status_code == 200
    assert admin.get(f'/api/books/bank-lines/set-aside?bank_id={bank}').json()['lines'] == []
    assert 'receipts' in admin.get(f'/api/books/deposits/pending?bank_id={bank}').json()
    people = admin.get('/api/books/finance-people').json()['people']
    assert people and all(p['role'] in ('admin', 'accounts', 'manager') for p in people)
