"""Conversational layer for the chat (v0.8.0). Standard library only.

Turns ticket drafts into short, natural replies, formats values the way people
read them (rupees, not paise), and turns the AI's follow-up questions into
tap-to-answer choices. It never decides what is saved; it only presents drafts.
"""
from __future__ import annotations
import re

ITEM_TITLES = {
    'work_hub_change': 'Work Hub change',
    'finance_setup': 'Company and bank setup',
    'person_custom_fields': 'Extra person details',
    'staff_salary_set': 'Set a salary',
    'person_profile_set': "Change a person's details", 'person_job_change': "Change a person's job",
    'people_team_create': 'Create team', 'people_states_set': 'States you employ people in', 'people_leave_policy_set': 'Set the leave policy for a year',
    'finance_po': 'Purchase order', 'finance_payment': 'Bill payment', 'finance_reverse_payment': 'Bill payment reversal',
    'finance_bill': 'Supplier bill for a purchase order', 'finance_reverse_bill': 'Supplier bill reversal',
    'finance_enable_inventory': 'Turn stock tracking on', 'finance_goods_receipt': 'Goods received',
    'finance_inventory_bill': 'Supplier bill for goods received', 'finance_material_issue': 'Material issued to site',
    'finance_enable_advances': 'Turn supplier advances on', 'finance_advance': 'Supplier advance',
    'finance_allocate_advance': 'Apply a supplier advance to a bill', 'finance_enable_cash': 'Set up Cash in Hand',
    'finance_open_petty_cash': 'Assign petty cash', 'finance_close_period': 'Close an accounting period',
    'finance_bank_statement_line': 'Bank statement line', 'finance_reconcile_bank': 'Match a bank line to an entry',
    'metadata_document_issue': 'Issue a document', 'metadata_document_revision': 'New version of a document',
    'metadata_document_withdraw': 'Withdraw a document',
    'finance_expense_category': 'Set the default account for an expense category',
    'finance_expense_category_retire': 'Retire an expense category',
    'finance_item': 'Add or change an item on the item and material list',
    'finance_item_retire': 'Retire an item from the item and material list',
    'document_categorize': 'Categorize a file',
    'finance_petty_cash_topup': 'Top up petty cash',
    'finance_reverse_petty_cash_topup': 'Reverse a petty cash top-up',
    'finance_migrate_expenses': 'Move reviewed historical expenses into Books',
    'finance_reverse_expense_migration': 'Reverse a historical expense migration batch',
    'finance_pay_legacy_balance': 'Pay a historical expense balance',
    'finance_reverse_legacy_balance_payment': 'Reverse a historical expense payment',
    'finance_project_company': 'Set the company for site expenses',
    'create_project': 'New project', 'update_project': 'Project change',
    'project_budget_from_invoice': 'Set project budget from invoice',
    'project_controls_update': 'Project & invoice controls',
    'task_controls_update': 'Studio task settings',
    'task_template_create': 'New task template',
    'task_template_delete': 'Remove task template',
    'create_client': 'New client', 'update_client': 'Client change',
    'create_vendor': 'New supplier', 'update_vendor': 'Supplier change',
    'add_project_party': 'Add a project contact', 'remove_project_party': 'Remove a project contact',
    'create_task': 'Task', 'update_task': 'Task update', 'task_comment': 'Task comment',
    'project_member_change': 'Project assignment',
    'record_cost': 'Expense', 'update_cost': 'Expense correction',
    'record_payment': 'Payment', 'site_update': 'Site note',
    'generic_record': 'Note', 'suggest_schema': 'Structure suggestion',
    'propose_data_type': 'New kind of information',
    'finance_opening_balances': 'Opening balances', 'work_variation': 'Scope change price',
    'finance_install_chart': 'Chart of accounts', 'finance_open_account': 'New account',
    'finance_text_entry': 'Entry', 'finance_reverse_text_entry': 'Entry reversal',
    'finance_move_entries': 'Move entries', 'finance_chart_settings': 'Account code rules', 'finance_default_account': 'Default account', 'finance_merge_accounts': 'Merge accounts',
    'finance_expense': 'Expense', 'finance_reverse_expense': 'Expense reversal',
    'finance_correct_expense': 'Correct an expense',
    'finance_direct_bill': 'Supplier bill', 'finance_reverse_direct_bill': 'Supplier bill reversal',
    'finance_direct_bill_payment': 'Bill payment', 'finance_reverse_direct_bill_payment': 'Bill payment reversal',
    'finance_reverse_direct_bill_allocation': 'Undo advance or supplier credit applied to bill',
    'finance_reverse_advance_allocation': 'Undo supplier advance applied to PO bill',
    'finance_reverse_advance': 'Undo supplier advance',
    'finance_transfer': 'Bank or cash transfer', 'finance_reverse_transfer': 'Transfer reversal',
    'finance_manual_journal': 'Manual journal entry', 'finance_reverse_manual_journal': 'Manual journal reversal',
    'finance_bank_rule': 'Bank feed suggestion rule', 'finance_unreconcile_bank': 'Un-match bank statement line', 'finance_bank_match': 'Match bank lines to entries', 'finance_bank_unmatch': 'Undo a bank match', 'finance_bank_line_exclude': 'Set bank lines aside', 'finance_bank_line_restore': 'Put bank lines back', 'finance_bank_period_reconcile': 'Reconcile a bank period', 'finance_bank_period_unreconcile': 'Undo a bank reconciliation', 'finance_deposit': 'Bank receipts together', 'finance_bank_access': 'Who may see a bank', 'finance_tag_define': 'Reporting tag', 'finance_asset_register': 'Register a fixed asset', 'finance_asset_dispose': 'Take an asset off the list', 'finance_asset_depreciate': 'Monthly depreciation', 'finance_tag_assign': 'Mark entries with a tag',
    'finance_attach_document': 'Attach receipt or bill document',
    'sales_quote': 'Client quote', 'sales_accept_quote': 'Accept client quote', 'sales_decline_quote': 'Client declined a quote',
    'sales_invoice': 'Client sales invoice', 'sales_reverse_invoice': 'Sales invoice reversal',
    'sales_receipt': 'Client receipt', 'sales_reverse_receipt': 'Client receipt reversal',
    'sales_advance': 'Client advance / retainer', 'sales_allocate_advance': 'Apply client advance to invoice',
    'sales_reverse_advance_allocation': 'Undo client advance applied to invoice',
    'sales_reverse_advance': 'Undo client retainer',
    'finance_vendor_credit': 'Supplier credit note', 'finance_reverse_vendor_credit': 'Supplier credit reversal',
    'sales_credit_note': 'Client credit note', 'sales_reverse_credit_note': 'Client credit note reversal',
    'finance_tax_setting': 'Company GST and TDS settings',
    'finance_recurring_entry': 'Repeating entry', 'finance_account_budget': 'Monthly account budget',
    'finance_stop_bank_rule': 'Switch off a bank matching rule', 'finance_stop_recurring_entry': 'Stop a repeating entry', 'finance_close_po': 'Cancel or close a purchase order',
    'sales_client_refund': 'Refund to a client', 'sales_reverse_client_refund': 'Undo a client refund',
    'finance_supplier_refund': 'Refund from a supplier', 'finance_reverse_supplier_refund': 'Undo a supplier refund',
    'sales_apply_credit_note': 'Apply a client credit note to an invoice',
    'sales_reverse_credit_note_allocation': 'Undo a credit note applied to an invoice',
    'sales_write_off': 'Write off a bad debt', 'sales_reverse_write_off': 'Undo a bad debt write-off',
    'finance_clear_account_budget': 'Remove a monthly budget',
    'finance_reimburse_staff': 'Staff reimbursement', 'finance_reverse_staff_payment': 'Staff reimbursement reversal',
    # v0.10.0
    'metadata_type': 'New kind of record', 'metadata_type_extend': 'More fields for a kind of record',
    'metadata_relation': 'New kind of link', 'metadata_record': 'Record', 'metadata_record_update': 'Record change',
    'metadata_record_delete': 'Record removal', 'metadata_edge': 'Link', 'metadata_edge_remove': 'Link removal',
    'metadata_view': 'Saved view', 'metadata_workflow': 'Rule', 'metadata_calculation': 'Formula',
    'metadata_document': 'Document template', 'metadata_report': 'Report',
    'metadata_pack_install': 'Business pack', 'metadata_type_adopt': 'Bring a type into the engine',
    # v0.11.0
    'metadata_type_options': 'Who may read or approve a kind of record', 'metadata_alias': 'Another name for something',
    # v0.12.0
    'metadata_dashboard': 'Dashboard', 'metadata_layout': 'Form layout',
    # v0.13.0
    'metadata_type_change': 'Change a kind of record', 'metadata_type_change_undo': 'Undo a change to a kind of record',
    'metadata_pack_upgrade': 'Business pack upgrade',
    # v0.14.0
    'metadata_import': 'Import rows from a file', 'metadata_summary': 'Scheduled summary', 'intake_file_accept': 'Keep a received file',
    # Plain names for every kind of change the Approval rules screen lists (so no raw system name is ever shown).
    'budget_set': 'Set a project budget', 'budget_ack': 'Acknowledge a budget overrun', 'budget_retire': 'Retire a budget',
    'budget_setting': 'Budget alert settings',
    'client_conversation_record': 'Record a client conversation', 'client_conversation_add_items': 'Add points to a client conversation',
    'holiday_add': 'Add a holiday', 'holiday_remove': 'Remove a holiday',
    'leave_record': 'Record leave', 'leave_cancel': 'Cancel leave', 'people_leave_request': 'Ask for leave',
    'people_leave_adjust': 'Adjust a leave balance', 'people_attendance_fix': 'Correct attendance',
    'legacy_money_action': 'Record a historical money entry', 'legal_hold_place': 'Keep a record from being deleted',
    'legal_hold_release': 'Allow a kept record to be deleted', 'party_tax_profile': 'Tax details of a client or supplier',
    'period_area_lock': 'Close a month for one area', 'period_area_reopen': 'Reopen a closed month for one area',
    'rate_set': 'Set an hourly cost rate', 'task_estimate': 'Estimate time for a task',
    'tax_rule_add': 'Add a tax rule', 'tax_rule_retire': 'Retire a tax rule',
    'time_log': 'Log time', 'time_edit': 'Correct a time entry', 'time_submit': 'Submit time entry',
    'time_approve': 'Approve a timesheet', 'time_reject': 'Reject a timesheet', 'time_send_back': 'Send a timesheet back',
    'time_setting': 'Working time setting',
    'view_create': 'New saved view', 'view_change': 'Change a saved view', 'view_rollback': 'Undo a saved view change',
    'view_setting': 'Saved view setting',
    'work_apply_template': 'Apply a task template', 'work_baseline': 'Freeze the plan baseline', 'work_link': 'Link two tasks',
    'work_reschedule': 'Move linked tasks', 'work_import': 'Bring in a task list',
    'work_client_schedule': 'Show or hide the schedule for the client',
    'work_unlink': 'Unlink two tasks', 'work_stage': 'Add a project stage', 'work_task_delete': 'Remove a task',
    'work_task_restore': 'Restore a removed task', 'work_task_structure': 'Move a task to another stage',
    'work_template_publish': 'Publish a work template', 'work_transition': 'Move a task to another status',
    'sitework_setting': 'Switch site work on or off', 'sitework_snag': 'Report a snag', 'sitework_snag_step': 'Move a snag on', 'sitework_snag_edit': 'Change a snag',
    'sitework_checklist': 'Site checklist', 'sitework_check': 'Fill in a site checklist', 'sitework_report': 'Daily site report',
    'sitework_drawing_use': 'Mark a drawing for site use', 'sitework_pin': 'Place a snag on a drawing',
    'sitework_pin_review': 'Check pins on a new revision', 'sitework_lineup': 'Line up two revisions',
    'work_workflow_publish': 'Publish a workflow', 'work_workflow_retire': 'Retire a workflow',
}

