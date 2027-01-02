"""Materials bought on a purchase order: what came, what it cost, what went to site, and what is still to be billed.

A receipt or an issue may name the order line it is for. That choice is kept on the approved request that posted it, so
no new column is needed. Each item is valued on its own: the first units that came in are the first to go out, at the
exact cost they came in at, so items at different prices can share an order and the stock account always equals what is
left. A mistake is put right with a reversing entry; both entries stay in the books."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import (ApprovalTicketItem, FinanceDirectBill, FinanceDirectBillLine, FinanceGoodsReceipt, FinanceMaterialIssue,
                 FinancePurchaseOrder, FinanceSupplierBill, GLAccount, GLJournal)
from .doc_numbers import not_reversed
from .purchase_orders import line_out
from .quantity import line_amount, line_milli, parse_quantity, qty_number, qty_text

RECEIPT, ISSUE = 'finance_goods_receipt', 'finance_material_issue'


def live(db: Session, model, po_id: int) -> list:
    """The receipts or issues of an order that still stand, oldest first."""
    return list(db.scalars(select(model).where(model.po_id == po_id, not_reversed(model.journal_id)).order_by(model.id)))


def order_lines(db: Session, po_id: int) -> list:
    from .po_models import PoLine
    return list(db.scalars(select(PoLine).where(PoLine.po_id == po_id).order_by(PoLine.id)))


def chosen_lines(db: Session, kind: str, rows) -> dict[int, int | None]:
    """{receipt or issue id: the order line it names}, read from the approved request that posted it."""
    keys = {r.idempotency_key: r for r in rows}
    out = {r.id: None for r in rows}
    if not rows:
        return out
    for data in db.scalars(select(ApprovalTicketItem.after_data).where(
            ApprovalTicketItem.item_type == kind, ApprovalTicketItem.ticket_id.in_({r.ticket_id for r in rows}))):
        row = keys.get((data or {}).get('idempotency_key'))
        if row is not None:
            out[row.id] = data.get('po_line_id')
    return out


def named_lines(db: Session, lines, receipts, issues) -> tuple[dict, dict]:
    """({receipt id: line}, {issue id: line}). An order with one line needs no choice. An entry made before items could be chosen
    says nothing, so its receipt is the item whose ordered rate it came in at, when only one has that rate, and its issue is the
    item that came, when only one did; or the only item in stock at that time; else it stays unnamed."""
    came, went = chosen_lines(db, RECEIPT, receipts), chosen_lines(db, ISSUE, issues)
    only = lines[0].id if len(lines) == 1 else None
    held = set()       # what the entries that name nothing brought in: an issue that names nothing can only have come from those
    for r in receipts:
        if came[r.id] is None:
            same = [x.id for x in lines if x.unit_rate_paise == r.unit_cost_paise]
            came[r.id] = only or (same[0] if len(same) == 1 else None)
            held.add(came[r.id])
    for i in issues:
        if went[i.id] is None:
            went[i.id] = only or (next(iter(held)) if len(held) == 1 else None) or _only_in_stock_then(i, receipts, issues, came, went)
    return came, went


def _only_in_stock_then(issue, receipts, issues, came, went):
    """An issue may leave its item out when only one is in stock (_which), so that item is what it took."""
    left = {}
    for r in receipts:
        if r.journal_id < issue.journal_id:
            left[came[r.id]] = left.get(came[r.id], 0) + line_milli(r)
    for i in issues:
        if i.journal_id < issue.journal_id and went[i.id] is not None:
            left[went[i.id]] = left.get(went[i.id], 0) - line_milli(i)
    held = [line for line, quantity in left.items() if quantity > 0]
    return held[0] if len(held) == 1 else None


def _movements(db: Session, po_id: int, lines):
    receipts, issues = live(db, FinanceGoodsReceipt, po_id), live(db, FinanceMaterialIssue, po_id)
    came, went = named_lines(db, lines, receipts, issues)
    by = {}
    for r in receipts:
        by.setdefault(came[r.id], ([], []))[0].append(r)
    for i in issues:
        by.setdefault(went[i.id], ([], []))[1].append(i)
    return by


def items(db: Session, po_id: int) -> list[dict]:
    """Each item on the order: ordered, received, sent to site, in hand and what the stock in hand cost."""
    lines = order_lines(db, po_id)
    by = _movements(db, po_id, lines)
    out = []
    for line in [*lines, *([None] if None in by or not lines else [])]:
        key = line.id if line is not None else None
        receipts, issues = by.get(key, ([], []))
        received, issued = sum(map(line_milli, receipts)), sum(map(line_milli, issues))
        ordered = line_out(line) if line is not None else {}
        out.append({'po_line_id': key, 'item': line.item if line is not None else 'Material not named on the order',
                    'ordered_quantity': ordered.get('qty'), 'unit': ordered.get('unit', ''),
                    'ordered_rate_paise': line.unit_rate_paise if line is not None else None,
                    'received_quantity': qty_number(received), 'issued_quantity': qty_number(issued), 'available_quantity': qty_number(received - issued),
                    'available_value_paise': sum(r.total_paise for r in receipts) - sum(i.amount_paise for i in issues)})
    return out


def issue_value(db: Session, po_id: int, quantity: int, po_line_id=None) -> int:
    """What the next ``quantity`` (thousandths of a unit) of one item cost: the oldest units still in hand go first, at their own cost."""
    lines = order_lines(db, po_id)
    key = _which(db, po_id, lines, po_line_id, for_issue=True)
    receipts, issues = _movements(db, po_id, lines).get(key, ([], []))
    skip, left, value = sum(map(line_milli, issues)), quantity, 0
    for r in receipts:
        whole = line_milli(r)
        gone = min(skip, whole)
        skip -= gone
        take = min(left, whole - gone)
        left -= take
        # Counted from the start of the receipt, so parts of a unit add up to exactly what the receipt cost.
        value += (r.total_paise if gone + take == whole else line_amount(gone + take, r.unit_cost_paise)) - line_amount(gone, r.unit_cost_paise)
    if left:
        raise ValueError('Cannot issue more material than received stock')
    return value


def _which(db: Session, po_id: int, lines, po_line_id, *, for_issue=False):
    """The order line a receipt or issue is for, or None on an order that names no items."""
    if po_line_id is not None:
        if type(po_line_id) is not int or po_line_id not in {x.id for x in lines}:
            raise ValueError('Choose an item from this purchase order.')
        return po_line_id
    if for_issue:
        held = [i for i in items(db, po_id) if i['available_quantity'] > 0]
        if len(held) > 1:
            raise ValueError('Choose which item goes to site: this order has more than one in stock.')
        if held:
            return held[0]['po_line_id']
    elif len(lines) > 1:
        raise ValueError('Choose which item came: this order has more than one.')
    return lines[0].id if len(lines) == 1 else None


def receipt_value(db: Session, po_id: int, po_line_id, quantity: int, rate: int) -> int:
    """What goods coming in now are worth. At one rate it is counted on from what already came, so that parts of a unit
    add up to the order's own line and never a paisa over it."""
    lines = order_lines(db, po_id)
    receipts = _movements(db, po_id, lines).get(_which(db, po_id, lines, po_line_id), ([], []))[0]
    if any(r.unit_cost_paise != rate for r in receipts):
        return line_amount(quantity, rate)
    return line_amount(sum(map(line_milli, receipts)) + quantity, rate) - sum(r.total_paise for r in receipts)


