# StudioOS Business Map (Ontology)

> Single plain-English and structured map of what exists in StudioOS, how records connect, and which rules never bend.
> Kept in sync with the codebase by `tests/test_ontology_map.py`. Two blocks are generated, never typed: the chat coverage
> (section 3b) and the table index (section 7, `python -m studioos.ontology_tables --write`).

## 1. Core business records (`studioos/db.py` & domain models)

### Companies, Projects, and Contacts
- **Company (`accounting_entities`)**: A legal business entity (e.g., design firm or contracting company) that owns a Chart of Accounts, bank/cash accounts, tax settings, and Books postings.
- **Project (`projects`)**: A design or construction project. Links to one `company_id` (`accounting_entities`) and optionally a primary `client_id` (`parties`). Most operational records are scoped to a project.
- **Project team access (`project_members`)**: Controls which staff users may view or work on a project (`studioos/access.py`).
- **Contact / Party (`parties`)**: A business contact — `client` or `vendor` — with tax and banking metadata (`gstin`, `pan`, `gst_treatment`, `payment_terms_days`, `trade`).
- **Project contact link (`project_parties`)**: Append-only history of which parties (co-clients, vendors, consultants) are linked to a project and in what role.

### Money & Statutory Books (One Money System — PR #125)
- **Chart of Accounts (`gl_accounts`, `accounting_policies`)**: Company accounts (`asset`, `liability`, `equity`, `income`, `expense`, `bank`, `cash`, `petty_cash`).
- **General Ledger (`gl_journals`, `gl_lines`, `finance_reversals`, `closed_accounting_periods`)**: Immutable, balanced double-entry ledger in whole **paise**. Corrections are reversing journals, never edits.
- **Approved expense categories (`finance_expense_categories`)**: Append-only versioned mapping from a plain-English category name (e.g., `Joinery & carpentry`, `Other`) to an approved expense GL account. Categories may be **retired** (by appending a retired version) without touching historical expenses.
- **Direct expenses (`finance_expenses`)**: Posted expenses (from Books, Site Expense, or Ask/chat) referencing `entity_id`, `journal_id`, `paid_through_id`, `expense_account_id`, optional `category_id`, `project_id`, `vendor_id`, and `receipt_id`.
- **Purchases & payables (`finance_purchase_orders`, `finance_po_lines`, `finance_supplier_bills`, `finance_direct_bills`, `finance_direct_bill_lines`, `finance_direct_bill_payments`, `finance_supplier_payments`, `finance_vendor_credits`)**: Approved commitments, supplier bills, partial PO billing, payments, and vendor credits.
- **Sales & receivables (`sales_quotes`, `sales_invoices`, `sales_receipts`, `sales_advances`, `sales_credit_notes`)**: Client quotes, GST invoices, receipts, retainers, and credit notes.
- **Banking, cash & tax (`registered_banks`, `finance_bank_statement_lines`, `finance_bank_reconciliations`, `finance_petty_cash_accounts`, `finance_staff_accounts`, `finance_staff_reimbursements`, `finance_transfers`, `finance_manual_journals`, `finance_tax_settings`, `finance_account_budgets`, `finance_attachments`)**.
- **Retired legacy tracker (`costs`, `payments`)**: Read-only archive since PR #125 (`RETIRED_TRACKER_KINDS`). All new money entries go through Books.