FIELD_LABELS = {
    'moves': 'Tasks that move', 'keep_gaps': 'Keep the gaps between tasks', 'rows': 'Tasks to add', 'source': 'From file',
    'shown': 'Client sees the schedule', 'link_type': 'How they are linked', 'lag_days': 'Wait (working days)',
    'link_id': 'Project contact link', 'role': 'Role on the project',
    'client_id': 'Client', 'ar_account_id': 'Receivable account', 'invoice_number': 'Invoice number',
    'invoice_date': 'Invoice date', 'supply_type': 'Supply', 'lines': 'Lines',
    'deposit_account_id': 'Paid into', 'tds_paise': 'TDS', 'receipt_date': 'Received on',
    'project': 'Project', 'name': 'Name', 'client': 'Client', 'client_phone': 'Client phone',
    'location': 'Location', 'start_date': 'Start date', 'amount_paise': 'Amount', 'stage': 'Stage',
    'phone': 'Phone', 'gstin': 'GSTIN', 'trade': 'Trade', 'title': 'What', 'assignee': 'Assignee',
    'due_date': 'Due', 'progress': 'Progress', 'status': 'Status', 'kind': 'Type', 'vendor': 'Supplier',
    'payment_mode': 'Paid by', 'date': 'Date', 'gst_included': 'GST', 'category': 'Category',
    'cost_id': 'For bill', 'note': 'Note', 'record_type': 'Kind', 'data': 'Details', 'idea': 'Idea',
    'id': 'Record', 'vendor_id': 'Supplier', 'no_vendor': 'No supplier', 'suggested_vendor_name': 'New supplier',
    'supplier_id': 'Supplier', 'project_id': 'Project', 'entity_id': 'Company', 'company_id': 'Company',
    'expense_id': 'Original expense', 'before_amount_paise': 'Original amount',
    'paid_through_id': 'Paid through', 'expense_account_id': 'Expense account', 'receipt_id': 'Receipt',
    'personal_payment': 'Paid personally', 'claim_id': 'Staff claim', 'payment_date': 'Payment date',
    'task_type': 'Task type', 'visibility': 'Visibility', 'stage_id': 'Milestone',
    'collaborators': 'Collaborators', 'estimated_minutes': 'Estimated effort', 'priority': 'Priority',
    'description': 'Description', 'subtasks': 'Subtasks', 'checklist': 'Checklist',
    'dependencies': 'Dependencies', 'review_requirement': 'Review requirement', 'reviewer': 'Reviewer',
    'client_reviewer': 'Client approver', 'attachments': 'Attachments', 'links': 'Links',
    'tags': 'Tags', 'recurrence': 'Repeats', 'reminders': 'Reminders', 'type_fields': 'Type details',
    'service_type': 'Service type', 'cost_centre': 'Cost centre', 'contract_value_paise': 'Contract value',
    'contract_status': 'Contract status', 'budget_status': 'Budget status', 'invoice_id': 'Approved invoice',
    'category_id': 'Category', 'receipt_ids': 'Receipts', 'basis': 'Budget basis', 'margin_bps': 'Target margin', 'reason': 'Reason',
}

