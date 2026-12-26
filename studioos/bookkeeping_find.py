"""Find invoices, bills, receipts and payments by number or by amount (used by search and by chat).

Read-only. Only finance roles use it, and a bill on a project the person may not see is left out, exactly as on the
screens. Money is whole paise; an amount typed in rupees must match to the paisa.
"""
from __future__ import annotations

import re

from fastapi import HTTPException
from sqlalchemy import func, select

from .bookkeeping_share import _rs
from .db import (FinanceDirectBill, FinanceDirectBillPayment, FinancePurchaseOrder, FinanceSupplierBill, FinanceSupplierCashPayment, FinanceSupplierPayment,
                 Party, SalesInvoice, SalesReceipt)
from .security import FINANCE_WRITE
from .amount_text import AmountError, paise_from_digits

AMOUNT = re.compile(r'^\s*(?:₹|rs\.?\s*)?(\d{1,12}(?:,\d{2,3})*)(?:\.(\d{1,2}))?\s*$', re.I)
MAX_HITS = 10
_KIND_FIRST = re.compile(r'^(invoice|bill)s?(?:\s+(.*))?$', re.I | re.S)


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


def find_money(db, user, query: str, by_name: bool = False) -> list[dict]:
    """Hits for a number fragment (invoice or bill number) or an exact amount. Each: type, id, title, detail.

    ``by_name`` (picking a record with @ in chat) also finds them by the client's or supplier's name, newest first, and
    allows "invoice" or "bill" before what is looked for; one of those words alone lists the newest."""
    if user is None or user.role not in FINANCE_WRITE:
        return []
    q = (query or '').strip()
    only = ''
    if by_name and (said := _KIND_FIRST.match(q)):
        only, q = said[1].lower(), (said[2] or '').strip()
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
        if not by_name:
            # An order, a bill on an order and the number a bank gave a payment are looked up too; each opens what it belongs to.
            from .approval_facts import day_words
            starts = lambda column: func.lower(column).like(like, escape='\\')          # noqa: E731  (one short condition used five times)

            def order_hit(order, title, detail):
                hits.append({'type': 'order', 'id': order.id, 'title': title, 'detail': f'{clients.get(order.supplier_id, "supplier")} · {detail}', 'project_id': None,
                             'supplier_id': order.supplier_id})

            for order in db.scalars(select(FinancePurchaseOrder).where(starts(FinancePurchaseOrder.po_number)).order_by(FinancePurchaseOrder.id.desc()).limit(MAX_HITS)):
                order_hit(order, f'Purchase order {order.po_number}', _rs(order.amount_paise))
            for bill in db.scalars(select(FinanceSupplierBill).where(starts(FinanceSupplierBill.invoice_number), FinanceSupplierBill.journal_id.is_not(None))
                                   .order_by(FinanceSupplierBill.id.desc()).limit(MAX_HITS)):
                order = db.get(FinancePurchaseOrder, bill.po_id)
                order_hit(order, f'Bill {bill.invoice_number}', f'{_rs(bill.amount_paise)} · on order {order.po_number}')
            for rec in db.scalars(select(SalesReceipt).where(starts(SalesReceipt.reference), SalesReceipt.journal_id.is_not(None)).order_by(SalesReceipt.id.desc()).limit(MAX_HITS)):
                invoice_hit(db.get(SalesInvoice, rec.invoice_id), f'received {_rs(rec.amount_paise)} on {day_words(rec.receipt_date)}, {rec.reference}')
            for pay in db.scalars(select(FinanceDirectBillPayment).where(starts(FinanceDirectBillPayment.payment_reference), FinanceDirectBillPayment.journal_id.is_not(None))
                                  .order_by(FinanceDirectBillPayment.id.desc()).limit(MAX_HITS)):
                bill_hit(db.get(FinanceDirectBill, pay.bill_id), f'paid {_rs(pay.amount_paise)}, {pay.payment_reference}')
            for kind in (FinanceSupplierPayment, FinanceSupplierCashPayment):
                for pay in db.scalars(select(kind).where(starts(kind.payment_reference), kind.journal_id.is_not(None)).order_by(kind.id.desc()).limit(MAX_HITS)):
                    bill = db.get(FinanceSupplierBill, pay.bill_id)
                    order_hit(db.get(FinancePurchaseOrder, bill.po_id), f'Bill {bill.invoice_number}', f'paid {_rs(pay.amount_paise)}, {pay.payment_reference}')
    if by_name and (len(q) >= 2 or only):
        from .pdf_templates import pretty_date
        wanted = [ident for ident, name in clients.items() if q.casefold() in (name or '').casefold()]
        for inv in db.scalars(select(SalesInvoice).where(SalesInvoice.client_id.in_(wanted)).order_by(SalesInvoice.id.desc()).limit(MAX_HITS)):
            invoice_hit(inv, pretty_date(inv.invoice_date))
        for bill in db.scalars(select(FinanceDirectBill).where(FinanceDirectBill.supplier_id.in_(wanted), FinanceDirectBill.journal_id.is_not(None))
                               .order_by(FinanceDirectBill.id.desc()).limit(MAX_HITS)):
            bill_hit(bill, pretty_date(bill.bill_date))
    seen, unique = set(), []
    for h in hits:
        if only and h['type'] != only:
            continue
        key = (h['type'], h['id'], h['title'])
        if key not in seen:
            seen.add(key)
            unique.append(h)
    return unique[:MAX_HITS]
