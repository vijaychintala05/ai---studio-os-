"""Plan 17.2: fixed assets and monthly depreciation. An asset is registered by an approved ticket. Each month's depreciation is
another approved ticket item that posts one journal (debit depreciation expense, credit accumulated depreciation). Straight line
(SLM) or written-down value (WDV); the first month is pro rata by days; the value never falls below the salvage value."""
from __future__ import annotations

from calendar import monthrange
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .chart_rules import account_is_postable
from .db import AccountingEntity, FinanceAssetDepreciation, FinanceFixedAsset, GLAccount
from .money_format import inr
from .validators import day_or_none

ASSET_TYPES = frozenset({'finance_asset_register', 'finance_asset_depreciate'})
ASSET_FIELDS = {
    'finance_asset_register': {'entity_id', 'name', 'purchase_date', 'cost_paise', 'salvage_paise', 'method', 'life_months', 'rate_bps',
                               'asset_account_id', 'expense_account_id', 'accum_account_id'},
    'finance_asset_depreciate': {'entity_id', 'year_month'},
}
METHODS = ('slm', 'wdv')


def _day(v, label):
    d = day_or_none(v)
    if d is None:
        raise ValueError(f'{label} must be a real day written as YYYY-MM-DD.')
    return d


def _ym(v):
    try:
        y, m = str(v).split('-')
        d = date(int(y), int(m), 1)
        if f'{d.year:04d}-{d.month:02d}' != str(v):
            raise ValueError
        return d
    except ValueError:
        raise ValueError('Month must be written as YYYY-MM.')


def account_doubts(db: Session, d: dict) -> list[str]:
    """Accounts that could work and are probably a slip: the person is asked, never stopped."""
    from .chart_of_accounts import _infer_account_type, chart_rows
    asset, expense, accum = (db.get(GLAccount, d.get(k)) if type(d.get(k)) is int else None
                             for k in ('asset_account_id', 'expense_account_id', 'accum_account_id'))
    if not (asset and expense and accum):
        return []
    rows, out = chart_rows(db, asset.entity_id), []
    if asset.id in rows and _infer_account_type(rows[asset.id], rows) != 'fixed_asset':
        out.append(f'{asset.name} is not under Fixed Assets. Check the asset account.')
    if 'deprec' not in expense.name.casefold():
        out.append(f'Depreciation will be added to {expense.name}. It usually has an expense account of its own, named Depreciation.')
    if 'deprec' not in accum.name.casefold():
        out.append(f'The value lost so far will be kept in {accum.name}. It usually has an account of its own, named Accumulated Depreciation.')
    return out


def posted(db: Session, asset_id: int) -> list[FinanceAssetDepreciation]:
    return list(db.scalars(select(FinanceAssetDepreciation).where(FinanceAssetDepreciation.asset_id == asset_id).order_by(FinanceAssetDepreciation.year_month)))


def book_value(a: FinanceFixedAsset, done: list) -> int:
    return a.cost_paise - sum(r.amount_paise for r in done)


def next_month(a: FinanceFixedAsset, done: list) -> date:
    if done:
        y, m = map(int, done[-1].year_month.split('-'))
        return date(y + (m == 12), m % 12 + 1, 1)
    p = date.fromisoformat(a.purchase_date)
    return date(p.year, p.month, 1)


