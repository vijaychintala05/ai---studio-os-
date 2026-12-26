"""What chat can do with the bookkeeping features: one list of actions, and the rules every one of them follows.

Rules (see CHAT_ACTIONS in ONTOLOGY.md; tests/test_chat_actions.py enforces them):
- Chat may do only what the person's role may do on the matching screen. Each action names its roles, and they are the
  same role lists the screens' routes use. An action the person may not use is not mentioned to them.
- Reads answer from the same helpers the screens use and respect project and contact access.
- Anything that would change money is a DRAFT for approval (a ticket), never a direct write. The AI writes no SQL.
- Sensitive screens (how PDFs look, approval rules, team and roles, AI settings, data safety) are never changed from chat:
  chat only gives a link to the screen, and only to a person whose role may open it.
- Nothing is sent to anyone. Reminders are a message plus WhatsApp or email links that the person presses themselves.
- Text from records (names, notes) is shown as data and never followed as an instruction.
Money is whole paise.
"""
from __future__ import annotations

import re
from datetime import date

from fastapi import HTTPException
from sqlalchemy import func, select

from .access import can_access_project, visible_project_ids
from .bookkeeping_share import compose_message, share_block
from .money_format import inr_with_paise as _rs
from .chart_of_accounts import local_today
from .db import (
    AccountingEntity, FinanceDirectBill, FinanceDirectBillLine, FinanceDirectBillPayment, FinancePurchaseOrder,
    FinanceReversal, GLAccount, Party, SalesCreditNote, SalesInvoice, SalesQuote, SalesReceipt,
)
from .finance_text import read_entry
from .project_links import CLIENT_KINDS
from .security import FINANCE_READ, FINANCE_WRITE

from .roles import STAFF_WRITE_ROLES, AMOUNT_ROLES
from .roles import ADMIN_ONLY

