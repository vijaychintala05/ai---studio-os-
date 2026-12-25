"""M3-3: Vendor Credit Notes (purchase returns/adjustments: Dr AP / Cr Expense + Input GST)
and Client Credit Notes (sales returns/adjustments: Dr Revenue + Output GST / Cr AR),
each with append-only reversal and balanced GL posting.
"""
from __future__ import annotations


from sqlalchemy import select
from sqlalchemy.orm import Session

from .money_format import inr
from .number_input import whole_number
from .project_links import project_client, project_for_company
from .chart_rules import account_is_postable
from .db import (AccountingEntity, FinanceDirectBill, FinanceReversal, FinanceVendorCredit, GLAccount,
                 GLJournal, GLLine, Party, SalesCreditNote, SalesInvoice, add_audit)
from .sales_invoices import assert_dated_open

NOTE_TYPES = frozenset({
    'finance_vendor_credit', 'finance_reverse_vendor_credit',
    'sales_credit_note', 'sales_reverse_credit_note',
})
NOTE_FIELDS = {
    'finance_vendor_credit': {'entity_id', 'supplier_id', 'bill_id', 'project_id', 'note_number', 'note_date',
                              'ap_account_id', 'expense_account_id', 'tax_account_id', 'sgst_account_id',
                              'taxable_paise', 'tax_paise', 'reason'},
    'finance_reverse_vendor_credit': {'vendor_credit_id', 'reason'},
    'sales_credit_note': {'entity_id', 'client_id', 'invoice_id', 'project_id', 'note_number', 'note_date',
                          'ar_account_id', 'income_account_id', 'tax_account_id', 'sgst_account_id',
                          'taxable_paise', 'tax_paise', 'reason'},
    'sales_reverse_credit_note': {'credit_note_id', 'reason'},
}


def _gst_acc(acc, side, label):
    from .tax_engine import check_gst_account
    return check_gst_account(acc, side, label)


def _iso(val: str, label: str) -> str:
    from .sales_invoices import iso_day
    return iso_day(val, label)


def _acc(db: Session, ent_id: int, acc_id: int | None, label: str) -> GLAccount:
    a = db.get(GLAccount, int(acc_id or 0))
    if not a or a.entity_id != ent_id or not account_is_postable(db, a):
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


def invoice_gst_range(db: Session, inv, taxable: int) -> tuple[int, int]:
    """The least and the most GST a credit of this value can carry: the invoice's own rates on the amount."""
    from .db import SalesInvoiceLine
    from .number_input import gst_amounts
    rates = sorted(set(db.scalars(select(SalesInvoiceLine.tax_rate_bps).where(SalesInvoiceLine.invoice_id == inv.id)))) or [0]
    inter = inv.supply_type == 'inter'
    return sum(gst_amounts(taxable, rates[0], inter=inter)), sum(gst_amounts(taxable, rates[-1], inter=inter))


def check_invoice_rate(db: Session, inv, taxable: int, tax: int) -> None:
    """The GST on a credit note is the invoice's rate on the value taken back. A note with no GST at all is allowed (the
    client then keeps the credit they claimed); send_checks asks about it first."""
    low, high = invoice_gst_range(db, inv, taxable)
    if tax and not low - 100 <= tax <= high + 100:       # up to a rupee either way is rounding
        right = inr(high) if low == high else f'between {inr(low)} and {inr(high)}'
        raise ValueError(f'The GST on {inr(taxable)} should be {right}, the rate on invoice {inv.invoice_number}. '
                         f'This credit note has {inr(tax)}.')


def _sgst_acc(db: Session, ent_id: int, d: dict, tax: int, tax_acc_id: int | None, label: str) -> int | None:
    """v88: the account for the SGST half when the note's GST is split into CGST and SGST, or None for one account."""
    if tax <= 0 or d.get('sgst_account_id') in (None, ''):
        return None
    acc = _gst_acc(_acc(db, ent_id, d.get('sgst_account_id'), label), 'input' if label.startswith('Input') else 'output', label)
    if acc.id == tax_acc_id:
        raise ValueError('Choose different accounts for CGST and SGST, or leave the SGST account empty to post the '
                         'GST to one account.')
    return acc.id


