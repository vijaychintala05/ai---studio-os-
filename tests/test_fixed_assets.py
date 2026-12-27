"""Plan step 24: fixed assets and depreciation. Fictional data."""
from types import SimpleNamespace as NS
from datetime import date
from sqlalchemy import select, func
from studioos import fixed_assets as fa
from studioos.db import FinanceAssetDepreciation, GLAccount, GLJournal, GLLine, SessionLocal
from tests.conftest import write
from tests.test_bank_reconciliation_batch import prepared


def asset(**kw):
    return NS(**{'purchase_date': '2026-01-01', 'cost_paise': 120_000, 'salvage_paise': 0, 'method': 'slm', 'life_months': 12, 'rate_bps': None, **kw})


def test_straight_line_adds_up_exactly_and_never_goes_below_salvage():
    a = asset(cost_paise=100_001, salvage_paise=1_001, life_months=7)
    done = []
    while True:
        m = fa.next_month(a, done)
        amt = fa.depreciation_for(a, done, m)
        if not amt:
            break
        done.append(NS(year_month=m.strftime('%Y-%m'), amount_paise=amt))
    assert sum(r.amount_paise for r in done) == 99_000 and fa.book_value(a, done) == 1_001 and len(done) <= 8


def test_first_month_is_pro_rata_and_wdv_declines():
    a = asset(purchase_date='2026-01-16', cost_paise=310_000)
    assert fa.depreciation_for(a, [], date(2026, 1, 1)) == 310_000 * 16 // (12 * 31)
    w = asset(method='wdv', life_months=None, rate_bps=1200, cost_paise=1_200_000)
    first = fa.depreciation_for(w, [], date(2026, 1, 1))
    assert first == 12_000
    second = fa.depreciation_for(w, [NS(year_month='2026-01', amount_paise=first)], date(2026, 2, 1))
    assert second < first


def test_register_and_depreciate_through_tickets(admin, tmp_path, monkeypatch):
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)
    ent = next(e['id'] for e in admin.get('/api/finance-ledger/entities').json()
               if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))
    with SessionLocal() as db:
        exp = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == ent, GLAccount.kind == 'expense'))
        accs = [GLAccount(entity_id=ent, code=c, name=n, kind=k, active=True, posting_allowed=True)
                for c, n, k in (('1700', 'Fictional Equipment', 'asset'), ('1790', 'Fictional Accumulated Depreciation', 'asset'))]
        db.add_all(accs); db.commit()
        eq, ac = accs[0].id, accs[1].id
    body = {'entity_id': ent, 'name': 'Fictional Laptop', 'purchase_date': '2026-01-01', 'cost_paise': 120_000, 'method': 'slm', 'life_months': 12,
            'asset_account_id': eq, 'expense_account_id': exp, 'accum_account_id': ac}
    assert write(admin, 'post', '/api/books/fixed-assets', {**body, 'accum_account_id': eq}).status_code == 422
    r = write(admin, 'post', '/api/books/fixed-assets', body)
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    assert write(admin, 'post', '/api/books/fixed-assets/depreciate', {'entity_id': ent, 'year_month': '2026-03'}).status_code == 422  # January first
    for ym in ('2026-01', '2026-02'):
        d = write(admin, 'post', '/api/books/fixed-assets/depreciate', {'entity_id': ent, 'year_month': ym})
        assert d.status_code == 200, d.text
        assert write(admin, 'post', f"/api/tickets/{d.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    assert write(admin, 'post', '/api/books/fixed-assets/depreciate', {'entity_id': ent, 'year_month': '2026-02'}).status_code == 422  # already done
    reg = admin.get(f'/api/books/fixed-assets?entity_id={ent}').json()
    assert reg['assets'][0]['depreciation_paise'] == 20_000 and reg['total_book_value_paise'] == 100_000
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceAssetDepreciation)) == 2


def test_an_asset_can_be_sold_and_leaves_the_register(admin, tmp_path, monkeypatch):
    test_register_and_depreciate_through_tickets(admin, tmp_path, monkeypatch)      # a ₹1,200 laptop with ₹200 depreciated by February
    with SessionLocal() as db:
        ent, eq = db.execute(select(GLAccount.entity_id, GLAccount.id).where(GLAccount.code == '1700')).one()
        bank = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == ent, GLAccount.kind == 'bank'))
        spent = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == ent, GLAccount.kind == 'expense'))
    asset_id = admin.get(f'/api/books/fixed-assets?entity_id={ent}').json()['assets'][0]['asset_id']
    body = {'entity_id': ent, 'asset_id': asset_id, 'how': 'sold', 'date': '2026-03-10', 'amount_paise': 90_000,
            'received_account_id': bank, 'result_account_id': spent}
    dispose = '/api/books/fixed-assets/dispose'
    for wrong, why in (({'amount_paise': 0}, 'sold for'), ({'received_account_id': None}, 'bank or cash'), ({'result_account_id': None}, 'loss'),
                       ({'date': '2025-12-31'}, 'between'), ({'date': '2026-09-01'}, 'earlier months'), ({'how': 'mistake'}, 'why')):
        r = write(admin, 'post', dispose, {**body, **wrong})
        assert r.status_code == 422 and why in r.text, (wrong, r.text)
    r = write(admin, 'post', dispose, body)
    assert r.status_code == 200, r.text
    assert len(admin.get(f'/api/books/fixed-assets?entity_id={ent}').json()['assets']) == 1      # nothing changes before the approval
    done = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    assert done.status_code == 200, done.text
    reg = admin.get(f'/api/books/fixed-assets?entity_id={ent}').json()
    assert reg['assets'] == [] and reg['gone'][0]['amount_paise'] == 90_000 and reg['total_book_value_paise'] == 0
    with SessionLocal() as db:
        journal = db.scalar(select(GLJournal.id).where(GLJournal.source_event == 'ASSET_DISPOSAL'))
        lines = {(x.account_id, x.side): x.amount_paise for x in db.scalars(select(GLLine).where(GLLine.journal_id == journal))}
    assert lines[bank, 'debit'] == 90_000 and lines[spent, 'debit'] == 10_000 and lines[eq, 'credit'] == 120_000
    assert sum(n for (_, side), n in lines.items() if side == 'debit') == sum(n for (_, side), n in lines.items() if side == 'credit')
    assert write(admin, 'post', dispose, body).status_code == 422                                # it can leave only once
    assert write(admin, 'post', '/api/books/fixed-assets/depreciate', {'entity_id': ent, 'year_month': '2026-03'}).status_code == 422
