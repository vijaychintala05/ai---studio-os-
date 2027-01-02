"""M3-5+: Read-only Profit & Loss (with COGS & Gross Profit), Balance Sheet (grouped by
Zoho account type), Cash Flow Statement, Trial Balance (Opening/Period/Closing),
Project Profitability, and CSV exports computed directly from posted GL lines in integer paise.
Guarantees Balance Sheet identity: Assets == Liabilities + Equity + Net Profit.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from datetime import date, datetime, timedelta
from io import StringIO
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from .chart_of_accounts import ZOHO_ACCOUNT_TYPES, chart_rows
from .db import AccountingEntity, GLAccount, GLJournal, GLLine, Project

ASSET_KINDS = frozenset({'asset', 'bank', 'cash', 'inventory', 'debtor', 'input_tax', 'advance'})
LIABILITY_KINDS = frozenset({'liability', 'payable', 'grni', 'creditor', 'output_tax', 'credit_card'})
EQUITY_KINDS = frozenset({'equity'})
INCOME_KINDS = frozenset({'income', 'revenue'})
EXPENSE_KINDS = frozenset({'expense'})


def _effective_date(entry_date: str | None, posted_at) -> str:
    if entry_date:
        return entry_date
    return posted_at.date().isoformat() if posted_at else ''


class PostedLine(NamedTuple):
    id: int                     # the account
    code: str
    name: str
    kind: str
    source_event: str
    entry_date: str | None
    posted_at: datetime
    side: str
    amount_paise: int
    project_id: int | None
    journal_id: int
    line_id: int


def _by_project(db, entity_id, rows, project_id):
    """Put each project's part of a shared supplier bill on that project (project_split). For one project, also its part
    of what was paid on its bills, since a bill payment is posted without a project."""
    from .project_split import payment_cash, split_costs

    def part(line, journal, account, project, paise):
        return PostedLine(account.id, account.code, account.name, account.kind, journal.source_event, journal.entry_date,
                          journal.posted_at, line.side, paise, project, journal.id, line.id)
    in_books = GLJournal.entity_id == entity_id
    shared = {c.line.id: [part(c.line, c.journal, c.account, pid, paise) for pid, paise in c.parts.items()
                          if paise and (project_id is None or pid == project_id)]
              for c in split_costs(db, in_books, project_id=project_id)}
    if project_id is None:
        return [x for r in rows for x in shared.get(r.line_id, (r,))]
    paid = [part(line, journal, account, project_id, paise)
            for line, journal, account, paise in payment_cash(db, project_id, in_books) if paise]
    return sorted([*rows, *(x for parts in shared.values() for x in parts), *paid], key=lambda r: r.line_id)


def _posted_lines(db: Session, entity_id: int, *, project_id: int | None = None,
                  date_from: str | None = None, date_to: str | None = None):
    stmt = (
        select(GLAccount.id, GLAccount.code, GLAccount.name, GLAccount.kind,
               GLJournal.source_event, GLJournal.entry_date, GLJournal.posted_at,
               GLLine.side, GLLine.amount_paise, GLLine.project_id, GLJournal.id.label('journal_id'),
               GLLine.id.label('line_id'))
        .join(GLLine, GLLine.account_id == GLAccount.id)
        .join(GLJournal, GLJournal.id == GLLine.journal_id)
        .where(GLJournal.entity_id == entity_id, GLJournal.status == 'posted')
    )
    if project_id is not None:
        stmt = stmt.where(GLLine.project_id == project_id)
    out = []
    for r in _by_project(db, entity_id, db.execute(stmt).all(), project_id):
        dstr = _effective_date(r.entry_date, r.posted_at)
        if date_from and dstr and dstr < date_from:
            continue
        if date_to and dstr and dstr > date_to:
            continue
        out.append(r)
    return out


def _group_by_type(items: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        at = item.get('account_type') or 'other'
        grouped[at].append(item)
    out = []
    for at, rows in grouped.items():
        label = ZOHO_ACCOUNT_TYPES[at][2] if at in ZOHO_ACCOUNT_TYPES else at.replace('_', ' ').title()
        out.append({
            'account_type': at,
            'label': label,
            'total_paise': sum(r['amount_paise'] for r in rows),
            'accounts': sorted(rows, key=lambda x: x['code']),
        })
    return out


STAFF_TIME_CODE = 'STAFF-TIME'
STAFF_TIME_NAME = 'Staff time (approved hours)'


def profit_and_loss(db: Session, entity_id: int, *, project_id: int | None = None,
                    date_from: str | None = None, date_to: str | None = None) -> dict:
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    meta = chart_rows(db, entity_id)
    rows = _posted_lines(db, entity_id, project_id=project_id, date_from=date_from, date_to=date_to)
    inc_map, exp_map, cogs_map, opex_map = {}, {}, {}, {}
    for r in rows:
        kind = (r.kind or '').lower()
        m = meta.get(r.id, {})
        at = m.get('account_type', '')
        parent_id = m.get('parent')
        if kind in INCOME_KINDS:
            rec = inc_map.setdefault(r.id, {'account_id': r.id, 'code': r.code, 'name': r.name,
                                            'account_type': at or 'income', 'parent_id': parent_id, 'amount_paise': 0})
            rec['amount_paise'] += r.amount_paise if r.side == 'credit' else -r.amount_paise
        elif kind in EXPENSE_KINDS:
            delta = r.amount_paise if r.side == 'debit' else -r.amount_paise
            rec = exp_map.setdefault(r.id, {'account_id': r.id, 'code': r.code, 'name': r.name,
                                            'account_type': at or 'expense', 'parent_id': parent_id, 'amount_paise': 0})
            rec['amount_paise'] += delta
            target = cogs_map if at == 'cost_of_goods_sold' else opex_map
            trec = target.setdefault(r.id, {'account_id': r.id, 'code': r.code, 'name': r.name,
                                            'account_type': at or 'expense', 'parent_id': parent_id, 'amount_paise': 0})
            trec['amount_paise'] += delta
    income = sorted(inc_map.values(), key=lambda x: x['code'])
    expenses = sorted(exp_map.values(), key=lambda x: x['code'])
    cogs = sorted(cogs_map.values(), key=lambda x: x['code'])
    opex = sorted(opex_map.values(), key=lambda x: x['code'])
    tot_inc = sum(x['amount_paise'] for x in income)
    tot_cogs = sum(x['amount_paise'] for x in cogs)
    tot_opex = sum(x['amount_paise'] for x in opex)
    tot_exp = sum(x['amount_paise'] for x in expenses)
    staff = 0
    if project_id is not None:
        # Owner decision (BOOKS_PROJECTS_GAPS E3): a project's P&L counts its approved staff time. The company P&L does
        # not, because salaries are already there when they are paid; adding them again would count them twice.
        from .operating_totals import staff_time_totals
        staff = staff_time_totals(db, project_id, company_id=entity_id, date_from=date_from, date_to=date_to).get(project_id, 0)
        if staff:
            line = {'account_id': None, 'code': STAFF_TIME_CODE, 'name': STAFF_TIME_NAME, 'account_type': 'staff_time',
                    'parent_id': None, 'amount_paise': staff}
            expenses.append(dict(line))
            opex.append(dict(line))
            tot_opex += staff
            tot_exp += staff
    gross_profit = tot_inc - tot_cogs
    return {
        'entity_id': entity_id, 'project_id': project_id,
        'date_from': date_from, 'date_to': date_to,
        'income': income, 'expenses': expenses,
        'cogs': cogs, 'operating_expenses': opex,
        'total_income_paise': tot_inc,
        'total_cogs_paise': tot_cogs,
        'gross_profit_paise': gross_profit,
        'total_operating_expense_paise': tot_opex,
        'total_expense_paise': tot_exp,
        'staff_time_paise': staff,
        'net_profit_paise': tot_inc - tot_exp,
    }


def balance_sheet(db: Session, entity_id: int, *, as_of: str | None = None) -> dict:
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    meta = chart_rows(db, entity_id)
    rows = _posted_lines(db, entity_id, date_to=as_of)
    assets_m, liab_m, eq_m = {}, {}, {}
    tot_inc = tot_exp = 0
    # Indian financial year (1 April to 31 March) that as_of falls in: profit before it is retained earnings.
    from .chart_of_accounts import local_today
    asof_day = as_of or local_today().isoformat()
    from datetime import date as _date
    from .chart_of_accounts import fy_start as _fy_start
    fy_start = _fy_start(_date.fromisoformat(asof_day[:10])).isoformat()
    prior_profit = 0
    for r in rows:
        day = _effective_date(r.entry_date, r.posted_at)
        before_fy = bool(day) and day < fy_start
        kind = (r.kind or '').lower()
        m = meta.get(r.id, {})
        at = m.get('account_type', '')
        parent_id = m.get('parent')
        if kind in ASSET_KINDS:
            rec = assets_m.setdefault(r.id, {'account_id': r.id, 'code': r.code, 'name': r.name, 'kind': kind,
                                             'account_type': at, 'parent_id': parent_id, 'amount_paise': 0})
            rec['amount_paise'] += r.amount_paise if r.side == 'debit' else -r.amount_paise
        elif kind in LIABILITY_KINDS:
            rec = liab_m.setdefault(r.id, {'account_id': r.id, 'code': r.code, 'name': r.name, 'kind': kind,
                                           'account_type': at, 'parent_id': parent_id, 'amount_paise': 0})
            rec['amount_paise'] += r.amount_paise if r.side == 'credit' else -r.amount_paise
        elif kind in EQUITY_KINDS:
            rec = eq_m.setdefault(r.id, {'account_id': r.id, 'code': r.code, 'name': r.name, 'kind': kind,
                                         'account_type': at or 'equity', 'parent_id': parent_id, 'amount_paise': 0})
            rec['amount_paise'] += r.amount_paise if r.side == 'credit' else -r.amount_paise
        elif kind in INCOME_KINDS:
            amt = r.amount_paise if r.side == 'credit' else -r.amount_paise
            tot_inc += amt
            prior_profit += amt if before_fy else 0
        elif kind in EXPENSE_KINDS:
            amt = r.amount_paise if r.side == 'debit' else -r.amount_paise
            tot_exp += amt
            prior_profit -= amt if before_fy else 0

    assets = sorted(assets_m.values(), key=lambda x: x['code'])
    liabilities = sorted(liab_m.values(), key=lambda x: x['code'])
    equity = sorted(eq_m.values(), key=lambda x: x['code'])
    tot_assets = sum(x['amount_paise'] for x in assets)
    tot_liab = sum(x['amount_paise'] for x in liabilities)
    tot_eq = sum(x['amount_paise'] for x in equity)
    net_profit = tot_inc - tot_exp
    rhs = tot_liab + tot_eq + net_profit
    return {
        'entity_id': entity_id, 'as_of': as_of,
        'assets': assets, 'liabilities': liabilities, 'equity': equity,
        'assets_grouped': _group_by_type(assets),
        'liabilities_grouped': _group_by_type(liabilities),
        'equity_grouped': _group_by_type(equity),
        'total_assets_paise': tot_assets,
        'total_liabilities_paise': tot_liab,
        'total_equity_paise': tot_eq,
        'retained_net_profit_paise': net_profit,
        # The same profit split as Zoho Books shows it: earned before this financial year, and in it so far.
        'financial_year_start': fy_start,
        'retained_earnings_paise': prior_profit,
        'current_year_earnings_paise': net_profit - prior_profit,
        'balanced': tot_assets == rhs,
        'difference_paise': tot_assets - rhs,
    }


def cash_flow_statement(db: Session, entity_id: int, *, project_id: int | None = None, date_from: str | None = None,
                        date_to: str | None = None) -> dict:
    """Money in and out of the bank and cash accounts (with a project, only the lines tagged to it). Each entry counts once, by its net effect on them, so
    money moved between the studio's own accounts is left out, as are an entry and its undo inside the period."""
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    from .bank_feed import entry_kind_label
    from .db import FinanceReversal
    cash_kinds = ('bank', 'cash')
    net_by_journal: dict[int, int] = defaultdict(int)
    event_of: dict[int, str] = {}
    for r in _posted_lines(db, entity_id, project_id=project_id, date_from=date_from, date_to=date_to):
        if (r.kind or '').lower() not in cash_kinds:
            continue
        net_by_journal[r.journal_id] += r.amount_paise if r.side == 'debit' else -r.amount_paise
        event_of[r.journal_id] = r.source_event
    for original, reversal in db.execute(select(FinanceReversal.original_journal_id, FinanceReversal.reversal_journal_id)):
        if original in net_by_journal and reversal in net_by_journal:
            net_by_journal.pop(original)
            net_by_journal.pop(reversal)
    by_event = defaultdict(int)
    inflow = outflow = 0
    for jid, net in net_by_journal.items():
        if not net:
            continue
        if net > 0:
            inflow += net
        else:
            outflow -= net
        by_event[event_of[jid]] += net
    opening = 0
    if date_from:
        before = (date.fromisoformat(date_from) - timedelta(days=1)).isoformat()
        opening = sum((r.amount_paise if r.side == 'debit' else -r.amount_paise)
                      for r in _posted_lines(db, entity_id, project_id=project_id, date_to=before) if (r.kind or '').lower() in cash_kinds)
    return {
        'entity_id': entity_id, 'project_id': project_id, 'date_from': date_from, 'date_to': date_to,
        'opening_cash_paise': opening,
        'inflow_paise': inflow, 'outflow_paise': outflow,
        'net_cash_change_paise': inflow - outflow,
        'closing_cash_paise': opening + inflow - outflow,
        'by_event': [{'event_type': k, 'label': entry_kind_label(k), 'net_paise': v} for k, v in sorted(by_event.items())],
    }


