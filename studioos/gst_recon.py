"""GSTR-2B reconciliation and the TDS receivable summary (plan 16). Both only read: an uploaded GSTR-2B file is compared
with the recorded supplier bills and is not stored. A figure agrees when every tax head is within ₹1 (100 paise)."""
from __future__ import annotations

import csv
import io
import json
import re
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AccountingEntity, FinanceDirectBill, FinanceReversal, Party, SalesInvoice, SalesReceipt
from .amount_text import AmountError, paise_from_digits

TOLERANCE_PAISE = 100
MAX_ROWS = 20000
HEADS = ('taxable_paise', 'cgst_paise', 'sgst_paise', 'igst_paise')


def _paise(value) -> int:
    text = str(value if value not in (None, '') else '0').strip() or '0'
    try:
        return paise_from_digits(text)
    except AmountError as error:
        if error.reason == 'negative':
            raise ValueError('An amount in the GSTR-2B file is negative.')
        if error.reason == 'decimals':
            raise ValueError(f'"{value}" has more than two decimals.')
        raise ValueError(f'"{value}" is not an amount.')


def norm_invoice(number: str) -> str:
    """Compare invoice numbers ignoring case, spaces and punctuation, and leading zeros."""
    return re.sub(r'[^A-Z0-9]', '', str(number or '').upper()).lstrip('0')


def parse_2b(text: str) -> list[dict]:
    """Rows of {gstin, invoice_number, invoice_date, taxable_paise, cgst_paise, sgst_paise, igst_paise} from the portal JSON or a CSV."""
    text = (text or '').strip()
    if not text:
        raise ValueError('The GSTR-2B file is empty.')
    rows = []
    if text[0] in '{[':
        try:
            doc = json.loads(text)
        except ValueError:
            raise ValueError('The GSTR-2B file is not valid JSON.')
        data = doc.get('data', doc) if isinstance(doc, dict) else {}
        b2b = ((data.get('docdata') or {}).get('b2b')) or data.get('b2b') or []
        for sup in b2b:
            for inv in sup.get('inv', []):
                rows.append({'gstin': str(sup.get('ctin', '')).strip().upper(), 'invoice_number': str(inv.get('inum', '')),
                             'invoice_date': str(inv.get('dt', '')), 'taxable_paise': _paise(inv.get('txval')),
                             'cgst_paise': _paise(inv.get('cgst')), 'sgst_paise': _paise(inv.get('sgst')), 'igst_paise': _paise(inv.get('igst'))})
    else:
        reader = csv.DictReader(io.StringIO(text))
        need = {'gstin', 'invoice_number', 'taxable', 'cgst', 'sgst', 'igst'}
        if not reader.fieldnames or need - {h.strip().lower() for h in reader.fieldnames}:
            raise ValueError('The CSV needs the columns: gstin, invoice_number, invoice_date, taxable, cgst, sgst, igst (in rupees).')
        for n, r in enumerate(reader, start=2):
            r = {k.strip().lower(): v for k, v in r.items() if k}
            try:
                amounts = {f'{h}_paise': _paise(r.get(h)) for h in ('taxable', 'cgst', 'sgst', 'igst')}
            except ValueError as error:
                raise ValueError(f'Row {n}, invoice {(r.get("invoice_number") or "").strip() or "with no number"}: {error} Correct it in the file and choose the file again.')
            rows.append({'gstin': (r.get('gstin') or '').strip().upper(), 'invoice_number': r.get('invoice_number') or '',
                         'invoice_date': r.get('invoice_date') or '', **amounts})
    if len(rows) > MAX_ROWS:
        raise ValueError(f'The file has more than {MAX_ROWS} invoices. Split it by month.')
    return rows


