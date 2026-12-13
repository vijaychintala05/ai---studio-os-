"""Plan step 20: the extra reports, saved and scheduled reports. Fictional data."""
from datetime import date
from studioos.db import SessionLocal, NotificationEvent
from studioos import report_more as rm, report_saved
from tests.conftest import write
from tests.test_bank_reconciliation_batch import prepared


def _ent(admin, bank):
    return next(e['id'] for e in admin.get('/api/finance-ledger/entities').json()
                if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))


def test_every_new_report_runs_and_day_book_balances(admin, tmp_path, monkeypatch):
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)
    ent = _ent(admin, bank)
    from studioos.report_engine import MORE_KINDS
    for kind in [k for k in MORE_KINDS if k != 'pnl_by_tag']:
        r = admin.get(f'/api/books/reports/run?kind={kind}&entity_id={ent}&date_from=2025-01-01&date_to=2026-12-31')
        assert r.status_code == 200, (kind, r.text)
        assert r.json()['report']['kind'] == kind
    book = admin.get(f'/api/books/reports/run?kind=day_book&entity_id={ent}').json()
    for j in book['journals']:
        d = sum(l['amount_paise'] for l in j['lines'] if l['side'] == 'debit')
        c = sum(l['amount_paise'] for l in j['lines'] if l['side'] == 'credit')
        assert d == c
    gl = admin.get(f'/api/books/reports/run?kind=general_ledger&entity_id={ent}').json()
    for a in gl['accounts']:
        assert a['closing_paise'] == a['opening_paise'] + sum(l['amount_paise'] * (1 if l['side'] == 'debit' else -1) for l in a['lines'])
    bad = admin.get(f'/api/books/reports/run?kind=expenses_by_category&entity_id={ent}&project_id=999999')
    assert bad.status_code in (200, 422)


def test_ratio_maths_is_integer_and_safe_on_zero():
    assert rm._ratio(3, 2) == 150 and rm._ratio(1, 0) is None and rm._ratio(-3, 2) == -150


def test_saved_and_scheduled_reports(admin, tmp_path, monkeypatch):
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)
    ent = _ent(admin, bank)
    r = write(admin, 'post', '/api/books/reports/saved', {'name': 'Fictional monthly P&L', 'kind': 'pnl', 'params': {'entity_id': ent, 'preset': 'this_year'}})
    assert r.status_code == 200, r.text
    rid = r.json()['id']
    assert write(admin, 'post', '/api/books/reports/saved', {'name': 'x1', 'kind': 'pnl', 'params': {'secret': 1}}).status_code == 422
    assert write(admin, 'post', '/api/books/reports/saved', {'name': 'Shared', 'kind': 'pnl', 'params': {}, 'shared_roles': ['site_engineer']}).status_code == 422
    assert [x['id'] for x in admin.get('/api/books/reports/saved').json()['reports']] == [rid]
    me = admin.get('/api/auth/me').json()['user']['id']
    s = write(admin, 'post', '/api/books/reports/schedules', {'saved_report_id': rid, 'cadence': 'weekly', 'recipient_ids': [me]})
    assert s.status_code == 200, s.text
    with SessionLocal() as db:
        assert report_saved.run_due(db, date(2026, 12, 14)) == 1
        assert report_saved.run_due(db, date(2026, 12, 15)) == 0
        assert report_saved.run_due(db, date(2026, 12, 21)) == 1
        ev = db.query(NotificationEvent).filter(NotificationEvent.kind == 'report').first()
        assert 'paise' not in ev.body and 'Sign in' in ev.body
        db.commit()
    assert write(admin, 'post', f'/api/books/reports/saved/{rid}/remove', {}).status_code == 200
    assert admin.get('/api/books/reports/saved').json()['reports'] == []


def test_every_report_makes_a_pdf(admin, tmp_path, monkeypatch):
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)
    ent = _ent(admin, bank)
    from studioos.report_engine import ALL_KINDS
    for kind in [k for k in ALL_KINDS if k != 'pnl_by_tag']:
        r = admin.get(f'/api/books/reports/run.pdf?kind={kind}&entity_id={ent}&date_from=2025-01-01&date_to=2026-12-31')
        assert r.status_code == 200 and r.content[:5] == b'%PDF-', (kind, r.text[:200])
