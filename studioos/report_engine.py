"""One report runner (plan 15.1). Every statement report goes through run_report: the same date presets, the same project
rule, compare columns and a drill-down filter on each result. The figures come from financial_statements, unchanged."""
from __future__ import annotations

import re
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
    from .chart_of_accounts import local_today
    t = today or local_today()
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
MORE_KINDS = {'day_book': 'Day book', 'journal_report': 'Journal report', 'general_ledger': 'Detailed general ledger',
              'account_type_summary': 'Account type summary', 'business_ratios': 'Business performance ratios',
              'expenses_by_category': 'Expenses by category', 'expenses_by_employee': 'Expenses by employee',
              'expenses_by_project': 'Expenses by project', 'expenses_by_client': 'Expenses by client',
              'billable_expenses': 'Billable expenses', 'expense_details': 'Expense details',
              'bank_status': 'Bank reconciliation status', 'pnl_by_tag': 'Profit and loss by tag', 'unmatched_by_age': 'Unmatched bank lines by age',
              'ap_ageing': 'Payables ageing',
              'ar_ageing': 'Receivables ageing', 'gstr1': 'GSTR-1 summary', 'gstr3b': 'GSTR-3B summary', 'tds_register': 'TDS register'}
ALL_KINDS = {**KINDS, **MORE_KINDS}
PROJECT_KINDS = {'pnl', 'cash_flow'}
PROJECT_FILTER_KINDS = set(PROJECT_KINDS)   # kinds that accept a single project; a registered kind joins with projects=True
REGISTERED: dict = {}


def register_kind(kind: str, title: str, builder, *, projects: bool = False) -> None:
    """Add a report for a new data source without touching the runner's chain of cases.

    ``builder(db, entity_id, date_from, date_to, params, kw)`` returns a dict of plain rows and totals, with money as integer
    paise (``_paise`` in the name) so the screen, PDF and column chooser treat it like any other report. ``kw`` holds the
    person's visible projects and any account or contact filter. Presets, saving, scheduling, PDF and column choice come free."""
    if kind in ALL_KINDS or not re.fullmatch(r'[a-z][a-z0-9_]{2,40}', kind):
        raise ValueError(f'The report name {kind!r} is taken or not valid.')
    MORE_KINDS[kind] = title
    ALL_KINDS[kind] = title
    REGISTERED[kind] = builder
    if projects:
        PROJECT_FILTER_KINDS.add(kind)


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


def _id_list(value, what):
    """A list of whole numbers, given as a list or as text like '3,5'."""
    if value in (None, '', []):
        return None
    if isinstance(value, str):
        try:
            return [int(x) for x in value.split(',') if x.strip()]
        except ValueError:
            raise ValueError(f'{what} must be numbers separated by commas.')
    return value


MAX_COLUMNS = 40


