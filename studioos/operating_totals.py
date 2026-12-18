"""Read-only project expense and commitment totals in exact paise."""
from collections import defaultdict

from sqlalchemy import String, case, cast, func, select

from .db import (
    AccountingPolicy, FinanceDirectBill, FinanceDirectBillLine, FinanceDirectBillPayment,
    FinancePurchaseOrder, FinanceReversal,
    GLAccount, GLJournal, GLLine,
)

MIGRATED_EXPENSE_EVENT = 'LEGACY_EXPENSE_MIGRATED'
_NET_DEBIT = case((GLLine.side == 'debit', GLLine.amount_paise), else_=-GLLine.amount_paise)


def amounts(posted: int, commitments: int, staff_time: int = 0):
    """Owner decision (BOOKS_PROJECTS_GAPS E3): approved staff time is a project cost on every screen.
    `actual_paise` is posted Books cost plus approved staff time; both parts are given too."""
    actual = posted + staff_time
    known = actual + commitments
    return {'actual': round(actual / 100, 2), 'commitments': round(commitments / 100, 2),
            'known_costs': round(known / 100, 2), 'actual_paise': actual, 'posted_paise': posted,
            'staff_time_paise': staff_time,
            'commitments_paise': commitments, 'known_costs_paise': known, 'basis': 'posted_books'}


def staff_time_totals(db, project_id=None, *, company_id=None, date_from=None, date_to=None):
    """The one reader of staff time cost: approved time entries on a project's tasks, at the rate kept on each entry.
    Dates are inclusive work dates, the same as the Books reports."""
    from .db import Project, Task
    from .time_models import TimeEntry

    query = (select(Task.project_id, func.sum(TimeEntry.cost_paise)).join(Task, Task.id == TimeEntry.task_id)
             .where(TimeEntry.status == 'approved', TimeEntry.cost_paise.is_not(None), Task.project_id.is_not(None))
             .group_by(Task.project_id))
    if project_id is not None:
        query = query.where(Task.project_id == project_id)
    if company_id is not None:
        query = query.join(Project, Project.id == Task.project_id).where(Project.company_id == company_id)
    if date_from:
        query = query.where(TimeEntry.work_date >= date_from)
    if date_to:
        query = query.where(TimeEntry.work_date <= date_to)
    return {pid: int(total or 0) for pid, total in db.execute(query)}


def _posted_expenses(*columns):
    return (select(*columns).select_from(GLLine)
            .join(GLJournal, GLJournal.id == GLLine.journal_id)
            .join(GLAccount, GLAccount.id == GLLine.account_id)
            .where(GLJournal.status == 'posted', GLAccount.kind == 'expense'))


def monthly_expense_totals(db, today):
    """One grouped query for the last twelve calendar months through today."""
    months = []
    for offset in range(11, -1, -1):
        year, month = divmod(today.year * 12 + today.month - 1 - offset, 12)
        months.append(f'{year:04d}-{month + 1:02d}')
    day = func.coalesce(GLJournal.entry_date, cast(func.date(GLJournal.posted_at), String))
    period = func.substr(day, 1, 7)
    # Group by the labelled expression so PostgreSQL reuses the SELECT parameters.
    query = (_posted_expenses(GLJournal.entity_id, period.label('expense_month'), func.sum(_NET_DEBIT))
             .where(day >= months[0] + '-01', day <= today.isoformat())
             .group_by(GLJournal.entity_id, 'expense_month'))
    totals = {(entity, month): int(value) for entity, month, value in db.execute(query)}
    return months, totals


def company_expense_totals(db):
    """Net posted expense debits by company, including reversing credits."""
    query = _posted_expenses(GLJournal.entity_id, func.sum(_NET_DEBIT)).group_by(GLJournal.entity_id)
    return {entity_id: int(total) for entity_id, total in db.execute(query)}


def _posted_expense_totals(db, project_id):
    query = _posted_expenses(GLLine.project_id, func.sum(_NET_DEBIT)).group_by(GLLine.project_id)
    if project_id is not None:
        query = query.where(GLLine.project_id == project_id)
    return {pid: int(total) for pid, total in db.execute(query)}


def project_expense(db, project_id):
    """Posted Books cost only. Screens that show a project's cost use `portfolio_totals`, which adds staff time."""
    return _posted_expense_totals(db, project_id).get(project_id, 0), 'posted_books'


def period_expense(db, start, end, project_ids=None):
    """Net posted expense accounts for [start, end), using the journal date."""
    day = func.coalesce(GLJournal.entry_date, cast(func.date(GLJournal.posted_at), String))
    query = _posted_expenses(func.sum(_NET_DEBIT)).where(day >= start, day < end)
    if project_ids is not None:
        query = query.where(GLLine.project_id.in_(project_ids))
    return int(db.scalar(query) or 0)


