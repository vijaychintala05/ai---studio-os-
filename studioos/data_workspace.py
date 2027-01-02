"""A private, read-only copy of the data one person may see, for the AI to query.

The AI never touches the live database. For each conversation a temporary in-memory SQLite copy is
filled with only the rows and columns the person may see, following the same rules the screens use:

- projects, tasks, site reports, milestones, drawings, RFIs and the bill of quantities: only projects the person is assigned to (``access.visible_project_ids``);
- time entries and leave: everyone's for people-insight roles, otherwise only the person's own; leave is approved leave
  only, from the place of record (``leave_requests``) and the older ``work_leave`` rows that were never cancelled;
- money and rate columns: only for roles that may see rates (``roles.RATE_ROLES``);
- staff names: everyone's for people-insight roles, otherwise only the person's own;
- client and supplier names: only the parties the person may see (``party_access``), never tax identifiers.

Anything not listed in ``TABLES`` does not exist in the copy (deny by default). The copy's connection has
an authorizer that allows only reads of those tables, and a time limit and row limit on every query.
Nothing here writes to the live database.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from types import SimpleNamespace
from dataclasses import dataclass, field

from sqlalchemy import select

from . import access, snag_facts
from .chart_rules import postable_clause
from .attendance_models import CheckIn, CheckInDecision
from .chart_of_accounts import local_today
from .client_portal_models import ClientChatMessage, ClientDecision
from .db import (AccountingEntity, FinanceDirectBill, FinanceDirectBillPayment, FinanceExpense, FinanceExpenseCategory,
                 FinancePurchaseOrder, FinanceReversal, GLAccount, Party, Project, SalesAdvance, SalesCreditNote, SalesInvoice,
                 SalesInvoiceWriteOff, SalesQuote, SalesQuoteAcceptance, SalesReceipt, SiteReport, Task, TaskComment, User,
                 FinanceDirectBillLine, FinanceExpenseLine, FinanceSupplierBill, FinanceSupplierCashPayment, FinanceSupplierPayment,
                 FinanceSupplierRefund, FinanceVendorCredit, SalesClientRefund, SalesInvoiceLine, SalesQuoteLine)
from .party_access import visible_party_ids
from .po_models import PoLine
from .projectchat import ProjectChatMessage
from .sales_quotes import declined
from .roles import (ALL_ROLES, CHAT_ROLES, CONTACT_ROLES, MONEY_READ_ROLES, PEOPLE_INSIGHT_ROLES, PORTAL_STAFF_ROLES, RATE_ROLES,
                    STAFF_WRITE_ROLES)
from .time_models import TimeEntry, WorkHoliday, WorkLeave
from .work_mgmt_models import BoqItem, DrawingRevision, LeaveRequest, ProjectMilestone, ProjectRfi


MAX_ROWS = 200
MAX_RECORD_ROWS = 5000        # rows copied per custom record type
MAX_RESULT_CHARS = 14_000
QUERY_SECONDS = 2.0

# SQLite authorizer action codes (sqlite3 module constants, kept literal so the checks read plainly).
_OK, _DENY = sqlite3.SQLITE_OK, sqlite3.SQLITE_DENY
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE,
}
_DENIED_FUNCTIONS = frozenset({'load_extension'})
_SCHEMA_TABLES = frozenset({'sqlite_master', 'sqlite_schema', 'sqlite_temp_master', 'sqlite_sequence'})


@dataclass(frozen=True)
class Column:
    name: str            # column on the copy, as the AI sees it
    attr: str            # attribute on the source model
    meaning: str         # plain English for the AI and for describe_data
    money: bool = False  # hidden unless the role may see rates or amounts
    values: object = None  # governed values: a function returning ((value, label), ...) read from the taxonomy source
    contact: bool = False  # a phone or e-mail: only roles that see contact details (roles.CONTACT_ROLES)


@dataclass(frozen=True)
class TableSpec:
    name: str
    model: type
    meaning: str
    columns: tuple[Column, ...]
    scope: str           # projects | project_records | own_or_people | leave | people | parties | finance, or a key of READERS
    filters_deleted: bool = True
    roles: tuple = ()    # when set, only these roles get the table at all (money tables)
    facts: object = None  # a function returning sentences derived from the rules in code, never typed here


def _task_statuses():
    from .task_panel import TASK_STATUSES, VALID_STATUSES
    labelled = dict(TASK_STATUSES)
    return tuple(labelled.items()) + tuple((v, v.capitalize()) for v in sorted(VALID_STATUSES - set(labelled)))


def _task_priorities():
    from .work_rules_core import ACCEPTED_PRIORITIES   # the one list, plus the old word 'Urgent' that older tasks hold
    return tuple((p, p) for p in ACCEPTED_PRIORITIES)


def _entry_statuses():
    from .time_rules_core import ENTRY_STATUSES
    return tuple((v, v.capitalize()) for v in ENTRY_STATUSES)


def _leave_kinds():
    from .work_mgmt_routes import LEAVE_KINDS
    return tuple((v, v.capitalize()) for v in LEAVE_KINDS)


def _party_kinds():
    """The stored kinds with the words people use. A supplier is stored as "vendor": without this list the AI looked for
    kind = 'supplier' and found nobody."""
    from .project_links import CLIENT_KINDS, VENDOR_KINDS

    def label(kind):
        if kind in CLIENT_KINDS and kind in VENDOR_KINDS:
            return 'Client and supplier'
        return 'Client' if kind in CLIENT_KINDS else 'Supplier'
    return tuple((kind, label(kind)) for kind in dict.fromkeys(CLIENT_KINDS + VENDOR_KINDS))


def _party_facts():
    from .project_links import CLIENT_KINDS, VENDOR_KINDS
    return [f"A client has one of these kinds: {', '.join(CLIENT_KINDS)}.",
            f"A supplier has one of these kinds: {', '.join(VENDOR_KINDS)}."]


def _plain(name):
    """The stored values of one work list, read from where the screens read them."""
    def values():
        from . import work_mgmt_routes
        return tuple((v, v.replace('_', ' ').capitalize()) for v in getattr(work_mgmt_routes, name))
    return values


def _roles():
    return tuple((v, v.replace('_', ' ').capitalize()) for v in ALL_ROLES)


def _task_facts():
    from .work_rules_core import CLOSED_TASK_STATUSES
    return [f"A task is finished when its status is one of: {', '.join(CLOSED_TASK_STATUSES)}. "
            'Every other status means it is still open.']


class QuoteRow:
    id = entity_id = client_id = project_id = quote_number = version = quote_date = valid_until = total_paise = status = None


class CommentRow:
    id = task_id = project_id = author_name = body = created_at = None


class CheckinRow:
    id = user_id = work_date = tapped_at = late = in_office = day_off = state = None


def _money_table(name, model, meaning, scope, *columns):
    return TableSpec(name, model, meaning, (Column('id', 'id', 'Row number'), *columns), scope, roles=MONEY_READ_ROLES)


TABLES: tuple[TableSpec, ...] = (
    TableSpec('projects', Project,
              'Projects. One row per project the person is assigned to (all projects for finance and manager roles).',
              (Column('id', 'id', 'Project number'), Column('name', 'name', 'Project name'),
               Column('stage', 'stage', 'Current stage'), Column('start_date', 'start_date', 'Start date (YYYY-MM-DD)'),
               Column('end_date', 'end_date', 'Planned end date (YYYY-MM-DD)'), Column('client', 'client', 'Client name'),
               Column('client_phone', 'client_phone', 'Client phone'), Column('location', 'location', 'Where the site is'),
               Column('manager', 'manager', 'Project manager'), Column('project_code', 'project_code', 'Project code'),
               Column('project_type', 'project_type', 'Type of project'), Column('service_type', 'service_type', 'Service given'),
               Column('description', 'description', 'About the project'),
               Column('contract_value_paise', 'contract_value_paise', 'Contract value in paise', money=True)),
              'projects'),
    TableSpec('tasks', Task,
              'Tasks on projects. completed_at is set when a task was finished.',
              (Column('id', 'id', 'Task number'), Column('project_id', 'project_id', 'Project number'),
               Column('title', 'title', 'Task title'), Column('assignee', 'assignee', 'Person it is assigned to (name)'),
               Column('status', 'status', 'Status', values=_task_statuses),
               Column('priority', 'priority', 'Priority', values=_task_priorities),
               Column('progress', 'progress', 'Progress, 0 to 100'),
               Column('due_date', 'due_date', 'Due date (YYYY-MM-DD)'),
               Column('start_date', 'start_date', 'Start date (YYYY-MM-DD)'),
               Column('completed_at', 'completed_at', 'When it was finished (timestamp), blank if not finished'),
               Column('created_at', 'created_at', 'When it was created (timestamp)'),
               Column('description', 'description', 'What the task is about'), Column('room', 'room', 'Room'),
               Column('trade', 'trade', 'Trade'), Column('reviewer', 'reviewer', 'Who checks it'),
               Column('collaborators', 'collaborators', 'Others working on it (list)'),
               Column('checklist', 'checklist', 'Checklist items (list)')),
              'tasks', facts=_task_facts),
    TableSpec('time_entries', TimeEntry,
              'Time people logged: minutes on a task or a general activity, on a date, with a status.',
              (Column('id', 'id', 'Entry number'), Column('user_id', 'user_id', 'Person number (see staff)'),
               Column('task_id', 'task_id', 'Task number, blank for a general activity'),
               Column('activity', 'activity', 'General activity name, if no task'),
               Column('work_date', 'work_date', 'Date worked (YYYY-MM-DD)'),
               Column('minutes', 'minutes', 'Minutes worked'), Column('status', 'status', 'Status', values=_entry_statuses),
               Column('rate_paise_per_hour', 'rate_paise_per_hour', 'Hourly rate in paise (rates only)', money=True),
               Column('cost_paise', 'cost_paise', 'Cost in paise (rates only)', money=True)),
              'own_or_people'),
    TableSpec('work_leave', LeaveRequest,
              'Approved leave, holidays and absence for a person, from start_date to end_date (inclusive). '
              'Requests that are waiting, refused or cancelled are not listed.',
              (Column('id', 'id', 'Leave number. Blank for older leave, which is cancelled on the screen; count with COUNT(*)'),
               Column('user_id', 'user_id', 'Person number (see staff)'),
               Column('start_date', 'from_date', 'First day (YYYY-MM-DD)'),
               Column('end_date', 'to_date', 'Last day (YYYY-MM-DD)'), Column('kind', 'kind', 'Kind of leave', values=_leave_kinds),
               Column('half_day', 'half_day', "'first' or 'second' when only that half of the day is leave, blank for whole days")),
              'leave', filters_deleted=False),
    TableSpec('site_reports', SiteReport,
              'Site progress notes written by site staff, per project, on a report date.',
              (Column('id', 'id', 'Report number'), Column('project_id', 'project_id', 'Project number'),
               Column('report_date', 'report_date', 'Date of the report (YYYY-MM-DD)'),
               Column('created_at', 'created_at', 'When it was saved (timestamp)'),
               Column('note', 'note', 'What was reported')),
              'projects'),
    TableSpec('milestones', ProjectMilestone,
              'Project milestones (the plan in big steps), with their target dates.',
              (Column('id', 'id', 'Milestone number'), Column('project_id', 'project_id', 'Project number'),
               Column('title', 'title', 'Milestone'), Column('phase', 'phase', 'Phase', values=_plain('MILESTONE_PHASES')),
               Column('start_date', 'start_date', 'Start date (YYYY-MM-DD)'),
               Column('target_date', 'target_date', 'Target date (YYYY-MM-DD)'),
               Column('status', 'status', 'Status', values=_plain('MILESTONE_STATUSES')),
               Column('progress_pct', 'progress_pct', 'Progress entered on the milestone, 0 to 100')),
              'project_records'),
    TableSpec('drawings', DrawingRevision,
              'Drawing revisions of projects. Each row is one revision of a drawing number.',
              (Column('id', 'id', 'Row number'), Column('project_id', 'project_id', 'Project number'),
               Column('drawing_no', 'drawing_no', 'Drawing number'), Column('title', 'title', 'Title'),
               Column('discipline', 'discipline', 'Discipline', values=_plain('DRAWING_DISCIPLINES')),
               Column('revision', 'revision', 'Revision, for example R0'),
               Column('status', 'status', 'Status', values=_plain('DRAWING_STATUSES')),
               Column('notes', 'notes', 'Notes')),
              'project_records'),
    TableSpec('rfis', ProjectRfi,
              'Questions to clients or consultants (RFIs) and submittals on projects.',
              (Column('id', 'id', 'Row number'), Column('project_id', 'project_id', 'Project number'),
               Column('rfi_no', 'rfi_no', 'RFI or submittal number'),
               Column('kind', 'kind', 'RFI or submittal', values=_plain('RFI_KINDS')), Column('title', 'title', 'Title'),
               Column('status', 'status', 'Status', values=_plain('RFI_STATUSES')),
               Column('due_date', 'due_date', 'Answer due (YYYY-MM-DD)'), Column('response', 'response', 'The answer given')),
              'project_records'),
    TableSpec('boq_items', BoqItem,
              'Bill of quantities: each item of work on a project with the planned and completed quantity.',
              (Column('id', 'id', 'Row number'), Column('project_id', 'project_id', 'Project number'),
               Column('item_code', 'item_code', 'Item code'), Column('description', 'description', 'Item'),
               Column('unit', 'unit', 'Unit', values=_plain('BOQ_UNITS')), Column('planned_qty', 'planned_qty', 'Planned quantity'),
               Column('completed_qty', 'completed_qty', 'Completed quantity'),
               Column('rate_paise', 'rate_paise', 'Rate for one unit, in paise (rates only)', money=True)),
              'project_records'),
    TableSpec('staff', User,
              'People who use StudioOS: name and role. Only the person themselves for most roles.',
              (Column('id', 'id', 'Person number'), Column('display_name', 'display_name', 'Name'),
               Column('role', 'role', 'Role in StudioOS', values=_roles)),
              'people', filters_deleted=False),
    TableSpec('sales_invoices', SalesInvoice,
              'Client invoices that are posted and not reversed. total_paise is the amount billed, in paise.',
              (Column('id', 'id', 'Invoice number in StudioOS'), Column('client_id', 'client_id', 'Client number (see parties)'),
               Column('project_id', 'project_id', 'Project number'),
               Column('invoice_number', 'invoice_number', 'Invoice number as issued'),
               Column('invoice_date', 'invoice_date', 'Invoice date (YYYY-MM-DD)'),
               Column('due_date', 'due_date', 'Due date (YYYY-MM-DD)'),
               Column('total_paise', 'total_paise', 'Total billed in paise')),
              'finance', roles=MONEY_READ_ROLES),
    TableSpec('sales_receipts', SalesReceipt,
              'Money received from clients against an invoice. Posted and not reversed.',
              (Column('id', 'id', 'Receipt number'), Column('invoice_id', 'invoice_id', 'Invoice number'),
               Column('amount_paise', 'amount_paise', 'Amount received in paise'),
               Column('tds_paise', 'tds_paise', 'TDS deducted by the client, in paise'),
               Column('receipt_date', 'receipt_date', 'Date received (YYYY-MM-DD)'),
               Column('reference', 'reference', 'Payment reference (UTR or cheque number)')),
              'finance', roles=MONEY_READ_ROLES),
    TableSpec('supplier_bills', FinanceDirectBill,
              'Bills received from suppliers that are posted and not reversed. amount_paise is the bill total.',
              (Column('id', 'id', 'Bill number'), Column('supplier_id', 'supplier_id', 'Supplier number (see parties)'),
               Column('invoice_number', 'invoice_number', 'Bill number as the supplier issued it'),
               Column('bill_date', 'bill_date', 'Bill date (YYYY-MM-DD)'),
               Column('due_date', 'due_date', 'Due date (YYYY-MM-DD)'),
               Column('amount_paise', 'amount_paise', 'Bill total in paise'),
               Column('tds_paise', 'tds_paise', 'TDS deducted, in paise')),
              'finance', roles=MONEY_READ_ROLES),
    TableSpec('bill_payments', FinanceDirectBillPayment,
              'Payments made against supplier bills. Posted and not reversed.',
              (Column('id', 'id', 'Payment number'), Column('bill_id', 'bill_id', 'Bill number'),
               Column('amount_paise', 'amount_paise', 'Amount paid in paise'),
               Column('payment_date', 'payment_date', 'Date paid (YYYY-MM-DD)'),
               Column('payment_reference', 'payment_reference', 'Payment reference (UTR or cheque number)')),
              'finance', roles=MONEY_READ_ROLES),
    TableSpec('companies', AccountingEntity,
              'The accounting companies of the firm. entity_id in the tables below is the company number.',
              (Column('id', 'id', 'Company number'), Column('name', 'name', 'Company name')),
              'entities', roles=MONEY_READ_ROLES),
    TableSpec('accounts', GLAccount,
              'Active accounts of each company\'s chart that postings may use. kind is bank, expense, payable and so on. '
              'Use these numbers for paid_through, expense account and similar fields when drafting.',
              (Column('id', 'id', 'Account number'), Column('entity_id', 'entity_id', 'Company number'),
               Column('code', 'code', 'Account code'), Column('name', 'name', 'Account name'),
               Column('kind', 'kind', 'Kind of account')),
              'accounts', roles=MONEY_READ_ROLES),
    TableSpec('expense_categories', FinanceExpenseCategory,
              'Approved expense categories per company, active ones only (retired categories are not listed). '
              'Use these numbers when drafting an expense. expense_account_id is the account it posts to.',
              (Column('id', 'id', 'Category number'), Column('entity_id', 'entity_id', 'Company number'),
               Column('name', 'name', 'Category name'),
               Column('expense_account_id', 'expense_account_id', 'Account number it posts to')),
              'expense_categories', roles=MONEY_READ_ROLES),
    TableSpec('parties', Party,
              'Clients and suppliers the person may see: name and kind. No tax identifiers.',
              (Column('id', 'id', 'Party number'), Column('kind', 'kind', 'What the contact is to the firm', values=_party_kinds),
               Column('name', 'name', 'Name'), Column('phone', 'phone', 'Phone', contact=True),
               Column('email', 'email', 'E-mail', contact=True)),
              'parties', facts=_party_facts),
    _money_table('quotations', QuoteRow, 'Quotations made for clients. status is waiting, accepted, declined or lapsed.', 'quotes',
                 Column('entity_id', 'entity_id', 'Company number'), Column('client_id', 'client_id', 'Client number'),
                 Column('project_id', 'project_id', 'Project number'), Column('quote_number', 'quote_number', 'Quotation number'),
                 Column('version', 'version', 'Version; the highest is the latest'),
                 Column('quote_date', 'quote_date', 'Date (YYYY-MM-DD)'), Column('valid_until', 'valid_until', 'Valid until (YYYY-MM-DD)'),
                 Column('total_paise', 'total_paise', 'Total in paise'), Column('status', 'status', 'Status')),
    _money_table('purchase_orders', FinancePurchaseOrder, 'Purchase orders to suppliers.', 'projects',
                 Column('entity_id', 'entity_id', 'Company number'), Column('supplier_id', 'supplier_id', 'Supplier number (see parties)'),
                 Column('project_id', 'project_id', 'Project number'), Column('po_number', 'po_number', 'Order number'),
                 Column('amount_paise', 'amount_paise', 'Order total in paise'), Column('status', 'status', 'Status')),
    _money_table('credit_notes', SalesCreditNote, 'Credit notes that reduce what a client owes. Posted, not reversed.', 'finance',
                 Column('client_id', 'client_id', 'Client number'), Column('invoice_id', 'invoice_id', 'Invoice row number'),
                 Column('project_id', 'project_id', 'Project number'), Column('note_number', 'note_number', 'Credit note number'),
                 Column('note_date', 'note_date', 'Date (YYYY-MM-DD)'), Column('total_paise', 'total_paise', 'Total in paise'),
                 Column('reason', 'reason', 'Why it was given')),
    _money_table('client_advances', SalesAdvance, 'Money taken from clients in advance. Posted, not reversed.', 'finance',
                 Column('client_id', 'client_id', 'Client number'), Column('project_id', 'project_id', 'Project number'),
                 Column('amount_paise', 'amount_paise', 'Amount in paise'),
                 Column('receipt_date', 'receipt_date', 'Date received (YYYY-MM-DD)')),
    _money_table('write_offs', SalesInvoiceWriteOff, 'Amounts given up on client invoices. Posted, not reversed.', 'finance',
                 Column('client_id', 'client_id', 'Client number'), Column('invoice_id', 'invoice_id', 'Invoice row number'),
                 Column('project_id', 'project_id', 'Project number'), Column('amount_paise', 'amount_paise', 'Amount in paise'),
                 Column('write_off_date', 'write_off_date', 'Date (YYYY-MM-DD)'), Column('reason', 'reason', 'Why')),
    _money_table('expenses', FinanceExpense, 'Expenses recorded in Books. Posted, not reversed.', 'finance',
                 Column('date', 'date', 'Date (YYYY-MM-DD)'), Column('vendor_id', 'vendor_id', 'Supplier number, blank if none'),
                 Column('category_id', 'category_id', 'Category number (see expense_categories)'),
                 Column('project_id', 'project_id', 'Project number'), Column('amount_paise', 'amount_paise', 'Amount in paise'),
                 Column('note', 'note', 'Note')),
    TableSpec('task_comments', CommentRow, 'Comments written on tasks.',
              (Column('id', 'id', 'Comment number'), Column('task_id', 'task_id', 'Task number'),
               Column('project_id', 'project_id', 'Project number'), Column('author', 'author_name', 'Who wrote it'),
               Column('comment', 'body', 'What was written'), Column('created_at', 'created_at', 'When (timestamp)')),
              'comments'),
    TableSpec('project_chat', ProjectChatMessage, 'Messages the team wrote in a project chat.',
              (Column('id', 'id', 'Message number'), Column('project_id', 'project_id', 'Project number'),
               Column('author', 'author', 'Who wrote it'), Column('message', 'body', 'What was written'),
               Column('created_at', 'created_at', 'When (timestamp)')),
              'project_chat', roles=CHAT_ROLES),
    TableSpec('client_messages', ClientChatMessage, 'Messages between the studio and a client, per project.',
              (Column('id', 'id', 'Message number'), Column('project_id', 'project_id', 'Project number'),
               Column('from_side', 'sender_kind', 'Who sent it: client or staff'), Column('author', 'author', 'Name'),
               Column('message', 'body', 'What was written'), Column('created_at', 'created_at', 'When (timestamp)')),
              'client_messages', roles=PORTAL_STAFF_ROLES),
    TableSpec('client_decisions', ClientDecision, 'What clients decided on items sent to them. A client can answer again: the newest row for an item counts.',
              (Column('id', 'id', 'Row number'), Column('project_id', 'project_id', 'Project number'),
               Column('item_id', 'record_id', 'Number of the item sent to the client'), Column('client_person', 'contact_name', 'Who decided'), Column('decision', 'decision', 'approved or changes_requested'),
               Column('comment', 'comment', 'Their comment'), Column('created_at', 'created_at', 'When (timestamp)')),
              'client_decisions', roles=PORTAL_STAFF_ROLES),
    TableSpec('attendance', CheckinRow,
              'Check-ins from the People tab, the only attendance record. state is waiting, approved or refused. '
              'A day with no row is not proof of absence: it may be leave or a day off.',
              (Column('id', 'id', 'Check-in number'), Column('user_id', 'user_id', 'Person number (see staff)'),
               Column('work_date', 'work_date', 'Day (YYYY-MM-DD)'), Column('checked_in_at', 'tapped_at', 'Time of check-in'),
               Column('late', 'late', '1 if late'), Column('in_office', 'in_office', '1 if at the office, 0 if elsewhere'),
               Column('state', 'state', 'Approval')),
              'checkins', roles=STAFF_WRITE_ROLES),
    TableSpec('holidays', WorkHoliday, 'Studio holidays.',
              (Column('id', 'id', 'Row number'), Column('date', 'holiday_date', 'Day (YYYY-MM-DD)'),
               Column('name', 'name', 'Holiday'), Column('state', 'state', 'State it applies to, blank for all')),
              'holidays', filters_deleted=False),
    _money_table('invoice_lines', SalesInvoiceLine, 'Lines of client invoices: what was billed.', 'lines_invoice',
                 Column('invoice_id', 'invoice_id', 'Invoice number in StudioOS (see sales_invoices)'),
                 Column('description', 'description', 'What was billed'),
                 Column('quantity_milli', 'quantity_milli', 'Quantity in thousandths, blank means use quantity'),
                 Column('quantity', 'quantity', 'Quantity'),
                 Column('rate_paise', 'rate_paise', 'Rate in paise'),
                 Column('taxable_paise', 'taxable_paise', 'Value before tax in paise'),
                 Column('tax_rate_bps', 'tax_rate_bps', 'Tax rate, 1800 is 18%')),
    _money_table('quote_lines', SalesQuoteLine, 'Lines of quotations.', 'lines_quote',
                 Column('quote_id', 'quote_id', 'Quotation row number (see quotations)'),
                 Column('description', 'description', 'Item'),
                 Column('quantity_milli', 'quantity_milli', 'Quantity in thousandths, blank means use quantity'),
                 Column('quantity', 'quantity', 'Quantity'),
                 Column('rate_paise', 'rate_paise', 'Rate in paise'),
                 Column('line_total_paise', 'line_total_paise', 'Line total in paise'),
                 Column('tax_rate_bps', 'tax_rate_bps', 'Tax rate, 1800 is 18%')),
    _money_table('order_lines', PoLine, 'Lines of purchase orders.', 'lines_order',
                 Column('po_id', 'po_id', 'Purchase order number (see purchase_orders)'),
                 Column('item', 'item', 'Item'),
                 Column('qty', 'qty', 'Quantity, a whole number'),
                 Column('quantity_milli', 'quantity_milli', 'Quantity in thousandths, blank means use qty'), Column('unit', 'unit', 'Unit, like rft or kg'),
                 Column('unit_rate_paise', 'unit_rate_paise', 'Rate in paise')),
    _money_table('bill_lines', FinanceDirectBillLine, 'Lines of supplier bills.', 'lines_bill',
                 Column('bill_id', 'bill_id', 'Bill number (see supplier_bills)'),
                 Column('project_id', 'project_id', 'Project number'),
                 Column('description', 'description', 'Item'),
                 Column('quantity', 'quantity', 'Quantity'),
                 Column('unit_rate_paise', 'unit_rate_paise', 'Rate in paise'),
                 Column('amount_paise', 'amount_paise', 'Amount in paise')),
    _money_table('expense_lines', FinanceExpenseLine, 'Lines of expenses that were split.', 'lines_expense',
                 Column('expense_id', 'expense_id', 'Expense number (see expenses)'),
                 Column('description', 'description', 'Item'),
                 Column('net_paise', 'net_paise', 'Value before tax in paise'),
                 Column('tax_paise', 'tax_paise', 'Tax in paise')),
    _money_table('supplier_credits', FinanceVendorCredit, 'Credits from suppliers that reduce what the firm owes. Posted, not reversed.', 'finance',
                 Column('supplier_id', 'supplier_id', 'Supplier number (see parties)'),
                 Column('bill_id', 'bill_id', 'Bill number, blank if none'),
                 Column('project_id', 'project_id', 'Project number'),
                 Column('note_number', 'note_number', 'Credit number'),
                 Column('note_date', 'note_date', 'Date (YYYY-MM-DD)'),
                 Column('taxable_paise', 'taxable_paise', 'Value before tax in paise'),
                 Column('tax_paise', 'tax_paise', 'Tax in paise')),
    _money_table('order_bills', FinanceSupplierBill, 'Supplier bills raised against a purchase order. Posted, not reversed. Separate from supplier_bills.', 'finance',
                 Column('po_id', 'po_id', 'Purchase order number'),
                 Column('supplier_id', 'supplier_id', 'Supplier number'),
                 Column('invoice_number', 'invoice_number', 'Bill number as the supplier issued it'),
                 Column('bill_date', 'bill_date', 'Date (YYYY-MM-DD)'),
                 Column('due_date', 'due_date', 'Due date (YYYY-MM-DD)'),
                 Column('amount_paise', 'amount_paise', 'Amount in paise')),
    _money_table('order_bill_bank_payments', FinanceSupplierPayment, 'Bank payments against order_bills.', 'finance',
                 Column('bill_id', 'bill_id', 'Row number in order_bills'),
                 Column('payment_date', 'payment_date', 'Date paid'),
                 Column('payment_reference', 'payment_reference', 'Reference'),
                 Column('amount_paise', 'amount_paise', 'Amount in paise')),
    _money_table('order_bill_cash_payments', FinanceSupplierCashPayment, 'Cash payments against order_bills.', 'finance',
                 Column('bill_id', 'bill_id', 'Row number in order_bills'),
                 Column('payment_date', 'payment_date', 'Date paid'),
                 Column('payment_reference', 'payment_reference', 'Reference'),
                 Column('amount_paise', 'amount_paise', 'Amount in paise')),
    _money_table('client_refunds', SalesClientRefund, 'Money returned to clients.', 'finance',
                 Column('client_id', 'client_id', 'Client number'),
                 Column('project_id', 'project_id', 'Project number'),
                 Column('refund_date', 'refund_date', 'Date (YYYY-MM-DD)'),
                 Column('reference', 'reference', 'Reference'),
                 Column('amount_paise', 'amount_paise', 'Amount in paise')),
    _money_table('supplier_refunds', FinanceSupplierRefund, 'Money suppliers returned to the firm.', 'finance',
                 Column('supplier_id', 'supplier_id', 'Supplier number'),
                 Column('project_id', 'project_id', 'Project number'),
                 Column('refund_date', 'refund_date', 'Date (YYYY-MM-DD)'),
                 Column('reference', 'reference', 'Reference'),
                 Column('amount_paise', 'amount_paise', 'Amount in paise')),
)
BY_NAME = {spec.name: spec for spec in TABLES}


def _rows(db, spec: TableSpec, user, allowed):
    """Source rows for one table, already limited to what this person may see."""
    if spec.scope == 'leave':
        return _leave_rows(db, user)
    if spec.scope in READERS:
        return READERS[spec.scope](db, user, allowed)
    model = spec.model
    query = select(model)
    if spec.filters_deleted and hasattr(model, 'deleted_at'):
        query = query.where(model.deleted_at.is_(None))
    if spec.scope == 'projects':
        rows = list(db.scalars(query))
        if allowed is None:
            return rows
        return [r for r in rows if (r.id if model is Project else r.project_id) in allowed]
    if spec.scope == 'project_records':      # like their screens: visible projects only, and none of a deleted project
        gone = set(db.scalars(select(Project.id).where(Project.deleted_at.is_not(None))))
        return [r for r in db.scalars(query) if r.project_id not in gone and (allowed is None or r.project_id in allowed)]
    if spec.scope == 'tasks':
        return [t for t in db.scalars(query) if access.task_visible(user, allowed, t)]
    if spec.scope == 'own_or_people':
        if user.role in PEOPLE_INSIGHT_ROLES:
            rows = list(db.scalars(query))
            return rows if allowed is None else [r for r in rows if r.user_id == user.id or _entry_visible(db, user, r, allowed)]
        return [r for r in db.scalars(query) if r.user_id == user.id]
    if spec.scope == 'people':
        rows = list(db.scalars(query.where(User.active.is_(True))))
        return rows if user.role in PEOPLE_INSIGHT_ROLES else [r for r in rows if r.id == user.id]
    if spec.scope == 'parties':
        ids = visible_party_ids(db, user)
        return list(db.scalars(query)) if ids is None else [r for r in db.scalars(query) if r.id in ids]
    if spec.scope in ('entities', 'accounts', 'expense_categories'):
        ids = _entity_ids(db, allowed)
        if spec.scope == 'entities':
            return [r for r in db.scalars(query) if r.id in ids]
        if spec.scope == 'accounts':
            return [r for r in db.scalars(query.where(postable_clause()))
                    if r.entity_id in ids]
        from .expense_categories import categories
        return [SimpleNamespace(id=c['id'], entity_id=eid, name=c['name'], expense_account_id=c['expense_account_id'])
                for eid in sorted(ids) for c in categories(db, eid)]
    if spec.scope == 'finance':
        # Only posted entries that have not been reversed. Drafts and reversed entries are not facts yet.
        reversed_journals = set(db.scalars(select(FinanceReversal.original_journal_id)))
        return [r for r in db.scalars(query)
                if r.journal_id is not None and r.journal_id not in reversed_journals]
    raise ValueError(f'Unknown scope for {spec.name}')


def _quote_rows(db, user, allowed) -> list:
    accepted = set(db.scalars(select(SalesQuoteAcceptance.quote_id)))
    lost = declined(db)
    today = local_today().isoformat()
    out = []
    for q in db.scalars(select(SalesQuote).order_by(SalesQuote.id)):
        if allowed is not None and q.project_id not in allowed:
            continue
        status = ('accepted' if q.id in accepted else 'declined' if q.id in lost
                  else 'lapsed' if str(q.valid_until or '9999') < today else 'waiting')
        out.append(SimpleNamespace(**{name: getattr(q, name) for name in (
            'id', 'entity_id', 'client_id', 'project_id', 'quote_number', 'version', 'quote_date', 'valid_until',
            'total_paise')}, status=status))
    return out


def _comment_rows(db, user, allowed) -> list:
    tasks = {t.id: t.project_id for t in db.scalars(select(Task).where(Task.deleted_at.is_(None)))
             if access.task_visible(user, allowed, t)}
    return [SimpleNamespace(id=c.id, task_id=c.task_id, project_id=tasks[c.task_id], author_name=c.author_name, body=c.body,
                            created_at=c.created_at)
            for c in db.execute(select(TaskComment.id, TaskComment.task_id, TaskComment.author_name, TaskComment.body,
                                       TaskComment.created_at).order_by(TaskComment.id)) if c.task_id in tasks]


def _checkin_rows(db, user, allowed) -> list:
    query = select(CheckIn, CheckInDecision.approved).outerjoin(CheckInDecision, CheckInDecision.checkin_id == CheckIn.id)
    if user.role not in PEOPLE_INSIGHT_ROLES:
        query = query.where(CheckIn.user_id == user.id)
    return [SimpleNamespace(id=r.id, user_id=r.user_id, work_date=r.work_date, tapped_at=r.tapped_at, late=r.late,
                            in_office=r.in_office, day_off=r.day_off,
                            state='waiting' if approved is None else 'approved' if approved else 'refused')
            for r, approved in db.execute(query.order_by(CheckIn.id))]


def _holiday_rows(db, user, allowed) -> list:
    return list(db.scalars(select(WorkHoliday).where(WorkHoliday.retired_at.is_(None))))


def _lines_of(parent: str, key: str):
    """The lines of records the person can see in the ``parent`` table, and no others: the same rows, by the same rule."""
    def rows(db, user, allowed) -> list:
        spec = BY_NAME[parent]
        if spec.roles and user.role not in spec.roles:
            return []
        seen = {r.id for r in _rows(db, spec, user, allowed)}
        model = LINE_MODELS[parent]
        return [r for r in db.scalars(select(model).order_by(model.id)) if getattr(r, key) in seen]
    return rows


LINE_MODELS = {'sales_invoices': SalesInvoiceLine, 'quotations': SalesQuoteLine, 'purchase_orders': PoLine,
               'supplier_bills': FinanceDirectBillLine, 'expenses': FinanceExpenseLine}


def _talk_rows(model):
    """Messages and decisions of one project, as their screens show them: none of a deleted project, for any role."""
    def rows(db, user, allowed) -> list:
        # Plain columns, not records: these lists are the longest, and they are read again for every message to Sensy.
        query = (select(*model.__table__.columns).join(Project, Project.id == model.project_id)
                 .where(Project.deleted_at.is_(None)).order_by(model.id))
        return [r for r in db.execute(query) if allowed is None or r.project_id in allowed]
    return rows


READERS = {'quotes': _quote_rows, 'comments': _comment_rows, 'checkins': _checkin_rows, 'holidays': _holiday_rows,
           'project_chat': _talk_rows(ProjectChatMessage), 'client_messages': _talk_rows(ClientChatMessage),
           'client_decisions': _talk_rows(ClientDecision),
           'lines_invoice': _lines_of('sales_invoices', 'invoice_id'), 'lines_quote': _lines_of('quotations', 'quote_id'),
           'lines_order': _lines_of('purchase_orders', 'po_id'), 'lines_bill': _lines_of('supplier_bills', 'bill_id'),
           'lines_expense': _lines_of('expenses', 'expense_id')}


def _leave_rows(db, user) -> list:
    """Approved leave from both places, as the leave calendar shows it (time_routes.calendar): ``leave_requests`` is the
    record (owner decision D2); an older ``work_leave`` row counts until it is cancelled. Reasons are never copied.

    An older row has no number here. Both tables count from 1, and a leave cancelled from chat is always looked up in
    ``leave_requests`` (chat_structured_drafts), so an old row's number could point at somebody else's leave."""
    old = select(WorkLeave).where(WorkLeave.retired_at.is_(None))
    new = select(LeaveRequest).where(LeaveRequest.status == 'approved')
    if user.role not in PEOPLE_INSIGHT_ROLES:
        old, new = old.where(WorkLeave.user_id == user.id), new.where(LeaveRequest.user_id == user.id)
    rows = [SimpleNamespace(id=None, user_id=r.user_id, from_date=r.start_date, to_date=r.end_date,
                            kind=r.kind, half_day=None) for r in db.scalars(old)]
    rows += [SimpleNamespace(id=r.id, user_id=r.user_id, from_date=r.from_date, to_date=r.to_date,
                             kind=r.kind, half_day=r.half_day) for r in db.scalars(new)]
    return sorted(rows, key=lambda r: (r.from_date, r.user_id, r.id or 0))


def _entity_ids(db, allowed) -> set:
    """Companies this person may see: all of them, or those of the projects they may see (as ontology_context does)."""
    if allowed is None:
        return set(db.scalars(select(AccountingEntity.id)))
    return {cid for cid in db.scalars(select(Project.company_id).where(
        Project.id.in_(allowed), Project.deleted_at.is_(None), Project.company_id.is_not(None))) if cid is not None}


def _entry_visible(db, user, entry, allowed) -> bool:
    if entry.task_id is None:
        return False          # a general activity belongs to the person who logged it
    task = db.get(Task, entry.task_id)
    return task is not None and access.task_visible(user, allowed, task)


def _value(row, column: Column):
    value = getattr(row, column.attr, None)
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return _scalar(value)


def _columns_for(spec: TableSpec, user) -> tuple[Column, ...]:
    may_see_money, may_contact = user.role in RATE_ROLES, user.role in CONTACT_ROLES
    return tuple(c for c in spec.columns if (may_see_money or not c.money) and (may_contact or not c.contact))


@dataclass
class Workspace:
    """The copy for one person. Build it once per conversation turn; it is never shared between people."""
    user_id: int
    role: str
    conn: sqlite3.Connection
    tables: dict[str, tuple[str, ...]] = field(default_factory=dict)
    vocabulary: dict = field(default_factory=dict)       # the firm's governed lists this person may see
    extra: list = field(default_factory=list)            # described custom record tables

    sop_revisions: dict[int, int] = field(default_factory=dict)

    def close(self):
        self.conn.close()


def _authorize(action, arg1, arg2, _db, _source):
    if action not in _ALLOWED_ACTIONS:
        return _DENY
    if action == sqlite3.SQLITE_FUNCTION:
        return _DENY if str(arg2 or '').casefold() in _DENIED_FUNCTIONS else _OK
    if action == sqlite3.SQLITE_READ:
        table = str(arg1 or '')
        return _DENY if table in _SCHEMA_TABLES or table.startswith('sqlite_') else _OK
    return _OK


def build(db, user, *, approved_sops_only: bool = False) -> Workspace:
    """Fill a new in-memory copy with the rows this person may see. The live session is only read here."""
    allowed = access.visible_project_ids(db, user)
    conn = sqlite3.connect(':memory:', check_same_thread=False)
    conn.enable_load_extension(False)
    ws = Workspace(user.id, user.role, conn)
    for spec in TABLES:
        if spec.roles and user.role not in spec.roles:
            continue
        columns = _columns_for(spec, user)
        names = [c.name for c in columns]
        conn.execute(f'CREATE TABLE "{spec.name}" ({", ".join(f'"{n}"' for n in names)})')
        rows = _rows(db, spec, user, allowed)
        conn.executemany(
            f'INSERT INTO "{spec.name}" VALUES ({", ".join("?" for _ in names)})',
            [tuple(_value(r, c) for c in columns) for r in rows],
        )
        ws.tables[spec.name] = tuple(names)
    ws.vocabulary = _vocabulary(db, user, allowed)
    _record_tables(db, user, allowed, ws, approved_sops_only=approved_sops_only)
    conn.set_authorizer(_authorize)
    return ws


# What the firm calls things. Read from ontology_context, which already hides retired options, hidden company
# categories and record types the person may not read. Nothing is copied by hand here.
VOCABULARY_KEYS = ('expense_categories', 'file_categories', 'document_statuses', 'drawing_disciplines',
                   'drawing_statuses', 'milestone_statuses', 'rfi_kinds', 'boq_units', 'leave_kinds')
_SAFE_NAME = re.compile(r'^[a-z][a-z0-9_]{0,59}$')
_RECORD_RESERVED = frozenset({'id', 'project_id', 'created_at'})


def _vocabulary(db, user, allowed) -> dict:
    from .ontology_context import build_ai_context
    context = build_ai_context(db, user, allowed)
    vocab = {key: list(context[key]) for key in VOCABULARY_KEYS if context.get(key)}
    custom = [{'form': f['form'], 'name': f['name'], 'label': f['label']} for f in context.get('extra_form_fields') or []]
    if custom:
        vocab['custom_form_fields'] = custom
    return vocab


def _scalar(value):
    if value is None or isinstance(value, (str, int, float)):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _record_tables(db, user, allowed, ws: Workspace, *, approved_sops_only: bool = False) -> None:
    """The firm's own record types, one table each (``record_<key>``), with the same access rules as the screens:
    rows from ``visible_records_clause``, money fields only for finance roles. A type that cannot be copied
    safely is skipped, never quoted into SQL."""
    from . import universal_engine as engine
    from .db import FlexibleRecord, RecordType
    from .ontology_context import _can_see_type

    for rt in db.scalars(select(RecordType).where(RecordType.status == 'active').order_by(RecordType.key)):
        if not _SAFE_NAME.match(rt.key or '') or not _can_see_type(user, rt, allowed):
            continue
        if rt.key == 'attendance_entry':      # People check-ins (the attendance table) are the only attendance record
            continue
        # Procedure steps/change requests lack an approved-parent check on this copy.
        # Keep editorial and step access on their governed screens until that exists.
        if approved_sops_only and rt.key in ('sop_step', 'sop_change_request'):
            continue
        seen, fields = set(_RECORD_RESERVED), []
        for f in engine.readable_fields(rt, user):
            name = str(f.get('name') or '')
            if _SAFE_NAME.match(name) and name not in seen:
                seen.add(name)
                fields.append(f)
        if not fields:
            continue
        table = f'record_{rt.key}'
        # A snag's place, trade, contractor and steps live beside the record; they are copied for the same rows only.
        beside = [c for c in snag_facts.COPY_COLUMNS if c[0] not in seen] if rt.key == snag_facts.SNAG else []
        names = ['id', 'project_id', 'created_at'] + [f['name'] for f in fields] + [c[0] for c in beside]
        query = engine.visible_records_clause(db, user, rt, select(FlexibleRecord).where(
            FlexibleRecord.record_type == rt.key, FlexibleRecord.deleted_at.is_(None)))
        rows = list(db.scalars(query.order_by(FlexibleRecord.id).limit(MAX_RECORD_ROWS)))
        if approved_sops_only and rt.key == 'sop':
            from .chat_sources import approved_sop, sop_revisions
            rows = [r for r in rows if approved_sop(r.data)]
            ws.sop_revisions = sop_revisions(db, [r.id for r in rows])
        site = snag_facts.facts(db, [r.id for r in rows]) if beside else {}
        try:
            ws.conn.execute(f'CREATE TABLE "{table}" ({", ".join(f'"{n}"' for n in names)})')
            ws.conn.executemany(
                f'INSERT INTO "{table}" VALUES ({", ".join("?" for _ in names)})',
                [(r.id, r.project_id, r.created_at.isoformat() if r.created_at else None,
                  *(_scalar((r.data or {}).get(f['name'])) for f in fields),
                  *((site.get(r.id) or {}).get(c[0]) for c in beside)) for r in rows])
        except sqlite3.Error:
            ws.conn.execute(f'DROP TABLE IF EXISTS "{table}"')
            continue
        ws.tables[table] = tuple(names)
        columns = [{'name': 'id', 'meaning': 'Record number'}, {'name': 'project_id', 'meaning': 'Project number, blank if company-wide'},
                   {'name': 'created_at', 'meaning': 'When it was saved (timestamp)'}]
        for f in fields:
            entry = {'name': f['name'], 'meaning': str(f.get('meaning') or f.get('label') or f['name'])[:200]}
            if f.get('type') == 'enum' and f.get('options'):
                # Retired options stay valid on old records, so they are listed, but marked: count them, never propose them.
                entry['values'] = ([{'value': o, 'label': o, 'retired': False} for o in f['options']]
                                   + [{'value': o, 'label': o, 'retired': True}
                                      for o in (f.get('retired_options') or []) if o not in f['options']])
            columns.append(entry)
        columns += [{'name': name, 'meaning': meaning} for name, meaning in beside]
        ws.extra.append({'table': table, 'meaning': f'{rt.title}. A record type this firm defined.', 'columns': columns})


def describe(ws: Workspace) -> list[dict]:
    """What the AI may query: table names, their meaning and columns, for this person only."""
    out = []
    for spec in TABLES:
        if spec.name not in ws.tables:
            continue
        cols = set(ws.tables[spec.name])
        entry = {'table': spec.name, 'meaning': spec.meaning, 'columns': []}
        for c in spec.columns:
            if c.name not in cols:
                continue
            column = {'name': c.name, 'meaning': c.meaning}
            if c.values is not None:
                column['values'] = [{'value': v, 'label': label} for v, label in c.values()]
            entry['columns'].append(column)
        if spec.facts is not None:
            entry['facts'] = spec.facts()
        out.append(entry)
    return out + ws.extra


class QueryError(ValueError):
    pass


def query(ws: Workspace, sql: str, *, max_rows: int = MAX_ROWS) -> dict:
    """Run one read-only statement on the copy. Returns columns, rows and whether the answer was cut short."""
    statement = (sql or '').strip().rstrip(';').strip()
    if not statement or ';' in statement:
        raise QueryError('Send one SELECT statement.')
    if not statement.casefold().startswith(('select', 'with')):
        raise QueryError('Only SELECT statements can be run on the workspace.')
    deadline = time.monotonic() + QUERY_SECONDS

    def stop_if_late():
        return 1 if time.monotonic() > deadline else 0

    ws.conn.set_progress_handler(stop_if_late, 10_000)
    try:
        cursor = ws.conn.execute(statement)
        columns = [d[0] for d in cursor.description or ()]
        rows = cursor.fetchmany(max_rows + 1)
    except sqlite3.DatabaseError as error:
        raise QueryError(f'That query could not be run: {error}') from None
    finally:
        ws.conn.set_progress_handler(None, 0)
    truncated = len(rows) > max_rows
    rows = [list(r) for r in rows[:max_rows]]
    while rows and len(repr(rows)) > MAX_RESULT_CHARS:
        rows.pop()
        truncated = True
    return {'columns': columns, 'rows': rows, 'truncated': truncated}
