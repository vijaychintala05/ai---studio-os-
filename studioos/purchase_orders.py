"""Purchase orders as a list, with the date, delivery details and note that were approved with each one.

An order's own row holds its supplier, project, number and amount. The rest (order date, deliver by, deliver to, note)
stays in the approved request that made the order, which is the one place it is kept; nothing is copied out of it.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import visible_project_ids
from .db import AccountingEntity, ApprovalTicketItem, FinancePurchaseOrder, Party
from .direct_bills import po_billed_paise
from .po_models import PoLine
from .validators import iso_day

ORDER_DETAIL_FIELDS = ('order_date', 'delivery_date', 'delivery_place', 'note')
LIMIT = 2000


def check_details(d: dict) -> None:
    """The optional words on an order: real dates in order, and short text."""
    for key, words in (('order_date', 'Order date'), ('delivery_date', 'Deliver by')):
        if d.get(key) is not None:
            iso_day(d[key], words)
    if d.get('order_date') and d.get('delivery_date') and d['delivery_date'] < d['order_date']:
        raise ValueError('Deliver by cannot be before the order date.')
    for key, words, most in (('delivery_place', 'Deliver to', 250), ('note', 'Note', 500)):
        if d.get(key) is not None and (not isinstance(d[key], str) or not 1 <= len(d[key].strip()) <= most):
            raise ValueError(f'{words} can be up to {most} characters.')


def order_details(db: Session, orders: list[FinancePurchaseOrder]) -> dict[int, dict]:
    """The approved date, delivery and note of each order, by order id."""
    wanted = {(po.ticket_id, po.entity_id, po.po_number): po.id for po in orders}
    out = {po.id: {} for po in orders}
    for ticket_id, data in db.execute(select(ApprovalTicketItem.ticket_id, ApprovalTicketItem.after_data).where(
            ApprovalTicketItem.item_type == 'finance_po', ApprovalTicketItem.ticket_id.in_({po.ticket_id for po in orders} or {-1}))):
        po_id = wanted.get((ticket_id, (data or {}).get('entity_id'), (data or {}).get('po_number')))
        if po_id is not None:
            out[po_id] = {key: data[key] for key in ORDER_DETAIL_FIELDS if data.get(key)}
    return out


def next_number(numbers: list[str]) -> str:
    """The number after the last one used, in the same style (PO-007 after PO-006); PO-001 for a first order."""
    for number in numbers:
        found = re.fullmatch(r'(.*?)(\d+)', str(number or '').strip())
        if found:
            head, last = found.groups()
            used = {str(n).strip().casefold() for n in numbers}
            count = int(last) + 1
            while (head + str(count).zfill(len(last))).casefold() in used:
                count += 1
            return head + str(count).zfill(len(last))
    return 'PO-001'


def orders_list(db: Session, user) -> dict:
    from .db import Project
    allowed = visible_project_ids(db, user)
    query = select(FinancePurchaseOrder)
    if allowed is not None:
        query = query.where(FinancePurchaseOrder.project_id.in_(allowed or {-1}))
    total = len(db.scalars(query.with_only_columns(FinancePurchaseOrder.id)).all())
    orders = db.scalars(query.order_by(FinancePurchaseOrder.id.desc()).limit(LIMIT)).all()
    names = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_({po.supplier_id for po in orders} or {-1})))}
    projects = {p.id: p.name for p in db.scalars(select(Project).where(Project.id.in_({po.project_id for po in orders} or {-1})))}
    companies = {e.id: e.name for e in db.scalars(select(AccountingEntity))}
    lines: dict[int, list] = {}
    for ln in db.scalars(select(PoLine).where(PoLine.po_id.in_([po.id for po in orders] or [-1])).order_by(PoLine.id)):
        lines.setdefault(ln.po_id, []).append({'item': ln.item, 'qty': ln.qty, 'unit_rate_paise': ln.unit_rate_paise})
    details = order_details(db, orders)
    from .stock_orders import received_words, with_stock
    stocked = with_stock(db, [po.id for po in orders])
    rows = []
    for po in orders:
        billed = po_billed_paise(db, po.id)
        left = max(0, po.amount_paise - billed)
        status = 'Cancelled' if po.status != 'approved' else 'Not billed' if billed <= 0 else 'Partly billed' if left else 'Billed'
        rows.append({'id': po.id, 'po_number': po.po_number, 'supplier_id': po.supplier_id, 'supplier_name': names.get(po.supplier_id, ''),
                     'project_ids': [po.project_id], 'project': projects.get(po.project_id, ''), 'company': companies.get(po.entity_id, ''),
                     'amount_paise': po.amount_paise, 'billed_paise': billed, 'left_paise': left, 'status': status,
                     'received': received_words(db, po) if po.id in stocked else '',
                     'lines': lines.get(po.id, []), 'items': ', '.join(ln['item'] for ln in lines.get(po.id, [])), **details[po.id]})
    return {'orders': rows, 'total': total}
