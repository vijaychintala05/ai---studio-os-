"""Plan 15.2: the extra reports. Each reads the same posted lines and approved expense rows as the statements, and returns
one dict that the screen, CSV and chat all read. Money is integer paise."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .chart_of_accounts import chart_rows
from .db import (FinanceBankStatementLine, FinanceExpense, FinanceExpenseBilling, GLAccount, GLJournal, GLLine, Party,
                 RegisteredBank, User)
from .financial_statements import _effective_date, _posted_lines, balance_sheet, profit_and_loss

MAX_ROWS = 2000
ASSET, LIAB = {'asset', 'bank', 'cash', 'debtor', 'inventory', 'input_tax', 'advance', 'fixed_asset'}, {
    'liability', 'payable', 'grni', 'creditor', 'output_tax', 'credit_card'}


def _signed(side: str, amt: int) -> int:
    return amt if side == 'debit' else -amt


def _names(db, entity_id):
    return chart_rows(db, entity_id)


def _journals_of_party(db, entity_id, party_id):
    return {j for j in db.scalars(select(GLLine.journal_id).where((GLLine.supplier_id == party_id) | (GLLine.party_id == party_id)))}


def day_book(db: Session, entity_id: int, *, date_from=None, date_to=None, project_ids=None, account_id=None, party_id=None) -> dict:
    """Every posted journal in the range, oldest first, with its lines. Paged by MAX_ROWS lines.
    ``account_id`` keeps the journals that touch that account; ``party_id`` those with a line for that supplier or client."""
    rows = [r for r in _posted_lines(db, entity_id, date_from=date_from, date_to=date_to)
            if project_ids is None or r.project_id is None or r.project_id in project_ids]
    if account_id is not None:
        keep = {r.journal_id for r in rows if r.id == account_id}
        rows = [r for r in rows if r.journal_id in keep]
    if party_id is not None:
        keep = _journals_of_party(db, entity_id, party_id)
        rows = [r for r in rows if r.journal_id in keep]
    meta = _names(db, entity_id)
    by_j: dict[int, dict] = {}
    for r in rows:
        j = by_j.setdefault(r.journal_id, {'journal_id': r.journal_id, 'date': _effective_date(r.entry_date, r.posted_at),
                                           'source': r.source_event, 'lines': []})
        m = meta.get(r.id, {})
        j['lines'].append({'account_id': r.id, 'code': m.get('code') or r.code, 'name': m.get('name') or r.name, 'side': r.side,
                           'amount_paise': r.amount_paise, 'project_id': r.project_id})
    journals = sorted(by_j.values(), key=lambda j: (j['date'], j['journal_id']))
    total = sum(l['amount_paise'] for j in journals for l in j['lines'] if l['side'] == 'debit')
    truncated = sum(len(j['lines']) for j in journals) > MAX_ROWS
    if truncated:
        kept, n = [], 0
        for j in journals:
            n += len(j['lines'])
            if n > MAX_ROWS:
                break
            kept.append(j)
        journals = kept
    return {'journals': journals, 'journal_count': len(journals), 'total_debit_paise': total, 'truncated': truncated}


def journal_report(db: Session, entity_id: int, **kw) -> dict:
    """The same entries, laid out flat as one row per line (for a spreadsheet)."""
    book = day_book(db, entity_id, **kw)
    flat = [{'journal_id': j['journal_id'], 'date': j['date'], 'source': j['source'], **l} for j in book['journals'] for l in j['lines']]
    return {'lines': flat, 'total_debit_paise': book['total_debit_paise'], 'truncated': book['truncated']}


def general_ledger(db: Session, entity_id: int, *, date_from=None, date_to=None, project_ids=None, account_id=None) -> dict:
    """Detailed General Ledger: every account with its opening, every line in the range, and its closing."""
    rows = [r for r in _posted_lines(db, entity_id) if project_ids is None or r.project_id is None or r.project_id in project_ids]
    meta = _names(db, entity_id)
    acc: dict[int, dict] = {}
    for r in rows:
        if account_id is not None and r.id != account_id:
            continue
        day = _effective_date(r.entry_date, r.posted_at)
        m = meta.get(r.id, {})
        a = acc.setdefault(r.id, {'account_id': r.id, 'code': m.get('code') or r.code, 'name': m.get('name') or r.name,
                                  'opening_paise': 0, 'lines': [], 'closing_paise': 0})
        v = _signed(r.side, r.amount_paise)
        if date_from and day < date_from:
            a['opening_paise'] += v
        elif not date_to or day <= date_to:
            a['lines'].append({'date': day, 'journal_id': r.journal_id, 'source': r.source_event, 'side': r.side,
                               'amount_paise': r.amount_paise, 'project_id': r.project_id})
    out, used = [], 0
    for a in sorted(acc.values(), key=lambda x: (x['code'] or '', x['account_id'])):
        a['lines'].sort(key=lambda l: (l['date'], l['journal_id']))
        run = a['opening_paise']
        for l in a['lines']:
            run += _signed(l['side'], l['amount_paise']); l['running_paise'] = run
        a['closing_paise'] = run
        if not a['lines'] and not a['opening_paise']:
            continue
        room = MAX_ROWS - used
        if len(a['lines']) > room:
            a['lines'] = a['lines'][:max(room, 0)]; a['truncated'] = True
        used += len(a['lines'])
        out.append(a)
    return {'accounts': out, 'truncated': used >= MAX_ROWS}


def account_type_summary(db: Session, entity_id: int, *, date_from=None, date_to=None, project_ids=None) -> dict:
    """Debit, credit and net by Zoho account type for the range."""
    meta = _names(db, entity_id)
    t: dict[str, dict] = {}
    for r in _posted_lines(db, entity_id, date_from=date_from, date_to=date_to):
        if project_ids is not None and r.project_id is not None and r.project_id not in project_ids:
            continue
        typ = meta.get(r.id, {}).get('account_type') or r.kind or 'other'
        e = t.setdefault(typ, {'account_type': typ, 'debit_paise': 0, 'credit_paise': 0})
        e['debit_paise' if r.side == 'debit' else 'credit_paise'] += r.amount_paise
    rows = sorted(t.values(), key=lambda x: x['account_type'])
    for e in rows:
        e['net_paise'] = e['debit_paise'] - e['credit_paise']
    return {'types': rows}


def _ratio(num, den):
    """Ratio in hundredths (150 means 1.50), or None when the bottom is zero. Integer maths only."""
    return None if not den else (num * 100 * 2 + den) // (den * 2) if num >= 0 else -((-num * 200 + den) // (den * 2))


def business_ratios(db: Session, entity_id: int, *, date_from=None, date_to=None, project_ids=None) -> dict:
    """Current ratio, acid test, margins, debt and receivable turnover, each with its formula and inputs shown."""
    bs = balance_sheet(db, entity_id, as_of=date_to)
    pl = profit_and_loss(db, entity_id, date_from=date_from, date_to=date_to)
    meta = _names(db, entity_id)
    bal: dict[str, int] = {}
    for r in _posted_lines(db, entity_id, date_to=date_to):
        typ = meta.get(r.id, {}).get('account_type') or ''
        bal[typ] = bal.get(typ, 0) + _signed(r.side, r.amount_paise)
    cur_assets = sum(bal.get(k, 0) for k in ('bank', 'cash', 'accounts_receivable', 'stock', 'input_tax', 'other_current_asset', 'advance'))
    quick = sum(bal.get(k, 0) for k in ('bank', 'cash', 'accounts_receivable'))
    cur_liab = -sum(bal.get(k, 0) for k in ('accounts_payable', 'credit_card', 'output_tax', 'other_current_liability'))
    long_liab = -bal.get('long_term_liability', 0)
    receivable = bal.get('accounts_receivable', 0)
    income, cogs = pl.get('total_income_paise', 0), pl.get('total_cogs_paise', 0)
    net = pl.get('net_profit_paise', pl.get('net_income_paise', income - cogs - pl.get('total_operating_expense_paise', 0)))
    equity = bs.get('total_equity_paise', 0) + bs.get('retained_net_profit_paise', 0)
    debt = cur_liab + long_liab
    rows = [
        ('current_ratio', 'Current ratio', 'current assets ÷ current liabilities', cur_assets, cur_liab),
        ('acid_test', 'Acid test', '(bank + cash + receivables) ÷ current liabilities', quick, cur_liab),
        ('gross_margin', 'Gross profit %', '(income − direct costs) ÷ income × 100', (income - cogs) * 100, income),
        ('net_margin', 'Net profit %', 'net profit ÷ income × 100', net * 100, income),
        ('debt', 'Debt ratio', 'total liabilities ÷ total assets', debt, cur_assets + bal.get('fixed_asset', 0)),
        ('debt_to_equity', 'Debt to equity', 'total liabilities ÷ equity', debt, equity),
        ('receivable_turnover', 'Receivable turnover', 'income ÷ receivables', income, receivable),
    ]
    return {'ratios': [{'key': k, 'name': n, 'formula': f, 'top_paise': a, 'bottom_paise': b, 'value_hundredths': _ratio(a, b)}
                       for k, n, f, a, b in rows]}


def _expense_rows(db, entity_id, date_from, date_to, project_ids, party_id=None, account_id=None):
    """``account_id`` is the expense account (category); ``party_id`` the supplier or client."""
    q = select(FinanceExpense).where(FinanceExpense.entity_id == entity_id)
    if account_id is not None:
        q = q.where(FinanceExpense.expense_account_id == account_id)
    if party_id is not None:
        q = q.where((FinanceExpense.vendor_id == party_id) | (FinanceExpense.customer_id == party_id))
    if date_from:
        q = q.where(FinanceExpense.date >= date_from)
    if date_to:
        q = q.where(FinanceExpense.date <= date_to)
    return [e for e in db.scalars(q) if project_ids is None or e.project_id is None or e.project_id in project_ids]


def expense_summary(db: Session, entity_id: int, *, group_by: str, date_from=None, date_to=None, project_ids=None, party_id=None, account_id=None) -> dict:
    """Expenses by category, employee (who submitted), project or client."""
    if group_by not in ('category', 'employee', 'project', 'client'):
        raise ValueError('Group expenses by category, employee, project or client.')
    meta = _names(db, entity_id)
    groups: dict = {}
    for e in _expense_rows(db, entity_id, date_from, date_to, project_ids, party_id, account_id):
        key = {'category': e.expense_account_id, 'employee': e.submitted_by_id, 'project': e.project_id, 'client': e.customer_id}[group_by]
        g = groups.setdefault(key, {'key': key, 'count': 0, 'amount_paise': 0, 'tax_paise': 0})
        g['count'] += 1; g['amount_paise'] += e.amount_paise; g['tax_paise'] += e.tax_paise or 0
    for k, g in groups.items():
        if group_by == 'category':
            g['name'] = (meta.get(k) or {}).get('name') or 'Unknown account'
        elif group_by == 'employee':
            u = db.get(User, k); g['name'] = u.display_name or u.username if u else 'Unknown person'
        elif group_by == 'client':
            p = db.get(Party, k) if k else None; g['name'] = p.name if p else 'No client'
        else:
            g['name'] = f'Project {k}' if k else 'No project'
    rows = sorted(groups.values(), key=lambda g: (-g['amount_paise'], str(g['key'])))
    return {'group_by': group_by, 'rows': rows, 'total_paise': sum(g['amount_paise'] for g in rows)}


def billable_expenses(db: Session, entity_id: int, *, date_from=None, date_to=None, project_ids=None, party_id=None, account_id=None) -> dict:
    """Billable expenses split into unbilled, invoiced and non-billable."""
    billed = {}
    for b in db.scalars(select(FinanceExpenseBilling)):
        billed[b.expense_id] = billed.get(b.expense_id, 0) + b.billed_paise
    out = {'unbilled': [], 'invoiced': [], 'non_billable': []}
    for e in _expense_rows(db, entity_id, date_from, date_to, project_ids, party_id, account_id):
        row = {'expense_id': e.id, 'date': e.date, 'amount_paise': e.amount_paise, 'customer_id': e.customer_id, 'project_id': e.project_id,
               'billed_paise': billed.get(e.id, 0)}
        out['non_billable' if not e.billable else 'invoiced' if e.id in billed else 'unbilled'].append(row)
    totals = {k: sum(r['amount_paise'] for r in v) for k, v in out.items()}
    return {**out, 'totals_paise': totals}


def expense_details(db: Session, entity_id: int, *, date_from=None, date_to=None, project_ids=None, party_id=None, account_id=None) -> dict:
    rows = [{'expense_id': e.id, 'date': e.date, 'amount_paise': e.amount_paise, 'tax_paise': e.tax_paise or 0, 'project_id': e.project_id,
             'vendor_id': e.vendor_id, 'receipt_id': e.receipt_id, 'note': e.note, 'journal_id': e.journal_id}
            for e in sorted(_expense_rows(db, entity_id, date_from, date_to, project_ids, party_id, account_id), key=lambda e: (e.date, e.id))]
    return {'expenses': rows[:MAX_ROWS], 'truncated': len(rows) > MAX_ROWS, 'total_paise': sum(r['amount_paise'] for r in rows)}


def bank_status(db: Session, entity_id: int, *, date_from=None, date_to=None, visible_banks=None) -> dict:
    """Per bank: lines open, set aside, and the last reconciled period."""
    from .bank_matching import excluded_line_ids, settled_line_ids
    from .bank_periods import active_periods
    settled, excluded = settled_line_ids(db), excluded_line_ids(db)
    out = []
    for b in db.scalars(select(RegisteredBank).where(RegisteredBank.entity_id == entity_id).order_by(RegisteredBank.id)):
        if visible_banks is not None and b.id not in visible_banks:
            continue
        lines = list(db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == b.id)))
        per = active_periods(db, b.id)
        out.append({'bank_id': b.id, 'name': b.display_name, 'lines': len(lines), 'open': sum(1 for l in lines if l.id not in settled),
                    'set_aside': sum(1 for l in lines if l.id in excluded),
                    'last_reconciled_to': per[-1].date_to if per else None})
    return {'banks': out}


def unmatched_by_age(db: Session, entity_id: int, *, as_of: str, visible_banks=None) -> dict:
    """Open bank lines in age bands counted from their booking date."""
    from datetime import date
    from .bank_matching import settled_line_ids
    settled = settled_line_ids(db)
    today = date.fromisoformat(as_of)
    bands = {'0-30': [0, 0], '31-60': [0, 0], '61-90': [0, 0], '90+': [0, 0]}
    for b in db.scalars(select(RegisteredBank).where(RegisteredBank.entity_id == entity_id)):
        if visible_banks is not None and b.id not in visible_banks:
            continue
        for l in db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == b.id)):
            if l.id in settled:
                continue
            age = max((today - date.fromisoformat(l.booking_date)).days, 0)
            k = '0-30' if age <= 30 else '31-60' if age <= 60 else '61-90' if age <= 90 else '90+'
            bands[k][0] += 1; bands[k][1] += l.signed_amount_paise
    return {'as_of': as_of, 'bands': [{'band': k, 'lines': v[0], 'amount_paise': v[1]} for k, v in bands.items()]}
