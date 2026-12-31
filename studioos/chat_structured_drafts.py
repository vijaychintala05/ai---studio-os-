"""Allowlisted chat drafts using the same input models as the manual forms."""
import re
from importlib import import_module
from typing import Optional

from pydantic import BaseModel, Field, ValidationError

from .chat_query import enabled
from .people_rules import LEAVE_REQUEST_TYPE
from .project_membership import TYPE as MEMBERSHIP
from .security import FINANCE_WRITE
from .ticket_intelligence import SPLIT_LIMIT_PAISE

# The assistant selects a named operation. Ticket kinds, validators and request keys are server-owned.
OPERATIONS = {
    'request_own_leave': {'create': ('people_routes', 'LeaveAsk', LEAVE_REQUEST_TYPE)},
    'record_client_receipt': {'create': ('sales_routes', 'SalesReceiptIn', 'sales_receipt')},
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
    'admin_ops_and_schema': {
        'create_record_type': (None, None, 'metadata_type'),
        'create_dashboard': (__name__, 'DashboardCreateChatIn', 'metadata_dashboard'),
    },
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
        'open_account': ('books_routes', 'OpenAccountIn', 'finance_open_account'),
        'change_account': ('books_routes', 'UpdateAccountIn', 'finance_update_account'),
        'merge_accounts': ('books_routes', 'MergeAccountsIn', 'finance_merge_accounts'),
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
    'timer_and_work_propose': {
        'transition': (None, None, 'work_transition'),
        # What the person says about a project or a task, kept as a note, a comment or a new task.
        'project_note': (__name__, 'ProjectNoteChatIn', 'site_update'),
        'task_comment': (__name__, 'TaskCommentChatIn', 'task_comment'),
        'create_task': (__name__, 'TaskCreateChatIn', 'create_task'),
        'update_task': (__name__, 'TaskUpdateChatIn', 'update_task'),
    },
    # Its own small form, so its fields are not sent with every task request (the request to the AI has a size limit).
    'report_snag': {'create': ('snag_draft', 'SnagChatIn', 'sitework_snag')},
    'project_and_work_manage': {
        'add_stage': (None, None, 'work_stage'),
        'add_dependency': (None, None, 'work_link'),
        'apply_template': (None, None, 'work_apply_template'),
        'set_budget': (None, None, 'budget_set'),
        'publish_workflow': (__name__, 'WorkflowPublishChatIn', 'work_workflow_publish'),
        'retire_workflow': (__name__, 'WorkflowRetireChatIn', 'work_workflow_retire'),
        # New or changed contacts and projects (the older chat reaches these through its own intents).
        'create_client': (__name__, 'ClientCreateChatIn', 'create_client'),
        'update_client': (__name__, 'ClientUpdateChatIn', 'update_client'),
        'create_vendor': (__name__, 'VendorCreateChatIn', 'create_vendor'),
        'update_vendor': (__name__, 'VendorUpdateChatIn', 'update_vendor'),
        'create_project': (__name__, 'ProjectCreateChatIn', 'create_project'),
        'update_project': (__name__, 'ProjectUpdateChatIn', 'update_project'),
    },
    # People tab: the same three drafts the screen makes (people_routes ask_leave / cancel_leave / fix_attendance).
    'people_leave_draft': {
        'request_leave': (__name__, 'LeaveRequestChatIn', 'people_leave_request'),
        'cancel_leave': (__name__, 'LeaveCancelChatIn', 'leave_cancel'),
        'fix_attendance': (__name__, 'AttendanceFixChatIn', 'people_attendance_fix'),
    },
    'viewspecs_and_dashboards': {
        'create_view': (__name__, 'ViewCreateChatIn', 'view_create'),
        'change_view': (None, None, 'view_change'),
        'restore_view': (None, None, 'view_rollback'),
        'create_report': (None, None, 'metadata_report'),
    },
}
# Offered only to the agent (STUDIOOS_AGENT_DRAFTS). The older chat path has its own wording for notes and tasks, and
# its prompt is already close to the request size limit (ai_usage.reserve), so it does not list these.
AGENT_ONLY = {'people_leave_draft': frozenset(OPERATIONS['people_leave_draft']),
              'request_own_leave': frozenset({'create'}), 'record_client_receipt': frozenset({'create'}),
              'timer_and_work_propose': frozenset({'project_note', 'task_comment', 'create_task', 'update_task'}),
              'report_snag': frozenset({'create'}),
              'project_and_work_manage': frozenset({'create_client', 'update_client', 'create_vendor', 'update_vendor',
                                                    'create_project', 'update_project'})}