def trial_balance_report(db: Session, entity_id: int, *, date_from: str | None = None,
                         date_to: str | None = None, include_empty: bool = False) -> dict:
    """Trial Balance with Opening Dr/Cr, Period Dr/Cr, and Closing Dr/Cr."""
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    meta = chart_rows(db, entity_id)
    all_rows = _posted_lines(db, entity_id, date_to=date_to)
    acc_map: dict[int, dict] = {}
    for r in all_rows:
        dstr = _effective_date(r.entry_date, r.posted_at)
        m = meta.get(r.id, {})
        rec = acc_map.setdefault(r.id, {
            'account_id': r.id, 'code': r.code, 'name': r.name, 'kind': r.kind,
            'account_type': m.get('account_type', ''), 'display_code': m.get('display_code', ''),
            'parent_id': m.get('parent_id'), 'active': bool(m.get('active', True)), 'is_group': bool(m.get('is_group')),
            'opening_debit_paise': 0, 'opening_credit_paise': 0,
            'period_debit_paise': 0, 'period_credit_paise': 0,
        })
        is_opening = bool(date_from and dstr and dstr < date_from)
        if is_opening:
            if r.side == 'debit':
                rec['opening_debit_paise'] += r.amount_paise
            else:
                rec['opening_credit_paise'] += r.amount_paise
        else:
            if r.side == 'debit':
                rec['period_debit_paise'] += r.amount_paise
            else:
                rec['period_credit_paise'] += r.amount_paise

    if include_empty:
        for aid, m in meta.items():
            if aid not in acc_map and not m.get('is_group') and m.get('active', True):
                acc_map[aid] = {'account_id': aid, 'code': m['code'], 'name': m['name'], 'kind': m.get('kind', ''),
                                'account_type': m.get('account_type', ''), 'display_code': m.get('display_code', ''),
                                'parent_id': m.get('parent_id'), 'active': True, 'is_group': False,
                                'opening_debit_paise': 0, 'opening_credit_paise': 0,
                                'period_debit_paise': 0, 'period_credit_paise': 0}
    rows = []
    tot_open_dr = tot_open_cr = tot_per_dr = tot_per_cr = tot_close_dr = tot_close_cr = 0
    for rec in sorted(acc_map.values(), key=lambda x: x['code']):
        open_net = rec['opening_debit_paise'] - rec['opening_credit_paise']
        odr = open_net if open_net > 0 else 0
        ocr = -open_net if open_net < 0 else 0
        close_net = open_net + rec['period_debit_paise'] - rec['period_credit_paise']
        cdr = close_net if close_net > 0 else 0
        ccr = -close_net if close_net < 0 else 0
        tot_open_dr += odr
        tot_open_cr += ocr
        tot_per_dr += rec['period_debit_paise']
        tot_per_cr += rec['period_credit_paise']
        tot_close_dr += cdr
        tot_close_cr += ccr
        rows.append({
            'account_id': rec['account_id'], 'code': rec['code'], 'name': rec['name'],
            'account_type': rec['account_type'], 'display_code': rec['display_code'], 'parent_id': rec['parent_id'],
            'active': rec['active'], 'is_group': rec['is_group'],
            'opening_debit_paise': odr, 'opening_credit_paise': ocr,
            'period_debit_paise': rec['period_debit_paise'], 'period_credit_paise': rec['period_credit_paise'],
            'closing_debit_paise': cdr, 'closing_credit_paise': ccr,
        })
    by_id = {r['account_id']: r for r in rows}
    for r in rows:
        r['rolled_net_paise'] = r['closing_debit_paise'] - r['closing_credit_paise']
    # Parent accounts show the total of everything under them, so a report can fold a branch to one line.
    parents = {}
    for r in rows:
        seen, pid = set(), r['parent_id']
        while pid is not None and pid not in seen:
            seen.add(pid)
            p = parents.setdefault(pid, {'net': 0, 'meta': meta.get(pid) or {}})
            p['net'] += r['closing_debit_paise'] - r['closing_credit_paise']
            pid = (meta.get(pid) or {}).get('parent_id')
    groups = [{'account_id': pid, 'code': (v['meta'] or {}).get('code', ''), 'name': (v['meta'] or {}).get('name', ''),
               'parent_id': (v['meta'] or {}).get('parent_id'), 'rolled_net_paise': v['net']}
              for pid, v in sorted(parents.items(), key=lambda kv: (kv[1]['meta'] or {}).get('code', ''))]
    return {
        'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to,
        'rows': rows, 'groups': groups,
        'totals': {
            'opening_debit_paise': tot_open_dr, 'opening_credit_paise': tot_open_cr,
            'period_debit_paise': tot_per_dr, 'period_credit_paise': tot_per_cr,
            'closing_debit_paise': tot_close_dr, 'closing_credit_paise': tot_close_cr,
        },
        'balanced': tot_close_dr == tot_close_cr and tot_per_dr == tot_per_cr,
    }