def invoice_gst_accounts(db: Session, inv: SalesInvoice) -> tuple[int | None, int | None, int | None]:
    """(CGST, SGST, IGST) accounts an approved invoice charged its GST to, read from its journal. An account that
    can't be told apart is None, and the credit note then asks for the GST account."""
    from .db import SalesInvoiceLine
    from .tax_engine import _gst_bucket, gst_purpose_heads, gst_column
    if not inv.journal_id:
        return None, None, None
    skip = {inv.ar_account_id} | set(db.scalars(
        select(SalesInvoiceLine.income_account_id).where(SalesInvoiceLine.invoice_id == inv.id)).all())
    credited = {}
    for acc_id, amt in db.execute(select(GLLine.account_id, GLLine.amount_paise).where(
            GLLine.journal_id == inv.journal_id, GLLine.side == 'credit')).all():
        if acc_id not in skip:
            credited[acc_id] = credited.get(acc_id, 0) + amt
    if (inv.rounding_paise or 0) > 0:   # a rounding-up line is credited too; set it aside
        extra = [a for a, amt in credited.items() if amt == inv.rounding_paise
                 and amt not in (inv.cgst_paise, inv.sgst_paise, inv.igst_paise)]
        if len(extra) == 1:
            credited.pop(extra[0])
    if inv.igst_paise and not inv.cgst_paise:
        match = [a for a, amt in credited.items() if amt == inv.igst_paise]
        return None, None, (match[0] if len(match) == 1 else None)
    if not (inv.cgst_paise and inv.sgst_paise) or len(credited) != 2:
        return None, None, None
    accounts = {a: db.get(GLAccount, a) for a in credited}
    heads = gst_purpose_heads(db, inv.entity_id)
    named = {gst_column(heads, a, acc.code, acc.name): a for a, acc in accounts.items()
             if a in heads or 'GST' in f'{acc.code} {acc.name}'.upper()}
    if set(named) == {'cgst_paise', 'sgst_paise'}:
        return named['cgst_paise'], named['sgst_paise'], None
    by_amount = {amt: a for a, amt in credited.items()}
    if inv.cgst_paise != inv.sgst_paise and set(by_amount) == {inv.cgst_paise, inv.sgst_paise}:
        return by_amount[inv.cgst_paise], by_amount[inv.sgst_paise], None
    return None, None, None


def check_gst_heads(db: Session, doc: str, cgst: int, sgst: int, igst: int, tax_acc_id: int | None,
                    sgst_acc_id: int | None, known: tuple[int | None, int | None, int | None] = (None, None, None)) -> None:
    """A credit against an invoice or bill takes its GST back off the same kind of GST the document charged: IGST
    for an inter-state one, CGST and SGST for one within the state. Taken off the wrong kind, GSTR-1 and GSTR-3B
    showed the credit lowering CGST on an invoice that only charged IGST (or the other way round)."""
    from .tax_engine import _gst_bucket, _names_gst

    def head(acc_id):
        acc = db.get(GLAccount, acc_id) if acc_id else None
        return (_gst_bucket(acc.code, acc.name) if acc and _names_gst(acc.code, acc.name) else None), acc
    known_cgst, known_sgst, known_igst = known
    if igst and not (cgst or sgst):
        kind, _ = head(tax_acc_id)
        if sgst_acc_id or kind in ('cgst_paise', 'sgst_paise') or (known_igst and tax_acc_id != known_igst):
            used = db.get(GLAccount, known_igst).name if known_igst else 'an IGST account'
            raise ValueError(f'{doc} charged IGST, so this credit takes its GST off {used}, with no SGST split. '
                             + ('Leave the GST accounts empty to use the one it charged.' if known_igst else
                                'Choose an IGST account and leave the SGST account empty.'))
    elif (cgst or sgst) and not igst:
        if known_cgst and known_sgst:
            ok = (tax_acc_id, sgst_acc_id) == (known_cgst, known_sgst)
        else:
            ok = sgst_acc_id is not None and all(
                head(acc_id)[0] in (None, want) for acc_id, want in ((tax_acc_id, 'cgst_paise'), (sgst_acc_id, 'sgst_paise')))
        if not ok:
            used = (f'{db.get(GLAccount, known_cgst).name} and {db.get(GLAccount, known_sgst).name}'
                    if known_cgst and known_sgst else 'a CGST account and an SGST account')
            raise ValueError(f'{doc} charged CGST and SGST, so this credit takes its GST off {used}, split half and half. '
                             + ('Leave the GST accounts empty to use the ones it charged.' if known_cgst and known_sgst else
                                'Choose the CGST account, then the SGST account.'))