# Most important fields first; others follow in their own order.
FIELD_ORDER = ['amount_paise', 'vendor', 'client', 'project', 'name', 'title', 'task_type', 'priority',
               'payment_mode', 'date', 'start_date', 'due_date', 'assignee', 'collaborators', 'stage_id',
               'estimated_minutes', 'review_requirement', 'reviewer', 'client_reviewer', 'visibility',
               'tags', 'subtasks', 'checklist', 'type_fields', 'description', 'kind', 'gst_included',
               'category', 'phone', 'client_phone', 'location', 'progress', 'status', 'note', 'gstin',
               'trade', 'cost_id']

PAYMENT_MODES = {'cash': 'Cash', 'upi': 'UPI', 'bank_transfer': 'Bank transfer', 'cheque': 'Cheque', 'card': 'Card'}
KINDS = {'expense': 'Already spent', 'commitment': 'Purchase order'}

BOILERPLATE = ('Draft preview ready. No business record was saved.',
               'Draft updated. No business record changed. Review the ticket preview.')


from .money_format import inr   # the one rupee formatter


def item_title(item_type: str, data=None, default: str = 'Change') -> str:
    """The plain name of a proposed change. One kind undoes a supplier bill, a goods receipt or an issue to site: say which."""
    if item_type == 'finance_reverse_bill' and isinstance(data, dict):
        if data.get('receipt_id'):
            return 'Undo goods received'
        if data.get('issue_id'):
            return 'Undo material issued to site'
    return ITEM_TITLES.get(item_type, default)


