"""Fallback destinations for chat actions; these links never grant access."""
from .roles import ADMIN_ONLY, ALL_ROLES, BOOKS_ROLES, MONEY_READ_ROLES, STAFF_WRITE_ROLES, TASK_SCREEN_ROLES, WORK_ROLES

_SCREENS = {
    'assistant': ('Ask Sensy', ALL_ROLES),
    'projects': ('Projects', ALL_ROLES),
    'tasks': ('Tasks', TASK_SCREEN_ROLES),
    'site': ('Site reports', WORK_ROLES),
    'mytime': ('My time', WORK_ROLES),
    'myclaims': ('My claims', STAFF_WRITE_ROLES),
    'leave': ('Leave', STAFF_WRITE_ROLES),
    'tickets': ('Change requests', STAFF_WRITE_ROLES),
    'books': ('Books and cash', BOOKS_ROLES),
    'ledger': ('Accounting and setup', MONEY_READ_ROLES),
    'sales': ('Sales and receipts', MONEY_READ_ROLES),
    'receipts': ('Receipts and retainers', MONEY_READ_ROLES),
    'reports': ('Reports and tax', BOOKS_ROLES),
    'settings': ('AI settings', ADMIN_ONLY),
    'admintools': ('Checks and jobs', ADMIN_ONLY),
}

_BY_SCREEN = {
    'assistant': ('capabilities',),
    'books': ('supplier_bill_draft', 'bill_payment_draft', 'open_statement', 'books_bills_due'),
    'sales': ('open_pdf', 'open_client_statement', 'payment_history', 'overdue_invoices', 'remind_client',
              'find_by_amount', 'copy_document', 'sales_summary', 'sales_quotes_list', 'sales_unbilled_expenses',
              'draft_sales_quote', 'draft_sales_invoice', 'draft_sales_credit_note', 'draft_sales_advance'),
    'receipts': ('record_client_receipt',),
    'ledger': ('recurring_entries', 'draft_recurring_entry', 'bank_lines', 'month_end',
               'books_journal_or_transfer_draft', 'books_ledger_query', 'books_ledger_draft', 'costs_and_payments',
               'cost_payment_review', 'period_and_tax_read', 'ledger_reports'),
    'reports': ('books_reports', 'period_and_tax_draft'),
    'projects': ('work_hub', 'books_project_accounting', 'projects_and_tasks_read', 'project_budget_and_rates',
                 'purchase_and_boq_read', 'project_and_work_manage', 'project_members_admin', 'portal_staff_actions'),
    'tasks': ('time_workload_read',),
    'mytime': ('time_and_status_propose', 'timer_and_work_propose'),
    'myclaims': ('my_petty_cash_and_claims',),
    'leave': ('request_own_leave', 'people_leave_draft'),
    'site': ('site_expense_draft',),
    'tickets': ('tickets_and_approvals_read', 'approvals_manager_review', 'viewspecs_and_dashboards', 'records_and_views_read'),
    'settings': ('go_to_screen',),
    'admintools': ('admin_ops_and_schema',),
}

ACTION_SCREENS = {key: {'view': view, 'label': _SCREENS[view][0], 'roles': _SCREENS[view][1]}
                  for view, keys in _BY_SCREEN.items() for key in keys}


def fallback(action, user):
    target = ACTION_SCREENS.get(action)
    if not target or getattr(user, 'role', None) not in target['roles']:
        return {'text': 'The chat cannot do this one yet. Ask the Admin or accounts for help.', 'links': []}
    return {'text': f"The chat cannot do this one yet. Open {target['label']} to continue.",
            'links': [{'label': f"Open {target['label']}", 'view': target['view'], 'kind': 'screen'}]}