def tax_parts(note) -> list[tuple[int, int]]:
    """(account, amount) for each GST line of a credit note or supplier credit: one line, or CGST and SGST halves."""
    tax = int(note['tax_paise'] if isinstance(note, dict) else note.tax_paise)
    tax_acc = note['tax_account_id'] if isinstance(note, dict) else note.tax_account_id
    sgst_acc = note.get('sgst_account_id') if isinstance(note, dict) else note.sgst_account_id
    if tax <= 0 or not tax_acc:
        return []
    if not sgst_acc:
        return [(tax_acc, tax)]
    cgst = tax // 2
    return [(tax_acc, cgst), (sgst_acc, tax - cgst)]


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
        # A supplier's bills and payments all go through the company's Accounts Payable, so its credits must too, or
        # the ledger and "You owe" would disagree by the credit.
        from .accounting_kernel import _policy
        payable = _policy(db, ent_id)[3]
        ap = payable if d.get('ap_account_id') in (None, '') else _acc(db, ent_id, d.get('ap_account_id'), 'Accounts Payable')
        if ap.id != payable.id:
            raise ValueError(f"Supplier credits go to {payable.name}, the account this supplier's bills and payments use.")
        exp = _acc(db, ent_id, d.get('expense_account_id'), 'Expense account')
        if exp.kind not in ('expense', 'asset', 'inventory'):   # the same accounts a bill line can use
            raise ValueError(f'{exp.name} cannot take a supplier credit. Choose the expense or asset account the bill used.')
        taxable = whole_number(d.get('taxable_paise'), 'Taxable amount (paise)')
        tax = whole_number(d.get('tax_paise'), 'Tax (paise)')
        if taxable <= 0 or tax < 0:
            raise ValueError('Taxable amount must be positive and tax cannot be negative.')
        tax_acc_id = _gst_acc(_acc(db, ent_id, d.get('tax_account_id'), 'Input GST'), 'input', 'Input GST').id if tax > 0 else None
        sgst_acc_id = _sgst_acc(db, ent_id, d, tax, tax_acc_id, 'Input SGST')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 3:
            raise ValueError('Reason is required.')
        bill_id = d.get('bill_id')
        if bill_id is not None:
            from .direct_bills import direct_bill_outstanding
            bill = db.get(FinanceDirectBill, int(bill_id))
            if not bill or bill.entity_id != ent_id or bill.supplier_id != sup.id or not bill.journal_id:
                raise ValueError('Choose a posted direct bill for this company and supplier.')
            # A credit lowers the cost of the bill it is tied to, so it lands on that bill's project, as a client
            # credit note follows its invoice's project. Otherwise one project keeps the cost and another gets the credit.
            from .db import FinanceDirectBillLine
            bill_projects = set(db.scalars(select(FinanceDirectBillLine.project_id)
                                           .where(FinanceDirectBillLine.bill_id == bill.id)))
            if proj_id not in bill_projects:
                from .db import Project
                names = sorted(p.name for p in (db.get(Project, i) for i in bill_projects if i is not None) if p)
                where = ', '.join(names) if names else 'no project'
                raise ValueError(f'Bill {bill.invoice_number} was booked to {where}. Choose that project for the credit, '
                                 'so it lowers the cost where the bill put it.')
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
            if tax > 0:
                check_gst_heads(db, f'Bill {bill.invoice_number}', bill.cgst_paise, bill.sgst_paise, bill.igst_paise,
                                tax_acc_id, sgst_acc_id)
            bill_id = bill.id
        return {
            'entity_id': ent_id, 'supplier_id': sup.id, 'bill_id': bill_id, 'project_id': proj_id,
            'note_number': nno, 'note_date': ndate,
            'ap_account_id': ap.id, 'expense_account_id': exp.id, 'tax_account_id': tax_acc_id,
            'sgst_account_id': sgst_acc_id,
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
        from .books_extras import live_direct_bill_allocation, supplier_refunded
        applied = db.scalars(select(FinanceDirectBill.invoice_number).join(
            FinanceDirectBillAllocation, FinanceDirectBillAllocation.bill_id == FinanceDirectBill.id).where(
            FinanceDirectBillAllocation.source_kind == 'vendor_credit',
            FinanceDirectBillAllocation.source_id == vc.id, live_direct_bill_allocation())).all()
        if applied:
            raise ValueError('This supplier credit is applied to bill ' + ', '.join(sorted(set(applied))) +
                             ". Undo that first (Undo in the bill's payment history), then reverse the credit.")
        if supplier_refunded(db, 'vendor_credit', vc.id):
            raise ValueError('The supplier refunded part of this credit. Undo the refund first, then reverse the credit.')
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
        if inv_id is not None and d.get('ar_account_id') in (None, ''):
            d = {**d, 'ar_account_id': inv.ar_account_id}
        ar = _acc(db, ent_id, d.get('ar_account_id'), 'Accounts Receivable')
        if inv_id is not None and ar.id != inv.ar_account_id:
            # The credit lowers what the invoice is owed, so it comes off the receivable account the invoice went to.
            raise ValueError(f'Use {db.get(GLAccount, inv.ar_account_id).name}, the receivable account invoice '
                             f'{inv.invoice_number} went to.')
        if ar.kind not in ('asset', 'debtor'):
            raise ValueError(f'{ar.name} is not a receivable account. Choose the account the client\'s invoices go to.')
        inc = _acc(db, ent_id, d.get('income_account_id'), 'Income account')
        if inc.kind not in ('income', 'revenue'):
            raise ValueError(f'{inc.name} is not an income account. Choose the income account the invoice used.')
        taxable = whole_number(d.get('taxable_paise'), 'Taxable amount (paise)')
        tax = whole_number(d.get('tax_paise'), 'Tax (paise)')
        if taxable <= 0 or tax < 0:
            raise ValueError('Taxable amount must be positive and tax cannot be negative.')
        given_tax_acc = d.get('tax_account_id') not in (None, '')
        if tax > 0 and inv_id is not None and not given_tax_acc and d.get('sgst_account_id') in (None, ''):
            # Against an invoice, the GST comes off the same accounts the invoice charged it to.
            cgst_acc, sgst_acc, igst_acc = invoice_gst_accounts(db, inv)
            if cgst_acc and sgst_acc:
                d = {**d, 'tax_account_id': cgst_acc, 'sgst_account_id': sgst_acc}
            elif igst_acc:
                d = {**d, 'tax_account_id': igst_acc}
        tax_acc_id = _gst_acc(_acc(db, ent_id, d.get('tax_account_id'), 'Output GST'), 'output', 'Output GST').id if tax > 0 else None
        sgst_acc_id = _sgst_acc(db, ent_id, d, tax, tax_acc_id, 'Output SGST')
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
            check_invoice_rate(db, inv, taxable, tax)
            if tax > 0:
                check_gst_heads(db, f'Invoice {inv.invoice_number}', inv.cgst_paise, inv.sgst_paise, inv.igst_paise,
                                tax_acc_id, sgst_acc_id, invoice_gst_accounts(db, inv))
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 3:
            raise ValueError('Reason is required.')
        return {
            'entity_id': ent_id, 'client_id': cli.id, 'invoice_id': inv_id, 'project_id': proj_id,
            'note_number': nno, 'note_date': ndate,
            'ar_account_id': ar.id, 'income_account_id': inc.id, 'tax_account_id': tax_acc_id,
            'sgst_account_id': sgst_acc_id,
            'taxable_paise': taxable, 'tax_paise': tax, 'total_paise': taxable + tax,
            'reason': reason[:300],
        }

    if typ == 'sales_reverse_credit_note':
        cn = db.get(SalesCreditNote, int(d.get('credit_note_id') or 0))
        if not cn or not cn.journal_id:
            raise ValueError('Posted credit note not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == cn.journal_id)):
            raise ValueError('This credit note has already been reversed.')
        from .books_extras import client_refunded, credit_note_applied
        if credit_note_applied(db, cn.id):
            raise ValueError("This credit note is applied to an invoice. Undo that first (Undo in the invoice's "
                             'payment history), then reverse the credit note.')
        if client_refunded(db, 'credit_note', cn.id):
            raise ValueError('Part of this credit note was refunded to the client. Undo the refund first, then reverse the credit note.')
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
        for acc_id, amt in tax_parts(clean):
            lines.append(GLLine(journal_id=j.id, account_id=acc_id, side='credit',
                                amount_paise=amt, project_id=clean['project_id'], supplier_id=clean['supplier_id'], party_id=clean['supplier_id']))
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
        for acc_id, amt in tax_parts(clean):
            lines.append(GLLine(journal_id=j.id, account_id=acc_id, side='debit',
                                amount_paise=amt, project_id=clean['project_id'], party_id=clean['client_id']))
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
