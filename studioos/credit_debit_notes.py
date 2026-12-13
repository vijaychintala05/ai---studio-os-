"""M3-3: Vendor Credit Notes (purchase returns/adjustments: Dr AP / Cr Expense + Input GST)
and Client Credit Notes (sales returns/adjustments: Dr Revenue + Output GST / Cr AR),
each with append-only reversal and balanced GL posting.
"""
from __future__ import annotations


from sqlalchemy import select
from sqlalchemy.orm import Session

from .number_input import whole_number
from .project_links import project_client, project_for_company
from .db import (AccountingEntity, FinanceDirectBill, FinanceReversal, FinanceVendorCredit, GLAccount,
                 GLJournal, GLLine, Party, SalesCreditNote, SalesInvoice, add_audit)
from .sales_invoices import assert_dated_open

NOTE_TYPES = frozenset({
    'finance_vendor_credit', 'finance_reverse_vendor_credit',
    'sales_credit_note', 'sales_reverse_credit_note',
})
NOTE_FIELDS = {
    'finance_vendor_credit': {'entity_id', 'supplier_id', 'bill_id', 'project_id', 'note_number', 'note_date',
                              'ap_account_id', 'expense_account_id', 'tax_account_id',
                              'taxable_paise', 'tax_paise', 'reason'},
    'finance_reverse_vendor_credit': {'vendor_credit_id', 'reason'},
    'sales_credit_note': {'entity_id', 'client_id', 'invoice_id', 'project_id', 'note_number', 'note_date',
                          'ar_account_id', 'income_account_id', 'tax_account_id',
                          'taxable_paise', 'tax_paise', 'reason'},
    'sales_reverse_credit_note': {'credit_note_id', 'reason'},
}


def _iso(val: str, label: str) -> str:
    from .sales_invoices import iso_day
    return iso_day(val, label)


def _acc(db: Session, ent_id: int, acc_id: int | None, label: str) -> GLAccount:
    a = db.get(GLAccount, int(acc_id or 0))
    if not a or a.entity_id != ent_id or not a.active or not a.posting_allowed:
        raise ValueError(f'Choose an active posting account for {label}.')
    return a