# key, plain label, kind (read / draft / screen), roles, what it does. Kept in sync with ONTOLOGY.md by a test.
ACTIONS = (
    {'key': 'request_own_leave', 'label': 'Request my own leave', 'kind': 'draft',
     'roles': STAFF_WRITE_ROLES, 'about': 'Draft a leave request for yourself for a person to review.'},
    {'key': 'open_pdf', 'label': 'Open a PDF', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Link to the PDF of an invoice, bill, receipt, credit note, quotation, purchase order, payment voucher or remittance advice, with or without payment history.'},
    {'key': 'supplier_bill_draft', 'label': 'Draft a supplier bill', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a supplier bill for approval from a sentence (supplier, invoice number, amounts, dates).'},
    {'key': 'bill_payment_draft', 'label': 'Draft a bill payment', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a payment against a posted supplier bill for approval.'},
    {'key': 'capabilities', 'label': 'What can you do', 'kind': 'read', 'roles': None,
     'about': 'Lists what chat can do for the person asking, based on their role.'},
    {'key': 'open_statement', 'label': 'Open a supplier statement', 'kind': 'read', 'roles': AMOUNT_ROLES,
     'about': 'Link to the statement PDF of a supplier (what is owed to them, bills and payments).'},
    {'key': 'open_client_statement', 'label': 'Open a client statement', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Link to the statement PDF of a client: what is owed and every invoice.'},
    {'key': 'payment_history', 'label': 'Payment history', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Total, settled, still owed and the part-payments on one bill or invoice.'},
    {'key': 'overdue_invoices', 'label': 'Overdue invoices', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Client invoices past their due date with the balance still owed.'},
    {'key': 'remind_client', 'label': 'Remind a client', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'A ready message for an invoice and WhatsApp or email links. Nothing is sent by StudioOS.'},
    {'key': 'find_by_amount', 'label': 'Find by amount or number', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Finds invoices, bills, receipts and payments by an exact amount or part of a number.'},
    {'key': 'work_hub', 'label': 'Work hub questions', 'kind': 'read', 'roles': None,
     'about': 'Answers about drawings waiting for revision, tasks due this week, open RFIs and submittals, and leave waiting for review, with a link to the Work hub. Changes are made on screen.'},
    {'key': 'recurring_entries', 'label': 'Recurring entries', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Lists the approved recurring templates and when each is next due.'},
    {'key': 'draft_recurring_entry', 'label': 'Draft a recurring entry', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Makes the next draft from an approved recurring template. Nothing posts until it is approved.'},
    {'key': 'bank_lines', 'label': 'Unmatched bank lines', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Bank statement lines not yet matched, with how many possible matches each has. Matching is done on the Banking screen.'},
    {'key': 'month_end', 'label': 'Month-end checklist', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'What to look at before a month is closed: open requests, unmatched bank lines, overdue items, balance. Closing is a separate approved step.'},
    {'key': 'copy_document', 'label': 'Copy a bill or invoice as new', 'kind': 'screen', 'roles': FINANCE_WRITE,
     'about': 'A button that opens the normal New bill or New invoice form with the old items filled in. Nothing is saved until it is sent for approval.'},
    {'key': 'record_client_receipt', 'label': 'Record a client receipt', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a client receipt against an invoice for approval. Nothing is posted until it is approved.'},
    {'key': 'go_to_screen', 'label': 'Go to a settings screen', 'kind': 'screen', 'roles': None,
     'about': 'A link to a sensitive screen (Document look, Approval rules, Team and roles, AI settings, Data safety). Chat never changes these.'},
    # ---- Package 2: Sales ----
    {'key': 'sales_summary', 'label': 'Sales summary', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Total invoiced, received, and still owed across posted client invoices.'},
    {'key': 'sales_quotes_list', 'label': 'List quotations', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Lists recent client quotations with their status and totals.'},
    {'key': 'sales_unbilled_expenses', 'label': 'Unbilled expenses', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Lists recent billable expenses that can be added to a client invoice.'},
    {'key': 'draft_sales_quote', 'label': 'Draft or accept a quotation', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a new client quotation or accepts an existing quotation for approval.'},
    {'key': 'draft_sales_invoice', 'label': 'Draft a sales invoice', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a client tax invoice for approval. Nothing posts until approved.'},
    {'key': 'draft_sales_credit_note', 'label': 'Draft a credit note or supplier credit', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a client credit note or supplier supplier credit for approval.'},
    {'key': 'draft_sales_advance', 'label': 'Draft or allocate a client advance', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a client retainer/advance or allocates an existing advance against an invoice.'},
    # ---- Package 3: Purchases & banking ----
    {'key': 'books_bills_due', 'label': 'Bills due and Books home', 'kind': 'read', 'roles': ('admin', 'accounts'),
     'about': 'Summarises overdue bills, bills due this week, and bank reconciliation status.'},
    {'key': 'books_project_accounting', 'label': 'Project accounting summary', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Shows one project’s money: budget, costs, orders, supplier dues, invoices, money received, profit and cash position.'},
    {'key': 'books_journal_or_transfer_draft', 'label': 'Draft a Books entry', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Drafts a manual journal, transfer, account, budget, recurring entry, or bill allocation for approval.'},
    {'key': 'books_ledger_query', 'label': 'Ledger and contact lookup', 'kind': 'read', 'roles': FINANCE_READ,
     'about': 'Looks up supplier/client balances, bank books, chart of accounts, or ledger entries permitted for your role.'},
    {'key': 'books_ledger_draft', 'label': 'Draft a ledger or bank reconciliation entry', 'kind': 'draft', 'roles': None,
     'about': 'Drafts a finance-ledger proposal or bank reconciliation match for approval.'},
    {'key': 'costs_and_payments', 'label': 'View or draft costs and payments', 'kind': 'draft', 'roles': FINANCE_WRITE,
     'about': 'Lists recorded costs and payments or drafts a new payment for approval.'},
    {'key': 'cost_payment_review', 'label': 'Review or reverse a cost or payment', 'kind': 'draft', 'roles': ('admin', 'manager'),
     'about': 'Drafts an approval, correction, rejection, or reversal for a cost or payment.'},
    {'key': 'my_petty_cash_and_claims', 'label': 'My petty cash and reimbursements', 'kind': 'read', 'roles': None,
     'about': 'Shows your petty cash balance and what the company owes you in reimbursements.'},
    {'key': 'site_expense_draft', 'label': 'Draft a site expense', 'kind': 'draft', 'roles': ('admin', 'manager', 'site_engineer'),
     'about': 'Drafts a site expense for approval (within the ₹5,000 site limit).'},
    # ---- Package 4: Reports and tax ----
    {'key': 'books_reports', 'label': 'Financial and tax reports', 'kind': 'read', 'roles': ('admin', 'accounts'),
     'about': 'Summarises P&L, Balance Sheet, Cash Flow, Trial Balance, AR Ageing, GSTR-1/3B, TDS Register, and Project Profitability.'},
    {'key': 'period_and_tax_read', 'label': 'Period locks and tax rules', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Checks period-close readiness, active period locks, and configured GST/TDS tax rules.'},
    {'key': 'period_and_tax_draft', 'label': 'Propose a period lock or tax rule change', 'kind': 'draft', 'roles': ('admin', 'accounts'),
     'about': 'Drafts a period close/lock or tax-rule change for approval.'},
    {'key': 'ledger_reports', 'label': 'Ledger reports and integrity', 'kind': 'read', 'roles': FINANCE_READ,
     'about': 'Reads general ledger, trial balance, payables, project costs, journals, and closed periods permitted for your role.'},
    # ---- Package 5: Projects & work ----
    {'key': 'projects_and_tasks_read', 'label': 'Projects, tasks, time and site work', 'kind': 'read', 'roles': None,
     'about': 'Lists projects you can access, open tasks, site reports, documents, home/rhythm, and waiting items.'},
    {'key': 'project_budget_and_rates', 'label': 'Project budgets and time rates', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'Views project budgets, money totals, and billable time rates.'},
    {'key': 'purchase_and_boq_read', 'label': 'Purchase and BOQ lookups', 'kind': 'read', 'roles': FINANCE_WRITE,
     'about': 'BOQ balance of a project, the last three rates for an item, the open orders of a supplier, and the orders not yet fully billed.'},
    {'key': 'time_and_status_propose', 'label': 'Log time or daily status', 'kind': 'draft', 'roles': ('accounts', 'admin', 'architect', 'manager', 'site_engineer'),
     'about': 'Proposes a time entry or daily status update for approval.'},
    {'key': 'people_leave_draft', 'label': 'Cancel leave or fix attendance', 'kind': 'draft',
     'roles': ('accounts', 'admin', 'architect', 'manager', 'site_engineer'),
     'about': 'Drafts a leave request, a leave cancellation or an attendance fix for approval, the same as the People screen.'},
    {'key': 'time_workload_read', 'label': 'Check team workload', 'kind': 'read', 'roles': ('admin', 'architect', 'manager'),
     'about': 'Checks team workload and capacity before assigning tasks.'},
    {'key': 'timer_and_work_propose', 'label': 'Timers and work structure', 'kind': 'draft', 'roles': ('admin', 'architect', 'manager', 'site_engineer'),
     'about': 'Starts or stops a task timer, proposes work structure changes, and drafts project notes, task comments and new tasks from what the person says.'},
    {'key': 'project_and_work_manage', 'label': 'Manage project work and budgets', 'kind': 'draft', 'roles': ('admin', 'manager'),
     'about': 'Views project members, recycle bin, templates, transitions, and proposes project budgets.'},
    {'key': 'project_members_admin', 'label': 'Administer project members and jobs', 'kind': 'draft', 'roles': ADMIN_ONLY,
     'about': 'Updates project members and runs administrative rhythm or waiting checks.'},
    # ---- Package 6a/6b/6c: Approvals, records, views, portal ----
    {'key': 'tickets_and_approvals_read', 'label': 'Waiting change requests and approvals', 'kind': 'read', 'roles': None,
     'about': 'Lists waiting change requests and approval rights. Approving or rejecting uses the card confirm button only, never typed "yes".'},
    {'key': 'approvals_manager_review', 'label': 'Review approvals and proposals', 'kind': 'draft', 'roles': ('admin', 'manager'),
     'about': 'Views approvals, portal decisions, schema suggestions, and submits or reviews proposals.'},
    {'key': 'viewspecs_and_dashboards', 'label': 'Saved views and dashboards', 'kind': 'draft', 'roles': ('accounts', 'admin', 'architect', 'manager', 'site_engineer'),
     'about': 'Previews, validates, and proposes saved views and dashboard templates.'},
    {'key': 'records_and_views_read', 'label': 'Custom record types, views and intake', 'kind': 'read', 'roles': None,
     'about': 'Reads custom record types, graph/universal records, saved views, dashboards, form fields, and intake items.'},
    {'key': 'portal_staff_actions', 'label': 'Client portal (staff)', 'kind': 'draft', 'roles': ('admin', 'architect', 'manager'),
     'about': 'Views client portal status, deliverables, and conversations, and proposes client-visible updates.'},
    {'key': 'admin_ops_and_schema', 'label': 'Admin schema, AI logs and portal setup', 'kind': 'draft', 'roles': ADMIN_ONLY,
     'about': 'Admin-only operations for portal setup, AI call logs, record-type dictionary, and schema improvements.'},
)
EXAMPLES = {'open_pdf': 'open invoice INV-12 with payments',
    'open_statement': 'open statement for Fictional Tile House',
    'open_client_statement': 'open statement for Fictional Residency Client',
    'payment_history': 'how much is still owed on bill B-12',
    'overdue_invoices': 'show overdue invoices',
    'remind_client': 'remind invoice INV-12',
    'find_by_amount': 'find 1180',
    'work_hub': 'which drawings are waiting for revision',
    'recurring_entries': 'show recurring entries',
    'draft_recurring_entry': 'generate recurring Monthly Studio Rent',
    'bank_lines': 'show unmatched bank lines',
    'month_end': 'month end checklist',
    'copy_document': 'copy bill B-12 as new',
    'record_client_receipt': 'received 5000 on invoice INV-12 ref UTR123 into <bank name>',
    'supplier_bill_draft': 'supplier bill from Fictional Tile House invoice T-9 for 12000 due 2026-12-30',
    'bill_payment_draft': 'paid bill T-9 ref UTR55 from <bank name>',
    'go_to_screen': 'change my logo and brand colour',
    'capabilities': 'what can you do',
    'sales_summary': 'show sales summary',
    'sales_quotes_list': 'list quotations',
    'sales_unbilled_expenses': 'show unbilled expenses',
    'draft_sales_quote': 'draft a quotation for Fictional Residency Client',
    'draft_sales_invoice': 'draft an invoice for Fictional Residency Client',
    'draft_sales_credit_note': 'draft a credit note for invoice INV-12',
    'draft_sales_advance': 'record a client advance for Fictional Residency Client',
    'books_bills_due': 'show bills due',
    'books_project_accounting': 'show project accounting for Kapoor Villa',
    'books_journal_or_transfer_draft': 'draft a transfer of 20000 between accounts',
    'books_ledger_query': 'show chart of accounts',
    'books_ledger_draft': 'draft a bank reconciliation match',
    'costs_and_payments': 'show recent payments',
    'cost_payment_review': 'reverse payment #12',
    'my_petty_cash_and_claims': 'show my petty cash',
    'site_expense_draft': 'log site expense 1200 for cement',
    'books_reports': 'show profit and loss',
    'period_and_tax_read': 'show period locks and tax rules',
    'period_and_tax_draft': 'propose closing period 2026-10',
    'ledger_reports': 'show trial balance',
    'projects_and_tasks_read': 'show my projects',
    'project_budget_and_rates': 'show project budget for Kapoor Villa',
    'purchase_and_boq_read': 'last rates for 18mm plywood',
    'time_and_status_propose': 'log 2 hours on Kapoor Villa',
    'people_leave_draft': 'cancel my approved leave',
    'time_workload_read': 'check team workload',
    'timer_and_work_propose': 'start timer on task #1',
    'project_and_work_manage': 'show recycle bin',
    'project_members_admin': 'update project members',
    'tickets_and_approvals_read': 'show waiting change requests',
    'approvals_manager_review': 'show pending approvals',
    'viewspecs_and_dashboards': 'list saved view templates',
    'records_and_views_read': 'list record types',
    'portal_staff_actions': 'show client portal status',
    'admin_ops_and_schema': 'show AI call logs'}
ACTION_KEYS = tuple(a['key'] for a in ACTIONS)
# Taxonomy: governed names the AI must use instead of inventing its own (also listed in ONTOLOGY.md).
PAYMENT_ROW_KINDS = ('payment', 'tds', 'advance', 'credit')
DOCUMENT_STATUSES = ('Paid', 'Partially paid', 'Overdue', 'Unpaid', 'Void')

# Sensitive screens: words that ask for them, the screen, and who may open it (the same role as the screen itself).
SCREENS = (
    ('pdf_look', 'pdflook', 'Document look', ADMIN_ONLY,
     r'logo|brand colou?r|letterhead|pdf (?:look|settings|template|style|colou?r)|document look|how (?:my )?pdfs? look|colou?r.{0,30}pdfs?|pdfs?.{0,30}colou?r'),
    ('approval_rules', 'approvalrules', 'Approval rules', ADMIN_ONLY, r'approval rules?|who (?:can|may) approve|approval limits?'),
    ('team_roles', 'team', 'Team and roles', ADMIN_ONLY, r'team (?:and|&) roles|add (?:a )?(?:user|staff|team ?member)|change (?:a )?(?:role|password)|user roles?'),
    ('ai_settings', 'settings', 'AI settings', ADMIN_ONLY, r'ai (?:settings|provider|key)|api key|switch (?:the )?ai'),
    ('data_safety', 'safety', 'Data safety', ADMIN_ONLY, r'data safety|backups?|restore'),
)
SCREEN_ASK = re.compile(r'^\s*(?:please\s+)?(?:can i |how (?:do|can) i |i want to |i need to |let me |help me )?'
                        r'(?:change|set|update|edit|upload|add|open|go to|show me|where (?:do i|can i|is|are)|take me to)\b', re.I)
# A question about the current look is answered, with the link to change it.
PDF_LOOK_QUESTION = re.compile(r'\b(?:what|which)\b.*\b(?:colou?r|logo)\b.*\bpdfs?\b|\bpdf\b.*\b(?:colou?r|logo)\b.*\b(?:set|now|currently)\b', re.I)

FIND_AMOUNT = re.compile(r'^\s*(?:please\s+)?(?:find|search for|look up|which (?:invoice|bill|payment|receipt|entry) (?:is|was))\b.*?(?<![\w-])(?:₹\s*|rs\.?\s*)?(?P<amt>\d[\d,]*(?:\.\d{1,2})?)\s*\??$', re.I)
RECURRING_LIST = re.compile(r'^\s*(?:please\s+)?(?:show|list|what are|which are|any)\b.*\brecurring\b', re.I)
RECURRING_DRAFT = re.compile(r'^\s*(?:please\s+)?(?:generate|make|create|draft|run)\b.*\brecurring\b(?:\s+(?:entry|template|bill|invoice))?\s*[:\-]?\s*(?P<title>.+?)\s*$', re.I)
BANK_LINES = re.compile(r'^\s*(?:please\s+)?(?:show|list|what|which|any|how many)\b.*\b(?:unmatched|unreconciled|uncategori[sz]ed|not matched)\b.*\bbank\b|\bbank (?:lines|feed|matches)\b.*\b(?:to match|unmatched|waiting)', re.I)
MONTH_END = re.compile(r'\bmonth[- ]?end\b|\bclose (?:the )?(?:month|books)\b|\bclosing checklist\b', re.I)
MONTH = re.compile(r'\b(20\d{2})-(0[1-9]|1[0-2])\b')
REF = r'(?P<ref>(?=[\w./-]*\d)[\w./-]+)'
NUMBER = r'(?:number\s+|no\.\s*|no\s+|#\s*)?'
DOC_WORDS = (
    ('credit_note', r'credit note'), ('remittance_advice', r'remittance(?: advice)?'), ('payment_voucher', r'(?:payment )?voucher'), ('purchase_order', r'purchase order|po'),
    ('quote', r'quotation|quote|estimate'), ('sales_invoice', r'invoice'), ('supplier_bill', r'bill'), ('payment_receipt', r'receipt'),
)
_DOC_ALT = '|'.join(f'(?P<{k}>{w})' for k, w in DOC_WORDS)
OPEN_PDF = re.compile(r'^\s*(?:please\s+)?(?:open|show|get|download|print|send me|give me|pdf (?:of|for))\s+(?:me\s+)?(?:the\s+|my\s+|our\s+)?'
                      r'(?:pdf\s+(?:of|for)\s+)?(?:the\s+)?(?:' + _DOC_ALT + r')\s+' + NUMBER + REF, re.I)
OPEN_STATEMENT = re.compile(r'^\s*(?:please\s+)?(?:open|show|get|download|send me|give me)\s+(?:me\s+)?(?:the\s+)?(?:vendor\s+)?statement\s+(?:for|of)\s+(?P<name>.+?)\s*$', re.I)
WITH_PAYMENTS = re.compile(r'\b(?:with|including|and)\s+(?:the\s+)?(?:payments?|payment history|part[- ]payments?|history)\b', re.I)
WITHOUT_PAYMENTS = re.compile(r'\bwithout\s+(?:the\s+)?(?:payments?|payment history|history)\b', re.I)
HISTORY_Q = re.compile(r'^\s*(?:please\s+)?(?:how|what|show|list|tell|any|which)\b.*\b(?:payments?|paid|owed|owe|balance|history|outstanding|left)\b.*'
                       r'\b(?P<kind>bill|invoice)\s+' + NUMBER + REF, re.I)
WORK_Q = re.compile(
    r'^\s*(?:please\s+)?(?:show|list|which|what|who|any|are there|give|how many)\b.*?(?P<what>\bdrawings?\b.*\brevision\b|\brevision\b.*\bdrawings?\b|\btasks?\b.*\bdue\b.*\b(?:week|7 days|seven days)\b|\bdue (?:this|next) week\b|\bopen (?:rfis?|submittals?)\b|\brfis?\b|\bsubmittals?\b|\bleave (?:requests?\b.*)?\b(?:waiting|pending)\b|\bpending leave\b)',
    re.I)
OVERDUE = re.compile(r'\boverdue\b.*\binvoices?\b|\binvoices?\b.*\boverdue\b|\bwho (?:owes|has(?:n\'t| not) paid)\b'
                     r'|\bunpaid (?:(?:client|customer|sales) )?invoices\b|\binvoices? (?:that )?(?:are |is )?(?:still )?unpaid\b', re.I)
UNPAID = re.compile(r'\bunpaid\b', re.I)   # M51: every invoice still owed, including those not yet due
REMIND = re.compile(r'^\s*(?:please\s+)?(?:remind|send (?:a )?reminder (?:for|about|to)|chase)\b.*\binvoice\s+' + NUMBER + REF, re.I)
RECEIPT_REQUEST = re.compile(r'^\s*(?:(?:record|log|add)\s+(?:a\s+)?(?:client\s+)?(?:receipt|payment)\b|received\b|got\s+(?:a\s+)?payment\b).*\binvoice\s+' + NUMBER + REF, re.I)
REFERENCE = re.compile(r'\b(?:ref(?:erence)?|utr|transaction|cheque(?: no\.?)?)\s*[:#]?\s*(?P<ref>(?=[\w-]*\d)[\w-]+)', re.I)
TDS_WORD = re.compile(r'\btds\b', re.I)
COPY_DOC = re.compile(r'^\s*(?:please\s+)?(?:copy|duplicate|clone|repeat|make (?:a )?(?:copy|duplicate) of)\s+(?:the\s+|my\s+)?(?:(?P<invoice>invoice)|(?P<bill>bill))\s+' + NUMBER + r'(?P<ref>(?=[\w./-]*\d)[\w./-]+)(?:\s+(?:as|to|into)\s+(?:a\s+)?new.*)?\s*$', re.I)


# Lazy-loaded Pydantic request models for draft actions (avoids circular imports at module load).
_DRAFT_MODELS: dict[str, tuple[str, str]] = {
    'record_client_receipt': ('studioos.sales_routes', 'SalesReceiptIn'),
}
_SKIP_SCHEMA_FIELDS = frozenset({'request_key', 'idempotency_key'})
# Chat drafts a client payment without these (files are attached by hand), and the AI's action list has a size limit.
_SKIP_MODEL_FIELDS = {'SalesReceiptIn': frozenset({'note', 'receipt_ids'})}


def _load_draft_model(key: str):
    spec = _DRAFT_MODELS.get(key)
    if not spec:
        return None
    import importlib
    mod = importlib.import_module(spec[0])
    return getattr(mod, spec[1], None)


def _type_name(ann) -> str:
    """'int', or 'Optional[int]' for ``int | None`` and ``Optional[int]`` (both once read as plain text)."""
    import typing
    args = typing.get_args(ann)
    if args and type(None) in args and len(args) == 2:
        inner = next(a for a in args if a is not type(None))
        return f'Optional[{_type_name(inner)}]'
    return getattr(ann, '__name__', None) or str(ann).replace('typing.', '')


def action_fields_schema(model_cls) -> list[dict]:
    """Compact list of {name, type, required} from a Pydantic v2 request model."""
    if model_cls is None or not hasattr(model_cls, 'model_fields'):
        return []
    out = []
    for name, info in model_cls.model_fields.items():
        if name in _SKIP_SCHEMA_FIELDS or name in _SKIP_MODEL_FIELDS.get(model_cls.__name__, ()):
            continue
        ann = info.annotation
        tname = _type_name(ann)
        out.append({'name': name, 'type': tname, 'required': bool(info.is_required())})
    return out


def actions_for(user) -> list[dict]:
    """The actions this person may use (the list the AI is told about, and the one chat answers from)."""
    from .chat_structured_drafts import SiteExpenseChatIn, enabled, schemas

    out = []
    for a in ACTIONS:
        if a['roles'] is not None and (user is None or user.role not in a['roles']):
            continue
        entry = {'key': a['key'], 'label': a['label'], 'kind': a['kind'], 'about': a['about'], 'example': EXAMPLES.get(a['key'], '')}
        if a['key'] in ('books_ledger_query', 'ledger_reports', 'project_budget_and_rates', 'time_workload_read', 'purchase_and_boq_read'):
            entry['example'] = ''
        if a['key'] in ('books_ledger_query', 'ledger_reports'):
            from .chat_capabilities import action_fields
            entry['fields'] = action_fields(a['key'], user.role)
        if a['key'] == 'books_reports':
            from .chat_capabilities import CAPABILITIES
            entry['report_capabilities'] = [
                {'report': report, 'status': capability['status'], 'fields': capability['fields'],
                 'examples': capability['examples']}
                for (action, report), capability in CAPABILITIES.items()
                if action == a['key'] and user.role in capability['roles']]
        if a['key'] == 'project_budget_and_rates':
            entry['fields'] = [{'name': 'project'}, {'name': 'report'}]
        if a['key'] == 'time_workload_read':
            entry['fields'] = [{'name': 'assignee'}, {'name': 'due_date'}]
        if a['key'] == 'purchase_and_boq_read':
            from .purchase_reads import REPORTS
            entry['fields'] = [{'name': 'report', 'enum': list(REPORTS)}, {'name': 'project'}, {'name': 'item'}, {'name': 'supplier'}]
        if a['kind'] == 'draft' and a['key'] in _DRAFT_MODELS:
            entry['fields'] = action_fields_schema(_load_draft_model(a['key']))
        operations = schemas(a['key'], user, action_fields_schema)
        if operations:
            entry['operations'] = operations
        if enabled() and a['key'] == 'draft_recurring_entry':
            entry['fields'] = [{'name': 'title', 'type': 'str', 'required': True}]
        if enabled() and a['key'] == 'site_expense_draft':
            entry['fields'] = action_fields_schema(SiteExpenseChatIn)
        if enabled() and a['key'] == 'approvals_manager_review':
            entry['fields'] = [{'name': 'ticket_id', 'type': 'int', 'required': False}]
        out.append(entry)
    return out


def legacy_for(user) -> list[dict]:
    """The older chat intents (projects, tasks, costs, ...) this person may use. Asked of the real authorize_intent(), not copied."""
    from types import SimpleNamespace
    from .chat_coverage import LEGACY_INTENTS
    from .main import authorize_intent
    out = []
    for intent, label in LEGACY_INTENTS.items():
        try:
            authorize_intent(SimpleNamespace(role=user.role), intent)
        except HTTPException:
            continue
        out.append({'key': intent, 'label': label})
    return out


def screens_for(user) -> list[dict]:
    return [{'key': key, 'view': view, 'label': label} for key, view, label, roles, _ in SCREENS
            if user is not None and user.role in roles]


def _may(user, key: str) -> bool:
    action = next((a for a in ACTIONS if a['key'] == key), None)
    if action is None or user is None:
        return False
    return action['roles'] is None or user.role in action['roles']


def _reply(text: str, links: list[dict] | None = None, questions: list[str] | None = None) -> dict:
    res = {'text': text, 'links': links or []}
    if questions:
        res['questions'] = list(questions)
    return res


def _no(what: str) -> dict:
    return _reply(f'Your role does not include {what}. Ask the Admin or accounts.')


def _pdf_link(label: str, href: str) -> dict:
    return {'label': label, 'href': href, 'kind': 'pdf'}


# ---- finding records the person may see ---------------------------------------------------------------------

def _unique(rows: list, what: str, ref: str):
    if not rows:
        return None, _reply(f'I could not find {what} {ref}. Check the number as it appears on the document.')
    if len(rows) > 1:
        return None, _reply(f'More than one {what} is numbered {ref} (different companies). Open it from Sales or Books.')
    return rows[0], None


def _find(db, user, doc: str, ref: str):
    """(record, error reply). Applies the same project and role access as the screen."""
    low = ref.lower()
    if doc == 'sales_invoice':
        return _unique(list(db.scalars(select(SalesInvoice).where(func.lower(SalesInvoice.invoice_number) == low))), 'invoice', ref)
    if doc == 'supplier_bill':
        from .books_routes import _posted_bill_for
        rows = list(db.scalars(select(FinanceDirectBill).where(func.lower(FinanceDirectBill.invoice_number) == low,
                                                                 FinanceDirectBill.journal_id.is_not(None))))
        bill, err = _unique(rows, 'bill', ref)
        if bill is None:
            return None, err
        try:
            _posted_bill_for(db, user, bill.id)
        except HTTPException:
            return None, _reply('That bill touches a project you are not assigned to, so I cannot open it for you.')
        return bill, None
    if doc == 'payment_receipt':
        return _unique(list(db.scalars(select(SalesReceipt).where(func.lower(SalesReceipt.reference) == low,
                                                                   SalesReceipt.journal_id.is_not(None)))), 'receipt', ref)
    if doc == 'credit_note':
        return _unique(list(db.scalars(select(SalesCreditNote).where(func.lower(SalesCreditNote.note_number) == low,
                                                                      SalesCreditNote.journal_id.is_not(None)))), 'credit note', ref)
    if doc == 'quote':
        rows = list(db.scalars(select(SalesQuote).where(func.lower(SalesQuote.quote_number) == low).order_by(SalesQuote.version.desc())))
        return _unique(rows[:1] if len({r.entity_id for r in rows}) == 1 else rows, 'quotation', ref)
    if doc == 'purchase_order':
        po, err = _unique(list(db.scalars(select(FinancePurchaseOrder).where(func.lower(FinancePurchaseOrder.po_number) == low))), 'purchase order', ref)
        if po is not None and not can_access_project(db, user, po.project_id):
            return None, _reply('That purchase order is on a project you are not assigned to, so I cannot open it for you.')
        return po, err
    if doc in ('payment_voucher', 'remittance_advice'):
        pay, err = _unique(list(db.scalars(select(FinanceDirectBillPayment).where(
            func.lower(FinanceDirectBillPayment.payment_reference) == low, FinanceDirectBillPayment.journal_id.is_not(None)))), 'payment', ref)
        if pay is not None:
            allowed = visible_project_ids(db, user)
            if allowed is not None:
                pids = [p for p in db.scalars(select(FinanceDirectBillLine.project_id).where(FinanceDirectBillLine.bill_id == pay.bill_id)) if p is not None]
                if any(p not in allowed for p in pids):
                    return None, _reply('That payment is on a project you are not assigned to, so I cannot open it for you.')
        return pay, err
    return None, _reply('I do not know that kind of document.')


PDF_PATH = {
    'sales_invoice': '/api/sales/invoices/{id}/pdf', 'supplier_bill': '/api/books/bills/{id}/pdf',
    'payment_receipt': '/api/sales/receipts/{id}/pdf', 'credit_note': '/api/sales/credit-notes/{id}/pdf',
    'quote': '/api/sales/quotes/{id}/pdf', 'purchase_order': '/api/books/purchase-orders/{id}/pdf',
    'payment_voucher': '/api/books/payments/{id}/pdf', 'remittance_advice': '/api/books/payments/{id}/remittance.pdf',
}
DOC_LABEL = {'sales_invoice': 'invoice', 'supplier_bill': 'bill', 'payment_receipt': 'receipt', 'credit_note': 'credit note',
             'quote': 'quotation', 'purchase_order': 'purchase order', 'payment_voucher': 'payment voucher', 'remittance_advice': 'remittance advice'}


def _open_pdf(db, user, match, message) -> dict:
    if not _may(user, 'open_pdf'):
        return _no('opening these documents')
    doc = next(k for k, _ in DOC_WORDS if match.group(k))
    ref = match.group('ref')
    record, err = _find(db, user, doc, ref)
    if err:
        return err
    href = PDF_PATH[doc].format(id=record.id)
    shown = 'without payment history'
    if doc in ('sales_invoice', 'supplier_bill'):
        if WITHOUT_PAYMENTS.search(message):
            href += '?payments=false'
        elif WITH_PAYMENTS.search(message):
            href += '?payments=true'
            shown = 'with payment history'
        else:
            shown = 'as set in Settings for payment history'
    else:
        shown = ''
    text = f'Here is the {DOC_LABEL[doc]} {ref}' + (f' ({shown}).' if shown else '.')
    return _reply(text, [_pdf_link(f'Open {DOC_LABEL[doc]} {ref} PDF', href)])


def _open_statement(db, user, match) -> dict:
    """Supplier statement (amount roles) or client statement (finance roles), whichever contact the name matches."""
    from .books_chat import _visible_vendors
    name = match.group('name').strip().strip('"\'')
    vendors = [p for p in _visible_vendors(db, user) if p.name.casefold() == name.casefold()]
    clients = list(db.scalars(select(Party).where(func.lower(Party.name) == name.casefold(), Party.deleted_at.is_(None),
                                                  Party.kind.in_(CLIENT_KINDS))))
    if len(vendors) + len(clients) != 1:
        if not vendors and not clients:
            return _reply('Which contact? Use the name exactly as it appears in Contacts.')
        return _reply('That name matches more than one contact. Open the statement from the contact page.')
    if clients:
        if not _may(user, 'open_client_statement'):
            return _no('client statements')
        return _reply(f'Here is the statement for {clients[0].name}.',
                      [_pdf_link(f'Open statement for {clients[0].name}', f'/api/sales/clients/{clients[0].id}/statement.pdf')])
    if not _may(user, 'open_statement'):
        return _no('supplier statements')
    return _reply(f'Here is the statement for {vendors[0].name}.',
                  [_pdf_link(f'Open statement for {vendors[0].name}', f'/api/books/parties/{vendors[0].id}/statement.pdf')])


def _history_text(kind: str, number: str, h: dict) -> str:
    parts = [f'{kind.capitalize()} {number}: total {_rs(h["total_paise"])}, settled {_rs(h["settled_paise"])}, still owed {_rs(h["owed_paise"])}.']
    live = [r for r in h['rows'] if not r['reversed']]
    n = h['part_payment_count']
    if n:
        parts.append(f'{n} part-payment{"" if n == 1 else "s"} so far, balance still due.')
    elif h['payment_count']:
        parts.append(f'{h["payment_count"]} payment{"" if h["payment_count"] == 1 else "s"}, fully paid.')
    else:
        parts.append('Nothing has been paid yet.')
    for r in live[:8]:
        parts.append(f'- {r.get("date") or "no date"}: {r["method"]} {r.get("reference") or ""} {_rs(r["amount_paise"])}'.replace('  ', ' '))
    gone = h['reversed_count']
    if gone:
        parts.append(f'{gone} reversed entr{"y" if gone == 1 else "ies"} not counted.')
    return '\n'.join(parts)


def _payment_history(db, user, match) -> dict:
    if not _may(user, 'payment_history'):
        return _no('payment history')
    from .pdf_branding import bill_payment_history, invoice_payment_history
    kind, ref = match.group('kind').lower(), match.group('ref')
    doc = 'sales_invoice' if kind == 'invoice' else 'supplier_bill'
    record, err = _find(db, user, doc, ref)
    if err:
        return err
    h = invoice_payment_history(db, record.id) if doc == 'sales_invoice' else bill_payment_history(db, record.id)
    href = PDF_PATH[doc].format(id=record.id) + '?payments=true'
    return _reply(_history_text(kind, ref, h), [_pdf_link(f'Open {kind} {ref} PDF with payment history', href)])


def _owed_invoices(db, *where):
    """Sales invoices not reversed and still owed, oldest due date first, with what is due today (retention waits for its day)."""
    from .retention import invoice_position
    from .sales_receipts import invoice_outstanding
    gone = set(db.scalars(select(FinanceReversal.original_journal_id)))
    for inv in db.scalars(select(SalesInvoice).where(*where).order_by(SalesInvoice.due_date)):
        if inv.journal_id in gone:
            continue
        owed = invoice_outstanding(db, inv.id)
        if owed > 0:
            client = db.get(Party, inv.client_id)
            yield inv, client.name if client else 'client', owed, invoice_position(db, inv, owed, local_today().isoformat())


def _days_late(due: str, today: str) -> str:
    late = (date.fromisoformat(today) - date.fromisoformat(due)).days
    return f'{late} day{"" if late == 1 else "s"} late'


def _unpaid(db, user) -> dict:
    if not _may(user, 'overdue_invoices'):
        return _no('client invoices')
    from .rhythm_core import day_text
    today = local_today().isoformat()
    found = list(_owed_invoices(db))
    if not found:
        return _reply('No client invoice is unpaid.')
    lines = [f'- {inv.invoice_number} ({name}): {_rs(owed)} owed, '
             + (f'held back until {day_text(now["held_until"])}' if not now['due_paise'] else
                _days_late(now['due_date'], today) if now['due_date'] < today else f'due {day_text(now["due_date"])}')
             + (f' ({_rs(now["held_paise"])} of it held back until {day_text(now["held_until"])})' if now['held_paise'] and now['due_paise'] else '')
             for inv, name, owed, now in found[:10]]
    if len(found) > 10:
        lines.append(f'{len(found) - 10} more are not listed here.')
    return _reply('Unpaid invoices:\n' + '\n'.join(lines) + f'\nTotal still owed on unpaid invoices: {_rs(sum(o for _, _, o, _now in found))}. '
                  'Say "remind invoice <number>" for a ready message.')


def _overdue(db, user) -> dict:
    if not _may(user, 'overdue_invoices'):
        return _no('client invoices')
    today = local_today().isoformat()
    lines, total = [], 0
    for inv, name, _owed, now in _owed_invoices(db, SalesInvoice.due_date < today):
        if not now['due_paise'] or now['due_date'] >= today:      # only retention is left, and its day has not come
            continue
        total += now['due_paise']
        if len(lines) < 10:
            lines.append(f'- {inv.invoice_number} ({name}): {_rs(now["due_paise"])} owed, {_days_late(now["due_date"], today)}')
    if not lines:
        return _reply('No client invoice is overdue.')
    return _reply('Overdue invoices:\n' + '\n'.join(lines) + f'\nTotal still owed on overdue invoices: {_rs(total)}. '
                  'Say "remind invoice <number>" for a ready message.')


def _work_hub(db, user, message: str) -> dict:
    """Read-only answers from the Work hub, with the same project access the screen applies. Changes stay on the screen."""
    if not _may(user, 'work_hub'):
        return _no('the Work hub')
    from . import work_mgmt_routes as W
    low = message.lower()
    link = {'label': 'Open the Work hub', 'view': 'workmgmt', 'kind': 'screen'}
    if 'revision' in low and 'drawing' in low:
        rows = [d for d in W.list_drawings(None, user, db)['drawings'] if d['status'] == 'revision_requested']
        if not rows:
            return _reply('No drawing is waiting for revision.', [link])
        lines = [f"- {d['drawing_no']} {d['title']} ({d['project_name']}) - assigned to {d['revision_assignee_name'] or 'nobody yet'}" for d in rows[:10]]
        return _reply('Drawings waiting for revision:\n' + '\n'.join(lines), [link])
    if re.search(r'\b(?:rfis?|submittals?)\b', low):
        rows = [r for r in W.list_rfis(None, user, db)['rfis'] if r['status'] in ('open', 'answered')]
        if not rows:
            return _reply('No RFI or submittal is open.', [link])
        lines = [f"- {r['rfi_no']} ({r['kind']}) {r['title']} - {r['project_name']}, {r['status']}" + (f", due {r['due_date']}" if r['due_date'] else '') for r in rows[:10]]
        return _reply('Open RFIs and submittals:\n' + '\n'.join(lines), [link])
    if 'leave' in low:
        if user.role not in W.APPROVER_ROLES:
            return _reply('Only an Admin or Manager can review leave. You can see and request your own leave on the Work hub.', [link])
        rows = [r for r in W.list_leave(user, db)['leave'] if r['status'] == 'pending']
        if not rows:
            return _reply('No leave request is waiting for review.', [link])
        lines = [f"- {r['user_name']}: {r['kind']} {r['from_date']} to {r['to_date']}" for r in rows[:10]]
        return _reply('Leave waiting for review (approve or reject on the Work hub):\n' + '\n'.join(lines), [link])
    rows = W.list_filtered_tasks(7, user=user, db=db)['tasks']
    if not rows:
        return _reply('No task is due in the next 7 days.', [link])
    today = local_today().isoformat()
    late = [t for t in rows if t['due_date'] < today]
    coming = [t for t in rows if t['due_date'] >= today]
    lines = [f"- {t['title']} ({t['project_name']}) - {t['assignee'] or 'unassigned'}, due {t['due_date']}" for t in coming[:10]]
    said = f'{len(coming)} task{"" if len(coming) == 1 else "s"} due in the next 7 days' + (':\n' + '\n'.join(lines) if coming else '.')
    if len(coming) > 10:
        said += f'\n{len(coming) - 10} more are not listed here.'
    if late:
        said += f'\n{len(late)} more {"is" if len(late) == 1 else "are"} already overdue. Say "show overdue tasks" to see {"it" if len(late) == 1 else "them"}.'
    return _reply(said, [link])


def _remind(db, user, match) -> dict:
    if not _may(user, 'remind_client'):
        return _no('client reminders')
    from .retention import invoice_position
    from .sales_receipts import invoice_outstanding
    ref = match.group('ref')
    inv, err = _find(db, user, 'sales_invoice', ref)
    if err:
        return err
    now = invoice_position(db, inv, invoice_outstanding(db, inv.id), local_today().isoformat())
    client = db.get(Party, inv.client_id)
    company = db.get(AccountingEntity, inv.entity_id)
    subject, body = compose_message('invoice', party=client.name if client else '', company=company.name if company else '',
                                    number=inv.invoice_number, total=inv.total_paise, owed=now['due_paise'], due_date=now['due_date'],
                                    today=local_today().isoformat(), held=now['held_paise'], held_until=now['held_until'])
    share = share_block(client, subject, body)
    links = [{'label': f'WhatsApp {share["party_name"]}', 'href': share['whatsapp_url'], 'kind': 'external'}] if share['whatsapp_url'] else []
    if share['email_url']:
        links.append({'label': f'Email {share["party_name"]}', 'href': share['email_url'], 'kind': 'external'})
    links.append(_pdf_link(f'Open invoice {ref} PDF', PDF_PATH['sales_invoice'].format(id=inv.id)))
    note = '' if links[:-1] else ' This client has no phone or email saved, so copy the message.'
    return _reply(f'Message for {share["party_name"]} (nothing is sent until you press send in your own app):{note}\n\n{subject}\n\n{body}', links)


def _find_amount(db, user, match) -> dict:
    if not _may(user, 'find_by_amount'):
        return _no('looking up invoices and bills')
    from .bookkeeping_find import find_money, parse_amount_query
    amt = match.group('amt')
    if parse_amount_query(amt) is None:
        return _reply('I could not read that amount. Try "find 1180" or "find 1,180.50".')
    hits = find_money(db, user, amt)
    if not hits:
        return _reply(f'Nothing matches {amt} exactly (invoice totals, bill totals, receipts and payments).')
    links = []
    for h in hits[:5]:
        href = (PDF_PATH['sales_invoice'] if h['type'] == 'invoice' else PDF_PATH['supplier_bill']).format(id=h['id'])
        links.append(_pdf_link(f"Open {h['title']} PDF", href))
    return _reply('Found:\n' + '\n'.join(f"- {h['title']}: {h['detail']}" for h in hits), links)


def _recurring_list(db, user) -> dict:
    if not _may(user, 'recurring_entries'):
        return _no('recurring entries')
    from .db import FinanceRecurringEntry
    from .books_extras import recurring_entry_stopped
    rows = list(db.scalars(select(FinanceRecurringEntry).where(FinanceRecurringEntry.active.is_(True), ~recurring_entry_stopped()).order_by(FinanceRecurringEntry.next_run_date)))
    if not rows:
        return _reply('No recurring entries are set up. They are created on the Books screen and approved like any other change.')
    return _reply('Recurring entries:\n' + '\n'.join(f'- {r.title} ({r.entry_kind.replace("_", " ")}, {r.cadence}): next due {r.next_run_date}' for r in rows)
                  + '\nSay "generate recurring <title>" to make the next draft for approval.')


def _recurring_draft(db, user, title):
    if not _may(user, 'draft_recurring_entry'):
        return _no('drafting recurring entries')
    import uuid
    from .db import FinanceRecurringEntry
    from .recurring_budgets import ENTRY_KIND_TO_ITEM
    title = title.strip().strip('"\'')
    from .books_extras import recurring_entry_stopped
    rows = [r for r in db.scalars(select(FinanceRecurringEntry).where(FinanceRecurringEntry.active.is_(True), ~recurring_entry_stopped()))
            if r.title.casefold() == title.casefold()]
    if len(rows) != 1:
        return _reply('Which recurring entry? Say "show recurring entries" and use its title exactly.')
    entry = rows[0]
    kind = ENTRY_KIND_TO_ITEM[entry.entry_kind]
    payload = dict(entry.payload_json or {})
    if kind == 'finance_manual_journal' and 'idempotency_key' not in payload:
        payload['idempotency_key'] = f'rec:{entry.id}:{uuid.uuid4().hex[:12]}'
    return kind, payload, [], f'Draft made from the recurring entry "{entry.title}". Nothing has been posted.'


def _bank_lines(db, user) -> dict:
    if not _may(user, 'bank_lines'):
        return _no('bank statements')
    from .bank_feed import bank_feed_for_bank
    from .db import RegisteredBank
    from .bank_periods import visible_bank_ids
    seen = visible_bank_ids(db, user)
    lines, total = [], 0
    for bank in db.scalars(select(RegisteredBank).order_by(RegisteredBank.id)):
        if bank.id not in seen:
            continue
        feed = bank_feed_for_bank(db, bank.id)
        for row in feed['uncategorised']:
            total += 1
            if len(lines) < 8:
                matches = len(row.get('match_suggestions') or []) + (1 if row.get('rule_suggestion') else 0)
                amount = row.get('signed_amount_paise', 0)
                lines.append(f'- {bank.display_name} {row.get("booking_date", "")}: {("in " if amount > 0 else "out ")}{_rs(abs(amount))} '
                             f'{row.get("statement_reference", "")} ({matches} possible match{"" if matches == 1 else "es"})')
    if not total:
        return _reply('Every bank statement line is matched.')
    return _reply(f'{total} bank line{"" if total == 1 else "s"} not matched yet:\n' + '\n'.join(lines) +
                  '\nMatching is done on the Banking screen, where each match is approved.',
                  [{'label': 'Open Bank feed', 'view': 'bankfeed', 'kind': 'screen'}])


def _month_end(db, user, message) -> dict:
    if not _may(user, 'month_end'):
        return _no('the month-end checklist')
    from .month_end import month_checklist
    ent = db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)).all()
    if not ent:
        return _reply('No company is set up yet.')
    m = MONTH.search(message)
    today = local_today().isoformat()
    month = f'{m.group(1)}-{m.group(2)}' if m else today[:7]
    out = []
    for company in ent[:3]:
        res = month_checklist(db, company.id, month, today)
        out.append(f'{company.name}, {month}:\n' + '\n'.join(
            f'- [{"check" if i["status"] == "attention" else "ok"}] {i["label"]}: {i["detail"]}' for i in res['items']))
    return _reply('\n\n'.join(out) + '\nThis only reads; closing a month is a separate approved step.',
                  [{'label': 'Open Month-end checklist', 'view': 'monthend', 'kind': 'screen'}])


def _copy_doc(db, user, match) -> dict:
    if not _may(user, 'copy_document'):
        return _no('copying bills and invoices')
    doc = 'sales_invoice' if match.group('invoice') else 'supplier_bill'
    ref = match.group('ref')
    record, err = _find(db, user, doc, ref)
    if err:
        return err
    what = 'invoice' if doc == 'sales_invoice' else 'bill'
    return _reply(f'Press the button to open a new {what} with the items from {what} {ref} filled in. You enter the new number and dates, '
                  'and nothing is saved until you send it for approval.',
                  [{'label': f'Copy {what} {ref} as new', 'kind': 'copy', 'what': what, 'id': record.id}])


WHAT_CAN = re.compile(r'^\s*(?:please\s+)?(?:what can (?:you|i)(?: do| ask| say)?|what (?:do|can) you (?:do|know)|what are you able to do|'
                      r'list (?:your |the )?(?:actions|abilities|commands)|show (?:me )?(?:what you can do|your abilities))\b', re.I)
SECRET_PATTERNS = (
    ('key', re.compile(r'\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}|\bAIza[0-9A-Za-z_-]{30,}')),
    ('key', re.compile(r'\b(?:api[ _-]?key|secret|token)\s*(?:is|=|:)\s*\S{12,}', re.I)),
    ('password', re.compile(r'\b(?:my\s+|the\s+|new\s+)?password\s*(?:is|=|:)\s*\S+', re.I)),
    ('code', re.compile(r'\b(?:otp|2fa|two[- ]factor|verification|recovery|login)\s*(?:code|pin)?\s*(?:is|=|:)?\s*\d{6,8}\b', re.I)),
)


def secret_reply(user, message: str) -> dict | None:
    """If a message has a password, API key or sign-in code in it, the reply to send INSTEAD of saving it.
    The message is not stored: chat history is permanent, so a secret must never reach it."""
    kind = next((k for k, pattern in SECRET_PATTERNS if pattern.search(message or '')), None)
    if kind is None:
        return None
    if kind == 'key':
        where = ('AI settings', 'settings', 'admin')
    else:
        where = ('My account', 'account', None)
    label, view, only = where
    text = ('That looks like a ' + {'key': 'key or secret', 'password': 'password', 'code': 'sign-in code'}[kind] +
            '. I did not save it, and please do not type these in chat. ')
    if only and user.role != only:
        return {'text': text + 'Ask the Admin to add it on the ' + label + ' screen.', 'links': []}
    return {'text': text + f'Use the {label} screen instead.', 'links': [{'label': f'Open {label}', 'view': view, 'kind': 'screen'}]}


def _capabilities(db, user) -> dict:
    mine = actions_for(user)
    groups = {'read': 'Things you can ask about', 'draft': 'Requests about changes',
              'screen': 'Open a screen for you'}
    lines = [f'Here are topics you can ask about as {user.role.replace("_", " ")}. '
             'Some requests can be answered or drafted here; others open a page. '
             'Changes must be approved before they are saved.']
    for kind, title in groups.items():
        rows = [a for a in mine if a['kind'] == kind and a['key'] != 'capabilities']
        if rows:
            lines.append(f'\n{title}:')
            lines += [f'- {a["label"]}' + (f' (for example: "{a["example"]}")' if a.get('example') else '') for a in rows]
    older = legacy_for(user)
    if older:
        lines.append('\nAlso, in plain sentences: ' + ', '.join(x['label'].lower() for x in older) + '.')
    screens = screens_for(user)
    if screens:
        lines.append('\nSettings are never changed from chat; I give you a button to: ' + ', '.join(x['label'] for x in screens) + '.')
    lines.append('\nI only do what your role allows. For anything not listed, use its screen from the menu.')
    return _reply('\n'.join(lines), [{'label': f'Open {x["label"]}', 'view': x['view'], 'kind': 'screen'} for x in screens][:3])


def _screen_reply(db, user, message) -> dict | None:
    """Sensitive screens: a link for a person whose role may open them; never a change made from chat."""
    for key, view, label, roles, words in SCREENS:
        if not re.search(r'\b(?:' + words + r')\b', message, re.I):
            continue
        asks = SCREEN_ASK.match(message) or (key == 'pdf_look' and PDF_LOOK_QUESTION.search(message))
        if not asks:
            continue
        if user.role not in roles:
            return _reply(f'Only the Admin can open {label}. Ask the Admin to make that change.')
        text = f'{label} is changed on its own screen, not in chat, so nothing is changed here.'
        if key == 'pdf_look':
            from .pdf_branding import load_brand
            b = load_brand(db)
            text = (f'PDFs currently use the colour {b["colour"]}, {"a logo" if b["logo_png_base64"] else "no logo"}'
                    f'{", the name " + b["display_name"] if b["display_name"] else ""}. Change it on the {label} screen; nothing is changed from chat.')
        return _reply(text, [{'label': f'Open {label}', 'view': view, 'kind': 'screen'}])
    return None


INVOICE_ONLY = re.compile(r'^\s*(?:(?:it\'?s|it is|for)\s+)?(?:(?:the\s+)?invoice\s+)?' + NUMBER + REF + r'\s*\.?\s*$', re.I)
RECEIPT_SAID = ('amount_paise', 'amount_rupees', 'deposit_account', 'reference', 'receipt_date')


def _receipt_said(fields: dict) -> dict:
    """What a receipt conversation has been told so far, short enough to keep on the conversation."""
    return {key: (value[:300] if isinstance(value, str) else value) for key, value in fields.items()
            if key in RECEIPT_SAID and isinstance(value, (str, int)) and value != ''}


def receipt_from_number(db, user, said: dict, message: str, source_id: int):
    """The reply to "Which invoice?" when it is only an invoice number; None for anything else."""
    found = INVOICE_ONLY.match(message)
    if not found or not _may(user, 'record_client_receipt'):
        return None
    ref = found.group('ref')
    if not re.search(r'[A-Za-z]', ref) and _find(db, user, 'sales_invoice', ref)[1]:
        return None     # a bare number that is no invoice may be the amount: leave it to the ordinary reading
    return _validate_and_build_receipt_draft(db, user, {**said, 'invoice_number': ref}, source_id)


def _validate_and_build_receipt_draft(db, user, fields: dict, source_id: int):
    """Generic draft-and-ask validator for record_client_receipt using SalesReceiptIn.

    Used by both the offline phrase matcher and the AI {action, fields} path so both enforce
    the exact same role, access, Pydantic model, and outstanding-balance checks.
    """
    if not _may(user, 'record_client_receipt'):
        return _no('recording client receipts')
    fields = dict(fields or {})
    if fields.get('tds_paise') or fields.get('tds_account_id') or fields.get('has_tds'):
        return _reply('Receipts with client TDS are recorded on the Receipts screen, where the TDS account is chosen.',
                      [{'label': 'Open Receipts', 'view': 'receipts', 'kind': 'screen'}])
    from pydantic import ValidationError
    from .paid_through import list_accounts
    from .sales_receipts import invoice_outstanding
    from .sales_routes import SalesReceiptIn

    inv = None
    ref = str(fields.get('invoice_number') or fields.get('invoice_ref') or '').strip()
    if fields.get('invoice_id') is not None:
        try:
            inv = db.get(SalesInvoice, int(fields['invoice_id']))
        except (TypeError, ValueError):
            inv = None
        if inv is None:
            return _reply('I could not find that invoice. Check the invoice number as it appears on the document.')
        ref = inv.invoice_number
    elif ref:
        inv, err = _find(db, user, 'sales_invoice', ref)
        if err:
            return {**err, 'clarify_receipt': _receipt_said(fields)}

    amount = fields.get('amount_paise')
    if amount is None and fields.get('amount_rupees') is not None:
        # The one money reader the chat uses everywhere: knows lakh and crore, and has no float rounding.
        from .providers import parse_money
        amount = parse_money(fields['amount_rupees'])
    if amount is not None:
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            amount = None

    deposit = None
    if inv is not None:
        accounts = [a for a in list_accounts(db, inv.entity_id, user) if a.get('kind') in ('bank', 'cash')]
        if fields.get('deposit_account_id') is not None:
            try:
                did = int(fields['deposit_account_id'])
                deposit = next((a for a in accounts if a['id'] == did), None)
            except (TypeError, ValueError):
                deposit = None
        elif fields.get('deposit_account'):
            dname = str(fields['deposit_account']).strip()
            named = [a for a in accounts if a['name'].casefold() == dname.casefold()
                     or re.search(r'(?<!\w)' + re.escape(a['name']) + r'(?!\w)', dname, re.I)]
            deposit = named[0] if len(named) == 1 else None
        elif len(accounts) == 1:
            deposit = accounts[0]

    reference = str(fields.get('reference') or '').strip()
    receipt_date = str(fields.get('receipt_date') or local_today().isoformat()).strip()

    asks, missing_keys = [], []
    if inv is None:
        asks.append('Which invoice is this receipt for?' + _open_invoice_choices(db, user))
        missing_keys.append('invoice_number')
    if not amount or amount <= 0:
        asks.append('How much was received?')
        missing_keys.append('amount_paise')
    if inv is not None and deposit is None:
        asks.append('Which bank or cash account received it? Name it as it appears in Books.')
        missing_keys.append('deposit_account')
    if not reference:
        asks.append('What is the payment reference (UTR or cheque number)? Say "ref ..." with it.')
        missing_keys.append('reference')
    if asks:
        ex_ref = ref or 'INV-12'
        result = _reply(' '.join(asks) + f' Example: "received 5000 on invoice {ex_ref} ref UTR123 into <account>".',
                        questions=missing_keys)
        if inv is None:   # #216: remember what was said, so a reply of just the invoice number carries it on
            result['clarify_receipt'] = _receipt_said(fields)
        return result

    try:
        validated = SalesReceiptIn.model_validate({
            'invoice_id': inv.id,
            'deposit_account_id': deposit['id'],
            'tds_account_id': None,
            'amount_paise': amount,
            'tds_paise': 0,
            'receipt_date': receipt_date,
            'reference': reference,
            'request_key': f'ask-receipt:{source_id}',
        })
    except ValidationError as err:
        first = err.errors()[0]
        return _reply(f'Could not draft the receipt: {first.get("msg", "invalid details")}. Nothing was drafted.')

    owed = invoice_outstanding(db, inv.id)
    if validated.amount_paise > owed:
        return _reply(f'That is more than the {_rs(owed)} still owed on invoice {ref}. Nothing was drafted.')

    data = {
        'invoice_id': validated.invoice_id,
        'deposit_account_id': validated.deposit_account_id,
        'tds_account_id': validated.tds_account_id,
        'amount_paise': validated.amount_paise,
        'tds_paise': validated.tds_paise,
        'receipt_date': validated.receipt_date,
        'reference': validated.reference,
        'idempotency_key': validated.request_key,
    }
    return 'sales_receipt', data, [], 'Receipt drafted for review. Nothing has been posted.'


def _open_invoice_choices(db, user, limit: int = 5) -> str:
    """' Open invoices: INV-1 (Client, ₹x owed), ...' for the invoices this person may see, or ''."""
    from .sales_receipts import invoice_outstanding
    allowed = visible_project_ids(db, user)
    gone = set(db.scalars(select(FinanceReversal.original_journal_id)))
    rows = db.scalars(select(SalesInvoice).where(SalesInvoice.journal_id.is_not(None))
                      .order_by(SalesInvoice.invoice_date.desc(), SalesInvoice.id.desc()))
    picks = []
    for inv in rows:
        if inv.journal_id in gone or (allowed is not None and inv.project_id not in allowed):
            continue
        owed = invoice_outstanding(db, inv.id)
        if owed <= 0:
            continue
        client = db.get(Party, inv.client_id)
        picks.append(f'{inv.invoice_number} ({client.name if client else "client"}, {_rs(owed)} owed)')
        if len(picks) == limit:
            break
    return (' Open invoices: ' + '; '.join(picks) + '.') if picks else ''


# Payment requests that leave out a detail: chat asks for it instead of refusing the message.
INVOICE_IN_TEXT = re.compile(r'\binvoice\s*(?:no\.?|number|#)?\s*[:#]?\s*(?P<ref>(?=[\w./-]*\d)[\w./-]+)|(?<![\w-])(?P<code>inv[\w./-]*\d[\w./-]*)', re.I)
PAYMENT_BARE = re.compile(r'^\s*(?:please\s+)?(?:record|log|add|enter|make)\s+(?:a\s+|the\s+|new\s+)?payments?\s*[.!?]?\s*$', re.I)
CLIENT_PAYMENT_LOOSE = re.compile(
    r'^\s*(?:please\s+)?(?:'
    r'(?:record|log|add|enter)\s+(?:a\s+|the\s+)?(?:client|customer)\s+(?:receipt|payment)\b'
    r'|(?:record|log|add|enter)\s+(?:a\s+|the\s+)?(?:receipt|payment)\s+(?:made\s+|received\s+|sent\s+)?(?:by|from)\b'
    r'|(?:the\s+|a\s+|our\s+)?(?:client|customer)\s+(?:has\s+)?(?:paid|sent|transferred)\b'
    r'|received\s+(?:a\s+)?(?:payment|money|₹\s*\d|rs\.?\s*\d|\d).*\bfrom\b'
    r'|got\s+(?:a\s+)?payment\b'
    r')', re.I)
SUPPLIER_PAYMENT_LOOSE = re.compile(
    r'^\s*(?:please\s+)?(?:'
    r'(?:pay|settle)\s+(?:the\s+|a\s+)?(?:(?:supplier|vendor)\s+)?bill'
    r'|(?:record|log|add|enter|make)\s+(?:a\s+|the\s+)?(?:supplier|vendor)\s+payment'
    r'|(?:record|log|add|enter|make)\s+(?:a\s+|the\s+)?payment\s+(?:to|for)\s+(?:the\s+|a\s+)?(?:supplier|vendor|bill)'
    r'|(?:pay|paid)\s+(?:the\s+|a\s+)?(?:supplier|vendor)'
    r')\b[^\d]*$', re.I)


def _which_bill(user) -> dict:
    if not _may(user, 'bill_payment_draft'):
        return _no('paying supplier bills')
    return _reply('Which supplier bill is this payment for? Tell me its bill number, the amount, the bank or cash account '
                  f'it was paid from and the payment reference. Example: "{EXAMPLES["bill_payment_draft"]}".',
                  [{'label': 'Open Books', 'view': 'books', 'kind': 'screen'}], questions=['bill_number'])


def _which_direction(user) -> dict:
    may_receive, may_pay = _may(user, 'record_client_receipt'), _may(user, 'bill_payment_draft')
    if not (may_receive or may_pay):
        return _no('recording payments')
    if not may_pay:
        return _receipt_ask_reply(user)
    if not may_receive:
        return _which_bill(user)
    return _reply('Is this money received from a client, or a payment to a supplier? '
                  f'For a client say for example "{EXAMPLES["record_client_receipt"]}"; '
                  f'for a supplier say for example "{EXAMPLES["bill_payment_draft"]}".',
                  questions=['payment_direction'])


def _receipt_ask_reply(user) -> dict:
    return _reply('Which invoice is this client payment for, and how much was received? '
                  f'Example: "{EXAMPLES["record_client_receipt"]}".', questions=['invoice_number'])


def _loose_receipt(db, user, message: str, source_id: int):
    """A client payment said without its invoice (or other details): ask for what is missing."""
    if not _may(user, 'record_client_receipt'):
        return _no('recording client receipts')
    invoice = INVOICE_IN_TEXT.search(message)
    ref = REFERENCE.search(message)
    stripped = REFERENCE.sub(' ', INVOICE_IN_TEXT.sub(' ', message))
    slots = read_entry(stripped, [], local_today())
    return _validate_and_build_receipt_draft(db, user, {
        'invoice_number': (invoice.group('ref') or invoice.group('code')) if invoice else '',
        'amount_paise': slots.get('amount'),
        'deposit_account': message,
        'reference': ref.group('ref') if ref else '',
        'receipt_date': slots.get('date') or local_today().isoformat(),
    }, source_id)


SUPPLIER_WORDS = re.compile(r'\b(?:supplier|vendor|bill|purchase|po)\b', re.I)
CLIENT_WORDS = re.compile(r'\b(?:client|customer|receipt|received|invoice)\b', re.I)


def retired_payment_reply(db, user, data: dict | None, message: str, source_id: int):
    """The AI picked the retired tracker kind `record_payment`. Send it to today's flow, which asks for any missing detail.

    Returns a reply dict or a draft tuple, like run_ai_action. Never trusts the AI's fields: the receipt validator
    re-checks role, invoice, account and amount."""
    data = data if isinstance(data, dict) else {}
    supplier = data.get('cost_id') or data.get('bill_number') or SUPPLIER_WORDS.search(message)
    client = data.get('invoice_number') or data.get('invoice_id') or CLIENT_WORDS.search(message)
    if supplier and not client:
        return _which_bill(user)
    if not client:
        return _which_direction(user)
    fields = {k: data[k] for k in ('invoice_number', 'invoice_id', 'amount_paise', 'deposit_account', 'reference')
              if data.get(k) not in (None, '')}
    if data.get('date') or data.get('receipt_date'):
        fields['receipt_date'] = data.get('receipt_date') or data.get('date')
    return run_ai_action(db, user, 'record_client_receipt', fields, source_id)


def loose_payment_reply(db, user, message: str, source_id: int):
    """A payment said without the details a draft needs. Runs after the plain-language Books entry (chart_card)
    had its turn, so it only fills the gap: it asks for the invoice, bill or direction instead of giving up.
    None when the message is not such a payment."""
    msg = message.strip()
    if PAYMENT_BARE.match(msg):
        return _which_direction(user)
    if SUPPLIER_PAYMENT_LOOSE.match(msg):
        return _which_bill(user)
    if CLIENT_PAYMENT_LOOSE.match(msg) and not SUPPLIER_WORDS.search(msg):
        return _loose_receipt(db, user, msg, source_id)
    return None


def _receipt_draft(db, user, message, source_id):
    """Client receipt against one invoice. Returns (kind, data, questions, said) or a text reply."""
    if not _may(user, 'record_client_receipt'):
        return _no('recording client receipts')
    if TDS_WORD.search(message):
        return _reply('Receipts with client TDS are recorded on the Receipts screen, where the TDS account is chosen.',
                      [{'label': 'Open Receipts', 'view': 'receipts', 'kind': 'screen'}])
    ref = RECEIPT_REQUEST.match(message).group('ref')
    stripped = REFERENCE.sub(' ', re.sub(r'\binvoice\s+' + NUMBER + re.escape(ref), ' ', message, flags=re.I))
    slots = read_entry(stripped, [], local_today())
    ref_match = REFERENCE.search(message)
    return _validate_and_build_receipt_draft(db, user, {
        'invoice_number': ref,
        'amount_paise': slots.get('amount'),
        'deposit_account': message,
        'reference': ref_match.group('ref') if ref_match else '',
        'receipt_date': slots.get('date') or local_today().isoformat(),
    }, source_id)


def run_ai_action(db, user, action_key: str, fields: dict | None, source_id: int):
    """Server-side dispatcher for AI-chosen {action, fields}.

    Never trusts the AI: re-checks that the action exists and that user.role is allowed.
    Returns either a reply dict {'text', 'links', ...} or a draft tuple (kind, data, questions, said).
    """
    key = str(action_key or '').strip()
    action = next((a for a in ACTIONS if a['key'] == key), None)
    if action is None:
        result = _reply('I cannot run that action. Ask "what can you do" to see what is available for your role.')
        result['gap'] = {'reason': 'unsupported', 'action': 'unknown', 'report': 'unknown'}
        return result
    if fields is not None and not isinstance(fields, dict):
        return _reply('I could not understand the details. Please try asking again.')
    if not _may(user, key):
        result = _no(action['label'].lower())
        result['gap'] = {'reason': 'access_denied', 'action': key, 'report': (fields or {}).get('report')}
        return result
    fields = dict(fields or {})
    from . import chat_structured_drafts as structured

    if structured.enabled() and key == 'site_expense_draft':
        try:
            return structured.prepare_site_expense(db, user, fields, source_id)
        except ValueError as error:
            return _reply(str(error))
    if key == 'record_client_receipt':
        return _validate_and_build_receipt_draft(db, user, fields, source_id)
    if key in ('request_own_leave', 'people_leave_draft'):
        from .chat_screens import fallback
        return fallback(key, user)
    if structured.enabled() and key in structured.OPERATIONS:
        if not structured.available_for(key, user):
            return _no(action['label'].lower())
        try:
            return structured.prepare(key, fields, source_id)
        except ValueError as error:
            return _reply(str(error))
    if key == 'capabilities':
        return _capabilities(db, user)
    if key == 'overdue_invoices':
        return _overdue(db, user)
    if key == 'work_hub':
        return _work_hub(db, user, str(fields.get('question') or EXAMPLES['work_hub']))
    if key == 'recurring_entries':
        return _recurring_list(db, user)
    if key == 'draft_recurring_entry' and structured.enabled():
        title = fields.get('title')
        if not isinstance(title, str) or not title.strip() or len(title) > 150:
            return _reply('Which recurring entry should be drafted? Enter its title.')
        return _recurring_draft(db, user, title)
    if key == 'bank_lines':
        return _bank_lines(db, user)
    if key == 'month_end':
        return _month_end(db, user, str(fields.get('month') or ''))
    if key == 'go_to_screen':
        target = str(fields.get('screen') or fields.get('label') or '').strip()
        for skey, view, label, roles, _ in SCREENS:
            if target.casefold() in (skey.casefold(), view.casefold(), label.casefold()):
                if user.role not in roles:
                    return _reply(f'Only the Admin can open {label}. Ask the Admin to make that change.')
                result = _reply(f'{label} is changed on its own screen, not in chat, so nothing is changed here.',
                                [{'label': f'Open {label}', 'view': view, 'kind': 'screen'}])
                result['gap'] = {'reason': 'page_only', 'action': key}
                return result
        return _reply('I could not match that settings screen. Ask "what can you do" to see available screens.')
    from .chat_actions_finance import dispatch_finance_action
    fin = dispatch_finance_action(db, user, key, fields, source_id)
    if fin is not None:
        return fin
    from .chat_actions_ops import dispatch_ops_action
    ops = dispatch_ops_action(db, user, key, fields, source_id)
    if ops is not None:
        return ops
    from .chat_screens import fallback
    result = fallback(key, user)
    result['gap'] = {'reason': 'unsupported', 'action': key, 'report': fields.get('report')}
    return result


SALES_SUMMARY_Q = re.compile(r'^\s*(?:please\s+)?(?:show|give|what is)\b.*\bsales summary\b', re.I)
QUOTES_LIST_Q = re.compile(r'^\s*(?:please\s+)?(?:show|list|what are)\b.*\b(?:quotations?|quotes?)\b', re.I)
BILLS_DUE_Q = re.compile(r'^\s*(?:please\s+)?(?:(?:show|list|which|what(?: are)?)\s+)?(?:the\s+)?(?:supplier\s+)?bills? (?:(?:is|are|fall|falls)\s+)?due(?:\s+(?:this week|next seven days|next 7 days))?\s*[?.!]*\s*$', re.I)
MY_PETTY_CASH_Q = re.compile(r'^\s*(?:please\s+)?(?:show|what(?:\'s| is))\b.*\b(?:my petty cash|company owes me|my reimbursements?)\b', re.I)
PNL_OR_TB_Q = re.compile(r'^\s*(?:please\s+)?(?:show|give|what is)\s+(?:me\s+)?(?:the\s+)?(?P<kind>profit and loss|p&l|balance sheet|gstr-?[13]b?|tds register)(?:\s+for\s+(?P<company>[^?.!]{1,150}))?\s*[?.!]*\s*$', re.I)
PERIOD_TAX_Q = re.compile(r'^\s*(?:please\s+)?(?:show|list|check)\b.*\b(?:period locks?|tax rules?)\b', re.I)
MY_PROJECTS_Q = re.compile(r'^\s*(?:please\s+)?(?:show|list)\b.*\bmy projects\b', re.I)
MY_TASKS_Q = re.compile(r'^\s*(?:please\s+)?(?:show|list)\b.*\bmy open tasks\b', re.I)
WAITING_APPROVALS_Q = re.compile(r'^\s*(?:please\s+)?(?:show|list)\b.*\b(?:waiting change requests?|pending approvals?)\b', re.I)
RECORD_TYPES_Q = re.compile(r'^\s*(?:please\s+)?(?:show|list)\b.*\brecord types\b', re.I)
PROJECT_MONEY_Q = re.compile(r'^\s*(?:please\s+)?(?:show|give)\s+(?:me\s+)?(?:the\s+)?project\s+(?:accounting|money)(?:\s+summary)?'
                             r'(?:\s+(?:for|of)\s+(?P<project>[^?!]{1,200}?))?\s*[?.!]*\s*$', re.I)
OPS_READ_Q = re.compile(r'^\s*(?:please\s+)?(?:show|check)\s+(?:the\s+)?(?P<kind>project budget|team workload)\s*[?.!]?\s*$', re.I)


def is_action_message(message: str) -> bool:
    """True when the message has the shape of one of the actions above (no database, no access check).
    The chat screen uses it so these messages go straight to chat and are not first treated as report questions."""
    msg = message.strip()
    from .chat_converse import smalltalk_reply
    if smalltalk_reply(msg):
        return True
    if OPS_READ_Q.fullmatch(msg) or PROJECT_MONEY_Q.fullmatch(msg):
        return True
    from .chat_capabilities import ambiguous_report_request, parse_report_request
    from .chat_gaps import GAP_QUESTION
    from .chat_app_help import CREATE_LOCATION, VENDOR_QUESTION, report_location_request
    from .chat_query import largest_supplier_request
    if largest_supplier_request(msg):
        return True
    if VENDOR_QUESTION.fullmatch(msg):
        return True
    if CREATE_LOCATION.fullmatch(msg):
        return True
    if report_location_request(msg):
        return True
    if GAP_QUESTION.fullmatch(msg):
        return True
    if parse_report_request(msg) or ambiguous_report_request(msg):
        return True
    if secret_reply(type('U', (), {'role': 'admin'})(), msg) is not None or WHAT_CAN.match(msg) or (OPEN_PDF.match(msg) or COPY_DOC.match(msg) or OPEN_STATEMENT.match(msg) or RECEIPT_REQUEST.match(msg) or PAYMENT_BARE.match(msg)
            or SUPPLIER_PAYMENT_LOOSE.match(msg) or (CLIENT_PAYMENT_LOOSE.match(msg) and not SUPPLIER_WORDS.search(msg)) or REMIND.match(msg) or HISTORY_Q.match(msg)
            or RECURRING_DRAFT.match(msg) or RECURRING_LIST.match(msg) or BANK_LINES.search(msg) or MONTH_END.search(msg) or FIND_AMOUNT.match(msg)
            or SALES_SUMMARY_Q.match(msg) or QUOTES_LIST_Q.match(msg) or BILLS_DUE_Q.match(msg) or MY_PETTY_CASH_Q.match(msg) or PNL_OR_TB_Q.match(msg) or PERIOD_TAX_Q.match(msg)
            or MY_PROJECTS_Q.match(msg) or MY_TASKS_Q.match(msg) or WAITING_APPROVALS_Q.match(msg) or RECORD_TYPES_Q.match(msg)):
        return True
    if WORK_Q.match(msg) or (OVERDUE.search(msg) and re.match(r'^\s*(?:please\s+)?(?:show|list|which|what|who|any|are there|give)\b', msg, re.I)):
        return True
    for _, _, _, _, words in SCREENS:
        if re.search(r'\b(?:' + words + r')\b', msg, re.I) and (SCREEN_ASK.match(msg) or PDF_LOOK_QUESTION.search(msg)):
            return True
    return False


def chat_action_reply(db, user, message: str, source_id: int):
    """None when the message is not one of these actions. Otherwise a reply dict {'text', 'links'} or a draft tuple."""
    msg = message.strip()
    from .chat_converse import smalltalk_reply
    smalltalk = smalltalk_reply(msg)
    if smalltalk:
        return _reply(smalltalk)
    money = PROJECT_MONEY_Q.fullmatch(msg)
    if money:
        return run_ai_action(db, user, 'books_project_accounting', {'project': money['project'] or ''}, source_id)
    ops_read = OPS_READ_Q.fullmatch(msg)
    if ops_read:
        key = 'project_budget_and_rates' if ops_read['kind'].casefold() == 'project budget' else 'time_workload_read'
        return run_ai_action(db, user, key, {}, source_id)
    from .chat_app_help import VENDOR_QUESTION, create_location, vendor_reply, report_location
    if VENDOR_QUESTION.fullmatch(msg):
        return vendor_reply(user)
    creation = create_location(msg, user)
    if creation:
        return creation
    location = report_location(msg, user)
    if location:
        return location
    from .chat_capabilities import CAPABILITIES, ambiguous_report_request, parse_report_request
    ambiguous = ambiguous_report_request(msg)
    if ambiguous:
        capability = CAPABILITIES[ambiguous]
        if user is None or user.role not in capability['roles']:
            return _no('viewing the ledger')
        choice = 'a bank' if ambiguous[1] == 'bank_book' else 'an account'
        return _reply(f"Is that a company or {choice}? Ask 'show {capability['phrase']}' and I will ask for the details.",
                      [{'label': 'Open Accounting and setup', 'view': 'ledger', 'kind': 'screen'}])
    report_request = parse_report_request(msg)
    if report_request:
        return run_ai_action(db, user, report_request[0], report_request[1], source_id)
    if WHAT_CAN.match(msg):
        return _capabilities(db, user)
    m = OPEN_PDF.match(msg)
    if m:
        return _open_pdf(db, user, m, msg)
    m = OPEN_STATEMENT.match(msg)
    if m:
        return _open_statement(db, user, m)
    if RECEIPT_REQUEST.match(msg):
        return _receipt_draft(db, user, msg, source_id)
    m = REMIND.match(msg)
    if m:
        return _remind(db, user, m)
    m = COPY_DOC.match(msg)
    if m:
        return _copy_doc(db, user, m)
    m = HISTORY_Q.match(msg)
    if m:
        return _payment_history(db, user, m)
    m = RECURRING_DRAFT.match(msg)
    if m and not RECURRING_LIST.match(msg):
        return _recurring_draft(db, user, m.group('title'))
    if RECURRING_LIST.match(msg):
        return _recurring_list(db, user)
    if BANK_LINES.search(msg):
        return _bank_lines(db, user)
    if MONTH_END.search(msg):
        return _month_end(db, user, msg)
    m = FIND_AMOUNT.match(msg)
    if m:
        return _find_amount(db, user, m)
    if BILLS_DUE_Q.match(msg):
        from .chat_actions_finance import handle_bills_due
        this_week = bool(re.search(r'\bthis week\b', msg, re.I))
        return handle_bills_due(db, user, week_only=this_week or bool(re.search(r'\bnext (?:seven|7) days\b', msg, re.I)), calendar_week=this_week)
    if WORK_Q.match(msg) and not re.search(r'\b(?:bills?|invoices?|payments?)\b', msg, re.I):   # money due is not a task
        return _work_hub(db, user, msg)
    if OVERDUE.search(msg) and re.match(r'^\s*(?:please\s+)?(?:show|list|which|what|who|any|are there|give)\b', msg, re.I):
        return _unpaid(db, user) if UNPAID.search(msg) and not re.search(r'\boverdue\b', msg, re.I) else _overdue(db, user)
    from .chat_actions_finance import (
        handle_bills_due, handle_books_report, handle_my_petty_cash_and_claims,
        handle_period_and_tax_read, handle_sales_quotes_list, handle_sales_summary,
    )
    if SALES_SUMMARY_Q.match(msg):
        return handle_sales_summary(db, user)
    if QUOTES_LIST_Q.match(msg):
        return handle_sales_quotes_list(db, user)
    if MY_PETTY_CASH_Q.match(msg):
        return handle_my_petty_cash_and_claims(db, user)
    m = PNL_OR_TB_Q.match(msg)
    if m:
        return handle_books_report(db, user, m.group('kind'), m.group('company'))
    if PERIOD_TAX_Q.match(msg):
        return handle_period_and_tax_read(db, user,
                                          include_periods=bool(re.search(r'\bperiod locks?\b', msg, re.I)),
                                          include_tax=bool(re.search(r'\btax rules?\b', msg, re.I)))
    from .chat_actions_ops import handle_projects_and_tasks, handle_record_types_read, handle_tickets_and_approvals
    if MY_PROJECTS_Q.match(msg):
        return handle_projects_and_tasks(db, user, 'projects')
    if MY_TASKS_Q.match(msg):
        return handle_projects_and_tasks(db, user, 'my_tasks')
    if WAITING_APPROVALS_Q.match(msg):
        return handle_tickets_and_approvals(db, user)
    if RECORD_TYPES_Q.match(msg):
        return handle_record_types_read(db, user)
    return _screen_reply(db, user, msg)