def reconcile_2b(db: Session, entity_id: int, rows: list[dict], *, date_from: str | None = None, date_to: str | None = None) -> dict:
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    reversed_ids = set(db.scalars(select(FinanceReversal.original_journal_id)))
    parties = {p.id: p for p in db.scalars(select(Party))}
    books: dict[tuple[str, str], dict] = {}
    for b in db.scalars(select(FinanceDirectBill).where(FinanceDirectBill.entity_id == entity_id, FinanceDirectBill.journal_id.is_not(None))):
        if b.journal_id in reversed_ids or (date_from and b.bill_date < date_from) or (date_to and b.bill_date > date_to):
            continue
        gstin = (getattr(parties.get(b.supplier_id), 'gstin', '') or '').strip().upper()
        if not (b.cgst_paise or b.sgst_paise or b.igst_paise):
            continue
        books[(gstin, norm_invoice(b.invoice_number))] = {'bill_id': b.id, 'supplier_name': parties[b.supplier_id].name, 'gstin': gstin, 'invoice_number': b.invoice_number, 'bill_date': b.bill_date,
                                                         'taxable_paise': b.taxable_paise or 0, 'cgst_paise': b.cgst_paise, 'sgst_paise': b.sgst_paise,
                                                         'igst_paise': b.igst_paise}
    out = {'matched': [], 'mismatch': [], 'in_books_only': [], 'in_2b_only': []}
    names = {(p.gstin or '').strip().upper(): p.name for p in parties.values() if p.gstin and not p.deleted_at}
    seen = set()
    for r in rows:
        key = (r['gstin'], norm_invoice(r['invoice_number']))
        if key in seen:
            raise ValueError(f'Invoice {r["invoice_number"]} from {r["gstin"]} is in the file twice.')
        seen.add(key)
        mine = books.get(key)
        if mine is None:
            out['in_2b_only'].append({**r, 'supplier_name': names.get(r['gstin'], '')}); continue
        diff = {h: r[h] - mine[h] for h in HEADS}
        item = {'gstin': r['gstin'], 'invoice_number': r['invoice_number'], 'bill_id': mine['bill_id'], 'supplier_name': mine['supplier_name'],
                'books': {h: mine[h] for h in HEADS}, 'gstr2b': {h: r[h] for h in HEADS}, 'difference': diff}
        (out['matched'] if all(abs(v) <= TOLERANCE_PAISE for v in diff.values()) else out['mismatch']).append(item)
    out['in_books_only'] = [v for k, v in books.items() if k not in seen]
    tax = lambda x: x['cgst_paise'] + x['sgst_paise'] + x['igst_paise']
    out['totals'] = {'matched': len(out['matched']), 'mismatch': len(out['mismatch']), 'in_books_only': len(out['in_books_only']),
                     'in_2b_only': len(out['in_2b_only']),
                     'tax_at_risk_paise': sum(tax(v) for v in out['in_books_only']) + sum(abs(sum(i['difference'][h] for h in HEADS[1:])) for i in out['mismatch']),
                     'tolerance_paise_per_head': TOLERANCE_PAISE}
    return out


def tds_receivable(db: Session, entity_id: int, *, date_from: str | None = None, date_to: str | None = None) -> dict:
    """Tax deducted by clients on their payments to us: the credit we claim, by client, from posted receipts."""
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    reversed_ids = set(db.scalars(select(FinanceReversal.original_journal_id)))
    parties = {p.id: p for p in db.scalars(select(Party))}
    by: dict[int, dict] = {}
    q = select(SalesReceipt, SalesInvoice).join(SalesInvoice, SalesInvoice.id == SalesReceipt.invoice_id).where(
        SalesInvoice.entity_id == entity_id, SalesReceipt.tds_paise > 0, SalesReceipt.journal_id.is_not(None))
    for rec, inv in db.execute(q):
        if rec.journal_id in reversed_ids or (date_from and rec.receipt_date < date_from) or (date_to and rec.receipt_date > date_to):
            continue
        cid = getattr(inv, 'client_id', None) or getattr(inv, 'party_id', None)
        g = by.setdefault(cid, {'client_id': cid, 'client_name': getattr(parties.get(cid), 'name', None) or 'Unknown client', 'receipts': 0, 'tds_paise': 0})
        g['receipts'] += 1; g['tds_paise'] += rec.tds_paise
    rows = sorted(by.values(), key=lambda g: (-g['tds_paise'], g['client_name']))
    return {'clients': rows, 'total_tds_paise': sum(g['tds_paise'] for g in rows)}
