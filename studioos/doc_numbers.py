"""Document numbers compared the way a person reads them.

"INV-101", "inv-101" and " INV-101 " are one number to anyone reading a bill, so duplicate checks ignore case and
surrounding spaces. A supplier's own bill or credit number stays free once the entry that used it has been reversed,
because the corrected entry carries the same number; StudioOS's own invoice and credit-note numbers are never reused."""
from __future__ import annotations

from sqlalchemy import func, select

from .db import FinanceReversal


def same_number(column, number: str):
    """SQL condition: the stored number equals `number`, ignoring case and spaces at either end."""
    return func.lower(func.trim(column)) == number.strip().lower()


def not_reversed(journal_column):
    """SQL condition: the entry posted in `journal_column` has not been reversed."""
    return ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_column).exists()


def taken_number(db, number_column, number: str, *conditions):
    """The number as already stored for a matching row, or None when the number is free."""
    return db.scalar(select(number_column).where(same_number(number_column, number), *conditions).limit(1))


def duplicate_bill_message(db, entity_id: int, supplier_id: int, number: str) -> str | None:
    """Why `number` cannot be used for another bill from this supplier, or None when it can.

    Both kinds of supplier bill (against a purchase order, and direct) share one numbering per supplier."""
    from .db import FinanceDirectBill, FinanceSupplierBill
    for model in (FinanceDirectBill, FinanceSupplierBill):
        taken = taken_number(db, model.invoice_number, number, model.entity_id == entity_id,
                             model.supplier_id == supplier_id, not_reversed(model.journal_id))
        if taken:
            return (f'Duplicate bill: this supplier already has bill {taken} in this company. '
                    'Check whether it was entered already.')
    return None
