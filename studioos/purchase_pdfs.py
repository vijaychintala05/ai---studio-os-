"""A4 PDFs for Purchase Orders, Supplier Bills and Payment Vouchers.
This file only gathers the facts from approved, posted rows (read-only); each job has its own layout in
pdf_templates.py, wearing the logo and brand colour saved in Settings (pdf_branding.py).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import (
    AccountingEntity,
    FinanceDirectBill,
    FinanceDirectBillLine,
    FinanceDirectBillPayment,
    FinancePurchaseOrder,
    FinanceReversal,
    FinanceSupplierBill,
    FinanceSupplierCashPayment,
    FinanceSupplierPayment,
    FinanceTaxSetting,
    GLAccount,
    Party,
    Project,
    RegisteredBank,
)
from .direct_bills import direct_bill_outstanding, po_billed_paise
from .pdf_branding import bill_payment_history, load_brand
from .pdf_templates import Look, pretty_date, render_bill, render_po, render_remittance, render_voucher
from .money_format import account_label
from .po_models import PoLine


def _company_gstin(db: Session, entity_id: int) -> str:
    row = db.scalar(
        select(FinanceTaxSetting.gstin)
        .where(FinanceTaxSetting.entity_id == entity_id)
        .order_by(FinanceTaxSetting.id.desc())
        .limit(1)
    )
    return (row or '').strip()


def _look(db: Session, company, entity_id: int, doc_type: str) -> Look:
    return Look(load_brand(db), company.name if company else 'StudioOS', _company_gstin(db, entity_id), doc_type)


def render_purchase_order_pdf(db: Session, po_id: int) -> bytes:
    """Purchase order sheet for an approved PO."""
    po = db.get(FinancePurchaseOrder, po_id)
    if po is None:
        raise ValueError('Purchase order not found.')
    company = db.get(AccountingEntity, po.entity_id)
    vendor = db.get(Party, po.supplier_id)
    proj = db.get(Project, po.project_id)
    lines = db.scalars(select(PoLine).where(PoLine.po_id == po.id).order_by(PoLine.id)).all()
    billed = po_billed_paise(db, po.id)
    rows = [{'item': str(ln.item), 'qty': ln.qty, 'unit_rate_paise': ln.unit_rate_paise,
             'line_total_paise': ln.qty * ln.unit_rate_paise} for ln in lines]
    if not rows:
        rows = [{'item': f'Purchase Order {po.po_number}', 'qty': 1, 'unit_rate_paise': po.amount_paise,
                 'line_total_paise': po.amount_paise}]
    from .purchase_orders import order_details
    said = order_details(db, [po])[po.id]
    by = [f"Deliver by {pretty_date(said['delivery_date'])}."] if said.get('delivery_date') else []
    data = {'deliver_to': said.get('delivery_place', ''), 'order_date': said.get('order_date', ''),
            'terms': ' '.join([*by, *([said['note']] if said.get('note') else [])]),
            'po_number': po.po_number, 'status': po.status, 'vendor_name': vendor.name if vendor else '',
            'vendor_address': vendor.billing_address if vendor and vendor.billing_address else '',
            'vendor_gstin': vendor.gstin if vendor and vendor.gstin else '', 'project_name': proj.name if proj else '',
            'amount_paise': po.amount_paise, 'billed_paise': billed, 'remaining_paise': max(0, po.amount_paise - billed),
            'ticket_id': po.ticket_id, 'lines': rows}
    return render_po(data, _look(db, company, po.entity_id, 'purchase_order'))


def render_supplier_bill_pdf(db: Session, bill_id: int, *, show_payments: bool | None = None) -> bytes:
    """Supplier bill with GST and TDS. `show_payments` adds the payment history (None = use the Settings default)."""
    bill = db.get(FinanceDirectBill, bill_id)
    if bill is None or not bill.journal_id:
        raise ValueError('Posted supplier bill not found.')
    company = db.get(AccountingEntity, bill.entity_id)
    vendor = db.get(Party, bill.supplier_id)
    lines = db.scalars(select(FinanceDirectBillLine).where(FinanceDirectBillLine.bill_id == bill.id).order_by(FinanceDirectBillLine.id)).all()
    accs = {a.id: a for a in db.scalars(select(GLAccount).where(GLAccount.entity_id == bill.entity_id)).all()}
    projs = {p.id: p.name for p in db.scalars(select(Project)).all()}
    po = db.get(FinancePurchaseOrder, bill.po_id) if bill.po_id else None
    reversed_ = bool(db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == bill.journal_id)))
    history = bill_payment_history(db, bill.id)
    brand = load_brand(db)
    if show_payments is None:
        show_payments = brand['show_payments_default']
    data = {
        'invoice_number': bill.invoice_number, 'bill_date': bill.bill_date, 'due_date': bill.due_date,
        'payment_terms_days': bill.payment_terms_days, 'supply_type': bill.supply_type, 'vendor_name': vendor.name if vendor else '',
        'vendor_gstin': vendor.gstin if vendor and vendor.gstin else '', 'vendor_pan': vendor.pan if vendor and vendor.pan else '',
        'po_number': po.po_number if po else '',
        **({'po_total_paise': po.amount_paise,
            'po_billed_before_paise': max(0, po_billed_paise(db, po.id) - (bill.taxable_paise if bill.taxable_paise is not None else bill.amount_paise))}
           if po else {}),
        'taxable_paise': bill.taxable_paise if bill.taxable_paise is not None else bill.amount_paise,
        'cgst_paise': bill.cgst_paise, 'sgst_paise': bill.sgst_paise, 'igst_paise': bill.igst_paise,
        'tds_paise': bill.tds_paise, 'tds_section': bill.tds_section, 'amount_paise': bill.amount_paise,
        'owed_paise': history['owed_paise'], 'reversed': reversed_, 'journal_id': bill.journal_id, 'ticket_id': bill.ticket_id,
        'lines': [{'account': account_label(accs[ln.account_id]) if ln.account_id in accs else f'#{ln.account_id}',
                   'project': projs.get(ln.project_id) or 'Office', 'description': ln.description or '-',
                   'amount_paise': ln.amount_paise, 'tax_paise': ln.tax_paise or 0} for ln in lines],
    }
    return render_bill(data, Look(brand, company.name if company else 'StudioOS', _company_gstin(db, bill.entity_id), 'supplier_bill'),
                       history if show_payments else None)


def _balance_after_payment(db: Session, bill, payment_id: int) -> int:
    """What was left on the bill right after this payment, counting only what was paid or credited up to it (the
    bill's own history order). Before, the voucher and remittance printed what the bill owes today, so the voucher
    for a first part-payment said 'Balance on bill Rs 0' once the rest was paid."""
    if not direct_bill_outstanding(db, bill.id) and db.scalar(select(FinanceReversal.id).where(
            FinanceReversal.original_journal_id == bill.journal_id)):
        return 0
    left = int(bill.amount_paise)
    for row in bill_payment_history(db, bill.id)['rows']:
        if row['counts'] and not row['reversed']:
            left -= int(row['amount_paise'])
        if row['kind'] == 'payment' and row['id'] == payment_id:
            break
    return max(0, left)


def _voucher_data(db: Session, payment_id: int, kind: str) -> tuple[dict, int]:
    """The figures of one posted supplier payment, shared by the voucher and the remittance advice."""
    bill_total = bill_balance = None
    if kind == 'direct':
        pay = db.get(FinanceDirectBillPayment, payment_id)
        if pay is None or not pay.journal_id:
            raise ValueError('Posted direct bill payment not found.')
        bill = db.get(FinanceDirectBill, pay.bill_id)
        entity_id, supplier_id, inv_no = bill.entity_id, bill.supplier_id, bill.invoice_number
        acc = db.get(GLAccount, pay.paid_through_id)
        paid_through = acc.name if acc else f'Account #{pay.paid_through_id}'
        pdate, ref, amt, jid, tid = pay.payment_date, pay.payment_reference, pay.amount_paise, pay.journal_id, pay.ticket_id
        bill_total, bill_balance = bill.amount_paise, _balance_after_payment(db, bill, pay.id)
    else:
        # Bank (po) and cash (po_cash) payments are numbered separately; looking in both could open the wrong one.
        pay = db.get(FinanceSupplierCashPayment if kind == 'po_cash' else FinanceSupplierPayment, payment_id)
        if pay is None or not pay.journal_id:
            raise ValueError('Posted supplier payment not found.')
        bill = db.get(FinanceSupplierBill, pay.bill_id)
        entity_id, supplier_id, inv_no = bill.entity_id, bill.supplier_id, bill.invoice_number
        if isinstance(pay, FinanceSupplierPayment):
            bank = db.get(RegisteredBank, pay.bank_id)
            paid_through = bank.display_name if bank else f'Bank #{pay.bank_id}'
        else:
            acc = db.get(GLAccount, pay.paid_through_id)
            paid_through = acc.name if acc else f'Account #{pay.paid_through_id}'
        pdate, ref, amt, jid, tid = pay.payment_date or '', pay.payment_reference, pay.amount_paise, pay.journal_id, pay.ticket_id
    company = db.get(AccountingEntity, entity_id)
    vendor = db.get(Party, supplier_id)
    data = {'reference': ref, 'vendor_name': vendor.name if vendor else '', 'vendor_gstin': vendor.gstin if vendor and vendor.gstin else '',
            'amount_paise': amt, 'payment_date': pdate, 'paid_through': paid_through, 'invoice_number': inv_no,
            'bill_total_paise': bill_total, 'bill_balance_paise': bill_balance, 'journal_id': jid, 'ticket_id': tid,
            'bill_date': getattr(bill, 'bill_date', None)}
    return data, entity_id


def render_payment_voucher_pdf(db: Session, payment_id: int, *, kind: str = 'direct') -> bytes:
    """Internal payment voucher for one posted supplier payment."""
    data, entity_id = _voucher_data(db, payment_id, kind)
    return render_voucher(data, _look(db, db.get(AccountingEntity, entity_id), entity_id, 'payment_voucher'))


def render_remittance_pdf(db: Session, payment_id: int, *, kind: str = 'direct') -> bytes:
    """Remittance advice: the letter to the supplier. It leaves out the internal journal and ticket numbers."""
    data, entity_id = _voucher_data(db, payment_id, kind)
    data = {k: v for k, v in data.items() if k not in ('journal_id', 'ticket_id')}
    return render_remittance(data, _look(db, db.get(AccountingEntity, entity_id), entity_id, 'remittance_advice'))