def _column_list(value):
    if value in (None, '', []):
        return None
    cols = [c.strip() for c in value.split(',')] if isinstance(value, str) else value
    if (not isinstance(cols, list) or not 1 <= len(cols) <= MAX_COLUMNS or len(set(cols)) != len(cols)
            or any(not isinstance(c, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,40}', c) for c in cols)):
        raise ValueError('Choose up to 40 different columns by name.')
    return cols


def apply_columns(data: dict, columns: list[str]) -> dict:
    """Show only the chosen columns of each table in the result, in the chosen order. Totals and other figures are untouched. A table
    that has none of the chosen columns is left as it is, so choosing columns for one table never blanks another."""
    def cut(rows):
        have = [c for c in columns if c in rows[0]]
        return [{c: r.get(c) for c in have} for r in rows] if have else rows
    out = {}
    for name, value in data.items():
        if name in ('report', 'drill', 'compare', 'compare_projects'):
            out[name] = value
        elif isinstance(value, list) and value and all(isinstance(r, dict) for r in value):
            out[name] = cut(value)
        elif isinstance(value, dict) and value and all(isinstance(v, list) for v in value.values()):
            out[name] = {k: (cut(v) if v and all(isinstance(r, dict) for r in v) else v) for k, v in value.items()}
        else:
            out[name] = value
    return out


def run_report(db: Session, kind: str, params: dict, user=None) -> dict:
    """One dict for the screen, CSV, PDF and chat. Raises ValueError with plain wording on a bad request."""
    params = {**params, 'compare_projects': _id_list(params.get('compare_projects'), 'Projects to compare')}
    columns = _column_list(params.get('columns'))
    result = _run_report(db, kind, params, user)
    if columns:
        result = apply_columns(result, columns)
    return result


def _run_report(db: Session, kind: str, params: dict, user=None) -> dict:
    if kind not in ALL_KINDS:
        raise ValueError('Unknown report. Choose one of: ' + ', '.join(ALL_KINDS))
    entity_id = params.get('entity_id')
    if type(entity_id) is not int:
        raise ValueError('Choose a company.')
    project_id = params.get('project_id')
    if project_id is not None:
        if kind not in PROJECT_FILTER_KINDS:
            raise ValueError('This report cannot be limited to one project.')
        if user is not None:
            from .access import require_project_access
            require_project_access(db, user, project_id)
    a, b = resolve_period(params)
    if kind not in MORE_KINDS and (params.get('account_id') is not None or params.get('party_id') is not None):
        raise ValueError('This report cannot be filtered by that account or contact. Day book, journal report, ledger and expense reports can.')
    if kind in MORE_KINDS:
        return _more(db, kind, entity_id, a, b, params, user)
    data = _one(db, kind, entity_id, a, b, project_id)
    result = dict(data)
    filters = {'entity_id': entity_id, 'project_id': project_id, 'date_from': a, 'date_to': b}
    result['report'] = {'kind': kind, 'title': ALL_KINDS[kind], 'filters': filters}
    result['drill'] = {'ledger_filters': filters}  # a click on an amount opens the account ledger with these same filters
    cmp_ = compare_periods(params, a, b) if kind != 'balance_sheet' else []
    pids = params.get('compare_projects')
    if pids:
        if kind not in PROJECT_KINDS or project_id is not None or params.get('compare'):
            raise ValueError('Comparing projects works on profit and loss and cash flow, for the whole company, without a period comparison.')
        if not isinstance(pids, list) or not 2 <= len(pids) <= MAX_COMPARE or any(type(x) is not int for x in pids) or len(set(pids)) != len(pids):
            raise ValueError(f'Pick between 2 and {MAX_COMPARE} different projects to compare.')
        from .db import Project
        out = []
        for pid in pids:
            if user is not None:
                from .access import require_project_access
                require_project_access(db, user, pid)
            proj = db.get(Project, pid)
            if proj is None:
                raise ValueError('A project to compare was not found.')
            out.append({'project_id': pid, 'name': proj.name, 'data': _one(db, kind, entity_id, a, b, pid)})
        result['compare_projects'] = out
    if kind == 'balance_sheet' and params.get('compare'):
        raise ValueError('Compare is for reports over a period, not the balance sheet.')
    if cmp_:
        result['compare'] = [{'date_from': s, 'date_to': e, 'data': _one(db, kind, entity_id, s, e, project_id)} for s, e in cmp_]
    return result


def _more(db, kind, entity_id, a, b, params, user):
    from . import report_more as rm
    from .access import visible_project_ids
    from .db import AccountingEntity
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    projects = visible_project_ids(db, user) if user is not None else None
    banks = None
    if user is not None:
        from .bank_periods import visible_bank_ids
        banks = visible_bank_ids(db, user)
    pid = params.get('project_id')
    if pid is not None:
        if projects is not None and pid not in projects:
            raise ValueError('You do not have access to that project.')
        projects = {pid}
    kw = {'date_from': a, 'date_to': b, 'project_ids': projects}
    acct, party = params.get('account_id'), params.get('party_id')
    if (acct is not None and type(acct) is not int) or (party is not None and type(party) is not int):
        raise ValueError('The account and the contact must be chosen from the lists.')
    can_account = kind in ('day_book', 'journal_report', 'general_ledger') or kind.startswith('expenses_by_') or kind in ('billable_expenses', 'expense_details')
    can_party = kind in ('day_book', 'journal_report', 'billable_expenses', 'expense_details') or kind.startswith('expenses_by_')
    if (acct is not None and not can_account) or (party is not None and not can_party):
        raise ValueError('This report cannot be filtered by that account or contact. Day book, journal report, ledger and expense reports can.')
    if acct is not None and kind != 'general_ledger':
        kw['account_id'] = acct
    if party is not None:
        kw['party_id'] = party
    if kind == 'day_book':
        data = rm.day_book(db, entity_id, **kw)
    elif kind == 'journal_report':
        data = rm.journal_report(db, entity_id, **kw)
    elif kind == 'general_ledger':
        data = rm.general_ledger(db, entity_id, account_id=acct, **{k: v for k, v in kw.items() if k != 'party_id'})
    elif kind == 'account_type_summary':
        data = rm.account_type_summary(db, entity_id, **kw)
    elif kind == 'business_ratios':
        data = rm.business_ratios(db, entity_id, **kw)
    elif kind.startswith('expenses_by_'):
        data = rm.expense_summary(db, entity_id, group_by=kind[len('expenses_by_'):], **kw)
    elif kind in REGISTERED:
        data = REGISTERED[kind](db, entity_id, a, b, params, kw)
    elif kind in ('ap_ageing', 'ar_ageing'):
        if kind == 'ap_ageing':
            from .books_routes import ap_ageing as _ap
            data = _ap(db, entity_id, as_of=b)
        else:
            from .sales_receipts import ar_ageing as _ar
            data = _ar(db, entity_id, as_of=b)
    elif kind in ('gstr1', 'gstr3b', 'tds_register'):
        from . import tax_engine as te
        fn = {'gstr1': te.gstr1_summary, 'gstr3b': te.gstr3b_summary, 'tds_register': te.tds_payable_register}[kind]
        data = fn(db, entity_id, date_from=a, date_to=b)
    elif kind == 'billable_expenses':
        data = rm.billable_expenses(db, entity_id, **kw)
    elif kind == 'expense_details':
        data = rm.expense_details(db, entity_id, **kw)
    elif kind == 'pnl_by_tag':
        data = rm_tags(db, entity_id, params.get('tag'), **kw)
    elif kind == 'bank_status':
        data = rm.bank_status(db, entity_id, visible_banks=banks)
    else:
        from .chart_of_accounts import local_today
        data = rm.unmatched_by_age(db, entity_id, as_of=b or local_today().isoformat(), visible_banks=banks)
    filters = {'entity_id': entity_id, 'project_id': pid, 'date_from': a, 'date_to': b}
    return {**data, 'report': {'kind': kind, 'title': ALL_KINDS[kind], 'filters': filters}, 'drill': {'ledger_filters': filters}}


def rm_tags(db, entity_id, tag, **kw):
    from .report_tags import pnl_by_tag
    return pnl_by_tag(db, entity_id, tag_name=tag, **kw)


def _year_end_builder(db, entity_id, a, b, params, kw):
    from .journal_tools import year_end_adjustments
    return year_end_adjustments(db, entity_id)


def _budget_builder(db, entity_id, a, b, params, kw):
    from .budget_tools import budget_report
    return budget_report(db, entity_id, a, b, project_id=params.get('project_id'))


register_kind('year_end_adjustments', 'Year-end adjustments', _year_end_builder)
register_kind('budget_vs_actual', 'Budget vs actual', _budget_builder, projects=True)