# How open_form names a form to the agent when the action table's label does not say what the agent may draft there.
AGENT_LABELS = {
    'project_and_work_manage': ('New or changed suppliers (vendors), clients and projects; project stages, budgets '
                                'and workflows'),
    'timer_and_work_propose': 'Project notes, task comments, new tasks (personal ones too), task changes (progress, status, due date)',
    'report_snag': 'Something wrong on site that has to be fixed',
}
# Kinds whose chat fields are already the ticket's own field names: empty values are dropped so an update changes
# only what the person said.
CONTACT_AND_PROJECT_KINDS = frozenset({'create_client', 'update_client', 'create_vendor', 'update_vendor',
                                       'create_project', 'update_project', 'update_task'})
ADDITIONAL_ROLES = {'books_ledger_draft': FINANCE_WRITE}
IDEMPOTENT = {'sales_receipt', 'sales_advance', 'sales_allocate_advance', 'finance_transfer', 'finance_manual_journal',
              'finance_direct_bill_payment', 'finance_payment'}
TICKET_KINDS = frozenset(entry[2] for variants in OPERATIONS.values() for entry in variants.values())


def _model(module, name):
    return getattr(import_module(module if module == __name__ else f'.{module}', __package__), name)


CHART_KINDS = frozenset({'finance_open_account', 'finance_update_account', 'finance_merge_accounts'})


def _hidden_fields(kind):
    if kind == LEAVE_REQUEST_TYPE:
        return {'user_id'}
    if kind == 'finance_expense':
        return {'request_key', 'site_expense', 'receipt_id', 'receipt_ids', 'receipt_intake_id'}
    if kind == 'finance_direct_bill':
        return {'attachment_id', 'receipt_ids'}
    if kind in CHART_KINDS:        # account numbers are never typed into a chat
        return {'request_key', 'idempotency_key', 'masked_identifier', 'kind'}
    return set()


def _allowed(kind):
    from .tickets import ALLOWED_FIELDS

    return ALLOWED_FIELDS[kind]


def _operations_for(key):
    choices = OPERATIONS[key]
    if key == 'people_leave_draft':
        return {name: schema for name, schema in choices.items() if name != 'request_leave'}
    return choices


def available_for(key, user):
    required = ADDITIONAL_ROLES.get(key)
    return required is None or (user is not None and user.role in required)


# Forms a role outside the action table may still draft, because its screens already allow it (and nothing else there).
SCREEN_ALSO = {'timer_and_work_propose': frozenset({'create_task'}),
               'project_and_work_manage': frozenset({'create_client', 'create_vendor'})}
SCREEN_ALSO_LABELS = {'timer_and_work_propose': 'A task of their own, in no project',
                      'project_and_work_manage': 'A new supplier (vendor) or client'}


def kind_allowed(kind, user, data=None):
    """The same rules authorize_intent uses (roles), so a form is offered only to people who may propose it. ``data`` is the
    drafted task, when known: more roles may draft a task of their own than a project task."""
    from .roles import INTENT_RULES, PERSONAL_TASK_ROLES
    from .task_panel import is_personal_task_data

    if kind == 'create_task' and user is not None and user.role in PERSONAL_TASK_ROLES \
            and (data is None or is_personal_task_data(data)):
        return True
    rule = INTENT_RULES.get(kind)
    return rule is None or (user is not None and user.role in rule[0])


def operation_kind(key, fields):
    """The ticket kind the named (or default) operation of ``key`` would draft, or None for an unknown operation."""
    choices = OPERATIONS.get(key) or {}
    operation = (fields or {}).get('operation', next(iter(choices), None))
    entry = choices.get(operation) if isinstance(operation, str) else None
    return entry[2] if entry else None


def schemas(key, user, field_schema, *, agent=False):
    if not enabled() or key not in OPERATIONS or not available_for(key, user):
        return None
    options = {}
    for operation, (module, name, kind) in _operations_for(key).items():
        if not kind_allowed(kind, user) or (not agent and operation in AGENT_ONLY.get(key, ())):
            continue
        fields = (field_schema(_model(module, name)) if module else
                  [{'name': field, 'type': 'value', 'required': False} for field in sorted(_allowed(kind))])
        fields = [field for field in fields if field['name'] not in _hidden_fields(kind)]
        if kind == 'sales_accept_quote':
            fields.append({'name': 'quote_id', 'type': 'int', 'required': True})
        options[operation] = fields
    return options


