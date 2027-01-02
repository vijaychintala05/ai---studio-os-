"""M3-2: Client receipts (partial/full + optional client TDS deduction), client advances/retainers,
and advance allocations to invoices. Every entry posts a balanced GL journal through an approval ticket.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .money_format import inr
from .number_input import whole_number
from .project_links import project_client, project_for_company
from .chart_rules import account_is_postable
from .db import (AccountingEntity, FinanceReversal, GLAccount, GLJournal, GLLine,
                 Party, SalesAdvance, SalesAdvanceAllocation, SalesCreditNote, SalesInvoice,
                 SalesReceipt, add_audit)
from .sales_invoices import assert_dated_open

SALES_RECEIPT_TYPES = frozenset({'sales_receipt', 'sales_reverse_receipt', 'sales_advance', 'sales_allocate_advance',
                                 'sales_reverse_advance_allocation', 'sales_reverse_advance'})
SALES_RECEIPT_FIELDS = {
    'sales_receipt': {'invoice_id', 'deposit_account_id', 'tds_account_id', 'amount_paise',
                      'tds_paise', 'receipt_date', 'reference', 'idempotency_key', 'note', 'receipt_ids'},
    'sales_reverse_receipt': {'receipt_id', 'reason'},
    'sales_advance': {'entity_id', 'client_id', 'project_id', 'deposit_account_id',
                      'advance_account_id', 'amount_paise', 'receipt_date', 'reference', 'idempotency_key'},
    'sales_allocate_advance': {'advance_id', 'invoice_id', 'amount_paise', 'allocation_date', 'idempotency_key'},
    'sales_reverse_advance_allocation': {'allocation_id', 'reason'},
    'sales_reverse_advance': {'advance_id', 'reason'},
}


def _iso(val: str, label: str) -> str:
    from .sales_invoices import iso_day
    return iso_day(val, label)


def _received_on(val) -> str:
    """The date money came in: a real date, and not in the future (the same rule as supplier payments)."""
    from .chart_of_accounts import local_today
    day = _iso(val, 'Receipt date')
    if day > local_today().isoformat():
        raise ValueError('Receipt date cannot be in the future.')
    return day


def _reversed_subq(journal_col):
    return select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_col).exists()


def _invoice_owed_expr(as_of: str | None = None):
    """What is still owed on a SalesInvoice row: total less unreversed receipts (with client TDS), advances
    applied and linked credit notes; nothing once the invoice itself is reversed. The one formula every
    receivable screen, report and posting check uses. With as_of (YYYY-MM-DD), only receipts, applied
    advances and credit notes dated on or before that day count, so it gives what was owed on that day. A
    reversal carries its original's date, so a reversed item counts as never posted on any day."""
    inv = SalesInvoice
    from .books_extras import live_credit_note_allocation
    from .db import SalesCreditNoteAllocation
    received_q = select(func.coalesce(func.sum(SalesReceipt.amount_paise + SalesReceipt.tds_paise), 0)).where(
        SalesReceipt.invoice_id == inv.id, ~_reversed_subq(SalesReceipt.journal_id))
    applied_q = select(func.coalesce(func.sum(SalesAdvanceAllocation.amount_paise), 0)).where(
        SalesAdvanceAllocation.invoice_id == inv.id, ~_reversed_subq(SalesAdvanceAllocation.journal_id))
    credited_q = select(func.coalesce(func.sum(SalesCreditNote.total_paise), 0)).where(
        SalesCreditNote.invoice_id == inv.id, SalesCreditNote.journal_id.is_not(None),
        ~_reversed_subq(SalesCreditNote.journal_id))
    # v87: a credit note not tied to an invoice can be applied to one later; until undone it pays that invoice.
    cn_applied_q = select(func.coalesce(func.sum(SalesCreditNoteAllocation.amount_paise), 0)).where(
        SalesCreditNoteAllocation.invoice_id == inv.id, live_credit_note_allocation())
    # v88: a bad debt written off lowers what is owed until the write-off is undone.
    from .books_extras import live_write_off
    from .db import SalesInvoiceWriteOff
    written_off_q = select(func.coalesce(func.sum(SalesInvoiceWriteOff.amount_paise), 0)).where(
        SalesInvoiceWriteOff.invoice_id == inv.id, live_write_off())
    if as_of:
        written_off_q = written_off_q.where(SalesInvoiceWriteOff.write_off_date <= as_of)
        received_q = received_q.where(SalesReceipt.receipt_date <= as_of)
        applied_q = applied_q.where(SalesAdvanceAllocation.allocation_date <= as_of)
        credited_q = credited_q.where(SalesCreditNote.note_date <= as_of)
        cn_applied_q = cn_applied_q.where(SalesCreditNoteAllocation.allocation_date <= as_of)
    received, applied, credited, cn_applied, written_off = (
        q.scalar_subquery() for q in (received_q, applied_q, credited_q, cn_applied_q, written_off_q))
    return case((_reversed_subq(inv.journal_id), 0),
                else_=inv.total_paise - received - applied - credited - cn_applied - written_off)


