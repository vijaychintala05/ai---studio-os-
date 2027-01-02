"""What an approval is about, in the words on the forms: one place for the review box, the Inbox list, Home and notices.

Before this, each screen printed the stored field names and numbers ("statement line ids 2", "User id 8", "720 minutes"), so
a person could not tell what they were approving. ``facts`` turns one item into labelled lines, ``headline`` a whole request
into one line. Nothing here decides anything or changes a record.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db as M
from .chat_ux import FIELD_LABELS, format_value, item_title
from .money_format import inr
from .validators import day_or_none

MONTHS = 'January February March April May June July August September October November December'.split()

# Which record an id points at. A reversal's own field is in REVERSES.
IDS = {
    'project_id': 'Project', 'project': 'Project', 'entity_id': 'AccountingEntity', 'company_id': 'AccountingEntity',
    'client_id': 'Party', 'supplier_id': 'Party', 'vendor_id': 'Party', 'party_id': 'Party', 'contractor_id': 'Party', 'suggested_party_id': 'Party',
    'user_id': 'User', 'lead_id': 'User', 'manager_id': 'User', 'bank_id': 'RegisteredBank', 'document_id': 'Document',
    'evidence_document_id': 'Document', 'po_id': 'FinancePurchaseOrder', 'invoice_id': 'SalesInvoice', 'quote_id': 'SalesQuote',
    'task_id': 'Task', 'parent_task_id': 'Task', 'predecessor_id': 'Task', 'successor_id': 'Task',
    'credit_note_id': 'SalesCreditNote', 'category_id': 'FinanceExpenseCategory',
}
REVERSES = {
    'sales_reverse_receipt': ('receipt_id', 'SalesReceipt'), 'sales_reverse_invoice': ('invoice_id', 'SalesInvoice'),
    'sales_reverse_credit_note': ('credit_note_id', 'SalesCreditNote'), 'sales_reverse_advance': ('advance_id', 'SalesAdvance'),
    'sales_reverse_advance_allocation': ('allocation_id', 'SalesAdvanceAllocation'),
    'sales_reverse_write_off': ('write_off_id', 'SalesInvoiceWriteOff'), 'sales_reverse_client_refund': ('refund_id', 'SalesClientRefund'),
    'sales_reverse_credit_note_allocation': ('allocation_id', 'SalesCreditNoteAllocation'),
    'finance_reverse_direct_bill': ('bill_id', 'FinanceDirectBill'), 'finance_reverse_direct_bill_payment': ('payment_id', 'FinanceDirectBillPayment'),
    'finance_reverse_bill': ('bill_id', 'FinanceSupplierBill'), 'finance_reverse_payment': ('payment_id', 'FinanceSupplierPayment'),
    'finance_reverse_expense': ('expense_id', 'FinanceExpense'), 'finance_reverse_staff_payment': ('payment_id', 'FinanceStaffReimbursement'),
    'finance_reverse_transfer': ('transfer_id', 'FinanceTransfer'), 'finance_reverse_manual_journal': ('manual_journal_id', 'FinanceManualJournal'),
    'finance_reverse_vendor_credit': ('vendor_credit_id', 'FinanceVendorCredit'), 'finance_reverse_supplier_refund': ('refund_id', 'FinanceSupplierRefund'),
    'finance_reverse_advance': ('advance_id', 'FinanceSupplierAdvance'), 'finance_stop_recurring_entry': ('recurring_entry_id', 'FinanceRecurringEntry'),
    'finance_stop_bank_rule': ('rule_id', 'FinanceBankRule'), 'finance_reverse_text_entry': ('entry_id', 'FinanceTextEntry'),
}
LABELS = {
    **FIELD_LABELS,
    'title': 'Title', 'user_id': 'Person', 'lead_id': 'Team lead', 'member_ids': 'Members', 'manager_id': 'Reports to', 'effective_from': 'From',
    'designation': 'Job title', 'department': 'Department', 'work_state': 'State', 'work_location': 'Place of work', 'daily_minutes': 'Hours a day',
    'work_week': 'Working days', 'leave_type': 'Leave type', 'from_date': 'From', 'to_date': 'To', 'half_day': 'Full or half day', 'days': 'Days',
    'year': 'Year', 'types': 'Leave types', 'monthly_limit': 'Most days a month', 'comp_off_expiry_days': 'Comp-off runs out after (days)',
    'year_month': 'Month', 'area': 'Part of the books', 'task_id': 'Task', 'minutes': 'Time', 'work_date': 'Day', 'activity': 'Activity',
    'rate_paise_per_hour': 'Cost an hour', 'monthly_salary_paise': 'Salary a month', 'bank_id': 'Bank account', 'po_id': 'Purchase order',
    'po_number': 'Order number', 'order_date': 'Order date', 'delivery_date': 'Deliver by', 'delivery_place': 'Deliver to', 'quote_id': 'Quote', 'credit_note_id': 'Credit note', 'note_number': 'Credit note number', 'note_date': 'Credit note date',
    'taxable_paise': 'Amount before GST', 'tax_paise': 'GST', 'total_paise': 'Total', 'subtotal_paise': 'Before GST', 'quote_number': 'Quote number',
    'quote_date': 'Quote date', 'valid_until': 'Valid until', 'bill_date': 'Bill date', 'payment_terms_days': 'Payment terms (days)', 'tds_section': 'TDS section',
    'reference': 'Reference', 'vendor': 'Supplier', 'payment_reference': 'Reference', 'reference_number': 'Invoice number', 'from_account_id': 'From', 'to_account_id': 'To',
    'into_account_id': 'Into', 'transfer_date': 'Date', 'entry_date': 'Date', 'narration': 'Note', 'state_code': 'GST state', 'gst_treatment': 'GST treatment',
    'billing_address': 'Billing address', 'shipping_address': 'Shipping address', 'email': 'Email', 'pan': 'PAN', 'place_of_supply': 'Place of supply',
    'expense_account_id': 'Expense account', 'income_account_id': 'Income account', 'account_id': 'Account', 'signed_amount_paise': 'Amount',
    'booking_date': 'Date', 'statement_reference': 'Bank’s reference', 'closing_balance_paise': 'Bank’s closing balance', 'evidence_document_id': 'Proof',
    'budget_paise': 'Budget', 'fiscal_year': 'Financial year', 'next_run_date': 'First date', 'cadence': 'How often', 'entry_kind': 'What repeats',
    'write_off_date': 'Date', 'refund_date': 'Date', 'allocation_date': 'Date', 'quantity': 'Quantity', 'unit_cost_paise': 'Cost of one',
    'receipt_reference': 'Delivery note', 'issue_reference': 'Issue slip', 'inventory_code': 'Account for stock you hold', 'grni_code': 'Account for goods not billed yet', 'why': 'Why', 'purpose': 'Used for', 'end_date': 'Target end date',
    'manager': 'Project manager', 'project_type': 'Kind of project', 'review_note': 'Review note', 'retention_paise': 'Held back', 'severity': 'How serious',
    'room_id': 'Room', 'trade_id': 'Trade', 'place': 'Place', 'owner': 'Who fixes it', 'detail': 'Detail', 'handover_date': 'Handover', 'start': 'Start',
    'tax_mode': 'GST', 'personal_paise': 'Own money', 'billable': 'Bill the client', 'due': 'Due', 'gst_rate': 'GST rate', 'states': 'States',
    'rcm_kind': 'Reverse charge', 'default_tds_section': 'Usual TDS section', 'entity_name': 'Company', 'bank_name': 'Bank account', 'bank_masked': 'Account ends in',
    'cost_paise': 'Cost', 'salvage_paise': 'Worth at the end of its life', 'asset_account_id': 'Kept in', 'accum_account_id': 'Value lost so far is kept in',
    'purchase_date': 'Bought on', 'as_of': 'As of', 'roles': 'Who sees it', 'warranty_end': 'Warranty ends', 'tds_deductor_active': 'Deducts TDS', 'attachment_id': 'File', 'bank_account_name': 'Bank account name', 'bank_ifsc': 'IFSC', 'bank_masked_number': 'Account ends in',
}
# Kept out of the box: how the request travels, not what it does.
HIDDEN = {'request_key', 'idempotency_key', 'receipt_ids', 'expected', 'expected_digest', 'expected_version', 'expected_revision', 'revision', 'seen', 'sha256',
          'site_expense', 'receipt_intake_id', 'evidence_intake_id', 'review_history', 'chain_hash', 'source_digest', 'rounding_account_id', 'cgst_account_id',
          'sgst_account_id', 'igst_account_id', 'ar_account_id', 'ap_account_id', 'tax_account_id', 'tds_account_id', 'advance_account_id', 'personal_payment',
          'supply_type', 'workflow_version', 'type_key', 'source_id', 'check_id', 'subtasks_done', 'code', 'position', 'attachments', 'links'}
CHOICES = {
    'half_day': {'first': 'First half', 'second': 'Second half', 'first_half': 'First half', 'second_half': 'Second half'},
    'cadence': {'monthly': 'Every month', 'quarterly': 'Every three months', 'yearly': 'Every year'},
    'entry_kind': {'direct_bill': 'Supplier bill', 'sales_invoice': 'Client invoice', 'manual_journal': 'Journal entry', 'expense': 'Expense'},
    'tax_mode': {'inclusive': 'Included in the amount', 'exclusive': 'On top of the amount', 'none': 'No GST'},
    'gst_treatment': {'unregistered': 'Not registered', 'registered_regular': 'Registered, regular', 'registered_composition': 'Registered, composition',
                      'consumer': 'Consumer', 'overseas': 'Outside India', 'sez': 'SEZ'},
    'priority': {'low': 'Low', 'medium': 'Medium', 'high': 'High', 'urgent': 'Urgent'},
    'area': {'sales': 'Sales', 'purchases': 'Purchases', 'bank': 'Bank', 'books': 'Accounting', 'time': 'Time'},
    'source_kind': {'advance': 'Advance', 'credit_note': 'Credit note', 'vendor_credit': 'Supplier credit', 'cash_advance': 'Cash advance'},
}
DAY_NAMES = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')


def day_words(value) -> str:
    d = day_or_none(str(value)[:10])
    if d is None:
        return str(value)
    return f'{d.day} {MONTHS[d.month - 1][:3]} {d.year}'


def month_words(value) -> str:
    m = re.fullmatch(r'(\d{4})-(\d{2})', str(value or ''))
    return f'{MONTHS[int(m[2]) - 1]} {m[1]}' if m and 1 <= int(m[2]) <= 12 else str(value)


def time_words(minutes) -> str:
    if type(minutes) is not int:
        return str(minutes)
    h, m = divmod(abs(minutes), 60)
    return ' '.join(x for x in (f'{h} h' if h else '', f'{m} min' if m or not h else '') if x)


def user_name(row) -> str:
    return ((row.display_name or row.username) if row else '') or ''


def person_name(db: Session, value) -> str:
    """A stored person (id, login or name) as the name people know them by."""
    if type(value) is int:
        return user_name(db.get(M.User, value)) or 'Someone who has left'
    row = db.scalar(select(M.User).where(M.User.username == str(value)))
    return user_name(row) or str(value)


def record_name(db: Session, model: str, ident) -> str | None:
    if type(ident) is not int:
        return None
    row = db.get(getattr(M, model), ident)
    if row is None:
        return None
    if model == 'User':
        return user_name(row)
    for attr in ('invoice_number', 'quote_number', 'po_number', 'note_number', 'display_name', 'name', 'title'):
        value = getattr(row, attr, None)
        if value:
            party = next((record_name(db, 'Party', getattr(row, k, None)) for k in ('client_id', 'supplier_id') if getattr(row, k, None)), None)
            return f'{value} · {party}' if party and attr.endswith('_number') else str(value)
    return None


def describe_record(db: Session, row) -> list[tuple[str, str]]:
    """The facts that tell one saved money record from another: who, which, how much, when."""
    out = []
    parent = row
    for key, model in (('invoice_id', 'SalesInvoice'), ('bill_id', None), ('advance_id', None), ('credit_note_id', 'SalesCreditNote')):
        ident = getattr(row, key, None)
        if ident and model:
            parent = db.get(getattr(M, model), ident) or row
            break
        if ident and key == 'bill_id':
            parent = db.get(M.FinanceDirectBill if 'Direct' in type(row).__name__ else M.FinanceSupplierBill, ident) or row
            break
    for source in (row, parent):
        for key, label in (('client_id', 'Client'), ('supplier_id', 'Supplier'), ('vendor_id', 'Supplier')):
            name = record_name(db, 'Party', getattr(source, key, None))
            if name and label not in dict(out):
                out.append((label, name))
    for source in (row, parent):
        for key, label in (('invoice_number', 'Invoice number'), ('note_number', 'Credit note number'), ('title', 'Title'), ('match_text', 'Looks for')):
            value = getattr(source, key, None)
            if value and label not in dict(out):
                out.append((label, str(value)))
    amount = next((getattr(row, k) for k in ('total_paise', 'amount_paise') if type(getattr(row, k, None)) is int), None)
    if amount is not None:
        out.append(('Amount', inr(amount)))
    day = next((getattr(row, k) for k in ('receipt_date', 'payment_date', 'invoice_date', 'note_date', 'bill_date', 'transfer_date', 'entry_date',
                                          'write_off_date', 'refund_date', 'allocation_date', 'date') if getattr(row, k, None)), None)
    if day:
        out.append(('Date', day_words(day)))
    ref = getattr(row, 'reference', None) or getattr(row, 'payment_reference', None)
    if ref:
        out.append(('Reference', str(ref)))
    project = record_name(db, 'Project', getattr(row, 'project_id', None) or getattr(parent, 'project_id', None))
    if project:
        out.append(('Project', project))
    return out


def _line(db: Session, line: dict) -> str:
    parts = []
    if line.get('side') in ('debit', 'credit'):
        parts.append('Debit' if line['side'] == 'debit' else 'Credit')
    words = line.get('description') or line.get('title') or line.get('item') or line.get('note') or line.get('name')
    if isinstance(words, str) and words:
        parts.append(words)
    qty, rate = line.get('quantity', line.get('qty')), line.get('list_rate_paise') or line.get('rate_paise') or line.get('unit_rate_paise')
    if qty is not None and type(rate) is int:
        parts.append(f'{qty} × {inr(rate, always_decimals=True)}')
    if line.get('discount_bps'):
        parts.append(f'less {percent(line["discount_bps"])} discount')
    amount = line.get('amount_paise') or line.get('debit_paise') or line.get('credit_paise')
    if type(amount) is int:
        parts.append(inr(amount))
    if type(line.get('tax_rate_bps')) is int:
        parts.append(f'GST {percent(line["tax_rate_bps"])}')
    if line.get('sac_hsn'):
        parts.append(f'SAC/HSN {line["sac_hsn"]}')
    account = record_name(db, 'GLAccount', line.get('account_id'))
    if account:
        parts.append(account)
    return ' · '.join(parts) or ', '.join(f'{label(k)} {v}' for k, v in line.items() if v not in (None, '', []) and not isinstance(v, (dict, list)))


def percent(bps) -> str:
    return f'{Decimal(bps) / 100:.2f}'.rstrip('0').rstrip('.') + '%' if bps else '0%'


def label(key: str) -> str:
    if key in LABELS:
        return LABELS[key]
    words = re.sub(r'(_paise|_bps|_ids?|_minutes)$', '', key).replace('_', ' ').strip()
    return words[:1].upper() + words[1:]


def value_words(db: Session, key: str, value, shown: dict) -> str | None:
    """One stored value as a person would write it. None leaves the line out."""
    if value is None or value == '' or value == [] or value == {}:
        return None
    if shown.get(key) not in (None, ''):
        return str(shown[key])
    if key in CHOICES and isinstance(value, str) and value in CHOICES[key]:
        return CHOICES[key][value]
    if key in ('tds_section', 'default_tds_section') and isinstance(value, str):
        from .tax_engine import tds_words
        words = tds_words(value, shown.get('_day'))
        return words[0].upper() + words[1:]
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if key == 'status' and isinstance(value, str):
        from .activity_words import _task_value
        return _task_value('status', value)
    if key == 'checklist' and isinstance(value, list):
        return '; '.join(f"{x.get('text')}{' (done)' if x.get('done') else ''}" for x in value if isinstance(x, dict) and x.get('text')) or None
    if key.endswith('_paise') and type(value) is int or key == 'rate_paise_per_hour':
        return inr(value)
    if key.endswith('_bps') and type(value) is int:
        return percent(value)
    if key in ('minutes', 'estimated_minutes', 'daily_minutes', 'add_time_minutes') and type(value) is int:
        return time_words(value)
    if key == 'year_month':
        return month_words(value)
    if key in ('assignee', 'reviewer', 'client_reviewer', 'manager', 'owner'):
        return person_name(db, value)
    if key == 'state_code' or key == 'place_of_supply' or key == 'work_state':
        from .gst_states import STATE_NAMES
        from .people_core import INDIA_STATES
        return STATE_NAMES.get(str(value)) or INDIA_STATES.get(str(value)) or str(value)
    if key.endswith('account_id'):
        return record_name(db, 'GLAccount', value)
    if key in IDS:
        return record_name(db, IDS[key], value)
    if key in ('roles', 'reader_roles', 'writer_roles', 'approver_roles') and isinstance(value, list):
        from .mywork_core import ROLE_LABELS
        return ', '.join(ROLE_LABELS.get(r, str(r).replace('_', ' ').capitalize()) for r in value)
    if key in ('member_ids', 'user_ids', 'collaborators'):
        return ', '.join(person_name(db, v) for v in value) or None
    if key.endswith('_date') or key in ('date', 'due_date', 'valid_until', 'effective_from', 'as_of', 'plan_date', 'warranty_end'):
        return day_words(value)
    if key == 'work_week' and isinstance(value, dict):
        return '; '.join(f'{DAY_NAMES[int(d)] if str(d).isdigit() and int(d) < 7 else d}: {v}' for d, v in value.items() if v)
    if isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
        return '; '.join(_line(db, x) for x in value)
    if isinstance(value, list):
        return ', '.join(str(x) for x in value if not isinstance(x, (dict, list)))
    if isinstance(value, dict):
        return '; '.join(f'{label(str(k))}: {v}' for k, v in value.items() if v not in (None, '', []) and not isinstance(v, (dict, list))) or None
    if key.endswith('_id') or key == 'id':
        return None                              # a number nobody can read is left out rather than shown
    text = format_value(key, value)
    return text[:1].upper() + text[1:].replace('_', ' ') if re.fullmatch(r'[a-z]+(_[a-z]+)+', text) else text


# ------------------------------------------------------------------ requests that need more than their own fields

def _reversal(db, item, d):
    key, model = REVERSES[item.item_type]
    stock = next((k for k in ('receipt_id', 'issue_id') if item.item_type == 'finance_reverse_bill' and type(d.get(k)) is int), None)
    if stock:
        return _undone_stock(db, stock, d[stock])
    row = db.get(getattr(M, model), d.get(key)) if type(d.get(key)) is int else None
    return describe_record(db, row) if row is not None else []


def _undone_stock(db, key, ident):
    row = db.get(M.FinanceGoodsReceipt if key == 'receipt_id' else M.FinanceMaterialIssue, ident)
    if row is None:
        return []
    from .stock_orders import live, named_lines, order_lines
    came = key == 'receipt_id'
    lines = order_lines(db, row.po_id)
    both = [live(db, model, row.po_id) for model in (M.FinanceGoodsReceipt, M.FinanceMaterialIssue)]      # an issue is read with what had come by then
    if row not in both[0 if came else 1]:
        both[0 if came else 1].append(row)
    line = named_lines(db, lines, *both)[0 if came else 1][row.id]
    material = next((x.item for x in lines if x.id == line), None)
    return [('Undoes', 'Goods received' if came else 'Material issued to site'), *([('Material', material)] if material else []), ('Purchase order', record_name(db, 'FinancePurchaseOrder', row.po_id)),
            ('Delivery note' if came else 'Issue slip', row.receipt_reference if came else row.issue_reference),
            ('Quantity', str(row.quantity)), ('Amount', inr(row.total_paise if came else row.amount_paise))]


def _stock(db, item, d):
    """What a receipt, issue or stock bill is for: the material, whose order it is and what it is worth."""
    from .stock_orders import issue_value, order_lines
    po = db.get(M.FinancePurchaseOrder, d.get('po_id')) if type(d.get('po_id')) is int else None
    if po is None:
        return []
    lines = order_lines(db, po.id)
    named = next((x.item for x in lines if x.id == d.get('po_line_id')), lines[0].item if len(lines) == 1 else None)
    out = [('Material', named)] if named else []
    out += [('Supplier', record_name(db, 'Party', po.supplier_id)), ('Project', record_name(db, 'Project', po.project_id))]
    if type(d.get('quantity')) is int:
        try:
            worth = d['quantity'] * d['unit_cost_paise'] if type(d.get('unit_cost_paise')) is int else issue_value(db, po.id, d['quantity'], d.get('po_line_id'))
            out.append(('Amount', inr(worth)))
        except ValueError:
            pass
    return out


def _leave(db, item, d):
    from . import people_leave as L
    who, start, end = d.get('user_id'), d.get('from_date'), d.get('to_date') or d.get('from_date')
    first, last = day_or_none(start), day_or_none(end)
    if first is None or last is None:
        return []
    halves = sum(L.day_weights(db, first, last, L._state(db, who), who).values())
    if d.get('half_day'):
        halves = min(halves, 1)
    out = [('Working days', L_days(halves))]
    if d.get('leave_type'):
        rows = {r['type']: r for r in L.balances(db, who, first.year, exclude_item_id=item.id)['types']}
        row = rows.get(d['leave_type'])
        if row and row.get('has_balance'):
            left = row['left']
            out.append(('Leave left before this', f'{left:g} day{"" if left == 1 else "s"} of {d["leave_type"]}'))
    from .work_mgmt_models import LeaveRequest
    away = db.scalars(select(LeaveRequest).where(LeaveRequest.status == 'approved', LeaveRequest.user_id != who,
                                                 LeaveRequest.from_date <= end, LeaveRequest.to_date >= start)).all()
    names = list(dict.fromkeys(person_name(db, r.user_id) for r in away))
    out.append(('Also away then', ', '.join(names) if names else 'Nobody'))
    return out


def L_days(halves) -> str:
    n = halves / 2
    return f'{n:g} day{"" if n == 1 else "s"}'


def _bank_match(db, item, d):
    out = []
    lines = d.get('statement_line_ids') or ([d['statement_line_id']] if d.get('statement_line_id') else [])
    journals = d.get('journal_ids') or ([d['journal_id']] if d.get('journal_id') else [])
    for ident in lines:
        row = db.get(M.FinanceBankStatementLine, ident)
        if row:
            way = 'in' if row.signed_amount_paise > 0 else 'out'
            out.append(('On the bank statement', f'{inr(abs(row.signed_amount_paise))} {way} · {day_words(row.booking_date)} · {row.description or row.statement_reference}'))
    from .bank_feed import entry_details, entry_kind_label
    details = entry_details(db, journals)
    for ident in journals:
        row = db.get(M.GLJournal, ident)
        if row:
            total = sum(x.amount_paise for x in db.scalars(select(M.GLLine).where(M.GLLine.journal_id == ident, M.GLLine.side == 'debit')))
            out.append(('In the books', ' · '.join(x for x in (entry_kind_label(row.source_event), inr(total), day_words(row.entry_date or row.posted_at), details.get(ident)) if x)))
    return out


def _leave_policy(db, item, d):
    out = []
    for t in d.get('types') or []:
        if isinstance(t, dict):
            carry = t.get('carry_forward_max') or 0
            out.append((str(t.get('name')), f'{t.get("yearly_days"):g} days a year, ' + (f'up to {carry:g} carried forward' if carry else 'none carried forward')
                        if isinstance(t.get('yearly_days'), (int, float)) else str(t.get('yearly_days'))))
    return out


def _time_setting(db, item, d):
    from .time_rules import SETTING_LABELS, SETTINGS
    key, value = str(d.get('key') or ''), d.get('value')
    say = (lambda v: time_words(int(v)) if key.endswith('_minutes') else f'{v} hours' if key.endswith('_hours') else str(v))
    row = db.get(M.Config, key)
    old = row.value if row and row.value not in (None, '') else SETTINGS.get(key, (None,))[0]
    out = [('Setting', SETTING_LABELS.get(key, label(key)))]
    try:
        out += [('Now', say(old)), ('New', say(value))] if old is not None and item.status == 'pending' else [('New', say(value))]
    except (TypeError, ValueError):
        out.append(('New', str(value)))
    return out


def _task(db, item, d):
    row = db.get(M.Task, d.get('task_id')) if type(d.get('task_id')) is int else None
    if not row:
        return []
    return [('Project', record_name(db, 'Project', row.project_id) or 'No project'), ('Who', person_name(db, row.assignee) if row.assignee else 'Nobody yet'),
            ('Status', str(row.status).replace('_', ' ').capitalize())]


def _reopen(db, item, d):
    from .period_models import PeriodAreaLock
    row = db.get(PeriodAreaLock, d.get('lock_id')) if type(d.get('lock_id')) is int else None
    return [('Month', month_words(row.year_month)), ('Part of the books', CHOICES['area'].get(row.area, row.area)),
            ('Company', record_name(db, 'AccountingEntity', row.entity_id) or ''), ('Closed by', person_name(db, row.locked_by))] if row else []


def _holiday(db, item, d):
    from .time_models import WorkHoliday
    row = db.get(WorkHoliday, d.get('holiday_id')) if type(d.get('holiday_id')) is int else None
    return [('Holiday', row.name), ('Date', day_words(row.date))] if row else []


def _time_entry(db, item, d):
    from .time_models import TimeEntry
    row = db.get(TimeEntry, d.get('entry_id')) if type(d.get('entry_id')) is int else None
    if row is None:
        return []
    return [('Person', person_name(db, row.user_id)), ('Task', record_name(db, 'Task', row.task_id) or row.activity), ('Day', day_words(row.work_date)),
            ('Time', time_words(row.minutes))] + ([('Note', row.note)] if row.note else [])


def _budget(db, item, d):
    try:
        from .project_budget import validate_budget_from_invoice
        made = validate_budget_from_invoice(db, d)
    except ValueError:       # the request itself says why it cannot be saved; the box only misses these lines
        return []
    project = made['project']
    kept = project.contract_value_paise is not None and (project.contract_status == 'finalised' or made['pretax_paise'] < project.contract_value_paise)
    value = project.contract_value_paise if kept else made['pretax_paise']                  # what the save itself does
    return [('Budget', inr(made['derived_paise'])), ('Budget now', inr(project.approved_budget_paise) if project.approved_budget_paise is not None else 'Not set'),
            ('Client contract value', inr(value)), ('Worked out as', f'{inr(made["pretax_paise"])} less {percent(made["margin_bps"])} margin')]


def _invoice_sums(db, item, d):
    """The invoice as it will read: value, GST, the rounding to a whole rupee, and the total."""
    from .sales_invoices import round_nearest_rupee_paise
    value, tax = line_sums(item)
    total, rounding = round_nearest_rupee_paise(value + tax)
    return [('Before GST', inr(value)), ('GST', inr(tax)), *([('Rounding', inr(rounding))] if rounding else []), ('Total', inr(total))]


def _credit_sums(db, item, d):
    """What goes back to the client: the value, its GST and both together."""
    value, tax = d.get('taxable_paise'), d.get('tax_paise')
    return [('Total', inr(value + tax))] if type(value) is int and type(tax) is int else []


def _bill_sums(db, item, d):
    """A bill has two amounts when tax is held back: what the supplier billed, and what the supplier is paid."""
    value, tax = line_sums(item)
    tds, pay = d.get('tds_paise') or 0, d.get('amount_paise')
    out = [('Before GST', inr(value)), ('GST', inr(tax)), ('Bill total', inr(value + tax))]
    if d.get('rcm_kind'):
        out[1:] = [('GST you pay yourself', inr(tax)), ('Bill total', inr(value))]
    if tds and type(pay) is int:
        out += [('TDS you hold back', inr(tds)), ('To pay the supplier', inr(pay))]
    return out


def _repeating(db, item, d):
    """The entry a template will make each time, in the same words that entry's own request would use."""
    from .recurring_budgets import ENTRY_KIND_TO_ITEM
    inner = dict(d.get('payload_json') or {})
    kind = ENTRY_KIND_TO_ITEM.get(d.get('entry_kind'))
    entry = SimpleNamespace(item_type=kind, after_data=inner, before_data=None, status='approved', id=None)
    out = [(f['label'], f['value']) for f in facts(db, entry) if f['label'] not in ('Company', 'Client', 'Supplier') or f['value']] if kind else []
    # The dates and the number on the copied entry are the first ones; each new entry gets its own.
    again = {'Bill date', 'Invoice date', 'Date', 'Due', 'Invoice number'}
    return [(a, b) for a, b in out if a not in again]