def _ask_for(errors) -> str:
    """Ask for missing or unclear details instead of refusing the draft."""
    def names(rows):
        return ', '.join(dict.fromkeys(str(row['loc'][0]).replace('_', ' ') for row in rows if row['loc']))
    missing = [row for row in errors if row.get('type') == 'missing']
    unclear = [row for row in errors if row.get('type') != 'missing']
    asks = []
    if missing:
        asks.append(f'To draft this I still need: {names(missing)}. What are they?')
    if unclear:
        asks.append(f'These details do not look right: {names(unclear)}. What should they be?')
    return ' '.join(asks) + ' Nothing was saved.'


def _typed(field: str, value):
    """Older forms declare no field types, so a model may send a number or a yes/no as text. Ids, paise and basis
    points become numbers and "true"/"false" become yes/no; anything else is left for the form's own checks."""
    if not isinstance(value, str):
        return value
    if value in ('true', 'false'):
        return value == 'true'
    if field.endswith(('_id', '_paise', '_bps')) and value.isascii() and value.isdigit():
        return int(value)
    return value


def prepare(key, fields, source_id, *, agent=False):
    """Build a validated proposal payload without writes or provider calls."""
    choices = _operations_for(key)
    if not agent:
        choices = {op: entry for op, entry in choices.items() if op not in AGENT_ONLY.get(key, ())}
    if not choices:
        raise ValueError('This form is available in Ask Sensy.')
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
            raise ValueError(_ask_for(error.errors())) from None
    else:
        if set(supplied) - _allowed(kind):
            raise ValueError('Some details do not belong to this action. Check the details and try again.')
        payload = {field: _typed(field, value) for field, value in supplied.items()}
    if kind == LEAVE_REQUEST_TYPE:
        payload = {field: value for field, value in payload.items() if value is not None}
    if kind == MEMBERSHIP:
        payload['change'] = 'assign' if operation == 'assign_member' else 'remove'
    if kind == 'finance_direct_bill':
        payload.pop('receipt_ids', None)
    if kind in CHART_KINDS:        # only what was said: a blank here must not wipe a saved value
        if payload.get('account_type') == 'bank':
            raise ValueError('Bank and card accounts are added on the Books screen. Nothing was saved.')
        payload = {k: v for k, v in payload.items() if k in supplied and v is not None}
    if kind == 'sales_invoice' and not payload.get('expense_ids'):
        payload.pop('expense_ids', None)
    if quote_id is not None:
        payload['quote_id'] = quote_id
    if kind == 'work_workflow_publish':
        from .security import ROLES
        from .work_rules_core import validate_workflow_definition
        validate_workflow_definition(payload['definition'], ROLES)
    if kind == 'view_create':
        payload = _compile_view_create_payload(payload, source_id)
    if kind in ('site_update', 'task_comment', 'create_task'):
        payload = _work_note_payload(kind, payload)
    if kind in CONTACT_AND_PROJECT_KINDS:
        payload = {k: (v.strip() if isinstance(v, str) else v) for k, v in payload.items()}
        payload = {k: v for k, v in payload.items() if v is not None and v != ''}
        from .ticket_intelligence import clean_phone
        for field in ('phone', 'client_phone'):
            if field in payload:
                try:
                    clean_phone(payload[field])
                except ValueError:
                    raise ValueError('That phone number does not look right: an Indian mobile number has 10 digits '
                                     'and starts with 6, 7, 8 or 9. What is the number?') from None
        if kind.startswith('update_') and set(payload) == {'id'}:
            raise ValueError('What should change? Nothing was saved.')
    if kind == 'leave_cancel':
        payload = {'leave_id': payload['leave_id'], 'source': 'leave_requests'}      # what the screen sends
    if kind in ('people_leave_request', 'people_attendance_fix'):
        payload = {k: (v.strip() if isinstance(v, str) else v) for k, v in payload.items() if v not in (None, '')}
    if kind in IDEMPOTENT:
        payload['idempotency_key'] = f'chat-draft:{source_id}'
    if kind == 'finance_expense':
        payload['request_key'] = f'chat-draft:{source_id}'
    return kind, payload, [], 'Draft ready for review. Nothing has been posted.'



class ProjectNoteChatIn(BaseModel):
    """A fact about a project that fits no other form, such as a client's preference or a decision on site."""
    project_id: int = Field(gt=0)
    note: str = Field(min_length=2, max_length=2000)
    date: str | None = Field(default=None, min_length=10, max_length=10)


class TaskCommentChatIn(BaseModel):
    task_id: int = Field(gt=0)
    project_id: int = Field(gt=0)
    note: str = Field(min_length=1, max_length=1000)


