"""Which parts of the application chat covers: every route gets exactly one label.

Plan: CHAT_EVERYTHING_PLAN.md. Labels:
- `ready`  chat can do it today; the detail names the chat action (`studioos/chat_actions.py`) or an older chat intent (`legacy:<intent>`).
- `link`   sensitive: chat only opens the screen (the detail is the screen's view name in the menu). Never changed from chat.
- `later`  planned; the detail is the phase (2 to 7) of the plan that makes it chat-ready.
- `never`  not for chat, with a one-line reason.
- `unsupported`  an older action name grouped this route, but its handler does not implement the operation.

`tests/test_chat_coverage.py` fails when a route has no label, when a label points at something that does not exist, when a
`ready` action's roles differ from its route's roles, and when the number of `later` routes is not the number recorded in
`tests/fixtures/chat_coverage_budget.json` (it must go down as phases land and may never go up).

Rules are tried in order; the first match wins. Each is tried against "METHOD /path" (for example "GET /api/sales/quotes").
"""
from __future__ import annotations

import re

READY, LINK, LATER, NEVER, UNSUPPORTED = 'ready', 'link', 'later', 'never', 'unsupported'

# Older chat actions (the AI's intents in studioos/main.py). Their roles are not written here: the tests ask the real
# authorize_intent() function who may use each one.
LEGACY_INTENTS = {
    'create_project': 'Create a project',
    'create_client': 'Add a client',
    'create_vendor': 'Add a supplier',
    'create_task': 'Create a task',
    'update_task': 'Update or complete a task',
    'record_cost': 'Record a cost',
    'site_update': 'Add a site report',
    'query_budget': 'Ask about a budget',
    'query_summary': 'Ask for the summary',
    'query_activity': 'Ask what happened',
}
# Supplier bill, purchase order and bill payment drafts are written in studioos/books_chat.py (keys in ACTIONS).

_FILE = 'File transfer happens on the screen (attach or open the file there).'

