"""M3-6: Recurring money templates (generate DRAFT approval tickets only, never auto-post)
and account-level monthly Budgets with Budget vs. Actual reporting from posted GL lines.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .number_input import whole_number
from .project_links import project_client, project_for_company
from .chart_rules import account_is_postable
from .db import (AccountingEntity, FinanceAccountBudget, FinanceRecurringEntry,
                 GLAccount, GLJournal, GLLine)

RECURRING_BUDGET_TYPES = frozenset({'finance_recurring_entry', 'finance_account_budget'})
RECURRING_BUDGET_FIELDS = {
    'finance_recurring_entry': {'entity_id', 'entry_kind', 'title', 'cadence', 'next_run_date', 'payload_json'},
    'finance_account_budget': {'entity_id', 'account_id', 'fiscal_year', 'year_month', 'budget_paise', 'note', 'project_id'},
}

ENTRY_KIND_TO_ITEM = {
    'direct_bill': 'finance_direct_bill',
    'sales_invoice': 'sales_invoice',
    'manual_journal': 'finance_manual_journal',
    'expense': 'finance_expense',
}
CADENCES = ('monthly', 'quarterly', 'yearly')


def budget_account(db: Session, account) -> bool:
    """A budget compares what came in or went out in a month, so it is only for income and expense accounts, never a bank or a supplier."""
    from .chart_of_accounts import chart_rows
    row = chart_rows(db, account.entity_id).get(account.id)
    return bool(row) and row['nature'] in ('income', 'expense')


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ == 'finance_recurring_entry':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        kind = str(d.get('entry_kind') or '').strip().lower()
        if kind not in ENTRY_KIND_TO_ITEM:
            raise ValueError('Entry kind must be direct_bill, sales_invoice, manual_journal or expense.')
        title = str(d.get('title') or '').strip()
        if len(title) < 2:
            raise ValueError('Title is required.')
        cadence = str(d.get('cadence') or 'monthly').strip().lower()
        if cadence not in CADENCES:
            raise ValueError('Cadence must be monthly, quarterly, or yearly.')
        from .sales_invoices import iso_day
        nrd = iso_day(d.get('next_run_date'), 'Next run date')
        payload = d.get('payload_json')
        if not isinstance(payload, dict) or not payload:
            raise ValueError('Add the details to repeat on this template.')
        if payload.get('entity_id') is not None and payload['entity_id'] != ent_id:
            raise ValueError('Use the same company on the template and on the entry it drafts.')
        payload = {**payload, 'entity_id': ent_id}
        project = project_for_company(db, payload.get('project_id'), ent_id, actor)
        if kind == 'sales_invoice' and project is not None and project.client_id is not None:
            client = project_client(db, project, payload.get('client_id'))
            payload = {**payload, 'client_id': client.id}
        lines = payload.get('lines') or []
        if kind == 'expense' and not lines and payload.get('amount_paise') and payload.get('expense_account_id'):
            lines = [payload]   # a one-line expense keeps its amount and account on itself
        if not isinstance(lines, list) or not lines:
            raise ValueError('Add the lines to repeat. The easiest way is to copy a saved bill, invoice or journal.')
        for line in lines:
            if isinstance(line, dict):
                project_for_company(db, line.get('project_id'), ent_id, actor)
        return {
            'entity_id': ent_id, 'entry_kind': kind, 'title': title[:120],
            'cadence': cadence, 'next_run_date': nrd, 'payload_json': payload,
        }

    if typ == 'finance_account_budget':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        acc = db.get(GLAccount, int(d.get('account_id') or 0))
        if not acc or acc.entity_id != ent_id or not account_is_postable(db, acc):
            raise ValueError('Choose an active posting account in this company.')
        if not budget_account(db, acc):
            raise ValueError(f'A budget is for income or spending. {acc.name} holds a balance, so there is nothing to compare it with.')
        fy = str(d.get('fiscal_year') or '').strip()
        if len(fy) < 4 or len(fy) > 12:
            raise ValueError('Fiscal year is required (e.g. 2026-27).')
        ym = str(d.get('year_month') or '').strip()
        if len(ym) != 7 or ym[4] != '-':
            raise ValueError('Month must be YYYY-MM.')
        try:
            date.fromisoformat(f'{ym}-01')
        except ValueError:
            raise ValueError('Month must be YYYY-MM.') from None
        budget = whole_number(d.get('budget_paise'), 'Budget amount (paise)')
        if budget <= 0:
            raise ValueError('Budget amount must be positive.')
        project_id = None
        if d.get('project_id') is not None:
            project_id = project_for_company(db, d.get('project_id'), ent_id, actor).id
        return {
            'entity_id': ent_id, 'account_id': acc.id, 'fiscal_year': fy,
            'year_month': ym, 'budget_paise': budget, 'project_id': project_id,
            'note': str(d.get('note') or '').strip()[:250],
        }

    raise ValueError(f'Unknown recurring/budget item type: {typ}')


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = validate(db, typ, d, actor)
    if typ == 'finance_recurring_entry':
        return {'summary': f"Recurring {clean['cadence']} template '{clean['title']}' (generates drafts only, never auto-posts)", 'lines': []}
    return {'summary': f"Monthly budget ₹{clean['budget_paise'] / 100:,.2f} for account #{clean['account_id']} ({clean['year_month']})", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    typ = item.item_type
    from .finance_helpers import finance_submitter

    clean = validate(db, typ, item.after_data, finance_submitter(db, item))
    if typ == 'finance_recurring_entry':
        row = FinanceRecurringEntry(**clean, active=True, ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        return {'record_type': 'finance_recurring_entry', 'id': row.id}

    if typ == 'finance_account_budget':
        row = FinanceAccountBudget(**clean, ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        return {'record_type': 'finance_account_budget', 'id': row.id}

    raise ValueError(f'Unknown recurring/budget item type: {typ}')


def budget_vs_actual(db: Session, entity_id: int, year_month: str, project_id: int | None = None) -> dict:
    """With ``project_id``, the budgets set for that project against the spending on it; without, the company budgets against all spending."""
    from .financial_statements import _effective_date
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    # Latest approved budget row per account for this month
    budgets = db.scalars(select(FinanceAccountBudget).where(
        FinanceAccountBudget.entity_id == entity_id,
        FinanceAccountBudget.year_month == year_month,
        FinanceAccountBudget.project_id.is_(None) if project_id is None else FinanceAccountBudget.project_id == project_id,
    ).order_by(FinanceAccountBudget.id)).all()
    latest = {}
    for b in budgets:
        latest[b.account_id] = b
    # v88: a budget removed after it was set no longer shows. Setting one again later brings it back.
    from .books_extras import budget_cleared
    if project_id is None:   # a removal applies to the company budget; a project budget is changed by setting it again
        latest = {aid: b for aid, b in latest.items() if not budget_cleared(db, entity_id, aid, year_month)}

    # Posted GL actuals for budgeted accounts in this month
    rows = db.execute(
        select(GLAccount.id, GLAccount.code, GLAccount.name, GLAccount.kind,
               GLJournal.entry_date, GLJournal.posted_at, GLLine.side, GLLine.amount_paise)
        .join(GLLine, GLLine.account_id == GLAccount.id)
        .join(GLJournal, GLJournal.id == GLLine.journal_id)
        .where(GLJournal.entity_id == entity_id, GLJournal.status == 'posted',
               GLAccount.id.in_(list(latest) or [-1]),
               *([GLLine.project_id == project_id] if project_id is not None else []))
    ).all()
    actuals = {aid: 0 for aid in latest}
    for r in rows:
        # The entry's own date, as the Profit & Loss uses, not the day it was approved.
        ym = _effective_date(r.entry_date, r.posted_at)[:7]
        if ym != year_month:
            continue
        if (r.kind or '').lower() in ('income', 'revenue'):
            actuals[r.id] += r.amount_paise if r.side == 'credit' else -r.amount_paise
        else:
            actuals[r.id] += r.amount_paise if r.side == 'debit' else -r.amount_paise

    if project_id is not None:
        from .project_split import split_costs
        for cost in split_costs(db, GLJournal.entity_id == entity_id, GLLine.account_id.in_(list(latest) or [-1]), project_id=project_id):
            if cost.day[:7] == year_month:
                actuals[cost.account.id] += cost.net(project_id)

    items = []
    for aid, b in latest.items():
        acc = db.get(GLAccount, aid)
        act = actuals.get(aid, 0)
        var = b.budget_paise - act
        # Income above its budget is good news, like Zoho's Budget vs Actuals; only spending can be over budget.
        income = (acc.kind if acc else '').lower() in ('income', 'revenue')
        over = not income and act > b.budget_paise
        status = (('Above target' if act >= b.budget_paise else 'Below target') if income
                  else ('Over budget' if over else 'On track'))
        items.append({
            'account_id': aid, 'code': acc.code if acc else '', 'name': acc.name if acc else '',
            'kind': acc.kind if acc else '',
            'budget_paise': b.budget_paise, 'actual_paise': act,
            'variance_paise': var, 'over_budget': over, 'status': status,
        })
    items.sort(key=lambda x: x['code'])
    return {
        'entity_id': entity_id, 'year_month': year_month, 'project_id': project_id,
        'rows': items,
        'total_budget_paise': sum(x['budget_paise'] for x in items),
        'total_actual_paise': sum(x['actual_paise'] for x in items),
    }
