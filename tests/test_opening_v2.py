"""Opening balances v2: unbalanced input gets a balancing line, one opening at a time, the accounts lock area, CSV fill."""
from .conftest import write
from .test_opening_balances import data, propose
from .test_v098_universal_accounting import save


def test_unbalanced_opening_gets_a_balancing_line(admin):
    d = data(admin)
    eid = d['entity_id']
    d['balances'][0]['signed_paise'] = 900000
    p = propose(admin, d)
    assert p.status_code == 200, p.text
    save(admin, p.json())
    tb = admin.get(f'/api/finance-ledger/trial-balance/{eid}').json()
    assert tb['total_debit_paise'] == tb['total_credit_paise']
    chart = {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{eid}').json()['accounts']}
    adj = [a for a in chart.values() if a.get('system_key') == 'opening_balance_adjustments']
    assert adj


def test_balance_on_the_adjustment_account_is_refused(admin):
    d = data(admin)
    eid = d['entity_id']
    chart = admin.get(f'/api/finance-ledger/chart/{eid}').json()['accounts']
    adj = next(a for a in chart if a.get('system_key') == 'opening_balance_adjustments')
    d['balances'].append({'account_id': adj['id'], 'signed_paise': 5})
    assert propose(admin, d).status_code == 422


def test_accounts_lock_blocks_an_opening_for_that_month(admin):
    d = data(admin)
    eid = d['entity_id']
    r = write(admin, 'post', '/api/period/propose', {'kind': 'period_area_lock', 'data': {
        'entity_id': eid, 'year_month': '2026-01', 'area': 'accounts', 'reason': 'Fictional month end'}})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    blocked = propose(admin, d)
    assert blocked.status_code == 422 and '2026-01' in blocked.text, blocked.text


def test_opening_csv_fills_the_grid(admin):
    d = data(admin)
    eid = d['entity_id']
    r = write(admin, 'post', '/api/books/opening-balances/csv', {'entity_id': eid, 'csv_text': 'Account,Debit,Credit\nCASH,200.00,\nOWNER_CAPITAL,,200.00\nNo such,5,\n'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j['count'] == 2 and len(j['problems']) == 1
    assert sorted(b['signed_paise'] for b in j['balances']) == [-20000, 20000]