def check_line(db: Session, po_id: int, po_line_id, quantity: int) -> None:
    """A receipt names an item of the order and brings no more of it (in thousandths) than was ordered."""
    key = _which(db, po_id, order_lines(db, po_id), po_line_id)
    for item in items(db, po_id):
        if key is None or item['po_line_id'] != key:
            continue
        ordered, came = (parse_quantity(item[k], 'Quantity') if item[k] else 0 for k in ('ordered_quantity', 'received_quantity'))
        if came + quantity > ordered:
            raise ValueError(f"This goes over the order: {qty_text(max(0, ordered - came))} of {qty_text(ordered)} {item['item']} is left to receive. "
                             'If more came, make another order for the extra.')


def stock_billed_paise(db: Session, po_id: int) -> int:
    """Value before GST of received goods that supplier bills already cover."""
    old = sum(b.amount_paise for b in db.scalars(select(FinanceSupplierBill).join(GLJournal, GLJournal.id == FinanceSupplierBill.journal_id).where(
        FinanceSupplierBill.po_id == po_id, GLJournal.source_event == 'SUPPLIER_INVENTORY_BILL', not_reversed(FinanceSupplierBill.journal_id))))
    new = sum(db.scalars(select(FinanceDirectBillLine.amount_paise).join(FinanceDirectBill, FinanceDirectBill.id == FinanceDirectBillLine.bill_id)
                         .join(GLAccount, GLAccount.id == FinanceDirectBillLine.account_id).where(
        FinanceDirectBill.po_id == po_id, FinanceDirectBill.journal_id.is_not(None), GLAccount.kind == 'grni',
        not_reversed(FinanceDirectBill.journal_id))))
    return old + new