def project_supplier_totals(db, project_id):
    """Return posted supplier outflow and AP, including bills wholly assigned to this project."""
    from .accounting_kernel import SUPPLIER_CASH_ADVANCE_EVENT, SUPPLIER_CASH_PAYMENT_EVENT
    from .expense_entry import EXPENSE_EVENT

    posted = (select(func.sum(GLLine.amount_paise)).select_from(GLLine)
              .join(GLJournal, GLJournal.id == GLLine.journal_id)
              .join(GLAccount, GLAccount.id == GLLine.account_id)
              .where(GLJournal.status == 'posted', GLLine.side == 'credit', GLAccount.kind.in_(('bank', 'cash')),
                     GLJournal.id.not_in(select(FinanceReversal.original_journal_id)), GLLine.project_id == project_id))
    paid = db.scalar(posted.where(
        GLJournal.source_event.in_((EXPENSE_EVENT, 'SUPPLIER_PAYMENT_POSTED', SUPPLIER_CASH_PAYMENT_EVENT,
                                   'SUPPLIER_ADVANCE_PAID', SUPPLIER_CASH_ADVANCE_EVENT))
        | ((GLJournal.source_event == 'TEXT_ENTRY_POSTED') & GLLine.supplier_id.is_not(None))
    )) or 0
    payable = db.scalar(select(func.sum(-_NET_DEBIT)).select_from(GLLine)
                        .join(GLJournal, GLJournal.id == GLLine.journal_id)
                        .join(AccountingPolicy, AccountingPolicy.payable_account_id == GLLine.account_id)
                        .where(GLJournal.status == 'posted', GLLine.project_id == project_id)) or 0

    lines = select(FinanceDirectBillLine.id).where(FinanceDirectBillLine.bill_id == FinanceDirectBill.id)
    direct = (select(FinanceDirectBill.id, FinanceDirectBill.amount_paise)
              .join(GLJournal, GLJournal.id == FinanceDirectBill.journal_id)
              .where(GLJournal.status == 'posted', GLJournal.id.not_in(select(FinanceReversal.original_journal_id)),
                     lines.where(FinanceDirectBillLine.project_id == project_id).exists(),
                     ~lines.where(FinanceDirectBillLine.project_id.is_distinct_from(project_id)).exists())
              .subquery())
    bill_total = db.scalar(select(func.sum(direct.c.amount_paise))) or 0
    paid_direct = db.scalar(select(func.sum(FinanceDirectBillPayment.amount_paise))
                           .join(direct, direct.c.id == FinanceDirectBillPayment.bill_id)
                           .join(GLJournal, GLJournal.id == FinanceDirectBillPayment.journal_id)
                           .where(GLJournal.status == 'posted', GLJournal.id.not_in(select(FinanceReversal.original_journal_id)))) or 0
    return int(paid + paid_direct), int(payable + bill_total - paid_direct)


def migration_totals(db, project_id=None):
    """Posted amounts for historical migration records, used by the archived preview."""
    reversed_row = select(FinanceReversal.id).where(FinanceReversal.original_journal_id == GLJournal.id).exists()
    migrated_amount = case((reversed_row, 0), else_=GLLine.amount_paise)
    query = _posted_expenses(GLLine.project_id, func.sum(migrated_amount)).where(
        GLJournal.source_event == MIGRATED_EXPENSE_EVENT, GLLine.side == 'debit',
    ).group_by(GLLine.project_id)
    if project_id is not None:
        query = query.where(GLLine.project_id == project_id)
    return {pid: int(total) for pid, total in db.execute(query)}


def _outstanding_orders(db, project_id):
    """Approved orders still to bill. "Billed" is the one reader Books uses (`direct_bills.po_billed_paise`): old
    full-PO bills and direct bills made against the order both count, so a billed order is never counted twice."""
    from .direct_bills import po_billed_paise

    orders = select(FinancePurchaseOrder.id, FinancePurchaseOrder.project_id,
                    FinancePurchaseOrder.amount_paise).where(FinancePurchaseOrder.status == 'approved')
    if project_id is not None:
        orders = orders.where(FinancePurchaseOrder.project_id == project_id)
    totals = defaultdict(int)
    for po_id, pid, ordered in db.execute(orders):
        totals[pid] += max(0, ordered - po_billed_paise(db, po_id))
    return totals


def portfolio_totals(db, project_id=None):
    """Net posted expenses and approved orders with an amount still to bill."""
    posted = _posted_expense_totals(db, project_id)
    orders = _outstanding_orders(db, project_id)
    staff = staff_time_totals(db, project_id)
    projects = {pid: amounts(posted.get(pid, 0), orders.get(pid, 0), staff.get(pid, 0))
                for pid in posted.keys() | orders.keys() | staff.keys()}
    if project_id is not None:
        return projects, amounts(sum(posted.values()), sum(orders.values()), sum(staff.values()))
    # The firm-wide total is the ledger, the same as the Books P&L and the profitability report: each project carries its
    # staff time, and Office / Overhead gives the same amount back, because the salaries behind it are already posted
    # there. Adding staff time on top of every posted expense counted each salary twice.
    return projects, amounts(sum(posted.values()), sum(orders.values()), 0)
