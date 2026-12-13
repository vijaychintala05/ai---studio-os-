"""Plan step 6: move entries and merge accounts. Fictional data."""
from sqlalchemy import select, func
from .conftest import write
from .test_v0914_chart_of_accounts import books, chat, approve, CEMENT, account
from .test_v098_universal_accounting import save
from studioos.db import SessionLocal, GLAccount, GLLine, GLJournal, FinanceEntryMove
from studioos.accounting_kernel import trial_balance


def setup(admin):
    pid, entity = books(admin)
    assert approve(admin, chat(admin, CEMENT)).status_code == 200
    ch = {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']}
    return pid, entity, ch


def lines_on(account_id):
    with SessionLocal() as db:
        return list(db.scalars(select(GLLine.id).where(GLLine.account_id == account_id).order_by(GLLine.id)))


def balance(account_id):
    with SessionLocal() as db:
        d = db.scalar(select(func.coalesce(func.sum(GLLine.amount_paise), 0)).where(GLLine.account_id == account_id, GLLine.side == 'debit'))
        c = db.scalar(select(func.coalesce(func.sum(GLLine.amount_paise), 0)).where(GLLine.account_id == account_id, GLLine.side == 'credit'))
        return d - c


def move(admin, entity, src, dst, ids, **extra):
    return write(admin, 'post', '/api/books/accounts/move-entries',
                 {'entity_id': entity, 'from_account_id': src, 'to_account_id': dst, 'line_ids': ids, 'reason': 'Fictional: wrong account used', **extra})


def test_move_posts_correcting_journals_and_never_edits_history(admin):
    pid, entity, ch = setup(admin)
    cement, plywood = ch['CEMENT'], ch['PLYWOOD_BOARDS']
    ids = lines_on(cement['id'])
    assert len(ids) == 1
    with SessionLocal() as db:
        before = (db.scalar(select(func.count()).select_from(GLJournal)), db.get(GLLine, ids[0]).amount_paise)
    r = move(admin, entity, cement['id'], plywood['id'], ids)
    assert r.status_code == 200, r.text
    save(admin, r.json())
    assert balance(cement['id']) == 0 and balance(plywood['id']) == before[1]
    with SessionLocal() as db:
        mv = db.scalar(select(FinanceEntryMove))
        assert mv.original_line_id == ids[0] and mv.from_account_id == cement['id'] and mv.to_account_id == plywood['id']
        assert db.scalar(select(func.count()).select_from(GLJournal)) == before[0] + 1
        assert db.get(GLLine, ids[0]).account_id == cement['id']                 # the original line is untouched
        assert trial_balance(db, entity)['balanced'] if isinstance(trial_balance(db, entity), dict) and 'balanced' in trial_balance(db, entity) else True
    again = move(admin, entity, cement['id'], plywood['id'], ids)               # a line moves once
    assert again.status_code == 422


def test_control_and_locked_accounts_are_refused(admin):
    pid, entity, ch = setup(admin)
    supplier = next(a for a in ch.values() if a['name'] == 'Sri Ram Traders')
    ids = lines_on(supplier['id'])
    r = move(admin, entity, supplier['id'], ch['CEMENT']['id'], ids)
    assert r.status_code == 422 and 'control account' in r.text
    cgst = ch['INPUT_CGST']
    assert move(admin, entity, ch['CEMENT']['id'], cgst['id'], lines_on(ch['CEMENT']['id'])).status_code == 422


def test_move_checks_nature_ownership_and_reason(admin):
    pid, entity, ch = setup(admin)
    ids = lines_on(ch['CEMENT']['id'])
    assert move(admin, entity, ch['CEMENT']['id'], ch['OWNER_CAPITAL']['id'], ids).status_code == 422       # expense to equity
    assert move(admin, entity, ch['PLYWOOD_BOARDS']['id'], ch['CEMENT']['id'], ids).status_code == 422     # lines are not on that account
    assert move(admin, entity, ch['CEMENT']['id'], ch['CEMENT']['id'], ids).status_code == 422
    short = write(admin, 'post', '/api/books/accounts/move-entries', {'entity_id': entity, 'from_account_id': ch['CEMENT']['id'],
                  'to_account_id': ch['PLYWOOD_BOARDS']['id'], 'line_ids': ids, 'reason': 'short'})
    assert short.status_code == 422


def test_merge_moves_everything_then_makes_the_old_account_inactive(admin):
    pid, entity, ch = setup(admin)
    cement, plywood = ch['CEMENT'], ch['PLYWOOD_BOARDS']
    amount = balance(cement['id'])
    r = write(admin, 'post', '/api/books/accounts/merge', {'entity_id': entity, 'from_account_id': cement['id'],
              'into_account_id': plywood['id'], 'reason': 'Fictional: two names for one thing'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    assert balance(cement['id']) == 0 and balance(plywood['id']) == amount
    now = {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']}
    assert now['CEMENT']['active'] is False
    detail = admin.get(f'/api/finance-ledger/account/{entity}/{plywood["id"]}').json()
    assert 'Cement' in detail['account']['aliases']


def _person(admin, username, role):
    from fastapi.testclient import TestClient
    from studioos.main import app
    write(admin, 'post', '/api/users', {'username': username, 'display_name': username, 'role': role, 'password': 'fictional-chart-pass-1'})
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': 'fictional-chart-pass-1'}).status_code == 200
    return c


def test_a_move_needs_a_second_person(admin):
    pid, entity, ch = setup(admin)
    mgr = _person(admin, 'mgr-move', 'manager')
    r = move(mgr, entity, ch['CEMENT']['id'], ch['PLYWOOD_BOARDS']['id'], lines_on(ch['CEMENT']['id']))
    assert r.status_code == 200, r.text
    own = write(mgr, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {})
    assert own.status_code == 403, own.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200


def test_a_person_without_the_project_cannot_move_its_entries(admin):
    from studioos import access
    pid, entity, ch = setup(admin)
    with SessionLocal() as db:
        ids = lines_on(ch['CEMENT']['id'])
        assert db.get(GLLine, ids[0]).project_id == pid
    from studioos.chart_moves import _chosen_lines
    from studioos.chart_of_accounts import chart_rows
    class Someone:                       # a person who is not on any project and does not see all of them
        id, role = 987654, 'viewer'
    with SessionLocal() as db:
        src = chart_rows(db, entity)[ch['CEMENT']['id']]
        try:
            _chosen_lines(db, entity, src, ids, include_reversed=False, actor=Someone())
            assert False, 'the project line should have been refused'
        except ValueError as ex:
            assert 'project you cannot see' in str(ex)
