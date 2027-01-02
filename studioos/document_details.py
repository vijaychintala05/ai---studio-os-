"""What a supplier bill or a client invoice says: who, when, each line, GST and TDS. Read-only, for the Details sheet."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import (AccountingEntity, FinanceDirectBill, FinanceDirectBillLine, GLAccount, Party, Project, SalesInvoice,
                 SalesInvoiceLine, SalesQuote)
from .expense_list import pick


def _quantity(line):
    """2500 thousandths is 2.5; older lines keep a whole number."""
    milli = line.quantity_milli if line.quantity_milli is not None else (line.quantity or 0) * 1000
    return f'{milli / 1000:g}' if milli else ''


def _tax(doc):
    return {'cgst_paise': int(doc.cgst_paise or 0), 'sgst_paise': int(doc.sgst_paise or 0), 'igst_paise': int(doc.igst_paise or 0)}


def bill_details(db: Session, bill: FinanceDirectBill) -> dict:
    lines = list(db.scalars(select(FinanceDirectBillLine).where(FinanceDirectBillLine.bill_id == bill.id).order_by(FinanceDirectBillLine.id)))
    accounts = pick(db, GLAccount, (x.account_id for x in lines))
    projects = pick(db, Project, (x.project_id for x in lines))
    party, company = db.get(Party, bill.supplier_id), db.get(AccountingEntity, bill.entity_id)
    tax = _tax(bill)
    return {'party_id': bill.supplier_id, 'party_name': party.name if party else '', 'party_label': 'Supplier',
            'gstin': (party.gstin or '') if party else '', 'company': company.name if company else '',
            'date': bill.bill_date, 'due_date': bill.due_date, 'note': bill.note or '',
            'projects': sorted({p.name for p in projects.values()}), **tax,
            'subtotal_paise': bill.taxable_paise if bill.taxable_paise is not None else bill.amount_paise - sum(tax.values()),
            'tds_section': bill.tds_section or '', 'tds_paise': int(bill.tds_paise or 0), 'rcm_paise': int(bill.rcm_paise or 0),
            'lines': [{'description': x.description, 'account': accounts[x.account_id].name if x.account_id in accounts else '',
                       'project': projects[x.project_id].name if x.project_id in projects else '', 'quantity': _quantity(x),
                       'rate_paise': x.unit_rate_paise, 'tax_bps': x.tax_rate_bps, 'amount_paise': x.amount_paise} for x in lines]}


def invoice_details(db: Session, invoice: SalesInvoice) -> dict:
    lines = list(db.scalars(select(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id == invoice.id).order_by(SalesInvoiceLine.id)))
    accounts = pick(db, GLAccount, (x.income_account_id for x in lines))
    party, company = db.get(Party, invoice.client_id), db.get(AccountingEntity, invoice.entity_id)
    project = db.get(Project, invoice.project_id) if invoice.project_id else None
    quote = db.get(SalesQuote, invoice.quote_id) if invoice.quote_id else None
    return {'party_id': invoice.client_id, 'quote': f'{quote.quote_number}, version {quote.version}' if quote else '', 'party_name': party.name if party else '', 'party_label': 'Client',
            'gstin': (party.gstin or '') if party else '', 'company': company.name if company else '',
            'date': invoice.invoice_date, 'due_date': invoice.due_date, 'note': invoice.note or '',
            'projects': [project.name] if project else [], **_tax(invoice), 'subtotal_paise': invoice.subtotal_paise, 'rounding_paise': int(invoice.rounding_paise or 0),
            'tds_section': '', 'tds_paise': 0, 'rcm_paise': 0,
            'lines': [{'description': x.description, 'account': accounts[x.income_account_id].name if x.income_account_id in accounts else '',
                       'project': '', 'quantity': _quantity(x), 'rate_paise': x.rate_paise, 'tax_bps': x.tax_rate_bps,
                       'amount_paise': x.taxable_paise} for x in lines]}