def _opening(db, item, d):
    """Each account with its amount and side, then both sides added up."""
    out, sides = [], {'debit': 0, 'credit': 0}
    for x in d.get('balances') or []:
        amount = x.get('signed_paise')
        name = record_name(db, 'GLAccount', x.get('account_id'))
        if type(amount) is int and name:
            side = 'debit' if amount > 0 else 'credit'
            sides[side] += abs(amount)
            out.append((name, f'{inr(abs(amount))} {side}'))
    if out:
        even = sides['debit'] == sides['credit']
        out.append(('Total', f'{inr(sides["debit"])} on each side' if even else f'{inr(sides["debit"])} debit, {inr(sides["credit"])} credit'))
        if not even:
            out.append(('Difference', f'{inr(abs(sides["debit"] - sides["credit"]))} goes to the opening balance adjustment account'))
    return out


def _scope_price(db, item, d):
    delta, base = d.get('delta_paise'), d.get('base_paise')
    if type(delta) is not int:
        return []
    from .project_delivery import scope_added
    out, had = [('Price to the client', f'{inr(abs(delta))} {"more" if delta >= 0 else "less"}')], 0
    if item.status in ('pending', 'returned', 'approved'):
        had = scope_added(db, d.get('project_id')).get(d.get('task_id'), 0)
    if had:
        out.append(('Already in the contract for this change', inr(had)))
    out.append(('Contract value with this price', f'{inr(base)} → {inr(base + delta - had)}' if type(base) is int else 'Not set yet, so only this change is saved'))
    if type(d.get('cost_paise')) is int:
        out.append(('What it costs us', inr(d['cost_paise'])))
    return out


