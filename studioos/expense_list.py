"""The Expenses page: one row per recorded expense, and everything about one expense when it is opened.

Read-only. Who may see which expense is decided by the caller (visible_project_ids). The states a row needs (billed,
paid back, matched to the bank, receipt kept) are read for all rows at once, not one query for each row.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import (AccountingEntity, ApprovalTicket, ApprovalTicketItem, FinanceAttachment, FinanceExpense, FinanceExpenseBilling,
                 FinanceExpenseCategory, FinanceExpenseLine, FinanceReversal, FinanceStaffReimbursement, GLAccount, GLLine,
                 Party, Project, RecordAttachment, SalesInvoice, User)
from .money_format import account_label


def in_parts(values, size=500):
    """Ids in groups, so one IN (...) list never passes a database's limit."""
    values = list(values)
    return (values[i:i + size] for i in range(0, len(values), size))


def pick(db: Session, model, ids) -> dict:
    ids = {i for i in ids if i}
    return {row.id: row for part in in_parts(ids) for row in db.scalars(select(model).where(model.id.in_(part)))}


def _live(journal_id):
    return ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_id).exists()


def _with_proof(db: Session, ids) -> set[int]:
    found = set()
    for part in in_parts(ids):
        found.update(db.scalars(select(RecordAttachment.record_id).where(
            RecordAttachment.kind == 'expense', RecordAttachment.record_id.in_(part))))
        found.update(db.scalars(select(FinanceAttachment.target_id).where(
            FinanceAttachment.target_kind == 'expense', FinanceAttachment.target_id.in_(part))))
    return found


def expense_rows(db: Session, rows: list[FinanceExpense]) -> list[dict]:
    from .bank_matching import matched_journal_ids
    ids = [r.id for r in rows]
    companies = pick(db, AccountingEntity, (r.entity_id for r in rows))
    accounts = pick(db, GLAccount, [i for r in rows for i in (r.paid_through_id, r.expense_account_id)])
    categories = pick(db, FinanceExpenseCategory, (r.category_id for r in rows))
    parties = pick(db, Party, [i for r in rows for i in (r.vendor_id, r.customer_id)])
    projects = pick(db, Project, (r.project_id for r in rows))
    people = pick(db, User, (r.submitted_by_id for r in rows))
    # The GST rate of a one-line expense, so its Change form opens with it (several lines: None, set line by line).
    rates, counts, billed, paid_back, reversed_journals = {}, {}, set(), set(), set()
    for part in in_parts(ids):
        for line in db.scalars(select(FinanceExpenseLine).where(FinanceExpenseLine.expense_id.in_(part))):
            counts[line.expense_id] = counts.get(line.expense_id, 0) + 1
            rates[line.expense_id] = line.tax_bps if counts[line.expense_id] == 1 else None
        billed.update(db.scalars(select(FinanceExpenseBilling.expense_id).join(
            SalesInvoice, SalesInvoice.id == FinanceExpenseBilling.invoice_id).where(
            FinanceExpenseBilling.expense_id.in_(part), _live(SalesInvoice.journal_id))))
        paid_back.update(db.scalars(select(FinanceStaffReimbursement.claim_id).where(
            FinanceStaffReimbursement.claim_id.in_(part), _live(FinanceStaffReimbursement.journal_id))))
    for part in in_parts(r.journal_id for r in rows):
        reversed_journals.update(db.scalars(select(FinanceReversal.original_journal_id).where(
            FinanceReversal.original_journal_id.in_(part))))
    matched = matched_journal_ids(db) if rows else set()
    proof = _with_proof(db, ids)

    def name(found, ident):
        return found[ident].name if ident in found else ''

    out = []
    for r in rows:
        billing = '' if not r.billable else 'invoiced' if r.id in billed else 'unbilled'
        gone = r.journal_id in reversed_journals
        blocked = ''
        if gone:
            blocked = 'Already reversed.'
        elif r.id in paid_back:
            blocked = 'Undo the staff payback first.'
        elif billing == 'invoiced':
            blocked = 'Reverse the client invoice that bills this expense first.'
        elif r.journal_id in matched:
            blocked = 'Matched to the bank statement. Undo the match first.'
        paid = accounts.get(r.paid_through_id)
        spent = accounts.get(r.expense_account_id)
        person = people.get(r.submitted_by_id)
        out.append({
            'id': r.id, 'entity_id': r.entity_id, 'company': name(companies, r.entity_id), 'date': r.date,
            'vendor': name(parties, r.vendor_id) or r.no_vendor_name or '', 'note': r.note,
            'category': name(categories, r.category_id), 'project': name(projects, r.project_id),
            'paid_through': account_label(paid) if paid else '', 'staff_claim': bool(paid and paid.kind in ('payable', 'liability')),
            'amount_paise': r.amount_paise, 'tax_paise': r.tax_paise or 0,
            'reference_number': r.reference_number or '', 'billing': billing,
            'vendor_id': r.vendor_id, 'expense_account_id': r.expense_account_id, 'project_id': r.project_id,
            'expense_account': spent.name if spent else '', 'customer': name(parties, r.customer_id),
            'no_vendor_name': r.no_vendor_name or '', 'paid_through_id': r.paid_through_id,
            'customer_id': r.customer_id, 'billable_flag': bool(r.billable),
            'tax_bps': rates.get(r.id, 0), 'tax_lines': counts.get(r.id, 0),
            'submitted_by_id': r.submitted_by_id, 'submitted_by': (person.display_name or person.username) if person else '',
            'has_receipt': bool(r.id in proof or r.receipt_id), 'reversed': gone, 'matched': r.journal_id in matched,
            'can_reverse': not blocked, 'blocked_reason': blocked})
    return out