def _line_words(line: dict) -> str:
    said = f"{line.get('description') or 'Line'} · {line.get('quantity', 1)} × {inr(line.get('rate_paise') or 0)}"
    rate = line.get('tax_rate_bps')
    return said + (f' · GST {rate / 100:g}%' if type(rate) is int else '')


def format_value(field: str, value) -> str:
    if value is None or value == '':
        return '—'
    if field.endswith('_paise'):
        return inr(value)
    if field == 'gst_included':
        return 'Included' if value is True else 'Not included' if value is False else str(value)
    if field == 'payment_mode':
        return PAYMENT_MODES.get(str(value), str(value).replace('_', ' ').title())
    if field == 'kind':
        return KINDS.get(str(value), str(value))
    if field == 'supply_type':
        return {'intra': 'Within the state', 'inter': 'To another state'}.get(str(value), str(value))
    if field == 'lines' and isinstance(value, list):
        return '; '.join(_line_words(line) for line in value if isinstance(line, dict)) or '—'
    if field in ('date', 'due_date', 'start_date', 'invoice_date', 'receipt_date') and isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        y, m, d = value.split('-')
        months = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
        if 1 <= int(m) <= 12:
            return f'{int(d)} {months[int(m) - 1]} {y}'
    if field == 'progress' and isinstance(value, int):
        return f'{value}%'
    if field == 'estimated_minutes' and isinstance(value, int):
        h, m = divmod(value, 60)
        return f'{h}h {m}m' if h and m else (f'{h}h' if h else f'{m}m')
    if field == 'task_type':
        return str(value).replace('_', ' ').title()
    if field == 'review_requirement':
        return {'none': 'No review required', 'internal': 'Internal review', 'client': 'Client approval',
                'internal_and_client': 'Internal review + Client approval'}.get(str(value), str(value))
    if field == 'visibility':
        return {'private': 'Only me (private)', 'team': 'Whole team', 'project': 'Project team'}.get(str(value), str(value))
    if field == 'tags' and isinstance(value, list):
        return ', '.join(f'#{t}' for t in value if t) or '—'
    if field == 'receipt_ids' and isinstance(value, list):
        return '1 file' if len(value) == 1 else f'{len(value)} files' if value else '—'
    if isinstance(value, list):
        parts = []
        for x in value:
            if isinstance(x, dict):
                parts.append(str(x.get('title') or x.get('text') or x.get('label') or x.get('name') or x.get('when') or x))
            else:
                parts.append(str(x))
        return ', '.join(parts) or '—'
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, dict) and set(value) <= {'frequency', 'interval', 'until'} and value.get('frequency'):
        words = str(value['frequency']).capitalize()
        if (value.get('interval') or 1) > 1:
            words += f", every {value['interval']}"
        return words + (f", until {value['until']}" if value.get('until') else '')
    if isinstance(value, dict):
        return ', '.join(f'{k.replace("_", " ")}: {v}' for k, v in value.items())
    return str(value)