def _depreciation(db, item, d):
    """Each asset with this month's charge: worked out now while the request waits, read from the books once it is saved."""
    from . import fixed_assets as A
    if item.status in ('pending', 'returned'):
        due = A.validate(db, 'finance_asset_depreciate', d)['due']
        rows = [(record_name(db, 'FinanceFixedAsset', x['asset_id']), x['amount_paise']) for x in due]
    else:
        rows = [(record_name(db, 'FinanceFixedAsset', r.asset_id), r.amount_paise) for r in db.scalars(
            select(M.FinanceAssetDepreciation).where(M.FinanceAssetDepreciation.ticket_id == item.ticket_id,
                                                     M.FinanceAssetDepreciation.year_month == d.get('year_month')))]
    return [('Total', inr(sum(x for _n, x in rows)))] + [(name or 'Asset', inr(x)) for name, x in rows] if rows else []


def _asset_out(db, item, d):
    """What happens to the asset and to the books: worked out now while the request waits, from the saved request after that."""
    from . import fixed_assets as A
    asset = db.get(M.FinanceFixedAsset, d.get('asset_id')) if type(d.get('asset_id')) is int else None
    if asset is None:
        return []
    out = [('Asset', asset.name), ('What happened', A.WAYS_OUT.get(d.get('how'), '')), ('Date', day_words(d.get('date')))]
    lost = sum(r.amount_paise for r in A.posted(db, asset.id))
    if d.get('how') == 'mistake':
        return out + [('Depreciation taken back', inr(lost)), ('Why', d.get('reason') or '')]
    amount = d.get('amount_paise') or 0
    result = amount - (asset.cost_paise - lost)
    if d.get('how') == 'sold':
        out += [('Sold for', inr(amount)), ('Money came into', record_name(db, 'GLAccount', d.get('received_account_id')))]
    out.append(('Value in the books', inr(asset.cost_paise - lost)))
    if result:
        out.append(('Profit on it' if result > 0 else 'Loss on it', f'{inr(abs(result))}, in {record_name(db, "GLAccount", d.get("result_account_id"))}'))
    return out + ([('Note', d['reason'])] if d.get('reason') else [])