def project_profitability(db: Session, entity_id: int, *, date_from: str | None = None,
                          date_to: str | None = None) -> dict:
    """Job-costing report: Revenue, COGS (Direct Costs), Operating Expenses, and Net Margin per project."""
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    meta = chart_rows(db, entity_id)
    projects = {p.id: p.name for p in db.scalars(select(Project)).all()}
    rows = _posted_lines(db, entity_id, date_from=date_from, date_to=date_to)
    by_proj: dict[int | None, dict] = {}
    for r in rows:
        kind = (r.kind or '').lower()
        if kind not in INCOME_KINDS and kind not in EXPENSE_KINDS:
            continue
        pid = r.project_id
        rec = by_proj.setdefault(pid, {
            'project_id': pid,
            'project_name': projects.get(pid, 'Office / Overhead') if pid is not None else 'Office / Overhead',
            'income_paise': 0, 'cogs_paise': 0, 'operating_expense_paise': 0,
        })
        if kind in INCOME_KINDS:
            rec['income_paise'] += r.amount_paise if r.side == 'credit' else -r.amount_paise
        else:
            delta = r.amount_paise if r.side == 'debit' else -r.amount_paise
            at = meta.get(r.id, {}).get('account_type', '')
            if at == 'cost_of_goods_sold':
                rec['cogs_paise'] += delta
            else:
                rec['operating_expense_paise'] += delta
    # Owner decision (BOOKS_PROJECTS_GAPS E3): each project carries its approved staff time. Office / Overhead gives the
    # same amount back (the salaries were booked there when paid), so the company total still equals the ledger.
    from .operating_totals import staff_time_totals
    staff = staff_time_totals(db, company_id=entity_id, date_from=date_from, date_to=date_to)

    def blank(pid):
        return {'project_id': pid,
                'project_name': projects.get(pid, 'Office / Overhead') if pid is not None else 'Office / Overhead',
                'income_paise': 0, 'cogs_paise': 0, 'operating_expense_paise': 0}
    for pid, paise in staff.items():
        if paise:
            by_proj.setdefault(pid, blank(pid))
            by_proj.setdefault(None, blank(None))
    charged = sum(staff.values())
    out = []
    for rec in sorted(by_proj.values(), key=lambda x: (x['project_id'] is None, x['project_name'])):
        time_cost = -charged if rec['project_id'] is None else staff.get(rec['project_id'], 0)
        gross = rec['income_paise'] - rec['cogs_paise']
        net = gross - rec['operating_expense_paise'] - time_cost
        out.append({**rec, 'staff_time_paise': time_cost, 'gross_profit_paise': gross, 'net_profit_paise': net})
    return {
        'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to,
        'rows': out,
        'total_income_paise': sum(x['income_paise'] for x in out),
        'total_cogs_paise': sum(x['cogs_paise'] for x in out),
        'total_operating_expense_paise': sum(x['operating_expense_paise'] for x in out),
        'total_staff_time_paise': sum(x['staff_time_paise'] for x in out),
        'total_net_profit_paise': sum(x['net_profit_paise'] for x in out),
    }