### Work, Time, Budgets, Field & Files
- **Task (`tasks`, `project_stages`, `task_structure`, `task_links`, `work_templates`, `work_workflows`)**: Project tasks, turnkey stages, dependencies, and workflow transitions.
- **Time & budgets (`time_entries`, `cost_rates`, `work_budgets`, `budget_breaches`)**: Logged hours, rates, and project/stage/task budgets.
- **Teams**. Each approved team in `people_teams` has a name and a lead. `people_team_members` links staff to one or more teams, including the teams they lead. Membership is independent of department and project access.
- **Check-in (`people_checkins`)**: A person's own tap on their phone for one day; append-only. `people_checkin_decisions` is the Admin's yes or no (no row: still waiting). `people_checkin_evidence` holds the exact place and selfie and is deleted after 50 days. An approved check-in shows as present in attendance; an approved attendance fix wins over it. A part-time person's own days are `people_jobs.work_week`.
- **Message to everyone (`announcements`)**: Written and sent by the Admin only. Each person's copy is an ordinary notice (`notification_events`, kind `announce:<id>`); `announcement_acks` records "Got it". A sent message is never edited, only taken back.
- **Site report (`site_reports`)**: Daily free-text site update tied to a project and date.
- **Site work** (a project's switch: `site_settings`, off until a manager turns it on). A snag stays one `work_issue` record; `site_snags` holds its place, trade, contractor and who fixed and checked it, and `site_snag_events` its append-only steps (Resolved is shown as Fixed, Closed as Verified). `site_check_templates` (one row per version), `site_checks` and `site_check_answers` are checklists; `site_report_details` holds the separate fields of a `site_reports` row, `site_report_workers` its workers by trade and contractor, `site_report_lines` its work done (`today`) and the plan for the next working day (`tomorrow`). The next report answers each planned line. A corrected report is soft-deleted and named in `replaces_id`. Read them through `site_report_facts.py`; `site_photos` the photos of reports and checklist lines.
- **Drawings on site**: `drawing_site_use` names the one revision of each drawing number in use (a database rule), `drawing_use_log` its append-only history. `drawing_pins` place a snag on a page of a revision; on a newer revision a person decides about each older pin (`drawing_pin_reviews`), and nothing moves by itself. `drawing_lineups` keep the two points that lay one revision over another. The older `drawing_pin` tasks stay readable as tasks.
- **Marks on a photo (`photo_markups`)**: arrows, circles, boxes, lines and words drawn over a snag, report or checklist photo. Append-only; the photo file is never changed.
- **Snag photo (`snag_photos`)**: Immutable JPEG/PNG evidence (`before` / `after` slots) attached to a `work_issue` record.
- **File / Document (`documents`)**: Metadata for NAS-indexed or intake-accepted files.
  - `doc_type` stores the **file format/extension** (`pdf`, `csv`, `xlsx`, `bank_statement`) and is used by Books bank-statement checks — **never reused for business categories**.
  - `category` stores the governed **business file category** (`Drawing`, `Render`, `Material selection`, `Quotation`, `Contract`, `Invoice`, `Site photo`, `Report`, `Other`).
- **Client portal (`project_portals`, `client_contacts`, `client_decisions`, `client_chat_messages`, `client_conversation_proofs`)**: Per-project client view with explicit sharing and proof-backed approvals.

### Work management suite (Schema v72)
Records and governed lists behind `/api/work-mgmt/*` (lists defined once in `studioos/work_mgmt_models.py`; the AI receives them through `studioos/ontology_context.py`):
- **Other review (`studioos/other_review.py`, `GET /api/work-mgmt/other-review?month=YYYY-MM`):** read only, Manager and Admin. Lists what was filed under `Other` in a month (project type, file category, drawing discipline, milestone phase, leave kind) and groups the words used. A Manager reviews it each month; a new category is added only when the Admin approves it (owner decision D6).
- **Project Milestones (`project_milestones`):** **Overlaps the `milestone` pack type — see section 6.** `milestone_statuses`: `planned`, `in_progress`, `done`, `delayed`; `milestone_phases`: `Concept`, `Design`, `GFC`, `Execution`, `Handover`, `Other` (older milestones keep the free text they were saved with).
- **Drawing Revisions (`drawing_revisions`):**
  - `drawing_disciplines`: `Architecture`, `Structural`, `MEP`, `Interior`, `Landscape`, `Site`, `Other`.
  - `drawing_statuses`: `draft`, `in_review`, `revision_requested`, `approved`, `issued_gfc`.
  - When `send_for_revision` is ticked (`true`), `revision_assignee_id` is required (active user dropdown) and status transitions to `revision_requested`.
- **RFIs & Submittals (`project_rfis`):** `rfi_kinds`: `rfi`, `submittal`; `rfi_statuses`: `open`, `answered`, `approved`, `closed`.
- **BOQ Quantity Progress (`boq_items`):** `boq_units`: `sqft`, `rft`, `sqm`, `cum`, `bags`, `nos`, `kg`, `lot`, `sheets`, `litres`, `sets`, `m`; `rate_paise` stored in whole integer paise.
- **Leave & Holidays (`leave_requests`):** the place of record for leave (owner decision D2, 9 Dec 2026). `leave_kinds`: `leave`, `sick`, `holiday`, `other` (one list, defined in `studioos/time_rules_core.py`); `leave_statuses`: `pending`, `approved`, `rejected`, `cancelled`. New leave from My time is saved here as `approved`; the workload and calendar read it. Older `work_leave` rows keep counting until cancelled. The `leave_request` pack type is for firms without this table — see section 6.

### Governance, Approvals & Audit
- **Staff user (`users`)**: Six roles — `admin`, `manager`, `architect`, `site_engineer`, `accounts`, `viewer`.
- **Approval ticket (`approval_tickets`, `approval_ticket_items`, `ticket_record_links`, `ticket_record_events`)**: Every business mutation (whether proposed by AI or a form) travels through a ticket and is committed atomically on approval.
- **Audit & chat history (`audit_events`, `chat_messages`, `write_journal`)**: Append-only, hash-chained tamper-evident history (`studioos/chain.py`).

---

## 2. Universal engine system types (`graph_core.SYSTEM_TYPES`)

Universal records (`flexible_records`, defined in `record_types` and linked via `universal_edges`) may reference these six protected system types:

| System key | Title | Label field | Exposed attributes |
| --- | --- | --- | --- |
| `system.user` | Staff member | `display_name` | `display_name`, `username`, `role` |
| `system.task` | Task | `title` | `title`, `assignee`, `due_date`, `status`, `progress` |
| `system.project` | Project | `name` | `name`, `client`, `stage`, `location`, `start_date` |
| `system.client` | Client | `name` | `name`, `trade` |
| `system.supplier` | Supplier | `name` | `name`, `trade`, `gstin` |
| `system.document` | File | `name` | `name`, `doc_type`, `relative_path` |

---

## 3. Shipped business packs (`studioos/business_packs/*.json`)

### `work` pack — Work management (`work.json`)
- **Types:**
  - `timesheet_entry` — Staff hours logged by date, `activity` enum, and optional `system.task`.
  - `milestone` — Project milestone with `due_date`, `owner`, `milestone_status` enum, and `billing_milestone` flag.
  - `work_issue` (aliases: `issue`, `blocker`, `snag`) — Site/project issue with `severity` (`Low`, `Medium`, `High`, `Critical`), `issue_type` enum (`Delay`, `Defect`, `Safety`, `Material`, `Drawing query`, `Coordination`, `Other`), optional `supplier` (`system.supplier`), `owner`, `due_date`, `issue_status`, and `snag_photos`.
  - `meeting_note` — Meeting date, `meeting_type` enum (`Client`, `Site`, `Internal`, `Vendor`), attendees, decisions, and next steps.
- **Relations:**
  - `milestone_includes_task` (`milestone` → `system.task`)
  - `issue_blocks_task` (`work_issue` → `system.task`)
  - `issue_affects_milestone` (`work_issue` → `milestone`)
  - `meeting_raised_issue` (`meeting_note` → `work_issue`)

### `people` pack — People and attendance (`people.json`)
- **Types:**
  - `employee_profile` — Staff profile linked to `system.user`, `department` enum, `employment_type` enum, `employment_status` enum. No longer filled in: staff profiles are kept in People (`people_profiles`, `people_jobs`).
  - `attendance_entry` — Daily attendance per `system.user`. No longer filled in: attendance is kept in People. The weekly review reads People and My time.
  - `leave_request` — Leave request per `system.user` (owner approves).
  - `weekly_review` — Weekly performance review separating checked figures from reviewer judgement.

### `sops` pack — Standard operating procedures (`sops.json`)
- **Types:**
  - `sop` — Versioned procedure with `department` enum and `sop_status` enum.
  - `sop_step` — Numbered instruction belonging to an `sop`.
  - `sop_run` — Execution of an `sop` on a project with `outcome` enum and optional `evidence_file` (`system.document`).
  - `sop_acknowledgement` — Staff read-and-understood record.
  - `sop_change_request` — Proposed change to an `sop` with `change_decision` enum.
- **Relations:**
  - `step_of_sop` (`sop_step` → `sop`)
  - `run_of_sop` (`sop_run` → `sop`)
  - `acknowledges_sop` (`sop_acknowledgement` → `sop`)
  - `change_for_sop` (`sop_change_request` → `sop`)

### `client_portal` pack — Client portal deliverables (`client_portal.json`)
- **Types:**
  - `client_deliverable` — File (`system.document`) shared with a client, with `kind` enum (`Drawing`, `Render`, `Material selection`, `Report`, `Other`), `release` enum (`Draft`, `Final`, `Superseded`), and `shared_with_client` flag.
  - `conversation_record` — Summary of what was agreed with a client.
  - `conversation_action` — Checklist action tied to a `conversation_record`, with `progress` enum (`Open`, `Done`) and optional proof file/deliverable.

---

## 3a. What chat can do with the bookkeeping features (`studioos/chat_actions.py`)

One list names every chat action. Chat routing, the AI's context (`ontology_context.build_ai_context`) and this table are kept in sync by `tests/test_chat_actions.py`.

Rules every action follows:
- **Only what the person's role may do.** The roles below equal the roles of the matching screen. An action a role cannot use is not offered or mentioned to that role.
- **Reads respect project and contact access** (the same checks as the screens).
- **Money changes are drafts for approval.** Chat never writes a business record; the AI writes no SQL.
- **Sensitive screens get a link, never a change.** For these screens chat replies with a button to the screen, and only to a role that may open it:
  - `pdflook` — Document look (Admin only)
  - `approvalrules` — Approval rules (Admin only)
  - `team` — Team and roles (Admin only)
  - `settings` — AI settings (Admin only)
  - `safety` — Data safety (Admin only)
- **Nothing is sent by StudioOS.** A reminder is a message plus WhatsApp or email links the person presses themselves.

| Action | Kind | Roles | What it does |
| --- | --- | --- | --- |
| `open_pdf` | read | admin, manager, accounts | Link to the PDF of an invoice, bill, receipt, credit note, quotation, purchase order, payment voucher or remittance advice, with or without payment history. |
| `supplier_bill_draft` | draft | admin, manager, accounts | Drafts a supplier bill for approval from a sentence (vendor, invoice number, amounts, dates). |
| `bill_payment_draft` | draft | admin, manager, accounts | Drafts a payment against a posted supplier bill for approval. |
| `capabilities` | read | everyone with a screen role (the link is shown only if the role may open the screen) | Lists what chat can do for the person asking, based on their role. |
| `open_statement` | read | admin, accounts, manager | Link to the statement PDF of a vendor (what is owed to them, bills and payments). |
| `open_client_statement` | read | admin, manager, accounts | Link to the statement PDF of a client: what is owed and every invoice. |
| `payment_history` | read | admin, manager, accounts | Total, settled, still owed and the part-payments on one bill or invoice. |
| `overdue_invoices` | read | admin, manager, accounts | Client invoices past their due date with the balance still owed. |
| `remind_client` | read | admin, manager, accounts | A ready message for an invoice and WhatsApp or email links. Nothing is sent by StudioOS. |
| `find_by_amount` | read | admin, manager, accounts | Finds invoices, bills, receipts and payments by an exact amount or part of a number. |
| `work_hub` | read | everyone | Answers about drawings waiting for revision, tasks due this week, open RFIs and submittals, and leave waiting for review, with a link to the Work hub. Changes are made on the Work hub screen, never from chat. |
| `recurring_entries` | read | admin, manager, accounts | Lists the approved recurring templates and when each is next due. |
| `draft_recurring_entry` | draft | admin, manager, accounts | Makes the next draft from an approved recurring template. Nothing posts until it is approved. |
| `bank_lines` | read | admin, manager, accounts | Bank statement lines not yet matched, with how many possible matches each has. Matching is done on the Banking screen. |
| `month_end` | read | admin, manager, accounts | What to look at before a month is closed: open requests, unmatched bank lines, overdue items, balance. Closing is a separate approved step. |
| `copy_document` | screen | admin, manager, accounts | A button that opens the normal New bill or New invoice form with the old items filled in. Nothing is saved until it is sent for approval. |
| `request_own_leave` | draft | accounts, admin, architect, manager, site_engineer | Drafts a leave request for the signed-in employee. The Leave screen is the fallback. |
| `record_client_receipt` | draft | admin, manager, accounts | Drafts a client receipt against an invoice for approval. Nothing is posted until it is approved. |
| `go_to_screen` | screen | everyone with a screen role (the link is shown only if the role may open the screen) | A link to a sensitive screen (Document look, Approval rules, Team and roles, AI settings, Data safety). Chat never changes these. |
| `sales_summary` | read | admin, manager, accounts | Total invoiced, received, and still owed across posted client invoices. |
| `sales_quotes_list` | read | admin, manager, accounts | Lists recent client quotations with their status and totals. |
| `sales_unbilled_expenses` | read | admin, manager, accounts | Lists recent billable expenses that can be added to a client invoice. |
| `draft_sales_quote` | draft | admin, manager, accounts | Drafts a new client quotation or accepts an existing quotation for approval. |
| `draft_sales_invoice` | draft | admin, manager, accounts | Drafts a client tax invoice for approval. Nothing posts until approved. |
| `draft_sales_credit_note` | draft | admin, manager, accounts | Drafts a client credit note or supplier vendor credit for approval. |
| `draft_sales_advance` | draft | admin, manager, accounts | Drafts a client retainer/advance or allocates an existing advance against an invoice. |
| `books_bills_due` | read | admin, accounts | Summarises overdue bills, bills due this week, and bank reconciliation status. |
| `books_project_accounting` | read | admin, manager, accounts | Shows one project’s money: budget, costs, orders, supplier dues, invoices, money received, profit and cash position. |
| `books_journal_or_transfer_draft` | draft | admin, manager, accounts | Drafts a manual journal, transfer, account, budget, recurring entry, or bill allocation for approval. |
| `books_ledger_query` | read | any signed-in user | Looks up supplier/client balances, bank books, chart of accounts, or ledger entries permitted for your role. |
| `books_ledger_draft` | draft | any signed-in user | Drafts a finance-ledger proposal or bank reconciliation match for approval. |
| `costs_and_payments` | draft | admin, manager, accounts | Lists recorded costs and payments or drafts a new payment for approval. |
| `cost_payment_review` | draft | admin, manager | Drafts an approval, correction, rejection, or reversal for a cost or payment. |
| `my_petty_cash_and_claims` | read | any signed-in user | Shows your petty cash balance and what the company owes you in reimbursements. |
| `site_expense_draft` | draft | admin, manager, site_engineer | Drafts a site expense for approval (within the ₹5,000 site limit). |
| `books_reports` | read | admin, accounts | Summarises P&L, Balance Sheet, Cash Flow, Trial Balance, AR Ageing, GSTR-1/3B, TDS Register, and Project Profitability. |
| `period_and_tax_read` | read | admin, manager, accounts | Checks period-close readiness, active period locks, and configured GST/TDS tax rules. |
| `period_and_tax_draft` | draft | admin, accounts | Drafts a period close/lock or tax-rule change for approval. |
| `ledger_reports` | read | any signed-in user | Reads general ledger, trial balance, payables, project costs, journals, and closed periods permitted for your role. |
| `projects_and_tasks_read` | read | any signed-in user | Lists projects you can access, open tasks, site reports, documents, home/rhythm, and waiting items. |
| `project_budget_and_rates` | read | admin, manager, accounts | Views project budgets, money totals, and billable time rates. |
| `purchase_and_boq_read` | read | admin, manager, accounts | BOQ balance of a project (ordered against planned, with the 8% allowance), the last three rates for an item, the open orders of a supplier and the orders not yet fully billed. Read-only; projects you may see only. |
| `time_and_status_propose` | draft | accounts, admin, architect, manager, site_engineer | Proposes a time entry or daily status update for approval. |
| `people_leave_draft` | draft | accounts, admin, architect, manager, site_engineer | Drafts a leave request, a leave cancellation or an attendance fix for approval, the same as the People screen. |
| `time_workload_read` | read | admin, architect, manager | Checks team workload and capacity before assigning tasks. |
| `timer_and_work_propose` | draft | admin, architect, manager, site_engineer | Starts or stops a task timer, proposes work structure changes, and drafts project notes, task comments and new tasks from what the person says. |
| `project_and_work_manage` | draft | admin, manager | Views project members, recycle bin, templates, transitions, and proposes project budgets. |
| `project_members_admin` | draft | admin | Updates project members and runs administrative rhythm or waiting checks. |
| `tickets_and_approvals_read` | read | any signed-in user | Lists waiting change requests and approval rights. Approving or rejecting uses the card confirm button only, never typed "yes". |
| `approvals_manager_review` | draft | admin, manager | Views approvals, portal decisions, schema suggestions, and submits or reviews proposals. |
| `viewspecs_and_dashboards` | draft | accounts, admin, architect, manager, site_engineer | Previews, validates, and proposes saved views and dashboard templates. |
| `records_and_views_read` | read | any signed-in user | Reads custom record types, graph/universal records, saved views, dashboards, form fields, and intake items. |
| `portal_staff_actions` | draft | admin, architect, manager | Views client portal status, deliverables, and conversations, and proposes client-visible updates. |
| `admin_ops_and_schema` | draft | admin | Admin-only operations for portal setup, AI call logs, record-type dictionary, and schema improvements. |

PDF look (logo, brand colour, company block, payment-history default, and a Standard or Compact layout style for each document) is a display setting in `settings` key `pdf_brand`, changed only by the Admin on the Document look screen.

Read-only helpers behind these actions: `studioos/bookkeeping_find.py` (find by amount or number, also used by the search box), `studioos/month_end.py` (the Month-end checklist screen, `monthend`), `studioos/bookkeeping_share.py` (reminder and payment-note messages).


## 3b. How much of the application chat covers (`studioos/chat_coverage.py`)

Plan: `CHAT_EVERYTHING_PLAN.md`. The rule: only what the person's role may do; sensitive screens get a link and are never changed from chat.

<!-- chat-coverage:start -->
| Label | Routes | Meaning |
| --- | --- | --- |
| `ready` | 72 | Chat can do it today. |
| `link` | 201 | Sensitive screen: chat gives a link, never a change. |
| `unsupported` | 209 | This operation is not implemented as a chat answer or proposal. |
| `never` | 191 | Not for chat (sign-in, health, file transfer, the portal, and similar). |
| `later` | 0 | Planned phase of `CHAT_EVERYTHING_PLAN.md`. |

The unsupported count includes older action groups that never implemented all the operations they named. Report-specific status and inputs are in `studioos/chat_capabilities.py`.
<!-- chat-coverage:end -->

---

## 3c. What the AI analyst may read (`studioos/data_workspace.py`)

When `STUDIOOS_AGENT_CHAT=true`, the chat agent answers open questions from a private, read-only copy of the data one
person may see. It is built per person, never touches the live database, and never contains tax identifiers, bank
details, journal or ticket numbers, keys or secrets. A table not listed here does not exist in the copy.

| Table | What it holds | Who gets it |
|---|---|---|
| `projects` | Projects | Assigned projects (all for admin, manager and money roles) |
| `tasks` | Tasks, status, priority, dates | Tasks the person may see |
| `time_entries` | Minutes logged per person and date; rates and cost only for rate roles | Own entries; everyone's for admin and manager |
| `work_leave` | Approved leave and holidays, from `leave_requests` (the record) and the older `work_leave` rows not cancelled | Own; everyone's for admin and manager |
| `site_reports` | Site notes per project | Assigned projects |
| `milestones` | Milestones with target date, status, progress | Assigned projects |
| `drawings` | Drawing revisions: number, title, discipline, revision, status, notes | Assigned projects |
| `rfis` | RFIs and submittals with their answers | Assigned projects |
| `boq_items` | Bill of quantities: planned and completed; rate only for rate roles | Assigned projects |
| `staff` | Names and roles | Self; everyone for admin and manager |
| `sales_invoices` | Posted, not reversed client invoices | Admin, manager, accounts |
| `sales_receipts` | Posted, not reversed receipts | Admin, manager, accounts |
| `supplier_bills` | Posted, not reversed supplier bills | Admin, manager, accounts |
| `bill_payments` | Posted, not reversed bill payments | Admin, manager, accounts |
| `companies` | The firm's accounting companies | Admin, manager, accounts |
| `accounts` | Active postable accounts of each company's chart | Admin, manager, accounts |
| `expense_categories` | Approved, active expense categories per company (the forms' own list) | Admin, manager, accounts |
| `parties` | Client and supplier names; phone and e-mail for contact roles | Parties the person may see |
| `quotations`, `purchase_orders`, `credit_notes`, `client_advances`, `write_offs`, `expenses` | Sales and purchase records; money ones posted and not reversed | Admin, manager, accounts |
| `task_comments` | Comments on tasks | Comments of tasks the person may see |
| `project_chat` | Team messages per project | Project chat roles, their projects |
| `client_messages`, `client_decisions` | Client conversation and decisions | Roles that may speak to a client, their projects |
| `attendance` | People check-ins with their approval | Own; everyone's for admin and manager |
| `holidays` | Studio holidays | Everyone |
| `invoice_lines` | Lines of client invoices | Money roles; lines follow the record they belong to |
| `quote_lines` | Lines of quotations | Money roles; lines follow the record they belong to |
| `order_lines` | Lines of purchase orders | Money roles; lines follow the record they belong to |
| `bill_lines` | Lines of supplier bills | Money roles; lines follow the record they belong to |
| `expense_lines` | Lines of split expenses | Money roles; lines follow the record they belong to |
| `supplier_credits` | Credits from suppliers | Money roles; lines follow the record they belong to |
| `order_bills` | Supplier bills raised against purchase orders | Money roles; lines follow the record they belong to |
| `order_bill_bank_payments` | Bank payments of those bills | Money roles; lines follow the record they belong to |
| `order_bill_cash_payments` | Cash payments of those bills | Money roles; lines follow the record they belong to |
| `client_refunds` | Money returned to clients | Money roles; lines follow the record they belong to |
| `supplier_refunds` | Money suppliers returned | Money roles; lines follow the record they belong to |
| `record_<key>` | One table per active custom record type (section 2), created by the firm | Same rules as the screens: rows of visible projects, company-wide only where the type allows, money fields only for finance roles |

**Money figures use the app's own reports.** Raw tables can mislead for accounting (reversals, locked periods,
outstanding balances, tax). For roles that may read Books, the agent also has a `books_report` tool. It runs the same
governed reports chat already offers (`chat_actions.run_ai_action` for `books_reports`, `ledger_reports` and
`books_ledger_query`), and the reports and fields offered come from `chat_capabilities`. Roles without Books
access do not get the tool.

**Taxonomy.** The agent is told the allowed values of governed columns and the firm's own vocabulary. Both are read
from the sources below, never typed into the copy:

- Task statuses and priorities: `task_panel.TASK_STATUSES`, `VALID_STATUSES`, `ACCEPTED_PRIORITIES`; what counts as
  finished: `work_rules_core.CLOSED_TASK_STATUSES`.
- Time entry states: `time_rules_core.ENTRY_STATUSES`. Leave kinds: `time_rules_core.LEAVE_KINDS`. Roles: `roles.ALL_ROLES`.
- Expense categories, file categories, drawing, milestone and RFI lists, boq units, custom form fields:
  `ontology_context.build_ai_context` for that person (retired options and hidden categories are left out).

Retired options of a custom enum field are listed but marked `retired`: old records that use them still count, but the
agent never proposes them. Tables and charts the agent shows are saved with the reply (`chat_block_snapshots`) together
with the person's access fingerprint; a reopened conversation shows them only while that access is unchanged, and
re-validates them first.

`tests/test_data_workspace_ontology.py` fails when a governed value list drifts from its source or a table here is
undocumented. Task priorities are one list, `work_rules_core.TASK_PRIORITIES` (Low, Medium, High, Critical). `Urgent` is
an older word that saved tasks may still hold, so it is read but no longer offered.

A supplier is stored as `parties.kind = vendor`. The agent is given the stored kinds with their labels
(`project_links.CLIENT_KINDS`, `VENDOR_KINDS`), so it looks for the value that exists.

Beyond the copy, the chat agent can open a fixed list of the app's own screens (`studioos/agent_screens.py`). Each
screen runs its own role and project checks for that person, saves nothing, and pay, keys and account numbers are removed
from the answer. `read_files` opens approved PDF and text uploads the person may download; scans and photos have no words to read.
`tests/agent_coverage.py` sorts every table into: in the copy, read through a screen, never read, or
not wired yet; a test fails when a new table is not sorted.

---

## 3d. The chart of accounts (plan: `CHART_OF_ACCOUNTS_PLAN.md`)

An account is an append-only history: `gl_accounts` holds the identity and `gl_account_profiles` holds the newest place, name, code, type and purposes (the newest row wins). Whether an account may be posted to is decided in one place, `chart_rules.account_is_postable`. Every change is an approval-ticket item of the types in `chart_of_accounts.CHART_TYPES`; chat reads the account page and watched accounts (`books_ledger_query`: `account_page`, `watchlist`) and never changes an account.

| Concept | Where it lives | Rule |
| --- | --- | --- |
| Account type and purpose | `chart_rules.ACCOUNT_TYPES`, `ACCOUNT_PURPOSES` | A locked purpose (for example payable, bank, cash, tax) cannot be re-typed. |
| Where an account is used | `chart_usage.where_used` | The only source of the reasons an account cannot be made inactive. |
| Default accounts | `finance_default_accounts` (`chart_rules.default_account`) | Read by the posting paths; a change affects later entries only. |
| Code rules | `finance_chart_settings` | Series, auto numbering and require-a-code apply to new accounts only. |
| Move entries and merge | `chart_moves`, `finance_entry_moves` | A correcting journal per moved line; the original stays untouched; a line moves once. |
| Opening balances | `chart_of_accounts.opening_plan` | One live opening at a time; a difference goes to Opening Balance Adjustments. |
| Lock area `accounts` | `period_core.AREAS` | Covers manual journals, text entries, moves and openings. |
| Trial balance | `financial_statements.trial_balance_report` | The only trial balance; the kernel's reads it. |
| Account watchlist | `finance_account_watches` | A personal preference; no ticket. |

## 3e. Banking, reports, tags and fixed assets (plan: `CHART_OF_ACCOUNTS_PLAN.md` Part B)
Every change below is an approval-ticket item. Money is whole paise. Tables are append-only unless said otherwise.
- **Bank matching v2** (`bank_matching.py`): `finance_bank_match` (several lines to several entries, with adjustments), `finance_bank_unmatch`, `finance_bank_line_exclude`, `finance_bank_line_restore`. Rows: `finance_bank_matches`, `finance_bank_match_parts`, `finance_bank_unmatches`, `finance_bank_line_exclusions`, `finance_bank_line_restores`. Rules v2 add `criteria`, `match_all`, `record_as` to `finance_bank_rules`.
- **Bank periods, deposits, access** (`bank_periods.py`): `finance_bank_period_reconcile` and `finance_bank_period_unreconcile` (a reconciled period refuses matches, un-matches and postings dated inside it), `finance_deposit` (receipts in Undeposited Funds moved to a bank in one journal), `finance_bank_access` (who may see a bank; no row means every finance role). Rows: `finance_bank_period_recs`, `finance_bank_period_rec_undos`, `finance_deposits`, `finance_deposit_parts`, `finance_bank_access`. `registered_banks.kind` is `bank` or `card`.
- **Bank file formats** (`bank_formats.py`): OFX, QIF, camt.053, CSV and Excel are read into statement lines. Nothing is evaluated or executed; XML with a DOCTYPE or entities is refused.
- **Reports** (`report_engine.py`, `report_more.py`, `report_pdf.py`, `report_saved.py`): one runner for every statement report (`GET /api/books/reports/run`), with period presets, compare columns and a drill-down filter. `finance_saved_reports` and `finance_report_schedules` are a person's preferences (not business records). A schedule sends an in-app notice with a sign-in link, never figures, and only to roles in `AMOUNT_ROLES`.
- **GST and tax** (`gst_recon.py`): GSTR-2B reconciliation compares an uploaded file with recorded supplier bills (₹1 tolerance per tax head) and stores nothing; TDS receivable reads client receipts.
- **Expenses** (`expense_tools.py`): split one bill across projects, copy an expense, add up to 50 at once. All three draft ordinary `finance_expense` items.
- **Reporting tags** (`report_tags.py`): `finance_tag_define`, `finance_tag_assign`; rows `finance_reporting_tags`, `finance_journal_tags`. Up to 5 tags, 200 options each. A tag never changes a ledger amount.
- **Fixed assets** (`fixed_assets.py`): `finance_asset_register`, `finance_asset_depreciate`; rows `finance_fixed_assets`, `finance_asset_depreciations`. Straight line or written-down value, first month pro rata, never below salvage; each month posts one journal per asset.
- **Screens:** `static/books_more.js` (under Reports) covers more reports, bank reconciliation, tags, fixed assets and the GSTR-2B check.

**Journal tools (v99).** `journal_tools.py`: `finance_journal_templates` (a person's saved layout, a preference) and `finance_auto_reversals` (a plan to reverse a posted manual journal on a later date; the daily rhythm job drafts the reversing `finance_manual_journal` for approval, once). Copy, CSV import and print reuse the existing manual-journal ticket and `render_report_pdf`. The `year_end_adjustments` report lists journals entered after their financial year ended.

**Budgets v2.** `budget_tools.py` builds twelve `finance_account_budget` items for a year, or copies a year with a rise; no new tables. The runner gained `budget_vs_actual`, `ap_ageing`, `ar_ageing`, `gstr1`, `gstr3b` and `tds_register`, and `compare_projects` for profit and loss and cash flow.

**Round 3 (v100).** `gst_treatment.py` reads the newest `party_tax_profiles` row by bill date. `finance_direct_bills.rcm_kind` and `rcm_paise` record reverse charge. `finance_bank_import_mappings` (one row per bank, a preference) keeps the CSV mapping. `finance_account_budgets.project_id` (nullable) makes a budget per project. `report_engine.register_kind` adds a report for a new data source.

## 4. Shared categories (Taxonomy rules)

1. **Retire, never rename or delete:**
   - Universal `enum` fields support `retired_options`: retired choices disappear from new pickers while remaining valid on existing records and reports.
   - Books `FinanceExpenseCategory` rows are append-only: retiring appends a new `retired=True` version so historical `FinanceExpense` records keep their category name untouched.
2. **Always include `"Other"`:** Every governed list includes `"Other"` so staff and AI never invent labels or force a wrong match.
3. **Governed file categories (`Document.category`):** `Drawing`, `Render`, `Material selection`, `Quotation`, `Contract`, `Invoice`, `Site photo`, `Report`, `Other` — changed only via approved `document_categorize` tickets.
4. **Governed names for documents and payments (used by chat and the PDFs):**
   - PDF document kinds: `invoice`, `bill`, `receipt`, `credit note`, `quotation`, `purchase order`, `payment voucher`, `remittance advice` (plus vendor statement and client statement).
   - PDF layout styles: `standard`, `compact` (chosen per document kind).
   - Payment-history row kinds: `payment`, `tds`, `advance`, `credit`. A reversed row is shown as Reversed and never counted.
   - Document statuses: `Paid`, `Partially paid`, `Overdue`, `Unpaid`, `Void`.

---

## 5. Non-negotiable invariants

- **The AI proposes; a person approves.** Nothing writes to a business table except an approved ticket commit (enforced by ORM and SQL guards in `studioos/db.py`).
- **Whole paise only.** All money is stored as integer paise; corrections are new reversing entries, never overwrites.
- **Two-person rule for money.** The creator of a money entry cannot approve it (only the Admin/owner has the audited exception).
- **Project access everywhere.** Every query, report, file download, and AI prompt filters by `studioos/access.py`.
- **Privacy masking for external AI.** Client names, contacts, and amounts are masked via `studioos/privacy_mask.py` before leaving StudioOS.
- **Append-only history.** `audit_events`, `chat_messages`, and posted Books/GL tables are immutable.
- **Additive migrations only.** Every schema change adds tables or nullable/defaulted columns with an upgraded-equals-fresh test.

---

## 6. The AI's vocabulary and known overlaps (audit of 9 Dec 2026, `AI_ONTOLOGY_AUDIT.md`)

### 6a. Where each governed list is defined (import it; never retype it)

| List | Defined once in | AI context key (`ontology_context.build_ai_context`) |
| --- | --- | --- |
| AI answer intents | `providers.INTENTS` (the prompt and the answer check both read it) | — (in the system prompt) |
| Finished task statuses | `work_rules_core.CLOSED_TASK_STATUSES` | — |
| File categories | `document_categories.FILE_CATEGORIES` | `file_categories` |
| Client deliverable kinds | `business_packs/client_portal.json` (`client_deliverable.kind`); `client_portal_staff.KINDS` and `document_categories.DELIVERABLE_KIND_MAP` must agree (tested) | in `record_types` |
| Books expense categories | `finance_expense_categories` rows (per company, retire-never-delete) | `expense_categories` |
| Issue types, severities and every other pack enum | the pack JSON in `studioos/business_packs/` | in `record_types` |
| Milestone, drawing, RFI, BOQ and leave-request lists | `work_mgmt_models.py` | `milestone_statuses`, `milestone_phases`, `drawing_disciplines`, `drawing_statuses`, `rfi_kinds`, `rfi_statuses`, `boq_units`, `leave_kinds`, `leave_statuses` |
| PDF document kinds, payment-history row kinds, document statuses | `chat_actions.py` (`DOC_LABEL`, `PAYMENT_ROW_KINDS`, `DOCUMENT_STATUSES`) | `pdf_document_kinds`, `payment_history_row_kinds`, `document_statuses` |
| Who may do what | `roles.py` | `chat_actions` (already filtered to the person's role) |

How the AI receives them: `providers.reference_data` sends every governed list whole, then every record type's key, title
and aliases, then field details while room is left (`LIST_CAP`, `REFERENCE_CAP`). It never cuts inside the JSON. When the
AI answers `generic_record` with the key, title or alias of an active record type, chat drafts **that** type through
`graph_card.draft` (the type's own reader and checks), never a new kind of record.

### 6b. Built-in reference notes (`new_types.SUPPORTED_FLEXIBLE_REFERENCE_TYPES`)

`generic_record` may also save a free-form note (`flexible_records`, no field checks) of these built-in kinds:
`note`, `site_note`, `quality_issue`, `task_suggestion`, `client_receipt`, `payment`, `advance_payment`, `change_order`,
`decision`, `delivery`, `labour_entry`, `invoice_record`, `client_invoice`, `document_revision`, `file_attachment`,
`category_budget`, `site_observation`, `material_delivery`, `work_progress`, `task_update`, `task_progress`,
`project_status_change`. They are **reference notes, not business records**: they are not posted to Books, not counted in
reports of the governed records, and their values are not checked against any list.

### 6c. Known overlaps (one real-world thing stored in more than one place)

Each needs the owner's choice of the one place of record (`AI_ONTOLOGY_AUDIT.md`, decisions D1–D4). Until then, new code
must not add a further copy, and a report must say which one it counts.

| Real-world thing | Governed record | Also stored as |
| --- | --- | --- |
| A site defect or snag | `work_issue` (pack: `issue_type`, `severity`, photos, reports) | `quality_issue` reference note (offline reader, free text, severity `medium` in lower case) |
| A milestone | `project_milestones` — **the record** (owner decision D3; statuses `planned`, `in_progress`, `done`, `delayed`) | `milestone` pack type (`milestone_status` enum; a draft that repeats a built milestone carries a warning) |
| Leave | `leave_requests` — **the record** (`leave`, `sick`, `holiday`, `other`) | `work_leave` (older rows only, read until cancelled) and the `leave_request` pack type |
| Hours worked | `time_entries` — **the record** (owner decision D3) | `timesheet_entry` pack type (a draft for a day already logged carries a warning); `labour_entry` reference note |
| A drawing revision | `drawing_revisions` | `document_revision` reference note |
| A delivery of materials | `finance_goods_receipts` | `delivery` and `material_delivery` reference notes |
| Money received or paid, an invoice | Books (`sales_receipts`, `sales_invoices`, `finance_supplier_payments`, ...) | `payment`, `client_receipt`, `advance_payment`, `client_invoice`, `invoice_record` reference notes |
| A client decision | `client_decisions` (portal) | `decision` reference note |
| A site update | `site_reports` | `site_note`, `site_observation`, `work_progress` reference notes |
| A contact who supplies | `parties.kind = vendor` | called `system.supplier` in the universal engine |

---

## 7. Every table

<!-- table-index:start -->
259 tables. Generated from the models by `python -m studioos.ontology_tables --write`; do not edit by hand. A table listed here but not described above is still part of StudioOS: describe it above when it holds business records.

| Module | Tables |
| --- | --- |
| `studioos/ai_turn_models.py` | `ai_draft_versions`, `ai_drafts`, `ai_turn_events`, `ai_turns`, `chat_message_sources` |
| `studioos/announcement_models.py` | `announcement_acks`, `announcements` |
| `studioos/attendance_models.py` | `people_checkin_decisions`, `people_checkin_evidence`, `people_checkins` |
| `studioos/budget_models.py` | `budget_breaches`, `work_budgets` |
| `studioos/client_portal_models.py` | `client_chat_messages`, `client_contacts`, `client_conversation_proofs`, `client_decisions`, `client_login_codes`, `client_sessions`, `portal_activity`, `portal_activity_reads`, `project_portals` |
| `studioos/db.py` | `accounting_entities`, `accounting_policies`, `ai_call_log`, `ai_corrections`, `approval_ticket_items`, `approval_tickets`, `asked_questions`, `audit_events`, `calendar_feeds`, `chat_alert_preferences`, `chat_block_snapshots`, `chat_card_tokens`, `chat_feedback`, `chat_figure_snapshots`, `chat_messages`, `chat_revisions`, `chat_sessions`, `closed_accounting_periods`, `connector_tokens`, `context_summaries`, `costs`, `custom_field_values`, `data_dictionary_entries`, `documents`, `field_rules`, `finance_account_budget_clears`, `finance_account_budgets`, `finance_account_watches`, `finance_advance_allocations`, `finance_advance_policies`, `finance_allocation_undos`, `finance_asset_depreciations`, `finance_attachments`, `finance_auto_reversals`, `finance_bank_access`, `finance_bank_import_mappings`, `finance_bank_line_exclusions`, `finance_bank_line_restores`, `finance_bank_match_parts`, `finance_bank_matches`, `finance_bank_period_rec_undos`, `finance_bank_period_recs`, `finance_bank_reconciliations`, `finance_bank_rule_stops`, `finance_bank_rules`, `finance_bank_statement_lines`, `finance_bank_unmatches`, `finance_bank_unreconciliations`, `finance_cash_advance_allocations`, `finance_chart_settings`, `finance_default_accounts`, `finance_deposit_parts`, `finance_deposits`, `finance_direct_bill_allocations`, `finance_direct_bill_lines`, `finance_direct_bill_payments`, `finance_direct_bills`, `finance_entry_moves`, `finance_expense_billings`, `finance_expense_categories`, `finance_expense_lines`, `finance_expenses`, `finance_fixed_assets`, `finance_goods_receipts`, `finance_inventory_policies`, `finance_items`, `finance_journal_tags`, `finance_journal_templates`, `finance_manual_journals`, `finance_material_issues`, `finance_petty_cash_accounts`, `finance_po_closures`, `finance_project_companies`, `finance_purchase_orders`, `finance_recurring_entries`, `finance_recurring_entry_stops`, `finance_report_schedules`, `finance_reporting_tags`, `finance_reversals`, `finance_saved_reports`, `finance_staff_accounts`, `finance_staff_reimbursements`, `finance_standard_installs`, `finance_supplier_advances`, `finance_supplier_bills`, `finance_supplier_cash_advances`, `finance_supplier_cash_payments`, `finance_supplier_payments`, `finance_supplier_refunds`, `finance_tax_settings`, `finance_text_entries`, `finance_transfers`, `finance_vendor_credits`, `financial_adjustments`, `flexible_records`, `gl_account_profiles`, `gl_accounts`, `gl_journals`, `gl_lines`, `gl_posting_recipes`, `google_connections`, `improve_suggestions`, `intake_imports`, `intake_items`, `invitations`, `job_runs`, `login_attempts`, `login_sessions`, `mcp_calls`, `name_aliases`, `new_type_inbox`, `notification_email_choices`, `notification_emails`, `notification_events`, `notification_preferences`, `notification_pushes`, `notification_reads`, `parties`, `password_resets`, `payment_reversals`, `payments`, `private_record_notes`, `project_budget_revisions`, `project_members`, `project_parties`, `projects`, `push_subscriptions`, `record_attachments`, `record_comments`, `record_follows`, `record_locks`, `record_types`, `registered_banks`, `sales_advance_allocations`, `sales_advances`, `sales_client_refunds`, `sales_credit_note_allocations`, `sales_credit_notes`, `sales_invoice_lines`, `sales_invoice_write_offs`, `sales_invoices`, `sales_quote_acceptances`, `sales_quote_lines`, `sales_quotes`, `sales_receipts`, `schema_designs`, `schema_migrations`, `schema_suggestions`, `settings`, `site_reports`, `summary_deliveries`, `task_comments`, `task_templates`, `tasks`, `ticket_record_events`, `ticket_record_links`, `todoist_connections`, `universal_calculations`, `universal_document_definition_revisions`, `universal_document_issues`, `universal_document_templates`, `universal_edges`, `universal_metadata_versions`, `universal_pack_installs`, `universal_record_revisions`, `universal_relationship_types`, `universal_reports`, `universal_saved_views`, `universal_type_changes`, `universal_view_definitions`, `universal_workflow_notices`, `universal_workflows`, `user_profiles`, `users`, `write_journal` |
| `studioos/passkey_models.py` | `enrolment_links`, `passkey_challenges`, `passkeys` |
| `studioos/people_models.py` | `people_attendance_corrections`, `people_jobs`, `people_leave_adjustments`, `people_leave_policies`, `people_profiles`, `people_team_members`, `people_teams` |
| `studioos/period_models.py` | `legal_holds`, `party_tax_profiles`, `period_area_locks` |
| `studioos/po_models.py` | `finance_po_lines` |
| `studioos/projectchat.py` | `project_chat_messages` |
| `studioos/sitework_models.py` | `drawing_lineups`, `drawing_pin_reviews`, `drawing_pins`, `drawing_site_use`, `drawing_use_log`, `photo_markups`, `site_check_answers`, `site_check_templates`, `site_checks`, `site_photos`, `site_report_details`, `site_report_lines`, `site_report_workers`, `site_settings`, `site_snag_events`, `site_snags` |
| `studioos/snag_photos.py` | `snag_photos` |
| `studioos/taxdata.py` | `tax_rules` |
| `studioos/time_models.py` | `cost_rates`, `staff_salaries`, `task_estimates`, `time_entries`, `time_entry_log`, `time_timers`, `work_holidays`, `work_leave` |
| `studioos/viewspec_models.py` | `view_spec_versions`, `view_specs` |
| `studioos/work_mgmt_models.py` | `boq_items`, `drawing_revisions`, `leave_requests`, `project_milestones`, `project_rfis` |
| `studioos/work_models.py` | `project_areas`, `project_baselines`, `project_classifications`, `project_delivery_versions`, `project_pins`, `project_schedule_settings`, `project_stages`, `project_updates`, `project_widget_order`, `task_links`, `task_structure`, `work_deletions`, `work_templates`, `work_transition_log`, `work_workflows` |
<!-- table-index:end -->
