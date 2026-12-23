"""Look of the PDFs (logo, brand colour, company block) and the payment history shown on bills and invoices.

Notes for anyone changing this file:
- The look is a display preference, not a business record. It lives in the existing `settings` table under
  the key `pdf_brand` (no new table, no migration) and is written only by the Admin, with an audit entry.
- Nothing here changes a money row. Payment history is read-only and shows posted payments exactly as the
  books hold them; a payment that was reversed is listed as "Reversed", never hidden and never edited.
- The logo is re-drawn by Pillow into a small PNG before it is stored, so the file that reaches the PDF
  engine is always a plain, bounded image (no metadata, no odd formats).
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from io import BytesIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from .upi import PAY_LINK, UPI_ID
from .db import (
    Config, FinanceDirectBill, FinanceDirectBillAllocation, FinanceDirectBillPayment,
    FinanceReversal, FinanceVendorCredit, GLAccount, SalesAdvanceAllocation, SalesCreditNote,
    SalesInvoice, SalesReceipt,
)

BRAND_KEY = 'pdf_brand'
DEFAULT_COLOUR = '#1E293B'
MAX_LOGO_BYTES = 300_000           # what the person uploads
MAX_LOGO_EDGE = 400                # stored logo is shrunk to fit this many pixels
TEXT_LIMITS = {'display_name': 120, 'address': 300, 'contact': 160, 'footer': 200}
_COLOUR = re.compile(r'#[0-9A-Fa-f]{6}')

DOC_KEYS = ('sales_invoice', 'supplier_bill', 'purchase_order', 'payment_voucher', 'remittance_advice', 'payment_receipt',
            'credit_note', 'quote', 'client_statement', 'vendor_statement')
STYLES = ('standard', 'compact')
DESIGNS = ('a', 'b')                 # Design A is the default look of each document, Design B the alternate
BANK_LIMIT = 300
DEFAULT_BRAND = {
    'styles': {}, 'designs': {}, 'bank_details': '', 'upi_id': '', 'pay_link': '',
    'display_name': '', 'address': '', 'contact': '', 'footer': '',
    'colour': DEFAULT_COLOUR, 'logo_png_base64': '',
    'show_payments_default': False,
}


def load_brand(db: Session | None) -> dict:
    """The saved look, with any missing or damaged value replaced by its default."""
    brand = dict(DEFAULT_BRAND)
    row = db.get(Config, BRAND_KEY) if db is not None else None
    if row and row.value:
        try:
            saved = json.loads(row.value)
        except ValueError:
            saved = {}
        if isinstance(saved, dict):
            for key in TEXT_LIMITS:
                if isinstance(saved.get(key), str):
                    brand[key] = saved[key][:TEXT_LIMITS[key]]
            if isinstance(saved.get('colour'), str) and _COLOUR.fullmatch(saved['colour']):
                brand['colour'] = saved['colour'].upper()
            if isinstance(saved.get('logo_png_base64'), str):
                brand['logo_png_base64'] = saved['logo_png_base64']
            brand['show_payments_default'] = saved.get('show_payments_default') is True
            if isinstance(saved.get('styles'), dict):
                brand['styles'] = {k: v for k, v in saved['styles'].items() if k in DOC_KEYS and v in STYLES}
            if isinstance(saved.get('designs'), dict):
                brand['designs'] = {k: v for k, v in saved['designs'].items() if k in DOC_KEYS and v in DESIGNS}
            if isinstance(saved.get('bank_details'), str):
                brand['bank_details'] = saved['bank_details'][:BANK_LIMIT]
            for key, shape in (('upi_id', UPI_ID), ('pay_link', PAY_LINK)):
                if isinstance(saved.get(key), str) and shape.fullmatch(saved[key]):
                    brand[key] = saved[key]
    return brand


def clean_logo(value: str) -> str:
    """Validate an uploaded logo and return it as a small PNG (base64). Raises ValueError in plain English."""
    text = (value or '').strip()
    if text.startswith('data:'):
        text = text.split(',', 1)[-1]
    if not text:
        return ''
    if len(text) > MAX_LOGO_BYTES * 4 // 3 + 8:
        raise ValueError('The logo file is too large. Please use a picture under 300 KB.')
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError('The logo could not be read. Please upload a PNG or JPG picture.')
    if len(raw) > MAX_LOGO_BYTES:
        raise ValueError('The logo file is too large. Please use a picture under 300 KB.')
    try:
        from PIL import Image
        with Image.open(BytesIO(raw)) as probe:
            fmt = probe.format
            probe.verify()
        if fmt not in ('PNG', 'JPEG'):
            raise ValueError('wrong format')
        with Image.open(BytesIO(raw)) as img:
            if img.width * img.height > 25_000_000:
                raise ValueError('too many pixels')
            img = img.convert('RGBA')
            img.thumbnail((MAX_LOGO_EDGE, MAX_LOGO_EDGE))
            out = BytesIO()
            img.save(out, format='PNG', optimize=True)
    except Exception:
        raise ValueError('The logo must be a normal PNG or JPG picture.')
    return base64.b64encode(out.getvalue()).decode('ascii')


def draft_brand(db: Session, data: dict) -> dict:
    """Validate edits against the stored look without saving anything."""
    brand = load_brand(db)
    for key, limit in TEXT_LIMITS.items():
        if key in data and data[key] is not None:
            val = str(data[key]).strip()
            if len(val) > limit:
                raise ValueError(f'{key.replace("_", " ").capitalize()} is too long (limit {limit} characters).')
            brand[key] = val
    if data.get('colour') is not None:
        colour = str(data['colour']).strip()
        if not _COLOUR.fullmatch(colour):
            raise ValueError('Brand colour must look like #1E293B (a # and six letters or digits).')
        brand['colour'] = colour.upper()
    if 'logo_png_base64' in data and data['logo_png_base64'] is not None:
        brand['logo_png_base64'] = clean_logo(str(data['logo_png_base64']))
    if data.get('styles') is not None:
        styles = data['styles']
        if not isinstance(styles, dict) or any(k not in DOC_KEYS or v not in STYLES for k, v in styles.items()):
            raise ValueError('Each layout style must be Standard or Compact, for a document that exists.')
        brand['styles'] = {k: v for k, v in styles.items() if v != 'standard'}
    if data.get('designs') is not None:
        designs = data['designs']
        if not isinstance(designs, dict) or any(k not in DOC_KEYS or v not in DESIGNS for k, v in designs.items()):
            raise ValueError('Each document design must be A or B, for a document that exists.')
        brand['designs'] = {k: v for k, v in designs.items() if v != 'a'}
    if data.get('bank_details') is not None:
        bank = str(data['bank_details']).strip()
        if len(bank) > BANK_LIMIT:
            raise ValueError(f'Bank details are too long (limit {BANK_LIMIT} characters).')
        brand['bank_details'] = bank
    for key, shape, wrong in (('upi_id', UPI_ID, 'A UPI ID looks like name@bank.'),
                              ('pay_link', PAY_LINK, 'The pay link must be a web address starting with https://.')):
        if data.get(key) is not None:
            val = str(data[key]).strip()
            if val and (len(val) > 200 or not shape.fullmatch(val)):
                raise ValueError(wrong)
            brand[key] = val
    if data.get('show_payments_default') is not None:
        brand['show_payments_default'] = bool(data['show_payments_default'])
    return brand


def save_brand(db: Session, data: dict) -> dict:
    brand = draft_brand(db, data)
    row = db.get(Config, BRAND_KEY)
    payload = json.dumps(brand, separators=(',', ':'))
    if row:
        row.value = payload
    else:
        db.add(Config(key=BRAND_KEY, value=payload))
    return brand


def logo_bytes(brand: dict) -> bytes | None:
    raw = brand.get('logo_png_base64') or ''
    if not raw:
        return None
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None


# ---- payment history -------------------------------------------------------------------------------------

def _reversed_journals(db: Session, journal_ids: list[int]) -> set[int]:
    ids = [j for j in journal_ids if j]
    if not ids:
        return set()
    return set(db.scalars(select(FinanceReversal.original_journal_id).where(
        FinanceReversal.original_journal_id.in_(ids))).all())


def _summary(rows: list[dict], total: int, owed: int) -> dict:
    live = [r for r in rows if not r['reversed'] and r['counts']]
    paid = sum(r['amount_paise'] for r in live)
    payments = [r for r in live if r['kind'] == 'payment']
    return {
        'rows': rows, 'total_paise': total, 'owed_paise': owed, 'settled_paise': paid,
        'payment_count': len(payments),
        'part_payment_count': len(payments) if owed > 0 else 0,
        'reversed_count': sum(1 for r in rows if r['reversed']),
    }


def invoice_payment_history(db: Session, invoice_id: int) -> dict:
    """Everything that reduced what a client owes on one sales invoice, oldest first."""
    from .sales_receipts import invoice_outstanding
    inv = db.get(SalesInvoice, invoice_id)
    if inv is None:
        raise ValueError('Invoice not found.')
    receipts = db.scalars(select(SalesReceipt).where(SalesReceipt.invoice_id == inv.id).order_by(SalesReceipt.id)).all()
    allocs = db.scalars(select(SalesAdvanceAllocation).where(SalesAdvanceAllocation.invoice_id == inv.id)
                        .order_by(SalesAdvanceAllocation.id)).all()
    notes = db.scalars(select(SalesCreditNote).where(SalesCreditNote.invoice_id == inv.id,
                                                    SalesCreditNote.journal_id.is_not(None))
                       .order_by(SalesCreditNote.id)).all()
    gone = _reversed_journals(db, [x.journal_id for x in (*receipts, *allocs, *notes)])
    accounts = {a.id: a.name for a in db.scalars(select(GLAccount).where(GLAccount.entity_id == inv.entity_id)).all()}
    rows: list[dict] = []
    for r in receipts:
        rows.append({'kind': 'payment', 'id': r.id, 'date': r.receipt_date, 'reference': r.reference,
                     'method': 'Receipt', 'account': accounts.get(getattr(r, 'deposit_account_id', None), ''), 'amount_paise': int(r.amount_paise), 'counts': True,
                     'reversed': r.journal_id in gone})
        if r.tds_paise:
            rows.append({'kind': 'tds', 'id': r.id, 'date': r.receipt_date, 'reference': r.reference,
                         'method': 'Tax deducted by client (TDS)', 'amount_paise': int(r.tds_paise),
                         'counts': True, 'reversed': r.journal_id in gone})
    for a in allocs:
        rows.append({'kind': 'advance', 'id': a.id, 'date': a.allocation_date, 'reference': f'Advance #{a.advance_id}',
                     'method': 'Advance applied', 'amount_paise': int(a.amount_paise), 'counts': True,
                     'reversed': a.journal_id in gone})
    for n in notes:
        rows.append({'kind': 'credit', 'id': n.id, 'date': n.note_date, 'reference': n.note_number,
                     'method': 'Credit note', 'amount_paise': int(n.total_paise), 'counts': True,
                     'reversed': n.journal_id in gone})
    # A loose credit note applied to this invoice later (v87). It has no journal of its own; an undo row ends it.
    from .books_extras import credit_allocation_undone
    from .db import SalesCreditNoteAllocation
    for c in db.scalars(select(SalesCreditNoteAllocation).where(SalesCreditNoteAllocation.invoice_id == inv.id)
                        .order_by(SalesCreditNoteAllocation.id)).all():
        note = db.get(SalesCreditNote, c.credit_note_id)
        rows.append({'kind': 'credit_applied', 'id': c.id, 'date': c.allocation_date,
                     'reference': note.note_number if note else f'Credit note #{c.credit_note_id}',
                     'method': 'Credit note applied', 'amount_paise': int(c.amount_paise), 'counts': True,
                     'reversed': credit_allocation_undone(db, 'credit_note', c.id)})
    # v88: a bad debt written off. Undoing it is a reversing journal, so a reversed one stays on the list, marked.
    from .db import SalesInvoiceWriteOff
    offs = db.scalars(select(SalesInvoiceWriteOff).where(SalesInvoiceWriteOff.invoice_id == inv.id,
                                                       SalesInvoiceWriteOff.journal_id.is_not(None))
                      .order_by(SalesInvoiceWriteOff.id)).all()
    off_gone = _reversed_journals(db, [w.journal_id for w in offs])
    for w in offs:
        rows.append({'kind': 'write_off', 'id': w.id, 'date': w.write_off_date, 'reference': w.reason,
                     'method': 'Bad debt written off', 'account': accounts.get(w.expense_account_id, ''),
                     'amount_paise': int(w.amount_paise), 'counts': True, 'reversed': w.journal_id in off_gone})
    rows.sort(key=lambda r: (r['date'] or '', r['kind'] != 'payment', r['id']))
    return _summary(rows, int(inv.total_paise), invoice_outstanding(db, inv.id))


def _source_ref(db: Session, a) -> str:
    """What a reader calls the advance or credit a bill allocation came from, never the internal kind name."""
    if a.source_kind == 'vendor_credit':
        note = db.get(FinanceVendorCredit, a.source_id)
        if note is not None and note.note_number:
            return note.note_number
        return f'Supplier credit #{a.source_id}'
    return f"{'Cash advance' if a.source_kind == 'cash_advance' else 'Advance'} #{a.source_id}"


def bill_payment_history(db: Session, bill_id: int) -> dict:
    """Everything that reduced what is owed on one supplier bill, oldest first."""
    from .direct_bills import direct_bill_outstanding
    bill = db.get(FinanceDirectBill, bill_id)
    if bill is None:
        raise ValueError('Bill not found.')
    pays = db.scalars(select(FinanceDirectBillPayment).where(FinanceDirectBillPayment.bill_id == bill.id)
                      .order_by(FinanceDirectBillPayment.id)).all()
    allocs = db.scalars(select(FinanceDirectBillAllocation).where(FinanceDirectBillAllocation.bill_id == bill.id)
                        .order_by(FinanceDirectBillAllocation.id)).all()
    credits = db.scalars(select(FinanceVendorCredit).where(FinanceVendorCredit.bill_id == bill.id,
                                                          FinanceVendorCredit.journal_id.is_not(None))
                         .order_by(FinanceVendorCredit.id)).all()
    gone = _reversed_journals(db, [x.journal_id for x in (*pays, *allocs, *credits)])
    from .books_extras import credit_allocation_undone
    accounts = {a.id: a.name for a in db.scalars(select(GLAccount).where(GLAccount.entity_id == bill.entity_id)).all()}
    rows: list[dict] = []
    for p in pays:
        rows.append({'kind': 'payment', 'id': p.id, 'date': p.payment_date, 'reference': p.payment_reference,
                     'method': accounts.get(p.paid_through_id, 'Payment'), 'amount_paise': int(p.amount_paise),
                     'counts': True, 'reversed': p.journal_id in gone})
    for a in allocs:
        # An allocation with no journal (a supplier credit) stays live until an undo row ends it (v87).
        label = {'vendor_credit': 'Supplier credit applied'}.get(a.source_kind, 'Advance applied')
        undone = (a.journal_id in gone) if a.journal_id is not None else credit_allocation_undone(db, 'direct_bill', a.id)
        rows.append({'kind': 'advance', 'id': a.id, 'date': a.allocation_date, 'reference': _source_ref(db, a),
                     'method': label, 'amount_paise': int(a.amount_paise), 'counts': True, 'source_kind': a.source_kind,
                     'reversed': undone})
    for c in credits:
        rows.append({'kind': 'credit', 'id': c.id, 'date': c.note_date, 'reference': c.note_number,
                     'method': 'Supplier credit note', 'amount_paise': int(c.total_paise), 'counts': True,
                     'reversed': c.journal_id in gone})
    rows.sort(key=lambda r: (r['date'] or '', r['kind'] != 'payment', r['id']))
    return _summary(rows, int(bill.amount_paise), direct_bill_outstanding(db, bill.id))