# What a workflow step can ask for before it lets a task move on.
STEP_PROOF = {'photo': 'a photo', 'comment': 'a comment', 'signoff': 'a sign-off', 'different_person': 'a different person from the last step',
              'file': 'a file', 'approval': 'an approval', 'document': 'a document', 'checklist': 'a finished checklist'}


def _workflow(db, item, d):
    from .mywork_core import ROLE_LABELS
    definition = d.get('definition') or {}
    names = {s.get('key'): s.get('label') or s.get('key') for s in definition.get('statuses') or []}
    out = [('Used for', {'task': 'Tasks', 'project': 'Projects'}.get((d.get('applies_to') or {}).get('target'), 'Tasks')),
           ('Stages', ' → '.join(str(n) for n in names.values()))]
    for t in definition.get('transitions') or []:
        who = ', '.join(ROLE_LABELS.get(r, str(r).replace('_', ' ').capitalize()) for r in t.get('roles') or []) or 'Anyone on the task'
        proof = ', '.join(STEP_PROOF.get(x, str(x).replace('_', ' ')) for x in t.get('requires') or [])
        out.append((f'{names.get(t.get("from"), t.get("from"))} to {names.get(t.get("to"), t.get("to"))}', who + (f'. Needs {proof}' if proof else '')))
    return out


