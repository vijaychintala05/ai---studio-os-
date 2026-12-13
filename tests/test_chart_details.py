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
    full = general_ledger(*_db_args(entity, ap['id']))
    with SessionLocal() as db:
        page = general_ledger_page(db, entity, ap['id'], offset=0, limit=1)
    assert page['total_entries'] == len(full['entries']) == 1
    assert page['closing_signed_debit_paise'] == full['closing_signed_debit_paise'] and page['entries'][0]['running_balance_paise'] == full['entries'][0]['running_balance_paise']
    with SessionLocal() as db:
        assert general_ledger_page(db, entity, ap['id'], offset=5, limit=10)['entries'] == []
        assert general_ledger_page(db, entity, ap['id'], limit=9999)['limit'] == 500


def _db_args(entity, account_id):
    class _Ctx:
        def __enter__(self):
            self.db = SessionLocal()
            return self.db
    db = SessionLocal()
    return db, entity, account_id


def test_people_outside_the_amount_roles_see_no_amounts(admin):
    pid, entity = _entry(admin)
    cement = account(entity, 'Cement')
    from studioos.chart_details import account_details
    with SessionLocal() as db:
        d = account_details(db, entity, cement.id, amounts=False)
    assert d['amounts_hidden'] and 'ledger' not in d and 'rolled_up' not in d


def test_watch_list_is_personal_and_limited(admin):
    pid, entity = _entry(admin)
    cement = account(entity, 'Cement')
    assert admin.put(f'/api/finance-ledger/account/{entity}/{cement.id}/watch').status_code in (200, 403)
    r = write(admin, 'put', f'/api/finance-ledger/account/{entity}/{cement.id}/watch')
    assert r.status_code == 200 and r.json()['watching'] is True
    w = admin.get('/api/finance-ledger/watchlist').json()['accounts']
    assert [a['name'] for a in w] == ['Cement'] and w[0]['balance_paise'] == 2_100_000
    assert admin.get(f'/api/finance-ledger/account/{entity}/{cement.id}').json()['watching'] is True
    accounts = admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']
    for a in [x for x in accounts if x['postable']][:MAX_WATCH + 2]:
        out = write(admin, 'put', f'/api/finance-ledger/account/{entity}/{a["id"]}/watch')
        if out.status_code == 422:
            assert str(MAX_WATCH) in out.text
            break
    else:
        raise AssertionError('the limit was never reached')
    assert write(admin, 'put', f'/api/finance-ledger/account/{entity}/{cement.id}/watch?on=false').json()['watching'] is False


def test_a_file_can_be_attached_to_an_account(admin):
    pid, entity = books(admin)
    acc = account(entity, 'Cement')
    from studioos.db import Document
    with SessionLocal() as db:
        doc = Document(name='fictional-note.txt', relative_path='', category='note', project_id=pid) if True else None
        db.add(doc); db.commit(); doc_id = doc.id
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_attach_document', 'evidence': 'Fictional file',
              'data': {'entity_id': entity, 'target_kind': 'gl_account', 'target_id': acc.id, 'document_id': doc_id, 'note': 'Rate card'}})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    d = admin.get(f'/api/finance-ledger/account/{entity}/{acc.id}').json()
    assert [f['note'] for f in d['files']] == ['Rate card']
    other = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_attach_document', 'evidence': 'x',
                  'data': {'entity_id': entity + 99, 'target_kind': 'gl_account', 'target_id': acc.id, 'document_id': doc_id}})
    assert other.status_code == 422
