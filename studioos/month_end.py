"""Month-end checklist: a read-only list of what to look at before a month is closed.

Nothing here changes a record. Each line says what was found and which screen to open. Only finance roles see it
(the same roles as Books). Money is whole paise.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .money_format import inr as _rs
from .db import (
    AccountingEntity, ApprovalTicket, ApprovalTicketItem, ClosedAccountingPeriod, FinanceBankReconciliation, FinanceBankStatementLine,
    FinanceBankUnreconcile, FinanceDirectBill, FinanceRecurringEntry, FinanceReversal, RegisteredBank, SalesInvoice,
)


def _month_end(year_month: str) -> str:
    y, m = int(year_month[:4]), int(year_month[5:7])
    nxt = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return (nxt.fromordinal(nxt.toordinal() - 1)).isoformat()


def month_checklist(db: Session, entity_id: int, year_month: str, today: str) -> dict:
    """Items: key, label, status ('ok' or 'attention' or 'info'), detail, view (a screen to open, or None)."""
    from .accounting_kernel import trial_balance
    from .direct_bills import direct_bill_outstanding
    from .sales_receipts import invoice_outstanding
    if db.get(AccountingEntity, entity_id) is None:
        raise ValueError('Company not found.')
    try:
        end = _month_end(year_month)
    except (ValueError, IndexError):
        raise ValueError('Month must look like 2026-11.')
    gone = set(db.scalars(select(FinanceReversal.original_journal_id)))
    items: list[dict] = []

    # Only requests that would change the books hold a month open: a site task waiting for approval does not.
    from .tickets import RETIRED_TRACKER_KINDS
    from .security import MONEY_ITEM_TYPES
    waiting = select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id == ApprovalTicket.id, ApprovalTicketItem.status == 'pending',
                                                  ApprovalTicketItem.item_type.in_(set(MONEY_ITEM_TYPES) - RETIRED_TRACKER_KINDS)).exists()
    pending = db.scalar(select(func.count()).select_from(ApprovalTicket).where(ApprovalTicket.status.notin_(('committed', 'reversed')), waiting)) or 0
    items.append({'key': 'open_requests', 'label': 'Money requests waiting for approval', 'status': 'attention' if pending else 'ok',
                  'detail': f'{pending} waiting.' if pending else 'None waiting.', 'view': 'tickets'})

    banks = list(db.scalars(select(RegisteredBank).where(RegisteredBank.entity_id == entity_id)))
    from .bank_matching import settled_line_ids
    matched = settled_line_ids(db)
    unmatched = 0
    for bank in banks:
        for line in db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == bank.id,
                                                                      FinanceBankStatementLine.booking_date <= end)):
            if line.id not in matched:
                unmatched += 1
    # The same count Period close shows, so the two screens cannot disagree about whether the bank is done.
    from .books_routes import unmatched_payment_totals
    loose_payments = unmatched_payment_totals(db, entity_id)['count']
    has_statement = db.scalar(select(FinanceBankStatementLine.id).where(FinanceBankStatementLine.bank_id.in_([b.id for b in banks]),
                                                                        FinanceBankStatementLine.booking_date <= end).limit(1)) is not None
    words = [f'{unmatched} statement line{"" if unmatched == 1 else "s"} to match' if unmatched else '',
             f'{loose_payments} payment{"" if loose_payments == 1 else "s"} in the books not matched to the bank' if loose_payments else '',
             'no bank statement has been imported' if banks and not has_statement else '']
    said = '; '.join(w for w in words if w)
    items.append({'key': 'bank_lines', 'label': 'Bank matched to the books', 'status': 'attention' if said else 'ok',
                  'detail': said[:1].upper() + said[1:] + '.' if said else 'Everything is matched.', 'view': 'bankfeed'})

    from .retention import position, terms
    late_inv, late_total = 0, 0
    past = list(db.scalars(select(SalesInvoice).where(SalesInvoice.entity_id == entity_id, SalesInvoice.due_date < today)))
    kept = terms(db, 'sales_invoice', past)
    for inv in past:
        if inv.journal_id in gone:
            continue
        now = position(invoice_outstanding(db, inv.id), kept.get(inv.id), inv.due_date, today)   # retention waits for its own day
        owed = now['due_paise'] if now['due_date'] < today else 0
        if owed > 0:
            late_inv += 1
            late_total += owed
    items.append({'key': 'overdue_invoices', 'label': 'Client invoices past their due date', 'status': 'attention' if late_inv else 'ok',
                  'detail': f'{late_inv} overdue, {_rs(late_total)} still owed.' if late_inv else 'None overdue.', 'view': 'sales'})

    late_bills, bills_total = 0, 0
    past = list(db.scalars(select(FinanceDirectBill).where(FinanceDirectBill.entity_id == entity_id, FinanceDirectBill.due_date < today,
                                                           FinanceDirectBill.journal_id.is_not(None))))
    kept = terms(db, 'finance_direct_bill', past)
    for bill in past:
        now = position(direct_bill_outstanding(db, bill.id), kept.get(bill.id), bill.due_date, today)
        owed = now['due_paise'] if now['due_date'] < today else 0
        if owed > 0:
            late_bills += 1
            bills_total += owed
    # Older bills against a whole purchase order are on the Books bills list too (books_routes), so they count here.
    from .accounting_kernel import outstanding as po_bill_outstanding
    from .db import FinanceSupplierBill
    for bill in db.scalars(select(FinanceSupplierBill).where(FinanceSupplierBill.entity_id == entity_id,
                                                             FinanceSupplierBill.due_date < today,
                                                             FinanceSupplierBill.journal_id.is_not(None))):
        owed = po_bill_outstanding(db, bill.id) or 0
        if owed > 0:
            late_bills += 1
            bills_total += owed
    items.append({'key': 'overdue_bills', 'label': 'Supplier bills past their due date', 'status': 'attention' if late_bills else 'ok',
                  'detail': f'{late_bills} overdue, {_rs(bills_total)} to pay.' if late_bills else 'None overdue.', 'view': 'books'})

    from .books_routes import due_period
    from .books_extras import recurring_entry_stopped
    templates = db.scalars(select(FinanceRecurringEntry).where(FinanceRecurringEntry.entity_id == entity_id,
                                                              FinanceRecurringEntry.active.is_(True),
                                                              ~recurring_entry_stopped())).all()
    due_templates = sum(1 for t in templates if due_period(db, t) <= end)   # a period already drafted is not due again
    items.append({'key': 'recurring_due', 'label': 'Recurring entries due this month', 'status': 'attention' if due_templates else 'ok',
                  'detail': f"{due_templates} repeating {'entry is' if due_templates == 1 else 'entries are'} due; each makes a draft for approval." if due_templates else 'None due.', 'view': 'books'})

    # Projects and Cash (BOOKS_PROJECTS_GAPS): spending with no project, and loose cash left on a project.
    from .db import Project
    from .project_cash import loose_cash, project_cash, spending_without_project

    untagged = spending_without_project(db, entity_id, date_to=end)
    items.append({'key': 'spending_without_project', 'label': 'Bank and cash spending with no project',
                  'status': 'attention' if untagged['count'] else 'ok',
                  'detail': (f"{untagged['count']} payment line{'' if untagged['count'] == 1 else 's'}, {_rs(untagged['total_paise'])}. Office costs can stay without a "
                             'project; check the rest.') if untagged['count'] else 'Every bank and cash expense names a project.',
                  'view': 'ledger'})
    loose = []
    for project in db.scalars(select(Project).where(Project.company_id == entity_id, Project.deleted_at.is_(None))
                              .order_by(Project.name)):
        lines = loose_cash(project_cash(db, project))
        if lines:
            loose.append(f"{project.name}: {'; '.join(lines)}")
    items.append({'key': 'project_loose_cash', 'label': 'Loose cash on projects', 'status': 'attention' if loose else 'ok',
                  'detail': ' | '.join(loose[:5]) + (f' | and {len(loose) - 5} more' if len(loose) > 5 else '') if loose
                  else 'No unsettled advances or unpaid staff claims on any project.', 'view': 'projects'})

    tb = trial_balance(db, entity_id)
    balanced = tb['total_debit_paise'] == tb['total_credit_paise']
    items.append({'key': 'books_balance', 'label': 'Debits equal credits', 'status': 'ok' if balanced else 'attention',
                  'detail': 'The books balance.' if balanced else 'The books do not balance. Ask your accountant before closing.', 'view': 'ledger'})

    closed = db.scalar(select(ClosedAccountingPeriod.id).where(ClosedAccountingPeriod.entity_id == entity_id,
                                                              ClosedAccountingPeriod.year_month == year_month)) is not None
    from .approval_facts import month_words
    items.append({'key': 'month_locked', 'label': f'{month_words(year_month)} is {"closed" if closed else "still open"}', 'status': 'info',
                  'detail': 'Nothing more can be entered in it.' if closed else 'Close it once the lines above are done. The owner approves that.', 'view': 'periodclose'})
    return {'entity_id': entity_id, 'year_month': year_month, 'items': items,
            'attention': sum(1 for i in items if i['status'] == 'attention')}
