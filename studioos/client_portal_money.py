"""Client portal: the client's own invoices and receipts, read-only.

Rules this file keeps:
- Nothing is shown unless the Admin switched on "Show invoices in the client portal".
- Only posted, not reversed invoices of THIS address's project whose client is the project's client. The project comes
  from the web address (portal_context), never from anything the client sends.
- Only what the client already gets on paper: numbers, dates, amounts and the same PDFs. No costs, journals or notes
  from inside the studio. There is nothing to write here.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from .client_portal_routes import PortalContext, portal_context
from .money_format import inr
from .db import FinanceReversal, Project, SalesInvoice, SalesReceipt, SessionLocal
from .settings_catalog import value as setting

router = APIRouter()


def _invoices(db, ctx: PortalContext) -> list[SalesInvoice]:
    project = db.get(Project, ctx.project_id)
    if not setting('portal_invoices', db) or project is None or project.client_id is None:
        return []
    return list(db.scalars(select(SalesInvoice).where(
        SalesInvoice.project_id == project.id, SalesInvoice.client_id == project.client_id, SalesInvoice.journal_id.is_not(None),
        SalesInvoice.journal_id.not_in(select(FinanceReversal.original_journal_id)))
        .order_by(SalesInvoice.invoice_date.desc(), SalesInvoice.id.desc())))


def _receipts(db, invoice_ids) -> list[SalesReceipt]:
    return list(db.scalars(select(SalesReceipt).where(
        SalesReceipt.invoice_id.in_(invoice_ids or [-1]), SalesReceipt.journal_id.is_not(None),
        SalesReceipt.journal_id.not_in(select(FinanceReversal.original_journal_id)))
        .order_by(SalesReceipt.receipt_date.desc(), SalesReceipt.id.desc())))


def _file(name: str, content: bytes) -> Response:
    safe = ''.join(c if c.isalnum() or c in '-_.' else '_' for c in name)[:80]
    return Response(content=content, media_type='application/pdf', headers={'Content-Disposition': f'inline; filename="{safe}"'})


@router.get('/portal-api/money')
def portal_money(ctx: PortalContext = Depends(portal_context)):
    from .chart_of_accounts import local_today
    from .pdf_branding import invoice_payment_history
    from .retention import position, terms
    with SessionLocal() as db:
        if not setting('portal_invoices', db):
            return {'shown': False}
        rows = _invoices(db, ctx)
        numbers = {r.id: r.invoice_number for r in rows}
        invoices = [{'id': r.id, 'number': r.invoice_number, 'date': r.invoice_date, 'due_date': r.due_date,
                     'total_paise': r.total_paise, 'owed_paise': invoice_payment_history(db, r.id)['owed_paise']} for r in rows]
        kept, today = terms(db, 'sales_invoice', rows), local_today().isoformat()
        for row in invoices:   # retention the client keeps is not asked for before its own day
            now = position(row['owed_paise'], kept.get(row['id']), row['due_date'], today)
            row.update(due_paise=now['due_paise'], due_now=inr(now['due_paise'], always_decimals=True), due_date=now['due_date'],
                       held_paise=now['held_paise'], held=inr(now['held_paise'], always_decimals=True), held_until=now['held_until'])
        for row in invoices:   # written here as the PDFs write it; the portal page formats no money itself
            row['total'], row['owed'] = inr(row['total_paise'], always_decimals=True), inr(row['owed_paise'], always_decimals=True)
        receipts = [{'id': r.id, 'reference': r.reference, 'date': r.receipt_date, 'amount_paise': r.amount_paise,
                     'amount': inr(r.amount_paise, always_decimals=True), 'invoice_number': numbers[r.invoice_id]} for r in _receipts(db, list(numbers))]
    due = sum(i['due_paise'] for i in invoices)
    return {'shown': True, 'invoices': invoices, 'receipts': receipts, 'due_paise': due, 'due': inr(due, always_decimals=True)}


@router.get('/portal-api/money/invoices/{invoice_id}/pdf')
def portal_invoice_pdf(invoice_id: int, ctx: PortalContext = Depends(portal_context)):
    from .sales_routes import invoice_pdf
    with SessionLocal() as db:
        inv = next((r for r in _invoices(db, ctx) if r.id == invoice_id), None)
        if inv is None:
            raise HTTPException(404, 'Not found')
        return _file(*invoice_pdf(db, inv))


@router.get('/portal-api/money/receipts/{receipt_id}/pdf')
def portal_receipt_pdf(receipt_id: int, ctx: PortalContext = Depends(portal_context)):
    from .sales_routes import receipt_pdf
    with SessionLocal() as db:
        ids = [r.id for r in _invoices(db, ctx)]
        rec = next((r for r in _receipts(db, ids) if r.id == receipt_id), None)
        if rec is None:
            raise HTTPException(404, 'Not found')
        name, pdf = receipt_pdf(db, rec, db.get(SalesInvoice, rec.invoice_id))
        return _file(f'{name}.pdf', pdf)