# (regex on "METHOD /path", label, detail)
RULES: tuple[tuple[str, str, object], ...] = (
    # ---- ready: chat actions in studioos/chat_actions.py ------------------------------------------------------------
    (r'^GET /api/(sales/(invoices|receipts|credit-notes|quotes)|books/(bills|purchase-orders|payments))/\{[a-z_]+\}/(pdf|remittance\.pdf)$', READY, 'open_pdf'),
    (r'^GET /api/books/parties/\{party_id\}/statement\.pdf$', READY, 'open_statement'),
    (r'^GET /api/sales/clients/\{client_id\}/statement\.pdf$', READY, 'open_client_statement'),
    (r'^GET /api/(books/bills|sales/invoices)/\{[a-z_]+\}/payment-history$', READY, 'payment_history'),
    (r'^GET /api/books/bills/\{bill_id\}/copy-template$', READY, 'copy_document'),
    (r'^GET /api/books/month-end$', READY, 'month_end'),
    (r'^GET /api/search$', READY, 'find_by_amount'),
    (r'^GET /api/books/recurring$', READY, 'recurring_entries'),
    (r'^POST /api/books/recurring/\{entry_id\}/generate-draft$', READY, 'draft_recurring_entry'),
    (r'^GET /api/books/bank-feed/\{bank_id\}$', READY, 'bank_lines'),
    (r'^POST /api/sales/receipts$', READY, 'record_client_receipt'),
    (r'^GET /api/sales/invoices$', READY, 'overdue_invoices'),
    (r'^POST /api/books/bills$', READY, 'supplier_bill_draft'),
    (r'^POST /api/books/pay-selected$', READY, 'bill_payment_draft'),
    # ---- ready: older chat intents ---------------------------------------------------------------------------------
    (r'^POST /api/projects$', READY, 'legacy:create_project'),
    (r'^POST /api/books/clients$', READY, 'legacy:create_client'),
    (r'^POST /api/books/vendors$', READY, 'legacy:create_vendor'),
    (r'^POST /api/tasks$', READY, 'legacy:create_task'),
    (r'^\w+ /api/tasks/\{task_id\}/complete$', READY, 'legacy:update_task'),
    (r'^POST /api/costs$', READY, 'legacy:record_cost'),
    (r'^POST /api/site-reports$', READY, 'legacy:site_update'),
    (r'^GET /api/budgets$', READY, 'legacy:query_budget'),
    (r'^GET /api/changes$', NEVER, 'A stamp the screens ask for to know when to read their data again; it holds nothing to answer with.'),
    (r'^GET /api/sales/next-numbers$', NEVER, 'The next free number for the invoice form; the draft itself picks one in chat.'),
    (r'^GET /api/summary$', READY, 'legacy:query_summary'),
    (r'^GET /api/activity$', READY, 'legacy:query_activity'),

    # ---- link: sensitive screens (chat opens the screen, never changes it) ---------------------------------------------
    (r'^\w+ /api/settings/pdf-branding(/preview\.pdf)?$', LINK, 'pdflook'),
    (r'^\w+ /api/settings/all(/history|/[a-z0-9_]+)?$', LINK, 'allsettings'),
    (r'^GET /api/work-mgmt/(options|milestones|drawings|rfis|tasks)$', READY, 'work_hub'),
    (r'^\w+ /api/work-mgmt(/.*)?$', LINK, 'workmgmt'),
    (r'^GET /api/my-work(/.*)?$', LINK, 'mywork'),
    (r'^\w+ /api/(tickets/policy|approval-limits)(/.*)?$', LINK, 'approvalrules'),
    (r'^POST /api/time/propose-settings$', LINK, 'worktime'),   # Settings -> Working time: the whole form as one request
    (r'^\w+ /api/users.*$', LINK, 'team'),
    (r'^(POST /api/attendance/check-in|GET /api/attendance/checkins/\{checkin_id\}/photo)$', NEVER, 'A check-in needs the phone\'s place and sometimes a selfie, taken by the person.'),
    (r'^(GET|POST|PUT) /api/attendance/(today|board|decide|office)$', LINK, 'attendance'),
    (r'^(GET /api/announcements/mine|POST /api/announcements/\{announcement_id\}/got-it)$', NEVER, 'Messages shown above Home; "Got it" is a tap by the person.'),
    (r'^(GET|POST) /api/announcements(/\{announcement_id\}/(remind|recall))?$', LINK, 'announcements'),   # only the Admin sends to everyone
    (r'^GET /api/people/calendar$', LINK, 'workcalendar'),   # People tab: a person's job, pay and contacts are sensitive
    (r'^POST /api/people/leave/ask$', READY, 'request_own_leave'),
    (r'^POST /api/people/(attendance/fix|leave/\{leave_id\}/cancel)$', READY, 'people_leave_draft'),
    (r'^\w+ /api/people(/.*)?$', LINK, 'people'),
    (r'^\w+ /api/(settings|ai/settings).*$', LINK, 'settings'),
    (r'^\w+ /api/connector-(tokens|calls).*$', LINK, 'admintools'),
    (r'^GET /api/system/.*$', LINK, 'safety'),
    (r'^\w+ /api/auth/(2fa.*|change-password|passkeys.*|passkey/confirm/options)$', LINK, 'account'),
    (r'^POST /api/portal/\{project_id\}/contacts/\{contact_id\}/enrolment\-link$', LINK, 'projects'),   # a one-time client sign-in link
    (r'^POST /api/portal/\{project_id\}/files\-on$', LINK, 'projects'),   # the owner switches file sharing on, on the project's own screen
    (r'^GET /api/portal/\{project_id\}$', LINK, 'projects'),   # who can sign in to a project's portal: the owner and managers; chat only opens the screen
    (r'^\w+ /api/agents.*$', LINK, 'agents'),
    (r'^GET /api/export$', LINK, 'settings'),

    # ---- never: not for chat ---------------------------------------------------------------------------------------
    (r'^GET /$', NEVER, 'The app page itself.'),
    (r'^GET /(health|sw\.js|manifest\.webmanifest)$', NEVER, 'Health check, offline helper and install details for the browser.'),
    (r'^\w+ /api/ai/(turns|drafts|config)', NEVER, 'The chat\'s own delivery routes (AI Chat V2): they carry the conversation itself, so they are not something to ask the chat to do.'),
    (r'^\w+ /mcp$', NEVER, 'The external AI connector has its own sign-in (a later decision in the plan).'),
    (r'^\w+ /portal-api/.*$', NEVER, 'The client portal is for clients, on its own address.'),
    (r'^POST /api/auth/(login|logout)$', NEVER, 'Signing in and out is not a chat action.'),
    (r'^(GET|POST) /api/auth/(setup|forgot-password)$', NEVER, 'Used on the sign-in screen, before anyone is signed in.'),
    (r'^POST /api/auth/email$', NEVER, 'Asked for once, right after signing in, before StudioOS opens.'),
    (r'^GET /api/auth/me$', NEVER, 'The app reads this itself on load.'),
    (r'^POST /api/auth/enrol/(info|options|verify)$', NEVER, 'Used on the one-time sign-in link page, before anyone is signed in.'),
    (r'^GET /api/notifications/mine$', NEVER, 'Alerts are read on the Inbox screen; chat does not list or mark them.'),
    (r'^POST /api/notifications/(\{event_id\}/read|read-all)$', NEVER, 'Marking an alert read is a tap on the Inbox screen.'),
    (r'^(GET|POST) /api/notifications/push/(status|subscribe|unsubscribe|test)$', NEVER, 'Phone alerts are turned on from the bell on the phone itself: the phone has to ask for permission.'),
    (r'^(GET|PUT) /api/notifications/quiet-hours$', NEVER, 'Quiet hours are set on the Settings screen, not in chat.'),
    (r'^(GET|PUT) /api/notifications/email$', NEVER, 'Which notices come by email is chosen under the bell, next to phone alerts.'),
    (r'^POST /api/notifications/email/test$', NEVER, 'A test email is a tap under the bell.'),
    (r'^(GET|DELETE) /api/notifications/calendar$|^POST /api/notifications/calendar/link$', NEVER,
     'The private calendar link is shown once, under the bell. It must never be written into the chat history.'),
    (r'^GET /api/auth/google/(status|start|callback)$', NEVER, 'Used on the sign-in screen and when Google sends the person back.'),
    (r'^(GET|DELETE) /api/auth/google/connection$|^POST /api/auth/google/connect$', NEVER,
     'Connecting a Google account is a tap under the bell: Google must ask the person in their own browser.'),
    (r'^(GET|PUT|DELETE) /api/todoist/connection$', NEVER,
     'Connecting Todoist takes a private token, pasted under the bell. It must never be typed into the chat.'),
    (r'^(GET|PUT) /api/me/profile(/photo)?$', NEVER, 'A person fills in their own profile and photo on the My account screen.'),
    (r'^(GET|POST) /api/invitations$|^DELETE /api/invitations/\{invitation_id\}$', NEVER,
     'Invitation links give access, so they are made under Team and roles and never written into chat history.'),
    (r'^POST /api/auth/invite/(info|accept)$', NEVER, 'Used on the invitation page, before anyone is signed in.'),
    (r'^(GET|POST) /api/auth/reset/(status|request|info|accept)$', NEVER, 'Used on the sign-in screen and the reset page, before anyone is signed in.'),
    (r'^GET /api/people-photos$', NEVER, 'Pictures shown beside names on task screens.'),
    (r'^GET /cal/\{token\}\.ics$', NEVER, 'Read by Google Calendar with its own private link, not by people.'),
    (r'^(GET|POST) /api/auth/passkey/(status|login/options|login/verify)$', NEVER, 'Used on the sign-in screen, before anyone is signed in.'),
    (r'^(GET|POST|PATCH) /api/chat.*$', NEVER, 'This is chat itself.'),
    (r'^POST /api/views/classify$', NEVER, 'Used by the chat screen to route a message.'),
    (r'^GET /api/documents/\{document_id\}/file$', NEVER, _FILE),
    (r'^(GET|POST) /api/expense-images.*$', NEVER, _FILE),
    (r'^POST /api/intake/upload$', NEVER, _FILE),
    (r'^GET /api/intake/items/\{item_id\}/file$', NEVER, _FILE),
    (r'^(GET|POST) /api/snag(s/\{record_id\}/photos|-photos/\{photo_id\}/file)$', NEVER, _FILE),
    (r'^(GET|POST) /api/site/(photos(/\{photo_id\}/file)?|markups)$', NEVER, _FILE),
    (r'^GET /api/site/drawings/\{drawing_id\}/(sheet|tile)$', NEVER, 'The pictures of a drawing page, read by the drawing viewer.'),
    (r'^GET /api/site/snags\.pdf$', LINK, 'sitework'),
    (r'^(GET|POST) /api/site/(home|save|snags/\{record_id\})$', LINK, 'sitework'),
    (r'^GET /api/new-types/\{inbox_id\}/attachments/\{sha256\}$', NEVER, _FILE),
    (r'^POST /api/books/bank-feed/\{bank_id\}/import-csv$', NEVER, _FILE),
    (r'^POST /api/books/attachments$', NEVER, _FILE),
    (r'^POST /api/work/projects/\{project_id\}/import/preview$', NEVER, _FILE),
    (r'^GET /api/work/projects/\{project_id\}/schedule\.csv$', NEVER, 'A file download from the schedule screen.'),
    (r'^(GET /api/work/projects/\{project_id\}/(schedule|performance)|POST /api/work/projects/\{project_id\}/reschedule/preview)$', LINK, 'projects'),
    (r'^GET /api/work/workload$', LINK, 'workmgmt'),
    (r'^(GET|POST) /api/intake/whatsapp$', NEVER, 'WhatsApp has its own signed channel.'),
    (r'^GET /api/books/reports/export\.csv$', NEVER, 'A file download from the report screen.'),
    (r'^GET /api/graph/reports/\{key\}/export\.csv$', NEVER, 'A file download from the report screen.'),
    (r'^GET /api/universal/saved-views/\{key\}/export\.csv$', NEVER, 'A file download from the screen.'),

    # ---- ready: Package 2 (Sales) ----------------------------------------------------------------------------------
    (r'^GET /api/sales/(summary|options)$', READY, 'sales_summary'),
    (r'^GET /api/sales/quotes$', READY, 'sales_quotes_list'),
    # Payments received across all clients: a list to read on the Receipts screen, so chat links to it.
    (r'^GET /api/sales/payments-received$', LINK, 'sales'),
    (r'^GET /api/sales/unbilled-expenses$', LINK, 'sales'),
    (r'^GET /api/sales/unbilled-time$', LINK, 'sales'),   # hours to put on an invoice, ticked on the invoice form
    (r'^POST /api/sales/(invoices|quotes)/\{(invoice|quote)_id\}/email$', LINK, 'sales'),   # sending to a client is a person's button
    (r'^GET /api/sales/clients/\{client_id\}/statement$', READY, 'open_client_statement'),
    (r'^POST /api/sales/quotes(/\{quote_id\}/accept)?$', READY, 'draft_sales_quote'),
    (r'^POST /api/sales/invoices$', READY, 'draft_sales_invoice'),
    (r'^POST /api/sales/(credit-notes|vendor-credits)$', READY, 'draft_sales_credit_note'),
    (r'^POST /api/sales/advances(/allocate)?$', READY, 'draft_sales_advance'),
    # ---- ready: Package 3 (Purchases & banking) --------------------------------------------------------------------
    (r'^GET /api/books/(bills-due|home|banks/\{bank_id\}/brs)$', READY, 'books_bills_due'),
    (r'^GET /api/books/projects/\{project_id\}/accounting$', READY, 'books_project_accounting'),
    (r'^POST /api/books/(manual-journals|transfers|accounts(/update)?|account-budgets|recurring|bills/allocate|bank-unreconcile)$', READY, 'books_journal_or_transfer_draft'),
    (r'^GET /api/books/parties/\{party_id\}$', LINK, 'books'),
    (r'^GET /api/books/recurring/sources$', LINK, 'books'),   # saved entries a recurring template can repeat
    (r'^POST /api/books/parties/\{party_id\}/edit$', LINK, 'books'),   # edit a client or supplier on the Books screen
    (r'^GET /api/books/journals-and-transfers$', LINK, 'books'),   # past journals and money moves, reversed on the Books screen
    (r'^GET /api/books/orders-list$', LINK, 'budget'),   # every approved purchase order, a list under Money
    (r'^POST /api/sales/quotes/\{quote_id\}/decline$', LINK, 'sales'),   # note on a quote that the client said no; the reason is typed there
    (r'^POST /api/tickets/\{ticket_id\}/reject-all$', LINK, 'tickets'),   # refuse everything in one request, on its own page
    (r'^POST /api/tickets/\{ticket_id\}/withdraw$', LINK, 'tickets'),   # take back your own waiting request, on its own page
    (r'^GET /api/books/bills-list$', LINK, 'books'),   # every supplier bill with its status, on the Books screen
    (r'^GET /api/books/payments-made$', LINK, 'books'),   # every payment to a supplier, on the Books screen
    (r'^GET /api/books/contacts$', LINK, 'books'),   # suppliers and clients with what is owed, on the Contacts page
    (r'^GET /api/books/expenses/\{expense_id\}/details$', LINK, 'books'),   # one expense with its receipt, GST and history
    (r'^GET /api/books/attachments/entries$', NEVER, 'The list behind the Attachments screen.'),
    (r'^GET /api/activity/people$', NEVER, 'The names in the Activity log filter.'),
    (r'^GET /api/books/expenses$', LINK, 'books'),   # the expenses list: reverse or correct on the Books screen
    (r'^GET /api/finance-ledger/chart/\{entity_id\}$', READY, 'books_ledger_query'),
    (r'^(GET /api/finance-ledger/account/\{entity_id\}/\{account_id\}|GET /api/finance-ledger/watchlist|PUT /api/finance-ledger/account/\{entity_id\}/\{account_id\}/watch)$', LINK, 'books'),   # the account page and Home watch list on the Books screen (chat reads: plan step 12)
    (r'^POST /api/finance-ledger/inventory/po/\{po_id\}/bill$', LINK, 'ledger'),   # the supplier's bill for goods in stock: chat opens the screen
    (r'^GET /api/finance-ledger/(advances|bank-book|bank-reconciliations|bank-statement-lines|banks|bills|entities|inventory|inventory/po|paid-through|reversals|staff-claims|staff-payments|supplier-payments|text-entries)(/.*)?$', LINK, 'ledger'),
    (r'^POST /api/finance-ledger/(banks/\{bank_id\}/reconciliation-draft|proposals)$', READY, 'books_ledger_draft'),
    (r'^(GET /api/costs|(GET|POST) /api/payments)$', READY, 'costs_and_payments'),
    (r'^(POST /api/costs/\{cost_id\}/(approve|correct|reject)|PATCH /api/costs/\{cost_id\}/recognize|POST /api/payments/\{payment_id\}/(approve|reject|reverse))$', READY, 'cost_payment_review'),
    (r'^(GET /api/petty-cash/mine|POST /api/petty-cash/proposals|GET /api/reimbursements/mine)$', READY, 'my_petty_cash_and_claims'),
    (r'^POST /api/site-expenses$', READY, 'site_expense_draft'),
    # ---- ready: Package 4 (Reports and tax) --------------------------------------------------------------------------
    (r'^GET /api/books/reports/(pnl|trial-balance)$', READY, 'books_reports'),
    (r'^GET /api/books/reports/(run|run\.pdf|saved|tds-receivable|ap-ageing|ar-ageing|balance-sheet|budget-vs-actual|cash-flow|gstr1|gstr3b|project-profitability|purchases-by-supplier|sales-by-client|tds-register)$', LINK, 'reports'),
    (r'^GET /api/period/(holds|tax-profiles)$', LINK, 'reports'),
    (r'^GET /api/(period/(check|locks)|tax-rules(/resolve)?)$', READY, 'period_and_tax_read'),
    (r'^POST /api/(period|tax-rules)/propose$', READY, 'period_and_tax_draft'),
    (r'^GET /api/finance-ledger/(payables|trial-balance)/\{entity_id\}$', READY, 'ledger_reports'),
    (r'^GET /api/finance-ledger/(closed-periods|general-ledger|integrity|journals|project-costs)(/.*)?$', LINK, 'ledger'),
    # ---- link: sensitive finance settings (Owner Decision #2: tax IDs & bank details stay link-only) ---------------
    (r'^POST /api/books/reports/(saved|saved/\{report_id\}/remove|schedules|gstr2b-reconcile)$', LINK, 'reports'),
    (r'^(GET /api/books/account-budgets/year|POST /api/books/account-budgets/(year|copy-year))$', LINK, 'books'),
    (r'^GET /api/books/suppliers/\{supplier_id\}/gst-treatment$', LINK, 'books'),
    (r'^(POST /api/books/(journal-templates|journal-templates/\{template_id\}/remove|journal-templates/\{template_id\}/use|manual-journals/import|manual-journals/\{manual_journal_id\}/(copy|reverse-on))|GET /api/books/(journal-templates|manual-journals/\{manual_journal_id\}/print\.pdf))$', LINK, 'books'),
    (r'^(POST /api/books/(tags|tags/assign|fixed-assets|fixed-assets/depreciate|fixed-assets/dispose|entry-split|expenses/split|expenses/bulk|expenses/import|expenses/\{expense_id\}/clone)|GET /api/books/(tags|fixed-assets|expenses/inbox-matches))$', LINK, 'books'),
    (r'^GET /api/books/(bank-lines/set-aside|deposits/pending|finance-people)$', LINK, 'books'),
    (r'^GET /api/books/(reports/moved-entries|bank-dashboard/\{bank_id\})$', LINK, 'books'),
    (r'^POST /api/books/(bank-matches(/undo|/pairs)?|bank-lines/(exclude|restore|categorise)|bank-periods/(reconcile|undo)|deposits|bank-access|bank-feed/\{bank_id\}/approve-suggested)$', LINK, 'books'),
    (r'^POST /api/books/(tax/settings|bank-rules|opening-balances/csv|accounts/(move-entries|merge|bulk|bulk/preview|import/preview|import/draft)|chart-settings|default-accounts)$', LINK, 'books'),
    (r'^GET /api/books/accounts/export\.csv$', NEVER, 'A spreadsheet file for download from the chart screen.'),
    # ---- never: screen-only form options & previews (Packages 3) ---------------------------------------------------
    (r'^GET /api/(books/(bill-options|journal-options|attachments|items)|site-expenses/options)$', NEVER, 'Form option list or attachment list used by the screen.'),
    (r'^GET /api/books/items/\{item_id\}/costs$', LINK, 'books'),
    (r'^POST /api/books/tax/preview$', NEVER, 'Live tax preview used by the form on the screen.'),
    (r'^GET /api/books/tds-suggest$', NEVER, 'TDS the bill form fills in, worked out by the tax rules.'),
    (r'^GET /api/studio-facts$', NEVER, 'Shared values (time zone, GST and TDS lists, stages) the screens read.'),
    (r'^(GET|PUT|POST) /api/finance-ledger/(entry-form|legacy-expenses|chart-ideas|standards|purchase-path)/.*$', NEVER, 'Screen-only setup or form helper.'),
    (r'^(GET /api/tasks/form-options|GET /api/tasks/\{task_id\}|PATCH /api/tasks/\{task_id\}|POST /api/tasks/\{task_id\}/(submit-review|review-decision))$', NEVER, 'Task creation panel and detail drawer endpoints.'),
    (r'^PUT /api/projects/preferences/widget-order$', NEVER, 'Personal dashboard order is set on the project screen.'),
    (r'^(GET /api/projects/progressive-options|(GET|POST) /api/projects/controls|GET /api/projects/\{project_id\}/budget-options|POST /api/projects/\{project_id\}/budget-from-invoice)$', NEVER, 'Progressive project setup, budget derivation drawer, and owner controls.'),
    (r'^((GET|POST) /api/tasks/controls|(GET|POST) /api/tasks/templates|DELETE /api/tasks/templates/\{template_id\}|GET /api/tasks/reminders|POST /api/projects/\{project_id\}/apply-stage-templates|(GET|POST) /api/tasks/\{task_id\}/comments|POST /api/tasks/\{task_id\}/evidence-upload|GET /api/tasks/\{task_id\}/evidence/\{filename\}|POST /api/tasks/\{task_id\}/transition)$', NEVER, 'Task controls, stage templates, drawer discussion, evidence upload, and workflow transitions.'),
    (r'^(GET|POST) /api/projects/\{project_id\}/updates$', NEVER, 'A person writes and reads project updates on the project page.'),
    (r'^(GET|POST) /api/universal/records/\{type_key\}/\{record_id\}/comments$', NEVER, 'A person reads and writes comments on the record itself.'),
    (r'^PUT /api/universal/records/\{type_key\}/\{record_id\}/follow$', NEVER, 'Following is a personal choice made on the record.'),
    (r'^PUT /api/universal/records/\{type_key\}/\{record_id\}/lock$', NEVER, 'Only the Admin locks a record, on screen.'),
    (r'^GET /api/universal/stage-times/\{type_key\}$', NEVER, 'Read on the Custom record types screen.'),
    (r'^(GET|PUT) /api/universal/records/\{type_key\}/\{record_id\}/my-note$', NEVER, 'A private note is for its writer only.'),
    (r'^(GET|PUT) /api/universal/edit-rule$', NEVER, 'Only the Admin changes who may edit records, on screen.'),
    (r'^PUT /api/projects/\{project_id\}/pin$', NEVER, 'Pinning a project is a personal choice made on screen.'),
    (r'^GET /api/projects/\{project_id\}/waiting$', NEVER, 'Sensy reads this through the project status lookup.'),
    (r'^GET /health/ready$', NEVER, 'Readiness probe checking database liveness.'),
    # ---- ready: Packages 5 & 6 (Projects, work, approvals, records, views, portal) ---------------------------------
    (r'^(GET\ /api/ai/alias\-suggestions|GET\ /api/ai/calls|GET\ /api/ai/replay\-status|GET\ /api/improve/health|GET\ /api/improve/suggestions|GET\ /api/new\-types/approved\-designs|GET\ /api/new\-types/dictionary|GET\ /api/portal/\{project_id\}|GET\ /api/restructure/changes|GET\ /api/restructure/pack\-upgrade/\{pack\}|GET\ /api/views/dashboards|PATCH\ /api/portal/\{project_id\}/contacts/\{contact_id\}|POST\ /api/ai/alias\-suggestions/dismiss|POST\ /api/improve/jobs/\{job\}/run|POST\ /api/improve/suggestions/\{sid\}/accept|POST\ /api/improve/suggestions/\{sid\}/dismiss|POST\ /api/intake/email/poll|POST\ /api/intake/items/\{item_id\}/release|POST\ /api/intake/senders|POST\ /api/new\-types/\{inbox_id\}/approve\-structure|POST\ /api/new\-types/\{inbox_id\}/propose\-required\-rule\-change|POST\ /api/portal/\{project_id\}/contacts|POST\ /api/restructure/draft|POST\ /api/restructure/preview|POST\ /api/tickets/\{ticket_id\}/reverse|POST\ /api/views/layout/\{type_key\}/suggest|POST\ /api/viewspecs/builder/switch|PUT\ /api/portal/\{project_id\})$', READY, 'admin_ops_and_schema'),
    (r'^(GET\ /api/approvals|GET\ /api/portal/\{project_id\}/chat/verify|GET\ /api/portal/\{project_id\}/decisions|GET\ /api/schema\-suggestions|POST\ /api/improve/review\-draft|POST\ /api/intake/items/\{item_id\}/reject|POST\ /api/tickets/proposals)$', READY, 'approvals_manager_review'),
    (r'^(GET\ /api/portal/\{project_id\}/chat|GET\ /api/portal/\{project_id\}/conversations|GET\ /api/portal/\{project_id\}/deliverables|GET\ /api/portal/\{project_id\}/documents|GET\ /api/portal/\{project_id\}/inbox|GET\ /api/portal/\{project_id\}/status|POST\ /api/portal/\{project_id\}/chat|POST\ /api/portal/\{project_id\}/conversation\-actions/\{action_id\}/edit|POST\ /api/portal/\{project_id\}/conversation\-records|POST\ /api/portal/\{project_id\}/conversations/\{record_id\}/add\-items|POST\ /api/portal/\{project_id\}/conversations/\{record_id\}/edit|POST\ /api/portal/\{project_id\}/deliverables|POST\ /api/portal/\{project_id\}/deliverables/\{record_id\}/edit|POST\ /api/portal/\{project_id\}/inbox/seen)$', READY, 'portal_staff_actions'),
    (r'^(GET\ /api/documents/categories|GET\ /api/projects/form\-options|GET\ /api/projects/\{project_id\}/members|GET\ /api/rhythm/projects|GET\ /api/work/recycle|GET\ /api/work/templates|GET\ /api/work/transitions|POST\ /api/budgets/propose|POST\ /api/documents/index\-nas|POST\ /api/work/workflows/dry\-run)$', READY, 'project_and_work_manage'),
    (r'^(GET\ /api/budgets/project/\{project_id\}|GET\ /api/budgets/project/\{project_id\}/money|GET\ /api/time/rates)$', READY, 'project_budget_and_rates'),
    (r'^(POST\ /api/rhythm/run/\{job\}|POST\ /api/waiting/check|PUT\ /api/projects/\{project_id\}/members)$', READY, 'project_members_admin'),
    (r'^(GET\ /api/documents|GET\ /api/home|GET\ /api/projects|GET\ /api/projects/\{project_id\}/chat|GET\ /api/projects/\{project_id\}/page|GET\ /api/projects/register|GET\ /api/rhythm/mine|GET\ /api/site\-reports|GET\ /api/tasks|GET\ /api/time/calendar|GET\ /api/time/entries|GET\ /api/time/settings|GET\ /api/time/timer|GET\ /api/waiting|GET\ /api/work\-queue|GET\ /api/work/projects/\{project_id\}/structure|GET\ /api/work/workflows|GET\ /api/work/workflows/\{key\}/available|POST\ /api/projects/\{project_id\}/chat|POST\ /api/time/timer/discard)$', READY, 'projects_and_tasks_read'),
    (r'^(GET\ /api/form\-fields|GET\ /api/graph/catalog|GET\ /api/graph/links\-from/\{kind\}/\{obj_id\}|GET\ /api/graph/notices|GET\ /api/graph/packs/\{key\}|GET\ /api/graph/record/\{record_id\}|GET\ /api/graph/records/\{type_key\}|GET\ /api/graph/reports|GET\ /api/graph/reports/\{key\}/run|GET\ /api/graph/systems|GET\ /api/graph/targets/\{target\}|GET\ /api/improve/summaries/mine|GET\ /api/intake/items|GET\ /api/intake/items/\{item_id\}|GET\ /api/new\-types/inbox|GET\ /api/new\-types/\{inbox_id\}|GET\ /api/new\-types/\{inbox_id\}/capability|GET\ /api/new\-types/\{inbox_id\}/dashboard/\{chart_index\}|GET\ /api/record\-types|GET\ /api/record\-types/\{key\}/records|GET\ /api/universal/calculations|GET\ /api/universal/calculations/\{key\}/records/\{record_id\}|GET\ /api/universal/dashboard/\{type_key\}|GET\ /api/universal/documents|GET\ /api/universal/documents/due|GET\ /api/universal/documents/issued\-history|GET\ /api/universal/documents/issued/\{issue_id\}|GET\ /api/universal/documents/issued/\{issue_id\}\.pdf|GET\ /api/universal/documents/\{key\}/definition|GET\ /api/universal/documents/\{key\}/issue\-preview|GET\ /api/universal/documents/\{key\}/preview|GET\ /api/universal/documents/\{key\}/preview\.html|GET\ /api/universal/documents/\{key\}/preview\.pdf|GET\ /api/universal/links/from/\{record_id\}|GET\ /api/universal/records/\{type_key\}|GET\ /api/universal/records/\{type_key\}/\{record_id\}|GET\ /api/universal/relationship\-types|GET\ /api/universal/saved\-views|GET\ /api/universal/saved\-views/\{key\}/records|GET\ /api/universal/types|GET\ /api/universal/types/\{key\}|GET\ /api/universal/workflow\-notices|GET\ /api/views/home|GET\ /api/views/layout/\{type_key\}|GET\ /api/viewspecs|GET\ /api/viewspecs/builder|GET\ /api/viewspecs/primitives|GET\ /api/viewspecs/\{key\}|GET\ /api/viewspecs/\{key\}/run|GET\ /api/viewspecs/\{key\}/versions/\{version\}|PATCH\ /api/new\-types/\{inbox_id\}/proposal|POST\ /api/graph/reports/preview|POST\ /api/graph/rules/run|POST\ /api/intake/items/\{item_id\}/draft|POST\ /api/intake/items/\{item_id\}/finance/draft|POST\ /api/intake/items/\{item_id\}/finance/preview|POST\ /api/intake/items/\{item_id\}/import|POST\ /api/intake/items/\{item_id\}/table|POST\ /api/new\-types/analyze\-capability|POST\ /api/new\-types/intake|POST\ /api/new\-types/\{inbox_id\}/answers|POST\ /api/new\-types/\{inbox_id\}/capability\-preview|POST\ /api/new\-types/\{inbox_id\}/diagnose|POST\ /api/new\-types/\{inbox_id\}/keep|POST\ /api/new\-types/\{inbox_id\}/preview\-record|POST\ /api/new\-types/\{inbox_id\}/reject|POST\ /api/new\-types/\{inbox_id\}/validate\-record|POST\ /api/new\-types/\{inbox_id\}/workflow/evaluate|POST\ /api/universal/documents/suggest|POST\ /api/universal/proposals|POST\ /api/views/ask|POST\ /api/views/show)$', READY, 'records_and_views_read'),
    (r'^(GET\ /api/my\-approval\-rights|GET\ /api/tickets|GET\ /api/tickets/\{ticket_id\}|PATCH\ /api/tickets/items/\{item_id\}|POST\ /api/tickets/batch\-approve\-and\-save|POST\ /api/tickets/items/\{item_id\}/approve|POST\ /api/tickets/items/\{item_id\}/reject|POST\ /api/tickets/items/\{item_id\}/resubmit|POST\ /api/tickets/items/\{item_id\}/return|POST\ /api/tickets/\{ticket_id\}/approve\-and\-save|POST\ /api/tickets/\{ticket_id\}/commit)$', READY, 'tickets_and_approvals_read'),
    (r'^(POST\ /api/rhythm/status/reply|POST\ /api/time/propose)$', READY, 'time_and_status_propose'),
    (r'^(GET\ /api/time/workload)$', READY, 'time_workload_read'),
    (r'^(POST\ /api/time/timer/start|POST\ /api/time/timer/stop|POST\ /api/work/propose)$', READY, 'timer_and_work_propose'),
    (r'^(GET\ /api/viewspecs/templates|POST\ /api/viewspecs/preview|POST\ /api/viewspecs/propose|POST\ /api/viewspecs/templates/\{key\}/propose|POST\ /api/viewspecs/validate)$', READY, 'viewspecs_and_dashboards'),
)

