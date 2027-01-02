"""Books home and the Party page (App Flows map). Read-only views of what the books hold.
- Books home (owner and accounts): per company, what is owed to suppliers, how old the unpaid bills are, the bank accounts and their
  balances from the ledger, the months already closed and the supplier payments not yet matched to the bank statement.
- Party page: one vendor or client. Contact details for roles that may see contacts; amounts (bills, payments, what is owed) only for
  owner, accounts and manager. Architects see the contact and the projects only, site staff see nothing.
Bill ageing uses the ledger posting date. Older bills and payments may have an unknown document date. Money is whole paise."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import and_, case, func, or_, select, true
from sqlalchemy.orm import Session, aliased

from .access import visible_project_ids
from .accounting_kernel import BILL_DATE_FIELDS
from .books_details import DEFAULT_PAYMENT_TERMS_DAYS   # Net 30 for a new client or supplier
from .chart_rules import newer_mask, postable_clause
from .tax_engine import DEFAULT_GST_RATE_BPS   # the rate a new line starts at
from .db import (AccountingEntity, ApprovalTicket, ChatMessage, ChatSession, ClosedAccountingPeriod, Document,
                 FinanceAdvanceAllocation, FinanceBankReconciliation, FinanceCashAdvanceAllocation,
                 FinanceDirectBill, FinanceDirectBillAllocation, FinanceDirectBillLine, FinanceVendorCredit, FinanceDirectBillPayment, GLAccount,
                 FinancePurchaseOrder, FinanceReversal, FinanceSupplierAdvance, FinanceSupplierBill,
                 FinanceSupplierCashAdvance, FinanceSupplierCashPayment, FinanceSupplierPayment,
                 FinanceBankStatementLine, FinanceExpenseLine, GLJournal, GLLine, Party, Project, RegisteredBank, User)
from .deps import get_db
from .money_format import account_label, inr
from .operating_totals import company_expense_totals, monthly_expense_totals, portfolio_totals
from .project_budget import effective_budget_paise
from .project_links import CLIENT_KINDS
from .project_parties import contact_projects
from .roles import CHART_EDIT_ROLES, MONEY_READ_ROLES
from .security import FINANCE_WRITE, current_user, permit

router = APIRouter(prefix='/api/books', tags=['Books'])

from .roles import BOOKS_ROLES
from .roles import AMOUNT_ROLES
from .roles import CONTACT_ROLES
from .ageing import ageing_bucket, days_overdue, due_day, empty_ageing
from .books_extras import live_direct_bill_allocation, recurring_entry_running, recurring_entry_stopped, supplier_refunded


def _today():
    from . import universal_engine as u
    return u._today()


def bank_balance_rows(db):
    bank = RegisteredBank
    net = case((GLJournal.id.is_(None), 0), (GLLine.side == 'debit', GLLine.amount_paise),
               else_=-GLLine.amount_paise)
    query = (select(bank.entity_id, bank.id, bank.display_name, bank.masked_identifier,
                    func.coalesce(func.sum(net), 0).label('balance_paise'), bank.gl_account_id)
             .select_from(bank).outerjoin(GLLine, GLLine.account_id == bank.gl_account_id)
             .outerjoin(GLJournal, and_(GLJournal.id == GLLine.journal_id, GLJournal.entity_id == bank.entity_id,
                                        GLJournal.status == 'posted'))
             .group_by(bank.entity_id, bank.id, bank.display_name, bank.masked_identifier, bank.gl_account_id)
             .order_by(bank.entity_id, bank.id))
    return db.execute(query)


def cash_balance_rows(db):
    """Each cash account (cash on hand and petty cash) with its balance from posted journals, like bank_balance_rows."""
    net = case((GLJournal.id.is_(None), 0), (GLLine.side == 'debit', GLLine.amount_paise), else_=-GLLine.amount_paise)
    query = (select(GLAccount.entity_id, GLAccount.id, GLAccount.name, func.coalesce(func.sum(net), 0).label('balance_paise'))
             .select_from(GLAccount).outerjoin(GLLine, GLLine.account_id == GLAccount.id)
             .outerjoin(GLJournal, and_(GLJournal.id == GLLine.journal_id, GLJournal.entity_id == GLAccount.entity_id,
                                        GLJournal.status == 'posted'))
             .where(GLAccount.kind == 'cash')
             .group_by(GLAccount.entity_id, GLAccount.id, GLAccount.name).order_by(GLAccount.entity_id, GLAccount.id))
    return db.execute(query)


def _reversed(journal_id):
    return select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_id).exists()


def _matched(journal_id=FinanceSupplierPayment.journal_id):
    from .db import FinanceBankUnreconcile
    unmatched = select(FinanceBankUnreconcile.id).where(
        FinanceBankUnreconcile.reconciliation_id == FinanceBankReconciliation.id
    ).exists()
    from .db import FinanceBankMatchPart, FinanceBankUnmatch
    undone = select(FinanceBankUnmatch.id).where(FinanceBankUnmatch.match_id == FinanceBankMatchPart.match_id).exists()
    old = select(FinanceBankReconciliation.id).where(
        FinanceBankReconciliation.journal_id == journal_id,
        ~unmatched,
    ).exists()
    new = select(FinanceBankMatchPart.id).where(FinanceBankMatchPart.journal_id == journal_id, ~undone).exists()
    return old | new


def unmatched_payment_totals(db, entity_id=None):
    payment = FinanceSupplierPayment
    bills = select(payment.amount_paise.label('amount')).where(
        payment.journal_id.is_not(None), ~_reversed(payment.journal_id), ~_matched())
    direct_payment = FinanceDirectBillPayment
    direct = select(direct_payment.amount_paise.label('amount')).where(
        direct_payment.bank_id.is_not(None), direct_payment.journal_id.is_not(None),
        ~_reversed(direct_payment.journal_id), ~_matched(direct_payment.journal_id),
    )
    if entity_id is not None:
        bills = bills.join(FinanceSupplierBill).where(FinanceSupplierBill.entity_id == entity_id)
        direct = direct.join(FinanceDirectBill).where(FinanceDirectBill.entity_id == entity_id)
    combined = bills.union_all(direct).subquery()
    count, amount = db.execute(select(func.count(), func.coalesce(func.sum(combined.c.amount), 0))).one()
    return {'count': count, 'paise': int(amount)}


def has_bank_statement(db, entity_id) -> bool:
    """Whether a statement ever came in. Until then "0 to match" says nothing about the bank."""
    return db.scalar(select(FinanceBankStatementLine.id).join(RegisteredBank, RegisteredBank.id == FinanceBankStatementLine.bank_id)
                     .where(RegisteredBank.entity_id == entity_id).limit(1)) is not None


def _dated_by(as_of, journal_col, date_col=None):
    """SQL condition: the entry is dated on or before as_of. It uses the entry's own date where it has one, else its
    journal's entry date, else the day the journal was posted. Without as_of every entry counts."""
    if not as_of:
        return true()
    cutoff = datetime.combine(date.fromisoformat(as_of) + timedelta(days=1), time.min, tzinfo=timezone.utc)
    j = aliased(GLJournal)     # its own alias: the outer query may already join gl_journals
    jdate = select(j.id).where(j.id == journal_col, or_(
        j.entry_date <= as_of, and_(j.entry_date.is_(None), j.posted_at < cutoff))).exists()
    if date_col is None:
        return jdate
    return or_(date_col <= as_of, and_(date_col.is_(None), jdate))


def bill_rows(db, today, entity_id=None, supplier_id=None, allowed_projects=None, as_of=None):
    """Every bill with what has been paid and what is still owed, and how old it is. With as_of (YYYY-MM-DD), only bills
    dated on or before that day, less only the payments, advances and credits dated on or before it: what was owed then."""
    bill, payment, advance = FinanceSupplierBill, FinanceSupplierPayment, FinanceAdvanceAllocation
    def paid_from(model):
        return select(func.coalesce(func.sum(model.amount_paise), 0)).where(
            model.bill_id == bill.id, ~_reversed(model.journal_id),
            _dated_by(as_of, model.journal_id, getattr(model, 'payment_date', None)),
        ).scalar_subquery()

    paid = paid_from(payment) + paid_from(FinanceSupplierCashPayment)
    def allocated_from(model):
        return select(func.coalesce(func.sum(model.amount_paise), 0)).where(
            model.bill_id == bill.id, ~_reversed(model.journal_id), _dated_by(as_of, model.journal_id),
        ).scalar_subquery()

    allocated = allocated_from(advance) + allocated_from(FinanceCashAdvanceAllocation)
    stmt = select(bill, FinancePurchaseOrder.project_id, GLJournal.posted_at, paid, allocated,
                  _reversed(bill.journal_id)).join(FinancePurchaseOrder, FinancePurchaseOrder.id == bill.po_id).join(
        GLJournal, GLJournal.id == bill.journal_id
    ).where(GLJournal.status == 'posted', _dated_by(as_of, bill.journal_id, bill.bill_date)).order_by(bill.id)
    if entity_id is not None:
        stmt = stmt.where(FinanceSupplierBill.entity_id == entity_id)
    if supplier_id is not None:
        stmt = stmt.where(FinanceSupplierBill.supplier_id == supplier_id)
    if allowed_projects is not None:
        stmt = stmt.where(bill.po_id.in_(select(FinancePurchaseOrder.id).where(
            FinancePurchaseOrder.project_id.in_(allowed_projects))))
    out = []
    for b, project_id, posted_at, paid_paise, allocated_paise, reversed_bill in db.execute(stmt):
        owed = 0 if reversed_bill else b.amount_paise - int(paid_paise) - int(allocated_paise)
        age = _bill_age(today, b.bill_date, posted_at)
        late = days_overdue(today, due_day(b.due_date, b.bill_date or posted_at))
        out.append({'id': b.id, 'entity_id': b.entity_id, 'supplier_id': b.supplier_id, 'po_id': b.po_id, 'invoice_number': b.invoice_number,
                    'project_id': project_id, 'journal_id': b.journal_id, 'reversed': bool(reversed_bill),
                    **{field: getattr(b, field) for field in BILL_DATE_FIELDS},
                    'amount_paise': b.amount_paise, 'paid_paise': int(paid_paise), 'owed_paise': owed, 'age_days': age,
                    'days_overdue': late})
    # Include posted direct multi-line bills (M2-1) and their payments (M2-2).
    dpaid = select(func.coalesce(func.sum(FinanceDirectBillPayment.amount_paise), 0)).where(
        FinanceDirectBillPayment.bill_id == FinanceDirectBill.id,
        ~_reversed(FinanceDirectBillPayment.journal_id),
        _dated_by(as_of, FinanceDirectBillPayment.journal_id, FinanceDirectBillPayment.payment_date),
    ).scalar_subquery()
    # Supplier credits tied to the bill and advances or credits applied to it settle it too, exactly as
    # direct_bill_outstanding counts them (the payment and allocation checks use that function).
    dcredit = select(func.coalesce(func.sum(FinanceVendorCredit.total_paise), 0)).where(
        FinanceVendorCredit.bill_id == FinanceDirectBill.id, FinanceVendorCredit.journal_id.is_not(None),
        ~_reversed(FinanceVendorCredit.journal_id), *([FinanceVendorCredit.note_date <= as_of] if as_of else []),
    ).scalar_subquery()
    dalloc = select(func.coalesce(func.sum(FinanceDirectBillAllocation.amount_paise), 0)).where(
        FinanceDirectBillAllocation.bill_id == FinanceDirectBill.id, live_direct_bill_allocation(),
        *([FinanceDirectBillAllocation.allocation_date <= as_of] if as_of else []),
    ).scalar_subquery()
    dstmt = select(FinanceDirectBill, GLJournal.posted_at, dpaid, dcredit + dalloc,
                   _reversed(FinanceDirectBill.journal_id)).join(
        GLJournal, GLJournal.id == FinanceDirectBill.journal_id
    ).where(GLJournal.status == 'posted', *([FinanceDirectBill.bill_date <= as_of] if as_of else [])
            ).order_by(FinanceDirectBill.id)
    if entity_id is not None:
        dstmt = dstmt.where(FinanceDirectBill.entity_id == entity_id)
    if supplier_id is not None:
        dstmt = dstmt.where(FinanceDirectBill.supplier_id == supplier_id)
    if allowed_projects is not None:
        hidden_line = select(FinanceDirectBillLine.id).where(
            FinanceDirectBillLine.bill_id == FinanceDirectBill.id,
            or_(FinanceDirectBillLine.project_id.is_(None), FinanceDirectBillLine.project_id.not_in(allowed_projects)),
        ).exists()
        dstmt = dstmt.where(~hidden_line)
    drows = db.execute(dstmt).all()
    from .retention import ageing_parts, held, terms
    retention = terms(db, 'finance_direct_bill', [r[0] for r in drows])
    # A direct bill whose lines are all for one project carries that project, as a bill against a purchase order
    # does, so the due lists, notices and chat can name it. A bill split across projects (or with office lines) has none.
    line_projects = defaultdict(set)
    for bill_id, pid in db.execute(select(FinanceDirectBillLine.bill_id, FinanceDirectBillLine.project_id).where(
            FinanceDirectBillLine.bill_id.in_([r[0].id for r in drows] or [-1]))):
        line_projects[bill_id].add(pid)
    for b, posted_at, paid_paise, settled_paise, reversed_bill in drows:
        projects = line_projects.get(b.id, set())
        one_project = next(iter(projects)) if len(projects) == 1 else None
        owed = 0 if reversed_bill else max(0, b.amount_paise - int(paid_paise) - int(settled_paise))
        age = _bill_age(today, b.bill_date, posted_at)
        kept = held(owed, retention.get(b.id), today.isoformat())
        normal_due = due_day(b.due_date, b.bill_date or posted_at)
        late = days_overdue(today, normal_due) if owed > kept or not kept else 0
        out.append({'id': b.id, 'direct_bill': True, 'retention_held_paise': kept, 'retention_until': retention[b.id][1] if kept else '',
                    'ageing_parts': ageing_parts(owed, retention.get(b.id), today, normal_due), 'entity_id': b.entity_id, 'supplier_id': b.supplier_id,
                    'po_id': None, 'invoice_number': b.invoice_number, 'project_id': one_project,
                    'project_ids': sorted(p for p in projects if p),
                    'journal_id': b.journal_id, 'reversed': bool(reversed_bill),
                    **{field: getattr(b, field) for field in BILL_DATE_FIELDS},
                    'amount_paise': b.amount_paise, 'paid_paise': int(paid_paise), 'owed_paise': owed, 'age_days': age,
                    'days_overdue': late})
    return out


def _bill_age(today, bill_date, posted_at) -> int:
    """How many days old a bill is, counted from the bill's own date like Zoho Books, not from the day it was
    approved; a bill keyed in weeks late is as old as its date says. Falls back to the posting day."""
    try:
        start = date.fromisoformat(str(bill_date)[:10]) if bill_date else None
    except ValueError:
        start = None
    if start is None and posted_at:
        start = posted_at.date()
    return max(0, (today - start).days) if start else 0


def supplier_payment_rows(db, bills, limit, truncate=False):
    """Posted payments for already-visible bills, shared by the party page and chat."""
    bill_ids = [bill['id'] for bill in bills if not bill.get('direct_bill')]
    direct_ids = [bill['id'] for bill in bills if bill.get('direct_bill')]
    result = []
    for model, ids in ((FinanceSupplierPayment, bill_ids), (FinanceSupplierCashPayment, bill_ids),
                       (FinanceDirectBillPayment, direct_ids)):
        for start in range(0, len(ids), 900):
            statement = (select(model, AccountingEntity.name, _matched(model.journal_id))
                         .join(GLJournal, GLJournal.id == model.journal_id)
                         .join(AccountingEntity, AccountingEntity.id == GLJournal.entity_id)
                         .where(model.bill_id.in_(ids[start:start + 900]), GLJournal.status == 'posted',
                                ~_reversed(model.journal_id))
                         .order_by(model.journal_id.desc()).limit(limit if truncate else limit + 1 - len(result)))
            result.extend(db.execute(statement).all())
            if not truncate and len(result) > limit:
                raise ValueError('The lookup exceeds the record limit.')
            if truncate and len(result) > limit:
                result.sort(key=lambda row: row[0].journal_id, reverse=True)
                del result[limit:]
    result.sort(key=lambda row: row[0].journal_id, reverse=True)
    return result[:limit] if truncate else result


def _bill_ageing_parts(row):
    # Direct bills may have an approved retention due date. PO bills use their one due date.
    return row.get('ageing_parts', {ageing_bucket(row['days_overdue']): row['owed_paise']})


def ageing(rows):
    """Unpaid bill balances by how late they are against their due date."""
    out = empty_ageing()
    for r in rows:
        if r['owed_paise'] > 0:
            for key, amount in _bill_ageing_parts(r).items():
                out[key] += amount
    return out


def _available_supplier_credits(db, *filters, as_of=None):
    from .direct_bills import vendor_credit_remaining

    credit = FinanceVendorCredit
    stmt = select(credit).where(
        credit.journal_id.is_not(None), credit.bill_id.is_(None), ~_reversed(credit.journal_id), *filters,
    ).order_by(credit.note_date, credit.id)
    for row in db.scalars(stmt):
        remaining = vendor_credit_remaining(db, row.id, as_of=as_of)
        if remaining > 0:
            yield row, remaining


def ap_ageing(db, entity_id, today=None, as_of=None):
    """Payables ageing for one company: totals and one row per supplier, the twin of the receivables report. With as_of
    (YYYY-MM-DD), what was owed to each supplier on that day, aged from that day."""
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    if as_of:
        try:
            as_of = date.fromisoformat(as_of).isoformat() if len(as_of) == 10 else None
        except ValueError:
            as_of = None
        if not as_of:
            raise ValueError('As-of date must be YYYY-MM-DD.')
        today = date.fromisoformat(as_of)
    today = today or _today()
    rows = bill_rows(db, today, entity_id, as_of=as_of)
    by_supplier = {}
    for r in rows:
        if r['owed_paise'] <= 0:
            continue
        rec = by_supplier.setdefault(r['supplier_id'], {'supplier_id': r['supplier_id'], **empty_ageing(), 'total_paise': 0})
        for key, amount in _bill_ageing_parts(r).items():
            rec[key] += amount
        rec['total_paise'] += r['owed_paise']
    from .typed_entries import add_typed_owed
    ahead = add_typed_owed(db, entity_id, 'vendor', by_supplier, today,
                   lambda sid: {'supplier_id': sid, **empty_ageing(), 'total_paise': 0}, as_of=as_of)
    names = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_(list(by_supplier) or [-1])))}
    for sid, rec in by_supplier.items():
        rec['supplier_name'] = names.get(sid) or f'Supplier #{sid}'
    totals = {key: sum(rec[key] for rec in by_supplier.values()) for key in empty_ageing()}
    available_credit = sum(amount for _, amount in _available_supplier_credits(
        db, FinanceVendorCredit.entity_id == entity_id, as_of=as_of))
    return {'entity_id': entity_id, 'as_of': today.isoformat(), 'ageing': totals,
            'available_supplier_credit_paise': available_credit, 'paid_ahead_paise': ahead,
            'total_payable_paise': sum(totals.values()),
            'by_supplier': sorted(by_supplier.values(), key=lambda x: -x['total_paise'])}


