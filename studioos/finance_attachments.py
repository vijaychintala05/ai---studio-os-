"""M2-6: Append-only document attachments across all money entries (direct bills,
supplier bills, payments, transfers, manual journals, expenses) with SHA-256
duplicate receipt detection. Every link travels through an approval ticket.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session

from .db import (AccountingEntity, Document, GLAccount, FinanceAttachment, FinanceDirectBill,
                 FinanceDirectBillPayment, FinanceExpense, FinanceManualJournal,
                 FinanceSupplierBill, FinanceSupplierPayment, FinanceTransfer)

ATTACHMENT_TYPES = frozenset({'finance_attach_document'})
ATTACHMENT_FIELDS = {
    'finance_attach_document': {'entity_id', 'target_kind', 'target_id', 'document_id', 'note'},
}

TARGET_MODELS = {
    'direct_bill': FinanceDirectBill,
    'supplier_bill': FinanceSupplierBill,
    'payment': FinanceSupplierPayment,
    'direct_bill_payment': FinanceDirectBillPayment,
    'transfer': FinanceTransfer,
    'manual_journal': FinanceManualJournal,
    'expense': FinanceExpense,
    'gl_account': GLAccount,   # a file on a chart-of-accounts account (plan 5.O)
}


def compute_doc_sha256(doc: Document) -> str:
    path = Path(doc.relative_path) if doc.relative_path else None
    if path and path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return hashlib.sha256(f'doc:{doc.id}:{doc.name}:{doc.relative_path}'.encode('utf-8')).hexdigest()


def find_duplicates(db: Session, entity_id: int, sha256: str, exclude_kind: str = '', exclude_id: int = 0) -> list[dict]:
    rows = db.scalars(select(FinanceAttachment).where(
        FinanceAttachment.entity_id == entity_id,
        FinanceAttachment.sha256 == sha256,
    ).order_by(FinanceAttachment.id)).all()
    return [
        {'id': r.id, 'target_kind': r.target_kind, 'target_id': r.target_id, 'document_id': r.document_id}
        for r in rows if not (r.target_kind == exclude_kind and r.target_id == exclude_id)
    ]


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ != 'finance_attach_document':
        raise ValueError(f'Unknown attachment item type: {typ}')
    ent_id = int(d.get('entity_id') or 0)
    if not db.get(AccountingEntity, ent_id):
        raise ValueError('Choose a valid company.')
    kind = str(d.get('target_kind') or '').strip().lower()
    model = TARGET_MODELS.get(kind)
    if not model:
        raise ValueError(f'Unsupported money entry type: {kind!r}.')
    target_id = int(d.get('target_id') or 0)
    target = db.get(model, target_id)
    if not target:
        raise ValueError(f'{kind.replace("_", " ").title()} #{target_id} not found.')
    if getattr(target, 'entity_id', ent_id) != ent_id:
        raise ValueError('That record belongs to another company.')
    doc_id = int(d.get('document_id') or 0)
    doc = db.get(Document, doc_id)
    if not doc:
        raise ValueError('Attached document not found.')
    sha = compute_doc_sha256(doc)
    return {
        'entity_id': ent_id,
        'target_kind': kind,
        'target_id': target_id,
        'document_id': doc.id,
        'sha256': sha,
        'note': str(d.get('note') or '').strip()[:250],
    }


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = validate(db, typ, d, actor)
    dups = find_duplicates(db, clean['entity_id'], clean['sha256'], clean['target_kind'], clean['target_id'])
    warn = f' (Warning: same file already attached to {len(dups)} other entry)' if dups else ''
    return {
        'summary': f"Attach document #{clean['document_id']} to {clean['target_kind']} #{clean['target_id']}{warn}",
        'lines': [],
        'duplicate_warning': bool(dups),
        'existing_targets': dups,
    }


def apply(db: Session, item, actor) -> dict:
    clean = validate(db, item.item_type, item.after_data, actor)
    row = FinanceAttachment(
        entity_id=clean['entity_id'],
        target_kind=clean['target_kind'],
        target_id=clean['target_id'],
        document_id=clean['document_id'],
        sha256=clean['sha256'],
        note=clean['note'],
        ticket_id=item.ticket_id,
    )
    db.add(row)
    db.flush()
    return {'record_type': 'finance_attachment', 'id': row.id}


def list_attachments(db: Session, target_kind: str, target_id: int) -> list[dict]:
    rows = db.scalars(select(FinanceAttachment).where(
        FinanceAttachment.target_kind == target_kind,
        FinanceAttachment.target_id == target_id,
    ).order_by(FinanceAttachment.id)).all()
    out = []
    for r in rows:
        doc = db.get(Document, r.document_id)
        dups = find_duplicates(db, r.entity_id, r.sha256, r.target_kind, r.target_id)
        out.append({
            'id': r.id,
            'document_id': r.document_id,
            'document_name': doc.name if doc else '',
            'sha256': r.sha256,
            'note': r.note,
            'duplicate_elsewhere': bool(dups),
            'ticket_id': r.ticket_id,
        })
    return out


# Which posted journal belongs to which kind of money entry: what a file can be attached to, and the name people know it by.
ENTRY_EVENTS = {
    'DIRECT_BILL_POSTED': ('direct_bill', 'Bill'),
    'SUPPLIER_BILL_ACCEPTED': ('supplier_bill', 'Supplier bill'),
    'SUPPLIER_INVENTORY_BILL': ('supplier_bill', 'Supplier stock bill'),
    'SUPPLIER_PAYMENT_POSTED': ('payment', 'Supplier payment'),
    'DIRECT_BILL_PAYMENT_POSTED': ('direct_bill_payment', 'Bill payment'),
    'INTERNAL_TRANSFER_POSTED': ('transfer', 'Transfer'),
    'MANUAL_JOURNAL_POSTED': ('manual_journal', 'Manual journal'),
    'DIRECT_EXPENSE_POSTED': ('expense', 'Expense'),
    'STAFF_EXPENSE_CLAIMED': ('expense', 'Staff expense claim'),
}
ENTRIES_LIMIT = 1000
# A receipt sent with the draft is filed under these names (expense_images.BOOKS_ITEM_KINDS).
_RECEIPT_KIND = {'payment': 'supplier_payment', 'receipt': 'sales_receipt'}


def entries(db: Session, entity_id: int, allowed: set[int] | None = None) -> dict:
    """Newest money entries of one company with their date, who they are for, amount and number of files."""
    from .db import FinanceReversal, GLJournal, GLLine, Party, RecordAttachment
    from .expense_list import in_parts, pick
    query = select(GLJournal).where(
        GLJournal.entity_id == entity_id, GLJournal.source_event.in_(ENTRY_EVENTS),
        ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == GLJournal.id).exists())
    if allowed is not None:
        on_project = select(GLLine.id).where(GLLine.journal_id == GLJournal.id)
        query = query.where(on_project.where(GLLine.project_id.in_(allowed)).exists(),
                            ~on_project.where(GLLine.project_id.is_not(None), GLLine.project_id.not_in(allowed)).exists())
    journals = list(db.scalars(query.order_by(func.coalesce(GLJournal.entry_date, func.substr(cast(GLJournal.posted_at, String), 1, 10)).desc(), GLJournal.id.desc()).limit(ENTRIES_LIMIT + 1)))
    more, journals = len(journals) > ENTRIES_LIMIT, journals[:ENTRIES_LIMIT]
    totals, party_of, sources = {}, {}, {}
    for part in in_parts(j.id for j in journals):
        for line in db.scalars(select(GLLine).where(GLLine.journal_id.in_(part))):
            if line.side == 'debit':
                totals[line.journal_id] = totals.get(line.journal_id, 0) + line.amount_paise
            if line.party_id or line.supplier_id:
                party_of[line.journal_id] = line.party_id or line.supplier_id
    for kind in {ENTRY_EVENTS[j.source_event][0] for j in journals}:
        sources[kind] = pick(db, TARGET_MODELS[kind], (j.source_id for j in journals if ENTRY_EVENTS[j.source_event][0] == kind))
    files = {}
    for part in in_parts({j.source_id for j in journals}):
        for kind, ident in db.execute(select(FinanceAttachment.target_kind, FinanceAttachment.target_id).where(FinanceAttachment.target_id.in_(part))):
            files[kind, ident] = files.get((kind, ident), 0) + 1
        for kind, ident in db.execute(select(RecordAttachment.kind, RecordAttachment.record_id).where(RecordAttachment.record_id.in_(part))):
            files['receipt', kind, ident] = files.get(('receipt', kind, ident), 0) + 1
    vendors = {j.id: getattr(sources[ENTRY_EVENTS[j.source_event][0]].get(j.source_id), 'vendor_id', None) for j in journals}
    parties = pick(db, Party, [*party_of.values(), *vendors.values()])
    out = []
    for j in journals:
        kind, label = ENTRY_EVENTS[j.source_event]
        source = sources[kind].get(j.source_id)
        party = parties.get(vendors[j.id] or party_of.get(j.id))
        words = next((str(v) for v in (getattr(source, name, None) for name in
                      ('invoice_number', 'payment_reference', 'reference_number', 'reference', 'note', 'narration')) if v), '')
        count = files.get((kind, j.source_id), 0) + files.get(('receipt', _RECEIPT_KIND.get(kind, kind), j.source_id), 0)
        if not count and (getattr(source, 'attachment_id', None) or getattr(source, 'receipt_id', None)):
            count = 1
        out.append({'kind': kind, 'label': label, 'id': j.source_id, 'journal': j.id,
                    'date': j.entry_date or (j.posted_at.date().isoformat() if j.posted_at else ''),
                    'who': party.name if party else getattr(source, 'no_vendor_name', None) or '',
                    'reference': words[:120], 'amount_paise': totals.get(j.id, 0), 'files': count})
    return {'entries': out, 'truncated': more}