def received_paise(db: Session, po_id: int) -> int:
    return sum(r.total_paise for r in live(db, FinanceGoodsReceipt, po_id))


def check_bill(db: Session, po, lines) -> None:
    """A bill for an order whose goods came into stock clears those goods, and never more than came."""
    stock = sum(ln['amount_paise'] for ln in lines if ln['account'].kind == 'grni')
    if po is None:
        if stock:
            raise ValueError('Choose the purchase order whose goods this bill is for.')
        return
    received = received_paise(db, po.id)
    if received and any(ln['account'].kind != 'grni' for ln in lines):
        raise ValueError(f'Goods on order {po.po_number} were received into stock. Enter this bill under Stock and purchases, '
                         'Stock on orders, so the goods are not counted twice.')
    left = received - stock_billed_paise(db, po.id)
    if stock > left:
        from .money_format import inr
        raise ValueError(f'Goods worth {inr(max(0, left))} (before GST) were received on order {po.po_number} and are not billed yet. '
                         'Enter a bill up to that amount, or receive the rest of the goods first.')


def free_reference(db: Session, model, column, po_id: int, reference: str) -> str:
    """The reference to keep. One used by a reversed entry may be used again; it is marked as the corrected one."""
    used = set(db.scalars(select(column).where(model.po_id == po_id)))
    if reference not in used:
        return reference
    count = 1
    while True:
        tail = ' (corrected)' if count == 1 else f' (corrected {count})'
        tried = reference[:120 - len(tail)] + tail
        if tried not in used:
            return tried
        count += 1


def reference_taken(db: Session, model, column, po_id: int, reference: str) -> bool:
    from .doc_numbers import taken_number
    return any(taken_number(db, column, r, model.po_id == po_id, not_reversed(model.journal_id))
               for r in {reference, *(x for x in db.scalars(select(column).where(model.po_id == po_id))
                                      if x.startswith(reference + ' (corrected'))})


def to_reverse(db: Session, data: dict):
    """The receipt or issue a correction undoes, once nothing later rests on it."""
    if set(data) == {'receipt_id', 'reason'}:
        model, ident, word = FinanceGoodsReceipt, data['receipt_id'], 'goods receipt'
    elif set(data) == {'issue_id', 'reason'}:
        model, ident, word = FinanceMaterialIssue, data['issue_id'], 'issue to site'
    else:
        raise ValueError('Choose one entry to undo and give a reason.')
    row = db.get(model, ident) if type(ident) is int else None
    if row is None or not row.journal_id:
        raise ValueError(f'That {word} was not found.')
    lines = order_lines(db, row.po_id)
    by = _movements(db, row.po_id, lines)
    mine = next((pair for pair in by.values() if any(x.id == row.id for x in pair[0 if model is FinanceGoodsReceipt else 1])), None)
    if mine is None:
        raise ValueError(f'This {word} has already been undone.')
    receipts, issues = mine
    if model is FinanceMaterialIssue:
        if issues[-1].id != row.id:
            raise ValueError('Undo the later issues of this item first, newest first, so the stock keeps its right cost.')
        return row
    before = sum(line_milli(r) for r in receipts if r.id < row.id)
    if sum(map(line_milli, issues)) > before:
        raise ValueError('Some of these goods have gone to site. Undo that issue to site first, then this receipt.')
    if received_paise(db, row.po_id) - row.total_paise < stock_billed_paise(db, row.po_id):
        raise ValueError('These goods are on a supplier bill. Reverse that bill first, then this receipt.')
    return row