@router.get('/home')
def books_home(user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    today = _today()
    expenses = company_expense_totals(db)
    months, monthly = monthly_expense_totals(db, today)
    totals, _ = portfolio_totals(db)
    projects = defaultdict(list)
    allowed = visible_project_ids(db, user)          # the same project rule as every other list (BOOKS_PROJECTS_GAPS C2)
    project_rows = select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name)
    if allowed is not None:
        project_rows = project_rows.where(Project.id.in_(allowed or [-1]))
    for project in db.scalars(project_rows):
        projects[project.company_id].append({
            'id': project.id, 'name': project.name, 'budget_paise': effective_budget_paise(project) or 0,
            'budget_undecided': effective_budget_paise(project) is None,
            'cost_to_date_paise': totals.get(project.id, {}).get('actual_paise', 0),
        })
    banks = defaultdict(list)
    for entity_id, bank_id, name, masked, balance, gl_account_id in bank_balance_rows(db):
        # gl_account_id lets the bank feed open a client payment with this bank already chosen as Received into.
        banks[entity_id].append({'id': bank_id, 'name': name, 'masked': newer_mask(db, gl_account_id) or masked, 'balance_paise': int(balance),
                                 'gl_account_id': gl_account_id})
    cash = defaultdict(list)
    for entity_id, account_id, name, balance in cash_balance_rows(db):
        cash[entity_id].append({'gl_account_id': account_id, 'name': name, 'balance_paise': int(balance)})
    from .sales_receipts import open_invoice_balances
    receivable = defaultdict(lambda: [0, 0])
    for inv, owed in open_invoice_balances(db):
        receivable[inv.entity_id][0] += owed
        receivable[inv.entity_id][1] += 1
    companies = []
    for ent in db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)):
        rows = bill_rows(db, today, ent.id)
        closed = db.scalars(select(ClosedAccountingPeriod.year_month).where(ClosedAccountingPeriod.entity_id == ent.id).order_by(ClosedAccountingPeriod.year_month.desc()).limit(6)).all()
        by_supplier = {}
        for r in rows:
            if r['owed_paise'] > 0:
                by_supplier[r['supplier_id']] = by_supplier.get(r['supplier_id'], 0) + r['owed_paise']
        names = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_(list(by_supplier) or [-1])))}
        available_credit = sum(amount for _, amount in _available_supplier_credits(
            db, FinanceVendorCredit.entity_id == ent.id))
        companies.append({'entity_id': ent.id, 'name': ent.name, 'payable_paise': sum(r['owed_paise'] for r in rows), 'open_bills': sum(1 for r in rows if r['owed_paise'] > 0),
                          'available_supplier_credit_paise': available_credit,
                          'receivable_paise': receivable[ent.id][0], 'open_invoices': receivable[ent.id][1],
                          'monthly_costs': [{'month': month, 'paise': monthly.get((ent.id, month), 0)} for month in months],
                          'posted_expense_paise': expenses.get(ent.id, 0), 'projects': projects[ent.id],
                          'ageing': ageing(rows), 'banks': banks[ent.id], 'cash': cash[ent.id], 'closed_months': list(closed),
                          'unmatched_payments': unmatched_payment_totals(db, ent.id), 'has_statement': has_bank_statement(db, ent.id),
                          'owed_by_supplier': sorted(({'party_id': k, 'name': names.get(k, ''), 'owed_paise': v} for k, v in by_supplier.items()), key=lambda x: -x['owed_paise'])[:10]})
    return {'date': today.isoformat(), 'companies': companies, 'projects_without_company': projects[None], 'note': 'Unpaid balances are aged from their due date.'}


def _check_period(date_from: str | None, date_to: str | None) -> None:
    for label, day in (('From', date_from), ('To', date_to)):
        if day:
            try:
                ok = len(day) == 10 and date.fromisoformat(day).isoformat() == day
            except ValueError:
                ok = False
            if not ok:
                raise HTTPException(422, f'The {label} date must be a real day written as YYYY-MM-DD, like 2026-11-30.')
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, 'The From date must be on or before the To date.')


