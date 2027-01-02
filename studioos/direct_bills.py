"""M2-1: Approved multi-line supplier bills entered directly without a purchase order.
Every bill carries a vendor, invoice number, bill date, due date, payment terms, and one or more
expense lines whose amounts sum to the bill total. Nothing posts until approved on a ticket.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .access import can_access_project
from .chart_rules import account_is_postable, postable_clause
from .db import (
    AccountingEntity, ApprovalTicket, Document, FinanceDirectBill, FinanceDirectBillAllocation,
    FinanceDirectBillLine, FinanceDirectBillPayment, FinancePurchaseOrder, FinanceReversal,
    FinanceSupplierAdvance, FinanceSupplierBill, FinanceSupplierCashAdvance, FinanceVendorCredit,
    GLAccount, Party, Project, User, add_audit,
)
from .security import FINANCE_WRITE

DIRECT_BILL_TYPES = {
    'finance_direct_bill', 'finance_reverse_direct_bill',
    'finance_direct_bill_payment', 'finance_reverse_direct_bill_payment',
    'finance_allocate_direct_bill', 'finance_reverse_direct_bill_allocation',
}
DIRECT_BILL_FIELDS = {
    'finance_direct_bill': {
        'entity_id', 'supplier_id', 'invoice_number', 'bill_date', 'due_date',
        'payment_terms_days', 'amount_paise', 'lines', 'note', 'attachment_id', 'receipt_ids', 'request_key',
        'supply_type', 'tds_section', 'tds_paise', 'tds_account_id', 'rcm_kind',
        'cgst_account_id', 'sgst_account_id', 'igst_account_id', 'po_id', 'retention_paise', 'retention_due_date',
    },
    'finance_reverse_direct_bill': {'bill_id', 'reason'},
    'finance_direct_bill_payment': {
        'bill_id', 'paid_through_id', 'amount_paise', 'payment_reference', 'payment_date', 'idempotency_key', 'receipt_ids',
    },
    'finance_reverse_direct_bill_payment': {'payment_id', 'reason'},
    'finance_allocate_direct_bill': {
        'bill_id', 'source_kind', 'source_id', 'amount_paise', 'allocation_date', 'idempotency_key',
    },
    'finance_reverse_direct_bill_allocation': {'allocation_id', 'reason'},
}
DIRECT_BILL_EVENT = 'DIRECT_BILL_POSTED'
DIRECT_BILL_PAYMENT_EVENT = 'DIRECT_BILL_PAYMENT_POSTED'
DIRECT_BILL_ALLOCATION_EVENT = 'DIRECT_BILL_ADVANCE_ALLOCATED'
MAX_BILL_LINES = 50
ALLOWED_BILL_LINE_KINDS = frozenset({'expense', 'asset', 'inventory'})

from .books_extras import live_direct_bill_allocation, supplier_refunded


def _unreversed(journal_col):
    return ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_col).exists()


def direct_bills_outstanding(db: Session, bill_ids) -> dict[int, int]:
    """{bill: unpaid paise} for direct supplier bills (0 if reversed or not posted): the bill less its payments, the
    supplier credits made against it, and the advances and credits applied to it."""
    out, ids = {}, sorted(set(bill_ids))
    for start in range(0, len(ids), 900):
        part = ids[start:start + 900]
        out.update({bill: int(paise) for bill, paise in db.execute(
            select(FinanceDirectBill.id, FinanceDirectBill.amount_paise).where(
                FinanceDirectBill.id.in_(part), FinanceDirectBill.journal_id.is_not(None),
                _unreversed(FinanceDirectBill.journal_id)))})
        for model, amount, live in (
                (FinanceDirectBillPayment, FinanceDirectBillPayment.amount_paise, _unreversed(FinanceDirectBillPayment.journal_id)),
                (FinanceVendorCredit, FinanceVendorCredit.total_paise,
                 FinanceVendorCredit.journal_id.is_not(None) & _unreversed(FinanceVendorCredit.journal_id)),
                (FinanceDirectBillAllocation, FinanceDirectBillAllocation.amount_paise, live_direct_bill_allocation())):
            for bill, settled in db.execute(select(model.bill_id, func.sum(amount)).where(model.bill_id.in_(part), live)
                                            .group_by(model.bill_id)):
                if bill in out:
                    out[bill] -= int(settled)
    return {bill: max(0, out.get(bill, 0)) for bill in ids}


def direct_bill_outstanding(db: Session, bill_id: int) -> int:
    """Remaining unpaid balance in paise for a direct supplier bill (0 if reversed)."""
    return direct_bills_outstanding(db, [bill_id])[bill_id] if bill_id is not None else 0


def vendor_credit_remaining(db: Session, vc_id: int, *, as_of: str | None = None) -> int:
    """Unallocated remaining amount on a posted vendor credit."""
    vc = db.get(FinanceVendorCredit, vc_id)
    if vc is None or not vc.journal_id or (as_of and vc.note_date > as_of):
        return 0
    if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == vc.journal_id)):
        return 0
    if vc.bill_id is not None:
        return 0  # Already directly linked to a bill
    used = db.scalar(
        select(func.coalesce(func.sum(FinanceDirectBillAllocation.amount_paise), 0)).where(
            FinanceDirectBillAllocation.source_kind == 'vendor_credit',
            FinanceDirectBillAllocation.source_id == vc.id, live_direct_bill_allocation(),
            *([FinanceDirectBillAllocation.allocation_date <= as_of] if as_of else []),
        )
    ) or 0
    return max(0, vc.total_paise - int(used) - supplier_refunded(db, 'vendor_credit', vc.id, as_of=as_of))


def po_billed_paise(db: Session, po_id: int) -> int:
    """Total taxable value already billed against a PO (across PO bills and partial direct bills)."""
    po_bills = db.scalar(
        select(func.coalesce(func.sum(FinanceSupplierBill.amount_paise), 0)).where(
            FinanceSupplierBill.po_id == po_id,
            FinanceSupplierBill.journal_id.is_not(None),
            _unreversed(FinanceSupplierBill.journal_id),
        )
    ) or 0
    partial_bills = db.scalar(
        select(func.coalesce(func.sum(func.coalesce(FinanceDirectBill.taxable_paise, FinanceDirectBill.amount_paise)), 0)).where(
            FinanceDirectBill.po_id == po_id,
            FinanceDirectBill.journal_id.is_not(None),
            _unreversed(FinanceDirectBill.journal_id),
        )
    ) or 0
    return int(po_bills) + int(partial_bills)


def submitter(db: Session, item):
    ticket = db.get(ApprovalTicket, item.ticket_id)
    actor = db.get(User, ticket.submitter_id) if ticket and ticket.submitter_id else None
    if actor is None or not actor.active or actor.role not in FINANCE_WRITE:
        raise ValueError('An active member of the money team must submit this bill.')
    return actor


def display_values(db: Session, data: dict) -> dict:
    out = {}
    for field, model in (('entity_id', AccountingEntity), ('supplier_id', Party), ('attachment_id', Document)):
        ident = data.get(field)
        row = db.get(model, ident) if type(ident) is int else None
        if row is not None:
            out[field] = row.name
    return out


def _clean_lines(db: Session, entity_id: int, lines, actor):
    from .accounting_kernel import positive_minor
    if not isinstance(lines, list) or not (1 <= len(lines) <= MAX_BILL_LINES):
        raise ValueError(f'Add between 1 and {MAX_BILL_LINES} bill lines.')
    cleaned = []
    for idx, raw in enumerate(lines, 1):
        if not isinstance(raw, dict):
            raise ValueError(f'Bill line {idx} is not valid.')
        unknown = set(raw) - {'account_id', 'project_id', 'description', 'amount_paise', 'tax_rate_bps', 'quantity', 'unit_rate_paise', 'item_id'}
        if unknown:
            raise ValueError(f'Bill line {idx} has unexpected fields.')
        acc_id = raw.get('account_id')
        acc = db.get(GLAccount, acc_id) if type(acc_id) is int else None
        if acc is None or acc.entity_id != entity_id or acc.kind not in ALLOWED_BILL_LINE_KINDS | {'grni'} or not account_is_postable(db, acc):
            raise ValueError(f'Bill line {idx}: choose an active expense, COGS, asset, or inventory account for this company.')
        qty = raw.get('quantity')
        unit_rate = raw.get('unit_rate_paise')
        if (qty is None) != (unit_rate is None):
            raise ValueError(f'Bill line {idx}: provide both quantity and unit rate, or neither.')
        milli = None
        if qty is not None:
            # v101: up to three decimals (2.5 sqft), kept in thousandths like quotes and invoices; the rate is whole paise.
            from .quantity import line_amount, parse_quantity, whole_part
            if type(unit_rate) is not int or unit_rate <= 0:
                raise ValueError(f'Bill line {idx}: the unit rate must be more than zero.')
            milli = parse_quantity(qty, f'Bill line {idx} quantity')
            qty = whole_part(milli)
        amount = raw.get('amount_paise')
        positive_minor(amount)
        if milli is not None and line_amount(milli, unit_rate) != amount:
            raise ValueError(f'Bill line {idx}: amount must equal quantity times unit rate.')
        item = None
        if raw.get('item_id') is not None:
            from .item_list import resolve as resolve_item
            try:
                item = resolve_item(db, raw['item_id'])
            except ValueError as e:
                raise ValueError(f'Bill line {idx}: {e}') from None
            if milli is None:
                raise ValueError(f'Bill line {idx}: give the quantity and rate for {item.name}, so its cost can be '
                                 'compared across projects.')
        bps = raw.get('tax_rate_bps', 0)
        from .tax_engine import check_gst_rate
        check_gst_rate(bps, f'Bill line {idx}: GST rate')
        tax_paise = bill_line_tax(amount, bps)
        pid = raw.get('project_id')
        if pid is not None:
            proj = db.get(Project, pid) if type(pid) is int else None
            if proj is None or proj.deleted_at:
                raise ValueError(f'Bill line {idx}: project not found.')
            if actor is not None and not can_access_project(db, actor, proj.id):
                raise ValueError(f'Bill line {idx}: you do not have access to that project.')
            from .project_links import require_project_company
            require_project_company(db, proj, entity_id)
        desc = raw.get('description') or ''
        if not isinstance(desc, str) or len(desc.strip()) > 250:
            raise ValueError(f'Bill line {idx}: description must be 250 characters or fewer.')
        if item is not None and not desc.strip():
            desc = item.name                      # the item's own name, so the line reads the same on every bill
        cleaned.append({'account': acc, 'account_id': acc.id, 'project_id': pid,
                        'description': desc.strip(), 'amount_paise': amount,
                        'tax_rate_bps': bps, 'tax_paise': tax_paise,
                        'quantity': qty, 'unit_rate_paise': unit_rate, 'quantity_milli': milli,
                        'item_id': item.id if item is not None else None})
    return cleaned


def _resolve_bill_account(db: Session, entity_id: int, explicit_id, *, code: str, kind: str, label: str) -> GLAccount:
    if explicit_id is not None:
        acc = db.get(GLAccount, explicit_id) if type(explicit_id) is int else None
    else:
        acc = db.scalar(select(GLAccount).where(
            GLAccount.entity_id == entity_id, GLAccount.code == code,
            postable_clause(),
        ))
    if acc is None or acc.entity_id != entity_id or not account_is_postable(db, acc):
        raise ValueError(f'Choose or install an active {label} account ({code}) for this company.')
    return acc


def validate(db: Session, kind: str, data: dict, actor=None):
    from .accounting_kernel import (
        _calendar_date, _check_bill_dates, _check_dated_posting, _is_reversed, _policy, payment_not_before_bill,
        _supplier_payment_source, positive_minor, require_three_links, required_text,
    )
    if not isinstance(data, dict) or set(data) - DIRECT_BILL_FIELDS[kind]:
        raise ValueError('Unrecognized bill details.')
    if kind == 'finance_reverse_direct_bill':
        from .bill_payment_drafts import check_bill_reversal

        if set(data) != {'bill_id', 'reason'}:
            raise ValueError('Choose a posted bill and give a reason to reverse it.')
        bill_id = data.get('bill_id')
        bill = db.get(FinanceDirectBill, bill_id) if type(bill_id) is int else None
        if bill is None or not bill.journal_id or _is_reversed(db, bill.journal_id):
            raise ValueError('Posted supplier bill required.')
        check_bill_reversal(db, 'finance_direct_bill_payment', bill.id)
        if direct_bill_outstanding(db, bill.id) < bill.amount_paise:
            raise ValueError('Reverse every payment, applied advance and supplier credit on this bill first (Reverse buttons in its details), then reverse the bill.')
        required_text(data.get('reason'), 'Reversal reason', 400)
        return bill
    if kind == 'finance_reverse_direct_bill_payment':
        from .accounting_kernel import _reconciled
        if set(data) != {'payment_id', 'reason'}:
            raise ValueError('Choose a posted payment and give a reason to reverse it.')
        pid = data.get('payment_id')
        pay = db.get(FinanceDirectBillPayment, pid) if type(pid) is int else None
        if pay is None or not pay.journal_id or _is_reversed(db, pay.journal_id):
            raise ValueError('Posted bill payment required.')
        if _reconciled(db, pay.journal_id):
            raise ValueError('Un-match this payment in Bank feed before reversing it.')
        required_text(data.get('reason'), 'Reversal reason', 400)
        return pay
    if kind == 'finance_reverse_direct_bill_allocation':
        if set(data) != {'allocation_id', 'reason'}:
            raise ValueError('Choose an applied advance and give a reason to undo it.')
        aid = data.get('allocation_id')
        alloc = db.get(FinanceDirectBillAllocation, aid) if type(aid) is int else None
        if alloc is None:
            raise ValueError('Applied advance not found.')
        if alloc.journal_id is None:   # v87: a supplier credit applied to a bill posts no journal; undo is a new row
            from .db import FinanceAllocationUndo
            if db.scalar(select(FinanceAllocationUndo.id).where(FinanceAllocationUndo.allocation_kind == 'direct_bill',
                                                                FinanceAllocationUndo.allocation_id == alloc.id)):
                raise ValueError('This applied supplier credit has already been undone.')
        elif _is_reversed(db, alloc.journal_id):
            raise ValueError('This applied advance has already been undone.')
        reason = required_text(data.get('reason'), 'Reason', 400)
        if len(reason) < 5:
            raise ValueError('Give a reason of at least 5 characters.')
        _check_dated_posting(db, alloc.entity_id, 'purchases', _calendar_date(alloc.allocation_date, 'Allocation date'),
                             'Allocation date')
        return alloc
    if kind == 'finance_direct_bill_payment':
        required = {'bill_id', 'paid_through_id', 'amount_paise', 'payment_reference', 'payment_date', 'idempotency_key'}
        if not required <= set(data):
            raise ValueError('Choose a bill, paying account, amount, payment date and reference.')
        bill_id = data.get('bill_id')
        bill = db.get(FinanceDirectBill, bill_id) if type(bill_id) is int else None
        if bill is None or not bill.journal_id or _is_reversed(db, bill.journal_id):
            raise ValueError('Posted supplier bill required.')
        owed = direct_bill_outstanding(db, bill.id)
        amount = data.get('amount_paise')
        positive_minor(amount)
        if amount > owed:
            raise ValueError(f'This is more than what is still owed (₹{owed / 100:,.2f}).')
        pdate = _calendar_date(data.get('payment_date'), 'Payment date')
        source, bank = _supplier_payment_source(db, bill.entity_id, {'paid_through_id': data.get('paid_through_id')}, actor)
        _check_dated_posting(db, bill.entity_id, 'bank' if bank else 'purchases', pdate, 'Payment date')
        payment_not_before_bill(pdate, bill)
        ref = required_text(data.get('payment_reference'), 'Payment reference', 120)
        ikey = required_text(data.get('idempotency_key'), 'Idempotency key', 120)
        if db.scalar(select(FinanceDirectBillPayment.id).where(FinanceDirectBillPayment.idempotency_key == ikey)):
            raise ValueError('This payment was already posted.')
        _, policy, _, payable = _policy(db, bill.entity_id)
        supplier = db.get(Party, bill.supplier_id)
        require_three_links('finance_direct_bill_payment', entity_id=bill.entity_id, party=supplier,
                            source=source, account=payable)
        return bill, policy, payable, supplier, source, bank, pdate, ref, ikey

    if kind == 'finance_allocate_direct_bill':
        from .accounting_kernel import _advance_policy, advance_remaining
        required = {'bill_id', 'source_kind', 'source_id', 'amount_paise', 'allocation_date', 'idempotency_key'}
        if not required <= set(data):
            raise ValueError('Choose a bill, advance or supplier credit, amount, date and reference.')
        bill = db.get(FinanceDirectBill, data.get('bill_id')) if type(data.get('bill_id')) is int else None
        if bill is None or not bill.journal_id or _is_reversed(db, bill.journal_id):
            raise ValueError('Posted supplier bill required.')
        skind = str(data.get('source_kind') or '').strip().lower()
        if skind not in ('advance', 'cash_advance', 'vendor_credit'):
            raise ValueError('Source must be advance, cash_advance, or vendor_credit.')
        sid = data.get('source_id')
        if type(sid) is not int:
            raise ValueError('Choose a valid advance or supplier credit.')
        amount = data.get('amount_paise')
        positive_minor(amount)
        owed = direct_bill_outstanding(db, bill.id)
        if amount > owed:
            raise ValueError(f'Allocation exceeds bill balance owed (₹{owed / 100:,.2f}).')
        adate = _calendar_date(data.get('allocation_date'), 'Allocation date')
        if adate.isoformat() < bill.bill_date:
            raise ValueError(f"The date applied cannot be earlier than bill {bill.invoice_number}'s date ({bill.bill_date}).")
        _check_dated_posting(db, bill.entity_id, 'purchases', adate, 'Allocation date')
        ikey = required_text(data.get('idempotency_key'), 'Idempotency key', 120)
        if db.scalar(select(FinanceDirectBillAllocation.id).where(FinanceDirectBillAllocation.idempotency_key == ikey)):
            raise ValueError('This allocation was already posted.')
        _, policy, _, payable = _policy(db, bill.entity_id)
        adv_acc = None
        if skind == 'vendor_credit':
            vc = db.get(FinanceVendorCredit, sid)
            if vc is None or not vc.journal_id or vc.entity_id != bill.entity_id or vc.supplier_id != bill.supplier_id:
                raise ValueError('Choose a posted supplier credit for the same company and supplier.')
            if adate.isoformat() < vc.note_date:
                raise ValueError(f'The date applied cannot be earlier than the supplier credit date ({vc.note_date}).')
            rem = vendor_credit_remaining(db, vc.id)
            if amount > rem:
                raise ValueError(f'Allocation exceeds remaining vendor credit (₹{rem / 100:,.2f}).')
        else:
            is_cash = skind == 'cash_advance'
            model = FinanceSupplierCashAdvance if is_cash else FinanceSupplierAdvance
            adv = db.get(model, sid)
            if adv is None or not adv.journal_id or adv.entity_id != bill.entity_id or adv.supplier_id != bill.supplier_id:
                raise ValueError('Choose a posted supplier advance for the same company and supplier.')
            if adv.payment_date and adate.isoformat() < adv.payment_date:
                raise ValueError(f'The date applied cannot be earlier than the date the advance was paid ({adv.payment_date}).')
            rem = advance_remaining(db, adv.id, cash=is_cash)
            if rem is None or amount > rem:
                raise ValueError(f'Allocation exceeds remaining supplier advance (₹{(rem or 0) / 100:,.2f}).')
            _, adv_acc = _advance_policy(db, bill.entity_id)
        return bill, policy, payable, adv_acc, skind, sid, adate.isoformat(), ikey

    required = {'entity_id', 'supplier_id', 'invoice_number', 'bill_date', 'due_date', 'payment_terms_days', 'amount_paise', 'lines'}
    if not required <= set(data):
        raise ValueError('Bill requires company, supplier, invoice number, bill date, due date, payment terms, total and lines.')
    ent_id = data.get('entity_id')
    ent = db.get(AccountingEntity, ent_id) if type(ent_id) is int else None
    if ent is None:
        raise ValueError('Choose an existing company.')
    _, policy, _, payable = _policy(db, ent.id)

    sup_id = data.get('supplier_id')
    supplier = db.get(Party, sup_id) if type(sup_id) is int else None
    if supplier is None or supplier.kind != 'vendor' or supplier.deleted_at:
        raise ValueError('Choose an active supplier for this bill.')

    inv = required_text(data.get('invoice_number'), 'Supplier invoice number', 120)
    _check_bill_dates(db, ent.id, data)
    positive_minor(data.get('amount_paise'))
    from .retention import check as check_retention
    check_retention(data, data['amount_paise'], str(data.get('due_date') or ''))

    # Enforce duplicate invoice number per vendor across BOTH PO bills and direct bills.
    # Case and surrounding spaces are ignored; a reversed bill's number is free for the corrected bill.
    from .doc_numbers import duplicate_bill_message
    clash = duplicate_bill_message(db, ent.id, supplier.id, inv)
    if clash:
        raise ValueError(clash)

    lines = _clean_lines(db, ent.id, data.get('lines'), actor)
    taxable_total = sum(ln['amount_paise'] for ln in lines)
    tax_total = sum(ln['tax_paise'] for ln in lines)
    supply_type = str(data.get('supply_type') or 'intra').strip().lower()
    if supply_type not in ('intra', 'inter'):
        raise ValueError('Supply type must be intra or inter.')
    sup_state = (supplier.gstin or '').strip()[:2]
    if tax_total > 0 and sup_state.isdigit():
        # The supplier's GSTIN says which state it bills from: the same state as the company charges CGST and SGST,
        # another state charges IGST. The wrong split puts the credit under the wrong tax in GSTR-3B (Zoho sets it the
        # same way, from the supplier's state).
        from .expense_lines import company_state
        from .gst_states import place_label
        home = company_state(db, ent.id)
        if not home:
            from .expense_lines import STATE_NOT_SET
            raise ValueError(STATE_NOT_SET)
        if (sup_state == home) != (supply_type == 'intra'):
            raise ValueError(f"{supplier.name}'s GSTIN is from {place_label(sup_state)}, "
                             + ("the company's own state, so the bill carries CGST and SGST (supply type intra)."
                                if sup_state == home else
                                "another state, so the bill carries IGST (supply type inter)."))
    if supply_type == 'intra':
        cgst_paise = tax_total // 2
        sgst_paise = tax_total - cgst_paise
        igst_paise = 0
    else:
        cgst_paise = sgst_paise = 0
        igst_paise = tax_total
    if tax_total > 0 and not (supplier.gstin or '').strip() and not data.get('rcm_kind'):
        # Only a GST-registered supplier can charge GST, and its GSTIN is what GSTR-2B matches the credit to (Zoho turns
        # the tax off for an unregistered supplier). Without it the GST would sit in GSTR-3B as credit you cannot claim.
        raise ValueError(f'{supplier.name} has no GSTIN, so this bill cannot claim GST. Add their GSTIN on the supplier, '
                         'or enter the bill at 0% GST if they are not registered.')
    from .gst_treatment import RCM_KINDS, supplier_treatment
    treat = supplier_treatment(db, supplier.id, data.get('bill_date'))
    if tax_total > 0 and treat['registration'] == 'composition':
        raise ValueError(f"{supplier.name} is a composition supplier and cannot charge GST. Enter the bill without GST: no credit can be claimed.")
    rcm_kind = str(data.get('rcm_kind') or '').strip().lower()
    rcm = {'cgst': 0, 'sgst': 0, 'igst': 0}
    if rcm_kind:
        if rcm_kind not in RCM_KINDS:
            raise ValueError('Choose a reverse charge kind from the list.')
        if tax_total > 0:
            raise ValueError('Under reverse charge the supplier charges no GST. Set the line GST to 0%; the app works out the tax you pay and claim back.')
        from .tax_engine import compute_rcm
        calc = compute_rcm(rcm_kind, taxable_total, supply_type)
        rcm = {'cgst': calc['cgst_paise'], 'sgst': calc['sgst_paise'], 'igst': calc['igst_paise']}
    tds_paise = data.get('tds_paise') or 0
    if type(tds_paise) is not int or tds_paise < 0 or tds_paise >= taxable_total + tax_total:
        raise ValueError('TDS amount must be a non-negative integer less than the gross bill total.')
    if tds_paise > taxable_total:
        # TDS is worked out on the bill value before GST, so it can never be more than that value.
        raise ValueError(f'TDS of ₹{tds_paise / 100:,.2f} is more than the ₹{taxable_total / 100:,.2f} bill value before GST. '
                         'TDS is deducted on the value before GST; check the TDS amount.')
    from .tax_engine import TDS_SECTION_CODES
    tds_section = str(data.get('tds_section') or '').strip().upper()[:16]
    if tds_paise > 0 and not tds_section:
        tds_section = '194C'
    if tds_section and tds_section not in TDS_SECTION_CODES:
        # The TDS register and the books read this code, so it must be one the app can work out.
        raise ValueError(f'Choose a TDS section the app knows: {", ".join(TDS_SECTION_CODES)}.')
    expected_payable = taxable_total + tax_total - tds_paise
    if expected_payable != data['amount_paise']:
        raise ValueError('Bill lines (plus GST minus TDS) must add up to the total bill amount.')

    tax_accs = {}
    if cgst_paise > 0:
        tax_accs['cgst'] = _resolve_bill_account(db, ent.id, data.get('cgst_account_id'), code='INPUT_CGST', kind='input_tax', label='Input CGST')
    if sgst_paise > 0:
        tax_accs['sgst'] = _resolve_bill_account(db, ent.id, data.get('sgst_account_id'), code='INPUT_SGST', kind='input_tax', label='Input SGST')
    if igst_paise > 0:
        tax_accs['igst'] = _resolve_bill_account(db, ent.id, data.get('igst_account_id'), code='INPUT_IGST', kind='input_tax', label='Input IGST')
    for head, amt in rcm.items():
        if amt > 0:
            tax_accs[f'rcm_in_{head}'] = _resolve_bill_account(db, ent.id, None, code=f'INPUT_{head.upper()}', kind='input_tax', label=f'Input {head.upper()}')
            tax_accs[f'rcm_out_{head}'] = _resolve_bill_account(db, ent.id, None, code=f'OUTPUT_{head.upper()}', kind='output_tax', label=f'Output {head.upper()}')
    if tds_paise > 0:
        tax_accs['tds'] = _resolve_bill_account(db, ent.id, data.get('tds_account_id'), code='TDS_PAYABLE', kind='liability', label='TDS Payable')

    po_id = data.get('po_id')
    if po_id is not None:
        po = db.get(FinancePurchaseOrder, po_id) if type(po_id) is int else None
        # A closed order takes no more goods, but the bill for what came before it was closed still has to go in.
        late = po is not None and po.status == 'closed' and all(ln['account'].kind == 'grni' for ln in lines)
        if po is None or not (po.status == 'approved' or late) or po.entity_id != ent.id or po.supplier_id != supplier.id:
            raise ValueError('Choose an approved purchase order for this company and supplier.')
        already = po_billed_paise(db, po.id)
        if already + taxable_total > po.amount_paise:
            rem = max(0, po.amount_paise - already)
            raise ValueError(f'Bill exceeds remaining unbilled PO value (₹{rem / 100:,.2f}).')
    from .stock_orders import check_bill
    check_bill(db, po if po_id is not None else None, lines)

    note = data.get('note') or ''
    if not isinstance(note, str) or len(note) > 500:
        raise ValueError('Note must be 500 characters or fewer.')

    att_id = data.get('attachment_id')
    if att_id is not None:
        doc = db.get(Document, att_id) if type(att_id) is int else None
        if doc is None:
            raise ValueError('Attached file was not found.')
    if data.get('receipt_ids') is not None:
        from .expense_images import validate_receipts

        validate_receipts(db, data['receipt_ids'], actor)

    require_three_links('finance_direct_bill', entity_id=ent.id, party=supplier,
                        source=payable, account=lines[0]['account'])
    tax_meta = {
        'taxable_paise': taxable_total, 'cgst_paise': cgst_paise, 'sgst_paise': sgst_paise,
        'igst_paise': igst_paise, 'tds_section': tds_section, 'tds_paise': tds_paise,
        'supply_type': supply_type, 'tax_accs': tax_accs, 'po_id': po_id, 'rcm_kind': rcm_kind, 'rcm': rcm,
    }
    return ent, policy, payable, supplier, inv, lines, note.strip(), att_id, tax_meta


def preview(db: Session, kind: str, data: dict, actor=None) -> dict:
    if kind == 'finance_reverse_direct_bill':
        bill = validate(db, kind, data, actor)
        return {'type': kind, 'bill_id': bill.id, 'invoice_number': bill.invoice_number,
                'amount_paise': bill.amount_paise, 'reason': data['reason']}
    if kind == 'finance_reverse_direct_bill_payment':
        pay = validate(db, kind, data, actor)
        return {'type': kind, 'payment_id': pay.id, 'amount_paise': pay.amount_paise, 'reason': data['reason']}
    if kind == 'finance_reverse_direct_bill_allocation':
        alloc = validate(db, kind, data, actor)
        bill = db.get(FinanceDirectBill, alloc.bill_id)
        what = 'supplier credit' if alloc.source_kind == 'vendor_credit' else 'supplier advance'
        return {'type': kind, 'allocation_id': alloc.id, 'bill_id': alloc.bill_id,
                'invoice_number': bill.invoice_number if bill else None, 'amount_paise': alloc.amount_paise,
                'summary': f'Undo ₹{alloc.amount_paise / 100:,.2f} of {what} applied to bill '
                           f'{bill.invoice_number if bill else alloc.bill_id}; the bill is owed again and the money '
                           f'goes back to the unused {what}.',
                'reason': data['reason']}
    if kind == 'finance_direct_bill_payment':
        bill, _, payable, supplier, source, _, pdate, ref, _ = validate(db, kind, data, actor)
        return {'type': kind, 'bill_id': bill.id, 'invoice_number': bill.invoice_number,
                'supplier': supplier.name, 'payment_date': pdate, 'reference': ref,
                'amount_paise': data['amount_paise'],
                'lines': [{'side': 'debit', 'account': payable.name, 'amount_paise': data['amount_paise']},
                          {'side': 'credit', 'account': source.name, 'amount_paise': data['amount_paise']}]}
    if kind == 'finance_allocate_direct_bill':
        bill, _, payable, adv_acc, skind, sid, adate, _ = validate(db, kind, data, actor)
        jlines = ([{'side': 'debit', 'account': payable.name, 'amount_paise': data['amount_paise']},
                   {'side': 'credit', 'account': adv_acc.name, 'amount_paise': data['amount_paise']}]
                  if adv_acc is not None else [])
        return {'type': kind, 'bill_id': bill.id, 'invoice_number': bill.invoice_number,
                'source_kind': skind, 'source_id': sid, 'allocation_date': adate,
                'amount_paise': data['amount_paise'], 'lines': jlines}
    ent, _, payable, supplier, inv, lines, _, _, tax_meta = validate(db, kind, data, actor)
    jlines = [{'side': 'debit', 'account': ln['account'].name, 'amount_paise': ln['amount_paise'], 'project_id': ln['project_id']}
              for ln in lines]
    if tax_meta['cgst_paise'] > 0:
        jlines.append({'side': 'debit', 'account': tax_meta['tax_accs']['cgst'].name, 'amount_paise': tax_meta['cgst_paise']})
    if tax_meta['sgst_paise'] > 0:
        jlines.append({'side': 'debit', 'account': tax_meta['tax_accs']['sgst'].name, 'amount_paise': tax_meta['sgst_paise']})
    if tax_meta['igst_paise'] > 0:
        jlines.append({'side': 'debit', 'account': tax_meta['tax_accs']['igst'].name, 'amount_paise': tax_meta['igst_paise']})
    if tax_meta['tds_paise'] > 0:
        jlines.append({'side': 'credit', 'account': tax_meta['tax_accs']['tds'].name, 'amount_paise': tax_meta['tds_paise']})
    jlines.append({'side': 'credit', 'account': payable.name, 'amount_paise': data['amount_paise'], 'supplier': supplier.name})
    return {'type': kind, 'entity_id': ent.id, 'supplier': supplier.name, 'invoice_number': inv,
            'bill_date': data['bill_date'], 'due_date': data['due_date'],
            'amount_paise': data['amount_paise'], 'lines': jlines}


def apply(db: Session, item, actor: str) -> dict:
    from .accounting_kernel import _post_lines, _reverse_posted
    kind, data = item.item_type, item.after_data or {}
    if kind == 'finance_reverse_direct_bill':
        bill_ref = db.get(FinanceDirectBill, data.get('bill_id')) if type(data.get('bill_id')) is int else None
        if bill_ref is None:
            raise ValueError('Posted supplier bill required.')
        db.scalar(select(AccountingEntity).where(AccountingEntity.id == bill_ref.entity_id).with_for_update())
        bill = db.scalar(select(FinanceDirectBill).where(FinanceDirectBill.id == bill_ref.id).with_for_update())
        db.info.pop('_period_locks', None)
        validate(db, kind, data)
        rev = _reverse_posted(db, bill.journal_id, data['reason'], item.ticket_id)
        add_audit(db, 'finance_reverse_direct_bill', 'direct_bill', bill.id,
                  f'Reversed direct bill {bill.invoice_number} (journal #{rev.id})', actor=actor)
        return {'type': 'reversing_journal', 'id': rev.id, 'item_id': item.id}

    if kind == 'finance_reverse_direct_bill_payment':
        pay_ref = db.get(FinanceDirectBillPayment, data.get('payment_id')) if type(data.get('payment_id')) is int else None
        if pay_ref is None:
            raise ValueError('Posted bill payment required.')
        bill_ref = db.get(FinanceDirectBill, pay_ref.bill_id)
        db.scalar(select(AccountingEntity).where(AccountingEntity.id == bill_ref.entity_id).with_for_update())
        pay = db.scalar(select(FinanceDirectBillPayment).where(FinanceDirectBillPayment.id == pay_ref.id).with_for_update())
        db.info.pop('_period_locks', None)
        validate(db, kind, data)
        rev = _reverse_posted(db, pay.journal_id, data['reason'], item.ticket_id)
        add_audit(db, 'finance_reverse_direct_bill_payment', 'direct_bill_payment', pay.id,
                  f'Reversed direct bill payment {pay.payment_reference} (journal #{rev.id})', actor=actor)
        return {'type': 'reversing_journal', 'id': rev.id, 'item_id': item.id}
    if kind == 'finance_reverse_direct_bill_allocation':
        alloc_ref = db.get(FinanceDirectBillAllocation, data.get('allocation_id')) if type(data.get('allocation_id')) is int else None
        if alloc_ref is None:
            raise ValueError('Applied advance not found.')
        db.scalar(select(AccountingEntity).where(AccountingEntity.id == alloc_ref.entity_id).with_for_update())
        alloc = db.scalar(select(FinanceDirectBillAllocation).where(FinanceDirectBillAllocation.id == alloc_ref.id).with_for_update())
        db.info.pop('_period_locks', None)
        validate(db, kind, data)
        if alloc.journal_id is None:
            from .db import FinanceAllocationUndo
            undo = FinanceAllocationUndo(allocation_kind='direct_bill', allocation_id=alloc.id,
                                         reason=data['reason'].strip()[:300], ticket_id=item.ticket_id)
            db.add(undo)
            db.flush()
            add_audit(db, 'finance_reverse_direct_bill_allocation', 'direct_bill_allocation', alloc.id,
                      f'Undid ₹{alloc.amount_paise / 100:,.2f} of supplier credit applied to bill #{alloc.bill_id}',
                      actor=actor)
            return {'type': 'allocation_undo', 'id': undo.id, 'item_id': item.id}
        rev = _reverse_posted(db, alloc.journal_id, data['reason'], item.ticket_id)
        add_audit(db, 'finance_reverse_direct_bill_allocation', 'direct_bill_allocation', alloc.id,
                  f'Undid ₹{alloc.amount_paise / 100:,.2f} of supplier advance applied to bill #{alloc.bill_id} '
                  f'(journal #{rev.id})', actor=actor)
        return {'type': 'reversing_journal', 'id': rev.id, 'item_id': item.id}
    if kind == 'finance_direct_bill_payment':
        bill_ref = db.get(FinanceDirectBill, data.get('bill_id')) if type(data.get('bill_id')) is int else None
        if bill_ref is None:
            raise ValueError('Posted supplier bill required.')
        db.scalar(select(AccountingEntity).where(AccountingEntity.id == bill_ref.entity_id).with_for_update())
        bill_locked = db.scalar(select(FinanceDirectBill).where(FinanceDirectBill.id == bill_ref.id).with_for_update())
        db.info.pop('_period_locks', None)
        requester = submitter(db, item)
        bill, policy, payable, supplier, source, bank, pdate, ref, ikey = validate(db, kind, data, requester)
        pay = FinanceDirectBillPayment(
            bill_id=bill_locked.id, paid_through_id=source.id, bank_id=bank.id if bank else None,
            amount_paise=data['amount_paise'], payment_reference=ref, payment_date=pdate,
            idempotency_key=ikey, ticket_id=item.ticket_id,
        )
        db.add(pay)
        db.flush()
        journal = _post_lines(
            db, entity_id=bill.entity_id, event_kind=DIRECT_BILL_PAYMENT_EVENT,
            event_key=f'direct_bill_payment:{pay.id}', source_id=pay.id,
            lines=[
                (payable.id, 'debit', pay.amount_paise, None),
                (source.id, 'credit', pay.amount_paise, None),
            ],
            ticket_id=item.ticket_id, policy_version=policy.policy_version, supplier_id=supplier.id,
            entry_date=pay.payment_date,
        )
        pay.journal_id = journal.id
        add_audit(db, 'finance_direct_bill_payment', 'direct_bill_payment', pay.id,
                  f'Paid ₹{pay.amount_paise / 100:,.2f} against bill {bill.invoice_number} ({ref})', actor=actor)
        db.flush()
        return {'type': 'direct_bill_payment', 'id': pay.id, 'item_id': item.id}

    if kind == 'finance_allocate_direct_bill':
        bill_ref = db.get(FinanceDirectBill, data.get('bill_id')) if type(data.get('bill_id')) is int else None
        if bill_ref is None:
            raise ValueError('Posted supplier bill required.')
        db.scalar(select(AccountingEntity).where(AccountingEntity.id == bill_ref.entity_id).with_for_update())
        db.scalar(select(FinanceDirectBill).where(FinanceDirectBill.id == bill_ref.id).with_for_update())
        db.info.pop('_period_locks', None)
        requester = submitter(db, item)
        bill, policy, payable, adv_acc, skind, sid, adate, ikey = validate(db, kind, data, requester)
        jid = None
        if adv_acc is not None:
            journal = _post_lines(
                db, entity_id=bill.entity_id, event_kind=DIRECT_BILL_ALLOCATION_EVENT,
                event_key=f'direct_bill_alloc:{ikey}', source_id=bill.id,
                lines=[
                    (payable.id, 'debit', data['amount_paise'], None),
                    (adv_acc.id, 'credit', data['amount_paise'], None),
                ],
                ticket_id=item.ticket_id, policy_version=policy.policy_version,
                supplier_id=bill.supplier_id, entry_date=adate,
            )
            jid = journal.id
        alloc = FinanceDirectBillAllocation(
            entity_id=bill.entity_id, bill_id=bill.id, source_kind=skind, source_id=sid,
            amount_paise=data['amount_paise'], allocation_date=adate,
            idempotency_key=ikey, journal_id=jid, ticket_id=item.ticket_id,
        )
        db.add(alloc)
        db.flush()
        add_audit(db, 'finance_allocate_direct_bill', 'direct_bill_allocation', alloc.id,
                  f'Allocated ₹{alloc.amount_paise / 100:,.2f} ({skind} #{sid}) to bill {bill.invoice_number}', actor=actor)
        return {'type': 'direct_bill_allocation', 'id': alloc.id, 'item_id': item.id, 'journal_id': jid}

    ent_id = data.get('entity_id')
    if type(ent_id) is not int or db.get(AccountingEntity, ent_id) is None:
        raise ValueError('Choose an existing company.')
    db.scalar(select(AccountingEntity).where(AccountingEntity.id == ent_id).with_for_update())
    db.info.pop('_period_locks', None)
    requester = submitter(db, item)
    ent, policy, payable, supplier, inv, lines, note, att_id, tax_meta = validate(db, kind, data, requester)
    bill = FinanceDirectBill(
        entity_id=ent.id, supplier_id=supplier.id, invoice_number=inv,
        bill_date=data['bill_date'], due_date=data['due_date'],
        payment_terms_days=data['payment_terms_days'], amount_paise=data['amount_paise'],
        taxable_paise=tax_meta['taxable_paise'], cgst_paise=tax_meta['cgst_paise'],
        sgst_paise=tax_meta['sgst_paise'], igst_paise=tax_meta['igst_paise'],
        tds_section=tax_meta['tds_section'], tds_paise=tax_meta['tds_paise'],
        supply_type=tax_meta['supply_type'], po_id=tax_meta['po_id'],
        rcm_kind=tax_meta['rcm_kind'], rcm_paise=sum(tax_meta['rcm'].values()),
        note=note, attachment_id=att_id, ticket_id=item.ticket_id,
    )
    db.add(bill)
    db.flush()
    for ln in lines:
        db.add(FinanceDirectBillLine(
            bill_id=bill.id, account_id=ln['account_id'], project_id=ln['project_id'],
            description=ln['description'], amount_paise=ln['amount_paise'],
            tax_rate_bps=ln['tax_rate_bps'], tax_paise=ln['tax_paise'],
            quantity=ln['quantity'], unit_rate_paise=ln['unit_rate_paise'],
            quantity_milli=ln.get('quantity_milli'), item_id=ln.get('item_id'),
        ))
    db.flush()
    # Aggregate debits per account_id so _post_lines one-account-per-side invariant holds.
    debit_map: dict[int, tuple[int, int | None]] = {}
    for ln in lines:
        prev_amt, prev_proj = debit_map.get(ln['account_id'], (0, ln['project_id']))
        debit_map[ln['account_id']] = (prev_amt + ln['amount_paise'], prev_proj if prev_proj == ln['project_id'] else None)
    journal_lines = [(acc_id, 'debit', amt, proj) for acc_id, (amt, proj) in debit_map.items()]
    if tax_meta['cgst_paise'] > 0:
        journal_lines.append((tax_meta['tax_accs']['cgst'].id, 'debit', tax_meta['cgst_paise'], None))
    if tax_meta['sgst_paise'] > 0:
        journal_lines.append((tax_meta['tax_accs']['sgst'].id, 'debit', tax_meta['sgst_paise'], None))
    if tax_meta['igst_paise'] > 0:
        journal_lines.append((tax_meta['tax_accs']['igst'].id, 'debit', tax_meta['igst_paise'], None))
    if tax_meta['tds_paise'] > 0:
        journal_lines.append((tax_meta['tax_accs']['tds'].id, 'credit', tax_meta['tds_paise'], None))
    for head, amt in tax_meta['rcm'].items():   # reverse charge: the tax is both owed and claimed, so the supplier is owed nothing more
        if amt > 0:
            journal_lines.append((tax_meta['tax_accs'][f'rcm_in_{head}'].id, 'debit', amt, None))
            journal_lines.append((tax_meta['tax_accs'][f'rcm_out_{head}'].id, 'credit', amt, None))
    journal_lines.append((payable.id, 'credit', bill.amount_paise, None))
    journal = _post_lines(
        db, entity_id=ent.id, event_kind=DIRECT_BILL_EVENT, event_key=f'direct_bill:{bill.id}',
        source_id=bill.id, lines=journal_lines, ticket_id=item.ticket_id,
        policy_version=policy.policy_version, supplier_id=supplier.id,
        entry_date=bill.bill_date,
    )
    bill.journal_id = journal.id
    if data.get('receipt_ids'):
        from .expense_images import link_receipts, validate_receipts

        link_receipts(db, item, bill.id, validate_receipts(db, data['receipt_ids'], requester))
    from .project_parties import link_vendor

    for project_id in sorted({line['project_id'] for line in lines if line['project_id'] is not None}):
        link_vendor(db, project_id, supplier.id, item.ticket_id, actor)
    add_audit(db, 'finance_direct_bill', 'direct_bill', bill.id,
              f'Posted supplier bill {bill.invoice_number} for {supplier.name} (₹{bill.amount_paise / 100:,.2f})', actor=actor)
    db.flush()
    return {'type': 'direct_bill', 'id': bill.id, 'item_id': item.id}


def bill_line_tax(amount_paise: int, rate_bps: int) -> int:
    """GST on one line of a supplier's bill: the whole rate, rounded once, as suppliers print it. (Our own invoices work out
    CGST and SGST each on its own, so that the two are always equal: number_input.gst_amounts.)"""
    return (amount_paise * rate_bps + 5000) // 10000 if rate_bps else 0


def bill_line_projects(data: dict) -> set[int]:
    """Every project a bill draft names, on the bill itself or on its lines."""
    rows = [data, *[x for x in data.get('lines') or [] if isinstance(x, dict)]]
    return {x['project_id'] for x in rows if isinstance(x.get('project_id'), int)}