def can_undo(db: Session, data: dict) -> bool:
    try:
        to_reverse(db, {**data, 'reason': 'check'})
        return True
    except ValueError:
        return False


def free_codes(db: Session, entity_id: int) -> dict:
    """Account codes nobody uses yet, for the two accounts stock tracking makes, so nobody has to remember any."""
    from .db import GLAccount
    used = {str(c) for c in db.scalars(select(GLAccount.code).where(GLAccount.entity_id == entity_id))}
    return {key: next(str(n) for n in range(start, start + 10000) if str(n) not in used)
            for key, start in (('inventory_code', 1400), ('grni_code', 2200))}


def journal_day(db: Session, journal_id) -> str | None:
    from .finance_assurance import _entry_day
    journal = db.get(GLJournal, journal_id) if journal_id else None
    if journal is None:
        return None
    if journal.entry_date:
        return _entry_day(journal).isoformat()
    from .chart_of_accounts import local_date
    return local_date(journal.posted_at).isoformat()


def received_words(db: Session, po) -> str:
    """How much of an order has come: '' when stock was never recorded on it."""
    got = received_paise(db, po.id)
    if not got:
        return ''
    rows = [i for i in items(db, po.id) if i['ordered_quantity']]
    whole = all(i['received_quantity'] >= i['ordered_quantity'] for i in rows) if rows else got >= po.amount_paise
    return 'All received' if whole else 'Part received'


def with_stock(db: Session, po_ids) -> set[int]:
    """The orders among these that have ever had goods received into stock."""
    return set(db.scalars(select(FinanceGoodsReceipt.po_id).where(FinanceGoodsReceipt.po_id.in_(list(po_ids) or [-1])).distinct()))


def overview(db: Session, entity_id: int, allowed) -> dict:
    """Every order of a company whose goods can come into stock, and the material in hand, on the projects a person may see."""
    from .db import Party, Project
    from .po_models import PoLine
    query = select(FinancePurchaseOrder).where(FinancePurchaseOrder.entity_id == entity_id, FinancePurchaseOrder.status.in_(('approved', 'closed')))
    if allowed is not None:
        query = query.where(FinancePurchaseOrder.project_id.in_(allowed or {-1}))
    pos = list(db.scalars(query.order_by(FinancePurchaseOrder.id.desc()).limit(500)))
    suppliers = dict(db.execute(select(Party.id, Party.name).where(Party.id.in_({p.supplier_id for p in pos} or {-1}))).tuples().all())
    projects = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_({p.project_id for p in pos} or {-1}))).tuples().all())
    names: dict[int, list] = {}
    for po_id, item in db.execute(select(PoLine.po_id, PoLine.item).where(PoLine.po_id.in_([p.id for p in pos] or [-1])).order_by(PoLine.id)):
        names.setdefault(po_id, []).append(item)
    stocked = with_stock(db, [p.id for p in pos])
    orders, held = [], {}
    for po in pos:
        project = projects.get(po.project_id, '')
        closed = po.status == 'closed'
        if closed and (po.id not in stocked or (received_paise(db, po.id) <= stock_billed_paise(db, po.id)
                                                and not any(i['available_quantity'] for i in items(db, po.id)))):
            continue                # closed, billed and used up: nothing is left to do on it
        orders.append({'id': po.id, 'po_number': po.po_number, 'supplier_id': po.supplier_id, 'supplier': suppliers.get(po.supplier_id, ''),
                       'project': project, 'amount_paise': po.amount_paise, 'items': names.get(po.id, []),
                       'closed': closed, 'received': received_words(db, po) if po.id in stocked else ''})
        for i in items(db, po.id) if po.id in stocked else []:
            if i['available_quantity'] > 0:
                row = held.setdefault(i['item'].strip().casefold(), {'item': i['item'], 'quantity': 0, 'value_paise': 0, 'where': []})
                row['quantity'] = round(row['quantity'] + i['available_quantity'], 3)
                row['value_paise'] += i['available_value_paise']
                row['where'].append({'po_id': po.id, 'po_number': po.po_number, 'project': project, 'quantity': i['available_quantity']})
    return {'orders': orders, 'in_hand': sorted(held.values(), key=lambda x: x['item'].casefold())}