_COMPILED = tuple((re.compile(pattern), label, detail) for pattern, label, detail in RULES)

# Older rules grouped many unrelated endpoints under one action key. A key's
# existence is not evidence that its handler performs every grouped operation.
# Only the routes below are represented by those narrow handlers today.
_NARROW_ACTION_ROUTES = {
    'admin_ops_and_schema': frozenset(),
    'approvals_manager_review': frozenset(),
    'portal_staff_actions': frozenset(),
    'project_and_work_manage': frozenset(),
    'project_members_admin': frozenset(),
    'records_and_views_read': frozenset({'GET /api/record-types'}),
    'projects_and_tasks_read': frozenset({'GET /api/projects', 'GET /api/tasks'}),
    'tickets_and_approvals_read': frozenset({'GET /api/tickets'}),
    'project_budget_and_rates': frozenset({'GET /api/budgets/project/{project_id}/money', 'GET /api/time/rates'}),
    'viewspecs_and_dashboards': frozenset(),
    'time_and_status_propose': frozenset(),
    'people_leave_draft': frozenset(),
    'request_own_leave': frozenset(),
    'timer_and_work_propose': frozenset(),
    'books_bills_due': frozenset({'GET /api/books/bills-due'}),
    'sales_summary': frozenset({'GET /api/sales/summary'}),
    'draft_sales_quote': frozenset(),
    'draft_sales_invoice': frozenset(),
    'draft_sales_credit_note': frozenset(),
    'draft_sales_advance': frozenset(),
    'books_journal_or_transfer_draft': frozenset(),
    'books_ledger_draft': frozenset(),
    'costs_and_payments': frozenset(),
    'cost_payment_review': frozenset(),
    'period_and_tax_draft': frozenset(),
    'period_and_tax_read': frozenset({'GET /api/period/locks'}),
}