def _asset(db, item, d):
    slm = d.get('method') == 'slm'
    out = [('How it loses value', 'The same amount every month (straight line)' if slm else 'A yearly share of what is left (written-down value)')]
    if slm and type(d.get('life_months')) is int:
        out.append(('Life', f'{d["life_months"]} months'))
    if not slm and type(d.get('rate_bps')) is int:
        out.append(('Yearly rate', percent(d['rate_bps'])))
    return out


def _dashboard(db, item, d):
    """The boxes on a dashboard by their own titles, not by the keys they are stored under."""
    from .live_reports import LIVE
    titles = {**dict(db.execute(select(M.UniversalReport.key, M.UniversalReport.title)).all()), **{k: v[0] for k, v in LIVE.items()}}
    boxes = [t.get('title') or titles.get(t.get('report')) or str(t.get('report') or '').replace('_', ' ').capitalize() for t in d.get('tiles') or []]
    return [('Boxes', '; '.join(b for b in boxes if b))]


def _paid_to(db, item, d):
    """Someone paid once who is not a saved supplier."""
    name = d.get('no_vendor_name')
    return [('Paid to', name)] if d.get('no_vendor') and name else []


def _typed_entry(db, item, d):
    """Money typed as a sentence: the amount in rupees and the accounts by name, never the saved codes and paise."""
    from .chart_of_accounts import CHOICE_LABELS, SLOT_FIELDS
    slots, kind = d.get('slots') or {}, str(d.get('recipe') or '')
    selling = kind.startswith('client_')
    labels = {'from_party': 'Client' if selling else 'Supplier', 'to_party': 'Client' if selling else 'Supplier'}
    out = [('Kind of entry', {'purchase': 'Purchase', 'expense': 'Expense', 'vendor_payment': 'Payment to a supplier',
                              'client_invoice': 'Sale to a client', 'client_receipt': 'Money received from a client'}.get(kind, kind.replace('_', ' ').capitalize()))]
    for key, label, how in SLOT_FIELDS:
        value = slots.get(key)
        if value in (None, '') or (key == 'gst_type' and slots.get('gst_mode') in (None, 'none')):
            continue
        words = (inr(value) if type(value) is int else str(value)) if how == 'money' else CHOICE_LABELS.get(value, str(value)) if how == 'choice' \
            else day_words(value) if how == 'date' else f'{value:g}%' if how == 'decimal' and not isinstance(value, str) else str(value)
        out.append((labels.get(key, label), words))
    for slot, label in (('item', 'Account'), ('party', f'{labels["to_party"]} account'), ('bank', 'Bank account')):
        ident = (d.get('accounts') or {}).get(slot)
        if type(ident) is int:
            row = db.get(M.GLAccount, ident)
            out.append((label, row.name if row else ''))
        elif isinstance(ident, str) and ident.startswith('@item:'):
            new = db.get(M.ApprovalTicketItem, int(ident[6:]))
            out.append((label, f'{(new.after_data or {}).get("name", "")} (new account)' if new else ''))
    return out