class LeaveRequestChatIn(BaseModel):
    """Ask for leave. Leave out user_id to ask for yourself; a manager may ask for someone else."""
    leave_type: str = Field(min_length=2, max_length=40)
    from_date: str = Field(min_length=10, max_length=10)
    to_date: str = Field(min_length=10, max_length=10)
    reason: str | None = Field(default=None, max_length=300)
    half_day: str | None = Field(default=None, max_length=20)
    user_id: int | None = Field(default=None, gt=0)


class LeaveCancelChatIn(BaseModel):
    leave_id: int = Field(gt=0)


class AttendanceFixChatIn(BaseModel):
    date: str = Field(min_length=10, max_length=10)
    status: str = Field(min_length=3, max_length=30)
    note: str | None = Field(default=None, max_length=300)
    user_id: int | None = Field(default=None, gt=0)


class TaskCreateChatIn(BaseModel):
    """A new task: in a project, or ``personal`` (the person's own, in no project)."""
    project_id: int | None = Field(default=None, gt=0)
    personal: bool | None = None
    title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    due_date: str | None = Field(default=None, min_length=10, max_length=10)
    subtasks: list[str] | None = Field(default=None, max_length=30)
    checklist: list[str] | None = Field(default=None, max_length=50)
    repeat: str | None = Field(default=None, max_length=12)     # daily, weekly, biweekly, monthly or quarterly
    assignee: str | None = Field(default=None, max_length=120)
    priority: str | None = Field(default=None, max_length=20)


def _work_note_payload(kind, payload):
    """Turn the chat fields into the ticket's own field names (tickets.ALLOWED_FIELDS), dropping empty ones."""
    clean = {k: (v.strip() if isinstance(v, str) else v) for k, v in payload.items() if v is not None}
    project = clean.pop('project_id', None)
    if kind == 'create_task':
        repeat = clean.pop('repeat', '').lower()
        if repeat:
            from .task_panel import RECURRENCE_FREQUENCIES
            if repeat not in RECURRENCE_FREQUENCIES:
                raise ValueError('How often should it repeat: ' + ', '.join(RECURRENCE_FREQUENCIES) + '? Nothing was saved.')
            clean['recurrence'] = {'frequency': repeat}
        if clean.pop('personal', False):
            return {'project': None, 'task_type': 'personal', **{k: v for k, v in clean.items() if v != ''}}
        if project is None:
            raise ValueError('Which project is this task for? For a task in no project, send personal as true. Nothing was saved.')
    if kind == 'task_comment':
        return {'id': clean['task_id'], 'project': project, 'note': clean['note']}
    return {'project': project, **{k: v for k, v in clean.items() if v != ''}}


class ClientCreateChatIn(BaseModel):
    """A new client. Only the name is needed; the rest can be added now or later."""
    name: str = Field(min_length=2, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=200)
    trade: Optional[str] = Field(default=None, max_length=120)
    gstin: Optional[str] = Field(default=None, max_length=20)
    pan: Optional[str] = Field(default=None, max_length=12)
    gst_treatment: Optional[str] = Field(default=None, max_length=40)
    state_code: Optional[str] = Field(default=None, max_length=2)
    billing_address: Optional[str] = Field(default=None, max_length=1000)
    shipping_address: Optional[str] = Field(default=None, max_length=1000)
    payment_terms_days: Optional[int] = Field(default=None, ge=0, le=365)


class VendorCreateChatIn(ClientCreateChatIn):
    """A new supplier (vendor). ``trade`` is what they supply or do, such as false ceiling or plywood."""
    default_tds_section: Optional[str] = Field(default=None, max_length=16)
    bank_account_name: Optional[str] = Field(default=None, max_length=200)
    bank_ifsc: Optional[str] = Field(default=None, max_length=11)


class ClientUpdateChatIn(ClientCreateChatIn):
    """A change to an existing client: its number from the parties table and only the details that change."""
    id: int = Field(gt=0)
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)


class VendorUpdateChatIn(VendorCreateChatIn):
    id: int = Field(gt=0)
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)


class ProjectCreateChatIn(BaseModel):
    """A new project. ``client`` is the client's name; StudioOS links an existing client of that name."""
    name: str = Field(min_length=2, max_length=200)
    client: Optional[str] = Field(default=None, max_length=200)
    client_id: Optional[int] = Field(default=None, gt=0)
    client_phone: Optional[str] = Field(default=None, max_length=40)
    location: Optional[str] = Field(default=None, max_length=300)
    stage: Optional[str] = Field(default=None, max_length=60)
    service_type: Optional[str] = Field(default=None, max_length=60)
    company_id: Optional[int] = Field(default=None, gt=0)
    amount_paise: Optional[int] = Field(default=None, ge=0)
    start_date: Optional[str] = Field(default=None, min_length=10, max_length=10)
    end_date: Optional[str] = Field(default=None, min_length=10, max_length=10)
    project_type: Optional[str] = Field(default=None, max_length=60)
    manager: Optional[str] = Field(default=None, max_length=150)
    description: Optional[str] = Field(default=None, max_length=2000)