def project_accounting_summary(db: Session, project_id: int) -> dict:
    """Complete relational project accounting view: linked company/client, budget vs actuals,
    revenue/invoiced/collected, COGS & OpEx breakdown, PO commitments vs billed, and margin."""
    from .db import FinancePurchaseOrder, FinanceReversal, Party, SalesInvoice
    from .direct_bills import po_billed_paise
    from .project_split import project_bills
    from .sales_receipts import invoice_outstanding

    proj = db.get(Project, project_id)
    if proj is None or proj.deleted_at:
        raise ValueError('Project not found.')
    company = db.get(AccountingEntity, proj.company_id) if proj.company_id else None
    client = db.get(Party, proj.client_id) if proj.client_id else None
    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())

    # GL-backed P&L for this project (uses company if linked, else all entities touching project_id)
    entity_id = proj.company_id
    if entity_id is not None:
        pnl = profit_and_loss(db, entity_id, project_id=proj.id)
    else:
        from .operating_totals import staff_time_totals
        staff = staff_time_totals(db, proj.id).get(proj.id, 0)    # no company: no ledger, but staff time is still a cost
        lines = [{'account_id': None, 'code': STAFF_TIME_CODE, 'name': STAFF_TIME_NAME, 'account_type': 'staff_time',
                  'parent_id': None, 'amount_paise': staff}] if staff else []
        pnl = {'income': [], 'expenses': [dict(x) for x in lines], 'cogs': [], 'operating_expenses': lines,
               'total_income_paise': 0, 'total_cogs_paise': 0,
               'gross_profit_paise': 0, 'total_operating_expense_paise': staff,
               'total_expense_paise': staff, 'staff_time_paise': staff, 'net_profit_paise': -staff}

    # Purchase Orders committed vs billed
    pos = db.scalars(select(FinancePurchaseOrder).where(
        FinancePurchaseOrder.project_id == proj.id, FinancePurchaseOrder.status == 'approved',
    ).order_by(FinancePurchaseOrder.id.desc())).all()
    po_rows = []
    for po in pos:
        billed = po_billed_paise(db, po.id)
        po_rows.append({
            'id': po.id, 'po_number': po.po_number, 'amount_paise': po.amount_paise,
            'billed_paise': billed, 'remaining_paise': max(0, po.amount_paise - billed),
        })

    # Sales Invoices billed vs collected
    invs = db.scalars(select(SalesInvoice).where(
        SalesInvoice.project_id == proj.id, SalesInvoice.journal_id.is_not(None),
    ).order_by(SalesInvoice.id.desc())).all()
    from sqlalchemy import func
    from .db import SalesAdvanceAllocation, SalesReceipt
    from .sales_receipts import _reversed_subq
    inv_total = inv_owed = received = tds_withheld = advances_used = 0
    for inv in invs:
        if inv.journal_id in rev_ids:
            continue
        inv_total += inv.total_paise
        inv_owed += invoice_outstanding(db, inv.id)
        cash, tds = db.execute(select(func.coalesce(func.sum(SalesReceipt.amount_paise), 0),
                                      func.coalesce(func.sum(SalesReceipt.tds_paise), 0)).where(
            SalesReceipt.invoice_id == inv.id, ~_reversed_subq(SalesReceipt.journal_id))).one()
        received += int(cash)
        tds_withheld += int(tds)
        advances_used += int(db.scalar(select(func.coalesce(func.sum(SalesAdvanceAllocation.amount_paise), 0)).where(
            SalesAdvanceAllocation.invoice_id == inv.id, ~_reversed_subq(SalesAdvanceAllocation.journal_id))) or 0)
    # What the client really gave: money, TDS paid to the government for us, and advances set against an invoice.
    # A credit note, a write-off or a rounding lowers what is owed, but no money came, so it is shown on its own.
    collected = received + tds_withheld + advances_used

    # Supplier bills for this project, both kinds the Books bills list shows. A direct bill split across projects counts
    # here only for this project's share of its lines, so two projects never each claim the whole bill.
    direct = project_bills(db, proj.id)
    bill_total, bill_owed = direct['billed_paise'], direct['owed_paise']
    from .accounting_kernel import outstanding as po_bill_outstanding
    from .db import FinanceSupplierBill
    for b in db.scalars(select(FinanceSupplierBill).join(FinancePurchaseOrder, FinancePurchaseOrder.id == FinanceSupplierBill.po_id)
                        .where(FinancePurchaseOrder.project_id == proj.id, FinanceSupplierBill.journal_id.is_not(None))):
        if b.journal_id not in rev_ids:   # an older bill against a whole purchase order
            bill_total += b.amount_paise
            bill_owed += po_bill_outstanding(db, b.id) or 0

    # Money typed as a sentence has no invoice or bill record, but the cash figures on the same page count it.
    from .typed_entries import typed_project_totals
    typed = typed_project_totals(db, proj.id, proj.company_id)
    inv_total += typed['invoiced_paise']
    collected += typed['collected_paise']
    received += typed['collected_paise']
    inv_owed += typed['invoiced_paise'] - typed['collected_paise']
    bill_total += typed['bills_paise']
    bill_owed += typed['bills_paise'] - typed['bills_paid_paise']

    from .operating_totals import amounts, portfolio_totals
    from .project_budget import budget_position, effective_budget_paise
    from .project_cash import project_cash

    # Same readers as the project page and Budget screen (BOOKS_PROJECTS_GAPS B2, G5).
    budget = effective_budget_paise(proj)
    spent = pnl['total_expense_paise']
    known = portfolio_totals(db, proj.id)[0].get(proj.id, amounts(0, 0))['known_costs_paise']
    position = budget_position(proj, known)
    return {
        'project': {
            'id': proj.id, 'name': proj.name, 'stage': proj.stage,
            'budget_paise': budget,
            'company_id': proj.company_id, 'company_name': company.name if company else None,
            'client_id': proj.client_id, 'client_name': client.name if client else proj.client,
        },
        'budget_paise': budget,
        'budget_undecided': budget is None,
        'actual_cost_paise': spent,
        'staff_time_paise': pnl['staff_time_paise'],
        'known_costs_paise': known,
        'budget_remaining_paise': position['remaining_paise'],
        'over_budget': position['over_budget'],
        'invoiced_paise': inv_total,
        'collected_paise': collected,                 # money received + client TDS + advances used on invoices
        'reduced_paise': max(0, inv_total - inv_owed - collected),   # credit notes, write-offs and discounts
        'received_paise': received,                   # money that reached the bank
        'tds_withheld_paise': tds_withheld,
        'receivable_paise': max(0, inv_owed),
        'bills_total_paise': bill_total,
        'bills_owed_paise': max(0, bill_owed),
        'po_committed_paise': sum(p['amount_paise'] for p in po_rows),
        'po_billed_paise': sum(p['billed_paise'] for p in po_rows),
        'po_remaining_paise': sum(p['remaining_paise'] for p in po_rows),
        'purchase_orders': po_rows,
        'pnl': pnl,
        'cash': project_cash(db, proj),
    }