def _kept_file(db, item, d):
    if not d.get('drawing_id'):
        return []
    from .work_mgmt_models import DrawingRevision
    old = db.get(DrawingRevision, d['drawing_id'])
    return [('Revised drawing', f'{old.drawing_no} {d.get("revision")}, {old.title}'), ('Comes after', old.revision)] if old else []


EXTRA = {
    'intake_file_accept': _kept_file,
    'finance_text_entry': _typed_entry, 'sales_invoice': _invoice_sums, 'sales_credit_note': _credit_sums, 'finance_direct_bill': _bill_sums, 'finance_recurring_entry': _repeating,
    'finance_opening_balances': _opening, 'work_variation': _scope_price, 'finance_asset_depreciate': _depreciation, 'finance_asset_dispose': _asset_out, 'work_workflow_publish': _workflow,
    'finance_asset_register': _asset, 'metadata_dashboard': _dashboard, 'finance_expense': _paid_to,
    **dict.fromkeys(REVERSES, _reversal), **dict.fromkeys(('finance_goods_receipt', 'finance_material_issue', 'finance_inventory_bill'), _stock), 'people_leave_request': _leave, 'finance_bank_match': _bank_match, 'finance_reconcile_bank': _bank_match,
    'people_leave_policy_set': _leave_policy, 'time_setting': _time_setting, 'work_task_delete': _task, 'work_task_restore': _task,
    'period_area_reopen': _reopen, 'holiday_remove': _holiday, 'project_budget_from_invoice': _budget,
    **dict.fromkeys(('time_submit', 'time_edit', 'time_approve', 'time_reject', 'time_send_back'), _time_entry),
}
# Raw fields the lines above already say better.
SAID = {'finance_text_entry': {'recipe', 'slots', 'accounts'}, 'project_budget_from_invoice': {'basis', 'margin_bps'}, 'people_leave_policy_set': {'types'}, 'time_setting': {'key', 'value'}, 'finance_bank_match': {'statement_line_ids', 'journal_ids', 'adjustments'},
        'finance_recurring_entry': {'payload_json'}, 'finance_opening_balances': {'balances'}, 'work_variation': {'delta_paise', 'cost_paise', 'base_paise', 'reference'},
        'work_workflow_publish': {'definition', 'applies_to', 'key'}, 'finance_asset_register': {'method', 'life_months', 'rate_bps'},
        'finance_asset_dispose': {'asset_id', 'how', 'date', 'amount_paise', 'received_account_id', 'result_account_id', 'reason'},
        'metadata_dashboard': {'tiles', 'key'}, 'finance_expense': {'no_vendor', 'no_vendor_name'}, 'finance_direct_bill': {'amount_paise', 'tds_paise'},
        'finance_reconcile_bank': {'statement_line_id', 'journal_id'}, 'period_area_reopen': {'lock_id'}, 'holiday_remove': {'holiday_id'},
        **{typ: {key} for typ, (key, _m) in REVERSES.items()}}