class ProjectUpdateChatIn(ProjectCreateChatIn):
    """A change to an existing project: its number from the projects table and only the details that change."""
    id: int = Field(gt=0)
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)


class TaskUpdateChatIn(BaseModel):
    """A change to an existing task: its number from the tasks table and only what changes."""
    id: int = Field(gt=0)
    title: Optional[str] = Field(default=None, min_length=2, max_length=200)
    subtasks: list[str] | None = Field(default=None, max_length=30)
    assignee: Optional[str] = Field(default=None, max_length=120)
    due_date: Optional[str] = Field(default=None, min_length=10, max_length=10)
    progress: Optional[int] = Field(default=None, ge=0, le=100)
    status: Optional[str] = Field(default=None, max_length=40)
    priority: Optional[str] = Field(default=None, max_length=20)
    description: Optional[str] = Field(default=None, max_length=2000)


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


class WorkflowPublishChatIn(BaseModel):
    key: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=2, max_length=120)
    applies_to: dict
    definition: dict


class WorkflowRetireChatIn(BaseModel):
    key: str = Field(min_length=2, max_length=60)


class DashboardCreateChatIn(BaseModel):
    key: str = Field(min_length=2, max_length=60)
    title: str = Field(min_length=2, max_length=120)
    roles: list[str] = Field(min_length=1)
    tiles: list[dict] = Field(min_length=1)


class ViewCreateChatIn(BaseModel):
    scope: str = Field(default='user', min_length=4, max_length=10)
    spec: dict | None = None
    name: str | None = Field(default=None, min_length=2, max_length=80)
    record_type: str | None = Field(default=None, min_length=2, max_length=80)
    fields: list[str] | None = None
    look: str = Field(default='table', min_length=4, max_length=20)
    filters: list[dict] | None = None
    group_field: str | None = None
    date_field: str | None = None


def _view_suffix(source_id) -> str:
    """The end of a view id. A stable message id ("m" and digits, AI Chat V2) keeps 24 characters so the whole id
    survives; any other id (the old chat's random ids) keeps the last 6 characters as it always did.
    5+28+1+24 fits the 60-character spec id limit."""
    text = str(source_id)
    return text[-24:] if re.fullmatch(r'm\d+', text) else text[-6:]


def _compile_view_create_payload(payload, source_id):
    scope = payload.get('scope') or 'user'
    if scope not in ('user', 'system'):
        raise ValueError('View scope must be user (just for me) or system (for everyone).')
    if payload.get('spec'):
        return {'spec': payload['spec'], 'scope': scope}
    name = (payload.get('name') or '').strip()
    record_type = (payload.get('record_type') or '').strip()
    fields = [f.strip() for f in (payload.get('fields') or []) if isinstance(f, str) and f.strip()]
    look = (payload.get('look') or 'table').strip().lower()
    if not name or not record_type or not fields:
        raise ValueError('Provide a view name, record_type, and at least one field to show.')
    if look not in ('table', 'board', 'calendar'):
        raise ValueError('View look must be table, board, or calendar.')
    import re as _re
    slug = _re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')[:28] or 'view'
    item = {'record_type': record_type, 'fields': [{'field': f} for f in fields]}
    filters = payload.get('filters') or []
    if filters:
        item['filter'] = {'and': filters}
    spec = {
        'spec_version': 1,
        'id': f'chat.{slug}.{_view_suffix(source_id)}',
        'name': name[:80],
        'primitive': look,
        'source': {'items': [item]},
        'actions': ['open'],
    }
    if look == 'board':
        col = payload.get('group_field') or next((f for f in fields if 'status' in f or 'stage' in f), None)
        if not col:
            raise ValueError('A board view needs a status or stage field.')
        spec['group'] = {'columns': {'field': col}}
    elif look == 'calendar':
        col = payload.get('date_field') or next((f for f in fields if 'date' in f or 'due' in f), None)
        if not col:
            raise ValueError('A calendar view needs a date field.')
        spec['layout'] = {'date_field': col}
    return {'spec': spec, 'scope': scope}
