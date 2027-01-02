"""Purchase orders as a list, with the date, delivery details and note that were approved with each one.

An order's own row holds its supplier, project, number and amount. The rest (order date, deliver by, deliver to, note)
stays in the approved request that made the order, which is the one place it is kept; nothing is copied out of it.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import visible_project_ids
from .db import AccountingEntity, ApprovalTicketItem, FinancePoClosure, FinancePurchaseOrder, Party, add_audit
from .direct_bills import po_billed_paise
from .po_models import PoLine
from .quantity import line_amount, line_milli, qty_number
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


def line_out(ln) -> dict:
    """One line of an order as every screen and paper reads it, with its exact quantity, its unit and what it comes to."""
    milli = line_milli({'quantity_milli': ln.quantity_milli, 'quantity': ln.qty})
    return {'item': ln.item, 'qty': qty_number(milli), 'unit': ln.unit or '', 'unit_rate_paise': ln.unit_rate_paise,
            'line_total_paise': line_amount(milli, ln.unit_rate_paise)}


def untouched(db: Session, po) -> bool:
    """Nothing was billed on this order and nothing of it came."""
    from .stock_orders import received_paise
    return po_billed_paise(db, po.id) <= 0 and received_paise(db, po.id) <= 0


def open_order(db: Session, po_id) -> FinancePurchaseOrder:
    po = db.get(FinancePurchaseOrder, po_id) if type(po_id) is int else None
    if po is None:
        raise ValueError('Choose a purchase order.')
    if po.status != 'approved':
        raise ValueError(f'Order {po.po_number} is already {po.status}.')
    return po


def may_replace(db: Session, po_id, entity_id: int) -> FinancePurchaseOrder:
    po = open_order(db, po_id)
    if po.entity_id != entity_id:
        raise ValueError('The changed order has to stay with the same company.')
    if not untouched(db, po):
        raise ValueError(f'Order {po.po_number} has a bill or goods received on it, so it cannot be changed. Close it, and make a new order for the rest.')
    return po


def close_order(db: Session, po, reason: str, ticket_id: int, actor=None, replaced_by=None) -> FinancePoClosure:
    """Cancelled when nothing was billed or received, closed when a part of it was. Only an approved request calls this."""
    outcome = 'cancelled' if untouched(db, po) else 'closed'
    row = FinancePoClosure(po_id=po.id, outcome=outcome, reason=reason, ticket_id=ticket_id, replaced_by_id=replaced_by.id if replaced_by else None)
    db.add(row)
    db.flush()
    db.refresh(po)
    add_audit(db, 'finance_close_po', 'purchase_order', po.id, f'{outcome.capitalize()} order {po.po_number}: {reason}', actor=getattr(actor, 'username', None) or str(actor or 'system'))
    return row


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
        lines.setdefault(ln.po_id, []).append({**line_out(ln), 'boq_item_id': ln.boq_item_id})
    details = order_details(db, orders)
    from .stock_orders import received_paise, received_words, with_stock
    stocked = with_stock(db, [po.id for po in orders])
    ended = {c.po_id: c for c in db.scalars(select(FinancePoClosure).where(FinancePoClosure.po_id.in_([po.id for po in orders] or [-1])))}
    numbers = {po.id: po.po_number for po in orders}
    rows = []
    for po in orders:
        billed = po_billed_paise(db, po.id)
        left = max(0, po.amount_paise - billed)
        came = received_paise(db, po.id) if po.id in stocked else 0
        status = po.status.capitalize() if po.status != 'approved' else 'Not billed' if billed <= 0 else 'Partly billed' if left else 'Billed'
        rows.append({'id': po.id, 'po_number': po.po_number, 'supplier_id': po.supplier_id, 'supplier_name': names.get(po.supplier_id, ''),
                     'project_ids': [po.project_id], 'project': projects.get(po.project_id, ''), 'company': companies.get(po.entity_id, ''),
                     'amount_paise': po.amount_paise, 'billed_paise': billed, 'left_paise': left if po.status == 'approved' else max(0, came - billed), 'status': status,
                     'not_come_paise': max(0, po.amount_paise - max(billed, came)) if po.status == 'approved' else 0,
                     'entity_id': po.entity_id, 'can_close': po.status == 'approved' and left > 0, 'can_change': po.status == 'approved' and billed <= 0 and po.id not in stocked,
                     'why_ended': ended[po.id].reason if po.id in ended else '', 'replaced_by': numbers.get(ended[po.id].replaced_by_id, '') if po.id in ended else '',
                     'received': received_words(db, po) if po.id in stocked else '',
                     'lines': lines.get(po.id, []), 'items': ', '.join(ln['item'] for ln in lines.get(po.id, [])), **details[po.id]})
    return {'orders': rows, 'total': total}
