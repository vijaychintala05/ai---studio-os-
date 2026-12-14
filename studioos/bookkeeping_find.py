"""Find invoices, bills, receipts and payments by number or by amount (used by search and by chat).

Read-only. Only finance roles use it, and a bill on a project the person may not see is left out, exactly as on the
screens. Money is whole paise; an amount typed in rupees must match to the paisa.
"""
from __future__ import annotations

import re

from fastapi import HTTPException
from sqlalchemy import func, select

from .bookkeeping_share import _rs
from .db import FinanceDirectBill, FinanceDirectBillPayment, Party, SalesInvoice, SalesReceipt
from .security import FINANCE_WRITE
from .amount_text import AmountError, paise_from_digits

AMOUNT = re.compile(r'^\s*(?:₹|rs\.?\s*)?(\d{1,12}(?:,\d{2,3})*)(?:\.(\d{1,2}))?\s*$', re.I)
MAX_HITS = 10


def parse_amount_query(text: str) -> int | None:
    m = AMOUNT.match(text or '')
    if not m:
        return None
    return paise_from_digits(m.group(1) + '.' + (m.group(2) or '0'))


def _bill_visible(db, user, bill) -> bool:
    from .books_routes import _posted_bill_for
    try:
        _posted_bill_for(db, user, bill.id)
        return True
    except HTTPException:
        return False


def find_money(db, user, query: str) -> list[dict]:
    """Hits for a number fragment (invoice or bill number) or an exact amount. Each: type, id, title, detail."""
    if user is None or user.role not in FINANCE_WRITE:
        return []
    q = (query or '').strip()
    amount = parse_amount_query(q)
    hits: list[dict] = []
    clients = {p.id: p.name for p in db.scalars(select(Party))}

    def invoice_hit(inv, why):
        hits.append({'type': 'invoice', 'id': inv.id, 'title': f'Invoice {inv.invoice_number}',
                     'detail': f'{clients.get(inv.client_id, "client")} · {_rs(inv.total_paise)} · {why}', 'project_id': None})

    def bill_hit(bill, why):
        if _bill_visible(db, user, bill):
            hits.append({'type': 'bill', 'id': bill.id, 'title': f'Bill {bill.invoice_number}',
                         'detail': f'{clients.get(bill.supplier_id, "vendor")} · {_rs(bill.amount_paise)} · {why}', 'project_id': None})

    if amount is not None and amount > 0:
        for inv in db.scalars(select(SalesInvoice).where(SalesInvoice.total_paise == amount).order_by(SalesInvoice.id.desc()).limit(MAX_HITS)):
            invoice_hit(inv, 'invoice total')
        for bill in db.scalars(select(FinanceDirectBill).where(FinanceDirectBill.amount_paise == amount,
                                                              FinanceDirectBill.journal_id.is_not(None)).order_by(FinanceDirectBill.id.desc()).limit(MAX_HITS)):
            bill_hit(bill, 'bill total')
        for rec in db.scalars(select(SalesReceipt).where(SalesReceipt.amount_paise == amount, SalesReceipt.journal_id.is_not(None))
                              .order_by(SalesReceipt.id.desc()).limit(MAX_HITS)):
            inv = db.get(SalesInvoice, rec.invoice_id)
            if inv:
                invoice_hit(inv, f'receipt {rec.reference} of {_rs(rec.amount_paise)}')
        for pay in db.scalars(select(FinanceDirectBillPayment).where(FinanceDirectBillPayment.amount_paise == amount,
                                                                     FinanceDirectBillPayment.journal_id.is_not(None))
                              .order_by(FinanceDirectBillPayment.id.desc()).limit(MAX_HITS)):
            bill = db.get(FinanceDirectBill, pay.bill_id)
            if bill:
                bill_hit(bill, f'payment {pay.payment_reference} of {_rs(pay.amount_paise)}')
    elif len(q) >= 2:
        like = '%' + q.lower().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        for inv in db.scalars(select(SalesInvoice).where(func.lower(SalesInvoice.invoice_number).like(like, escape='\\'))
                              .order_by(SalesInvoice.id.desc()).limit(MAX_HITS)):
            invoice_hit(inv, 'invoice number')
        for bill in db.scalars(select(FinanceDirectBill).where(func.lower(FinanceDirectBill.invoice_number).like(like, escape='\\'),
                                                              FinanceDirectBill.journal_id.is_not(None))
                               .order_by(FinanceDirectBill.id.desc()).limit(MAX_HITS)):
            bill_hit(bill, 'bill number')
    seen, unique = set(), []
    for h in hits:
        key = (h['type'], h['id'])
        if key not in seen:
            seen.add(key)
            unique.append(h)
    return unique[:MAX_HITS]