from .csv_safe import spreadsheet_cell


class _SafeWriter:
    def __init__(self, buf):
        self._w = csv.writer(buf)

    def writerow(self, row):
        self._w.writerow([spreadsheet_cell(v) for v in row])


def report_to_csv(kind: str, data: dict) -> str:
    """Format a financial report dict into a clean CSV for accountants/CA."""
    buf = StringIO()
    w = _SafeWriter(buf)
    def rs(paise):
        paise = paise or 0
        whole, minor = divmod(abs(paise), 100)
        return f'{"-" if paise < 0 else ""}{whole}.{minor:02d}'
    if kind == 'pnl':
        w.writerow(['Section', 'Code', 'Account', 'Amount (INR)'])
        for r in data.get('income', []):
            w.writerow(['Income', r['code'], r['name'], rs(r['amount_paise'])])
        for r in data.get('cogs', []):
            w.writerow(['Cost of Goods Sold', r['code'], r['name'], rs(r['amount_paise'])])
        w.writerow(['Gross Profit', '', '', rs(data.get('gross_profit_paise', 0))])
        for r in data.get('operating_expenses', []):
            w.writerow(['Operating Expenses', r['code'], r['name'], rs(r['amount_paise'])])
        w.writerow(['Net Profit', '', '', rs(data.get('net_profit_paise', 0))])
    elif kind == 'balance-sheet':
        w.writerow(['Section', 'Account Type', 'Code', 'Account', 'Amount (INR)'])
        for sec, key in (('Assets', 'assets'), ('Liabilities', 'liabilities'), ('Equity', 'equity')):
            for r in data.get(key, []):
                w.writerow([sec, r.get('account_type', ''), r['code'], r['name'], rs(r['amount_paise'])])
        w.writerow(['Equity', 'retained_earnings', '', 'Retained earnings (before this financial year)',
                    rs(data.get('retained_earnings_paise', 0))])
        w.writerow(['Equity', 'current_year_earnings', '', 'Current year earnings', rs(data.get('current_year_earnings_paise', 0))])
    elif kind == 'trial-balance':
        w.writerow(['Code', 'Account', 'Account Type', 'Opening Dr', 'Opening Cr', 'Period Dr', 'Period Cr', 'Closing Dr', 'Closing Cr'])
        amount_keys = (
            'opening_debit_paise', 'opening_credit_paise', 'period_debit_paise', 'period_credit_paise',
            'closing_debit_paise', 'closing_credit_paise',
        )
        for r in data.get('rows', []):
            w.writerow([r['code'], r['name'], r['account_type'], *(rs(r[key]) for key in amount_keys)])
        if data.get('rows') and data.get('totals'):
            w.writerow(['', 'Totals', '', *(rs(data['totals'][key]) for key in amount_keys)])
    elif kind == 'moved-entries':
        w.writerow(['Date', 'Original journal', 'Correcting journal', 'From account', 'To account', 'Side', 'Amount (INR)', 'Reason'])
        for r in data.get('rows', []):
            w.writerow([r['date'], r['original_journal_id'], r['correcting_journal_id'], r['from_account'], r['to_account'],
                        r['side'], rs(r['amount_paise']), r['reason']])
    elif kind == 'project-profitability':
        w.writerow(['Project', 'Income', 'COGS', 'Gross Profit', 'Operating Expenses', 'Staff Time', 'Net Profit'])
        for r in data.get('rows', []):
            w.writerow([r['project_name'], rs(r['income_paise']), rs(r['cogs_paise']), rs(r['gross_profit_paise']),
                        rs(r['operating_expense_paise']), rs(r.get('staff_time_paise', 0)), rs(r['net_profit_paise'])])
    elif kind in ('tds', 'tds-register'):
        w.writerow(['Bill Date', 'Invoice No', 'Vendor', 'PAN', 'GSTIN', 'TDS Section', 'Taxable (INR)', 'TDS Deducted (INR)'])
        for r in data.get('rows', []):
            w.writerow([r['bill_date'], r['invoice_number'], r['supplier_name'], r.get('pan', ''), r['gstin'],
                        r['tds_section'], rs(r['taxable_paise']), rs(r['tds_paise'])])
    elif kind == 'cash-flow':
        w.writerow(['Activity', 'Net (INR)'])
        for row in data['by_event']:
            label = row.get('label') or row['event_type'].replace('_', ' ').capitalize()
            w.writerow([label, rs(row['net_paise'])])
        for label, key in (('Cash at start', 'opening_cash_paise'), ('Money In', 'inflow_paise'),
                           ('Money Out', 'outflow_paise'), ('Net Cash Change', 'net_cash_change_paise'),
                           ('Cash at end', 'closing_cash_paise')):
            if key in data:
                w.writerow([label, rs(data[key])])
    elif kind in ('ar-ageing', 'ap-ageing'):
        from .ageing import AGEING_BUCKETS
        party, rows, name, total = (('Client', 'by_client', 'client_name', 'total_receivable_paise') if kind == 'ar-ageing'
                                    else ('Supplier', 'by_supplier', 'supplier_name', 'total_payable_paise'))
        w.writerow([party, *(f'{label} (INR)' for _, label in AGEING_BUCKETS), 'Total (INR)'])
        for row in data[rows]:
            w.writerow([row[name], *(rs(row[key]) for key, _ in AGEING_BUCKETS), rs(row['total_paise'])])
        w.writerow(['Total', *(rs(data['ageing'][key]) for key, _ in AGEING_BUCKETS), rs(data[total])])
    elif kind == 'sales-by-client':
        cols = (('Invoices', 'invoice_count', False), ('Before tax (INR)', 'before_tax_paise', True), ('Tax (INR)', 'tax_paise', True),
                ('Invoiced (INR)', 'total_paise', True), ('Credit notes (INR)', 'credit_notes_paise', True),
                ('Net sales (INR)', 'net_paise', True), ('Still owed (INR)', 'owed_paise', True))
        w.writerow(['Client', *(label for label, _, _ in cols)])
        for row in [*data['rows'], {'client_name': 'Total', **data['totals']}]:
            w.writerow([row['client_name'], *(rs(row[k]) if money else row[k] for _, k, money in cols)])
    elif kind == 'purchases-by-supplier':
        cols = (('Bills', 'bill_count', False), ('Billed (INR)', 'billed_paise', True),
                ('Supplier credits (INR)', 'supplier_credits_paise', True), ('Net purchases (INR)', 'net_paise', True),
                ('Still owed (INR)', 'owed_paise', True))
        w.writerow(['Supplier', *(label for label, _, _ in cols)])
        for row in [*data['rows'], {'supplier_name': 'Total', **data['totals']}]:
            w.writerow([row['supplier_name'], *(rs(row[k]) if money else row[k] for _, k, money in cols)])
    elif kind == 'gstr1':
        components = ('cgst_paise', 'sgst_paise', 'igst_paise')
        w.writerow(['Supply Type', 'Document Number', 'Document Date', 'Client', 'GSTIN',
                    'Place of Supply', 'Taxable (INR)', 'CGST (INR)', 'SGST (INR)', 'IGST (INR)', 'GST (INR)', 'Total (INR)'])
        for group in ('b2b', 'b2c'):
            for row in data[group]:
                w.writerow([row.get('section', group.upper()), row['invoice_number'], row['invoice_date'], row['client_name'], row['gstin'],
                            row['place_of_supply'], rs(row['taxable_paise']),
                            *(rs(row[key]) for key in components), rs(sum(row[key] for key in components)),
                            rs(row['total_paise'])])
        for row in data['credit_notes']:
            w.writerow([f"Credit note ({row.get('section', '')})".replace(' ()', ''), row['note_number'], row['note_date'], row['client_name'], row['gstin'],
                        '', rs(row['taxable_paise']), *(rs(row.get(key, 0)) for key in components),
                        rs(row['tax_paise']), rs(row['total_paise'])])
        if data.get('hsn_summary'):
            w.writerow([])
            w.writerow(['HSN / SAC', 'GST rate (%)', 'Quantity', '', '', '', 'Taxable (INR)', 'CGST (INR)', 'SGST (INR)',
                        'IGST (INR)', 'GST (INR)', ''])
            for row in data['hsn_summary']:
                w.writerow([row['sac_hsn'] or 'Not given', f"{row['tax_rate_bps'] / 100:g}", f"{row['quantity_milli'] / 1000:g}",
                            '', '', '', rs(row['taxable_paise']), *(rs(row[key]) for key in components),
                            rs(row['total_tax_paise']), ''])
    elif kind == 'gstr3b':
        w.writerow(['Measure', 'CGST (INR)', 'SGST (INR)', 'IGST (INR)', 'Amount (INR)'])
        for label, key in (('Output GST', 'outward_tax'), ('Eligible ITC', 'eligible_itc')):
            row = data[key]
            w.writerow([label, *(rs(row[k]) for k in ('cgst_paise', 'sgst_paise', 'igst_paise', 'total_paise'))])
        w.writerow(['Net GST Payable', '', '', '', rs(data['net_payable_paise'])])
        w.writerow(['ITC Carry Forward', '', '', '', rs(data['itc_carry_forward_paise'])])
        if data.get('gst_paid_paise'):
            w.writerow(['GST paid or set off by journal (not in the figures above)', '', '', '', rs(data['gst_paid_paise'])])
    elif kind == 'budget-vs-actual':
        w.writerow(['Code', 'Account', 'Budget (INR)', 'Actual (INR)', 'Variance (INR)', 'Status'])
        for row in data['rows']:
            w.writerow([row['code'], row['name'], rs(row['budget_paise']), rs(row['actual_paise']),
                        rs(row['variance_paise']), row['status']])
    else:
        raise ValueError(f'Unsupported CSV export report: {kind}')
    return buf.getvalue()