def depreciation_for(a: FinanceFixedAsset, done: list, month: date) -> int:
    """This month's charge in paise (integer maths), never taking the value below salvage."""
    room = book_value(a, done) - a.salvage_paise
    if room <= 0:
        return 0
    p = date.fromisoformat(a.purchase_date)
    dim = monthrange(month.year, month.month)[1]
    use = dim - p.day + 1 if (p.year, p.month) == (month.year, month.month) else dim
    if a.method == 'slm':
        amount = ((a.cost_paise - a.salvage_paise) * use) // (a.life_months * dim)
        left = a.life_months - len(done)
        if left <= 1:
            amount = room  # the last month takes whatever is left, so the total is exact
    else:
        amount = (book_value(a, done) * a.rate_bps * use) // (10_000 * 12 * dim)
    return max(0, min(amount, room))


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if not isinstance(d, dict) or set(d) - ASSET_FIELDS[typ]:
        raise ValueError('Unrecognised details for this asset change')
    ent = d.get('entity_id')
    if type(ent) is not int or db.get(AccountingEntity, ent) is None:
        raise ValueError('Choose a company.')
    if typ == 'finance_asset_depreciate':
        month = _ym(d.get('year_month'))
        from .chart_of_accounts import local_today
        if month > local_today().replace(day=1):
            raise ValueError('Depreciation cannot be posted for a future month.')
        due = []
        for a in db.scalars(select(FinanceFixedAsset).where(FinanceFixedAsset.entity_id == ent).order_by(FinanceFixedAsset.id)):
            done = posted(db, a.id)
            nxt = next_month(a, done)
            if month < nxt:
                continue
            if month > nxt:
                raise ValueError(f'"{a.name}" is not depreciated up to {nxt.strftime("%Y-%m")} yet. Post the earlier months first.')
            amt = depreciation_for(a, done, month)
            if amt > 0:
                due.append({'asset_id': a.id, 'amount_paise': amt})
        if not due:
            raise ValueError('No asset has depreciation due for that month.')
        return {'entity_id': ent, 'year_month': d['year_month'], 'due': due}
    name = str(d.get('name') or '').strip()
    if not 2 <= len(name) <= 150:
        raise ValueError('Name the asset (2 to 150 characters).')
    pdate = _day(d.get('purchase_date'), 'Purchase date')
    cost, salvage = d.get('cost_paise'), d.get('salvage_paise', 0)
    if type(cost) is not int or cost <= 0 or type(salvage) is not int or not 0 <= salvage < cost:
        raise ValueError('Give a cost above zero. What it is worth at the end of its life must be less than the cost.')
    method = d.get('method')
    if method not in METHODS:
        raise ValueError('Choose how it loses value: the same amount every month, or a share of what is left.')
    life, rate = d.get('life_months'), d.get('rate_bps')
    if method == 'slm' and (type(life) is not int or not 1 <= life <= 600):
        raise ValueError('Give its life in months, from 1 to 600.')
    if method == 'wdv' and (type(rate) is not int or not 1 <= rate <= 10_000):
        raise ValueError('Give the yearly rate, from 0.01% to 100%.')
    accts = []
    for key in ('asset_account_id', 'expense_account_id', 'accum_account_id'):
        a = db.get(GLAccount, d.get(key)) if type(d.get(key)) is int else None
        if a is None or a.entity_id != ent or not account_is_postable(db, a):
            raise ValueError('Choose active accounts of this company for the asset, depreciation expense and accumulated depreciation.')
        accts.append(a)
    if len({a.id for a in accts}) != 3:
        raise ValueError('The asset, expense and accumulated depreciation accounts must be three different accounts.')
    if accts[0].kind != 'asset':
        raise ValueError(f'{accts[0].name} cannot hold a fixed asset. Choose the asset account it was bought into, such as Office Equipment.')
    if accts[1].kind != 'expense':
        raise ValueError('The depreciation account must be an expense account.')
    if accts[2].kind not in ('asset', 'liability'):
        raise ValueError(f'{accts[2].name} cannot hold accumulated depreciation. Choose or add an account named Accumulated Depreciation, under Fixed Assets.')
    if db.scalar(select(func.count()).select_from(FinanceFixedAsset).where(FinanceFixedAsset.entity_id == ent, func.lower(FinanceFixedAsset.name) == name.casefold())):
        raise ValueError('An asset with this name already exists.')
    return {'entity_id': ent, 'name': name, 'purchase_date': pdate.isoformat(), 'cost_paise': cost, 'salvage_paise': salvage, 'method': method,
            'life_months': life if method == 'slm' else None, 'rate_bps': rate if method == 'wdv' else None,
            'asset_account_id': accts[0].id, 'expense_account_id': accts[1].id, 'accum_account_id': accts[2].id}


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    c = validate(db, typ, d, actor)
    if typ == 'finance_asset_register':
        return {'summary': f"Register asset \"{c['name']}\", cost {inr(c['cost_paise'])}", 'lines': []}
    return {'summary': f"Depreciation for {c['year_month']}: {len(c['due'])} assets, {inr(sum(x['amount_paise'] for x in c['due']))}", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    from .accounting_kernel import _post_lines
    c = validate(db, item.item_type, item.after_data, actor)
    if item.item_type == 'finance_asset_register':
        row = FinanceFixedAsset(**{k: v for k, v in c.items()}, ticket_id=item.ticket_id)
        db.add(row); db.flush()
        return {'record_type': item.item_type, 'id': row.id}
    month = _ym(c['year_month'])
    end = month.replace(day=monthrange(month.year, month.month)[1]).isoformat()
    ids = []
    for x in c['due']:
        a = db.get(FinanceFixedAsset, x['asset_id'])
        j = _post_lines(db, entity_id=a.entity_id, event_kind='ASSET_DEPRECIATION', event_key=f'asset-dep:{a.id}:{c["year_month"]}', source_id=a.id,
                        lines=[(a.expense_account_id, 'debit', x['amount_paise'], None), (a.accum_account_id, 'credit', x['amount_paise'], None)],
                        ticket_id=item.ticket_id, policy_version=1, entry_date=end)
        db.add(FinanceAssetDepreciation(asset_id=a.id, year_month=c['year_month'], amount_paise=x['amount_paise'], journal_id=j.id, ticket_id=item.ticket_id))
        ids.append(j.id)
    db.flush()
    return {'record_type': item.item_type, 'journal_ids': ids}


def register(db: Session, entity_id: int) -> dict:
    """Each asset with its cost, depreciation so far and book value; the next month due and its charge."""
    rows = []
    for a in db.scalars(select(FinanceFixedAsset).where(FinanceFixedAsset.entity_id == entity_id).order_by(FinanceFixedAsset.id)):
        done = posted(db, a.id)
        nxt = next_month(a, done)
        rows.append({'asset_id': a.id, 'name': a.name, 'purchase_date': a.purchase_date, 'method': a.method, 'cost_paise': a.cost_paise,
                     'salvage_paise': a.salvage_paise, 'depreciation_paise': sum(r.amount_paise for r in done),
                     'book_value_paise': book_value(a, done), 'next_month': nxt.strftime('%Y-%m'), 'next_charge_paise': depreciation_for(a, done, nxt)})
    return {'assets': rows, 'total_cost_paise': sum(r['cost_paise'] for r in rows), 'total_book_value_paise': sum(r['book_value_paise'] for r in rows)}
