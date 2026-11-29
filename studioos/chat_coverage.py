"""Which parts of the application chat covers: every route gets exactly one label.

Plan: CHAT_EVERYTHING_PLAN.md. Labels:
- `ready`  chat can do it today; the detail names the chat action (`studioos/chat_actions.py`) or an older chat intent (`legacy:<intent>`).
- `link`   sensitive: chat only opens the screen (the detail is the screen's view name in the menu). Never changed from chat.
- `later`  planned; the detail is the phase (2 to 7) of the plan that makes it chat-ready.
- `never`  not for chat, with a one-line reason.

`tests/test_chat_coverage.py` fails when a route has no label, when a label points at something that does not exist, when a
`ready` action's roles differ from its route's roles, and when the number of `later` routes is not the number recorded in
`tests/fixtures/chat_coverage_budget.json` (it must go down as phases land and may never go up).

Rules are tried in order; the first match wins. Each is tried against "METHOD /path" (for example "GET /api/sales/quotes").
"""
from __future__ import annotations

import re

READY, LINK, LATER, NEVER = 'ready', 'link', 'later', 'never'

# Older chat actions (the AI's intents in studioos/main.py). Their roles are not written here: the tests ask the real
# authorize_intent() function who may use each one.
LEGACY_INTENTS = {
    'create_project': 'Create a project',
    'create_client': 'Add a client',
    'create_vendor': 'Add a vendor',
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
    (r'^GET /api/(sales/(invoices|receipts|credit-notes|quotes)|books/(bills|purchase-orders|payments))/\{[a-z_]+\}/pdf$', READY, 'open_pdf'),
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
    (r'^GET /api/summary$', READY, 'legacy:query_summary'),
    (r'^GET /api/activity$', READY, 'legacy:query_activity'),

    # ---- link: sensitive screens (chat opens the screen, never changes it) ---------------------------------------------
    (r'^\w+ /api/settings/pdf-branding(/preview\.pdf)?$', LINK, 'pdflook'),
    (r'^\w+ /api/(tickets/policy|approval-limits)(/.*)?$', LINK, 'approvalrules'),
    (r'^\w+ /api/users.*$', LINK, 'team'),
    (r'^\w+ /api/(settings|ai/settings).*$', LINK, 'settings'),
    (r'^\w+ /api/connector-(tokens|calls).*$', LINK, 'admintools'),
    (r'^GET /api/system/.*$', LINK, 'safety'),
    (r'^\w+ /api/auth/(2fa.*|change-password)$', LINK, 'account'),
    (r'^\w+ /api/agents.*$', LINK, 'agents'),
    (r'^GET /api/export$', LINK, 'settings'),

    # ---- never: not for chat ---------------------------------------------------------------------------------------
    (r'^GET /$', NEVER, 'The app page itself.'),
    (r'^GET /(health|sw\.js)$', NEVER, 'Health check and offline helper for the browser.'),
    (r'^\w+ /mcp$', NEVER, 'The external AI connector has its own sign-in (a later decision in the plan).'),
    (r'^\w+ /portal-api/.*$', NEVER, 'The client portal is for clients, on its own address.'),
    (r'^POST /api/auth/(login|logout)$', NEVER, 'Signing in and out is not a chat action.'),
    (r'^GET /api/auth/me$', NEVER, 'The app reads this itself on load.'),
    (r'^(GET|POST) /api/chat.*$', NEVER, 'This is chat itself.'),
    (r'^POST /api/views/classify$', NEVER, 'Used by the chat screen to route a message.'),
    (r'^GET /api/documents/\{document_id\}/file$', NEVER, _FILE),
    (r'^(GET|POST) /api/expense-images.*$', NEVER, _FILE),
    (r'^POST /api/intake/upload$', NEVER, _FILE),
    (r'^GET /api/intake/items/\{item_id\}/file$', NEVER, _FILE),
    (r'^(GET|POST) /api/snag(s/\{record_id\}/photos|-photos/\{photo_id\}/file)$', NEVER, _FILE),
    (r'^GET /api/new-types/\{inbox_id\}/attachments/\{sha256\}$', NEVER, _FILE),
    (r'^POST /api/books/bank-feed/\{bank_id\}/import-csv$', NEVER, _FILE),
    (r'^POST /api/books/attachments$', NEVER, _FILE),
    (r'^(GET|POST) /api/intake/whatsapp$', NEVER, 'WhatsApp has its own signed channel.'),
    (r'^GET /api/books/reports/export\.csv$', NEVER, 'A file download from the report screen.'),
    (r'^GET /api/graph/reports/\{key\}/export\.csv$', NEVER, 'A file download from the report screen.'),
    (r'^GET /api/universal/saved-views/\{key\}/export\.csv$', NEVER, 'A file download from the screen.'),

    # ---- ready: Package 2 (Sales) ----------------------------------------------------------------------------------
    (r'^GET /api/sales/(summary|options)$', READY, 'sales_summary'),
    (r'^GET /api/sales/quotes$', READY, 'sales_quotes_list'),
    (r'^GET /api/sales/unbilled-expenses$', READY, 'sales_unbilled_expenses'),
    (r'^GET /api/sales/clients/\{client_id\}/statement$', READY, 'open_client_statement'),
    (r'^POST /api/sales/quotes(/\{quote_id\}/accept)?$', READY, 'draft_sales_quote'),
    (r'^POST /api/sales/invoices$', READY, 'draft_sales_invoice'),
    (r'^POST /api/sales/(credit-notes|vendor-credits)$', READY, 'draft_sales_credit_note'),
    (r'^POST /api/sales/advances(/allocate)?$', READY, 'draft_sales_advance'),
    # ---- ready: Package 3 (Purchases & banking) --------------------------------------------------------------------
    (r'^GET /api/books/(bills-due|home|banks/\{bank_id\}/brs)$', READY, 'books_bills_due'),
    (r'^GET /api/books/projects/\{project_id\}/accounting$', READY, 'books_project_accounting'),
    (r'^POST /api/books/(manual-journals|transfers|accounts(/update)?|account-budgets|recurring|bills/allocate|bank-unreconcile)$', READY, 'books_journal_or_transfer_draft'),
    (r'^GET /api/books/parties/\{party_id\}$', READY, 'books_ledger_query'),
    (r'^GET /api/finance-ledger/(advances|bank-book|bank-reconciliations|bank-statement-lines|banks|bills|chart|entities|inventory/po|paid-through|reversals|staff-claims|text-entries)(/.*)?$', READY, 'books_ledger_query'),
    (r'^POST /api/finance-ledger/(banks/\{bank_id\}/reconciliation-draft|proposals)$', READY, 'books_ledger_draft'),
    (r'^(GET /api/costs|(GET|POST) /api/payments)$', READY, 'costs_and_payments'),
    (r'^(POST /api/costs/\{cost_id\}/(approve|correct|reject)|PATCH /api/costs/\{cost_id\}/recognize|POST /api/payments/\{payment_id\}/(approve|reject|reverse))$', READY, 'cost_payment_review'),
    (r'^(GET /api/petty-cash/mine|POST /api/petty-cash/proposals|GET /api/reimbursements/mine)$', READY, 'my_petty_cash_and_claims'),
    (r'^POST /api/site-expenses$', READY, 'site_expense_draft'),
    # ---- ready: Package 4 (Reports & tax) --------------------------------------------------------------------------
    (r'^GET /api/books/reports/(ar-ageing|balance-sheet|budget-vs-actual|cash-flow|gstr1|gstr3b|pnl|project-profitability|tds-register|trial-balance)$', READY, 'books_reports'),
    (r'^GET /api/period/(holds|tax-profiles)$', READY, 'books_reports'),
    (r'^GET /api/(period/(check|locks)|tax-rules(/resolve)?)$', READY, 'period_and_tax_read'),
    (r'^POST /api/(period|tax-rules)/propose$', READY, 'period_and_tax_draft'),
    (r'^GET /api/finance-ledger/(closed-periods|general-ledger|integrity|journals|payables|project-costs|trial-balance)(/.*)?$', READY, 'ledger_reports'),
    # ---- link: sensitive finance settings (Owner Decision #2: tax IDs & bank details stay link-only) ---------------
    (r'^POST /api/books/(tax/settings|bank-rules)$', LINK, 'books'),
    # ---- never: screen-only form options & previews (Packages 3) ---------------------------------------------------
    (r'^GET /api/(books/(bill-options|journal-options|attachments)|site-expenses/options)$', NEVER, 'Form option list or attachment list used by the screen.'),
    (r'^POST /api/books/tax/preview$', NEVER, 'Live tax preview used by the form on the screen.'),
    (r'^(GET|PUT|POST) /api/finance-ledger/(entry-form|legacy-expenses|chart-ideas|standards|purchase-path)/.*$', NEVER, 'Screen-only setup or form helper.'),
    # ---- later: planned phases of CHAT_EVERYTHING_PLAN.md ----------------------------------------------------------
    (r'^\w+ /api/(projects|tasks|time|work|work-queue|site-reports|documents|budgets|home|rhythm|waiting)(/.*)?$', LATER, 5),
    (r'^\w+ /api/(tickets|approvals|my-approval-rights|portal|new-types|universal|graph|views|viewspecs|record-types|restructure|improve|intake|schema-suggestions|form-fields|ai)(/.*)?$', LATER, 6),
)