def moved_entries_report(db: Session, entity_id: int, *, date_from: str | None = None, date_to: str | None = None) -> dict:
    """Every posted line that was moved to another account by an approved correction, so a reader can see why an
    account's history changed. Amounts are exact paise."""
    from .db import FinanceEntryMove
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    meta = chart_rows(db, entity_id)
    out = []
    for mv in db.scalars(select(FinanceEntryMove).where(FinanceEntryMove.entity_id == entity_id).order_by(FinanceEntryMove.id)):
        line = db.get(GLLine, mv.original_line_id)
        journal = db.get(GLJournal, line.journal_id) if line else None
        day = _effective_date(journal.entry_date, journal.posted_at) if journal else ''
        if (date_from and day and day < date_from) or (date_to and day and day > date_to):
            continue
        out.append({'move_id': mv.id, 'date': day, 'original_journal_id': journal.id if journal else None,
                    'correcting_journal_id': mv.correcting_journal_id,
                    'from_account': (meta.get(mv.from_account_id) or {}).get('name', ''),
                    'to_account': (meta.get(mv.to_account_id) or {}).get('name', ''),
                    'side': line.side if line else '', 'amount_paise': line.amount_paise if line else 0,
                    'reason': mv.reason, 'ticket_id': mv.ticket_id})
    return {'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to, 'rows': out,
            'total_paise': sum(r['amount_paise'] for r in out)}