def ordered_fields(after: dict) -> list[str]:
    keys = [k for k in FIELD_ORDER if k in after] + [k for k in after if k not in FIELD_ORDER]
    return [k for k in keys if k != 'id']


def item_line(item: dict) -> str:
    """One-line summary: 'Expense · ₹12,500 · Ravi Electricals · Sharma Residence'."""
    after = item.get('after') or {}
    parts = [ITEM_TITLES.get(item.get('item_type'), 'Draft')]
    if item.get('item_type') in ('finance_expense', 'finance_po'):
        # Books drafts hold record numbers; the line shows the names people know.
        shown = item.get('display_values') or {}
        for key in ('amount_paise', 'note', 'vendor_id', 'no_vendor_name', 'suggested_vendor_name', 'supplier_id', 'project_id', 'paid_through_id'):
            v = after.get(key)
            if v in (None, '') or (key.endswith('_id') and not shown.get(key)):
                continue
            parts.append(str(shown.get(key) or format_value(key, v))[:80])
        return ' · '.join(dict.fromkeys(parts))
    for key in ('amount_paise', 'vendor', 'name', 'title', 'client', 'project', 'payment_mode', 'due_date', 'date'):
        v = after.get(key)
        if v not in (None, '') and len(parts) < 5:
            parts.append(str((item.get('display_values') or {}).get(key) or format_value(key, v)) if key == 'project' else format_value(key, v))
    return ' · '.join(dict.fromkeys(parts))


