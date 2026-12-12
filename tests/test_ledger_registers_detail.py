"""Ledger registers give the screen what it shows: newest reversals first, with type and date,
closed periods with the day they closed, and advances with the supplier's name. Fictional data only."""
from .test_v099_financial_controls_and_views import _finance_cycle
from .test_v098_universal_accounting import propose, save, project, vendor, finance_setup


def test_reversal_register_newest_first_with_type_and_date(admin):
    entity, bill, payment, bank = _finance_cycle(admin)
    save(admin, propose(admin, 'finance_reverse_payment', {'payment_id': payment,
        'reason': 'Fictional bank entry was recorded incorrectly'}))
    save(admin, propose(admin, 'finance_reverse_bill', {'bill_id': bill,
        'reason': 'Fictional invoice voided by vendor'}))
    rows = admin.get(f'/api/finance-ledger/reversals/{entity}').json()
    assert rows[0]['id'] > rows[1]['id']
    first = rows[0]
    assert first['reason'] == 'Fictional invoice voided by vendor'
    assert first['kind'] and first['kind'] != 'Reversal'
    assert first['entry_date'] and len(first['entry_date']) == 10
    assert first['reversed_at']
    assert first['original_journal_id'] and first['reversing_journal_id']


def test_reversal_register_unknown_company_is_404(admin):
    assert admin.get('/api/finance-ledger/reversals/987654321').status_code == 404


def test_closed_period_register_has_closed_date(admin):
    from studioos.chart_of_accounts import local_today
    month = local_today().strftime('%Y-%m')
    entity = finance_setup(admin)
    save(admin, propose(admin, 'finance_close_period', {'entity_id': entity, 'year_month': month,
        'reason': 'Fictional period-end closure after review'}))
    row = admin.get(f'/api/finance-ledger/closed-periods/{entity}').json()[0]
    assert row['period'] == month
    assert row['closed_at'] and len(row['closed_at']) >= 10


def test_advance_register_names_the_supplier(admin):
    pid = project(admin); supplier = vendor(admin); entity = finance_setup(admin)
    bank = admin.get(f'/api/finance-ledger/banks/{entity}').json()[0]['id']
    save(admin, propose(admin, 'finance_enable_advances', {'entity_id': entity, 'advance_code': '1300'}))
    save(admin, propose(admin, 'finance_advance', {'entity_id': entity, 'supplier_id': supplier,
        'project_id': pid, 'bank_id': bank, 'amount_paise': 1_000_000,
        'payment_reference': 'FICT-ADV-NAME-01', 'idempotency_key': 'fictional-advance-name-01'}))
    row = admin.get(f'/api/finance-ledger/advances/{entity}').json()['advances'][0]
    assert row['supplier_name'] == 'ABC Fictional Suppliers'
    assert row['payment_reference'] == 'FICT-ADV-NAME-01'
