"""A supplier's statement of account for a period, like Zoho Books (fictional data in tests only).

What the company owed the supplier when the period began, every bill, payment, advance applied and supplier credit in
the period with the balance after each, and what was owed at the end. The opening and closing balances come from
bill_rows with as_of, the same figures the payables screens use, less supplier credits not yet used on a bill."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import (FinanceAdvanceAllocation, FinanceCashAdvanceAllocation, FinanceDirectBillAllocation,
                 FinanceDirectBillPayment, FinanceReversal, FinanceSupplierCashPayment, FinanceSupplierPayment,
                 FinanceSupplierRefund, FinanceVendorCredit, GLJournal)
from .books_extras import live_direct_bill_allocation


def _reversed(journal_id):
    return select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_id).exists()


def _journal_day(journal: GLJournal | None) -> str:
    if journal is None:
        return ''
    if journal.entry_date:
        return str(journal.entry_date)[:10]
    return journal.posted_at.date().isoformat() if journal.posted_at else ''


def supplier_account(db: Session, supplier_id: int, *, allowed_projects=None,
                     date_from: str | None = None, date_to: str | None = None) -> dict:
    from .books_routes import _today, bill_rows
    if date_from and date_to and date_from > date_to:
        raise ValueError('The From date must be on or before the To date.')
    today = _today()

    def owed_on(day: str | None) -> int:
        rows = bill_rows(db, date.fromisoformat(day) if day else today, supplier_id=supplier_id,
                         allowed_projects=allowed_projects, as_of=day)
        return sum(r['owed_paise'] for r in rows)

    # A supplier credit not tied to a bill lowers what is owed the day it is dated. Applying it to a bill later only
    # moves it onto that bill, so it is counted once, on its own date, and its applications are left out below.
    loose_where = [FinanceVendorCredit.supplier_id == supplier_id, FinanceVendorCredit.bill_id.is_(None),
                   FinanceVendorCredit.journal_id.is_not(None), ~_reversed(FinanceVendorCredit.journal_id)]
    loose = [vc for vc in db.scalars(select(FinanceVendorCredit).where(*loose_where).order_by(FinanceVendorCredit.id))
             if allowed_projects is None or vc.project_id in allowed_projects]
    applied = db.execute(select(FinanceDirectBillAllocation.source_id, FinanceDirectBillAllocation.allocation_date,
                                FinanceDirectBillAllocation.amount_paise).where(
        FinanceDirectBillAllocation.source_kind == 'vendor_credit',
        FinanceDirectBillAllocation.source_id.in_([vc.id for vc in loose] or [-1]),
        live_direct_bill_allocation())).all()
    # v87: money the supplier paid back out of such a credit puts that amount back on what is owed.
    refunds = [r for r in db.scalars(select(FinanceSupplierRefund).where(
        FinanceSupplierRefund.source_kind == 'vendor_credit',
        FinanceSupplierRefund.source_id.in_([vc.id for vc in loose] or [-1]),
        FinanceSupplierRefund.journal_id.is_not(None), ~_reversed(FinanceSupplierRefund.journal_id)))]

    def unused_credit_on(day: str | None) -> int:
        total = sum(int(vc.total_paise) for vc in loose if not day or str(vc.note_date)[:10] <= day)
        used = sum(int(amt) for _, when, amt in applied if not day or str(when)[:10] <= day)
        refunded = sum(int(r.amount_paise) for r in refunds if not day or str(r.refund_date)[:10] <= day)
        return total - used - refunded

    def balance_on(day: str | None) -> int:
        return owed_on(day) - unused_credit_on(day)

    opening = balance_on((date.fromisoformat(date_from) - timedelta(days=1)).isoformat()) if date_from else 0
    closing = balance_on(date_to) if date_to else balance_on(None)

    bills = [b for b in bill_rows(db, today, supplier_id=supplier_id, allowed_projects=allowed_projects) if not b['reversed']]
    po = {b['id']: b for b in bills if not b.get('direct_bill')}
    direct = {b['id']: b for b in bills if b.get('direct_bill')}
    events: list[tuple[str, int, int, dict]] = []
    for b in bills:
        day = str(b.get('bill_date') or '')[:10]
        events.append((day, 0, b['id'], {'kind': 'bill', 'date': day, 'reference': b['invoice_number'],
                       'detail': f"Due {b['due_date']}" if b.get('due_date') else '',
                       'charge_paise': int(b['amount_paise']), 'credit_paise': 0}))

    def add(day, order, rid, kind, reference, detail, amount):
        events.append((day, order, rid, {'kind': kind, 'date': day, 'reference': reference or '', 'detail': detail,
                       'charge_paise': 0, 'credit_paise': int(amount)}))

    for model in (FinanceSupplierPayment, FinanceSupplierCashPayment):
        for p, j in db.execute(select(model, GLJournal).join(GLJournal, GLJournal.id == model.journal_id).where(
                model.bill_id.in_(list(po) or [-1]), GLJournal.status == 'posted', ~_reversed(model.journal_id))):
            add(_journal_day(j), 1, p.id, 'payment', p.payment_reference, f"For bill {po[p.bill_id]['invoice_number']}", p.amount_paise)
    for p, _j in db.execute(select(FinanceDirectBillPayment, GLJournal).join(GLJournal, GLJournal.id == FinanceDirectBillPayment.journal_id).where(
            FinanceDirectBillPayment.bill_id.in_(list(direct) or [-1]), GLJournal.status == 'posted',
            ~_reversed(FinanceDirectBillPayment.journal_id))):
        add(str(p.payment_date)[:10], 1, p.id, 'payment', p.payment_reference,
            f"For bill {direct[p.bill_id]['invoice_number']}", p.amount_paise)
    for model in (FinanceAdvanceAllocation, FinanceCashAdvanceAllocation):
        for a, j in db.execute(select(model, GLJournal).join(GLJournal, GLJournal.id == model.journal_id).where(
                model.bill_id.in_(list(po) or [-1]), ~_reversed(model.journal_id))):
            add(_journal_day(j), 2, a.id, 'advance_applied', '', f"Advance applied to bill {po[a.bill_id]['invoice_number']}", a.amount_paise)
    for a in db.scalars(select(FinanceDirectBillAllocation).where(
            FinanceDirectBillAllocation.bill_id.in_(list(direct) or [-1]), FinanceDirectBillAllocation.source_kind != 'vendor_credit',
            live_direct_bill_allocation())):
        add(str(a.allocation_date)[:10], 2, a.id, 'advance_applied', '',
            f"Advance applied to bill {direct[a.bill_id]['invoice_number']}", a.amount_paise)
    for vc in loose:
        add(str(vc.note_date)[:10], 3, vc.id, 'supplier_credit', vc.note_number, vc.reason or 'Not tied to a bill', vc.total_paise)
    for vc in db.scalars(select(FinanceVendorCredit).where(
            FinanceVendorCredit.bill_id.in_(list(direct) or [-1]), FinanceVendorCredit.journal_id.is_not(None),
            ~_reversed(FinanceVendorCredit.journal_id))):
        add(str(vc.note_date)[:10], 3, vc.id, 'supplier_credit', vc.note_number,
            f"Against bill {direct[vc.bill_id]['invoice_number']}", vc.total_paise)

    numbers = {vc.id: vc.note_number for vc in loose}
    for r in refunds:
        events.append((str(r.refund_date)[:10], 4, r.id, {'kind': 'refund', 'date': str(r.refund_date)[:10],
                       'reference': r.reference, 'detail': f'Refund of supplier credit {numbers.get(r.source_id, "")}'.strip(),
                       'charge_paise': int(r.amount_paise), 'credit_paise': 0}))
    events.sort(key=lambda e: (e[0], e[1], e[2]))
    rows, balance = [], opening
    for day, _, _, row in events:
        if (date_from and day < date_from) or (date_to and day > date_to):
            continue
        balance += row['charge_paise'] - row['credit_paise']
        rows.append({**row, 'balance_paise': balance})
    return {'date_from': date_from or None, 'date_to': date_to or None, 'opening_balance_paise': opening,
            'activity': rows, 'billed_paise': sum(r['charge_paise'] for r in rows),
            'paid_paise': sum(r['credit_paise'] for r in rows), 'closing_balance_paise': closing}
