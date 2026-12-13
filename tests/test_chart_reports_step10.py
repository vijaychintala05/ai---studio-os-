"""Plan step 10: one trial balance, parent roll-up, inactive accounts that still hold a balance, Moved entries report."""
from .test_chart_moves import setup, lines_on, move
from .test_v098_universal_accounting import save
from studioos.db import SessionLocal
from studioos.accounting_kernel import trial_balance


def test_kernel_and_report_trial_balance_agree_and_show_moved_entries(admin):
    pid, entity, ch = setup(admin)
    r = move(admin, entity, ch['CEMENT']['id'], ch['PLYWOOD_BOARDS']['id'], lines_on(ch['CEMENT']['id']))
    assert r.status_code == 200, r.text
    save(admin, r.json())
    rep = admin.get(f'/api/books/reports/trial-balance?entity_id={entity}').json()
    assert rep['balanced'] and 'groups' in rep
    with SessionLocal() as db:
        k = trial_balance(db, entity)
    assert k['balanced']
    assert k['total_debit_paise'] == rep['totals']['closing_debit_paise']
    assert k['total_credit_paise'] == rep['totals']['closing_credit_paise']
    row = next(x for x in rep['rows'] if x['account_id'] == ch['PLYWOOD_BOARDS']['id'])
    assert row['active'] is True and 'parent_id' in row
    mv = admin.get(f'/api/books/reports/moved-entries?entity_id={entity}').json()
    assert len(mv['rows']) == 1 and mv['rows'][0]['from_account'] and mv['total_paise'] > 0
    csv = admin.get(f'/api/books/reports/export.csv?entity_id={entity}&kind=moved-entries')
    assert csv.status_code == 200 and 'Correcting journal' in csv.text
