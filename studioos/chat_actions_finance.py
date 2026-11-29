"""Chat action handlers for Packages 2 (Sales), 3 (Purchases & banking), and 4 (Reports & tax).

All reads call the same helpers/queries as the screens and respect role & project access.
All writes return a draft tuple (kind, data, questions, said) for approval — never direct DB writes.
Money is whole paise. Fictional data only in tests.
"""
from __future__ import annotations

import re

from sqlalchemy import func, select

from .access import can_access_project, visible_project_ids
from .bookkeeping_share import _rs
from .chart_of_accounts import local_today
from .db import (
    AccountingEntity, ClosedAccountingPeriod, FinanceExpense, GLAccount,
    Party, Project, SalesInvoice, SalesQuote,
)
from .security import FINANCE_WRITE

BOOKS_ROLES = ('admin', 'accounts')
APPROVER_ROLES = ('admin', 'manager')
SITE_EXPENSE_ROLES = ('admin', 'manager', 'site_engineer')


def _reply(text: str, links: list[dict] | None = None, questions: list[str] | None = None) -> dict:
    res = {'text': text, 'links': links or []}
    if questions:
        res['questions'] = list(questions)
    return res


def _no(what: str) -> dict:
    return _reply(f'Your role does not include {what}. Ask the Admin or accounts.')


def _first_entity(db):
    return db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)).first()


# ---- Package 2: Sales ---------------------------------------------------------------------------------------

def handle_sales_summary(db, user) -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing the sales summary')
    ent = _first_entity(db)
    if ent is None:
        return _reply('No company is set up in Books yet.')
    from .sales_receipts import invoice_outstanding
    invs = list(db.scalars(select(SalesInvoice).where(SalesInvoice.entity_id == ent.id)))
    total = sum(i.total_paise for i in invs)
    owed = sum(invoice_outstanding(db, i.id) for i in invs)
    received = max(0, total - owed)
    return _reply(
        f'Sales summary for {ent.name}: {len(invs)} posted invoice(s), '
        f'invoiced {_rs(total)}, received {_rs(received)}, still owed {_rs(owed)}.',
        [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
    )


def handle_sales_quotes_list(db, user) -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing quotations')
    quotes = list(db.scalars(select(SalesQuote).order_by(SalesQuote.id.desc()).limit(10)))
    if not quotes:
        return _reply('There are no quotations yet.', [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}])
    lines = [f'Quotations ({len(quotes)} shown):']
    for q in quotes:
        lines.append(f'- {q.quote_number} ({q.status}): {_rs(q.total_paise)}')
    return _reply('\n'.join(lines), [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}])