# The totals and the details read better under the fields that name the record.
OWN_FIELDS_FIRST = {'people_leave_request', 'sales_invoice', 'sales_credit_note', 'finance_direct_bill', 'finance_recurring_entry', 'finance_opening_balances',
                    'work_variation', 'finance_asset_depreciate', 'finance_asset_dispose', 'work_workflow_publish', 'finance_asset_register', 'metadata_dashboard'}


def facts(db: Session, item, shown: dict | None = None, review: dict | None = None) -> list[dict]:
    """[{label, value}] for one item. ``shown`` holds names a screen's own module already worked out."""
    data = {k: v for k, v in {**(item.after_data or {}), **(review or {})}.items()}
    shown = {**(shown or {}), **{k: v for k, v in (review or {}).items() if isinstance(v, str) and k not in ('from_date', 'to_date', 'work_date')}}
    out = []
    try:
        extra = [(a, b) for a, b in (EXTRA[item.item_type](db, item, item.after_data or {}) if item.item_type in EXTRA else []) if b not in (None, '')]
    except (ValueError, LookupError, TypeError, AttributeError):
        extra = []                               # an old request may point at something since removed; its own fields still show
    skip = HIDDEN | SAID.get(item.item_type, set())
    if item.item_type == 'metadata_record' and isinstance(data.get('values'), dict):
        data = {**{k: v for k, v in data.items() if k != 'values'}, **data['values']}
    if data.get('bill_date'):
        shown['_day'] = str(data['bill_date'])      # the law of that day names its TDS section
    changed = _changes(db, item, shown)
    if changed is not None:
        return [{'label': a, 'value': b} for a, b in changed + extra]
    for key, value in data.items():
        if key in skip or key.startswith('_'):
            continue
        if key == 'custom' and isinstance(value, dict):
            out += [(label(k), str(v)) for k, v in value.items() if v not in (None, '')]
            continue
        words = value_words(db, key, value, shown)
        if words not in (None, '') and not (key == 'rounding_paise' and value == 0) and not (key in ('no_supplier', 'no_vendor') and value is False):
            out.append((label(key), words))
    seen, tidy = set(), []
    for pair in (out + extra if item.item_type in OWN_FIELDS_FIRST else extra + out):
        if pair[0] not in seen or pair[0] in ('On the bank statement', 'In the books'):
            seen.add(pair[0])
            tidy.append(pair)
    return [{'label': a, 'value': b} for a, b in tidy]


CHANGES = {'update_task': 'Task', 'update_project': 'Project', 'update_client': 'Party', 'update_vendor': 'Party'}


def _saved_now(db: Session, item_type: str, ident, key: str):
    row = db.get(getattr(M, CHANGES[item_type]), ident) if type(ident) is int else None
    return getattr(row, key, None) if row is not None else None


