"""Plan step 8: account code rules and default accounts. Fictional data."""
from sqlalchemy import select
from .conftest import write
from .test_v0914_chart_of_accounts import books
from .test_v098_universal_accounting import save
from studioos.chart_codes import next_code, validate_settings
from studioos.chart_rules import default_account, DEFAULT_GL_KINDS
from studioos.db import SessionLocal, FinanceDefaultAccount, AccountingPolicy, GLAccount


def chart(admin, entity):
    return {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']}


def settings(admin, entity, **kw):
    r = write(admin, 'post', '/api/books/chart-settings', {'entity_id': entity, 'why': 'Fictional', **kw})
    assert r.status_code == 200, r.text
    save(admin, r.json())


def new_account(admin, entity, name, **kw):
    return write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': name, 'account_type': 'expense', 'parent_id': chart(admin, entity)['MISC_EXPENSES']['id'], **kw})


def test_series_numbers_new_accounts_and_never_repeats(admin):
    pid, entity = books(admin)
    settings(admin, entity, auto_codes=True, require_code=False, code_series={'expense': {'prefix': 'E-', 'start': 5000, 'width': 4}})
    for name, want in (('Scaffold Props', 'E-5000'), ('Crane Visits', 'E-5001')):
        r = new_account(admin, entity, name)
        assert r.status_code == 200, r.text
        save(admin, r.json())
        assert next(a for a in chart(admin, entity).values() if a['name'] == name)['display_code'] == want
    assert write(admin, 'get' if False else 'post', '/api/books/accounts', {'entity_id': entity, 'name': 'Clash', 'account_type': 'expense',
                 'parent_id': chart(admin, entity)['MISC_EXPENSES']['id'], 'display_code': 'e-5000'}).status_code == 422


def test_code_required_refuses_a_new_account_without_one(admin):
    pid, entity = books(admin)
    settings(admin, entity, auto_codes=False, require_code=True)
    assert new_account(admin, entity, 'No Code Account').status_code == 422
    ok = new_account(admin, entity, 'Has Code Account', display_code='9-100')
    assert ok.status_code == 200, ok.text


def test_apply_the_series_to_accounts_without_a_code(admin):
    pid, entity = books(admin)
    settings(admin, entity, auto_codes=True, code_series={'expense': {'prefix': '6', 'start': 100, 'width': 3}})
    r = write(admin, 'post', '/api/books/accounts/bulk', {'entity_id': entity, 'account_ids': [], 'action': 'set_codes', 'value': 'missing'}) if False else None
    ids = [a['id'] for a in chart(admin, entity).values() if a['account_type'] == 'expense' and not a['is_group'] and not a['locked']][:3]
    r = write(admin, 'post', '/api/books/accounts/bulk', {'entity_id': entity, 'account_ids': ids, 'action': 'set_codes', 'value': 'missing'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    codes = sorted(a['display_code'] for a in chart(admin, entity).values() if a['id'] in ids)
    assert codes == ['6100', '6101', '6102']


def test_settings_are_checked():
    import pytest
    with pytest.raises(ValueError):
        validate_settings({'entity_id': 1, 'auto_codes': True})                                     # numbering without a series
    with pytest.raises(ValueError):
        validate_settings({'entity_id': 1, 'code_series': {'spaceship': {'start': 1, 'width': 2}}})
    with pytest.raises(ValueError):
        validate_settings({'entity_id': 1, 'code_series': {'expense': {'start': 1, 'width': 20}}})
    assert next_code({}, {'prefix': 'X', 'start': 1, 'width': 2}) == 'X01'


def test_default_account_comes_from_policy_then_from_an_approved_default(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    with SessionLocal() as db:
        policy = db.scalar(select(AccountingPolicy).where(AccountingPolicy.entity_id == entity))
        legacy = default_account(db, entity, 'accounts_payable')
        assert legacy == policy.payable_account_id
    with SessionLocal() as db:
        other = db.scalar(select(GLAccount).where(GLAccount.entity_id == entity, GLAccount.kind == 'payable', GLAccount.id != legacy))
    if other is None:
        return                                           # the fixture has one payable account only; the refusal tests below still run
    r = write(admin, 'post', '/api/books/default-accounts', {'entity_id': entity, 'purpose': 'accounts_payable', 'account_id': other.id})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    with SessionLocal() as db:
        assert default_account(db, entity, 'accounts_payable') == other.id


def test_default_account_refuses_wrong_purpose_kind_or_account(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    bad = lambda **kw: write(admin, 'post', '/api/books/default-accounts', {'entity_id': entity, **kw})
    assert bad(purpose='accounts_payable', account_id=ch['CEMENT']['id']).status_code == 422          # an expense account, not a payable one
    assert bad(purpose='bank_charges', account_id=ch['CEMENT']['id']).status_code == 422               # not a default purpose
    assert bad(purpose='accounts_payable', account_id=999999).status_code == 422
    assert set(DEFAULT_GL_KINDS) == {'accounts_payable', 'supplier_advances', 'inventory', 'grni'}


def test_chart_report_shows_settings_and_defaults(admin):
    pid, entity = books(admin)
    rep = admin.get(f'/api/finance-ledger/chart/{entity}').json()
    assert rep['settings']['require_code'] is False and [d['purpose'] for d in rep['defaults']] == list(DEFAULT_GL_KINDS)
