"""PO line detail (schema v33): the lines of a purchase order, kept so the owner-approval rule can compare rates with the
vendor's last rate. New table only; a PO without lines still works and is judged by the owner."""
from __future__ import annotations

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class PoLine(Base):
    __tablename__ = 'finance_po_lines'
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey('finance_purchase_orders.id'), index=True)
    item: Mapped[str] = mapped_column(String(120))
    qty: Mapped[int] = mapped_column(Integer)
    unit_rate_paise: Mapped[int] = mapped_column(BigInteger)
    # v127: the quantity in thousandths, so 12.5 metres is 12500 (qty above keeps the whole number for older readers), and its unit.
    quantity_milli: Mapped[int | None] = mapped_column(BigInteger, CheckConstraint('quantity_milli > 0', name='ck_po_line_qty_milli'), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    estimate_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Schema v85: the BOQ item this line buys for (optional). The owner rule compares the total ordered with the BOQ quantity.
    boq_item_id: Mapped[int | None] = mapped_column(ForeignKey('boq_items.id'), nullable=True, index=True)
