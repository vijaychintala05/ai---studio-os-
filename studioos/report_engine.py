"""One report runner (plan 15.1). Every statement report goes through run_report: the same date presets, the same project
rule, compare columns and a drill-down filter on each result. The figures come from financial_statements, unchanged."""
from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta

from sqlalchemy.orm import Session

from . import financial_statements as fs

PRESETS = ('this_month', 'last_month', 'this_quarter', 'last_quarter', 'this_year', 'last_year',
           'month_to_date', 'quarter_to_date', 'year_to_date', 'custom')
MAX_COMPARE = 6
FY_START_MONTH = 4  # financial year runs April to March


def _fy_start(day: date) -> date:
    return date(day.year if day.month >= FY_START_MONTH else day.year - 1, FY_START_MONTH, 1)


def _quarter_start(day: date) -> date:
    m = FY_START_MONTH
    months_in = (day.month - m) % 12
    q0 = (months_in // 3) * 3
    total = day.year * 12 + day.month - 1 - (months_in - q0)
    return date(total // 12, total % 12 + 1, 1)


def _add_months(day: date, n: int) -> date:
    total = day.year * 12 + day.month - 1 + n
    return date(total // 12, total % 12 + 1, 1)


def _month_end(day: date) -> date:
    return date(day.year, day.month, monthrange(day.year, day.month)[1])


def preset_range(preset: str, today: date | None = None) -> tuple[str, str]:
    """The (from, to) days for a named period. Raises ValueError for an unknown name."""
    t = today or date.today()
    if preset == 'this_month':
        a, b = t.replace(day=1), _month_end(t)
    elif preset == 'last_month':
        a = _add_months(t.replace(day=1), -1); b = _month_end(a)
    elif preset == 'this_quarter':
        a = _quarter_start(t); b = _month_end(_add_months(a, 2))
    elif preset == 'last_quarter':
        a = _add_months(_quarter_start(t), -3); b = _month_end(_add_months(a, 2))
    elif preset == 'this_year':
        a = _fy_start(t); b = _month_end(_add_months(a, 11))
    elif preset == 'last_year':
        a = _add_months(_fy_start(t), -12); b = _month_end(_add_months(a, 11))
    elif preset == 'month_to_date':
        a, b = t.replace(day=1), t
    elif preset == 'quarter_to_date':
        a, b = _quarter_start(t), t
    elif preset == 'year_to_date':
        a, b = _fy_start(t), t
    else:
        raise ValueError('Unknown period. Choose one of: ' + ', '.join(PRESETS[:-1]) + ', or custom dates.')
    return a.isoformat(), b.isoformat()


def _day(value, label):
    try:
        d = date.fromisoformat(str(value))
        if d.isoformat() != str(value):
            raise ValueError
        return d
    except ValueError:
        raise ValueError(f'{label} must be a real day written as YYYY-MM-DD.')


def resolve_period(params: dict) -> tuple[str | None, str | None]:
    if params.get('preset') and params['preset'] != 'custom':
        return preset_range(params['preset'])
    a, b = params.get('date_from'), params.get('date_to')
    da = _day(a, 'From date') if a else None
    db_ = _day(b, 'To date') if b else None
    if da and db_ and da > db_:
        raise ValueError('The From date is after the To date. Pick a From date on or before the To date.')
    return (da.isoformat() if da else None), (db_.isoformat() if db_ else None)


def _one(db, kind, entity_id, a, b, project_id):
    if kind == 'pnl':
        return fs.profit_and_loss(db, entity_id, project_id=project_id, date_from=a, date_to=b)
    if kind == 'balance_sheet':
        return fs.balance_sheet(db, entity_id, as_of=b)
    if kind == 'cash_flow':
        return fs.cash_flow_statement(db, entity_id, project_id=project_id, date_from=a, date_to=b)
    if kind == 'trial_balance':
        return fs.trial_balance_report(db, entity_id, date_from=a, date_to=b)
    return fs.moved_entries_report(db, entity_id, date_from=a, date_to=b)


KINDS = {'pnl': 'Profit and loss', 'balance_sheet': 'Balance sheet', 'cash_flow': 'Cash flow',
         'trial_balance': 'Trial balance', 'moved_entries': 'Moved entries'}
PROJECT_KINDS = {'pnl', 'cash_flow'}


def compare_periods(params: dict, a: str | None, b: str | None) -> list[tuple[str, str]]:
    """The earlier same-length periods to put beside the main one. ``compare`` is a count (0 to 6) of earlier periods."""
    n = params.get('compare') or 0
    if type(n) is not int or not 0 <= n <= MAX_COMPARE - 1:
        raise ValueError(f'Compare up to {MAX_COMPARE - 1} earlier periods.')
    if not n:
        return []
    if not (a and b):
        raise ValueError('Comparing needs a start and an end date.')
    start, end = date.fromisoformat(a), date.fromisoformat(b)
    out = []
    for i in range(1, n + 1):
        if start.day == 1 and end == _month_end(end):  # whole months move by months
            months = (end.year - start.year) * 12 + end.month - start.month + 1
            s = _add_months(start, -months * i); e = _month_end(_add_months(s, months - 1))
        else:
            span = (end - start).days + 1
            s = start - timedelta(days=span * i); e = s + timedelta(days=span - 1)
        out.append((s.isoformat(), e.isoformat()))
    return out


def run_report(db: Session, kind: str, params: dict, user=None) -> dict:
    """One dict for the screen, CSV, PDF and chat. Raises ValueError with plain wording on a bad request."""
    if kind not in KINDS:
        raise ValueError('Unknown report. Choose one of: ' + ', '.join(KINDS))
    entity_id = params.get('entity_id')
    if type(entity_id) is not int:
        raise ValueError('Choose a company.')
    project_id = params.get('project_id')
    if project_id is not None:
        if kind not in PROJECT_KINDS:
            raise ValueError('This report cannot be limited to one project.')
        if user is not None:
            from .access import require_project_access
            require_project_access(db, user, project_id)
    a, b = resolve_period(params)
    data = _one(db, kind, entity_id, a, b, project_id)
    result = dict(data)
    filters = {'entity_id': entity_id, 'project_id': project_id, 'date_from': a, 'date_to': b}
    result['report'] = {'kind': kind, 'title': KINDS[kind], 'filters': filters}
    result['drill'] = {'ledger_filters': filters}  # a click on an amount opens the account ledger with these same filters
    cmp_ = compare_periods(params, a, b) if kind != 'balance_sheet' else []
    if kind == 'balance_sheet' and params.get('compare'):
        raise ValueError('Compare is for reports over a period, not the balance sheet.')
    if cmp_:
        result['compare'] = [{'date_from': s, 'date_to': e, 'data': _one(db, kind, entity_id, s, e, project_id)} for s, e in cmp_]
    return result
