"""Database side of the purchase order approval rule (see po_rules_core)."""
from __future__ import annotations

from sqlalchemy import func, select

from . import po_rules_core as core
from .db import FinancePurchaseOrder
from .po_models import PoLine
from .quantity import qty_number
from .work_mgmt_models import BoqItem


def boq_ordered(db, boq_item_ids) -> dict[int, int | float]:
    """BOQ item id to the quantity already on approved purchase orders."""
    rows = db.execute(select(PoLine.boq_item_id, func.coalesce(func.sum(func.coalesce(PoLine.quantity_milli, PoLine.qty * 1000)), 0)).join(
        FinancePurchaseOrder, FinancePurchaseOrder.id == PoLine.po_id).where(
        PoLine.boq_item_id.in_(list(boq_item_ids)), FinancePurchaseOrder.status == 'approved').group_by(PoLine.boq_item_id))
    return {item: qty_number(int(milli)) for item, milli in rows}


def reasons_for(db, d):
    """Why PO data d (supplier_id, optional lines) needs the owner; empty means a manager may approve it."""
    supplier = d.get('supplier_id')
    lines = d.get('lines')
    prior = bool(type(supplier) is int and db.scalar(select(FinancePurchaseOrder.id).where(FinancePurchaseOrder.supplier_id == supplier).limit(1)))

    earlier = {}

    def last_rate(item):
        # The same item however it was typed ("Plywood 18 mm" = "18mm plywood"): compare the normalised names.
        if not earlier:
            for name, rate in db.execute(select(PoLine.item, PoLine.unit_rate_paise)
                                         .join(FinancePurchaseOrder, FinancePurchaseOrder.id == PoLine.po_id)
                                         .where(FinancePurchaseOrder.supplier_id == supplier)
                                         .order_by(PoLine.po_id.asc(), PoLine.id.asc())):
                earlier[core.item_key(name)] = rate          # later rows overwrite: the latest rate wins
            earlier[None] = None
        return earlier.get(core.item_key(item))

    def boq_room(boq_item_id):
        planned = db.scalar(select(BoqItem.planned_qty).where(BoqItem.id == boq_item_id))
        if planned is None:
            return None
        return float(planned), boq_ordered(db, [boq_item_id]).get(boq_item_id, 0)
    return core.owner_reasons(lines if isinstance(lines, list) else None, prior, last_rate, boq_room)