def invoice_outstanding(db: Session, invoice_id: int) -> int:
    owed = db.scalar(select(_invoice_owed_expr()).where(SalesInvoice.id == invoice_id,
                                                        SalesInvoice.journal_id.is_not(None)))
    return max(0, int(owed or 0))


def open_invoice_balances(db: Session, entity_id: int | None = None, *,
                          as_of: str | None = None) -> list[tuple[SalesInvoice, int]]:
    """Every posted invoice that still has money owed on it, with that amount, in one query. With as_of,
    only invoices dated on or before that day, with what was owed on that day."""
    stmt = select(SalesInvoice, _invoice_owed_expr(as_of)).where(SalesInvoice.journal_id.is_not(None)).order_by(SalesInvoice.id)
    if entity_id is not None:
        stmt = stmt.where(SalesInvoice.entity_id == entity_id)
    if as_of:
        stmt = stmt.where(SalesInvoice.invoice_date <= as_of)
    return [(inv, int(owed)) for inv, owed in db.execute(stmt) if int(owed or 0) > 0]


def advance_remaining(db: Session, advance_id: int) -> int:
    adv = db.get(SalesAdvance, advance_id)
    if not adv or not adv.journal_id:
        return 0
    if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == adv.journal_id)):
        return 0
    used = int(db.scalar(select(func.coalesce(func.sum(SalesAdvanceAllocation.amount_paise), 0)).where(
        SalesAdvanceAllocation.advance_id == adv.id, ~_reversed_subq(SalesAdvanceAllocation.journal_id))) or 0)
    from .books_extras import client_refunded
    return max(0, adv.amount_paise - used - client_refunded(db, 'advance', adv.id))


def _bank_area(account) -> tuple[str, ...]:
    """Money into a bank account also falls under the Bank lock, as supplier payments do."""
    return ('bank',) if account is not None and account.kind == 'bank' else ()