def capability_for_route(method: str, path: str):
    """Return the exact report represented by a route, if one is registered."""
    if method.upper() != 'GET':
        return None
    from .chat_capabilities import CAPABILITIES

    return next((key for key, data in CAPABILITIES.items() if data['route'] == path), None)


def classify(method: str, path: str) -> tuple[str, object] | None:
    """(label, detail) for one route and method, or None when no rule covers it."""
    capability = capability_for_route(method, path)
    if capability:
        from .chat_capabilities import CAPABILITIES
        data = CAPABILITIES[capability]
        if data['status'] == 'chat':
            return READY, capability[0]
        if data['status'] == 'page':
            return LINK, data['view']
        return UNSUPPORTED, capability[0]
    key = f'{method.upper()} {path}'
    for pattern, label, detail in _COMPILED:
        if pattern.match(key):
            if label == READY and detail in _NARROW_ACTION_ROUTES and key not in _NARROW_ACTION_ROUTES[detail]:
                return UNSUPPORTED, detail
            return label, detail
    return None


def rules_matching(method: str, path: str) -> list[int]:
    key = f'{method.upper()} {path}'
    return [i for i, (pattern, _, _) in enumerate(_COMPILED) if pattern.match(key)]


def summarise(routes: list[tuple[str, str]]) -> dict:
    """Counts by label and by phase for a list of (method, path)."""
    out = {READY: 0, LINK: 0, NEVER: 0, LATER: 0, UNSUPPORTED: 0, 'unlabelled': 0, 'phases': {}}
    for method, path in routes:
        found = classify(method, path)
        if found is None:
            out['unlabelled'] += 1
            continue
        label, detail = found
        out[label] += 1
        if label == LATER:
            out['phases'][detail] = out['phases'].get(detail, 0) + 1
    return out


