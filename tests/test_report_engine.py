"""Plan step 19: one report runner; the old report addresses give the same figures. Fictional data."""
from datetime import date
from studioos.db import SessionLocal
from studioos import report_engine as eng, financial_statements as fs
from tests.test_bank_reconciliation_batch import prepared


def test_presets_use_an_april_to_march_year():
    t = date(2026, 5, 20)
    assert eng.preset_range('this_year', t) == ('2026-04-01', '2027-03-31')
    assert eng.preset_range('last_year', t) == ('2025-04-01', '2026-03-31')
    assert eng.preset_range('this_quarter', t) == ('2026-04-01', '2026-06-30')
    assert eng.preset_range('last_quarter', date(2026, 2, 10)) == ('2025-10-01', '2025-12-31')
    assert eng.preset_range('this_year', date(2026, 2, 10)) == ('2025-04-01', '2026-03-31')
    assert eng.preset_range('month_to_date', t) == ('2026-05-01', '2026-05-20')
    assert eng.preset_range('last_month', date(2026, 1, 5)) == ('2025-12-01', '2025-12-31')


def test_compare_periods_step_back_by_whole_months():
    got = eng.compare_periods({'compare': 2}, '2026-04-01', '2026-06-30')
    assert got == [('2026-01-01', '2026-03-31'), ('2025-10-01', '2025-12-31')]
    assert eng.compare_periods({'compare': 1}, '2026-04-10', '2026-04-19') == [('2026-03-31', '2026-04-09')]


def test_runner_matches_the_old_functions_and_the_old_routes(admin, tmp_path, monkeypatch):
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)
    ent = next(e['id'] for e in admin.get('/api/finance-ledger/entities').json()
               if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))
    with SessionLocal() as db:
        want = fs.trial_balance_report(db, ent, date_from='2026-01-01', date_to='2026-12-31')
    got = admin.get(f'/api/books/reports/trial-balance?entity_id={ent}&date_from=2026-01-01&date_to=2026-12-31').json()
    for k, v in want.items():
        assert got[k] == v
    assert got['drill']['ledger_filters']['date_from'] == '2026-01-01'
    run = admin.get(f'/api/books/reports/run?kind=pnl&entity_id={ent}&preset=this_year&compare=2').json()
    assert len(run['compare']) == 2 and run['report']['kind'] == 'pnl'
    assert admin.get(f'/api/books/reports/run?kind=nope&entity_id={ent}').status_code == 422
    assert admin.get(f'/api/books/reports/run?kind=balance_sheet&entity_id={ent}&compare=1').status_code == 422
    assert admin.get(f'/api/books/reports/pnl?entity_id={ent}&date_from=2026-05-01&date_to=2026-04-01').status_code == 422