def _reference(d: dict, account) -> str:
    """Cash has no UTR or cheque number, so it may be left out and reads 'Cash'. A bank payment must name one."""
    ref = str(d.get('reference') or '').strip()
    if not ref and account.kind == 'cash':
        return 'Cash'
    if not ref:
        raise ValueError('Payment reference is required.')
    return ref


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ == 'sales_receipt':
        inv_id = int(d.get('invoice_id') or 0)
        inv = db.get(SalesInvoice, inv_id)
        if not inv or not inv.journal_id:
            raise ValueError('Posted sales invoice not found.')
        dep = db.get(GLAccount, int(d.get('deposit_account_id') or 0))
        if not dep or dep.entity_id != inv.entity_id or dep.kind not in ('bank', 'cash') or not dep.active:
            raise ValueError('Choose an active bank or cash account in this company.')
        amt = whole_number(d.get('amount_paise'), 'Amount received (paise)')
        tds = whole_number(d.get('tds_paise'), 'TDS (paise)')
        if amt <= 0 or tds < 0:
            raise ValueError('Receipt amount must be positive and TDS cannot be negative.')
        tds_acc_id = None
        if tds > 0:
            tacc = db.get(GLAccount, int(d.get('tds_account_id') or 0))
            if not tacc or tacc.entity_id != inv.entity_id or not account_is_postable(db, tacc):
                raise ValueError('Choose an active TDS Receivable account when TDS is deducted.')
            tds_acc_id = tacc.id
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == inv.journal_id)):
            raise ValueError(f'Invoice {inv.invoice_number} has been reversed, so nothing is owed on it. '
                             'Record money for a new invoice, or as a client retainer.')
        if tds > 0:
            # The client deducts TDS on the invoice value before GST, so all TDS on one invoice stays within it.
            tds_before = db.scalar(select(func.coalesce(func.sum(SalesReceipt.tds_paise), 0)).where(
                SalesReceipt.invoice_id == inv.id, ~_reversed_subq(SalesReceipt.journal_id))) or 0
            if tds_before + tds > inv.subtotal_paise:
                raise ValueError(f'TDS of ₹{(tds_before + tds) / 100:,.2f} on invoice {inv.invoice_number} would be more than its '
                                 f'₹{inv.subtotal_paise / 100:,.2f} value before GST. Clients deduct TDS on the value before GST; '
                                 'check the TDS amount.')
        if tds > amt:
            raise ValueError(f'TDS of {inr(tds)} is more than the {inr(amt)} received. TDS is a small part the client keeps '
                             'back, so check the two amounts.')
        owed = invoice_outstanding(db, inv.id)
        if amt + tds > owed:
            if owed == 0:
                raise ValueError(f'Invoice {inv.invoice_number} is already fully paid. Record this money with + Record client '
                                 "retainer; the retainer can then go on the client's next invoice.")
            raise ValueError(f'Receipt plus TDS is ₹{(amt + tds - owed) / 100:,.2f} more than the ₹{owed / 100:,.2f} still owed on '
                             f'invoice {inv.invoice_number}. Record ₹{owed / 100:,.2f} here and the rest with + Record client '
                             "retainer; the retainer can then go on the client's next invoice.")
        rdate = _received_on(d.get('receipt_date'))
        if rdate < inv.invoice_date:
            raise ValueError(f"The receipt date cannot be earlier than invoice {inv.invoice_number}'s date ({inv.invoice_date}). "
                             'If the client paid before the invoice, record it as a client advance and apply it to the invoice.')
        assert_dated_open(db, inv.entity_id, rdate, 'sales', *_bank_area(dep))
        ref = _reference(d, dep)
        idem = str(d.get('idempotency_key') or '').strip()
        if not idem:
            raise ValueError('Idempotency key is required.')
        extra = {}
        note = str(d.get('note') or '').strip()
        if note:
            extra['note'] = note[:500]
        if d.get('receipt_ids'):
            from .expense_images import validate_receipts
            validate_receipts(db, d['receipt_ids'], actor)
            extra['receipt_ids'] = d['receipt_ids']
        if db.scalar(select(SalesReceipt.id).where(SalesReceipt.idempotency_key == idem)):
            raise ValueError('This receipt has already been posted.')
        return {
            'invoice_id': inv.id, 'deposit_account_id': dep.id, 'tds_account_id': tds_acc_id,
            'amount_paise': amt, 'tds_paise': tds, 'receipt_date': rdate,
            'reference': ref[:120], 'idempotency_key': idem[:120], **extra,
        }

    if typ == 'sales_reverse_receipt':
        rid = int(d.get('receipt_id') or 0)
        rec = db.get(SalesReceipt, rid)
        if not rec or not rec.journal_id:
            raise ValueError('Posted receipt not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == rec.journal_id)):
            raise ValueError('This receipt has already been reversed.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for reversing the receipt.')
        inv = db.get(SalesInvoice, rec.invoice_id)
        assert_dated_open(db, inv.entity_id, rec.receipt_date, 'sales', *_bank_area(db.get(GLAccount, rec.deposit_account_id)))
        return {'receipt_id': rec.id, 'reason': reason[:300]}

    if typ == 'sales_advance':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        proj_id = d.get('project_id')
        project = project_for_company(db, proj_id, ent_id, actor)
        client = project_client(db, project, d.get('client_id'))
        dep = db.get(GLAccount, int(d.get('deposit_account_id') or 0))
        if not dep or dep.entity_id != ent_id or dep.kind not in ('bank', 'cash') or not dep.active:
            raise ValueError('Choose an active bank or cash account.')
        adv_acc = db.get(GLAccount, int(d.get('advance_account_id') or 0))
        if not adv_acc or adv_acc.entity_id != ent_id or not account_is_postable(db, adv_acc):
            raise ValueError('Choose an active Client Advances liability account.')
        if adv_acc.kind != 'liability':
            # Money held for a client is owed back until it pays an invoice; an income or bank account would
            # count it as earned (or as cash twice) before any work was invoiced.
            raise ValueError(f'{adv_acc.name} is not a liability account. Choose a Client Advances liability account '
                             'for the retainer.')
        amt = whole_number(d.get('amount_paise'), 'Advance amount (paise)')
        if amt <= 0:
            raise ValueError('Advance amount must be positive.')
        rdate = _received_on(d.get('receipt_date'))
        assert_dated_open(db, ent_id, rdate, 'sales', *_bank_area(dep))
        ref = _reference(d, dep)
        idem = str(d.get('idempotency_key') or '').strip()
        if not idem:
            raise ValueError('Idempotency key is required.')
        if db.scalar(select(SalesAdvance.id).where(SalesAdvance.idempotency_key == idem)):
            raise ValueError('This client advance has already been posted.')
        return {
            'entity_id': ent_id, 'client_id': client.id, 'project_id': proj_id,
            'deposit_account_id': dep.id, 'advance_account_id': adv_acc.id,
            'amount_paise': amt, 'receipt_date': rdate, 'reference': ref[:120],
            'idempotency_key': idem[:120],
        }

    if typ == 'sales_reverse_advance_allocation':
        alloc = db.get(SalesAdvanceAllocation, int(d.get('allocation_id') or 0))
        if not alloc or not alloc.journal_id:
            raise ValueError('Applied advance not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == alloc.journal_id)):
            raise ValueError('This applied advance has already been undone.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for undoing the applied advance.')
        inv = db.get(SalesInvoice, alloc.invoice_id)
        assert_dated_open(db, inv.entity_id, alloc.allocation_date, 'sales')
        return {'allocation_id': alloc.id, 'invoice_id': inv.id, 'reason': reason[:300]}

    if typ == 'sales_reverse_advance':
        adv_id = d.get('advance_id')
        adv = db.get(SalesAdvance, adv_id) if type(adv_id) is int else None
        if not adv or not adv.journal_id:
            raise ValueError('Client retainer not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == adv.journal_id)):
            raise ValueError('This retainer has already been undone.')
        applied = db.scalar(select(SalesInvoice.invoice_number).join(
            SalesAdvanceAllocation, SalesAdvanceAllocation.invoice_id == SalesInvoice.id).where(
            SalesAdvanceAllocation.advance_id == adv.id, SalesAdvanceAllocation.journal_id.is_not(None),
            ~_reversed_subq(SalesAdvanceAllocation.journal_id)).order_by(SalesAdvanceAllocation.id).limit(1))
        if applied:
            raise ValueError(f'This retainer has been applied to invoice {applied}. Undo that first '
                             "(Reverse button in the invoice's payment history), then undo the retainer.")
        from .books_extras import client_refunded
        if client_refunded(db, 'advance', adv.id):
            raise ValueError('Part of this retainer was refunded to the client. Undo the refund first, then undo the retainer.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for undoing the retainer.')
        assert_dated_open(db, adv.entity_id, adv.receipt_date, 'sales', *_bank_area(db.get(GLAccount, adv.deposit_account_id)))
        return {'advance_id': adv.id, 'entity_id': adv.entity_id, 'reason': reason[:300]}

    if typ == 'sales_allocate_advance':
        adv = db.get(SalesAdvance, int(d.get('advance_id') or 0))
        inv = db.get(SalesInvoice, int(d.get('invoice_id') or 0))
        if not adv or not adv.journal_id or not inv or not inv.journal_id:
            raise ValueError('Choose a posted client advance and posted sales invoice.')
        if adv.entity_id != inv.entity_id or adv.client_id != inv.client_id:
            raise ValueError('Advance and invoice must belong to the same company and client.')
        amt = whole_number(d.get('amount_paise'), 'Amount to apply (paise)')
        if amt <= 0:
            raise ValueError('Allocation amount must be positive.')
        rem = advance_remaining(db, adv.id)
        if amt > rem:
            raise ValueError(f'Allocation exceeds remaining client advance (₹{rem / 100:,.2f}).')
        owed = invoice_outstanding(db, inv.id)
        if amt > owed:
            raise ValueError(f'Allocation exceeds remaining invoice balance (₹{owed / 100:,.2f}).')
        adate = _iso(d.get('allocation_date'), 'Allocation date')
        if adate < inv.invoice_date:
            raise ValueError(f"The date applied cannot be earlier than invoice {inv.invoice_number}'s date ({inv.invoice_date}).")
        if adate < adv.receipt_date:
            raise ValueError(f'The date applied cannot be earlier than the date the advance was received ({adv.receipt_date}).')
        from .chart_of_accounts import local_today
        if adate > local_today().isoformat():
            raise ValueError('The date applied cannot be in the future.')
        assert_dated_open(db, inv.entity_id, adate, 'sales')
        idem = str(d.get('idempotency_key') or '').strip()
        if not idem or db.scalar(select(SalesAdvanceAllocation.id).where(SalesAdvanceAllocation.idempotency_key == idem)):
            raise ValueError('Unique idempotency key is required.')
        return {'advance_id': adv.id, 'invoice_id': inv.id, 'amount_paise': amt,
                'allocation_date': adate, 'idempotency_key': idem[:120]}

    raise ValueError(f'Unknown sales receipt item type: {typ}')


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    """The line the approver reads. It names invoices and retainers by their own numbers and references, as the
    person entering them does; before round 12 it said 'invoice #12' and 'advance #3', which are database ids."""
    clean = validate(db, typ, d, actor)

    def inv_no(invoice_id):
        inv = db.get(SalesInvoice, invoice_id)
        return inv.invoice_number if inv else f'#{invoice_id}'

    if typ == 'sales_receipt':
        tds = f" plus TDS ₹{clean['tds_paise'] / 100:,.2f}" if clean['tds_paise'] else ''
        return {'summary': f"Client receipt ₹{clean['amount_paise'] / 100:,.2f}{tds} against invoice {inv_no(clean['invoice_id'])}", 'lines': []}
    if typ == 'sales_reverse_receipt':
        rec = db.get(SalesReceipt, clean['receipt_id'])
        what = f"{rec.reference} of ₹{(rec.amount_paise + rec.tds_paise) / 100:,.2f} on invoice {inv_no(rec.invoice_id)}" if rec else f"#{clean['receipt_id']}"
        return {'summary': f"Reverse receipt {what} ({clean['reason']})", 'lines': []}
    if typ == 'sales_reverse_advance_allocation':
        alloc = db.get(SalesAdvanceAllocation, clean['allocation_id'])
        adv = db.get(SalesAdvance, alloc.advance_id) if alloc else None
        what = (f"retainer {adv.reference} applied to invoice {inv_no(alloc.invoice_id)} (₹{alloc.amount_paise / 100:,.2f})"
                if alloc and adv else f"allocation #{clean['allocation_id']}")
        return {'summary': f"Undo {what} ({clean['reason']})", 'lines': []}
    if typ == 'sales_reverse_advance':
        adv = db.get(SalesAdvance, clean['advance_id'])
        return {'summary': f"Undo client retainer {adv.reference} of ₹{adv.amount_paise / 100:,.2f} ({clean['reason']})", 'lines': []}
    if typ == 'sales_advance':
        return {'summary': f"Client advance / retainer ₹{clean['amount_paise'] / 100:,.2f} (ref {clean['reference']})", 'lines': []}
    adv = db.get(SalesAdvance, clean['advance_id'])
    return {'summary': f"Apply ₹{clean['amount_paise'] / 100:,.2f} from retainer {adv.reference if adv else '#' + str(clean['advance_id'])} "
                       f"to invoice {inv_no(clean['invoice_id'])}", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    typ = item.item_type
    from .finance_helpers import finance_submitter

    sub = finance_submitter(db, item)
    clean = validate(db, typ, item.after_data, sub)
    ent_id = clean.get('entity_id')
    if ent_id is None and clean.get('invoice_id'):
        inv_ref = db.get(SalesInvoice, clean['invoice_id'])
        ent_id = inv_ref.entity_id if inv_ref else None
    if ent_id is not None:
        db.scalar(select(AccountingEntity.id).where(AccountingEntity.id == ent_id).with_for_update())
        db.info.pop('_period_locks', None)
        clean = validate(db, typ, item.after_data, sub)
    if typ == 'sales_receipt':
        inv = db.get(SalesInvoice, clean['invoice_id'])
        files = clean.pop('receipt_ids', None)
        rec = SalesReceipt(**clean, ticket_id=item.ticket_id)
        db.add(rec)
        db.flush()
        if files:
            from .expense_images import link_receipts, validate_receipts
            link_receipts(db, item, rec.id, validate_receipts(db, files, sub))
        j = GLJournal(entity_id=inv.entity_id, source_event='SALES_RECEIPT_POSTED',
                      event_key=f'sales_receipt:{rec.id}', source_id=rec.id,
                      ticket_id=item.ticket_id, entry_date=clean['receipt_date'], status='posted')
        db.add(j)
        db.flush()
        lines = [
            GLLine(journal_id=j.id, account_id=clean['deposit_account_id'], side='debit',
                   amount_paise=clean['amount_paise'], project_id=inv.project_id, party_id=inv.client_id),
            GLLine(journal_id=j.id, account_id=inv.ar_account_id, side='credit',
                   amount_paise=clean['amount_paise'] + clean['tds_paise'], project_id=inv.project_id, party_id=inv.client_id),
        ]
        if clean['tds_paise'] > 0:
            lines.append(GLLine(journal_id=j.id, account_id=clean['tds_account_id'], side='debit',
                                amount_paise=clean['tds_paise'], project_id=inv.project_id, party_id=inv.client_id))
        db.add_all(lines)
        rec.journal_id = j.id
        db.flush()
        actor_name = actor if isinstance(actor, str) else getattr(actor, 'username', 'system')
        add_audit(db, 'sales_receipt', 'sales_receipt', rec.id,
                  f'Posted client receipt {rec.reference} (journal #{j.id})', actor=actor_name)
        return {'record_type': 'sales_receipt', 'id': rec.id, 'journal_id': j.id}

    if typ == 'sales_reverse_receipt':
        from .accounting_kernel import _reverse_posted
        rec = db.get(SalesReceipt, clean['receipt_id'])
        rj = _reverse_posted(db, rec.journal_id, clean['reason'], item.ticket_id)
        db.flush()
        return {'record_type': 'sales_reverse_receipt', 'id': rec.id, 'journal_id': rj.id}

    if typ == 'sales_reverse_advance_allocation':
        from .accounting_kernel import _reverse_posted
        alloc = db.get(SalesAdvanceAllocation, clean['allocation_id'])
        rj = _reverse_posted(db, alloc.journal_id, clean['reason'], item.ticket_id)
        db.flush()
        return {'record_type': 'sales_reverse_advance_allocation', 'id': alloc.id, 'journal_id': rj.id}

    if typ == 'sales_reverse_advance':
        from .accounting_kernel import _reverse_posted
        adv = db.get(SalesAdvance, clean['advance_id'])
        rj = _reverse_posted(db, adv.journal_id, clean['reason'], item.ticket_id)
        db.flush()
        return {'record_type': 'sales_reverse_advance', 'id': adv.id, 'journal_id': rj.id}

    if typ == 'sales_advance':
        from .project_links import adopt_client
        adopt_client(db, clean.get('project_id'), clean.get('client_id'), getattr(actor, 'username', actor))
        adv = SalesAdvance(**clean, ticket_id=item.ticket_id)
        db.add(adv)
        db.flush()
        j = GLJournal(entity_id=clean['entity_id'], source_event='SALES_ADVANCE_POSTED',
                      event_key=f'sales_advance:{adv.id}', source_id=adv.id, ticket_id=item.ticket_id,
                      entry_date=clean['receipt_date'], status='posted')
        db.add(j)
        db.flush()
        db.add_all([
            GLLine(journal_id=j.id, account_id=clean['deposit_account_id'], side='debit',
                   amount_paise=clean['amount_paise'], project_id=clean['project_id'], party_id=clean['client_id']),
            GLLine(journal_id=j.id, account_id=clean['advance_account_id'], side='credit',
                   amount_paise=clean['amount_paise'], project_id=clean['project_id'], party_id=clean['client_id']),
        ])
        adv.journal_id = j.id
        db.flush()
        return {'record_type': 'sales_advance', 'id': adv.id, 'journal_id': j.id}

    if typ == 'sales_allocate_advance':
        adv = db.get(SalesAdvance, clean['advance_id'])
        inv = db.get(SalesInvoice, clean['invoice_id'])
        alloc = SalesAdvanceAllocation(**clean, ticket_id=item.ticket_id)
        db.add(alloc)
        db.flush()
        j = GLJournal(entity_id=inv.entity_id, source_event='SALES_ADVANCE_ALLOCATED',
                      event_key=f'sales_advance_alloc:{alloc.id}', source_id=alloc.id,
                      ticket_id=item.ticket_id, entry_date=clean['allocation_date'], status='posted')
        db.add(j)
        db.flush()
        db.add_all([
            GLLine(journal_id=j.id, account_id=adv.advance_account_id, side='debit',
                   amount_paise=clean['amount_paise'], project_id=inv.project_id, party_id=inv.client_id),
            GLLine(journal_id=j.id, account_id=inv.ar_account_id, side='credit',
                   amount_paise=clean['amount_paise'], project_id=inv.project_id, party_id=inv.client_id),
        ])
        alloc.journal_id = j.id
        db.flush()
        return {'record_type': 'sales_allocate_advance', 'id': alloc.id, 'journal_id': j.id}

    raise ValueError(f'Unknown sales receipt item type: {typ}')


def client_account_activity(db: Session, client_id: int, entity_id: int | None = None, *,
                            date_from: str | None = None, date_to: str | None = None) -> dict:
    """Zoho's statement of account for one client: what the client owed at the start of the period, every invoice,
    payment, retainer applied and credit note in the period by its own date with the balance after each, and what
    the client owed at the end. A reversed item never reached the client's account, so it is left out, and so is
    everything tied to a reversed invoice, the same way the owed figures count them. With no dates the closing
    balance equals the statement's balance after credit notes."""
    if date_from and date_to and date_from > date_to:
        raise ValueError('The From date must be on or before the To date.')
    live_inv = [SalesInvoice.client_id == client_id, SalesInvoice.journal_id.is_not(None),
                ~_reversed_subq(SalesInvoice.journal_id)]
    if entity_id is not None:
        live_inv.append(SalesInvoice.entity_id == entity_id)
    invoices = {inv.id: inv for inv in db.scalars(select(SalesInvoice).where(*live_inv))}
    ids = list(invoices) or [-1]
    events: list[tuple[str, int, int, dict]] = []      # (date, order within a day, id, row)
    for inv in invoices.values():
        events.append((inv.invoice_date, 0, inv.id, {'kind': 'invoice', 'date': inv.invoice_date,
                       'reference': inv.invoice_number, 'detail': f'Due {inv.due_date}' if inv.due_date else '',
                       'charge_paise': inv.total_paise, 'credit_paise': 0}))
    for r in db.scalars(select(SalesReceipt).where(SalesReceipt.invoice_id.in_(ids), SalesReceipt.journal_id.is_not(None),
                                                   ~_reversed_subq(SalesReceipt.journal_id))):
        tds = int(r.tds_paise or 0)
        detail = f'For invoice {invoices[r.invoice_id].invoice_number}' + (f', including TDS {inr(tds, always_decimals=True)}' if tds else '')
        events.append((r.receipt_date, 1, r.id, {'kind': 'payment', 'date': r.receipt_date, 'reference': r.reference,
                       'detail': detail, 'charge_paise': 0, 'credit_paise': int(r.amount_paise) + tds, 'tds_paise': tds}))
    for a in db.scalars(select(SalesAdvanceAllocation).where(
            SalesAdvanceAllocation.invoice_id.in_(ids), SalesAdvanceAllocation.journal_id.is_not(None),
            ~_reversed_subq(SalesAdvanceAllocation.journal_id))):
        adv = db.get(SalesAdvance, a.advance_id)
        events.append((a.allocation_date, 2, a.id, {'kind': 'retainer_applied', 'date': a.allocation_date,
                       'reference': adv.reference if adv else '', 'detail': f'Retainer applied to invoice {invoices[a.invoice_id].invoice_number}',
                       'charge_paise': 0, 'credit_paise': int(a.amount_paise)}))
    cn_where = [SalesCreditNote.client_id == client_id, SalesCreditNote.journal_id.is_not(None),
                ~_reversed_subq(SalesCreditNote.journal_id)]
    if entity_id is not None:
        cn_where.append(SalesCreditNote.entity_id == entity_id)
    for cn in db.scalars(select(SalesCreditNote).where(*cn_where)):
        if cn.invoice_id is not None and cn.invoice_id not in invoices:
            continue                                   # tied to a reversed invoice, which owes nothing either way
        detail = f'Against invoice {invoices[cn.invoice_id].invoice_number}' if cn.invoice_id else (cn.reason or 'Not tied to an invoice')
        events.append((cn.note_date, 3, cn.id, {'kind': 'credit_note', 'date': cn.note_date, 'reference': cn.note_number,
                       'detail': detail, 'charge_paise': 0, 'credit_paise': int(cn.total_paise)}))
    # v87: money paid back out of a credit note puts that amount back on the client's account.
    from .db import SalesClientRefund
    rf_where = [SalesClientRefund.client_id == client_id, SalesClientRefund.source_kind == 'credit_note',
                SalesClientRefund.journal_id.is_not(None), ~_reversed_subq(SalesClientRefund.journal_id)]
    if entity_id is not None:
        rf_where.append(SalesClientRefund.entity_id == entity_id)
    for rf in db.scalars(select(SalesClientRefund).where(*rf_where)):
        cn = db.get(SalesCreditNote, rf.source_id)
        events.append((rf.refund_date, 4, rf.id, {'kind': 'refund', 'date': rf.refund_date, 'reference': rf.reference,
                       'detail': f'Refund of credit note {cn.note_number}' if cn else 'Refund',
                       'charge_paise': int(rf.amount_paise), 'credit_paise': 0}))
    # v88: a bad debt written off on one of these invoices.
    from .books_extras import live_write_off
    from .db import SalesInvoiceWriteOff
    for wo in db.scalars(select(SalesInvoiceWriteOff).where(SalesInvoiceWriteOff.invoice_id.in_(ids), live_write_off())):
        events.append((wo.write_off_date, 5, wo.id, {'kind': 'write_off', 'date': wo.write_off_date,
                       'reference': invoices[wo.invoice_id].invoice_number, 'detail': wo.reason,
                       'charge_paise': 0, 'credit_paise': int(wo.amount_paise)}))
    events.sort(key=lambda e: (str(e[0] or ''), e[1], e[2]))
    opening = 0
    rows = []
    balance = 0
    for day, _, _, row in events:
        day = str(day or '')
        if date_to and day > date_to:
            continue
        change = row['charge_paise'] - row['credit_paise']
        if date_from and day < date_from:
            opening += change
            continue
        if not rows:
            balance = opening
        balance += change
        rows.append({**row, 'balance_paise': balance})
    closing = rows[-1]['balance_paise'] if rows else opening
    return {'date_from': date_from or None, 'date_to': date_to or None, 'opening_balance_paise': opening,
            'activity': rows, 'invoiced_paise': sum(r['charge_paise'] for r in rows),
            'credited_paise': sum(r['credit_paise'] for r in rows), 'closing_balance_paise': closing}


def customer_statement(db: Session, client_id: int, entity_id: int | None = None, *,
                       date_from: str | None = None, date_to: str | None = None) -> dict:
    client = db.get(Party, client_id)
    if not client or client.deleted_at:
        raise ValueError('Client not found.')
    inv_stmt = select(SalesInvoice).where(SalesInvoice.client_id == client_id).order_by(SalesInvoice.id)
    adv_stmt = (select(SalesAdvance).where(SalesAdvance.client_id == client_id, ~_reversed_subq(SalesAdvance.journal_id))
                .order_by(SalesAdvance.id))                       # an undone retainer never reached the client's account
    if entity_id is not None:
        inv_stmt = inv_stmt.where(SalesInvoice.entity_id == entity_id)
        adv_stmt = adv_stmt.where(SalesAdvance.entity_id == entity_id)
    invoices = []
    total_receivable = 0
    # Only posted invoices are on the client's account. A reversed one is kept, marked, so it does not read as paid.
    inv_stmt = inv_stmt.where(SalesInvoice.journal_id.is_not(None))
    reversed_ids = set(db.scalars(select(SalesInvoice.id).where(
        SalesInvoice.client_id == client_id, _reversed_subq(SalesInvoice.journal_id))))
    from .chart_of_accounts import local_today
    from .retention import position, terms
    found, today = db.scalars(inv_stmt).all(), local_today().isoformat()
    kept = terms(db, 'sales_invoice', found)
    for inv in found:
        owed = invoice_outstanding(db, inv.id)
        now = position(owed, kept.get(inv.id), inv.due_date, today)      # retention is owed, and not due before its own day
        total_receivable += owed
        invoices.append({
            'id': inv.id, 'invoice_number': inv.invoice_number, 'invoice_date': inv.invoice_date,
            'due_date': inv.due_date, 'total_paise': inv.total_paise, 'owed_paise': owed,
            'reversed': inv.id in reversed_ids, 'ar_account_id': inv.ar_account_id,
            'due_now_paise': now['due_paise'], 'held_paise': now['held_paise'], 'held_until': now['held_until'], 'pay_by': now['due_date'],
        })
    # Payments received against these invoices, like Zoho's Payments Received for one customer. A reversed payment
    # never reached the client's account, so it is left out.
    numbers = {i['id']: i['invoice_number'] for i in invoices}
    payments = [{'id': r.id, 'invoice_id': r.invoice_id, 'invoice_number': numbers.get(r.invoice_id, ''),
                 'receipt_date': r.receipt_date, 'reference': r.reference, 'amount_paise': r.amount_paise,
                 'tds_paise': r.tds_paise or 0}
                for r in db.scalars(select(SalesReceipt).where(
                    SalesReceipt.invoice_id.in_(list(numbers) or [-1]), SalesReceipt.journal_id.is_not(None),
                    ~_reversed_subq(SalesReceipt.journal_id)).order_by(SalesReceipt.receipt_date, SalesReceipt.id))]
    from .expense_images import for_records
    notes = {r.id: r.note for r in db.scalars(select(SalesReceipt).where(SalesReceipt.id.in_([p['id'] for p in payments] or [-1])))}
    files = for_records(db, [('sales_receipt', p['id']) for p in payments])
    for p in payments:
        p['note'] = notes.get(p['id']) or ''
        p['attachments'] = files.get(('sales_receipt', p['id']), [])
    advances = []
    unallocated_total = 0
    for adv in db.scalars(adv_stmt).all():
        rem = advance_remaining(db, adv.id)
        unallocated_total += rem
        advances.append({
            'id': adv.id, 'reference': adv.reference, 'receipt_date': adv.receipt_date,
            'amount_paise': adv.amount_paise, 'remaining_paise': rem,
        })
    # A posted credit note not tied to an invoice credits the client's receivable straight away, so it lowers what
    # the client owes even though no single invoice shows it.
    cn_stmt = (select(SalesCreditNote).where(SalesCreditNote.client_id == client_id, SalesCreditNote.invoice_id.is_(None),
                                             SalesCreditNote.journal_id.is_not(None), ~_reversed_subq(SalesCreditNote.journal_id))
               .order_by(SalesCreditNote.id))
    if entity_id is not None:
        cn_stmt = cn_stmt.where(SalesCreditNote.entity_id == entity_id)
    # v87: part of such a note can be applied to an invoice or refunded; only what is left is unapplied credit.
    from .books_extras import credit_note_remaining
    from .db import SalesClientRefund
    credit_notes = [{'id': cn.id, 'note_number': cn.note_number, 'note_date': cn.note_date,
                     'total_paise': cn.total_paise, 'reason': cn.reason, 'ar_account_id': cn.ar_account_id,
                     'remaining_paise': credit_note_remaining(db, cn.id)} for cn in db.scalars(cn_stmt)]
    unapplied_credit = sum(cn['remaining_paise'] for cn in credit_notes)
    rf_stmt = (select(SalesClientRefund).where(SalesClientRefund.client_id == client_id,
                                               SalesClientRefund.journal_id.is_not(None),
                                               ~_reversed_subq(SalesClientRefund.journal_id))
               .order_by(SalesClientRefund.refund_date, SalesClientRefund.id))
    if entity_id is not None:
        rf_stmt = rf_stmt.where(SalesClientRefund.entity_id == entity_id)
    refunds = [{'id': r.id, 'source_kind': r.source_kind, 'source_id': r.source_id, 'refund_date': r.refund_date,
                'reference': r.reference, 'amount_paise': r.amount_paise} for r in db.scalars(rf_stmt)]
    return {
        'client': {'id': client.id, 'name': client.name, 'gstin': client.gstin},
        'invoices': invoices,
        'advances': advances,
        'credit_notes': credit_notes,
        'refunds': refunds,
        'payments': payments,
        'received_paise': sum(p['amount_paise'] + p['tds_paise'] for p in payments),
        'receivable_paise': total_receivable,
        'unallocated_advance_paise': unallocated_total,
        'unapplied_credit_paise': unapplied_credit,
        'balance_due_paise': total_receivable - unapplied_credit,
        'account': client_account_activity(db, client_id, entity_id, date_from=date_from, date_to=date_to),
    }


def ar_ageing(db: Session, entity_id: int, *, as_of: str | None = None) -> dict:
    """Accounts Receivable ageing across open client invoices: not due yet, then 0-30, 31-60, 61-90 and 90+
    days past the due date."""
    from .ageing import due_day, empty_ageing
    from .chart_of_accounts import local_today
    from .retention import ageing_parts, terms
    from .typed_entries import add_typed_owed
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    if as_of:
        try:
            as_of = _iso(as_of, 'As-of date')
        except ValueError:
            raise ValueError('As-of date must be YYYY-MM-DD.') from None
    ref_day = date.fromisoformat(as_of) if as_of else local_today()
    parties = {p.id: p for p in db.scalars(select(Party)).all()}
    by_client: dict[int, dict] = {}

    def new_record(client_id):
        cl = parties.get(client_id)
        return {'client_id': client_id, 'client_name': cl.name if cl else f'Client #{client_id}',
                **empty_ageing(), 'total_paise': 0}

    open_rows = open_invoice_balances(db, entity_id, as_of=as_of)
    retention = terms(db, 'sales_invoice', [inv for inv, _ in open_rows])
    for inv, owed in open_rows:
        rec = by_client.setdefault(inv.client_id, new_record(inv.client_id))
        for key, amount in ageing_parts(owed, retention.get(inv.id), ref_day, due_day(inv.due_date, inv.invoice_date)).items():
            rec[key] += amount
        rec['total_paise'] += owed
    ahead = add_typed_owed(db, entity_id, 'client', by_client, ref_day, new_record, as_of=as_of)
    buckets = {key: sum(rec[key] for rec in by_client.values()) for key in empty_ageing()}
    return {
        'entity_id': entity_id, 'as_of': ref_day.isoformat(),
        'ageing': buckets,
        'total_receivable_paise': sum(buckets.values()), 'paid_ahead_paise': ahead,
        'by_client': sorted(by_client.values(), key=lambda x: -x['total_paise']),
    }
