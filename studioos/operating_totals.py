"""Read-only project expense and commitment totals in exact paise."""
from collections import defaultdict

from sqlalchemy import String, case, cast, func, select

from .db import (
    AccountingPolicy, FinancePurchaseOrder, FinanceReversal,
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


def _not_rounding():
    """The few paise that round an invoice to whole rupees are not something the studio spent. They stay in the ledger and in
    profit and loss, but a project with no spending must not read "Spent so far -0.01"."""
    from .sales_invoices import ROUNDING_NAMES
    return ~((GLAccount.code == 'ROUNDING_OFF') | func.lower(func.trim(GLAccount.name)).in_(ROUNDING_NAMES))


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
             .where(day >= months[0] + '-01', day <= today.isoformat(), _not_rounding())
             .group_by(GLJournal.entity_id, 'expense_month'))
    totals = {(entity, month): int(value) for entity, month, value in db.execute(query)}
    return months, totals


def company_expense_totals(db):
    """Net posted expense debits by company, including reversing credits. Rounding is left out, as in the monthly totals beside it."""
    query = _posted_expenses(GLJournal.entity_id, func.sum(_NET_DEBIT)).where(_not_rounding()).group_by(GLJournal.entity_id)
    return {entity_id: int(total) for entity_id, total in db.execute(query)}


def _posted_expense_totals(db, project_id):
    query = _posted_expenses(GLLine.project_id, func.sum(_NET_DEBIT)).where(_not_rounding()).group_by(GLLine.project_id)
    if project_id is not None:
        query = query.where(GLLine.project_id == project_id)
    totals = {pid: int(total) for pid, total in db.execute(query)}
    # A bill that puts several projects on one account posts one line with no project: give each project its part.
    from .project_split import split_costs
    for cost in split_costs(db, GLAccount.kind == 'expense', project_id=project_id):
        for pid in cost.parts:
            if project_id is None or pid == project_id:
                totals[pid] = totals.get(pid, 0) + cost.net(pid)
        if project_id is None:
            totals[None] = totals.get(None, 0) - sum(cost.net(pid) for pid in cost.parts)
    return totals


def project_expense(db, project_id):
    """Posted Books cost only. Screens that show a project's cost use `portfolio_totals`, which adds staff time."""
    return _posted_expense_totals(db, project_id).get(project_id, 0), 'posted_books'


def period_expense(db, start, end, project_ids=None):
    """Net posted expense accounts for [start, end), using the journal date."""
    day = func.coalesce(GLJournal.entry_date, cast(func.date(GLJournal.posted_at), String))
    query = _posted_expenses(func.sum(_NET_DEBIT)).where(day >= start, day < end)
    if project_ids is None:
        return int(db.scalar(query) or 0)
    from .project_split import split_costs
    shared = split_costs(db, GLAccount.kind == 'expense', day >= start, day < end)
    return (int(db.scalar(query.where(GLLine.project_id.in_(project_ids))) or 0)
            + sum(cost.net(pid) for cost in shared for pid in cost.parts if pid in project_ids and pid is not None))


def project_supplier_totals(db, project_id):
    """(paid to suppliers, still owed to them) on this project. A bill shared between projects counts by each one's share."""
    from .accounting_kernel import SUPPLIER_CASH_ADVANCE_EVENT, SUPPLIER_CASH_PAYMENT_EVENT
    from .expense_entry import EXPENSE_EVENT
    from .project_split import project_bills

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
    # Payables posted with the project on them (order bills, typed entries). Direct bills are added from the bills
    # themselves, which already take off supplier credits, so the credit's own ledger line is left out here.
    payable = db.scalar(select(func.sum(-_NET_DEBIT)).select_from(GLLine)
                        .join(GLJournal, GLJournal.id == GLLine.journal_id)
                        .join(AccountingPolicy, AccountingPolicy.payable_account_id == GLLine.account_id)
                        .where(GLJournal.status == 'posted', GLLine.project_id == project_id,
                               GLJournal.source_event.not_in(('VENDOR_CREDIT_POSTED', 'VENDOR_CREDIT_REVERSED')))) or 0
    bills = project_bills(db, project_id)
    return int(paid) + bills['paid_paise'], int(payable) + bills['owed_paise']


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