def _step(text, person, when, ticket_id):
    return {'text': text, 'by': person, 'at': when.isoformat() if when else None, 'ticket_id': ticket_id}


def _voucher(db: Session, expense: FinanceExpense, row: dict) -> dict:
    """What the printed voucher needs beyond the row: the letterhead used on the PDFs, and the amount in words."""
    from .money_words import rupees_in_words
    from .pdf_branding import load_brand
    from .purchase_pdfs import _company_gstin
    brand = load_brand(db)
    supplier = db.get(Party, expense.vendor_id) if expense.vendor_id else None
    return {'company': brand['display_name'] or row['company'], 'address': brand['address'], 'contact': brand['contact'],
            'logo': brand['logo_png_base64'], 'gstin': _company_gstin(db, expense.entity_id),
            'supplier_gstin': (supplier.gstin or '') if supplier else '', 'amount_words': rupees_in_words(expense.amount_paise)}


def expense_detail(db: Session, expense: FinanceExpense, row: dict) -> dict:
    """The row, plus its lines, its journal entry, its receipts and what has happened to it."""
    from .expense_images import for_record
    from .finance_attachments import list_attachments
    lines = list(db.scalars(select(FinanceExpenseLine).where(FinanceExpenseLine.expense_id == expense.id).order_by(FinanceExpenseLine.id)))
    reversal = db.scalar(select(FinanceReversal).where(FinanceReversal.original_journal_id == expense.journal_id))
    item = db.get(ApprovalTicketItem, expense.id)
    journals = [expense.journal_id] + ([reversal.reversal_journal_id] if reversal else [])
    entries = list(db.scalars(select(GLLine).where(GLLine.journal_id.in_(journals)).order_by(GLLine.journal_id, GLLine.id)))
    accounts = pick(db, GLAccount, [e.account_id for e in entries] + [x.account_id for x in lines])
    tickets = pick(db, ApprovalTicket, [item.ticket_id if item else None, reversal.ticket_id if reversal else None])
    people = pick(db, User, [t.submitter_id for t in tickets.values()] + [item.decided_by if item else None])

    def who(ident):
        return (people[ident].display_name or people[ident].username) if ident in people else ''

    history = []
    if item and item.ticket_id in tickets:
        ticket = tickets[item.ticket_id]
        history.append(_step('Sent for approval', who(ticket.submitter_id), ticket.created_at, ticket.id))
        history.append(_step('Approved and saved', who(item.decided_by), item.decided_at or ticket.committed_at, ticket.id))
    if reversal:
        undo = tickets.get(reversal.ticket_id)
        history.append(_step(f'Reversed: {reversal.reason}', who(undo.submitter_id) if undo else '', reversal.created_at, reversal.ticket_id))
    receipts = for_record(db, 'expense', expense.id)
    documents = list_attachments(db, 'expense', expense.id)
    if expense.receipt_id and expense.receipt_id not in {d['document_id'] for d in documents}:
        from .db import Document
        doc = db.get(Document, expense.receipt_id)
        if doc:
            documents.insert(0, {'document_id': doc.id, 'document_name': doc.name, 'note': ''})
    return {
        'voucher': _voucher(db, expense, row),
        'expense': row,
        'lines': [{'account': accounts[x.account_id].name if x.account_id in accounts else '', 'description': x.description,
                   'net_paise': x.net_paise, 'tax_bps': x.tax_bps, 'tax_paise': x.tax_paise} for x in lines],
        'journal': [{'journal_id': e.journal_id, 'account': accounts[e.account_id].name if e.account_id in accounts else '',
                     'side': e.side, 'amount_paise': e.amount_paise} for e in entries],
        'receipts': receipts, 'documents': documents, 'history': history,
    }
