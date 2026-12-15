"""Sales by client and purchases by supplier (Zoho Books: "Sales by Customer", "Purchases by Vendor").

Each row totals one party's posted, unreversed invoices or bills dated in the range, takes off credit notes dated in
the range, and says what is still owed on those documents. What is owed comes from the same formulas the receivable
and payable screens use (sales_receipts._invoice_owed_expr and books_routes.bill_rows), so the figures agree."""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AccountingEntity, FinanceReversal, FinanceVendorCredit, Party, SalesCreditNote, SalesInvoice
from .validators import day_or_none


def _day(value: str | None, label: str) -> str | None:
    if value in (None, ''):
        return None
    day = day_or_none(value)
    if day is None:
        raise ValueError(f'{label} must be a date like 2026-04-01.')
    return day.isoformat()


def _in_range(day: str | None, start: str | None, end: str | None) -> bool:
    if start is None and end is None:
        return True
    if not day:
        return False
    return (start is None or day >= start) and (end is None or day <= end)


def _entity(db: Session, entity_id: int) -> None:
    if not db.get(AccountingEntity, entity_id):
        raise LookupError('Entity not found')


def _unreversed(journal_col):
    return ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_col).exists()


def _names(db: Session, ids) -> dict[int, str]:
    ids = list(ids)
    return {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_(ids or [-1])))}


def _totals(rows: list[dict], keys: tuple[str, ...]) -> dict:
    return {k: sum(int(r[k]) for r in rows) for k in keys}


def sales_by_client(db: Session, entity_id: int, date_from: str | None = None, date_to: str | None = None) -> dict:
    from .sales_receipts import _invoice_owed_expr
    _entity(db, entity_id)
    start, end = _day(date_from, 'From date'), _day(date_to, 'To date')
    by: dict[int, dict] = {}

    def row(cid: int) -> dict:
        return by.setdefault(cid, {'client_id': cid, 'invoice_count': 0, 'before_tax_paise': 0, 'tax_paise': 0,
                                   'total_paise': 0, 'credit_notes_paise': 0, 'owed_paise': 0})

    invoices = db.execute(select(SalesInvoice, _invoice_owed_expr()).where(
        SalesInvoice.entity_id == entity_id, SalesInvoice.journal_id.is_not(None), _unreversed(SalesInvoice.journal_id)))
    for inv, owed in invoices:
        if not _in_range(inv.invoice_date, start, end):
            continue
        r = row(inv.client_id)
        r['invoice_count'] += 1
        r['before_tax_paise'] += int(inv.subtotal_paise)
        r['tax_paise'] += int(inv.cgst_paise or 0) + int(inv.sgst_paise or 0) + int(inv.igst_paise or 0)
        r['total_paise'] += int(inv.total_paise)
        r['owed_paise'] += max(0, int(owed or 0))
    notes = db.scalars(select(SalesCreditNote).where(
        SalesCreditNote.entity_id == entity_id, SalesCreditNote.journal_id.is_not(None), _unreversed(SalesCreditNote.journal_id)))
    for note in notes:
        if _in_range(note.note_date, start, end):
            row(note.client_id)['credit_notes_paise'] += int(note.total_paise)
    names = _names(db, by)
    rows = []
    for r in by.values():
        r['client_name'] = names.get(r['client_id'], f"Client {r['client_id']}")
        r['net_paise'] = r['total_paise'] - r['credit_notes_paise']
        rows.append(r)
    rows.sort(key=lambda r: (-r['net_paise'], r['client_name']))
    keys = ('invoice_count', 'before_tax_paise', 'tax_paise', 'total_paise', 'credit_notes_paise', 'net_paise', 'owed_paise')
    return {'entity_id': entity_id, 'date_from': start, 'date_to': end, 'rows': rows, 'totals': _totals(rows, keys)}


def purchases_by_supplier(db: Session, entity_id: int, date_from: str | None = None, date_to: str | None = None) -> dict:
    from .books_routes import _today, bill_rows
    _entity(db, entity_id)
    start, end = _day(date_from, 'From date'), _day(date_to, 'To date')
    by: dict[int, dict] = {}

    def row(sid: int) -> dict:
        return by.setdefault(sid, {'supplier_id': sid, 'bill_count': 0, 'billed_paise': 0,
                                   'supplier_credits_paise': 0, 'owed_paise': 0})

    for b in bill_rows(db, _today(), entity_id=entity_id):
        if b['reversed'] or not _in_range(b.get('bill_date'), start, end):
            continue
        r = row(b['supplier_id'])
        r['bill_count'] += 1
        r['billed_paise'] += int(b['amount_paise'])
        r['owed_paise'] += max(0, int(b['owed_paise']))
    credits = db.scalars(select(FinanceVendorCredit).where(
        FinanceVendorCredit.entity_id == entity_id, FinanceVendorCredit.journal_id.is_not(None),
        _unreversed(FinanceVendorCredit.journal_id)))
    for vc in credits:
        if _in_range(vc.note_date, start, end):
            row(vc.supplier_id)['supplier_credits_paise'] += int(vc.total_paise)
    names = _names(db, by)
    rows = []
    for r in by.values():
        r['supplier_name'] = names.get(r['supplier_id'], f"Supplier {r['supplier_id']}")
        r['net_paise'] = r['billed_paise'] - r['supplier_credits_paise']
        rows.append(r)
    rows.sort(key=lambda r: (-r['net_paise'], r['supplier_name']))
    keys = ('bill_count', 'billed_paise', 'supplier_credits_paise', 'net_paise', 'owed_paise')
    return {'entity_id': entity_id, 'date_from': start, 'date_to': end, 'rows': rows, 'totals': _totals(rows, keys)}