def draft_summary(items: list[dict], asks: list[dict], new_ids: set | None = None) -> str:
    """``new_ids``: the drafts this message made. Older drafts still open on the card are counted, not claimed as new."""
    pending = [i for i in items if i.get('status') == 'pending']
    if new_ids and 0 < sum(i.get('id') in new_ids for i in pending) < len(pending):
        fresh = [i for i in pending if i.get('id') in new_ids]
        older = len(pending) - len(fresh)
        said = draft_summary(fresh, asks)
        return said + f' {older} earlier {"draft is" if older == 1 else "drafts are"} still open on the same card.'
    if not pending:
        return ''
    if len(pending) == 1:
        # The card right below gives the full line, so the sentence names only the kind and its main detail.
        short = ' · '.join((pending[0].get('line') or item_line(pending[0])).split(' · ')[:2])
        lead = f"I've drafted this: **{short}**."
    else:
        lead = f"I've drafted {len(pending)} items from that. Check each one below."
    blank = [f for i in pending for f in i.get('fields') or [] if f.get('marker') == 'missing' and not f.get('locked')]
    if blank or any(ask.get('field') for ask in asks):
        return lead + ' Open the form to fill in the details, then approve it on the card. Nothing is saved until then.'
    return lead + ' Check it and approve when it looks right. Nothing is saved until then.'


# --------------------------------------------------------------------- questions

KNOWN_QUESTIONS = {
    'gst_included': ('Was GST included in this amount?', 'gst_included',
                     [('GST included', True), ('Not included', False)]),
    'payment_mode': ('How was it paid?', 'payment_mode',
                     [('Cash', 'cash'), ('UPI', 'upi'), ('Bank transfer', 'bank_transfer')]),
    'payment_modes': ('How was it paid?', 'payment_mode',
                      [('Cash', 'cash'), ('UPI', 'upi'), ('Bank transfer', 'bank_transfer')]),
    'kind': ('Is this already spent, or a purchase order?', 'kind',
             [('Already spent', 'expense'), ('Purchase order', 'commitment')]),
    'is_this_a_new_payment': ('This looks like an entry you already have. Is it a new one?', None,
                              [("Yes, it's new", "Yes, this is a new payment."),
                               ("No, it's a duplicate", "No, that's a duplicate. Please don't save it.")]),
}
FREE_TEXT_QUESTIONS = {
    'project': 'Which project is this for?', 'title': 'What is it for?', 'name': 'What should it be called?',
    'amount_paise': 'What is the amount in rupees?', 'vendor': 'Who is the supplier?', 'note': 'What happened on site?',
    'cost_id': 'Which bill or expense is this payment for?', 'idea': 'What would you like to track?',
    'location': 'Where is the site?', 'handover_date': 'When is handover?', 'due_date': 'When is it due?',
    'invoice_number': 'Which invoice is this receipt for?', 'deposit_account': 'Which bank or cash account received it?',
    'reference': 'What is the payment reference (UTR or cheque number)?', 'receipt_date': 'When was it received?',
}


def _target(field, items, allowed):
    for item in items:
        if item.get('status') == 'pending' and field in (allowed.get(item.get('item_type')) or set()):
            return item
    return None


SHARED_ANSWERS = ('date', 'slots.date', 'due_date', 'slots.settlement')


def ask_once(asks):
    """The same one-tap question about several drafts is asked once, and the tap answers all of them."""
    out, seen = [], {}
    for ask in asks:
        if not ask.get('tap') or ask.get('field') not in SHARED_ANSWERS:
            out.append(ask)
            continue
        key = (ask['field'], ask['text'], str(ask['choices']))
        if key in seen:
            seen[key].setdefault('also', []).append(ask['item_id'])
        else:
            seen[key] = ask = {**ask}
            out.append(ask)
    return out


