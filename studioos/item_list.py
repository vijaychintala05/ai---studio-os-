"""v101: the firm's item and material list (18mm ply, laminate, hinges, cement), each with one unit.

A supplier bill line can name an item from this list, so the same thing is called the same way on every bill and its
cost can be compared across projects. The list is firm-wide (every company buys the same materials) and append-only:
adding, renaming, changing the unit of, or retiring an item is a new approved row with the same key; the newest row for
a key is the item. Units come from the one unit list, `work_mgmt_models.BOQ_UNITS`.
"""
from __future__ import annotations

import re

from sqlalchemy import func, select

from .db import FinanceDirectBill, FinanceDirectBillLine, FinanceItem, FinanceReversal, Project, add_audit
from .work_mgmt_models import BOQ_UNITS as UNITS

ITEM_TYPE = 'finance_item'
ITEM_FIELDS = {'name', 'unit'}
RENAME_FIELDS = {'item_id', 'name', 'unit'}
RETIRE_TYPE = 'finance_item_retire'
RETIRE_FIELDS = {'item_id'}


def item_key(name: str) -> str:
    """The name as a matching key: case, spaces and hyphens ignored, so "18 mm Ply" and "18mm-ply" are one item."""
    return re.sub(r'[\s\-_.]+', '', name.casefold())


def clean_name(raw) -> str:
    if not isinstance(raw, str) or not raw.isprintable() or len(raw) > 120 or not 2 <= len(' '.join(raw.split())) <= 120:
        raise ValueError('Give the item a name between 2 and 120 characters, like 18mm BWP plywood.')
    return ' '.join(raw.split())


def current(db, key: str):
    return db.scalar(select(FinanceItem).where(FinanceItem.item_key == key).order_by(FinanceItem.id.desc()).limit(1))


def resolve(db, item_id):
    """The active item a bill line names: the newest version of its key, not retired."""
    row = db.get(FinanceItem, item_id) if type(item_id) is int else None
    if row is None:
        raise ValueError('Choose an item from the item and material list.')
    latest = current(db, row.item_key)
    if latest is None or latest.retired:
        raise ValueError(f'"{row.name}" was retired from the item list. Choose another item.')
    return latest


def validate(db, typ, data):
    if typ == RETIRE_TYPE:
        if set(data) != RETIRE_FIELDS:
            raise ValueError('Choose the item to retire.')
        return resolve(db, data['item_id'])
    fields = set(data)
    if fields not in (ITEM_FIELDS, RENAME_FIELDS):
        raise ValueError('Give the item a name and a unit.')
    name = clean_name(data['name'])
    unit = data['unit']
    if unit not in UNITS:
        raise ValueError(f'Choose a unit from the list: {", ".join(UNITS)}.')
    key = item_key(name)
    existing = live_named(db, key)
    if fields == ITEM_FIELDS:
        if existing is not None and not existing.retired:
            raise ValueError(f'"{existing.name}" is already on the item list. Use it, or change it instead of adding a second one.')
        held = current(db, key)  # a retired item comes back under its key; one renamed away still holds it
        return {'name': name, 'unit': unit, 'key': key if held is None or held.retired else _free_key(db, key)}
    old = resolve(db, data['item_id'])
    # A rename keeps the item: it stays under its own key, so its bill lines and costs follow it to the new name.
    if existing is not None and existing.item_key != old.item_key:
        raise ValueError(f'"{existing.name}" is already on the item list.')
    if name == old.name and unit == old.unit:
        raise ValueError('Nothing changed on this item.')
    return {'name': name, 'unit': unit, 'key': old.item_key}


def live_named(db, key: str):
    """The live item whose current name matches this key (case, spaces and hyphens ignored), or None.
    A renamed item keeps the key of its first name, so its current name is what is compared."""
    latest = select(func.max(FinanceItem.id)).group_by(FinanceItem.item_key)
    for row in db.scalars(select(FinanceItem).where(FinanceItem.id.in_(latest), FinanceItem.retired.is_(False))):
        if item_key(row.name) == key:
            return row
    return None


