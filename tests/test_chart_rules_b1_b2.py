"""Plan fixes B1 (an inactive account must stop taking postings) and B2 (a ticket must not drop profile columns).
Fictional data, disposable DB."""
import re
from pathlib import Path
from sqlalchemy import select
from .conftest import write
from .test_v098_universal_accounting import save
from .test_v0914_chart_of_accounts import books, account
from studioos.chart_rules import account_is_postable, postable_clause, next_profile, latest_profile, PROFILE_COPY_FIELDS
from studioos.db import SessionLocal, GLAccount, GLAccountProfile


def propose(admin, kind, data):
    if kind == 'finance_update_account':
        r = write(admin, 'post', '/api/books/accounts/update', data)
    else:
        r = write(admin, 'post', '/api/finance-ledger/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional approved change'})
    assert r.status_code == 200, r.text
    return r.json()


def test_inactive_account_is_not_postable_and_leaves_pickers(admin):
    pid, entity = books(admin)
    acc = account(entity, 'Cement')
    if acc is None:   # the standard may name it differently: take any expense posting account
        with SessionLocal() as db:
            acc = db.scalar(select(GLAccount).where(GLAccount.entity_id == entity, GLAccount.kind == 'expense', GLAccount.posting_allowed.is_(True)))
    with SessionLocal() as db:
        assert account_is_postable(db, db.get(GLAccount, acc.id))
        assert acc.id in db.scalars(select(GLAccount.id).where(postable_clause())).all()
    save(admin, propose(admin, 'finance_update_account', {'entity_id': entity, 'account_id': acc.id, 'is_active': False, 'why': 'Not used any more'}))
    with SessionLocal() as db:
        fresh = db.get(GLAccount, acc.id)
        assert fresh.active is True                       # the account row itself is never edited in place
        assert not account_is_postable(db, fresh)
        assert acc.id not in db.scalars(select(GLAccount.id).where(postable_clause())).all()
    save(admin, propose(admin, 'finance_update_account', {'entity_id': entity, 'account_id': acc.id, 'is_active': True, 'why': 'Needed again'}))
    with SessionLocal() as db:
        assert account_is_postable(db, db.get(GLAccount, acc.id))


def test_alias_ticket_keeps_type_description_and_active_flag(admin):
    pid, entity = books(admin)
    with SessionLocal() as db:
        acc = db.scalar(select(GLAccount).where(GLAccount.entity_id == entity, GLAccount.kind == 'expense', GLAccount.posting_allowed.is_(True)))
    save(admin, propose(admin, 'finance_update_account', {'entity_id': entity, 'account_id': acc.id, 'description': 'Site materials, fictional', 'why': 'Describe it'}))
    with SessionLocal() as db:
        before = latest_profile(db, acc.id)
        want = {f: getattr(before, f) for f in PROFILE_COPY_FIELDS if f != 'aliases'}
    save(admin, propose(admin, 'finance_account_alias', {'entity_id': entity, 'account_id': acc.id, 'alias': 'Raw materials', 'why': 'Another name'}))
    with SessionLocal() as db:
        after = latest_profile(db, acc.id)
        assert {f: getattr(after, f) for f in PROFILE_COPY_FIELDS if f != 'aliases'} == want
        assert 'Raw materials' in after.aliases and want['description'] == 'Site materials, fictional'


def test_next_profile_copies_every_column_and_refuses_unknown_ones():
    cols = {c.name for c in GLAccountProfile.__table__.columns} - {'id', 'account_id', 'ticket_id', 'created_at'}
    assert cols == set(PROFILE_COPY_FIELDS), 'a new profile column must be added to PROFILE_COPY_FIELDS'
    prev = GLAccountProfile(account_id=1, parent_id=2, is_group=False, nature='expense', account_type='cost_of_goods_sold',
                            description='x', is_active=False, child_kind='k', aliases=['a'], party_id=3, standard_key='s', ticket_id=9)
    new = next_profile(prev, account_id=1, ticket_id=10, description='y')
    assert new.description == 'y' and new.is_active is False and new.aliases == ['a'] and new.party_id == 3
    try:
        next_profile(prev, account_id=1, ticket_id=10, bogus=1)
        assert False
    except ValueError:
        pass


def test_no_module_decides_postable_from_the_raw_columns():
    root = Path(__file__).resolve().parent.parent / 'studioos'
    allowed = {'db.py', 'chart_rules.py', 'chart_of_accounts.py'}
    bad = [f.name for f in root.glob('*.py') if f.name not in allowed
           and re.search(r'\.posting_allowed|GLAccount\.active', f.read_text())]
    assert not bad, f'use chart_rules.account_is_postable / postable_clause instead: {bad}'


def test_type_change_and_inactive_refused_once_an_account_has_entries(admin):
    from .test_v0914_chart_of_accounts import chat, approve, CEMENT
    pid, entity = books(admin)
    reply = chat(admin, CEMENT)
    r = approve(admin, reply)
    assert r.status_code == 200, r.text
    cement = account(entity, 'Cement')
    with SessionLocal() as db:
        from studioos.chart_of_accounts import chart_rows
        row = chart_rows(db, entity)[cement.id]
    other_type = 'cost_of_goods_sold' if row['account_type'] != 'cost_of_goods_sold' else 'expense'
    bad = write(admin, 'post', '/api/books/accounts/update',
                {'entity_id': entity, 'account_id': cement.id, 'account_type': other_type, 'why': 'Try'})
    assert bad.status_code == 422 and 'already has entries' in bad.text
    bad = write(admin, 'post', '/api/books/accounts/update',
                {'entity_id': entity, 'account_id': cement.id, 'is_active': False, 'why': 'Try'})
    assert bad.status_code == 422 and 'still holds' in bad.text
    # an unused account may still change type and go inactive
    with SessionLocal() as db:
        from studioos.db import AccountingPolicy, GLLine
        control = {x for p in db.scalars(select(AccountingPolicy)) for x in (p.expense_account_id, p.payable_account_id)}
        used = set(db.scalars(select(GLLine.account_id)))
        free = db.scalar(select(GLAccount).where(GLAccount.entity_id == entity, GLAccount.kind == 'expense', GLAccount.posting_allowed.is_(True),
                                                  GLAccount.id.not_in(control | used)))
    ok = write(admin, 'post', '/api/books/accounts/update', {'entity_id': entity, 'account_id': free.id, 'is_active': False, 'why': 'Unused'})
    assert ok.status_code == 200, ok.text
