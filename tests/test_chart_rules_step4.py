"""Plan step 4: inactive blockers, rename and display code, other names, sub-account rules. Fictional data."""
from sqlalchemy import select
from .conftest import write
from .test_v0914_chart_of_accounts import books
from .test_v098_universal_accounting import save
from studioos.chart_of_accounts import chart_rows
from studioos.chart_usage import where_used
from studioos.db import SessionLocal, GLAccount


def chart(admin, entity):
    return {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']}


def update(admin, entity, account_id, **fields):
    return write(admin, 'post', '/api/books/accounts/update', {'entity_id': entity, 'account_id': account_id, 'why': 'Fictional change', **fields})


def committed(admin, r):
    assert r.status_code == 200, r.text
    save(admin, r.json())


def test_rename_shows_everywhere_and_keeps_the_ledger_account(admin):
    pid, entity = books(admin)
    c = chart(admin, entity)['TRANSPORT']
    committed(admin, update(admin, entity, c['id'], name='Site Transport and Carriage', display_code='5-210'))
    now = chart(admin, entity)['TRANSPORT']          # the system code never changes
    assert now['name'] == 'Site Transport and Carriage' and now['display_code'] == '5-210'
    with SessionLocal() as db:
        assert db.get(GLAccount, c['id']).name == c['name']      # the ledger row is untouched
        assert chart_rows(db, entity)[c['id']]['own_name'] == c['name']


def test_names_must_be_unique_including_other_names_and_pending(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    t, r = ch['TRANSPORT'], ch['REPAIRS']
    assert update(admin, entity, t['id'], name=r['name'].upper()).status_code == 422
    assert update(admin, entity, t['id'], name='  ' + r['name'] + ' ').status_code == 422
    alias = ch['CEMENT']['name'] if False else ch['CASH']['name']
    committed(admin, update(admin, entity, t['id'], aliases_add=['Lorry hire']))
    bad = update(admin, entity, r['id'], name='lorry   hire')
    assert bad.status_code == 422 and 'already' in bad.text
    assert update(admin, entity, r['id'], aliases_add=['lorry hire']).status_code == 422
    first = update(admin, entity, r['id'], name='Repairs and Upkeep')
    assert first.status_code == 200
    clash = update(admin, entity, t['id'], name='Repairs and Upkeep')
    assert clash.status_code == 422 and 'waiting' in clash.text


def test_display_codes_are_checked(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    a, b = ch['TRANSPORT'], ch['REPAIRS']
    assert update(admin, entity, a['id'], display_code='bad code!').status_code == 422
    assert update(admin, entity, a['id'], display_code=b['code']).status_code == 422       # clashes with a system code
    committed(admin, update(admin, entity, a['id'], display_code='T-1'))
    assert update(admin, entity, b['id'], display_code='t-1').status_code == 422
    committed(admin, update(admin, entity, a['id'], display_code=''))                       # clearing is allowed
    assert chart(admin, entity)['TRANSPORT']['display_code'] == ''


def test_other_names_can_be_added_and_removed(admin):
    pid, entity = books(admin)
    t = chart(admin, entity)['TRANSPORT']
    committed(admin, update(admin, entity, t['id'], aliases_add=['Carriage', 'Lorry fare']))
    committed(admin, update(admin, entity, t['id'], aliases_remove=['carriage']))
    with SessionLocal() as db:
        assert chart_rows(db, entity)[t['id']]['aliases'][-1] == 'Lorry fare' and 'Carriage' not in chart_rows(db, entity)[t['id']]['aliases']


def test_inactive_is_refused_with_the_reasons(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    with SessionLocal() as db:
        # a bank rule that suggests an account blocks it: use the real route when it exists, else a direct fictional use
        reasons = where_used(db, entity, ch['CEMENT']['id'])
        assert reasons == []                                                                # the standard chart alone uses nothing
    # a sub-account makes its parent refuse
    r = write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': 'Cement Premium', 'parent_id': ch['CEMENT']['id'], 'account_type': 'cost_of_goods_sold'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    bad = update(admin, entity, ch['CEMENT']['id'], is_active=False)
    assert bad.status_code == 422 and 'sub-accounts' in bad.text


def test_sub_account_rules(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    bank = next(a for a in ch.values() if a['account_type'] == 'bank' and not a['is_group'])
    r = write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': 'Under the bank', 'parent_id': bank['id'], 'account_type': 'other_current_asset'})
    assert r.status_code == 422 and 'sub-accounts' in r.text
    locked = ch['INPUT_CGST']
    r = write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': 'Under tax', 'parent_id': locked['id'], 'account_type': 'input_tax'})
    assert r.status_code == 422 and 'system account' in r.text


def test_type_change_cannot_change_the_ledger_kind(admin):
    pid, entity = books(admin)
    t = chart(admin, entity)['TRANSPORT']
    bad = update(admin, entity, t['id'], account_type='income')
    assert bad.status_code == 422