START, END = '<!-- chat-coverage:start -->', '<!-- chat-coverage:end -->'
PHASES = {2: 'Sales', 3: 'Purchases and banking', 4: 'Reports and tax', 5: 'Projects and work', 6: 'People, approvals and records', 7: 'Sweep'}


def ontology_block(routes: list[tuple[str, str]]) -> str:
    """The generated "Chat coverage" table for ONTOLOGY.md (checked by tests/test_chat_coverage.py)."""
    n = summarise(routes)
    lines = [START, '| Label | Routes | Meaning |', '| --- | --- | --- |',
             f'| `ready` | {n[READY]} | Chat can do it today. |',
             f'| `link` | {n[LINK]} | Sensitive screen: chat gives a link, never a change. |',
             f'| `unsupported` | {n[UNSUPPORTED]} | This operation is not implemented as a chat answer or proposal. |',
             f'| `never` | {n[NEVER]} | Not for chat (sign-in, health, file transfer, the portal, and similar). |',
             f'| `later` | {n[LATER]} | Planned phase of `CHAT_EVERYTHING_PLAN.md`. |', '',
             'The unsupported count includes older action groups that never implemented all the operations they named. '
             'Report-specific status and inputs are in `studioos/chat_capabilities.py`.', END]
    return '\n'.join(lines)
