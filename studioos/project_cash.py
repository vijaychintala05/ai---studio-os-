"""A project's cash: what came in, what went out, and what is still loose (BOOKS_PROJECTS_GAPS, Projects and Cash).

Read-only. Every figure comes from a reader Books already uses, so the project page, Books' project accounting and the
month-end check cannot disagree:
- cash in and paid out: `financial_statements.cash_flow_statement` for the project's company, filtered to the project;
- owed to suppliers: `operating_totals.project_supplier_totals`;
- supplier advances not yet set against a bill: `accounting_kernel.advance_remaining`;
- client advances not yet used on an invoice: `sales_receipts.advance_remaining`;
- staff claims not yet paid back: `staff_reimbursements.open_claims`.
Money is whole paise.
"""
from __future__ import annotations

from sqlalchemy import func, select

from .db import (
    FinanceExpense, FinancePettyCashAccount, FinanceReversal, FinanceSupplierAdvance, FinanceSupplierCashAdvance, GLAccount,
    GLJournal, GLLine, Project, SalesAdvance,
)


def _not_reversed(journal_col):
    return ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_col).exists()


def supplier_advances_open(db, project_id):
    """Advances paid to suppliers on this project and not yet set against a bill, bank and cash together."""
    from .accounting_kernel import advance_remaining

    total = 0
    for model, cash in ((FinanceSupplierAdvance, False), (FinanceSupplierCashAdvance, True)):
        for advance_id in db.scalars(select(model.id).where(model.project_id == project_id, model.journal_id.is_not(None))):
            total += max(0, advance_remaining(db, advance_id, cash=cash) or 0)
    return total


def client_advances_unused(db, project_id):
    from .sales_receipts import advance_remaining

    return sum(advance_remaining(db, advance_id)
               for advance_id in db.scalars(select(SalesAdvance.id).where(SalesAdvance.project_id == project_id)))


def petty_cash_spent(db, project_id):
    """Expenses on this project paid from someone's petty cash (posted, not reversed)."""
    return int(db.scalar(select(func.coalesce(func.sum(FinanceExpense.amount_paise), 0))
                         .join(FinancePettyCashAccount, FinancePettyCashAccount.account_id == FinanceExpense.paid_through_id)
                         .where(FinanceExpense.project_id == project_id, FinanceExpense.journal_id.is_not(None),
                                _not_reversed(FinanceExpense.journal_id))) or 0)


def staff_claims_unpaid(db, project_id):
    from .staff_reimbursements import open_claims

    claims = open_claims(db, project_id=project_id)
    return len(claims), sum(c['amount_paise'] for c in claims)


def project_cash(db, project: Project) -> dict:
    """The cash view of one project. A project with no company has no ledger, so its cash in and out are zero."""
    from .financial_statements import cash_flow_statement
    from .operating_totals import project_supplier_totals

    flow = (cash_flow_statement(db, project.company_id, project_id=project.id) if project.company_id
            else {'inflow_paise': 0, 'outflow_paise': 0, 'net_cash_change_paise': 0})
    _, owed_to_suppliers = project_supplier_totals(db, project.id)
    claims, claims_paise = staff_claims_unpaid(db, project.id)
    return {
        'cash_in_paise': flow['inflow_paise'],
        'paid_out_paise': flow['outflow_paise'],
        'cash_position_paise': flow['net_cash_change_paise'],
        'owed_to_suppliers_paise': max(0, owed_to_suppliers),
        'supplier_advances_open_paise': supplier_advances_open(db, project.id),
        'client_advances_unused_paise': client_advances_unused(db, project.id),
        'petty_cash_spent_paise': petty_cash_spent(db, project.id),
        'staff_claims_unpaid': claims,
        'staff_claims_unpaid_paise': claims_paise,
    }


def loose_cash(cash: dict) -> list[str]:
    """Plain lines for what a month-end should settle on a project. Empty when nothing is loose."""
    from .money_format import inr

    out = []
    if cash['supplier_advances_open_paise']:
        out.append(f"{inr(cash['supplier_advances_open_paise'])} advanced to suppliers, not yet set against a bill")
    if cash['staff_claims_unpaid']:
        out.append(f"{cash['staff_claims_unpaid']} staff claim(s) not paid back, {inr(cash['staff_claims_unpaid_paise'])}")
    if cash['client_advances_unused_paise']:
        out.append(f"{inr(cash['client_advances_unused_paise'])} client advance not yet used on an invoice")
    return out


def spending_without_project(db, entity_id, *, date_to=None, limit=20):
    """Posted expense lines paid from bank or cash with no project: they belong to no project until someone checks them.
    Office costs are allowed to have no project, so this is a list to review, not an error."""
    paid_from_cash = (select(GLLine.journal_id).join(GLAccount, GLAccount.id == GLLine.account_id)
                      .where(GLAccount.kind.in_(('bank', 'cash')), GLLine.side == 'credit'))
    query = (select(GLJournal.id, GLJournal.entry_date, GLJournal.source_event, GLAccount.name, GLLine.amount_paise)
             .join(GLLine, GLLine.journal_id == GLJournal.id).join(GLAccount, GLAccount.id == GLLine.account_id)
             .where(GLJournal.entity_id == entity_id, GLJournal.status == 'posted', GLAccount.kind == 'expense',
                    GLLine.side == 'debit', GLLine.project_id.is_(None), GLJournal.id.in_(paid_from_cash),
                    _not_reversed(GLJournal.id),
                    ~select(FinanceReversal.id).where(FinanceReversal.reversal_journal_id == GLJournal.id).exists())
             .order_by(GLJournal.id.desc()))
    if date_to:
        query = query.where(GLJournal.entry_date <= date_to)
    rows = db.execute(query).all()
    return {'count': len(rows), 'total_paise': sum(r.amount_paise for r in rows),
            'items': [{'journal_id': r.id, 'date': r.entry_date, 'account': r.name, 'amount_paise': r.amount_paise,
                       'source_event': r.source_event} for r in rows[:limit]]}
