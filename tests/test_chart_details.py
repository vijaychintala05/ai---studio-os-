"""Plan step 5: the account details reader, paged ledger, files on accounts, watch list and the gl_accounts reference registry."""
from sqlalchemy import select
from .conftest import write
from .test_v0914_chart_of_accounts import books, chat, approve, CEMENT, account
from studioos.db import Base, SessionLocal, GLAccount
from studioos.chart_details import GL_ACCOUNT_REFERENCES, MAX_WATCH
from studioos.finance_assurance import general_ledger, general_ledger_page


def test_every_column_pointing_at_an_account_is_in_the_registry():
    found = {f'{t.name}.{c.name}' for t in Base.metadata.sorted_tables for c in t.columns
             if any(fk.target_fullname == 'gl_accounts.id' for fk in c.foreign_keys)}
    assert found == set(GL_ACCOUNT_REFERENCES), (found ^ set(GL_ACCOUNT_REFERENCES))


def _entry(admin):
    pid, entity = books(admin)
    reply = chat(admin, CEMENT)
    assert approve(admin, reply).status_code == 200
    return pid, entity


def test_details_reader_gives_profile_balance_ledger_and_where_used(admin):
    pid, entity = _entry(admin)
    cement = account(entity, 'Cement')
    r = admin.get(f'/api/finance-ledger/account/{entity}/{cement.id}')
    assert r.status_code == 200, r.text
    d = r.json()
    assert d['account']['name'] == 'Cement' and d['breadcrumb'] and not d['account']['locked']
    assert d['ledger']['debit_paise'] == 2_100_000 and d['ledger']['closing_signed_debit_paise'] == 2_100_000
    assert [k['key'] for k in d['where_used']] == ['balance'] and d['history']


def test_paged_ledger_keeps_exact_balances(admin):
    pid, entity = _entry(admin)
    ap = next(a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts'] if a['name'] == 'Sri Ram Traders')
    with SessionLocal() as db:
        full = general_ledger(db, entity, ap['id'])
    with SessionLocal() as db:
        page = general_ledger_page(db, entity, ap['id'], offset=0, limit=1)
    assert page['total_entries'] == len(full['entries']) == 1
    assert page['closing_signed_debit_paise'] == full['closing_signed_debit_paise'] and page['entries'][0]['running_balance_paise'] == full['entries'][0]['running_balance_paise']
    with SessionLocal() as db:
        assert general_ledger_page(db, entity, ap['id'], offset=5, limit=10)['entries'] == []
        assert general_ledger_page(db, entity, ap['id'], limit=9999)['limit'] == 500