def _tax_left(db: Session, model, link_col, link_id: int, doc_tax: int) -> int:
    """GST on a document not yet taken back by its unreversed credit notes. A credit note against an invoice or
    bill can take back at most this much tax, so GST returns never reduce more tax than the document charged."""
    from sqlalchemy import func
    credited = db.scalar(select(func.coalesce(func.sum(model.tax_paise), 0)).where(
        link_col == link_id, model.journal_id.is_not(None),
        ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == model.journal_id).exists()))
    return max(0, int(doc_tax or 0) - int(credited or 0))


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ == 'finance_vendor_credit':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        sup = db.get(Party, int(d.get('supplier_id') or 0))
        if not sup or sup.deleted_at or sup.kind != 'vendor':
            raise ValueError('Choose an active supplier.')
        proj_id = d.get('project_id')
        project_for_company(db, proj_id, ent_id, actor)
        nno = str(d.get('note_number') or '').strip()
        if not nno or len(nno) > 80:
            raise ValueError('Supplier credit number is required.')
        from .doc_numbers import not_reversed, taken_number
        taken = taken_number(db, FinanceVendorCredit.note_number, nno, FinanceVendorCredit.entity_id == ent_id,
                             FinanceVendorCredit.supplier_id == sup.id, not_reversed(FinanceVendorCredit.journal_id))
        if taken:   # the supplier's own number: free again once the wrong credit has been reversed
            raise ValueError(f'Duplicate vendor credit number {taken} for this vendor.')
        ndate = _iso(d.get('note_date'), 'Note date')
        assert_dated_open(db, ent_id, ndate, 'purchases')
        ap = _acc(db, ent_id, d.get('ap_account_id'), 'Accounts Payable')
        exp = _acc(db, ent_id, d.get('expense_account_id'), 'Expense account')
        taxable = whole_number(d.get('taxable_paise'), 'Taxable amount (paise)')
        tax = whole_number(d.get('tax_paise'), 'Tax (paise)')
        if taxable <= 0 or tax < 0:
            raise ValueError('Taxable amount must be positive and tax cannot be negative.')
        tax_acc_id = _acc(db, ent_id, d.get('tax_account_id'), 'Input GST').id if tax > 0 else None
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 3:
            raise ValueError('Reason is required.')
        bill_id = d.get('bill_id')
        if bill_id is not None:
            from .direct_bills import direct_bill_outstanding
            bill = db.get(FinanceDirectBill, int(bill_id))
            if not bill or bill.entity_id != ent_id or bill.supplier_id != sup.id or not bill.journal_id:
                raise ValueError('Choose a posted direct bill for this company and supplier.')
            if ndate < bill.bill_date:   # as a client credit note can't predate its invoice
                raise ValueError(f"The supplier credit date cannot be earlier than bill {bill.invoice_number}'s date ({bill.bill_date}).")
            owed = direct_bill_outstanding(db, bill.id)
            if taxable + tax > owed:
                raise ValueError(f'This credit is more than is still owed on bill {bill.invoice_number} '
                                 f'(₹{owed / 100:,.2f}). Record it without a bill, or lower the amount.')
            left = _tax_left(db, FinanceVendorCredit, FinanceVendorCredit.bill_id, bill.id,
                             bill.cgst_paise + bill.sgst_paise + bill.igst_paise)
            if tax > left:
                raise ValueError(f'The GST on this credit (₹{tax / 100:,.2f}) is more than the GST left on bill '
                                 f'{bill.invoice_number} (₹{left / 100:,.2f}).')
            bill_id = bill.id
        return {
            'entity_id': ent_id, 'supplier_id': sup.id, 'bill_id': bill_id, 'project_id': proj_id,
            'note_number': nno, 'note_date': ndate,
            'ap_account_id': ap.id, 'expense_account_id': exp.id, 'tax_account_id': tax_acc_id,
            'taxable_paise': taxable, 'tax_paise': tax, 'total_paise': taxable + tax,
            'reason': reason[:300],
        }

    if typ == 'finance_reverse_vendor_credit':
        vc = db.get(FinanceVendorCredit, int(d.get('vendor_credit_id') or 0))
        if not vc or not vc.journal_id:
            raise ValueError('Posted supplier credit not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == vc.journal_id)):
            raise ValueError('This supplier credit has already been reversed.')
        from .db import FinanceDirectBillAllocation
        applied = db.scalars(select(FinanceDirectBill.invoice_number).join(
            FinanceDirectBillAllocation, FinanceDirectBillAllocation.bill_id == FinanceDirectBill.id).where(
            FinanceDirectBillAllocation.source_kind == 'vendor_credit',
            FinanceDirectBillAllocation.source_id == vc.id)).all()
        if applied:
            raise ValueError('This supplier credit is applied to bill ' + ', '.join(sorted(set(applied))) +
                             ', so it cannot be reversed. Record a new supplier bill or payment to correct it instead.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for reversing.')
        assert_dated_open(db, vc.entity_id, vc.note_date, 'purchases')
        return {'vendor_credit_id': vc.id, 'reason': reason[:300]}

    if typ == 'sales_credit_note':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        proj_id = d.get('project_id')
        project = project_for_company(db, proj_id, ent_id, actor)
        cli = project_client(db, project, d.get('client_id'))
        inv_id = d.get('invoice_id')
        if inv_id is not None:
            inv = db.get(SalesInvoice, int(inv_id))
            if not inv or inv.entity_id != ent_id or inv.client_id != cli.id:
                raise ValueError('Linked sales invoice not found for this client.')
            if inv.project_id is not None:
                if proj_id is not None and inv.project_id != proj_id:
                    raise ValueError('Choose the project on the linked invoice.')
                if actor is not None:
                    from .access import require_project_access
                    require_project_access(db, actor, inv.project_id)
                proj_id = inv.project_id
            inv_id = inv.id
        nno = str(d.get('note_number') or '').strip()
        if not nno or len(nno) > 80:
            raise ValueError('Credit note number is required.')
        from .doc_numbers import taken_number
        taken = taken_number(db, SalesCreditNote.note_number, nno, SalesCreditNote.entity_id == ent_id)
        if taken:   # our own numbers are never reused, even after a reversal
            raise ValueError(f'Duplicate credit note number {taken} in this company.')
        ndate = _iso(d.get('note_date'), 'Note date')
        if inv_id is not None and ndate < inv.invoice_date:
            raise ValueError(f"The credit note date cannot be earlier than invoice {inv.invoice_number}'s date ({inv.invoice_date}).")
        assert_dated_open(db, ent_id, ndate, 'sales')
        ar = _acc(db, ent_id, d.get('ar_account_id'), 'Accounts Receivable')
        inc = _acc(db, ent_id, d.get('income_account_id'), 'Income account')
        taxable = whole_number(d.get('taxable_paise'), 'Taxable amount (paise)')
        tax = whole_number(d.get('tax_paise'), 'Tax (paise)')
        if taxable <= 0 or tax < 0:
            raise ValueError('Taxable amount must be positive and tax cannot be negative.')
        tax_acc_id = _acc(db, ent_id, d.get('tax_account_id'), 'Output GST').id if tax > 0 else None
        if inv_id is not None:
            from .sales_receipts import invoice_outstanding
            owed = invoice_outstanding(db, inv_id)
            if taxable + tax > owed:
                raise ValueError(f'This credit note is more than is still owed on invoice {inv.invoice_number} '
                                 f'(₹{owed / 100:,.2f}). Record it without an invoice, or lower the amount.')
            left = _tax_left(db, SalesCreditNote, SalesCreditNote.invoice_id, inv_id,
                             inv.cgst_paise + inv.sgst_paise + inv.igst_paise)
            if tax > left:
                raise ValueError(f'The GST on this credit note (₹{tax / 100:,.2f}) is more than the GST left on invoice '
                                 f'{inv.invoice_number} (₹{left / 100:,.2f}).')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 3:
            raise ValueError('Reason is required.')
        return {
            'entity_id': ent_id, 'client_id': cli.id, 'invoice_id': inv_id, 'project_id': proj_id,
            'note_number': nno, 'note_date': ndate,
            'ar_account_id': ar.id, 'income_account_id': inc.id, 'tax_account_id': tax_acc_id,
            'taxable_paise': taxable, 'tax_paise': tax, 'total_paise': taxable + tax,
            'reason': reason[:300],
        }

    if typ == 'sales_reverse_credit_note':
        cn = db.get(SalesCreditNote, int(d.get('credit_note_id') or 0))
        if not cn or not cn.journal_id:
            raise ValueError('Posted credit note not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == cn.journal_id)):
            raise ValueError('This credit note has already been reversed.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for reversing.')
        assert_dated_open(db, cn.entity_id, cn.note_date, 'sales')
        return {'credit_note_id': cn.id, 'reason': reason[:300]}

    raise ValueError(f'Unknown note item type: {typ}')


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = validate(db, typ, d, actor)
    if typ == 'finance_vendor_credit':
        return {'summary': f"Vendor credit {clean['note_number']} for ₹{clean['total_paise'] / 100:,.2f}", 'lines': []}
    if typ == 'sales_credit_note':
        return {'summary': f"Sales credit note {clean['note_number']} for ₹{clean['total_paise'] / 100:,.2f}", 'lines': []}
    return {'summary': f"Reverse note ({clean['reason']})", 'lines': []}


def _reverse_journal(db: Session, entity_id: int, orig_jid: int, event_type: str, memo: str, reason: str, ticket_id: int) -> int:
    from .accounting_kernel import _reverse_posted
    rj = _reverse_posted(db, orig_jid, reason, ticket_id)
    db.flush()
    return rj.id


def apply(db: Session, item, actor) -> dict:
    typ = item.item_type
    from .finance_helpers import finance_submitter

    clean = validate(db, typ, item.after_data, finance_submitter(db, item))
    if typ == 'finance_vendor_credit':
        vc = FinanceVendorCredit(**clean, ticket_id=item.ticket_id)
        db.add(vc)
        db.flush()
        j = GLJournal(entity_id=clean['entity_id'], source_event='VENDOR_CREDIT_POSTED',
                      event_key=f'vendor_credit:{vc.id}', source_id=vc.id,
                      ticket_id=item.ticket_id, entry_date=clean['note_date'], status='posted')
        db.add(j)
        db.flush()
        lines = [
            GLLine(journal_id=j.id, account_id=clean['ap_account_id'], side='debit',
                   amount_paise=clean['total_paise'], project_id=clean['project_id'], supplier_id=clean['supplier_id'], party_id=clean['supplier_id']),
            GLLine(journal_id=j.id, account_id=clean['expense_account_id'], side='credit',
                   amount_paise=clean['taxable_paise'], project_id=clean['project_id'], supplier_id=clean['supplier_id'], party_id=clean['supplier_id']),
        ]
        if clean['tax_paise'] > 0:
            lines.append(GLLine(journal_id=j.id, account_id=clean['tax_account_id'], side='credit',
                                amount_paise=clean['tax_paise'], project_id=clean['project_id'], supplier_id=clean['supplier_id'], party_id=clean['supplier_id']))
        db.add_all(lines)
        vc.journal_id = j.id
        db.flush()
        actor_name = actor if isinstance(actor, str) else getattr(actor, 'username', 'system')
        add_audit(db, 'finance_vendor_credit', 'vendor_credit', vc.id,
                  f'Posted vendor credit {vc.note_number} (journal #{j.id})', actor=actor_name)
        return {'record_type': 'finance_vendor_credit', 'id': vc.id, 'journal_id': j.id}

    if typ == 'finance_reverse_vendor_credit':
        vc = db.get(FinanceVendorCredit, clean['vendor_credit_id'])
        rjid = _reverse_journal(db, vc.entity_id, vc.journal_id, 'VENDOR_CREDIT_REVERSED',
                                f"Reverse vendor credit {vc.note_number}", clean['reason'], item.ticket_id)
        return {'record_type': 'finance_reverse_vendor_credit', 'id': vc.id, 'journal_id': rjid}

    if typ == 'sales_credit_note':
        from .project_links import adopt_client
        adopt_client(db, clean.get('project_id'), clean.get('client_id'), getattr(actor, 'username', actor))
        cn = SalesCreditNote(**clean, ticket_id=item.ticket_id)
        db.add(cn)
        db.flush()
        j = GLJournal(entity_id=clean['entity_id'], source_event='SALES_CREDIT_NOTE_POSTED',
                      event_key=f'sales_credit_note:{cn.id}', source_id=cn.id,
                      ticket_id=item.ticket_id, entry_date=clean['note_date'], status='posted')
        db.add(j)
        db.flush()
        lines = [
            GLLine(journal_id=j.id, account_id=clean['income_account_id'], side='debit',
                   amount_paise=clean['taxable_paise'], project_id=clean['project_id'], party_id=clean['client_id']),
            GLLine(journal_id=j.id, account_id=clean['ar_account_id'], side='credit',
                   amount_paise=clean['total_paise'], project_id=clean['project_id'], party_id=clean['client_id']),
        ]
        if clean['tax_paise'] > 0:
            lines.append(GLLine(journal_id=j.id, account_id=clean['tax_account_id'], side='debit',
                                amount_paise=clean['tax_paise'], project_id=clean['project_id'], party_id=clean['client_id']))
        db.add_all(lines)
        cn.journal_id = j.id
        db.flush()
        actor_name = actor if isinstance(actor, str) else getattr(actor, 'username', 'system')
        add_audit(db, 'sales_credit_note', 'sales_credit_note', cn.id,
                  f'Posted sales credit note {cn.note_number} (journal #{j.id})', actor=actor_name)
        return {'record_type': 'sales_credit_note', 'id': cn.id, 'journal_id': j.id}

    if typ == 'sales_reverse_credit_note':
        cn = db.get(SalesCreditNote, clean['credit_note_id'])
        rjid = _reverse_journal(db, cn.entity_id, cn.journal_id, 'SALES_CREDIT_NOTE_REVERSED',
                                f"Reverse credit note {cn.note_number}", clean['reason'], item.ticket_id)
        return {'record_type': 'sales_reverse_credit_note', 'id': cn.id, 'journal_id': rjid}

    raise ValueError(f'Unknown note item type: {typ}')