def build_asks(questions, items, allowed_fields, visible_projects=()):
    """Questions -> [{'id','text','field','item_id','choices':[{'label','value'}],'free_text'}]."""
    asks, seen = [], set()
    for q in questions or []:
        q = str(q).strip()
        if not q or q in seen:
            continue
        seen.add(q)
        key = q.casefold().replace(' ', '_')
        if key in KNOWN_QUESTIONS:
            text, field, choices = KNOWN_QUESTIONS[key]
            target = _target(field, items, allowed_fields) if field else None
            if field and target is None:
                continue  # nothing left to answer on any draft
            asks.append({'id': key, 'text': text, 'field': field, 'item_id': target and target.get('id'),
                         'choices': [{'label': l, 'value': v} for l, v in choices], 'free_text': False})
            continue
        # "Sharma Residence or Sharma Showroom?" -> two choices for the project
        options = [o.strip(' ?.') for o in re.split(r',\s*|\s+or\s+', q) if o.strip(' ?.')]
        named = [o for o in options if o.casefold() in {p.casefold() for p in visible_projects}]
        if len(named) >= 2 and len(named) == len(options):
            target = _target('project', items, allowed_fields)
            asks.append({'id': 'project', 'text': 'Which project do you mean?', 'field': 'project' if target else None,
                         'item_id': target and target.get('id'),
                         'choices': [{'label': n, 'value': n} for n in named], 'free_text': False})
            continue
        if key in FREE_TEXT_QUESTIONS or key == 'which_project':
            field = 'project' if key == 'which_project' else key
            target = _target(field, items, allowed_fields)
            text = FREE_TEXT_QUESTIONS.get(key, 'Which project is this for?')
            choices = [{'label': p, 'value': p} for p in visible_projects][:6] if field == 'project' and 0 < len(visible_projects) <= 6 else []
            asks.append({'id': key, 'text': text, 'field': field if target else None, 'item_id': target and target.get('id'),
                         'choices': choices, 'free_text': not choices})
            continue
        if re.fullmatch(r'[a-z0-9_]+', q):  # an internal key the AI used: make it readable
            text = q.replace('_', ' ').capitalize() + '?'
        else:
            text = q
        asks.append({'id': key[:60], 'text': text, 'field': None, 'item_id': None, 'choices': [], 'free_text': True})
    unique, ids = [], set()
    for ask in asks:  # one question per topic; the specific one wins (it came first)
        if ask['id'] in ids or (ask['id'] == 'which_project' and 'project' in ids):
            continue
        ids.add(ask['id']); unique.append(ask)
    return unique


def coerce_answer(field: str, value, allowed: set):
    """Validate a tapped or typed answer for a draft field. Raises ValueError."""
    if field not in allowed:
        raise ValueError('That detail does not apply to this draft')
    if field in ('vendor_id', 'paid_through_id', 'expense_account_id', 'receipt_id', 'project_id') and 'paid_through_id' in allowed:
        if value is None and field in ('vendor_id', 'receipt_id', 'project_id'):
            return None
        if type(value) is not int or value <= 0:
            raise ValueError('Choose an existing record for this field.')
        return value
    if field == 'no_vendor' and 'paid_through_id' in allowed:
        if type(value) is not bool:
            raise ValueError('Choose Yes or No.')
        return value
    if field == 'gst_included':
        if not isinstance(value, bool):
            raise ValueError('GST answer must be included or not included')
        return value
    if field == 'payment_mode':
        if value not in PAYMENT_MODES:
            raise ValueError('Unknown payment method')
        return value
    if field == 'kind':
        if value not in KINDS:
            raise ValueError('Unknown type')
        return value
    if field.endswith('_paise') or field in ('cost_id', 'progress'):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError('A whole positive number is needed')
        return value
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError('Please give a short answer')
    return value.strip()


# --------------------------------------------------------------------- decisions (v0.9.0)

def when_text(moment) -> str:
    """'13 Nov 2026, 2:05 pm' in the studio's time zone (STUDIOOS_TIMEZONE, default India)."""
    import os
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(os.getenv('STUDIOOS_TIMEZONE', 'Asia/Kolkata'))
    except Exception:
        zone = _dt.timezone(_dt.timedelta(hours=5, minutes=30))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    local = moment.astimezone(zone)
    hour = local.hour % 12 or 12
    return f"{local.day} {local.strftime('%b %Y')}, {hour}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"


def describe_changes(old: dict, new: dict, data_labels: dict | None = None, data_display=None) -> list[str]:
    """['Amount: ₹12,500 → ₹12,000', 'Rating: — → 4'] for every value that changed."""
    old, new = dict(old or {}), dict(new or {})
    lines = []
    for key in ordered_fields({**old, **new}):
        if key == 'data':
            continue
        if old.get(key) != new.get(key):
            lines.append(f"{FIELD_LABELS.get(key, key.replace('_', ' ').capitalize())}: "
                         f"{format_value(key, old.get(key))} → {format_value(key, new.get(key))}")
    od, nd = old.get('data') or {}, new.get('data') or {}
    if isinstance(od, dict) and isinstance(nd, dict):
        for key in list(dict.fromkeys([*od, *nd])):
            if od.get(key) != nd.get(key):
                label = (data_labels or {}).get(key) or key.replace('_', ' ').capitalize()
                show = data_display or (lambda k, v: '—' if v in (None, '') else str(v))
                lines.append(f'{label}: {show(key, od.get(key))} → {show(key, nd.get(key))}')
    return lines
