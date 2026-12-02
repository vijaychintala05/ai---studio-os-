"""Allowlisted chat drafts using the same input models as the manual forms."""
from importlib import import_module

from pydantic import BaseModel, Field, ValidationError

from .chat_query import enabled
from .project_membership import TYPE as MEMBERSHIP
from .security import FINANCE_WRITE
from .ticket_intelligence import SPLIT_LIMIT_PAISE

# The assistant selects a named operation. Ticket kinds, validators and request keys are server-owned.
OPERATIONS = {
    'supplier_bill_draft': {'create': ('books_routes', 'DirectBillIn', 'finance_direct_bill')},
    'bill_payment_draft': {
        'supplier_bill': (__name__, 'BillPaymentChatIn', 'finance_direct_bill_payment'),
        'purchase_order_bill': (__name__, 'BillPaymentChatIn', 'finance_payment'),
    },
    'costs_and_payments': {'record_cost': (None, None, 'finance_expense')},
    'project_members_admin': {
        'assign_member': (__name__, 'ProjectMemberChatIn', MEMBERSHIP),
        'remove_member': (__name__, 'ProjectMemberChatIn', MEMBERSHIP),
    },
    'admin_ops_and_schema': {'create_record_type': (None, None, 'metadata_type')},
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
IDEMPOTENT = {'sales_advance', 'sales_allocate_advance', 'finance_transfer', 'finance_manual_journal',
              'finance_direct_bill_payment', 'finance_payment'}
TICKET_KINDS = frozenset(entry[2] for variants in OPERATIONS.values() for entry in variants.values())


def _model(module, name):
    return getattr(import_module(module if module == __name__ else f'.{module}', __package__), name)


def _hidden_fields(kind):
    if kind == 'finance_expense':
        return {'request_key', 'site_expense', 'receipt_id', 'receipt_ids', 'receipt_intake_id'}
    if kind == 'finance_direct_bill':
        return {'attachment_id', 'receipt_ids'}
    return set()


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
        fields = [field for field in fields if field['name'] not in _hidden_fields(kind)]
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
    if _hidden_fields(kind) & supplied.keys():
        raise ValueError('Use the form fields shown in chat. Attach any receipt separately.')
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
    if kind == MEMBERSHIP:
        payload['change'] = 'assign' if operation == 'assign_member' else 'remove'
    if kind == 'finance_direct_bill':
        payload.pop('receipt_ids', None)
    if kind == 'sales_invoice' and not payload.get('expense_ids'):
        payload.pop('expense_ids', None)
    if quote_id is not None:
        payload['quote_id'] = quote_id
    if kind in IDEMPOTENT:
        payload['idempotency_key'] = f'chat-draft:{source_id}'
    if kind == 'finance_expense':
        payload['request_key'] = f'chat-draft:{source_id}'
    return kind, payload, [], 'Draft ready for review. Nothing has been posted.'



class ProjectMemberChatIn(BaseModel):
    project_id: int = Field(gt=0)
    user_id: int = Field(gt=0)


class BillPaymentChatIn(BaseModel):
    bill_id: int = Field(gt=0)
    paid_through_id: int = Field(gt=0)
    amount_paise: int = Field(gt=0)
    payment_reference: str = Field(min_length=1, max_length=120)
    payment_date: str = Field(min_length=10, max_length=10)


class SiteExpenseChatIn(BaseModel):
    project_id: int = Field(gt=0)
    title: str = Field(min_length=2, max_length=400)
    amount_paise: int = Field(gt=0, le=SPLIT_LIMIT_PAISE)
    personal_payment: bool
    vendor_id: int | None = Field(default=None, gt=0)
    suggested_vendor_name: str | None = Field(default=None, max_length=200)
    no_vendor: bool = False
    no_vendor_name: str | None = Field(default=None, max_length=120)
    category_id: int | None = Field(default=None, gt=0)
    expense_date: str | None = Field(default=None, max_length=10)


def prepare_site_expense(db, user, fields, source_id):
    from .main import SiteExpenseIn, _site_expense_details, _site_expense_posting

    if set(fields) - set(SiteExpenseChatIn.model_fields):
        raise ValueError('Use the site expense fields and attach any receipt separately.')
    try:
        draft = SiteExpenseChatIn.model_validate(fields, strict=True)
    except ValidationError as error:
        if type(fields.get('amount_paise')) is int and fields['amount_paise'] > SPLIT_LIMIT_PAISE:
            raise ValueError('Site expenses are limited to ₹5,000. Ask accounts to enter larger ones.') from None
        raise ValueError('Enter the project, expense description, amount and who paid.') from None
    rupees, paise = divmod(draft.amount_paise, 100)
    form = SiteExpenseIn(**draft.model_dump(exclude={'amount_paise'}), amount=f'{rupees}.{paise:02d}')
    details = _site_expense_details(db, user, form, f'site-chat:{source_id}')
    posting = _site_expense_posting(db, user, details)
    return 'finance_expense', posting, [], 'Site expense drafted for review.'
