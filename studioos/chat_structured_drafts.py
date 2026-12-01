"""Allowlisted chat drafts using the same input models as the manual forms."""
from importlib import import_module

from pydantic import ValidationError

from .chat_query import enabled
from .security import FINANCE_WRITE

# The assistant selects a named operation. Ticket kinds, validators and request keys are server-owned.
OPERATIONS = {
    'supplier_bill_draft': {'create': ('books_routes', 'DirectBillIn', 'finance_direct_bill')},
    'draft_sales_quote': {
        'create': ('sales_routes', 'QuoteIn', 'sales_quote'),
        'accept': ('sales_routes', 'AcceptQuoteIn', 'sales_accept_quote'),
    },
    'draft_sales_invoice': {'create': ('sales_routes', 'InvoiceIn', 'sales_invoice')},
    'draft_sales_credit_note': {
        'client_credit': ('sales_routes', 'SalesCreditNoteIn', 'sales_credit_note'),
        'vendor_credit': ('sales_routes', 'VendorCreditIn', 'finance_vendor_credit'),
    },
    'draft_sales_advance': {
        'receive': ('sales_routes', 'SalesAdvanceIn', 'sales_advance'),
        'allocate': ('sales_routes', 'SalesAdvanceAllocateIn', 'sales_allocate_advance'),
    },
    'books_journal_or_transfer_draft': {
        'transfer': ('books_routes', 'TransferIn', 'finance_transfer'),
        'journal': ('books_routes', 'ManualJournalIn', 'finance_manual_journal'),
        'budget': ('books_routes', 'AccountBudgetIn', 'finance_account_budget'),
        'recurring_template': ('books_routes', 'RecurringEntryIn', 'finance_recurring_entry'),
    },
    'books_ledger_draft': {'match_bank_line': (None, None, 'finance_reconcile_bank')},
    'cost_payment_review': {
        'reverse_expense': (None, None, 'finance_reverse_expense'),
        'correct_expense': (None, None, 'finance_correct_expense'),
    },
    'portal_staff_actions': {
        'record_conversation': (None, None, 'client_conversation_record'),
        'add_conversation_items': (None, None, 'client_conversation_add_items'),
    },
    'period_and_tax_draft': {
        'tax_settings': ('books_routes', 'TaxSettingIn', 'finance_tax_setting'),
        'lock_period': (None, None, 'period_area_lock'),
        'party_tax_profile': (None, None, 'party_tax_profile'),
    },
    'time_and_status_propose': {
        'log_time': (None, None, 'time_log'),
        'edit_time': (None, None, 'time_edit'),
        'submit_time': (None, None, 'time_submit'),
    },
    'timer_and_work_propose': {'transition': (None, None, 'work_transition')},
    'project_and_work_manage': {
        'add_stage': (None, None, 'work_stage'),
        'add_dependency': (None, None, 'work_link'),
        'apply_template': (None, None, 'work_apply_template'),
        'set_budget': (None, None, 'budget_set'),
    },
    'viewspecs_and_dashboards': {
        'create_view': (None, None, 'view_create'),
        'change_view': (None, None, 'view_change'),
        'restore_view': (None, None, 'view_rollback'),
    },
}
ADDITIONAL_ROLES = {'books_ledger_draft': FINANCE_WRITE}
IDEMPOTENT = {'sales_advance', 'sales_allocate_advance', 'finance_transfer', 'finance_manual_journal'}
TICKET_KINDS = frozenset(entry[2] for variants in OPERATIONS.values() for entry in variants.values())


def _model(module, name):
    return getattr(import_module(f'.{module}', __package__), name)


def _allowed(kind):
    from .tickets import ALLOWED_FIELDS

    return ALLOWED_FIELDS[kind]


def available_for(key, user):
    required = ADDITIONAL_ROLES.get(key)
    return required is None or (user is not None and user.role in required)


def schemas(key, user, field_schema):
    if not enabled() or key not in OPERATIONS or not available_for(key, user):
        return None
    options = {}
    for operation, (module, name, kind) in OPERATIONS[key].items():
        fields = (field_schema(_model(module, name)) if module else
                  [{'name': field, 'type': 'value', 'required': False} for field in sorted(_allowed(kind))])
        if kind == 'finance_direct_bill':
            fields = [field for field in fields if field['name'] not in ('attachment_id', 'receipt_ids')]
        if kind == 'sales_accept_quote':
            fields.append({'name': 'quote_id', 'type': 'int', 'required': True})
        options[operation] = fields
    return options


def prepare(key, fields, source_id):
    """Build a validated proposal payload without writes or provider calls."""
    choices = OPERATIONS[key]
    supplied = dict(fields)
    operation = supplied.pop('operation', next(iter(choices)))
    if not isinstance(operation, str) or operation not in choices:
        raise ValueError('Choose one of these operations: ' + ', '.join(choices) + '.')
    module, name, kind = choices[operation]
    quote_id = supplied.pop('quote_id', None) if kind == 'sales_accept_quote' else None
    if kind == 'sales_accept_quote' and (type(quote_id) is not int or quote_id < 1):
        raise ValueError('Which quotation should be accepted?')
    if kind == 'finance_direct_bill' and {'attachment_id', 'receipt_ids'} & supplied.keys():
        raise ValueError('Attach receipts in the chat composer before drafting the bill.')
    if module:
        model = _model(module, name)
        if set(supplied) - (set(model.model_fields) - {'request_key'}):
            raise ValueError('Some details do not belong to this action. Check the details and try again.')
        try:
            payload = model.model_validate(supplied, strict=True).model_dump(exclude={'request_key'})
        except ValidationError as error:
            names = list(dict.fromkeys(str(item['loc'][0]).replace('_', ' ') for item in error.errors() if item['loc']))
            raise ValueError('Check these details: ' + ', '.join(names) + '.') from None
    else:
        if set(supplied) - _allowed(kind):
            raise ValueError('Some details do not belong to this action. Check the details and try again.')
        payload = supplied
    if kind == 'finance_direct_bill':
        payload.pop('receipt_ids', None)
    if kind == 'sales_invoice' and not payload.get('expense_ids'):
        payload.pop('expense_ids', None)
    if quote_id is not None:
        payload['quote_id'] = quote_id
    if kind in IDEMPOTENT:
        payload['idempotency_key'] = f'chat-draft:{source_id}'
    return kind, payload, [], 'Draft ready for review. Nothing has been posted.'