@router.get('/parties/{party_id}')
def party_page(party_id: int, date_from: str | None = None, date_to: str | None = None,
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .direct_bills import po_billed_paise
    if user.role not in CONTACT_ROLES:
        raise HTTPException(404, 'Contact not found')
    _check_period(date_from, date_to)
    party = db.get(Party, party_id)
    allowed = visible_project_ids(db, user)
    if not party or party.deleted_at:
        raise HTTPException(404, 'Contact not found')
    today = _today()
    amounts = user.role in AMOUNT_ROLES
    projects = contact_projects(db, party.id, allowed, amounts=amounts)
    if allowed is not None and not projects:
        raise HTTPException(404, 'Contact not found')
    out = {'party': {'id': party.id, 'name': party.name, 'kind': party.kind, 'phone': party.phone, 'trade': party.trade,
                     'gstin': party.gstin, 'state_code': getattr(party, 'state_code', None), 'email': getattr(party, 'email', None),
                     'pan': getattr(party, 'pan', None), 'gst_treatment': getattr(party, 'gst_treatment', None),
                     'payment_terms_days': getattr(party, 'payment_terms_days', None),
                     'default_tds_section': getattr(party, 'default_tds_section', None),
                     'billing_address': getattr(party, 'billing_address', None),
                     'bank_ifsc': getattr(party, 'bank_ifsc', None),
                     'bank_masked_number': getattr(party, 'bank_masked_number', None)},
           'projects': projects, 'amounts': amounts}
    if user.role in FINANCE_WRITE:
        out['party']['shipping_address'] = party.shipping_address
        if party.kind == 'vendor':
            out['party']['bank_account_name'] = party.bank_account_name
    if user.role in AMOUNT_ROLES:
        if party.kind in CLIENT_KINDS:
            try:
                from .sales_receipts import customer_statement
                out['client_statement'] = customer_statement(db, party.id)
            except ValueError:
                out['client_statement'] = None
        rows = bill_rows(db, today, supplier_id=party_id, allowed_projects=allowed)
        if rows or party.kind not in CLIENT_KINDS or party.kind == 'both':
            from .supplier_account import supplier_account
            # The supplier's statement of account for the period asked for (all time when no dates are given).
            out['account'] = supplier_account(db, party_id, allowed_projects=allowed,
                                              date_from=date_from or None, date_to=date_to or None)
        from .expense_images import for_record, for_records

        public_bills = []
        for row in rows:
            bill = {key: row[key] for key in ('id', 'entity_id', 'invoice_number', 'amount_paise', 'paid_paise',
                                             'owed_paise', 'age_days', 'days_overdue', *BILL_DATE_FIELDS)}
            # Purchase-order bills and direct bills are numbered separately; the page needs to know which this is.
            bill['direct_bill'] = bool(row.get('direct_bill'))
            # A reversed bill shows owed 0; the page and statement must say Reversed, not read it as paid.
            bill['reversed'] = bool(row.get('reversed'))
            if row.get('direct_bill') and (receipts := for_record(db, 'direct_bill', row['id'])):
                bill['attachments'] = receipts
            public_bills.append(bill)
        payment_rows = supplier_payment_rows(db, rows, limit=20, truncate=True)
        pay = [(p, matched if not isinstance(p, FinanceSupplierCashPayment) else False,
                'cash' if isinstance(p, FinanceSupplierCashPayment)
                or (isinstance(p, FinanceDirectBillPayment) and not p.bank_id) else 'bank',
                'supplier_cash_payment' if isinstance(p, FinanceSupplierCashPayment) else
                'direct_bill_payment' if isinstance(p, FinanceDirectBillPayment) else 'supplier_payment')
               for p, _, matched in payment_rows]
        payment_receipts = for_records(db, [(kind, payment.id) for payment, _, _, kind in pay])
        # Unallocated supplier advances (bank + cash, M2-4). Part of an advance may be applied to a bill or, since
        # v87, refunded by the supplier; advance_remaining counts all of it, the same figure the posting checks use.
        from .accounting_kernel import advance_remaining
        unallocated = []
        for model, kind in ((FinanceSupplierAdvance, 'bank'), (FinanceSupplierCashAdvance, 'cash')):
            for adv in db.scalars(select(model).where(model.supplier_id == party_id, ~_reversed(model.journal_id))):
                if allowed is not None and adv.project_id not in allowed:
                    continue
                rem = int(advance_remaining(db, adv.id, cash=kind == 'cash') or 0)
                if rem > 0:
                    unallocated.append({'id': adv.id, 'kind': kind, 'reference': adv.payment_reference, 'entity_id': adv.entity_id,
                                        'payment_date': adv.payment_date, 'amount_paise': adv.amount_paise,
                                        'remaining_paise': rem})
        # Supplier credits (credit notes from the supplier). Without this list a credit that is not tied to a
        # bill could not be found or reversed anywhere in the app.
        from .direct_bills import vendor_credit_remaining
        credits = []
        for vc in db.scalars(select(FinanceVendorCredit).where(
                FinanceVendorCredit.supplier_id == party_id, FinanceVendorCredit.journal_id.is_not(None)
        ).order_by(FinanceVendorCredit.note_date.desc(), FinanceVendorCredit.id.desc())):
            if allowed is not None and vc.project_id not in allowed:
                continue
            is_reversed = bool(db.scalar(select(_reversed(vc.journal_id))))
            linked_bill = db.get(FinanceDirectBill, vc.bill_id) if vc.bill_id else None
            applied_to = sorted(set(db.scalars(select(FinanceDirectBill.invoice_number).join(
                FinanceDirectBillAllocation, FinanceDirectBillAllocation.bill_id == FinanceDirectBill.id).where(
                FinanceDirectBillAllocation.source_kind == 'vendor_credit',
                FinanceDirectBillAllocation.source_id == vc.id, live_direct_bill_allocation())).all()))
            blocked = ''
            if is_reversed:
                blocked = 'Already reversed.'
            elif applied_to:
                blocked = 'Used against bill ' + ', '.join(applied_to) + '. Undo that on the bill first.'
            elif supplier_refunded(db, 'vendor_credit', vc.id):
                blocked = 'The supplier refunded part of it. Undo the refund first.'
            credits.append({'id': vc.id, 'note_number': vc.note_number, 'note_date': vc.note_date, 'entity_id': vc.entity_id,
                            'total_paise': vc.total_paise, 'reason': vc.reason,
                            'bill_number': linked_bill.invoice_number if linked_bill else None,
                            'applied_to': applied_to,
                            'unused_paise': 0 if is_reversed or vc.bill_id else vendor_credit_remaining(db, vc.id),
                            'reversed': is_reversed, 'can_reverse': not blocked, 'blocked_reason': blocked})
        # v87: money the supplier paid back out of an advance or an unused credit, newest first. Each can be undone
        # until it is matched on a bank statement.
        from .accounting_kernel import _reconciled
        from .db import FinanceSupplierRefund
        from .paid_through import list_accounts
        refunds = []
        for rf in db.scalars(select(FinanceSupplierRefund).where(
                FinanceSupplierRefund.supplier_id == party_id, FinanceSupplierRefund.journal_id.is_not(None),
                ~_reversed(FinanceSupplierRefund.journal_id))
                .order_by(FinanceSupplierRefund.refund_date.desc(), FinanceSupplierRefund.id.desc())):
            if allowed is not None and rf.project_id is not None and rf.project_id not in allowed:
                continue
            refunds.append({'id': rf.id, 'source_kind': rf.source_kind, 'source_id': rf.source_id,
                            'refund_date': rf.refund_date, 'reference': rf.reference, 'amount_paise': rf.amount_paise,
                            'can_undo': not _reconciled(db, rf.journal_id)})
        # The bank and cash accounts a refund can come into, for each company this supplier has open money with.
        refund_entities = {x['entity_id'] for x in (*unallocated, *credits)}
        refund_accounts = {str(ent): [{'id': a['id'], 'name': a['name']} for a in list_accounts(db, ent, user)
                                      if a.get('kind') in ('bank', 'cash')] for ent in sorted(refund_entities)}
        orders = db.scalars(select(FinancePurchaseOrder).where(
            FinancePurchaseOrder.supplier_id == party_id,
            FinancePurchaseOrder.project_id.in_([project['id'] for project in projects]),
        ).order_by(FinancePurchaseOrder.id.desc()).limit(10)).all()
        out.update({'bills': public_bills,
                    'payments': [{'id': p.id, 'bill_id': p.bill_id, 'amount_paise': p.amount_paise, 'reference': p.payment_reference, 'payment_date': p.payment_date, 'matched': matched, 'kind': kind,
                                  'direct': isinstance(p, FinanceDirectBillPayment),
                                  # Direct, bank and cash payments are numbered separately: the PDF links need the kind.
                                  'pdf_kind': PAYMENT_PDF_KIND[record_kind],
                                  'attachments': payment_receipts.get((record_kind, p.id), [])}
                                 for p, matched, kind, record_kind in pay],
                    'unallocated_advances': unallocated,
                    'today': _today().isoformat(),
                    'credits': credits,
                    'available_supplier_credit_paise': sum(credit['unused_paise'] for credit in credits),
                    'supplier_refunds': refunds,
                    'refund_accounts': refund_accounts,
                    'unallocated_advance_paise': sum(a['remaining_paise'] for a in unallocated),
                    'owed_paise': sum(r['owed_paise'] for r in rows),
                    'ageing': ageing(rows), 'orders': [{'id': p.id, 'po_number': p.po_number, 'amount_paise': p.amount_paise,
                                'billed_paise': po_billed_paise(db, p.id), 'project': next((x['name'] for x in projects if x['id'] == p.project_id), '')}
                               for p in reversed(orders)]})
    return out


class DirectBillLineIn(BaseModel):
    account_id: int
    project_id: int | None = None
    description: str = Field(default='', max_length=250)
    amount_paise: int
    tax_rate_bps: int = Field(default=0, ge=0, le=2800)
    quantity: int | float | str | None = None      # v101: up to three decimals, like 2.5 sqft
    unit_rate_paise: int | None = None
    item_id: int | None = None                    # v101: an item from the item and material list


class DirectBillIn(BaseModel):
    entity_id: int
    supplier_id: int
    invoice_number: str = Field(min_length=1, max_length=120)
    bill_date: str = Field(min_length=10, max_length=10)
    due_date: str = Field(min_length=10, max_length=10)
    payment_terms_days: int = Field(ge=0, le=365)
    amount_paise: int
    lines: list[DirectBillLineIn] = Field(min_length=1, max_length=50)
    supply_type: str = Field(default='intra', max_length=10)
    rcm_kind: str = Field(default='', max_length=30)
    tds_section: str = Field(default='', max_length=16)
    tds_paise: int = Field(default=0, ge=0)
    tds_account_id: int | None = None
    cgst_account_id: int | None = None
    sgst_account_id: int | None = None
    igst_account_id: int | None = None
    po_id: int | None = None
    retention_paise: int | None = Field(default=None, gt=0)      # held back from a contractor until a later day
    retention_due_date: str | None = Field(default=None, max_length=10)
    note: str = Field(default='', max_length=500)
    attachment_id: int | None = None
    receipt_ids: list[StrictInt] = Field(default_factory=list, max_length=5)
    request_key: str | None = Field(default=None, max_length=120)


@router.get('/suppliers/{supplier_id}/gst-treatment')
def supplier_gst_treatment(supplier_id: int, date: str | None = None, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """How GST is treated for this supplier on a bill dated ``date``: whether it may charge GST and whether reverse charge can apply."""
    from .gst_treatment import supplier_treatment
    try:
        return supplier_treatment(db, supplier_id, date)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.get('/bill-options')
def bill_options(user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Options for the New supplier bill form: companies, vendors, expense/asset/inventory accounts, POs, projects, and recent files."""
    from .direct_bills import ALLOWED_BILL_LINE_KINDS, po_billed_paise
    allowed = visible_project_ids(db, user)
    from .expense_lines import company_state
    # state_code lets the form pick CGST + SGST or IGST from the supplier's GSTIN, as the server checks.
    from .purchase_path import current, refusal
    def refused(entity_id):
        path = current(db, entity_id)
        return refusal(path['path'], path['how'], 'bills')
    companies = [{'id': e.id, 'name': e.name, 'state_code': company_state(db, e.id), 'bills_refused': refused(e.id)}
                 for e in db.scalars(select(AccountingEntity).order_by(AccountingEntity.id))]
    vendors = [{'id': p.id, 'name': p.name, 'gstin': p.gstin, 'pan': p.pan,
                'gst_treatment': p.gst_treatment, 'state_code': p.state_code,
                'payment_terms_days': p.payment_terms_days, 'default_tds_section': p.default_tds_section}
               for p in db.scalars(select(Party).where(Party.kind == 'vendor', Party.deleted_at.is_(None)).order_by(Party.name))]
    accounts = [{'id': a.id, 'entity_id': a.entity_id, 'code': a.code, 'name': a.name, 'kind': a.kind}
                for a in db.scalars(select(GLAccount).where(
                    GLAccount.kind.in_(ALLOWED_BILL_LINE_KINDS), postable_clause()
                ).order_by(GLAccount.code))]
    proj_stmt = select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name)
    if allowed is not None:
        proj_stmt = proj_stmt.where(Project.id.in_(allowed or [-1]))
    projects = [{'id': p.id, 'name': p.name, 'company_id': p.company_id} for p in db.scalars(proj_stmt)]
    doc_stmt = select(Document).order_by(Document.id.desc()).limit(50)
    docs = [{'id': d.id, 'name': d.name} for d in db.scalars(doc_stmt)
            if allowed is None or d.project_id is None or d.project_id in allowed]
    pos = []
    for po in db.scalars(select(FinancePurchaseOrder).where(FinancePurchaseOrder.status == 'approved').order_by(FinancePurchaseOrder.id.desc()).limit(100)):
        if allowed is not None and po.project_id not in allowed:
            continue
        rem = max(0, po.amount_paise - po_billed_paise(db, po.id))
        if rem > 0:
            pos.append({'id': po.id, 'entity_id': po.entity_id, 'supplier_id': po.supplier_id, 'project_id': po.project_id,
                        'po_number': po.po_number, 'amount_paise': po.amount_paise, 'remaining_paise': rem})
    from .item_list import UNITS, items as item_list
    from .purchase_orders import next_number
    numbers = db.scalars(select(FinancePurchaseOrder.po_number).order_by(FinancePurchaseOrder.id.desc())).all()
    return {'companies': companies, 'vendors': vendors, 'accounts': accounts, 'next_order_number': next_number(numbers),
            'projects': projects, 'documents': docs, 'purchase_orders': pos, 'items': item_list(db), 'units': list(UNITS),
            'today': _today().isoformat()}


@router.get('/items')
def list_items(user: User = Depends(permit(*MONEY_READ_ROLES)), db: Session = Depends(get_db)):
    """The firm's item and material list: one name and one unit per item, so every bill names it the same way."""
    from .item_list import UNITS, items as item_list
    return {'items': item_list(db), 'units': list(UNITS)}


@router.get('/items/{item_id}/costs')
def item_costs(item_id: int, user: User = Depends(permit(*MONEY_READ_ROLES)), db: Session = Depends(get_db)):
    """What one item cost on each project the reader can see, from posted supplier bills: quantity, amount, average rate."""
    from .item_list import costs_by_project
    try:
        return costs_by_project(db, item_id, visible_project_ids(db, user))
    except ValueError as e:
        raise HTTPException(404, str(e))


def pending_bill_number(db: Session, entity_id: int, supplier_id: int, number: str) -> str | None:
    """The number of a draft bill from this supplier still waiting for approval, read the way doc_numbers compares
    numbers, or None. Zoho warns about a repeated bill number as soon as it is typed, not when it is approved."""
    from .db import ApprovalTicketItem
    wanted = str(number or '').strip().lower()
    if not wanted:
        return None
    for d in db.scalars(select(ApprovalTicketItem.after_data).where(
            ApprovalTicketItem.status == 'pending', ApprovalTicketItem.item_type == 'finance_direct_bill')):
        if (isinstance(d, dict) and d.get('entity_id') == entity_id and d.get('supplier_id') == supplier_id
                and str(d.get('invoice_number') or '').strip().lower() == wanted):
            return str(d['invoice_number']).strip()
    return None


@router.post('/bills')
def create_bill_draft(v: DirectBillIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Submit a multi-line supplier bill as an approval ticket draft (never posts directly)."""
    from .main import _manual_draft
    payload = v.model_dump()
    for key in ('receipt_ids', 'retention_paise', 'retention_due_date'):
        if not payload.get(key):
            payload.pop(key, None)
    # A bill for a project's order is that project's cost, so a line that names no project takes the order's.
    order = db.get(FinancePurchaseOrder, payload['po_id']) if payload.get('po_id') else None
    if order is not None and order.project_id and not any(line.get('project_id') for line in payload['lines']):
        for line in payload['lines']:
            line['project_id'] = order.project_id
    request_key = payload.pop('request_key', None)
    from .main import _first_ticket_for, _form_session_id
    if not (request_key and _first_ticket_for(db, _form_session_id(user, 'finance_direct_bill', request_key))):
        waiting = pending_bill_number(db, payload['entity_id'], payload['supplier_id'], payload['invoice_number'])
        if waiting:
            raise HTTPException(422, f'Bill {waiting} from this supplier is already waiting for approval in the Inbox. '
                                     'Approve or reject that draft first.')
    try:
        return _manual_draft(db, user, 'finance_direct_bill', payload,
                             evidence='Supplier bill drafted in Books', request_key=request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class PaySelectedLineIn(BaseModel):
    kind: str = Field(pattern='^(po_bill|direct_bill)$')
    bill_id: int
    amount_paise: int


class PaySelectedIn(BaseModel):
    entity_id: int
    paid_through_id: int
    payment_date: str = Field(min_length=10, max_length=10)
    payment_reference: str = Field(min_length=1, max_length=120)
    items: list[PaySelectedLineIn] = Field(min_length=1, max_length=50)
    request_key: str | None = Field(default=None, max_length=120)


@router.get('/bills-due')
def bills_due(user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """M2-2: Unpaid supplier bills grouped into overdue, due this week, and due later."""
    from .paid_through import list_accounts
    from .bill_payment_drafts import payment_availability, pending_payment_totals
    today = _today()
    week_end = today + timedelta(days=7)
    rows = [r for r in bill_rows(db, today) if r['owed_paise'] > 0]
    pending = pending_payment_totals(db)
    vendor_ids = {r['supplier_id'] for r in rows}
    vnames = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_(list(vendor_ids) or [-1])))}
    credits_by_supplier = defaultdict(list)
    for credit, amount in _available_supplier_credits(db, FinanceVendorCredit.supplier_id.in_(vendor_ids)):
        if credit.note_date <= today.isoformat():
            credits_by_supplier[credit.entity_id, credit.supplier_id].append({
                'id': credit.id, 'note_number': credit.note_number,
                'note_date': credit.note_date, 'unused_paise': amount,
            })
    overdue, due_week, due_later = [], [], []
    for r in rows:
        item = {
            'kind': 'direct_bill' if r.get('direct_bill') else 'po_bill',
            'bill_id': r['id'], 'entity_id': r['entity_id'],
            'supplier_id': r['supplier_id'], 'supplier_name': vnames.get(r['supplier_id'], ''),
            'invoice_number': r['invoice_number'], 'bill_date': r['bill_date'], 'due_date': r['due_date'],
            'amount_paise': r['amount_paise'], 'paid_paise': r['paid_paise'], 'owed_paise': r['owed_paise'],
            'days_late': 0,
            'supplier_credits': credits_by_supplier[r['entity_id'], r['supplier_id']] if r.get('direct_bill') else [],
            **payment_availability(r, pending),
        }
        kept = r.get('retention_held_paise', 0)
        item.update(held_paise=kept, held_until=r.get('retention_until', ''), pay_now_paise=max(0, item['available_payment_paise'] - kept))
        due_str = r.get('due_date')
        if kept and r['owed_paise'] <= kept:
            due_str = item['due_date'] = item['held_until'] or due_str       # only the held-back part is left, due on its own day
        if due_str:
            due_d = date.fromisoformat(due_str)
            if due_d < today and r['owed_paise'] > r.get('retention_held_paise', 0):
                item['days_late'] = (today - due_d).days
                overdue.append(item)
            elif due_d <= week_end:
                due_week.append(item)
            else:
                due_later.append(item)
        else:
            due_later.append(item)
    overdue.sort(key=lambda x: -x['days_late'])
    due_week.sort(key=lambda x: x['due_date'] or '')
    due_later.sort(key=lambda x: x['due_date'] or '9999-12-31')
    paying = {}
    for ent in db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)):
        paying[ent.id] = [a for a in list_accounts(db, ent.id, user) if a.get('kind') in ('bank', 'cash')]
    return {'today': today.isoformat(), 'overdue': overdue, 'due_this_week': due_week,
            'due_later': due_later, 'paying_accounts': paying}


BILLS_PAGE_LIMIT = 2000


@router.get('/contacts')
def contacts_list(user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Suppliers and clients with what is owed to or by each, from the same figures as Bills and Invoices."""
    from .db import SalesInvoice
    from .sales_receipts import _invoice_owed_expr
    allowed = visible_project_ids(db, user)
    owed = defaultdict(int)
    for r in bill_rows(db, _today(), allowed_projects=allowed):
        owed['to', r['supplier_id']] += r['owed_paise']
    invoices = select(SalesInvoice.client_id, _invoice_owed_expr()).where(
        SalesInvoice.journal_id.is_not(None), ~_reversed(SalesInvoice.journal_id))
    if allowed is not None:
        invoices = invoices.where(SalesInvoice.project_id.in_(allowed))
    for client_id, due in db.execute(invoices):
        owed['by', client_id] += max(0, int(due or 0))
    rows = db.scalars(select(Party).where(Party.deleted_at.is_(None), Party.kind.in_(('vendor', *CLIENT_KINDS))).order_by(Party.name, Party.id))
    return {'contacts': [{'id': p.id, 'name': p.name, 'kind': p.kind, 'gstin': p.gstin or '', 'phone': p.phone or '', 'email': p.email or '',
                          'trade': p.trade or '', 'we_owe_paise': owed['to', p.id], 'owes_us_paise': owed['by', p.id]} for p in rows]}


def waiting_bills(db: Session, user) -> list[dict]:
    """Supplier bills sent for approval and not posted yet, so a bill just entered does not look as if it was lost."""
    from .direct_bills import bill_line_projects
    from .send_checks import waiting_items
    allowed = visible_project_ids(db, user)
    items = [i for i in waiting_items(db, 'finance_direct_bill') if isinstance(i.after_data, dict)]
    names = {p.id: p.name for p in db.scalars(select(Party).where(
        Party.id.in_({i.after_data.get('supplier_id') for i in items} - {None} or {-1})))}
    out = []
    for i in items:
        d = i.after_data
        if allowed is not None and not (bill_line_projects(d) & set(allowed)):
            continue
        out.append({'ticket_id': i.ticket_id, 'invoice_number': d.get('invoice_number') or '',
                    'supplier_name': names.get(d.get('supplier_id'), '')})
    return out


@router.get('/bills-list')
def bills_list(user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Every posted supplier bill, paid or not, newest first, with a plain status, like Zoho's Bills list.
    Bills due only shows what is still owed; this is where a paid or reversed bill can be found again."""
    today = _today()
    rows = bill_rows(db, today, allowed_projects=visible_project_ids(db, user))
    names = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_({r['supplier_id'] for r in rows} or {-1})))}
    companies = {e.id: e.name for e in db.scalars(select(AccountingEntity))}
    from .expense_list import pick
    projects = pick(db, Project, [i for r in rows for i in (r.get('project_ids') or [r['project_id']])])
    out = []
    for r in rows:
        on = [i for i in (r.get('project_ids') or [r['project_id']]) if i in projects]
        if r['reversed']:
            status = 'Reversed'
        elif r['owed_paise'] <= 0:
            status = 'Paid'
        elif r['days_overdue'] > 0:
            status = 'Overdue'
        elif r['owed_paise'] < r['amount_paise']:
            status = 'Partly paid'
        else:
            status = 'Open'
        out.append({'kind': 'direct_bill' if r.get('direct_bill') else 'po_bill', 'id': r['id'],
                    'supplier_id': r['supplier_id'], 'supplier_name': names.get(r['supplier_id'], ''),
                    'company': companies.get(r['entity_id'], ''), 'invoice_number': r['invoice_number'],
                    'bill_date': r.get('bill_date'), 'due_date': r.get('due_date'),
                    'amount_paise': r['amount_paise'], 'owed_paise': r['owed_paise'],
                    'project_ids': on, 'project': ', '.join(projects[i].name for i in on),
                    'days_overdue': r['days_overdue'], 'status': status})
    out.sort(key=lambda x: (x['bill_date'] or '', x['id']), reverse=True)
    counts = {}
    for x in out:
        counts[x['status']] = counts.get(x['status'], 0) + 1
    return {'today': today.isoformat(), 'bills': out[:BILLS_PAGE_LIMIT], 'counts': counts, 'total': len(out),
            'waiting': waiting_bills(db, user)}


@router.get('/orders-list')
def purchase_orders_list(user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Every approved purchase order, newest first, with what is billed and what is still to bill."""
    from .purchase_orders import orders_list
    return orders_list(db, user)


@router.get('/payments-made')
def payments_made(user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Every posted payment to a supplier, newest first, like Zoho's Payments Made list. Until now a payment could
    only be found on its supplier's own page. Reversed payments are left out, as on the supplier page."""
    today = _today()
    rows = bill_rows(db, today, allowed_projects=visible_project_ids(db, user))
    bills = {(bool(r.get('direct_bill')), r['id']): r for r in rows}
    names = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_({r['supplier_id'] for r in rows} or {-1})))}
    from .expense_list import pick
    projects = pick(db, Project, [i for r in rows for i in (r.get('project_ids') or [r['project_id']])])
    out = []
    for p, company, matched in supplier_payment_rows(db, rows, limit=BILLS_PAGE_LIMIT, truncate=True):
        direct = isinstance(p, FinanceDirectBillPayment)
        cash = isinstance(p, FinanceSupplierCashPayment)
        record_kind = ('supplier_cash_payment' if cash else 'direct_bill_payment' if direct else 'supplier_payment')
        bill = bills.get((direct, p.bill_id), {})
        on = [i for i in (bill.get('project_ids') or [bill.get('project_id')]) if i in projects]
        out.append({'project_ids': on, 'project': ', '.join(projects[i].name for i in on),
                    'id': p.id, 'bill_id': p.bill_id, 'bill_number': bill.get('invoice_number', ''),
                    'direct': direct, 'supplier_id': bill.get('supplier_id'),
                    'supplier_name': names.get(bill.get('supplier_id'), ''), 'company': company,
                    'amount_paise': p.amount_paise, 'reference': p.payment_reference,
                    'payment_date': p.payment_date,
                    'paid_through': 'Cash' if cash or (direct and not p.bank_id) else 'Bank',
                    'matched': bool(matched) and not cash, 'pdf_kind': PAYMENT_PDF_KIND[record_kind]})
    return {'today': today.isoformat(), 'payments': out, 'total_paise': sum(x['amount_paise'] for x in out)}


@router.post('/pay-selected')
def pay_selected_bills(v: PaySelectedIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-2: Create one multi-item approval ticket to pay selected supplier bills from one bank or cash source."""
    import json
    from .main import _form_session_id, _lock_ticket_changes
    from .tickets import add_proposal, validate_item
    seen = set()
    for ln in v.items:
        key = (ln.kind, ln.bill_id)
        if key in seen:
            raise HTTPException(422, 'Each bill can appear only once in a batch payment.')
        seen.add(key)
    base_key = (v.request_key or uuid.uuid4().hex)[:90]
    sid = f'pay-batch-{user.id}-{base_key}'
    if len(sid) > 70:
        sid = _form_session_id(user, 'bill-payment-batch', base_key)
    payload = json.dumps(v.model_dump(), sort_keys=True)
    _lock_ticket_changes(db)
    existing = db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id == sid))
    if existing:
        original = db.scalar(select(ChatMessage.content).where(ChatMessage.session_id == sid).order_by(ChatMessage.id).limit(1))
        if not original or original.rsplit('\n', 1)[-1] != payload:
            raise HTTPException(409, 'This request reference was already used for a different payment batch.')
        return {'ticket_id': existing.id, 'item_count': len(v.items),
                'total_paise': sum(i.amount_paise for i in v.items), 'state': 'pending', 'repeat': True}
    session = ChatSession(id=sid, user_id=user.id, pending=None)
    db.add(session)
    db.flush()
    source_msg = ChatMessage(session_id=sid, user_id=user.id, speaker='user',
                             content='Bulk supplier bill payment drafted in Books\n' + payload)
    db.add(source_msg)
    db.flush()
    ticket = None
    from .send_checks import ask, asked, low_account
    if len(v.items) > 1:      # one transfer, so ask about the whole sum once, not about each bill
        ask('finance_payment', low_account(db, {'paid_through_id': v.paid_through_id}, sum(ln.amount_paise for ln in v.items)))
        asked.set('')
    try:
        for idx, ln in enumerate(v.items, 1):
            item_type = 'finance_direct_bill_payment' if ln.kind == 'direct_bill' else 'finance_payment'
            if ln.kind == 'direct_bill':
                bill = db.get(FinanceDirectBill, ln.bill_id)
            else:
                bill = db.get(FinanceSupplierBill, ln.bill_id)
            if bill is None or bill.entity_id != v.entity_id:
                raise ValueError(f'Selected bill #{ln.bill_id} does not belong to this company.')
            base_ref = v.payment_reference.strip()
            item_ref = f'{base_ref}-{idx}' if len(v.items) > 1 and ln.kind != 'direct_bill' else base_ref
            item_data = {
                'bill_id': ln.bill_id,
                'paid_through_id': v.paid_through_id,
                'amount_paise': ln.amount_paise,
                'payment_reference': item_ref,
                'payment_date': v.payment_date,
                'idempotency_key': f'{base_key}:{ln.kind}:{ln.bill_id}:{idx}',
            }
            ticket, item = add_proposal(db, session, item_type, item_data, source_msg.id, provider='form')
            validate_item(db, item)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    return {'ticket_id': ticket.id, 'item_count': len(v.items),
            'total_paise': sum(i.amount_paise for i in v.items), 'state': 'pending', 'changed': False}


class TransferIn(BaseModel):
    entity_id: int
    from_account_id: int
    to_account_id: int
    amount_paise: int
    transfer_date: str = Field(min_length=10, max_length=10)
    reference: str = Field(default='', max_length=120)
    note: str = Field(default='', max_length=400)
    request_key: str | None = Field(default=None, max_length=120)


class ManualJournalLineIn(BaseModel):
    account_id: int
    side: str = Field(pattern='^(debit|credit)$')
    amount_paise: int
    project_id: int | None = None
    supplier_id: int | None = None


class ManualJournalIn(BaseModel):
    entity_id: int
    entry_date: str = Field(min_length=10, max_length=10)
    reference: str = Field(default='', max_length=120)
    narration: str = Field(min_length=2, max_length=400)
    lines: list[ManualJournalLineIn] = Field(min_length=2, max_length=50)
    request_key: str | None = Field(default=None, max_length=120)


@router.get('/journal-options')
def journal_options(user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-3: Active posting accounts and bank/cash accounts for transfers and manual journals."""
    from .chart_of_accounts import installed, live_opening_journal
    # Opening balances stand once (a correction reverses them first), and only after the chart is installed.
    companies = [{'id': e.id, 'name': e.name,
                  'opening_allowed': installed(db, e.id) is not None and live_opening_journal(db, e.id) is None}
                 for e in db.scalars(select(AccountingEntity).order_by(AccountingEntity.id))]
    from .transfers_journals import control_account_ids
    # Accounts Payable and Receivable are kept by bills and invoices: the journal form offers them only for opening balances.
    controls = {cid for e in companies for cid in control_account_ids(db, e['id'])}
    accounts = [{'id': a.id, 'entity_id': a.entity_id, 'code': a.code, 'name': a.name, 'kind': a.kind,
                 **({'control': True} if a.id in controls else {})}
                for a in db.scalars(select(GLAccount).where(
                    postable_clause()
                ).order_by(GLAccount.code))]
    projects = [{'id': row.id, 'name': row.name, 'company_id': row.company_id}
                for row in db.scalars(select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name))]
    # A journal line can name the supplier or client it is about, as in Zoho's Contact column.
    parties = [{'id': p.id, 'name': p.name, 'kind': p.kind}
               for p in db.scalars(select(Party).where(Party.deleted_at.is_(None), Party.kind.in_(('vendor', *CLIENT_KINDS)))
                                   .order_by(Party.name))]
    from .chart_of_accounts import account_type_choices   # the New account form offers the same types as the chart
    return {'companies': companies, 'accounts': accounts, 'projects': projects, 'parties': parties,
            'account_types': account_type_choices(), 'today': _today().isoformat()}


@router.post('/transfers')
def create_transfer_draft(v: TransferIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-3: Draft an internal bank/cash transfer as an approval ticket."""
    from .main import _manual_draft
    key = v.request_key or uuid.uuid4().hex
    payload = v.model_dump(exclude={'request_key'})
    payload['idempotency_key'] = f'transfer:{user.id}:{key}'[:120]
    try:
        return _manual_draft(db, user, 'finance_transfer', payload,
                             evidence='Bank or cash transfer drafted in Books', request_key=key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/manual-journals')
def create_manual_journal_draft(v: ManualJournalIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-3: Draft a balanced multi-line manual journal entry as an approval ticket."""
    from .main import _manual_draft
    key = v.request_key or uuid.uuid4().hex
    payload = v.model_dump(exclude={'request_key'})
    payload['idempotency_key'] = f'journal:{user.id}:{key}'[:120]
    try:
        return _manual_draft(db, user, 'finance_manual_journal', payload,
                             evidence='Manual journal drafted in Books', request_key=key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/journals-and-transfers')
def journals_and_transfers(user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Posted manual journals and money moves, newest first, so a wrong one can be reversed from Books."""
    from .db import FinanceManualJournal, FinanceTransfer
    allowed = visible_project_ids(db, user)
    names = {e.id: e.name for e in db.scalars(select(AccountingEntity))}
    accounts = {a.id: account_label(a) for a in db.scalars(select(GLAccount))}
    reversed_ids = set(db.scalars(select(FinanceReversal.original_journal_id)))
    from .bank_matching import matched_journal_ids
    matched_ids = matched_journal_ids(db)   # old one-to-one matches and the new matching, undone ones left out

    def hidden(journal_id):
        if allowed is None:
            return False
        projects = set(db.scalars(select(GLLine.project_id).where(GLLine.journal_id == journal_id, GLLine.project_id.is_not(None))))
        return bool(projects - allowed)

    def flags(journal_id):
        rev, matched = journal_id in reversed_ids, journal_id in matched_ids
        return {'reversed': rev, 'bank_matched': matched, 'can_reverse': not rev and not matched}

    journals = []
    for mj in db.scalars(select(FinanceManualJournal).where(FinanceManualJournal.journal_id.is_not(None))
                         .order_by(FinanceManualJournal.entry_date.desc(), FinanceManualJournal.id.desc()).limit(200)):
        if hidden(mj.journal_id):
            continue
        journals.append({'id': mj.id, 'entity_id': mj.entity_id, 'company': names.get(mj.entity_id, ''),
                         'entry_date': mj.entry_date, 'reference': mj.reference or '',
                         'narration': mj.narration or '', 'total_paise': mj.total_paise, 'journal_id': mj.journal_id,
                         'ticket_id': mj.ticket_id, **flags(mj.journal_id)})
    transfers = []
    for tr in db.scalars(select(FinanceTransfer).where(FinanceTransfer.journal_id.is_not(None))
                         .order_by(FinanceTransfer.transfer_date.desc(), FinanceTransfer.id.desc()).limit(200)):
        transfers.append({'id': tr.id, 'entity_id': tr.entity_id, 'company': names.get(tr.entity_id, ''),
                          'transfer_date': tr.transfer_date,
                          'reference': tr.reference or '', 'note': tr.note or '',
                          'from_account': accounts.get(tr.from_account_id, ''), 'to_account': accounts.get(tr.to_account_id, ''),
                          'amount_paise': tr.amount_paise, 'journal_id': tr.journal_id, 'ticket_id': tr.ticket_id,
                          **flags(tr.journal_id)})
    return {'manual_journals': journals, 'transfers': transfers}


EXPENSES_LIST_LIMIT = 200
EXPENSES_PAGE_LIMIT = 2000   # the most the Expenses page asks for at once; narrower dates find older ones


def _expense_query(db: Session, user: User):
    """Expenses this person may see: every project, or only the projects they are on."""
    from .db import FinanceExpense
    allowed = visible_project_ids(db, user)
    query = select(FinanceExpense)
    return query if allowed is None else query.where(FinanceExpense.project_id.in_(allowed))


@router.get('/expenses')
def expenses_list(entity_id: int | None = None, submitted_by: int | None = None, billing: str | None = None, date_from: str | None = None,
                  project_id: int | None = None,
                  date_to: str | None = None, q: str | None = Query(default=None, max_length=80),
                  include_reversed: bool = False, limit: int | None = Query(default=None, ge=1, le=EXPENSES_PAGE_LIMIT),
                  user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Recorded expenses, newest first, so a wrong one can be reversed or corrected from Books. Reversed ones are left
    out unless they are asked for; then each says so."""
    from .db import FinanceExpense
    from .expense_list import expense_rows
    limit = limit or EXPENSES_LIST_LIMIT
    query = _expense_query(db, user).order_by(FinanceExpense.date.desc(), FinanceExpense.id.desc()).limit(limit + 1)
    if not include_reversed:
        query = query.where(~_reversed(FinanceExpense.journal_id))
    if billing is not None and billing not in ('unbilled', 'invoiced', 'non_billable'):
        raise HTTPException(422, 'Billing must be unbilled, invoiced or non_billable.')
    _report_dates(date_from, date_to)
    if entity_id is not None:
        query = query.where(FinanceExpense.entity_id == entity_id)
    if project_id is not None:
        query = query.where(FinanceExpense.project_id == project_id)
    if submitted_by is not None:
        query = query.where(FinanceExpense.submitted_by_id == submitted_by)
    if date_from:
        query = query.where(FinanceExpense.date >= date_from)
    if date_to:
        query = query.where(FinanceExpense.date <= date_to)
    if q and q.strip():
        query = query.where(FinanceExpense.note.ilike('%' + q.strip().replace('%', '').replace('_', '') + '%'))
    rows = list(db.scalars(query))
    out = expense_rows(db, rows[:limit])
    more = len(rows) > limit
    if submitted_by is None:
        from .typed_entries import typed_expense_rows
        typed = typed_expense_rows(db, entity_id=entity_id, project_id=project_id, allowed=visible_project_ids(db, user), date_from=date_from,
                                   date_to=date_to, words=(q or '').strip(), include_reversed=include_reversed, limit=limit + 1)
        out = sorted(out + typed, key=lambda x: (x['date'], abs(x['id'])), reverse=True)
        more = more or len(out) > limit
        out = out[:limit]
    if billing is not None:
        out = [x for x in out if (x['billing'] or 'non_billable') == billing]
    return {'expenses': out, 'truncated': more}


@router.get('/expenses/{expense_id}/details')
def expense_page(expense_id: int, user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """One expense with its lines, journal entry, receipts and history. A reversed expense can still be opened."""
    from .db import FinanceExpense
    from .expense_list import expense_detail, expense_rows
    if expense_id < 0:                                 # a typed entry, listed under its own number below zero
        from .typed_entries import typed_expense_detail
        found = typed_expense_detail(db, -expense_id, visible_project_ids(db, user))
        if found is None:
            raise HTTPException(404, 'Expense not found, or it is on a project you are not on.')
        return found
    expense = db.scalar(_expense_query(db, user).where(FinanceExpense.id == expense_id))
    if expense is None:
        raise HTTPException(404, 'Expense not found, or it is on a project you are not on.')
    return expense_detail(db, expense, expense_rows(db, [expense])[0])


@router.get('/parties/{party_id}/statement.pdf')
def party_statement_pdf(party_id: int, date_from: str | None = None, date_to: str | None = None,
                        user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """M2-4: Download a plain-English Vendor Statement PDF (owner, accounts, manager only), with the supplier's
    account for the period when From or To is given."""
    from urllib.parse import urlencode
    from .pdf_branding import load_brand
    from .vendor_statement import render_vendor_statement_pdf
    data = party_page(party_id, date_from=date_from, date_to=date_to, user=user, db=db)
    kind = data['party']['kind']
    if kind in CLIENT_KINDS and kind != 'both':
        period = urlencode({k: v for k, v in (('date_from', date_from), ('date_to', date_to)) if v})
        return RedirectResponse(f'/api/sales/clients/{party_id}/statement.pdf' + (f'?{period}' if period else ''))
    # The firm the supplier deals with: the company on their newest bill or order, or the only company there is.
    from .purchase_pdfs import _company_gstin
    entity = db.scalar(select(FinanceDirectBill.entity_id).where(FinanceDirectBill.supplier_id == party_id).order_by(FinanceDirectBill.id.desc()).limit(1)) \
        or db.scalar(select(FinancePurchaseOrder.entity_id).where(FinancePurchaseOrder.supplier_id == party_id).order_by(FinancePurchaseOrder.id.desc()).limit(1)) \
        or db.scalar(select(AccountingEntity.id).order_by(AccountingEntity.id).limit(1))
    company = db.get(AccountingEntity, entity) if entity else None
    pdf_bytes = render_vendor_statement_pdf({**data, 'company_name': company.name if company else ''}, load_brand(db), _company_gstin(db, entity) if entity else '')
    safe_name = ''.join(ch if ch.isalnum() or ch in ('-', '_') else '_' for ch in data['party']['name'])[:40] or 'vendor'
    return Response(
        content=pdf_bytes,
        media_type='application/pdf',
        headers={'Content-Disposition': f'inline; filename="statement_{safe_name}.pdf"'},
    )


class BankCsvImportIn(BaseModel):
    csv_text: str = Field(default='', max_length=5_000_000)
    format: str = Field(default='csv', max_length=10)
    file_b64: str | None = Field(default=None, max_length=7_000_000)
    sheet: int = Field(default=1, ge=1, le=20)
    preview: bool = False
    evidence_document_id: int | None = Field(default=None, gt=0)
    evidence_intake_id: int | None = Field(default=None, gt=0)     # the statement file itself, sent with this import
    inspect_only: bool = False
    columns: dict[str, str] | None = Field(default=None, max_length=8)
    request_key: str | None = Field(default=None, max_length=120)


class BankRuleIn(BaseModel):
    entity_id: int
    bank_id: int | None = None
    match_text: str = Field(default='', max_length=120)
    direction: str = Field(default='any', max_length=10)
    suggested_account_id: int
    suggested_party_id: int | None = None
    suggested_project_id: int | None = None
    note: str = Field(default='', max_length=300)
    criteria: list[dict] | None = Field(default=None, max_length=5)
    match_all: bool = True
    record_as: str | None = Field(default=None, max_length=20)
    request_key: str | None = Field(default=None, max_length=120)


class BankUnreconcileIn(BaseModel):
    reconciliation_id: int
    reason: str = Field(min_length=5, max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


@router.get('/bank-feed/{bank_id}')
def get_bank_feed(bank_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-5: Uncategorised bank statement lines, match suggestions, and suggest-only rules."""
    from .bank_feed import bank_feed_for_bank
    from .bank_periods import require_bank_visible
    require_bank_visible(db, user, bank_id)
    try:
        return bank_feed_for_bank(db, bank_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


def _saved_import_columns(db, bank_id, headers):
    """The mapping last used for this bank, if every column it names is in this file."""
    from .db import FinanceBankImportMapping
    row = db.scalar(select(FinanceBankImportMapping).where(FinanceBankImportMapping.bank_id == bank_id))
    cols = (row.columns or {}) if row else {}
    return cols if cols and all(name in headers for name in cols.values()) else None


def _remember_import_columns(db, bank_id, user_id, columns):
    from .db import FinanceBankImportMapping
    row = db.scalar(select(FinanceBankImportMapping).where(FinanceBankImportMapping.bank_id == bank_id))
    clean = {str(k)[:30]: str(x)[:100] for k, x in columns.items() if x}
    if row is None:
        db.add(FinanceBankImportMapping(bank_id=bank_id, columns=clean, updated_by=user_id))
    else:
        row.columns = clean; row.updated_by = user_id; row.updated_at = datetime.now(timezone.utc)


@router.post('/bank-feed/{bank_id}/import-csv')
def import_bank_csv(bank_id: int, v: BankCsvImportIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-5: Parse a bank statement CSV and create one multi-item draft ticket for approval."""
    from .bank_periods import require_bank_visible
    require_bank_visible(db, user, bank_id)
    from .bank_feed import inspect_bank_csv, parse_bank_csv
    from . import bank_formats as bfmt
    from .db import FinanceBankStatementLine
    from .tickets import add_proposal, validate_item
    bank = db.get(RegisteredBank, bank_id)
    if not bank:
        raise HTTPException(404, 'Bank account not found.')
    try:
        payload = bfmt.decode_upload(v.format, v.csv_text, v.file_b64)
        csv_text = v.csv_text
        if v.format == 'xlsx':
            csv_text = bfmt.xlsx_to_csv(payload if isinstance(payload, bytes) else b'', v.sheet)
        if v.inspect_only:
            if v.format in ('csv', 'xlsx'):
                out = inspect_bank_csv(csv_text)
                saved = _saved_import_columns(db, bank_id, out['headers'])
                return {**out, 'saved_columns': saved}
            return {'rows': len(bfmt.parse_other(v.format, payload)), 'headers': [], 'suggested_columns': {}}
        if not v.preview and not v.evidence_document_id and not v.evidence_intake_id:
            raise ValueError('Choose the proof document for this bank statement.')
        if v.format in ('csv', 'xlsx') and v.columns is None:
            v.columns = _saved_import_columns(db, bank_id, inspect_bank_csv(csv_text)['headers'])   # None = recognise the columns by name
        parsed = parse_bank_csv(csv_text, v.columns) if v.format in ('csv', 'xlsx') else bfmt.parse_other(v.format, payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if v.preview:
        known = {r.statement_reference for r in db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == bank_id))}
        seen = {(r.booking_date, r.signed_amount_paise) for r in db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == bank_id))}
        out = []
        for row in parsed:
            status = 'already imported' if row['statement_reference'] in known else \
                'possible duplicate' if (row['booking_date'], row['signed_amount_paise']) in seen else 'new'
            out.append({**row, 'status': status})
        return {'rows': out[:500], 'total': len(out), 'counts': {k: sum(1 for r in out if r['status'] == k) for k in ('new', 'already imported', 'possible duplicate')}}
    from .bank_feed import closing_row, statement_proof
    try:
        proof = statement_proof(db, user, v.evidence_document_id, v.evidence_intake_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    closing = closing_row(parsed)
    existing_refs = set(db.scalars(select(FinanceBankStatementLine.statement_reference).where(
        FinanceBankStatementLine.bank_id == bank_id)).all())
    # Lines from an earlier import that still wait for approval count as imported too. Otherwise both drafts held them
    # and the second failed at approval on the duplicate statement reference.
    from .db import ApprovalTicketItem
    for d in db.scalars(select(ApprovalTicketItem.after_data).where(
            ApprovalTicketItem.status == 'pending', ApprovalTicketItem.item_type == 'finance_bank_statement_line')):
        if isinstance(d, dict) and d.get('bank_id') == bank_id and d.get('statement_reference'):
            existing_refs.add(d['statement_reference'])
    items, skipped = [], 0
    for row in parsed:
        if row['statement_reference'] in existing_refs:
            skipped += 1
            continue
        existing_refs.add(row['statement_reference'])
        items.append({
            'item_type': 'finance_bank_statement_line',
            'after_data': {
                'bank_id': bank_id,
                'booking_date': row['booking_date'],
                'statement_reference': row['statement_reference'],
                **({'description': row['narration']} if row.get('narration') else {}),
                'signed_amount_paise': row['signed_amount_paise'],
                **({'closing_balance_paise': row['balance_paise']} if row is closing else {}),
                **proof,
            },
            'evidence': f"CSV bank line {row['statement_reference']} ({row['booking_date']})",
            'confidence': 1.0,
        })
    if not items:
        raise HTTPException(422, 'All CSV rows are already imported for this bank account, or are waiting '
                                 'for approval in the Inbox.')
    sess = ChatSession(id=str(uuid.uuid4()), user_id=user.id, pending=None)
    db.add(sess)
    db.flush()
    msg = ChatMessage(session_id=sess.id, user_id=user.id, speaker='user',
                      content=f'Bank CSV import for {bank.display_name}: {len(items)} new lines')
    db.add(msg)
    db.flush()
    try:
        ticket = None
        for row in items:
            ticket, item = add_proposal(db, sess, row['item_type'], row['after_data'], msg.id, provider='form')
            validate_item(db, item)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    if v.format in ('csv', 'xlsx') and v.columns:
        _remember_import_columns(db, bank_id, user.id, v.columns)
    db.commit()
    return {'ticket_id': ticket.id, 'imported_count': len(items), 'skipped_count': skipped, 'status': ticket.status}


@router.post('/bank-rules')
def create_bank_rule_draft(v: BankRuleIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-5: Draft a suggest-only bank matching rule for approval (never auto-posts)."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'finance_bank_rule', payload,
                             evidence='Bank feed rule drafted in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/bank-unreconcile')
def create_bank_unreconcile_draft(v: BankUnreconcileIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-5: Draft an append-only bank unreconciliation with a required reason."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'finance_unreconcile_bank', payload,
                             evidence='Bank match un-matched in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class BankMatchIn(BaseModel):
    bank_id: int
    statement_line_ids: list[int] = Field(min_length=1, max_length=50)
    journal_ids: list[int] = Field(default_factory=list, max_length=50)
    adjustments: list[dict] = Field(default_factory=list, max_length=5)
    note: str = Field(default='', max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


class BankUnmatchIn(BaseModel):
    match_id: int
    reason: str = Field(min_length=5, max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/bank-matches')
def create_bank_match_draft(v: BankMatchIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft a match of several statement lines to several entries, with up to five adjustments (bank charges and so on)."""
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, 'finance_bank_match', v.model_dump(exclude={'request_key'}),
                             evidence='Bank lines matched to entries in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class BankLinesExcludeIn(BaseModel):
    bank_id: int
    statement_line_ids: list[int] = Field(default_factory=list, max_length=200)
    undo_import_ticket_id: int | None = None
    reason: str = Field(min_length=5, max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


class BankLinesRestoreIn(BaseModel):
    exclusion_ids: list[int] = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=5, max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/bank-lines/exclude')
def exclude_bank_lines_draft(v: BankLinesExcludeIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Set lines aside (wrong, duplicate or not ours). With undo_import_ticket_id: every still-unmatched line of that import."""
    from .bank_matching import settled_line_ids
    from .db import FinanceBankStatementLine
    from .main import _manual_draft
    ids = list(v.statement_line_ids)
    if v.undo_import_ticket_id is not None:
        settled = settled_line_ids(db)
        ids = [i for i in db.scalars(select(FinanceBankStatementLine.id).where(
            FinanceBankStatementLine.bank_id == v.bank_id, FinanceBankStatementLine.ticket_id == v.undo_import_ticket_id)) if i not in settled]
        if not ids:
            raise HTTPException(422, 'Every line of that import is already matched or set aside.')
    try:
        return _manual_draft(db, user, 'finance_bank_line_exclude', {'bank_id': v.bank_id, 'statement_line_ids': ids, 'reason': v.reason},
                             evidence='Bank lines set aside in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class BankCategoriseIn(BaseModel):
    bank_id: int
    statement_line_id: int
    account_id: int
    project_id: int | None = None
    record_as: str = Field(default='expense', pattern='^(expense|charges|interest|drawing|contribution|refund|loan|transfer)$')
    note: str = Field(default='', max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/bank-lines/categorise')
def categorise_bank_line_draft(v: BankCategoriseIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """One click from an unmatched line: post the entry for it (charges, interest, drawing and so on) and match it, in one
    ticket item. Money out is debited to the chosen account, money in is credited to it."""
    from .db import FinanceBankStatementLine
    from .main import _manual_draft
    line = db.get(FinanceBankStatementLine, v.statement_line_id)
    if line is None or line.bank_id != v.bank_id:
        raise HTTPException(422, 'That statement line is not on this bank.')
    side = 'debit' if line.signed_amount_paise < 0 else 'credit'
    adj = {'account_id': v.account_id, 'side': side, 'amount_paise': abs(line.signed_amount_paise)}
    if v.project_id:
        adj['project_id'] = v.project_id
    try:
        return _manual_draft(db, user, 'finance_bank_match', {'bank_id': v.bank_id, 'statement_line_ids': [line.id], 'journal_ids': [],
                             'adjustments': [adj], 'note': (v.note or f'Recorded as {v.record_as} from the bank line')[:300]},
                             evidence=f'Bank line categorised as {v.record_as}', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/bank-feed/{bank_id}/approve-suggested')
def approve_suggested_bank_lines(bank_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """One ticket with a categorise-and-match item for every unmatched line an approved rule recognised (at most 100).
    Nothing is approved here: a person approves the ticket, and each item is checked again when they do."""
    from .bank_periods import require_bank_visible
    require_bank_visible(db, user, bank_id)
    from .bank_feed import bank_feed_for_bank
    try:
        feed = bank_feed_for_bank(db, bank_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    payloads = []
    for line in feed['uncategorised']:
        hit = line.get('rule_suggestion')
        if not hit or not hit.get('suggested_account_id'):
            continue
        adj = {'account_id': hit['suggested_account_id'], 'side': 'debit' if line['signed_amount_paise'] < 0 else 'credit',
               'amount_paise': abs(line['signed_amount_paise'])}
        if hit.get('suggested_project_id'):
            adj['project_id'] = hit['suggested_project_id']
        payloads.append({'bank_id': bank_id, 'statement_line_ids': [line['id']], 'journal_ids': [], 'adjustments': [adj],
                         'note': f"Rule \"{hit['match_text']}\""[:300]})
        if len(payloads) == 100:
            break
    if not payloads:
        raise HTTPException(422, 'No unmatched line is recognised by a rule.')
    try:
        ticket = _multi_item_ticket(db, user, 'finance_bank_match', payloads, f'Categorise {len(payloads)} bank lines by rule')
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {'ticket_id': ticket.id, 'line_count': len(payloads), 'status': ticket.status}


@router.post('/bank-lines/restore')
def restore_bank_lines_draft(v: BankLinesRestoreIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, 'finance_bank_line_restore', {'exclusion_ids': v.exclusion_ids, 'reason': v.reason},
                             evidence='Bank lines put back in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class BankPeriodIn(BaseModel):
    bank_id: int
    date_from: str = Field(min_length=10, max_length=10)
    date_to: str = Field(min_length=10, max_length=10)
    statement_closing_paise: int
    evidence_document_id: int | None = None
    request_key: str | None = Field(default=None, max_length=80)


class BankPeriodUndoIn(BaseModel):
    period_rec_id: int
    reason: str = Field(min_length=5, max_length=300)
    request_key: str | None = Field(default=None, max_length=80)


class DepositIn(BaseModel):
    bank_id: int
    receipt_journal_ids: list[int] = Field(min_length=1, max_length=50)
    note: str = Field(default='', max_length=300)
    request_key: str | None = Field(default=None, max_length=80)


class BankAccessIn(BaseModel):
    bank_id: int
    user_ids: list[int] = Field(max_length=50)
    why: str = Field(default='', max_length=300)
    request_key: str | None = Field(default=None, max_length=80)


def _bank_draft(db, user, kind, v, evidence):
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, kind, v.model_dump(exclude={'request_key'}), evidence=evidence, request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/bank-lines/set-aside')
def set_aside_lines(bank_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Lines set aside for a bank that have not been put back, so they can be put back."""
    from .bank_periods import require_bank_visible
    from .db import FinanceBankLineExclusion, FinanceBankLineRestore, FinanceBankStatementLine
    require_bank_visible(db, user, bank_id)
    back = select(FinanceBankLineRestore.id).where(FinanceBankLineRestore.exclusion_id == FinanceBankLineExclusion.id).exists()
    rows = db.execute(select(FinanceBankLineExclusion, FinanceBankStatementLine)
                      .join(FinanceBankStatementLine, FinanceBankStatementLine.id == FinanceBankLineExclusion.statement_line_id)
                      .where(FinanceBankLineExclusion.bank_id == bank_id, ~back).order_by(FinanceBankLineExclusion.id.desc()).limit(200)).all()
    return {'lines': [{'exclusion_id': x.id, 'statement_line_id': l.id, 'booking_date': l.booking_date, 'signed_amount_paise': l.signed_amount_paise,
                       'statement_reference': l.statement_reference, 'description': l.description or '', 'reason': x.reason} for x, l in rows]}


@router.get('/deposits/pending')
def deposits_pending(bank_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Receipts held in Undeposited Funds that have not been banked yet."""
    from .bank_periods import require_bank_visible, undeposited_account
    from .db import FinanceDepositPart, GLJournal, GLLine, RegisteredBank
    require_bank_visible(db, user, bank_id)
    bank = db.get(RegisteredBank, bank_id)
    undep = undeposited_account(db, bank.entity_id) if bank else None
    if undep is None:
        return {'receipts': []}
    banked = set(db.scalars(select(FinanceDepositPart.receipt_journal_id)))
    rows = db.execute(select(GLJournal.id, GLJournal.entry_date, GLJournal.source_event, GLLine.amount_paise)
                      .join(GLLine, GLLine.journal_id == GLJournal.id)
                      .where(GLJournal.entity_id == bank.entity_id, GLJournal.status == 'posted', GLLine.account_id == undep.id, GLLine.side == 'debit')
                      .order_by(GLJournal.id.desc()).limit(300)).all()
    return {'receipts': [{'journal_id': j, 'date': d, 'source': src, 'amount_paise': a} for j, d, src, a in rows if j not in banked]}


@router.get('/finance-people')
def finance_people(user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Active people in roles that already see amounts: who a report may be sent to, and who may be named for a bank."""
    from .db import User as U
    return {'people': [{'id': u.id, 'name': u.display_name or u.username, 'role': u.role}
                       for u in db.scalars(select(U).where(U.active.is_(True), U.role.in_(AMOUNT_ROLES)).order_by(U.username))]}


@router.post('/bank-periods/reconcile')
def reconcile_bank_period_draft(v: BankPeriodIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    from .bank_periods import require_bank_visible
    require_bank_visible(db, user, v.bank_id)
    return _bank_draft(db, user, 'finance_bank_period_reconcile', v, 'Bank period reconciled in Books')


@router.post('/bank-periods/undo')
def undo_bank_period_draft(v: BankPeriodUndoIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    return _bank_draft(db, user, 'finance_bank_period_unreconcile', v, 'Bank reconciliation undone in Books')


@router.post('/deposits')
def bank_deposit_draft(v: DepositIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    from .bank_periods import require_bank_visible
    require_bank_visible(db, user, v.bank_id)
    return _bank_draft(db, user, 'finance_deposit', v, 'Receipts banked together in Books')


@router.post('/bank-access')
def bank_access_draft(v: BankAccessIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    return _bank_draft(db, user, 'finance_bank_access', v, 'Bank visibility changed in Books')


@router.get('/bank-dashboard/{bank_id}')
def bank_dashboard(bank_id: int, user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    from .bank_periods import active_periods, require_bank_visible, _book_movement_on_bank
    from .bank_matching import settled_line_ids, excluded_line_ids
    from .db import FinanceBankStatementLine, RegisteredBank
    require_bank_visible(db, user, bank_id)
    bank = db.get(RegisteredBank, bank_id)
    if bank is None:
        raise HTTPException(404, 'Bank account not found.')
    lines = list(db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == bank_id)))
    settled, excluded = settled_line_ids(db), excluded_line_ids(db)
    periods = active_periods(db, bank_id)
    last = periods[-1] if periods else None
    return {'bank_id': bank_id, 'name': bank.display_name, 'kind': bank.kind or 'bank',
            'lines_total': len(lines), 'lines_open': sum(1 for l in lines if l.id not in settled),
            'lines_set_aside': sum(1 for l in lines if l.id in excluded),
            'last_line_date': max((l.booking_date for l in lines), default=None),
            'last_reconciled': ({'id': last.id, 'date_from': last.date_from, 'date_to': last.date_to,
                                 'statement_closing_paise': last.statement_closing_paise} if last else None),
            'book_balance_paise': _book_movement_on_bank(db, bank, '9999-12-31'),
            'statement_balance_paise': sum(l.signed_amount_paise for l in lines if l.id not in excluded)}


@router.post('/bank-matches/undo')
def create_bank_unmatch_draft(v: BankUnmatchIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, 'finance_bank_unmatch', v.model_dump(exclude={'request_key'}),
                             evidence='Bank match undone in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class BankMatchPair(BaseModel):
    statement_line_id: int
    journal_id: int | None = None
    journal_ids: list[int] | None = Field(default=None, min_length=1, max_length=50)     # several entries one transfer paid


class BankMatchPairsIn(BaseModel):
    bank_id: int
    matches: list[BankMatchPair] = Field(min_length=1, max_length=50)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/bank-matches/pairs')
def create_bank_match_pairs_draft(v: BankMatchPairsIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """The bank screen's Match button: one change request holding one new-style match per ticked line and entry.

    Each match can be undone on its own later, and a line or entry freed by an undo can be matched again.
    Nothing is matched until the request is approved."""
    from sqlalchemy.exc import IntegrityError
    from .main import _first_ticket_for, _form_session_id
    from .tickets import add_proposal, validate_item
    pairs = [{'statement_line_id': p.statement_line_id, 'journal_ids': p.journal_ids or [p.journal_id]} for p in v.matches]
    entries = [j for p in pairs for j in p['journal_ids']]
    if None in entries:
        raise HTTPException(422, 'Choose an entry for each statement line.')
    if len({p['statement_line_id'] for p in pairs}) != len(pairs) or len(set(entries)) != len(entries):
        raise HTTPException(422, 'Choose each statement line and entry only once.')
    session_id = _form_session_id(user, 'finance_bank_match_pairs', v.request_key) if v.request_key else str(uuid.uuid4())
    if v.request_key:
        again = _first_ticket_for(db, session_id)
        if again:
            return {**again, 'to_review': len(pairs), 'status': 'draft'}
    session = ChatSession(id=session_id, user_id=user.id, pending=None)
    db.add(session)
    try:
        db.flush()
        message = ChatMessage(session_id=session.id, user_id=user.id, speaker='user',
                              content=f'Bank lines matched to entries in Books: {len(pairs)} match{"es" if len(pairs) != 1 else ""} to review.')
        db.add(message)
        db.flush()
        ticket = None
        for p in pairs:
            ticket, item = add_proposal(db, session, 'finance_bank_match',
                                        {'bank_id': v.bank_id, 'statement_line_ids': [p['statement_line_id']],
                                         'journal_ids': p['journal_ids'], 'adjustments': [], 'note': ''},
                                        message.id, provider='form')
            validate_item(db, item)
        db.commit()
    except IntegrityError:
        db.rollback()
        again = _first_ticket_for(db, session_id) if v.request_key else None
        if again:
            return {**again, 'to_review': len(pairs), 'status': 'draft'}
        raise
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(403, str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    return {'ticket_id': ticket.id, 'to_review': len(pairs), 'status': 'draft'}


class FinanceAttachmentIn(BaseModel):
    entity_id: int
    target_kind: str = Field(min_length=2, max_length=40)
    target_id: int
    document_id: int
    note: str = Field(default='', max_length=250)
    request_key: str | None = Field(default=None, max_length=120)


@router.get('/attachments')
def get_finance_attachments(target_kind: str, target_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-6: List approved document attachments for a money entry."""
    from .finance_attachments import TARGET_MODELS, list_attachments
    from .expense_images import for_record
    if target_kind not in TARGET_MODELS:
        raise HTTPException(422, f'Unsupported target_kind: {target_kind}')
    return {'target_kind': target_kind, 'target_id': target_id,
            'attachments': list_attachments(db, target_kind, target_id),
            'receipts': for_record(db, target_kind, target_id)}


@router.get('/attachments/entries')
def attachment_entries(entity_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Posted money entries of one company, newest first, with who and when, and how many files each has."""
    from .finance_attachments import entries
    return entries(db, entity_id, visible_project_ids(db, user))


@router.post('/attachments')
def create_finance_attachment_draft(v: FinanceAttachmentIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M2-6: Draft attaching a stored document to a money entry, with duplicate SHA-256 warning."""
    from .finance_attachments import preview as att_preview
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        info = att_preview(db, 'finance_attach_document', payload, user)
        draft = _manual_draft(db, user, 'finance_attach_document', payload,
                              evidence='Document attached to money entry in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {**draft, 'duplicate_warning': info['duplicate_warning'], 'existing_targets': info['existing_targets']}


class TaxPreviewIn(BaseModel):
    firm_state_code: str = Field(min_length=2, max_length=2)   # chosen on the form, never assumed
    counterparty_state_code: str | None = Field(default=None, min_length=2, max_length=2)   # none = same as the firm
    site_state_code: str | None = Field(default=None, min_length=2, max_length=2)
    sac_hsn: str = Field(default='', max_length=20)
    taxable_paise: int = Field(ge=0)
    gst_rate_bps: int = Field(default=DEFAULT_GST_RATE_BPS, ge=0, le=2800)   # checked against the one rate list
    itc_category: str | None = None
    gstr2b_matched: bool = True
    days_unpaid: int = 0
    for_turnkey_resupply: bool = False
    rcm_kind: str | None = None
    tds_section: str | None = None
    tds_deductor_active: bool = True
    payee_entity_type: str = 'individual'
    vendor_has_pan: bool = True
    fy_cumulative_paise: int = 0


class TaxSettingIn(BaseModel):
    entity_id: int
    gstin: str = Field(default='', max_length=15)
    state_code: str = Field(min_length=2, max_length=2)
    tds_deductor_active: bool = False
    composition_scheme: bool = False
    request_key: str | None = Field(default=None, max_length=120)


def tds_for_bill(db: Session, entity_id: int, supplier_id: int, section: str, taxable_paise: int, bill_date: str = '') -> dict:
    """The TDS on a supplier bill, worked out by the same rules as the tax calculator (tax_engine.compute_tds):
    the payee type from the supplier's PAN, 20% when there is no PAN, and the threshold counted over the financial
    year's earlier bills from this supplier under this section. Raises ValueError for a bad section or date."""
    from .db import FinanceDirectBill, FinanceDirectBillLine, FinanceReversal, FinanceTaxSetting, GLJournal, Party
    from .tax_engine import TDS_SECTION_CODES, compute_tds, payee_type_from_pan
    from .chart_of_accounts import local_today
    sec = str(section or '').strip().upper()
    if sec not in TDS_SECTION_CODES:
        raise ValueError(f'Choose a TDS section the app knows: {", ".join(TDS_SECTION_CODES)}.')
    supplier = db.get(Party, supplier_id)
    if supplier is None or db.get(AccountingEntity, entity_id) is None:
        raise LookupError('Supplier or company not found.')
    try:
        day = date.fromisoformat(bill_date) if bill_date else local_today()
    except ValueError:
        raise ValueError('Bill date must be a real day written as YYYY-MM-DD.') from None
    from .chart_of_accounts import fy_start as _fy_start
    fy_start = _fy_start(day)
    setting = db.scalar(select(FinanceTaxSetting).where(FinanceTaxSetting.entity_id == entity_id)
                        .order_by(FinanceTaxSetting.id.desc()).limit(1))
    gone = select(FinanceReversal.original_journal_id)
    earlier = db.scalar(select(func.sum(FinanceDirectBillLine.amount_paise))
                        .join(FinanceDirectBill, FinanceDirectBill.id == FinanceDirectBillLine.bill_id)
                        .join(GLJournal, GLJournal.id == FinanceDirectBill.journal_id)
                        .where(FinanceDirectBill.entity_id == entity_id, FinanceDirectBill.supplier_id == supplier_id,
                               FinanceDirectBill.tds_section == sec, GLJournal.status == 'posted',
                               GLJournal.id.not_in(gone), FinanceDirectBill.bill_date >= fy_start.isoformat(),
                               FinanceDirectBill.bill_date < day.isoformat())) or 0
    gstin = (supplier.gstin or '').strip().upper()
    pan = (supplier.pan or '').strip().upper() or (gstin[2:12] if len(gstin) == 15 else '')   # a GSTIN holds the PAN
    deducts = bool(setting.tds_deductor_active) if setting else True
    result = compute_tds(sec, taxable_paise, tds_deductor_active=deducts,
                         payee_entity_type=payee_type_from_pan(pan), vendor_has_pan=bool(pan),
                         fy_cumulative_paise=int(earlier))
    if result['tds_paise']:
        words = f'{result["rate_bps"] / 100:g}% of the value before GST' + (', the higher rate because the supplier has no PAN' if not pan else '') + '.'
    elif not deducts:
        words = 'Your tax settings say this company does not deduct TDS.'
    elif taxable_paise <= 0:
        words = 'Enter the bill amount first.'
    else:
        words = "This supplier's bills so far this year are below the limit where TDS starts."
    result.update(fy_earlier_paise=int(earlier), deductor_setting_saved=setting is not None, deducts=deducts, plain_reason=words)
    return result


@router.get('/tds-suggest')
def tds_suggest(entity_id: int, supplier_id: int, section: str, taxable_paise: int = Query(ge=0), bill_date: str = '',
                user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """The TDS the bill form fills in (tds_for_bill). Before this the form used a flat rate of its own."""
    try:
        return tds_for_bill(db, entity_id, supplier_id, section, taxable_paise, bill_date)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post('/tax/preview')
def tax_preview(v: TaxPreviewIn, user: User = Depends(permit(*FINANCE_WRITE))):
    """M3-4: Pure deterministic Indian GST + TDS calculation preview (no writes)."""
    from .tax_engine import preview_tax_calculation
    try:
        return preview_tax_calculation(v.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/tax/settings')
def create_tax_setting_draft(v: TaxSettingIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-4: Draft company GST/TDS settings for owner approval."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'finance_tax_setting', payload,
                             evidence='Company GST/TDS settings drafted in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def _report_dates(date_from: str | None = None, date_to: str | None = None, as_of: str | None = None) -> None:
    """Refuse report dates that would quietly give a wrong answer: a day that does not exist, or a From date after the
    To date (which shows every account at zero, reading as "nothing happened")."""
    days = {}
    for label, value in (('From date', date_from), ('To date', date_to), ('As of date', as_of)):
        if value in (None, ''):
            continue
        try:
            day = date.fromisoformat(str(value))
        except ValueError:
            raise HTTPException(422, f'{label} must be a real day written as YYYY-MM-DD, like 2026-04-01.') from None
        if day.isoformat() != str(value):
            raise HTTPException(422, f'{label} must be a real day written as YYYY-MM-DD, like 2026-04-01.')
        days[label] = day
    if 'From date' in days and 'To date' in days and days['From date'] > days['To date']:
        raise HTTPException(422, 'The From date is after the To date. Pick a From date on or before the To date.')


def _int_list(text):
    if not text:
        return None
    try:
        return [int(x) for x in text.split(',') if x.strip()]
    except ValueError:
        raise HTTPException(422, 'Projects to compare must be numbers separated by commas.')


def _run_report(db, kind, params, user=None):
    from .report_engine import run_report
    try:
        return run_report(db, kind, params, user)
    except ValueError as exc:
        raise HTTPException(404 if 'Company not found' in str(exc) else 422, str(exc))


@router.get('/reports/run')
def report_run(entity_id: int, kind: str = 'pnl', preset: str | None = None, project_id: int | None = None, date_from: str | None = None,
               date_to: str | None = None, compare: int = 0, tag: str | None = None, compare_projects: str | None = None, account_id: int | None = None, party_id: int | None = None, columns: str | None = None,
               user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """One runner for every statement report: period presets, compare columns and a drill-down filter."""
    return _run_report(db, kind, {'entity_id': entity_id, 'preset': preset, 'project_id': project_id, 'date_from': date_from,
                                  'date_to': date_to, 'compare': compare, 'tag': tag,
                                  'compare_projects': _int_list(compare_projects), 'account_id': account_id, 'party_id': party_id, 'columns': columns}, user)


@router.get('/reports/run.pdf')
def report_run_pdf(entity_id: int, kind: str = 'pnl', preset: str | None = None, project_id: int | None = None, date_from: str | None = None,
                   date_to: str | None = None, tag: str | None = None, compare: int = 0, account_id: int | None = None, party_id: int | None = None,
                   columns: str | None = None, user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """The same report as the screen, as a PDF with the company, period and filters at the top."""
    from .db import AccountingEntity
    from .report_pdf import render_report_pdf
    from .chart_of_accounts import local_today
    data = _run_report(db, kind, {'entity_id': entity_id, 'preset': preset, 'project_id': project_id, 'date_from': date_from, 'date_to': date_to,
                                  'tag': tag, 'compare': compare, 'account_id': account_id, 'party_id': party_id, 'columns': columns}, user)
    ent = db.get(AccountingEntity, entity_id)
    pdf = render_report_pdf(db, data, getattr(ent, 'name', '') or '', local_today().isoformat())
    return Response(content=pdf, media_type='application/pdf', headers={'Content-Disposition': f'inline; filename="{kind}.pdf"'})


class ExpenseSplitIn(BaseModel):
    common: dict
    shares: list[dict] = Field(min_length=2, max_length=20)
    batch_key: str = Field(min_length=8, max_length=80)


class ExpenseCloneIn(BaseModel):
    date: str = Field(min_length=10, max_length=10)
    request_key: str = Field(min_length=12, max_length=100)


class ExpenseImportIn(BaseModel):
    entity_id: int
    paid_through_id: int
    expense_account_id: int
    vendor_id: int
    csv_text: str = Field(min_length=10, max_length=1_000_000)
    preview: bool = False
    batch_key: str = Field(min_length=8, max_length=80)


class ExpenseBulkIn(BaseModel):
    expenses: list[dict] = Field(min_length=1, max_length=50)
    batch_key: str = Field(min_length=8, max_length=80)


class EntrySplitIn(BaseModel):
    entries: list[dict] = Field(min_length=2, max_length=2)


@router.post('/entry-split')
def split_payment_draft(v: EntrySplitIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """One supplier payment or client receipt made partly by bank and partly in cash: two entries on one ticket."""
    def shared(entry):
        slots, accounts = entry.get('slots'), entry.get('accounts')
        if not isinstance(slots, dict) or not isinstance(accounts, dict):
            raise HTTPException(422, 'Open the form and try again.')
        return ({k: x for k, x in entry.items() if k not in ('slots', 'accounts', 'idempotency_key')},
                {k: x for k, x in slots.items() if k not in ('amount', 'settlement')},
                {k: x for k, x in accounts.items() if k != 'bank'})
    first, second = v.entries
    if (shared(first) != shared(second) or first.get('recipe') not in ('vendor_payment', 'client_receipt')
            or sorted(str(e['slots'].get('settlement')) for e in v.entries) != ['bank', 'cash']):
        raise HTTPException(422, 'A split is one supplier payment or client receipt, part by bank and part in cash.')
    t = _multi_item_ticket(db, user, 'finance_text_entry', v.entries, 'Payment split between bank and cash')
    return {'ticket_id': t.id, 'status': t.status}


@router.post('/expenses/split')
def split_expense_draft(v: ExpenseSplitIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """One bill shared across projects: one expense per project on one ticket."""
    from .expense_tools import split_payloads
    try:
        payloads = split_payloads(v.common, v.shares, v.batch_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    t = _multi_item_ticket(db, user, 'finance_expense', payloads, 'Expense split across projects in Books')
    return {'ticket_id': t.id, 'expense_count': len(payloads), 'status': t.status}


@router.post('/expenses/import')
def import_expenses_draft(v: ExpenseImportIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """A CSV of date, amount and note for up to 50 expenses with one supplier, account and paying account. preview=true drafts nothing."""
    from .expense_tools import bulk_payloads, parse_csv
    try:
        rows = parse_csv(v.csv_text)
        if v.preview:
            return {'rows': rows, 'total_paise': sum(r['amount_paise'] for r in rows)}
        base = {'paid_through_id': v.paid_through_id, 'expense_account_id': v.expense_account_id, 'vendor_id': v.vendor_id}
        payloads = bulk_payloads([{**base, 'date': r['date'], 'amount_paise': r['amount_paise'], 'note': r['note']} for r in rows], v.batch_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    t = _multi_item_ticket(db, user, 'finance_expense', payloads, 'Expenses imported from a file in Books')
    return {'ticket_id': t.id, 'expense_count': len(payloads), 'status': t.status}


@router.get('/expenses/inbox-matches')
def expense_inbox_matches(entity_id: int, user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    """Expenses with no receipt, with inbox items whose text shows the same amount. Suggestions only."""
    from .expense_tools import inbox_matches
    return {'matches': inbox_matches(db, entity_id, visible_project_ids(db, user))}


@router.post('/expenses/{expense_id}/clone')
def clone_expense_draft(expense_id: int, v: ExpenseCloneIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """A new expense like an earlier one, on another date."""
    from .main import _manual_draft
    from .expense_tools import clone_payload
    try:
        data = clone_payload(db, expense_id, date=v.date, request_key=v.request_key)
        return _manual_draft(db, user, 'finance_expense', data, evidence='Expense copied in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(404 if 'not found' in str(exc) else 422, str(exc))


@router.post('/expenses/bulk')
def bulk_expense_draft(v: ExpenseBulkIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Up to 50 expenses on one ticket (also the path for a pasted or imported list)."""
    from .expense_tools import bulk_payloads
    try:
        payloads = bulk_payloads(v.expenses, v.batch_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    t = _multi_item_ticket(db, user, 'finance_expense', payloads, 'Expenses added together in Books')
    return {'ticket_id': t.id, 'expense_count': len(payloads), 'status': t.status}


class TagDefineIn(BaseModel):
    entity_id: int
    name: str = Field(min_length=1, max_length=60)
    options: list[str] = Field(min_length=1, max_length=200)
    request_key: str | None = Field(default=None, max_length=80)


class TagAssignIn(BaseModel):
    entity_id: int
    tag_id: int
    option: str | None = Field(default=None, max_length=60)
    journal_ids: list[int] = Field(min_length=1, max_length=200)
    request_key: str | None = Field(default=None, max_length=80)


@router.get('/tags')
def list_tags(entity_id: int, user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    from .report_tags import current_tags
    return {'tags': [{'id': t.id, 'name': t.name, 'options': t.options} for t in current_tags(db, entity_id).values()]}


@router.post('/tags')
def define_tag_draft(v: TagDefineIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    return _bank_draft(db, user, 'finance_tag_define', v, 'Reporting tag changed in Books')


@router.post('/tags/assign')
def assign_tag_draft(v: TagAssignIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    return _bank_draft(db, user, 'finance_tag_assign', v, 'Entries marked with a tag in Books')


class AssetIn(BaseModel):
    entity_id: int
    name: str = Field(min_length=2, max_length=150)
    purchase_date: str = Field(min_length=10, max_length=10)
    cost_paise: int
    salvage_paise: int = 0
    method: str = Field(max_length=4)
    life_months: int | None = None
    rate_bps: int | None = None
    asset_account_id: int
    expense_account_id: int
    accum_account_id: int
    request_key: str | None = Field(default=None, max_length=80)


class DepreciateIn(BaseModel):
    entity_id: int
    year_month: str = Field(min_length=7, max_length=7)
    request_key: str | None = Field(default=None, max_length=80)


@router.get('/fixed-assets')
def fixed_assets_register(entity_id: int, user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    from .fixed_assets import register
    return register(db, entity_id)


@router.post('/fixed-assets')
def register_asset_draft(v: AssetIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    return _bank_draft(db, user, 'finance_asset_register', v, 'Fixed asset registered in Books')


class DisposeIn(BaseModel):
    entity_id: int
    asset_id: int
    how: str = Field(max_length=10)
    date: str = Field(min_length=10, max_length=10)
    amount_paise: int = 0
    received_account_id: int | None = None
    result_account_id: int | None = None
    reason: str = Field(default='', max_length=300)
    request_key: str | None = Field(default=None, max_length=80)


@router.post('/fixed-assets/dispose')
def dispose_asset_draft(v: DisposeIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """An asset sold, thrown away or entered by mistake. Nothing changes until the request is approved."""
    return _bank_draft(db, user, 'finance_asset_dispose', v, 'Fixed asset taken off the list in Books')


@router.post('/fixed-assets/depreciate')
def depreciate_assets_draft(v: DepreciateIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    return _bank_draft(db, user, 'finance_asset_depreciate', v, 'Monthly depreciation in Books')


class Gstr2bIn(BaseModel):
    entity_id: int
    file_text: str = Field(min_length=2, max_length=5_000_000)
    date_from: str | None = None
    date_to: str | None = None


@router.post('/reports/gstr2b-reconcile')
def gstr2b_reconcile(v: Gstr2bIn, user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Compare an uploaded GSTR-2B file with the recorded supplier bills. Nothing is saved."""
    from .gst_recon import parse_2b, reconcile_2b
    _report_dates(v.date_from, v.date_to)
    try:
        return reconcile_2b(db, v.entity_id, parse_2b(v.file_text), date_from=v.date_from, date_to=v.date_to)
    except ValueError as exc:
        raise HTTPException(404 if 'Company not found' in str(exc) else 422, str(exc))


@router.get('/reports/tds-receivable')
def report_tds_receivable(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                          user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Tax your clients deducted from their payments, by client."""
    from .gst_recon import tds_receivable
    _report_dates(date_from, date_to)
    try:
        return tds_receivable(db, entity_id, date_from=date_from, date_to=date_to)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


class SavedReportIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: str = Field(max_length=40)
    params: dict = Field(default_factory=dict)
    shared_roles: list[str] = Field(default_factory=list, max_length=6)


class ReportScheduleIn(BaseModel):
    saved_report_id: int
    cadence: str = Field(max_length=10)
    recipient_ids: list[int] = Field(min_length=1, max_length=20)


def _saved_view(r):
    return {'id': r.id, 'name': r.name, 'kind': r.kind, 'params': r.params, 'shared_roles': r.shared_roles, 'owner_id': r.owner_id}


@router.get('/reports/saved')
def saved_reports(user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    from . import report_saved
    return {'reports': [_saved_view(r) for r in report_saved.visible(db, user)]}


@router.post('/reports/saved')
def save_report(v: SavedReportIn, user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    from . import report_saved
    try:
        row = report_saved.save(db, user, name=v.name, kind=v.kind, params=v.params, shared_roles=v.shared_roles)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.commit()
    return _saved_view(row)


@router.post('/reports/saved/{report_id}/remove')
def remove_saved_report(report_id: int, user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    from . import report_saved
    try:
        report_saved.retire(db, user, report_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.commit()
    return {'ok': True}


@router.post('/reports/schedules')
def schedule_report(v: ReportScheduleIn, user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    from . import report_saved
    try:
        row = report_saved.schedule(db, user, report_id=v.saved_report_id, cadence=v.cadence, recipient_ids=v.recipient_ids)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.commit()
    return {'id': row.id, 'cadence': row.cadence, 'recipient_ids': row.recipient_ids}


class JournalTemplateIn(BaseModel):
    entity_id: int
    name: str = Field(min_length=2, max_length=120)
    narration: str = Field(default='', max_length=400)
    lines: list[ManualJournalLineIn] = Field(min_length=2, max_length=50)


class JournalUseIn(BaseModel):
    entry_date: str = Field(min_length=10, max_length=10)
    reference: str = Field(default='', max_length=120)
    request_key: str = Field(min_length=12, max_length=100)


class JournalReverseOnIn(BaseModel):
    reverse_on: str = Field(min_length=10, max_length=10)


class JournalImportIn(BaseModel):
    entity_id: int
    csv_text: str = Field(min_length=10, max_length=1_000_000)
    preview: bool = True
    batch_key: str | None = Field(default=None, min_length=8, max_length=80)


def _journal_for(db, user, mj_id):
    """A posted manual journal the person may see: refused when any line is on a project outside their reach."""
    from .db import FinanceManualJournal
    mj = db.get(FinanceManualJournal, mj_id)
    if mj is None or not mj.journal_id:
        raise HTTPException(404, 'Journal not found.')
    allowed = visible_project_ids(db, user)
    if allowed is not None:
        projects = set(db.scalars(select(GLLine.project_id).where(GLLine.journal_id == mj.journal_id, GLLine.project_id.is_not(None))))
        if projects - allowed:
            raise HTTPException(404, 'Journal not found.')
    return mj


@router.get('/journal-templates')
def list_journal_templates(entity_id: int | None = None, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    from . import journal_tools
    return {'templates': [{'id': t.id, 'entity_id': t.entity_id, 'name': t.name, 'narration': t.narration, 'lines': t.lines}
                          for t in journal_tools.my_templates(db, user, entity_id)]}


@router.post('/journal-templates')
def save_journal_template(v: JournalTemplateIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    from . import journal_tools
    try:
        row = journal_tools.save_template(db, user, entity_id=v.entity_id, name=v.name, narration=v.narration, lines=[l.model_dump() for l in v.lines])
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.commit()
    return {'id': row.id}


@router.post('/journal-templates/{template_id}/remove')
def remove_journal_template(template_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    from . import journal_tools
    try:
        journal_tools.retire_template(db, user, template_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.commit()
    return {'ok': True}


@router.post('/journal-templates/{template_id}/use')
def use_journal_template(template_id: int, v: JournalUseIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft a manual journal from a saved template for a chosen date. It still needs approval."""
    from . import journal_tools
    from .main import _manual_draft
    try:
        payload = journal_tools.template_payload(db, user, template_id, v.entry_date, v.reference, v.request_key)
        return _manual_draft(db, user, 'finance_manual_journal', payload, evidence='Manual journal drafted from a template', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/manual-journals/{manual_journal_id}/copy')
def copy_manual_journal(manual_journal_id: int, v: JournalUseIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft a new manual journal with the same lines as a posted one, on a new date."""
    from . import journal_tools
    from .main import _manual_draft
    mj = _journal_for(db, user, manual_journal_id)
    try:
        payload = journal_tools.copy_payload(db, user, mj.id, v.entry_date, v.request_key)
        return _manual_draft(db, user, 'finance_manual_journal', payload, evidence=f'Copied from journal {mj.reference or mj.id}', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/manual-journals/{manual_journal_id}/reverse-on')
def plan_journal_reversal(manual_journal_id: int, v: JournalReverseOnIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Plan a reversing journal for a later date. On that day the app drafts it for approval; it never posts by itself."""
    from . import journal_tools
    mj = _journal_for(db, user, manual_journal_id)
    try:
        row = journal_tools.schedule_reversal(db, user, mj.id, v.reverse_on)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.commit()
    return {'id': row.id, 'reverse_on': row.reverse_on}


@router.get('/manual-journals/{manual_journal_id}/print.pdf')
def print_manual_journal(manual_journal_id: int, user: User = Depends(permit(*AMOUNT_ROLES)), db: Session = Depends(get_db)):
    from . import journal_tools
    from .report_pdf import render_report_pdf
    from .chart_of_accounts import local_today
    mj = _journal_for(db, user, manual_journal_id)
    ent = db.get(AccountingEntity, mj.entity_id)
    pdf = render_report_pdf(db, journal_tools.print_data(db, mj), getattr(ent, 'name', '') or '', local_today().isoformat())
    return Response(content=pdf, media_type='application/pdf', headers={'Content-Disposition': f'inline; filename="journal-{mj.id}.pdf"'})


@router.post('/manual-journals/import')
def import_manual_journals(v: JournalImportIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Journals from a CSV (date, reference, narration, account, debit, credit). Preview first; the real run drafts one ticket for all."""
    from . import journal_tools
    try:
        journals = journal_tools.parse_import(db, v.entity_id, v.csv_text)
        if v.preview:
            return {'preview': True, 'journals': [{**j, 'total_paise': sum(l['amount_paise'] for l in j['lines'] if l['side'] == 'debit')} for j in journals]}
        if not v.batch_key:
            raise ValueError('A batch key is needed to import.')
        payloads = [{'entity_id': v.entity_id, 'entry_date': j['entry_date'], 'reference': j['reference'], 'narration': j['narration'], 'lines': j['lines'],
                     'idempotency_key': f'journal-import:{user.id}:{v.batch_key}:{n}'[:120]} for n, j in enumerate(journals)]
        t = _multi_item_ticket(db, user, 'finance_manual_journal', payloads, f'{len(payloads)} journals imported from a CSV')
        return {'ticket_id': t.id, 'journal_count': len(payloads), 'status': t.status}
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/reports/pnl')
def report_pnl(entity_id: int, project_id: int | None = None, date_from: str | None = None,
               date_to: str | None = None, user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """M3-5: Profit & Loss statement from posted GL lines (owner & accounts only)."""
    _report_dates(date_from, date_to)
    return _run_report(db, 'pnl', {'entity_id': entity_id, 'project_id': project_id, 'date_from': date_from, 'date_to': date_to})


@router.get('/reports/balance-sheet')
def report_balance_sheet(entity_id: int, as_of: str | None = None,
                         user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """M3-5: Balance Sheet from posted GL lines (owner & accounts only)."""
    _report_dates(as_of=as_of)
    return _run_report(db, 'balance_sheet', {'entity_id': entity_id, 'date_to': as_of})


@router.get('/reports/cash-flow')
def report_cash_flow(entity_id: int, project_id: int | None = None, date_from: str | None = None, date_to: str | None = None,
                     user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """M3-5: Cash Flow statement from posted bank and cash GL lines (owner & accounts only); optionally one project."""
    _report_dates(date_from, date_to)
    return _run_report(db, 'cash_flow', {'entity_id': entity_id, 'project_id': project_id, 'date_from': date_from, 'date_to': date_to}, user)


class RecurringEntryIn(BaseModel):
    entity_id: int
    entry_kind: str = Field(min_length=3, max_length=30)
    title: str = Field(min_length=2, max_length=120)
    cadence: str = Field(default='monthly', max_length=20)
    next_run_date: str = Field(min_length=10, max_length=10)
    payload_json: dict | None = None
    copy_from_id: StrictInt | None = None      # an existing bill, invoice or journal of this kind to repeat
    request_key: str | None = Field(default=None, max_length=120)


class AccountBudgetIn(BaseModel):
    entity_id: int
    account_id: int
    fiscal_year: str = Field(min_length=4, max_length=12)
    year_month: str = Field(min_length=7, max_length=7)
    budget_paise: int = Field(gt=0)
    project_id: int | None = None
    note: str = Field(default='', max_length=250)
    request_key: str | None = Field(default=None, max_length=120)


@router.get('/recurring')
def list_recurring_entries(entity_id: int | None = None, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-6: List approved recurring entry templates."""
    from .db import FinanceRecurringEntry
    from .chart_of_accounts import local_today
    today = local_today().isoformat()
    stmt = select(FinanceRecurringEntry).where(FinanceRecurringEntry.active.is_(True), ~recurring_entry_stopped()).order_by(FinanceRecurringEntry.id.desc())
    if entity_id is not None:
        stmt = stmt.where(FinanceRecurringEntry.entity_id == entity_id)
    return {'entries': [
        {'id': e.id, 'entity_id': e.entity_id, 'entry_kind': e.entry_kind, 'title': e.title,
         'cadence': e.cadence, 'next_run_date': period, 'due': period <= today,
         'starts_on': e.next_run_date, 'payload_json': e.payload_json}
        for e in db.scalars(stmt).all() for period in [due_period(db, e)]
    ]}


RECURRING_SOURCES = {'direct_bill': (FinanceDirectBill, 'invoice_number', 'bill_date', 'amount_paise', 'Bill'),
                     'sales_invoice': ('SalesInvoice', 'invoice_number', 'invoice_date', 'total_paise', 'Invoice'),
                     'manual_journal': ('FinanceManualJournal', 'reference', 'entry_date', 'total_paise', 'Journal'),
                     'expense': ('FinanceExpense', 'reference_number', 'date', 'amount_paise', 'Expense')}
ONE_OFF_KEYS = ('idempotency_key', 'request_key', 'quote_id', 'expense_ids', 'po_id', 'attachment_id', 'document_id',
                'receipt_id', 'receipt_ids', 'receipt_intake_id', 'suggested_vendor_name', 'site_expense', 'personal_payment',
                'retention_paise', 'retention_due_date', 'time_entry_ids')


def _source_model(kind: str):
    from . import db as models
    model = RECURRING_SOURCES[kind][0]
    return getattr(models, model) if isinstance(model, str) else model


def _source_hidden(db: Session, journal_id, allowed) -> bool:
    """True when the record's journal touches a project this person cannot see."""
    if allowed is None or journal_id is None:
        return False
    pids = set(db.scalars(select(GLLine.project_id).where(GLLine.journal_id == journal_id, GLLine.project_id.is_not(None))))
    return bool(pids - set(allowed))


def recurring_source_payload(db: Session, kind: str, record_id: int, entity_id: int, user: User) -> dict:
    """The saved entry's own approved details, minus what belongs to that one entry, ready to repeat."""
    from .db import ApprovalTicketItem
    from .recurring_budgets import ENTRY_KIND_TO_ITEM
    model, number_key = _source_model(kind), RECURRING_SOURCES[kind][1]
    row = db.get(model, record_id)
    if not row or row.entity_id != entity_id or row.journal_id is None or _source_hidden(db, row.journal_id, visible_project_ids(db, user)):
        raise ValueError('Choose a saved entry of this type in this company to repeat.')
    # An expense is its own approval item; the others name the ticket that made them.
    where = (ApprovalTicketItem.id == row.id) if kind == 'expense' else (ApprovalTicketItem.ticket_id == row.ticket_id)
    items = db.scalars(select(ApprovalTicketItem).where(where, ApprovalTicketItem.item_type == ENTRY_KIND_TO_ITEM[kind],
                                                        ApprovalTicketItem.status.in_(('approved', 'committed')))).all()
    if len(items) > 1:
        items = [i for i in items if str((i.after_data or {}).get(number_key) or '') == str(getattr(row, number_key) or '')]
    if len(items) != 1:
        raise ValueError('This entry\'s details could not be found. Fill the template by hand instead.')
    payload = {k: v for k, v in dict(items[0].after_data or {}).items() if k not in ONE_OFF_KEYS}
    payload['entity_id'] = entity_id
    return payload


@router.get('/recurring/sources')
def recurring_sources(entity_id: int, entry_kind: str, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Saved bills, invoices or journals of one company that a recurring template can copy, newest first."""
    from .approval_facts import day_words
    if entry_kind not in RECURRING_SOURCES:
        raise HTTPException(422, 'Entry kind must be direct_bill, sales_invoice, manual_journal or expense.')
    model, number_key, date_key, amount_key, word = RECURRING_SOURCES[entry_kind]
    model = _source_model(entry_kind)
    allowed = visible_project_ids(db, user)
    rows = db.scalars(select(model).where(model.entity_id == entity_id, model.journal_id.is_not(None))
                      .order_by(model.id.desc()).limit(100)).all()
    out = []
    for r in rows:
        if _source_hidden(db, r.journal_id, allowed):
            continue
        number = getattr(r, number_key) or f'#{r.id}'
        out.append({'id': r.id, 'label': f'{word} {number} · {day_words(getattr(r, date_key))} · {inr(getattr(r, amount_key))}'})
    return {'sources': out[:50]}


@router.post('/recurring')
def create_recurring_entry_draft(v: RecurringEntryIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-6: Draft a recurring entry template for approval (never auto-posts).
    copy_from_id repeats a saved bill, invoice or journal, so the template holds everything a draft needs."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key', 'copy_from_id'})
    try:
        if v.copy_from_id is not None:
            if v.entry_kind not in RECURRING_SOURCES:
                raise ValueError('Entry kind must be direct_bill, sales_invoice, manual_journal or expense.')
            payload['payload_json'] = recurring_source_payload(db, v.entry_kind, v.copy_from_id, v.entity_id, user)
        return _manual_draft(db, user, 'finance_recurring_entry', payload,
                             evidence='Recurring template drafted in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


# Which fields of each drafted entry carry its date, due date and number.
RECURRING_FIELDS = {'direct_bill': ('bill_date', 'due_date', 'invoice_number'),
                    'sales_invoice': ('invoice_date', 'due_date', 'invoice_number'),
                    'manual_journal': ('entry_date', None, 'reference'),
                    'expense': ('date', None, 'reference_number')}
CADENCE_MONTHS = {'monthly': 1, 'quarterly': 3, 'yearly': 12}


def next_period(day: str, cadence: str, steps: int = 1) -> str:
    """The same day `steps` cadences later, held to the month's last day (31 Jan -> 28 Feb, and 31 Mar after that)."""
    import calendar
    d = date.fromisoformat(day)
    months = d.month - 1 + CADENCE_MONTHS[cadence] * steps
    year, month = d.year + months // 12, months % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1])).isoformat()


RECURRING_EVIDENCE = 'Generated draft from recurring template #{id} for '


def recurring_drafts(db: Session, entry) -> list[tuple[str, str]]:
    """(period, status) for each draft this template has generated so far."""
    from .db import ApprovalTicketItem
    from .recurring_budgets import ENTRY_KIND_TO_ITEM
    prefix = RECURRING_EVIDENCE.format(id=entry.id)
    pattern = prefix.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    rows = db.execute(select(ChatMessage.content, ApprovalTicketItem.status)
                      .join(ApprovalTicketItem, ApprovalTicketItem.source_message_id == ChatMessage.id)
                      .where(ApprovalTicketItem.item_type == ENTRY_KIND_TO_ITEM[entry.entry_kind],
                             ChatMessage.session_id.like('form-%'), ChatMessage.content.like(pattern, escape='\\'))).all()
    return [(text[len(prefix):len(prefix) + 10], status) for text, status in rows]


def due_period(db: Session, entry, drafts: list[tuple[str, str]] | None = None) -> str:
    """The first period, from the template's start, with no live draft. A rejected draft frees its period again."""
    live = {period for period, status in (recurring_drafts(db, entry) if drafts is None else drafts) if status != 'rejected'}
    for step in range(600):   # counted from the start date, so a 31st stays the 31st after a short month
        period = next_period(entry.next_run_date, entry.cadence, step)
        if period not in live:
            break
    return period


def recurring_payload(entry, period: str) -> dict:
    """The template's entry dated for the period it is due, with a number of its own for that period."""
    payload = dict(entry.payload_json or {})
    date_key, due_key, number_key = RECURRING_FIELDS[entry.entry_kind]
    old = payload.get(date_key)
    if due_key and isinstance(old, str) and isinstance(payload.get(due_key), str):
        try:
            gap = date.fromisoformat(payload[due_key]) - date.fromisoformat(old)
            payload[due_key] = (date.fromisoformat(period) + gap).isoformat()
        except ValueError:
            pass
    payload[date_key] = period
    number = str(payload.get(number_key) or '').strip()
    if number and not number.endswith(period[:7]):
        payload[number_key] = f'{number}-{period[:7]}'[:120]
    return payload


class RecurringDraftIn(BaseModel):
    invoice_number: str = Field(default='', max_length=120)     # the number on this period's bill, for a supplier bill


@router.post('/recurring/{entry_id}/generate-draft')
def generate_recurring_draft(entry_id: int, v: RecurringDraftIn = RecurringDraftIn(), user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-6: Generate a DRAFT approval ticket from an approved recurring template (never posts directly).
    The draft is dated for the first period with no draft yet, so the template moves on period by period."""
    from .db import FinanceRecurringEntry
    from .main import _manual_draft
    from .recurring_budgets import ENTRY_KIND_TO_ITEM
    entry = db.get(FinanceRecurringEntry, entry_id)
    if not entry or not entry.active:
        raise HTTPException(404, 'Recurring entry not found.')
    if not recurring_entry_running(db, entry):
        raise HTTPException(409, 'This recurring template has been stopped, so it makes no new drafts.')
    item_type = ENTRY_KIND_TO_ITEM[entry.entry_kind]
    drafts = recurring_drafts(db, entry)
    period = due_period(db, entry, drafts)
    from .chart_of_accounts import local_today
    if period > local_today().isoformat():
        # Like Zoho's recurring bills: the next copy is made on its own day. A copy dated ahead could not be approved,
        # because bills and journals cannot be posted with a future date.
        raise HTTPException(422, f'The next copy of this template is due on {period}. It can be drafted on or after that day.')
    tries = sum(1 for p, status in drafts if p == period and status == 'rejected')
    payload = recurring_payload(entry, period)
    if entry.entry_kind == 'direct_bill' and v.invoice_number.strip():
        payload['invoice_number'] = v.invoice_number.strip()
    if item_type == 'finance_manual_journal' and 'idempotency_key' not in payload:
        payload['idempotency_key'] = f'rec:{entry.id}:{period}'
    if item_type == 'finance_expense':
        payload.pop('entity_id', None)   # an expense takes its company from the accounts on it
        payload['request_key'] = f'rec:{entry.id}:{period}:{tries}'
    try:
        res = _manual_draft(db, user, item_type, payload, request_key=f'recurring:{entry.id}:{period}:{tries}',
                            evidence=RECURRING_EVIDENCE.format(id=entry.id) + f'{period}: {entry.title}')
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {**res, 'period': period, 'next_run_date': due_period(db, entry)}


@router.post('/account-budgets')
def create_account_budget_draft(v: AccountBudgetIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-6: Draft a monthly account-level budget for approval."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'finance_account_budget', payload,
                             evidence='Monthly account budget drafted in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class BudgetYearIn(BaseModel):
    entity_id: int
    account_id: int
    start_year: int
    annual_paise: int | None = None
    monthly_paise: list[int] | None = None
    project_id: int | None = None
    note: str = Field(default='', max_length=250)


class BudgetCopyIn(BaseModel):
    entity_id: int
    from_year: int
    to_year: int
    rise_bps: int = 0
    project_id: int | None = None


@router.get('/account-budgets/year')
def saved_year_budgets(entity_id: int, start_year: int, project_id: int | None = None,
                       user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """The budgets already set for a financial year, so the form that sets one can show them."""
    from .budget_tools import year_budgets
    try:
        return year_budgets(db, entity_id, start_year, project_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/account-budgets/year')
def create_year_budget_draft(v: BudgetYearIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft a whole financial year of monthly budgets for one account as one ticket."""
    from .budget_tools import year_payloads
    try:
        payloads = year_payloads(v.entity_id, v.account_id, v.start_year, annual_paise=v.annual_paise, monthly_paise=v.monthly_paise, note=v.note, project_id=v.project_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    t = _multi_item_ticket(db, user, 'finance_account_budget', payloads, f'{len(payloads)} monthly budgets for one account')
    return {'ticket_id': t.id, 'budget_count': len(payloads), 'status': t.status}


@router.post('/account-budgets/copy-year')
def copy_year_budget_draft(v: BudgetCopyIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft next year's budgets from this year's, each raised by a percentage, as one ticket."""
    from .budget_tools import copy_payloads
    try:
        payloads = copy_payloads(db, v.entity_id, v.from_year, v.to_year, rise_bps=v.rise_bps, project_id=v.project_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    t = _multi_item_ticket(db, user, 'finance_account_budget', payloads, f'{len(payloads)} budgets copied to the next financial year')
    return {'ticket_id': t.id, 'budget_count': len(payloads), 'status': t.status}


@router.get('/reports/budget-vs-actual')
def report_budget_vs_actual(entity_id: int, year_month: str,
                            user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """M3-6: Account-level Budget vs. Actual report from posted GL lines."""
    from .recurring_budgets import budget_vs_actual
    try:
        if len(year_month) != 7:
            raise ValueError
        date.fromisoformat(year_month + '-01')
    except ValueError:
        raise HTTPException(422, 'The month must be written as YYYY-MM, like 2026-08.')
    try:
        return budget_vs_actual(db, entity_id, year_month)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.get('/reports/trial-balance')
def report_trial_balance(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                         user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Trial Balance with Opening, Period, and Closing Dr/Cr from posted GL lines."""
    _report_dates(date_from, date_to)
    return _run_report(db, 'trial_balance', {'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to})


@router.get('/reports/moved-entries')
def report_moved_entries(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                         user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Entries that an approved correction moved from one account to another."""
    _report_dates(date_from, date_to)
    return _run_report(db, 'moved_entries', {'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to})


@router.get('/reports/project-profitability')
def report_project_profitability(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                                 user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Job-costing report: Revenue, COGS, Gross Profit, Operating Expenses, and Net Margin per project."""
    _report_dates(date_from, date_to)
    from .financial_statements import project_profitability
    try:
        return project_profitability(db, entity_id, date_from=date_from, date_to=date_to)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.get('/reports/ap-ageing')
def report_ap_ageing(entity_id: int, as_of: str | None = None,
                     user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Accounts Payable ageing: what is owed to each supplier, by days past the bill's due date, today or as of a day."""
    _report_dates(as_of=as_of)
    return _run_report(db, 'ap_ageing', {'entity_id': entity_id, 'date_to': as_of}, user)


@router.get('/reports/ar-ageing')
def report_ar_ageing(entity_id: int, as_of: str | None = None,
                     user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Accounts Receivable ageing across open client invoices."""
    _report_dates(as_of=as_of)
    return _run_report(db, 'ar_ageing', {'entity_id': entity_id, 'date_to': as_of}, user)


@router.get('/reports/sales-by-client')
def report_sales_by_client(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                           user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Sales by client: invoices dated in the range, less credit notes, and what is still owed on them."""
    _report_dates(date_from, date_to)
    from .party_reports import sales_by_client
    try:
        return sales_by_client(db, entity_id, date_from=date_from, date_to=date_to)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/reports/purchases-by-supplier')
def report_purchases_by_supplier(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                                 user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Purchases by supplier: bills dated in the range, less supplier credits, and what is still owed on them."""
    _report_dates(date_from, date_to)
    from .party_reports import purchases_by_supplier
    try:
        return purchases_by_supplier(db, entity_id, date_from=date_from, date_to=date_to)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/reports/gstr1')
def report_gstr1(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                 user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """GSTR-1 outward supplies summary (B2B, B2C, Credit Notes)."""
    _report_dates(date_from, date_to)
    return _run_report(db, 'gstr1', {'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to}, user)


@router.get('/reports/gstr3b')
def report_gstr3b(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                  user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """GSTR-3B output tax vs eligible ITC summary."""
    _report_dates(date_from, date_to)
    return _run_report(db, 'gstr3b', {'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to}, user)


@router.get('/reports/tds-register')
def report_tds_register(entity_id: int, date_from: str | None = None, date_to: str | None = None,
                        user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Section-wise and vendor-wise TDS Payable register."""
    _report_dates(date_from, date_to)
    return _run_report(db, 'tds_register', {'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to}, user)


@router.get('/reports/export.csv')
def report_export_csv(entity_id: int, kind: str, date_from: str | None = None, date_to: str | None = None,
                      as_of: str | None = None, project_id: int | None = None,
                      year_month: str | None = Query(default=None, pattern=r'^[0-9]{4}-(0[1-9]|1[0-2])$'),
                      user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Export financial or tax reports as CSV for the accountant/CA."""
    _report_dates(date_from, date_to, as_of)
    from .financial_statements import (balance_sheet, cash_flow_statement, profit_and_loss, project_profitability,
                                       report_to_csv, trial_balance_report, moved_entries_report)
    from .recurring_budgets import budget_vs_actual
    from .sales_receipts import ar_ageing
    from .party_reports import purchases_by_supplier, sales_by_client
    from .tax_engine import gstr1_summary, gstr3b_summary, tds_payable_register

    by_date_range = {
        'sales-by-client': sales_by_client, 'purchases-by-supplier': purchases_by_supplier,
        'trial-balance': trial_balance_report, 'moved-entries': moved_entries_report, 'project-profitability': project_profitability,
        'cash-flow': cash_flow_statement, 'gstr1': gstr1_summary, 'gstr3b': gstr3b_summary,
        'tds': tds_payable_register, 'tds-register': tds_payable_register,
    }
    try:
        if kind == 'pnl':
            data = profit_and_loss(db, entity_id, project_id=project_id, date_from=date_from, date_to=date_to)
        elif kind == 'balance-sheet':
            data = balance_sheet(db, entity_id, as_of=as_of or date_to)
        elif kind == 'ar-ageing':
            data = ar_ageing(db, entity_id, as_of=as_of or date_to)
        elif kind == 'ap-ageing':
            data = ap_ageing(db, entity_id, as_of=as_of or date_to)
        elif kind == 'budget-vs-actual':
            if not year_month:
                raise HTTPException(422, 'Choose a budget month to export.')
            data = budget_vs_actual(db, entity_id, year_month)
        elif kind == 'cash-flow':
            data = cash_flow_statement(db, entity_id, project_id=project_id, date_from=date_from, date_to=date_to)
        elif kind in by_date_range:
            data = by_date_range[kind](db, entity_id, date_from=date_from, date_to=date_to)
        else:
            raise HTTPException(422, f'Unsupported CSV export kind: {kind}')
        body = report_to_csv(kind, data)
    except (ValueError, LookupError) as exc:
        raise HTTPException(404, str(exc))
    if kind == 'budget-vs-actual':
        period = year_month
    elif kind in ('balance-sheet', 'ar-ageing', 'ap-ageing'):
        period = f'as_of_{as_of or date_to or _today().isoformat()}'
    else:
        period = f'{date_from or "start"}_to_{date_to or "latest"}'
    return Response(content=body, media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="studioos-{kind}-{entity_id}-{period}.csv"'})


@router.get('/banks/{bank_id}/brs')
def bank_brs(bank_id: int, as_of: str | None = None,
             user: User = Depends(permit(*BOOKS_ROLES)), db: Session = Depends(get_db)):
    """Formal Bank Reconciliation Statement (Book Balance vs Statement Balance)."""
    from .bank_feed import bank_reconciliation_statement
    if as_of:
        # Dates are compared as text below, so a badly written one (2026-4-1) would quietly give a wrong statement.
        try:
            if len(as_of) != 10:
                raise ValueError
            date.fromisoformat(as_of)
        except ValueError:
            raise HTTPException(422, 'The As of date must be a real day written as YYYY-MM-DD, like 2026-11-30.')
    from .bank_periods import require_bank_visible
    require_bank_visible(db, user, bank_id)
    try:
        return bank_reconciliation_statement(db, bank_id, as_of=as_of)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


class DirectBillAllocateIn(BaseModel):
    bill_id: int
    source_kind: str = Field(min_length=3, max_length=20)
    source_id: int
    amount_paise: int = Field(gt=0)
    allocation_date: str = Field(min_length=10, max_length=10)
    idempotency_key: str | None = Field(default=None, max_length=120)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/bills/allocate')
def allocate_direct_bill_draft(v: DirectBillAllocateIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft an allocation of a supplier advance or vendor credit against a direct bill."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    if not payload.get('idempotency_key'):
        payload['idempotency_key'] = f'alloc:{v.bill_id}:{v.source_kind}:{v.source_id}:{uuid.uuid4().hex[:8]}'
    try:
        return _manual_draft(db, user, 'finance_allocate_direct_bill', payload,
                             evidence=f'Allocate {v.source_kind} #{v.source_id} to bill #{v.bill_id}', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class OpenAccountIn(BaseModel):
    entity_id: int
    name: str = Field(min_length=2, max_length=180)
    account_type: str = Field(default='', max_length=32)
    parent_id: int | None = None
    code: str | None = Field(default=None, max_length=30)
    display_code: str | None = Field(default=None, max_length=30)
    description: str = Field(default='', max_length=300)
    is_group: bool = False
    masked_identifier: str | None = Field(default=None, max_length=40)
    kind: str | None = Field(default=None, max_length=10)   # 'card' opens a bank-feed account that is a credit card (a liability)
    request_key: str | None = Field(default=None, max_length=120)


class UpdateAccountIn(BaseModel):
    entity_id: int
    account_id: int
    parent_id: int | None = None
    account_type: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=300)
    is_active: bool | None = None
    name: str | None = Field(default=None, max_length=180)
    display_code: str | None = Field(default=None, max_length=30)
    aliases_add: list[str] | None = None
    aliases_remove: list[str] | None = None
    masked_identifier: str | None = Field(default=None, max_length=40)
    is_group: bool | None = None
    why: str = Field(default='', max_length=400)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/accounts')
def open_account_draft(v: OpenAccountIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    """Draft a new Zoho-style account, sub-account, group, bank account, or credit card."""
    from .main import _manual_draft
    try:
        if v.account_type == 'bank' and not v.is_group:
            payload = {
                'entity_id': v.entity_id, 'name': v.name,
                'masked_identifier': v.masked_identifier or '',
                'code': v.code, 'parent_id': v.parent_id, 'description': v.description, 'kind': v.kind,
            }
            payload = {k: val for k, val in payload.items() if val is not None}
            return _manual_draft(db, user, 'finance_open_bank_account', payload,
                                 evidence=f'Open bank account {v.name}', request_key=v.request_key)
        payload = {
            'entity_id': v.entity_id, 'name': v.name, 'account_type': v.account_type,
            'parent_id': v.parent_id, 'code': v.code, 'display_code': v.display_code, 'description': v.description, 'is_group': v.is_group,
        }
        payload = {k: val for k, val in payload.items() if val is not None}
        return _manual_draft(db, user, 'finance_open_account', payload,
                             evidence=f'Open account {v.name} ({v.account_type or "sub-account"})', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/accounts/update')
def update_account_draft(v: UpdateAccountIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    """Draft an account update (reparent, change account type, edit description, or archive)."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'}, exclude_unset=True)
    try:
        return _manual_draft(db, user, 'finance_update_account', payload,
                             evidence=f'Update account #{v.account_id}', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class MoveEntriesIn(BaseModel):
    entity_id: int
    from_account_id: int
    to_account_id: int
    line_ids: list[int] = Field(min_length=1, max_length=500)
    date_rule: str = Field(default='original', max_length=10)
    reason: str = Field(min_length=10, max_length=400)
    idempotency_key: str | None = Field(default=None, max_length=120)
    request_key: str | None = Field(default=None, max_length=120)


class MergeAccountsIn(BaseModel):
    entity_id: int
    from_account_id: int
    into_account_id: int
    date_rule: str = Field(default='original', max_length=10)
    reason: str = Field(min_length=10, max_length=400)
    idempotency_key: str | None = Field(default=None, max_length=120)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/accounts/move-entries')
def move_entries_draft(v: MoveEntriesIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    """Draft a move of chosen entries from one account to another. Posts only after approval, by a second person."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'}, exclude_none=True)
    try:
        from .chart_of_accounts import validate as _coa_validate
        _coa_validate(db, 'finance_move_entries', payload, None, actor=user)   # project access needs the person drafting
        return _manual_draft(db, user, 'finance_move_entries', payload, evidence=f'Move {len(v.line_ids)} entries', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/accounts/merge')
def merge_accounts_draft(v: MergeAccountsIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'}, exclude_none=True)
    try:
        from .chart_of_accounts import validate as _coa_validate
        _coa_validate(db, 'finance_merge_accounts', payload, None, actor=user)
        return _manual_draft(db, user, 'finance_merge_accounts', payload, evidence='Merge accounts', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class BulkAccountsIn(BaseModel):
    entity_id: int
    account_ids: list[int] = Field(min_length=1, max_length=200)
    action: str = Field(max_length=20)
    value: int | str | None = None


class ImportAccountsIn(BaseModel):
    entity_id: int
    csv_text: str = Field(max_length=1_100_000)
    columns: dict[str, str] | None = None
    evidence_document_id: int | None = None


def _multi_item_ticket(db, user, kind, payloads, note):
    """One ticket holding one item for each payload; the first refused item cancels the whole draft."""
    from .tickets import add_proposal, validate_item
    sess = ChatSession(id=str(uuid.uuid4()), user_id=user.id, pending=None)
    db.add(sess)
    db.flush()
    msg = ChatMessage(session_id=sess.id, user_id=user.id, speaker='user', content=note)
    db.add(msg)
    db.flush()
    ticket = None
    try:
        for p in payloads:
            ticket, item = add_proposal(db, sess, kind, p, msg.id, provider='form')
            validate_item(db, item)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    db.commit()
    return ticket


class ChartSettingsIn(BaseModel):
    entity_id: int
    auto_codes: bool = False
    require_code: bool = False
    code_series: dict[str, dict[str, int | str]] = Field(default_factory=dict)
    why: str = Field(default='', max_length=400)
    request_key: str | None = Field(default=None, max_length=120)


class DefaultAccountIn(BaseModel):
    entity_id: int
    purpose: str = Field(max_length=60)
    account_id: int
    why: str = Field(default='', max_length=400)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/chart-settings')
def chart_settings_draft(v: ChartSettingsIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, 'finance_chart_settings', v.model_dump(exclude={'request_key'}), evidence='Account code rules', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/default-accounts')
def default_account_draft(v: DefaultAccountIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, 'finance_default_account', v.model_dump(exclude={'request_key'}), evidence='Default account', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/opening-balances/csv')
def opening_balances_from_csv(v: ImportAccountsIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    """Fill the opening-balance grid from a file. Nothing is drafted here; the person reviews the grid and sends it for approval."""
    from .chart_bulk import opening_csv
    try:
        return opening_csv(db, v.entity_id, v.csv_text)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/accounts/bulk/preview')
def bulk_accounts_preview(v: BulkAccountsIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    from .chart_bulk import bulk_preview
    try:
        return bulk_preview(db, v.entity_id, v.account_ids, v.action, v.value, actor=user)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/accounts/bulk')
def bulk_accounts_draft(v: BulkAccountsIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    """One ticket with one item per account. If any account is refused, nothing is drafted."""
    from .chart_bulk import bulk_preview, bulk_payloads
    try:
        preview = bulk_preview(db, v.entity_id, v.account_ids, v.action, v.value, actor=user)
        if preview['cannot_change']:
            first = next(r for r in preview['accounts'] if not r['ok'])
            raise ValueError(f'{preview["cannot_change"]} of {len(v.account_ids)} accounts cannot be changed. For example "{first["name"]}": {first["reason"]}')
        payloads = bulk_payloads(v.entity_id, v.account_ids, v.action, v.value, db)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    ticket = _multi_item_ticket(db, user, 'finance_update_account', payloads, f'Bulk change of {len(payloads)} accounts: {v.action}')
    return {'ticket_id': ticket.id, 'changed_count': len(payloads), 'status': ticket.status}


@router.get('/accounts/export.csv')
def export_accounts_csv(entity_id: int, view: str = 'all', user: User = Depends(permit(*MONEY_READ_ROLES)), db: Session = Depends(get_db)):
    from fastapi.responses import Response
    from .chart_bulk import export_csv
    try:
        text = export_csv(db, entity_id, view, amounts=user.role in AMOUNT_ROLES)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return Response(text, media_type='text/csv', headers={'Content-Disposition': 'attachment; filename="chart-of-accounts.csv"'})


@router.post('/accounts/import/preview')
def import_accounts_preview(v: ImportAccountsIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    from .chart_bulk import import_preview
    try:
        out = import_preview(db, v.entity_id, v.csv_text, v.columns, actor=user)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    out.pop('payloads')
    return out


@router.post('/accounts/import/draft')
def import_accounts_draft(v: ImportAccountsIn, user: User = Depends(permit(*CHART_EDIT_ROLES)), db: Session = Depends(get_db)):
    """One ticket for every new account in the file. Import never creates a balance or a journal."""
    from .chart_bulk import import_preview
    try:
        out = import_preview(db, v.entity_id, v.csv_text, v.columns, actor=user)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if out['counts']['error']:
        raise HTTPException(422, f'{out["counts"]["error"]} rows have a problem. Fix them or remove them from the file first.')
    if not out['payloads']:
        raise HTTPException(422, 'There is nothing new in this file')
    ticket = _multi_item_ticket(db, user, 'finance_open_account', out['payloads'], f'Import of {len(out["payloads"])} accounts')
    return {'ticket_id': ticket.id, 'new_count': len(out['payloads']), 'skipped_count': out['counts']['same name'], 'status': ticket.status}


class ZohoPartyIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    phone: str = Field(default='', max_length=20)
    email: str = Field(default='', max_length=120)
    gst_treatment: str | None = Field(default=None, max_length=30)     # not chosen: a GSTIN says registered
    gstin: str = Field(default='', max_length=15)
    pan: str = Field(default='', max_length=10)
    state_code: str = Field(default='', max_length=2)
    billing_address: str = Field(default='', max_length=300)
    shipping_address: str = Field(default='', max_length=300)
    payment_terms_days: int = Field(default=DEFAULT_PAYMENT_TERMS_DAYS, ge=0, le=365)
    default_tds_section: str = Field(default='', max_length=16)
    bank_account_name: str = Field(default='', max_length=120)
    bank_ifsc: str = Field(default='', max_length=11)
    bank_masked_number: str = Field(default='', max_length=40)
    trade: str = Field(default='', max_length=120)
    request_key: str | None = Field(default=None, max_length=120)


class PartyEditIn(BaseModel):
    """Only the fields that changed. A client's new name and phone also show on its projects once approved."""
    model_config = {'extra': 'forbid'}
    name: str | None = Field(default=None, min_length=2, max_length=200)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=120)
    gst_treatment: str | None = Field(default=None, max_length=30)
    gstin: str | None = Field(default=None, max_length=15)
    pan: str | None = Field(default=None, max_length=10)
    state_code: str | None = Field(default=None, max_length=2)
    billing_address: str | None = Field(default=None, max_length=300)
    shipping_address: str | None = Field(default=None, max_length=300)
    bank_account_name: str | None = Field(default=None, max_length=120)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    default_tds_section: str | None = Field(default=None, max_length=16)
    bank_ifsc: str | None = Field(default=None, max_length=11)
    bank_masked_number: str | None = Field(default=None, max_length=40)
    trade: str | None = Field(default=None, max_length=120)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/parties/{party_id}/edit')
def edit_party_draft(party_id: int, v: PartyEditIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft a change to a client's or supplier's details (BOOKS_PROJECTS_GAPS A7). A person approves it."""
    from .main import _manual_draft
    party = db.get(Party, party_id)
    if not party or party.deleted_at:
        raise HTTPException(404, 'Contact not found')
    kind = 'update_client' if party.kind in CLIENT_KINDS else 'update_vendor'
    # Only the fields that were sent. A field sent empty (null) was cleared on purpose: text becomes empty and payment
    # terms go back to the usual terms, as when a contact is made without them. A name and GST treatment stay required.
    changes = v.model_dump(exclude={'request_key'}, exclude_unset=True)
    if 'name' in changes and changes['name'] is None:
        raise HTTPException(422, 'Enter a name for this contact (at least 2 characters).')
    if 'gst_treatment' in changes and changes['gst_treatment'] is None:
        raise HTTPException(422, 'Choose a GST treatment for this contact.')
    changes = {k: (DEFAULT_PAYMENT_TERMS_DAYS if k == 'payment_terms_days' else '') if val is None else val
               for k, val in changes.items()}
    if kind == 'update_client':
        changes = {k: val for k, val in changes.items() if k not in ('default_tds_section', 'bank_account_name', 'bank_ifsc', 'bank_masked_number')}
    changes = {k: val for k, val in changes.items() if getattr(party, k, None) != val}
    if not changes:
        raise HTTPException(422, 'Nothing has changed.')
    # The checks need the whole record: a GSTIN can only be left out when the GST treatment allows it.
    full = {'name': party.name, 'gst_treatment': party.gst_treatment, 'gstin': party.gstin, **changes, 'id': party.id}
    try:
        return _manual_draft(db, user, kind, full, evidence=f'Contact details of {party.name} edited in Books',
                             request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/vendors')
def create_vendor_draft(v: ZohoPartyIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft a new Zoho-style vendor profile with GST treatment, PAN, TDS section, and bank details."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'create_vendor', payload,
                             evidence=f'New vendor {v.name} drafted in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/clients')
def create_client_draft(v: ZohoPartyIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft a new Zoho-style client profile with GST treatment, PAN, billing address, and payment terms."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key', 'default_tds_section', 'bank_account_name', 'bank_ifsc', 'bank_masked_number'})
    try:
        return _manual_draft(db, user, 'create_client', payload,
                             evidence=f'New client {v.name} drafted in Books', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/purchase-orders/{po_id}/pdf')
def purchase_order_pdf(po_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Download an A4 Purchase Order PDF for an approved PO."""
    import re
    from .access import require_project_access
    from .purchase_pdfs import render_purchase_order_pdf
    po = db.get(FinancePurchaseOrder, po_id)
    if po is None:
        raise HTTPException(404, 'Purchase order not found.')
    require_project_access(db, user, po.project_id)
    try:
        pdf = render_purchase_order_pdf(db, po_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    safe_no = re.sub(r'[^A-Za-z0-9._-]+', '_', po.po_number or str(po.id))[:80]
    return Response(content=pdf, media_type='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="po-{safe_no}.pdf"'})


def _posted_bill_for(db: Session, user: User, bill_id: int) -> FinanceDirectBill:
    """The posted bill, or 404/403 when it is missing or touches a project this person may not see."""
    bill = db.get(FinanceDirectBill, bill_id)
    if bill is None or not bill.journal_id:
        raise HTTPException(404, 'Posted supplier bill not found.')
    allowed = visible_project_ids(db, user)
    if allowed is not None:
        pids = [p for p in db.scalars(select(FinanceDirectBillLine.project_id).where(FinanceDirectBillLine.bill_id == bill.id)).all() if p is not None]
        if any(p not in allowed for p in pids):
            raise HTTPException(403, 'You do not have access to a project on this bill.')
    return bill


@router.get('/bills/{bill_id}/pdf')
def supplier_bill_pdf(bill_id: int, payments: bool | None = Query(None),
                      user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Download an A4 Supplier Bill PDF with GST and TDS breakdown. ?payments=true adds the payment history
    (left out, it follows the default chosen in Settings)."""
    import re
    from .purchase_pdfs import render_supplier_bill_pdf
    bill = _posted_bill_for(db, user, bill_id)
    try:
        pdf = render_supplier_bill_pdf(db, bill_id, show_payments=payments)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    safe_no = re.sub(r'[^A-Za-z0-9._-]+', '_', bill.invoice_number or str(bill.id))[:80]
    return Response(content=pdf, media_type='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="bill-{safe_no}.pdf"'})


@router.get('/month-end')
def month_end_checklist(entity_id: int, year_month: str = Query(pattern=r'^\d{4}-(0[1-9]|1[0-2])$'),
                        user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Read-only month-end checklist for one company and month."""
    from .month_end import month_checklist
    try:
        return month_checklist(db, entity_id, year_month, _today().isoformat())
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.get('/bills/{bill_id}/copy-template')
def supplier_bill_copy_template(bill_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """What the New supplier bill form needs to start a copy of a posted bill. It is only a starting point: the person enters the
    new invoice number and dates, and the copy goes for approval like any other bill. The purchase order link is not copied."""
    bill = _posted_bill_for(db, user, bill_id)
    lines = db.scalars(select(FinanceDirectBillLine).where(FinanceDirectBillLine.bill_id == bill.id).order_by(FinanceDirectBillLine.id)).all()
    return {'copied_from': bill.invoice_number, 'entity_id': bill.entity_id, 'supplier_id': bill.supplier_id,
            'supply_type': bill.supply_type or 'intra', 'tds_section': bill.tds_section or '', 'tds_paise': bill.tds_paise or 0,
            'payment_terms_days': bill.payment_terms_days,
            'lines': [{'account_id': ln.account_id, 'project_id': ln.project_id, 'description': ln.description or '',
                       'amount_paise': ln.amount_paise, 'tax_rate_bps': ln.tax_rate_bps or 0,
                       'quantity': (ln.quantity_milli / 1000 if ln.quantity_milli else ln.quantity),
                       'unit_rate_paise': ln.unit_rate_paise, 'item_id': ln.item_id} for ln in lines]}


@router.get('/bills/{bill_id}/payment-history')
def supplier_bill_payment_history(bill_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Every payment, credit and advance applied to one supplier bill, with how many part-payments were made."""
    from .bookkeeping_share import compose_message, share_block
    from .paid_through import list_accounts
    from .bill_payment_drafts import payment_availability, pending_payment_totals
    from .document_details import bill_details
    from .pdf_branding import bill_payment_history, load_brand
    bill = _posted_bill_for(db, user, bill_id)
    hist = bill_payment_history(db, bill_id)
    hist = {**hist, **payment_availability({'direct_bill': True, 'id': bill.id, 'owed_paise': hist['owed_paise']},
                                           pending_payment_totals(db))}
    from .retention import position, terms
    now = position(hist['owed_paise'], terms(db, 'finance_direct_bill', [bill]).get(bill.id), bill.due_date, _today().isoformat())
    hist.update(due_now_paise=max(0, hist['available_payment_paise'] - now['held_paise']), held_paise=now['held_paise'], held_until=now['held_until'])
    vendor = db.get(Party, bill.supplier_id)
    company = db.get(AccountingEntity, bill.entity_id)
    subject, body = compose_message('bill', party=vendor.name if vendor else '', company=company.name if company else '',
                                    number=bill.invoice_number, total=hist['total_paise'], owed=hist['owed_paise'], due_date=bill.due_date)
    accounts = [{'id': a['id'], 'name': a['name']} for a in list_accounts(db, bill.entity_id, user) if a.get('kind') in ('bank', 'cash')]
    from .expense_images import for_record
    return {**hist, 'show_by_default': load_brand(db)['show_payments_default'], 'entity_id': bill.entity_id,
            'accounts': accounts, 'today': _today().isoformat(), 'share': share_block(vendor, subject, body),
            'doc_date': bill.bill_date,   # the pay form's earliest date: a payment can't be dated before its bill
            'attachments': for_record(db, 'direct_bill', bill.id), 'details': bill_details(db, bill)}


PAYMENT_PDF_KIND = {'direct_bill_payment': 'direct', 'supplier_payment': 'po', 'supplier_cash_payment': 'po_cash'}


def _payment_access(db: Session, user: User, payment_id: int, kind: str) -> None:
    """Same project rule for the voucher and the remittance advice: you need access to the project the payment is for."""
    if kind not in ('direct', 'po', 'po_cash'):
        raise HTTPException(422, 'Payment kind must be direct, po or po_cash.')
    allowed = visible_project_ids(db, user)
    if allowed is None:
        return
    if kind == 'direct':
        pay = db.get(FinanceDirectBillPayment, payment_id)
        if pay is None or not pay.journal_id:
            raise HTTPException(404, 'Posted direct bill payment not found.')
        pids = [p for p in db.scalars(select(FinanceDirectBillLine.project_id).where(FinanceDirectBillLine.bill_id == pay.bill_id)).all() if p is not None]
        if any(p not in allowed for p in pids):
            raise HTTPException(403, 'You do not have access to a project on this payment.')
    else:
        # Bank and cash payments on purchase-order bills are numbered separately, so the kind says which one this is.
        pay = db.get(FinanceSupplierCashPayment if kind == 'po_cash' else FinanceSupplierPayment, payment_id)
        if pay is None or not pay.journal_id:
            raise HTTPException(404, 'Posted supplier payment not found.')
        bill = db.get(FinanceSupplierBill, pay.bill_id)
        po = db.get(FinancePurchaseOrder, bill.po_id) if bill else None
        if po and po.project_id not in allowed:
            raise HTTPException(403, 'You do not have access to the project on this payment.')


@router.get('/payments/{payment_id}/pdf')
def payment_voucher_pdf(payment_id: int, kind: str = 'direct',
                        user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Download an A4 Payment Voucher (the internal record of one supplier payment)."""
    from .purchase_pdfs import render_payment_voucher_pdf
    _payment_access(db, user, payment_id, kind)
    try:
        pdf = render_payment_voucher_pdf(db, payment_id, kind=kind)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return Response(content=pdf, media_type='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="payment-voucher-{payment_id}.pdf"'})


@router.get('/payments/{payment_id}/remittance.pdf')
def payment_remittance_pdf(payment_id: int, kind: str = 'direct',
                           user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Download a Remittance Advice: the letter to the supplier about one payment (no internal numbers on it)."""
    from .purchase_pdfs import render_remittance_pdf
    _payment_access(db, user, payment_id, kind)
    try:
        pdf = render_remittance_pdf(db, payment_id, kind=kind)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return Response(content=pdf, media_type='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="remittance-advice-{payment_id}.pdf"'})


@router.get('/projects/{project_id}/accounting')
def project_accounting(project_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Relational project accounting view: linked company/client, budget vs actuals, POs, bills, invoices, and P&L."""
    from .access import require_project_access
    from .financial_statements import project_accounting_summary
    proj = db.get(Project, project_id)
    if proj is None or proj.deleted_at:
        raise HTTPException(404, 'Project not found.')
    require_project_access(db, user, proj.id)
    try:
        from .expense_images import for_records

        result = project_accounting_summary(db, proj.id)
        orders = result['purchase_orders']
        receipts = for_records(db, [('purchase_order', order['id']) for order in orders])
        for order in orders:
            order['attachments'] = receipts.get(('purchase_order', order['id']), [])
        return result
    except ValueError as exc:
        raise HTTPException(404, str(exc))