def _changes(db: Session, item, shown):
    """An edit reads as what changes: the old value and the new one. Fields that stay the same are left out."""
    if item.item_type not in CHANGES or not isinstance(item.before_data, dict):
        return None
    before, after = item.before_data, item.after_data or {}
    name = record_name(db, CHANGES[item.item_type], after.get('id')) or before.get('title') or before.get('name')
    kind = {'update_task': 'Task', 'update_project': 'Project', 'update_client': 'Client', 'update_vendor': 'Supplier'}[item.item_type]
    out = [(kind, str(name))] if name else []
    if item.item_type == 'update_task' and after.get('project'):
        out.append(('Project', value_words(db, 'project', after['project'], shown) or str(after['project'])))
    for key, value in after.items():
        if key == 'project' and item.item_type == 'update_task' and not before.get('project'):
            continue        # which project the task is in, said above; it is not a change
        if key in HIDDEN or key == 'id' or before.get(key) == value or (value in (None, '', [], {}) and before.get(key) in (None, '', [], {})):
            continue
        if key == 'custom' and isinstance(value, dict):
            old = before.get('custom') or {}
            out += [(label(k), f'{old.get(k) or "empty"} → {v or "empty"}') for k, v in value.items() if old.get(k) != v]
            continue
        was = before.get(key)
        if key not in before and item.status in ('pending', 'returned'):
            was = _saved_now(db, item.item_type, after.get('id'), key)      # sent before this field was kept with the request
            if was == value:
                continue
        old, new = value_words(db, key, was, {}), value_words(db, key, value, shown)
        if key in before or new is not None:
            if old != new:
                out.append((label(key), f'{old or "empty"} → {new or "empty"}'))
    return out


# ------------------------------------------------------------------ one line for a whole request

MAIN = ('Client', 'Supplier', 'Paid to', 'New supplier', 'Person', 'Team lead', 'Name', 'Company', 'Task', 'Title', 'Holiday', 'Setting', 'Month', 'Bank account',
        'Record', 'On the bank statement')
NAMED = {'finance_recurring_entry': 'Title', 'finance_asset_register': 'Name', 'finance_asset_depreciate': 'Month', 'finance_asset_dispose': 'Asset', 'finance_account_budget': 'Account'}   # what tells two of a kind apart
NUMBER = ('Quote number', 'Invoice number', 'Order number', 'Credit note number', 'Reference')
MONEY = ('Bill total', 'Total', 'Amount', 'Budget', 'Salary a month', 'Amount before GST')


def line_sums(item) -> tuple[int, int]:
    """The lines of a quote, invoice or bill added up: (value before GST, GST), with the same paise the books will post."""
    from .direct_bills import bill_line_tax
    from .number_input import gst_amounts
    from .quantity import line_value, parse_quantity
    d, value, tax = item.after_data or {}, 0, 0
    for x in d['lines']:
        base = x.get('amount_paise') if type(x.get('amount_paise')) is int else line_value(
            parse_quantity(x.get('quantity', 1), 'Quantity'), x['rate_paise'], x.get('discount_bps'), x.get('list_rate_paise'))
        bps = x.get('tax_rate_bps') or 0
        value += base
        tax += bill_line_tax(base, bps) if item.item_type == 'finance_direct_bill' else sum(gst_amounts(base, bps, inter=d.get('supply_type') == 'inter'))
    return value, tax


def line_total(item) -> int | None:
    lines = (item.after_data or {}).get('lines')
    if item.item_type not in ('sales_quote', 'sales_invoice', 'finance_direct_bill') or not isinstance(lines, list):
        return None
    try:
        total = sum(line_sums(item))
        if item.item_type == 'sales_invoice':
            from .sales_invoices import round_nearest_rupee_paise
            return round_nearest_rupee_paise(total)[0]
        return total
    except Exception:
        return None


def year_budget(db: Session, items, said: dict) -> str | None:
    """Twelve monthly budgets sent together are one yearly budget, so the request reads as one, with the year's total."""
    if len(items) < 2 or any(i.item_type != 'finance_account_budget' for i in items):
        return None
    data = [i.after_data or {} for i in items]
    years = {d.get('fiscal_year') for d in data}
    total = sum(d['budget_paise'] for d in data if type(d.get('budget_paise')) is int)
    accounts = {d.get('account_id') for d in data}
    names = {f['label']: f['value'] for f in said}
    what = names.get('Account') if len(accounts) == 1 else f'{len(accounts)} accounts'
    year = f'{next(iter(years))} · ' if len(years) == 1 else ''
    return f'Yearly budget · {what} · {year}{inr(total)} for {len({d.get("year_month") for d in data})} months'


def headline(db: Session, item, lines: list[dict]) -> str:
    """'Client quote · Fictional Client · QT/26-27/001 · ₹7,40,000'"""
    said = {f['label']: f['value'] for f in lines}
    parts = [item_title(item.item_type, item.after_data)]
    named = said.get(NAMED.get(item.item_type, ''))
    if named:
        parts.append(named)
    main = next((said[k].split(' → ')[-1] for k in MAIN if said.get(k)), None)
    if main and main != named:
        parts.append(main)
    number = next((said[k] for k in NUMBER if said.get(k)), None)
    if number and number != main:
        parts.append(number)
    total = line_total(item)
    money = inr(total) if total else next((said[k] for k in MONEY if said.get(k)), None)
    if money:
        parts.append(money)
    elif said.get('From') and re.match(r'\d', said['From']):
        parts.append(said['From'] + (f' to {said["To"]}' if said.get('To') and said['To'] != said['From'] else ''))
    project = said.get('Project')
    if project and project != main and len(parts) < 5:
        parts.append(project)
    return ' · '.join(p[:80] for p in parts)


def request_words(db: Session, ticket, items) -> dict:
    """What a list shows for a request: what it is, who asked, and when. Reads saved facts only."""
    live = [i for i in items if i.status != 'rejected'] or list(items)
    if not live:
        return {'headline': 'New information to sort', 'requested_by': person_name(db, ticket.submitter_id)}
    said = facts(db, live[0])
    year = year_budget(db, live, said)
    if year:
        return {'headline': year, 'requested_by': person_name(db, ticket.submitter_id)}
    first = headline(db, live[0], said)
    more = len(live) - 1
    return {'headline': first + (f' and {more} more' if more else ''), 'requested_by': person_name(db, ticket.submitter_id)}