def _free_key(db, key: str) -> str:
    """A key no other item uses, for a new item whose name another item was renamed away from."""
    n = 2
    while current(db, f'{key[:110]}#{n}') is not None:
        n += 1
    return f'{key[:110]}#{n}'


def preview(db, typ, data):
    out = validate(db, typ, data)
    base = {'event': typ, 'journal_lines': [], 'gl_effect_paise': 0, 'requires_ticket_approval': True}
    if typ == RETIRE_TYPE:
        return {**base, 'item': out.name, 'retired': True}
    return {**base, 'item': out['name'], 'unit': out['unit']}


def apply(db, item, actor):
    typ, data = item.item_type, item.after_data
    out = validate(db, typ, data)
    if typ == RETIRE_TYPE:
        row = FinanceItem(name=out.name, item_key=out.item_key, unit=out.unit, retired=True, ticket_id=item.ticket_id)
        note = f'Retired "{out.name}" from the item list, ticket #{item.ticket_id}.'
    else:
        row = FinanceItem(name=out['name'], item_key=out['key'], unit=out['unit'], retired=False, ticket_id=item.ticket_id)
        note = f'Item "{out["name"]}" ({out["unit"]}) approved on ticket #{item.ticket_id}.'
    db.add(row)
    db.flush()
    add_audit(db, typ, 'finance_item', row.id, note, actor=actor)
    return {'type': 'finance_item', 'id': row.id, 'item_id': item.id}


def items(db):
    """The live list, newest version of each key, retired ones left out."""
    latest = select(func.max(FinanceItem.id)).group_by(FinanceItem.item_key)
    rows = db.scalars(select(FinanceItem).where(FinanceItem.id.in_(latest), FinanceItem.retired.is_(False))
                      .order_by(FinanceItem.name)).all()
    return [{'id': r.id, 'name': r.name, 'unit': r.unit} for r in rows]


def costs_by_project(db, item_id, allowed=None):
    """What one item cost on each project, from posted bills that are not reversed: quantity, amount and average rate.
    allowed limits it to the projects the reader may see (None = all); lines with no project count as office."""
    row = db.get(FinanceItem, item_id) if type(item_id) is int else None
    if row is None:
        raise ValueError('That item is not on the item and material list.')
    head = current(db, row.item_key)  # a retired item's past costs still read
    versions = select(FinanceItem.id).where(FinanceItem.item_key == head.item_key)
    reversed_ = select(FinanceReversal.original_journal_id)
    rows = db.execute(
        select(FinanceDirectBillLine.project_id, FinanceDirectBillLine.quantity_milli, FinanceDirectBillLine.quantity,
               FinanceDirectBillLine.amount_paise)
        .join(FinanceDirectBill, FinanceDirectBill.id == FinanceDirectBillLine.bill_id)
        .where(FinanceDirectBillLine.item_id.in_(versions), FinanceDirectBill.journal_id.is_not(None),
               FinanceDirectBill.journal_id.not_in(reversed_))).all()
    totals: dict = {}
    for pid, milli, qty, amount in rows:
        if allowed is not None and pid is not None and pid not in allowed:
            continue
        t = totals.setdefault(pid, {'quantity_milli': 0, 'amount_paise': 0, 'lines': 0})
        t['quantity_milli'] += milli or (qty or 0) * 1000
        t['amount_paise'] += amount
        t['lines'] += 1
    names = {p.id: p.name for p in db.scalars(select(Project).where(Project.id.in_([k for k in totals if k])))}
    out = []
    for pid, t in totals.items():
        avg = (t['amount_paise'] * 1000 + t['quantity_milli'] // 2) // t['quantity_milli'] if t['quantity_milli'] else None
        out.append({'project_id': pid, 'project': names.get(pid, 'Office / no project') if pid else 'Office / no project',
                    'quantity': t['quantity_milli'] / 1000, 'amount_paise': t['amount_paise'], 'lines': t['lines'],
                    'average_rate_paise': avg})
    out.sort(key=lambda r: r['project'])
    return {'item': {'id': head.id, 'name': head.name, 'unit': head.unit}, 'projects': out}
