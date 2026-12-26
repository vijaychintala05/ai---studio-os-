"""Plan 17.4: budgets for a whole financial year at once, copied from last year with a rise, and a Budget vs actual report
over several months. Every budget is still a `finance_account_budget` ticket item; nothing here changes the books."""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import FinanceAccountBudget

MAX_REPORT_MONTHS = 24


def fy_label(start_year: int) -> str:
    return f'{start_year}-{str(start_year + 1)[2:]}'


def fy_months(start_year: int) -> list[str]:
    """April to March, the Indian financial year that starts in ``start_year``."""
    return [f'{start_year}-{m:02d}' for m in range(4, 13)] + [f'{start_year + 1}-{m:02d}' for m in (1, 2, 3)]


def _year(start_year) -> int:
    if type(start_year) is not int or not 2000 <= start_year <= 2100:
        raise ValueError('Give the year the financial year starts in, like 2026 for 2026-27.')
    return start_year


def year_payloads(entity_id: int, account_id: int, start_year: int, *, annual_paise: int | None = None, monthly_paise: list | None = None, note: str = '',
                  project_id: int | None = None) -> list[dict]:
    """Twelve monthly budget items. From one yearly amount (split evenly, the leftover paise in March) or twelve amounts (0 skips a month)."""
    start_year = _year(start_year)
    if (annual_paise is None) == (monthly_paise is None):
        raise ValueError('Give either a yearly amount or twelve monthly amounts.')
    if annual_paise is not None:
        if type(annual_paise) is not int or annual_paise < 12:
            raise ValueError('The yearly budget must be at least 12 paise.')
        base, extra = divmod(annual_paise, 12)
        amounts = [base] * 11 + [base + extra]
    else:
        if not isinstance(monthly_paise, list) or len(monthly_paise) != 12 or any(type(x) is not int or x < 0 for x in monthly_paise):
            raise ValueError('Give twelve monthly amounts (April to March), each zero or more, in paise.')
        amounts = monthly_paise
    out = [{'entity_id': entity_id, 'account_id': account_id, 'fiscal_year': fy_label(start_year), 'year_month': ym, 'budget_paise': amt, 'note': (note or '')[:250],
            **({'project_id': project_id} if project_id is not None else {})}
           for ym, amt in zip(fy_months(start_year), amounts) if amt > 0]
    if not out:
        raise ValueError('Every month is zero. Give at least one amount above zero.')
    return out


def _live(db: Session, entity_id: int, months: list[str], project_id: int | None = None) -> dict[tuple[int, str], FinanceAccountBudget]:
    from .books_extras import budget_cleared
    latest: dict[tuple[int, str], FinanceAccountBudget] = {}
    for b in db.scalars(select(FinanceAccountBudget).where(FinanceAccountBudget.entity_id == entity_id, FinanceAccountBudget.year_month.in_(months),
                                                                   FinanceAccountBudget.project_id.is_(None) if project_id is None else FinanceAccountBudget.project_id == project_id)
                        .order_by(FinanceAccountBudget.id)):
        latest[(b.account_id, b.year_month)] = b
    if project_id is not None:
        return latest
    return {k: b for k, b in latest.items() if not budget_cleared(db, entity_id, k[0], k[1])}


def year_budgets(db: Session, entity_id: int, start_year: int, project_id: int | None = None) -> dict:
    """The budgets already set for one financial year: a row for each account with its twelve months and the year's total."""
    from .db import GLAccount
    months = fy_months(_year(start_year))
    rows: dict[int, dict] = {}
    for (aid, ym), b in _live(db, entity_id, months, project_id).items():
        account = db.get(GLAccount, aid)
        row = rows.setdefault(aid, {'account_id': aid, 'name': account.name if account else '', 'months': dict.fromkeys(months, 0), 'total_paise': 0})
        row['months'][ym] = b.budget_paise
        row['total_paise'] += b.budget_paise
    out = sorted(rows.values(), key=lambda r: r['name'].casefold())
    return {'fiscal_year': fy_label(start_year), 'months': months, 'budgets': out, 'total_paise': sum(r['total_paise'] for r in out)}


def copy_payloads(db: Session, entity_id: int, from_year: int, to_year: int, *, rise_bps: int = 0, project_id: int | None = None) -> list[dict]:
    """The live budgets of one financial year copied to the next, each raised by ``rise_bps`` basis points (100 = 1%), rounded half up."""
    from_year, to_year = _year(from_year), _year(to_year)
    if to_year <= from_year:
        raise ValueError('Copy to a later financial year.')
    if type(rise_bps) is not int or not -5000 <= rise_bps <= 50000:
        raise ValueError('The rise must be between -50% and 500%.')
    src, dst = fy_months(from_year), fy_months(to_year)
    out = []
    for (aid, ym), b in sorted(_live(db, entity_id, src, project_id).items()):
        amt = (b.budget_paise * (10000 + rise_bps) * 2 + 10000) // 20000
        if amt > 0:
            out.append({'entity_id': entity_id, 'account_id': aid, 'fiscal_year': fy_label(to_year), 'year_month': dst[src.index(ym)],
                        'budget_paise': amt, 'note': f'Copied from {fy_label(from_year)}',
                        **({'project_id': project_id} if project_id is not None else {})})
    if not out:
        raise ValueError(f'There are no budgets in {fy_label(from_year)} to copy.')
    return out


def months_between(a: str, b: str) -> list[str]:
    s, e = date.fromisoformat(a), date.fromisoformat(b)
    out, y, m = [], s.year, s.month
    while (y, m) <= (e.year, e.month):
        out.append(f'{y}-{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if len(out) > MAX_REPORT_MONTHS:
            raise ValueError(f'Pick a period of at most {MAX_REPORT_MONTHS} months.')
    return out


def budget_report(db: Session, entity_id: int, date_from: str | None, date_to: str | None, project_id: int | None = None) -> dict:
    """Budget vs actual for each account over the months of the period, with a row for each month and a total for each account."""
    from .recurring_budgets import budget_vs_actual
    if not (date_from and date_to):
        raise ValueError('Budget vs actual needs a start and an end date (a preset like This financial year works).')
    months = months_between(date_from, date_to)
    by_account: dict[int, dict] = {}
    monthly = []
    for ym in months:
        one = budget_vs_actual(db, entity_id, ym, project_id)
        for r in one['rows']:
            t = by_account.setdefault(r['account_id'], {'account_id': r['account_id'], 'code': r['code'], 'name': r['name'], 'kind': r['kind'],
                                                        'budget_paise': 0, 'actual_paise': 0})
            t['budget_paise'] += r['budget_paise']; t['actual_paise'] += r['actual_paise']
            monthly.append({'year_month': ym, 'code': r['code'], 'name': r['name'], 'budget_paise': r['budget_paise'], 'actual_paise': r['actual_paise'],
                            'variance_paise': r['variance_paise'], 'status': r['status']})
    rows = []
    for t in sorted(by_account.values(), key=lambda x: x['code']):
        income = (t['kind'] or '').lower() in ('income', 'revenue')
        var = t['budget_paise'] - t['actual_paise']
        rows.append({**t, 'variance_paise': var, 'status': ('Above target' if t['actual_paise'] >= t['budget_paise'] else 'Below target') if income
                     else ('Over budget' if t['actual_paise'] > t['budget_paise'] else 'On track')})
    return {'entity_id': entity_id, 'project_id': project_id, 'months': months, 'rows': rows, 'by_month': monthly,
            'total_budget_paise': sum(r['budget_paise'] for r in rows), 'total_actual_paise': sum(r['actual_paise'] for r in rows)}