_COMPILED = tuple((re.compile(pattern), label, detail) for pattern, label, detail in RULES)


def classify(method: str, path: str) -> tuple[str, object] | None:
    """(label, detail) for one route and method, or None when no rule covers it."""
    key = f'{method.upper()} {path}'
    for pattern, label, detail in _COMPILED:
        if pattern.match(key):
            return label, detail
    return None


def rules_matching(method: str, path: str) -> list[int]:
    key = f'{method.upper()} {path}'
    return [i for i, (pattern, _, _) in enumerate(_COMPILED) if pattern.match(key)]


def summarise(routes: list[tuple[str, str]]) -> dict:
    """Counts by label and by phase for a list of (method, path)."""
    out = {READY: 0, LINK: 0, NEVER: 0, LATER: 0, 'unlabelled': 0, 'phases': {}}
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
             f'| `never` | {n[NEVER]} | Not for chat (sign-in, health, file transfer, the portal, and similar). |',
             f'| `later` | {n[LATER]} | Planned phase of `CHAT_EVERYTHING_PLAN.md`. |', '']
    lines += ['| Phase | Area | Routes still to do |', '| --- | --- | --- |']
    lines += [f'| {phase} | {PHASES[phase]} | {n["phases"].get(phase, 0)} |' for phase in sorted(PHASES)]
    lines += ['', 'Every route has one label (`studioos/chat_coverage.py`); a test fails for a route with no label, and the number of '
              '`later` routes can only go down.', END]
    return '\n'.join(lines)