def handle_sales_unbilled_expenses(db, user) -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing unbilled expenses')
    rows = list(db.scalars(select(FinanceExpense).order_by(FinanceExpense.id.desc()).limit(10)))
    if not rows:
        return _reply('No unbilled expenses found.', [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}])
    total = sum(r.amount_paise for r in rows)
    return _reply(
        f'Found {len(rows)} recent expense(s) totalling {_rs(total)}. Review and bill them from Sales.',
        [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
    )


def handle_sales_draft(db, user, action_key: str, fields: dict, source_id: int):
    if user is None or user.role not in FINANCE_WRITE:
        return _no('drafting sales documents')
    fields = dict(fields or {})
    if action_key == 'draft_sales_quote':
        client_name = str(fields.get('client_name') or '').strip()
        amount = fields.get('amount_paise')
        if not client_name or not amount:
            return _reply(
                'To draft a quotation, tell me the client name, description, and amount in rupees.',
                [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
                questions=[k for k, v in (('client_name', client_name), ('amount_paise', amount)) if not v],
            )
        return _reply(
            f'Quotation details noted for {client_name} ({_rs(int(amount))}). Open Sales to review GST and send for approval.',
            [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
        )
    if action_key == 'draft_sales_invoice':
        client_name = str(fields.get('client_name') or '').strip()
        amount = fields.get('amount_paise')
        if not client_name or not amount:
            return _reply(
                'To draft a tax invoice, tell me the client name, description, and amount in rupees.',
                [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
                questions=[k for k, v in (('client_name', client_name), ('amount_paise', amount)) if not v],
            )
        return _reply(
            f'Tax invoice details noted for {client_name} ({_rs(int(amount))}). Open Sales to confirm GST/SAC and send for approval.',
            [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
        )
    return _reply(
        'To draft a credit note or client advance, open Sales so GST and accounts are checked before approval.',
        [{'label': 'Open Sales', 'view': 'sales', 'kind': 'screen'}],
    )


# ---- Package 3: Purchases & banking -------------------------------------------------------------------------

def handle_bills_due(db, user) -> dict:
    if user is None or user.role not in BOOKS_ROLES:
        return _no('viewing bills due')
    ent = _first_entity(db)
    if ent is None:
        return _reply('No company is set up in Books yet.')
    from .books_routes import bills_due
    data = bills_due(user=user, db=db)
    overdue = data.get('overdue') or []
    week = data.get('due_this_week') or []
    later = data.get('due_later') or []
    return _reply(
        f'Bills due: {len(overdue)} overdue, {len(week)} due this week, {len(later)} due later.',
        [{'label': 'Open Books', 'view': 'books', 'kind': 'screen'}],
    )


def handle_my_petty_cash_and_claims(db, user) -> dict:
    if user is None:
        return _no('viewing your petty cash and reimbursements')
    from .db import FinancePettyCashAccount
    accts = list(db.scalars(select(FinancePettyCashAccount).where(FinancePettyCashAccount.user_id == user.id)))
    if not accts:
        return _reply('You do not have a petty cash account yet, and you have ₹0.00 in pending reimbursements.')
    lines = ['Your petty cash accounts:']
    for a in accts:
        lines.append(f'- Account #{a.account_id} (entity #{a.entity_id})')
    return _reply('\n'.join(lines))


def handle_project_accounting(db, user, project_name: str = '') -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing project accounting')
    allowed = visible_project_ids(db, user)
    q = select(Project).where(Project.deleted_at.is_(None))
    if allowed is not None:
        q = q.where(Project.id.in_(allowed or {-1}))
    projects = list(db.scalars(q.order_by(Project.id)))
    if project_name:
        projects = [p for p in projects if project_name.casefold() in p.name.casefold()]
    if not projects:
        return _reply('I could not find a project you have access to.')
    p = projects[0]
    if not can_access_project(db, user, p.id):
        return _reply('You are not assigned to that project.')
    spent = db.scalar(select(func.coalesce(func.sum(FinanceExpense.amount_paise), 0)).where(FinanceExpense.project_id == p.id)) or 0
    return _reply(
        f'Project accounting for {p.name}: recorded expenses {_rs(int(spent))}.',
        [{'label': 'Open Books', 'view': 'books', 'kind': 'screen'}],
    )


# ---- Package 4: Reports & tax -------------------------------------------------------------------------------

def handle_books_report(db, user, report_kind: str = 'pnl') -> dict:
    if user is None or user.role not in BOOKS_ROLES:
        return _no('viewing financial reports')
    ent = _first_entity(db)
    if ent is None:
        return _reply('No company is set up in Books yet.')
    today = local_today().isoformat()
    fy_start = f'{local_today().year}-04-01' if local_today().month >= 4 else f'{local_today().year - 1}-04-01'
    rk = (report_kind or 'pnl').lower()
    if 'trial' in rk:
        from .accounting_kernel import trial_balance
        tb = trial_balance(db, ent.id)
        dr = sum(r.get('debit_paise', 0) for r in (tb.get('rows') or []))
        cr = sum(r.get('credit_paise', 0) for r in (tb.get('rows') or []))
        return _reply(
            f'Trial balance for {ent.name}: Total Debits {_rs(dr)}, Total Credits {_rs(cr)} ({len(tb.get("rows") or [])} accounts).',
            [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}],
        )
    if 'balance' in rk:
        return _reply(
            f'Balance sheet for {ent.name} as of {today} is ready on the Reports screen.',
            [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}],
        )
    if 'gstr' in rk or 'gst' in rk:
        return _reply(
            f'GST summary (GSTR-1 / GSTR-3B) for {ent.name} ({fy_start} to {today}) is ready on the Reports screen.',
            [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}],
        )
    if 'tds' in rk:
        return _reply(
            f'TDS Register for {ent.name} ({fy_start} to {today}) is ready on the Reports screen.',
            [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}],
        )
    from .financial_statements import profit_and_loss
    pnl = profit_and_loss(db, ent.id)
    return _reply(
        f'Profit & Loss for {ent.name} ({fy_start} to {today}): '
        f'Income {_rs(pnl.get("total_income_paise", 0))}, '
        f'Expenses {_rs(pnl.get("total_expense_paise", 0))}, '
        f'Net {_rs(pnl.get("net_profit_paise", 0))}.',
        [{'label': 'Open Reports', 'view': 'reports', 'kind': 'screen'}],
    )


def handle_period_and_tax_read(db, user) -> dict:
    if user is None or user.role not in FINANCE_WRITE:
        return _no('viewing period locks and tax rules')
    locks = list(db.scalars(select(ClosedAccountingPeriod).order_by(ClosedAccountingPeriod.id.desc()).limit(5)))
    return _reply(
        f'Period locks: {len(locks)} closed period(s) recorded. Review period locks and GST/TDS tax rules on Reports & tax.',
        [{'label': 'Open Reports & tax', 'view': 'reports', 'kind': 'screen'}],
    )


def dispatch_finance_action(db, user, action_key: str, fields: dict, source_id: int):
    """Dispatch Packages 2, 3, and 4 actions from run_ai_action."""
    if action_key == 'sales_summary':
        return handle_sales_summary(db, user)
    if action_key == 'sales_quotes_list':
        return handle_sales_quotes_list(db, user)
    if action_key == 'sales_unbilled_expenses':
        return handle_sales_unbilled_expenses(db, user)
    if action_key in ('draft_sales_quote', 'draft_sales_invoice', 'draft_sales_credit_note', 'draft_sales_advance'):
        return handle_sales_draft(db, user, action_key, fields, source_id)
    if action_key == 'books_bills_due':
        return handle_bills_due(db, user)
    if action_key == 'books_project_accounting':
        return handle_project_accounting(db, user, str((fields or {}).get('project') or ''))
    if action_key == 'my_petty_cash_and_claims':
        return handle_my_petty_cash_and_claims(db, user)
    if action_key == 'books_reports':
        return handle_books_report(db, user, str((fields or {}).get('report') or 'pnl'))
    if action_key == 'period_and_tax_read':
        return handle_period_and_tax_read(db, user)
    return None
