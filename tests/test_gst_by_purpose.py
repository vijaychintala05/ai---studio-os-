"""Plan step 15 (T31): GST columns follow the account's purpose, never its name. Fictional data."""
from .conftest import write
from .test_v0914_chart_of_accounts import books, chat, approve, CEMENT
from .test_v098_universal_accounting import save


def _gstr3b(admin, entity):
    return admin.get(f'/api/books/reports/gstr3b?entity_id={entity}').json()


def test_renaming_a_tax_account_does_not_move_gst_between_columns(admin):
    pid, entity = books(admin)
    assert approve(admin, chat(admin, CEMENT)).status_code == 200
    before = _gstr3b(admin, entity)
    assert before['eligible_itc']['cgst_paise'] > 0 and before['eligible_itc']['sgst_paise'] > 0
    chart = {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']}
    for code, new in (('INPUT_CGST', 'Tax A'), ('INPUT_SGST', 'Tax B')):
        r = write(admin, 'post', '/api/books/accounts/update', {'entity_id': entity, 'account_id': chart[code]['id'], 'name': new, 'why': 'Fictional rename'})
        assert r.status_code == 200, r.text
        save(admin, r.json())
    after = _gstr3b(admin, entity)
    assert after['eligible_itc'] == before['eligible_itc']
    assert after['tax_accounts_to_check'] == []
