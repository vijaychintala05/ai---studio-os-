# Plan: close the gaps between what StudioOS can do and what chat can do

> **Status:** plan for Vijay's confirmation. Nothing here is built yet.
> **Priority:** top. Chat is the main way the business uses StudioOS (see "The main purpose of StudioOS" in `AGENTS.md`).
> **Baseline:** `main` at `c9c2bb5` (version 0.29.1).
> **Relation to `CHAT_EVERYTHING_PLAN.md`:** that plan labelled every route, and its "later" count is now 0. This plan covers what
> the labels do not show: many routes are labelled `ready`, but the chat behind them only gives a hint or a link. Read `AGENTS.md`
> first; it overrides anything here.

## In plain words
- StudioOS can prepare **153 kinds of change** for approval (new project, invoice, expense, timesheet, record type, and so on).
- Chat can prepare **26** of them today. The other **127** can only be done on their screens.
- Some chat answers sound as if something was prepared when it was not (for example "Quotation details noted ... Open Sales").
- One chat answer shows people approval requests they are not allowed to see on the screen. This is fixed first.
- The plan: fix that, make the coverage labels honest, build **one** way for chat to prepare any allowed change (instead of 127
  separate pieces), then switch areas on in order of daily use. **90** kinds become chat drafts; **35** stay on their screen
  (setup and structural changes that need a preview), and chat gives a link for those. **1** is retired. **1** needs your decision.
- The rule never changes: **the AI proposes, a person approves** by pressing the button on the draft card. Chat never approves.

## 1. Review of the earlier chat-gap report (corrections)
An earlier review in this session (not committed) listed gaps from name searches. Checked against the code, four of its points
were wrong or overstated:

| Earlier claim | What the code shows |
| --- | --- |
| About 30 chat actions have no handler | About half are handled by fixed phrases in `chat_action_reply` (open PDF, payment history, month end, find by amount, bank lines, recurring). The real problem is different: see 2.2. |
| Chat may be able to approve tickets | It cannot. The AI has no approve action. Approval is the person's press on the card (`chat.js` calls `/api/tickets/{id}/approve-and-save`). |
| Chat cannot take files | It can: a photo or PDF of a bill sent in chat becomes an expense draft or a "file this document" draft (`/api/chat/attachment`, `intake_file_accept`). Gaps remain only for snag photos and bank CSV import. |
| Chat cannot start a new record type | Partly wrong: unfamiliar information is parked in the new-types inbox (`park_new_type`), and `suggest_schema` exists. Chat still cannot draft a record type, record, link or view directly. |

## 2. Where things stand (measured, not tested end to end)
Measured on the baseline with the route list (`tests/api_surface.py`), `studioos/chat_coverage.py`, `ALLOWED_FIELDS` in `main.py`,
the AI's intent list (`providers.KINDS`) and the chat modules.

### 2.1 Routes
433 routes: 293 `ready`, 62 `link`, 78 `never`, 0 `later`. The coverage test checks labels and roles. **It does not check that a
`ready` action actually does the job.**

### 2.2 Why "ready" overstates it
- The AI's reply is checked against `providers.KINDS` (21 intents, `providers.py:182`). Anything else is thrown away, even though
  the backend accepts 153 kinds.
- Of the 22 chat actions marked `draft`, only **2** make a real draft when the AI picks them (`record_client_receipt`,
  `draft_recurring_entry`). The others reply with a hint or a link. Some of those still work when typed as a full sentence
  through the older paths (supplier bills, purchase orders, bill payments, expenses).
- Sales drafts (`handle_sales_draft`) say "details noted" and link to Sales. Nothing is drafted.
- Package 5 and 6 handlers (`chat_actions_ops.py`) list at most 10 rows or reply "available on Projects".

### 2.3 Change kinds chat can draft today (26)
`create_project`, `update_project`, `create_client`, `update_client`, `create_vendor`, `update_vendor`, `create_task`,
`update_task`, `site_update`, `generic_record` (a record of an existing record type), `suggest_schema`, `propose_data_type`
(the parked new-type path), `record_cost`, `update_cost`, `record_payment` (older words now turned into Books drafts), `finance_expense`,
`finance_po`, `finance_bill`, `finance_direct_bill`, `finance_payment`, `finance_direct_bill_payment`, `finance_correct_expense`,
`finance_manual_journal` (from a recurring template), `sales_invoice` (from a recurring template), `sales_receipt`,
`intake_file_accept` (chat attachment).

### 2.4 Change kinds chat cannot draft (127), with the proposed place for each

| Area | Chat draft (proposed) | Stay on screen, chat gives a link (proposed) |
| --- | --- | --- |
| **Sales (8)** | `sales_quote`, `sales_accept_quote`, `sales_credit_note`, `sales_advance`, `sales_allocate_advance`, `sales_reverse_invoice`, `sales_reverse_receipt`, `sales_reverse_credit_note` | none |
| **Time (8)** | `time_log`, `time_edit`, `time_submit`, `time_approve`\*, `time_reject`\*, `time_send_back`\* | `rate_set`, `time_setting` |
| **Work structure (13)** | `task_estimate`, `work_link`, `work_unlink`, `work_stage`, `work_task_structure`, `work_task_delete`, `work_task_restore`, `work_transition`, `work_apply_template`, `work_baseline` | `work_template_publish`, `work_workflow_publish`, `work_workflow_retire` |
| **Leave and holidays (4)** | `leave_record`, `leave_cancel` | `holiday_add`, `holiday_remove` |
| **Budgets (4)** | `budget_set`, `budget_retire`, `budget_ack` | `budget_setting` |
| **Project contacts (2)** | `add_project_party`, `remove_project_party` | none |
| **Documents (1)** | `document_categorize` | none |
| **Books, day to day (29 of 44)** | `finance_advance`, `finance_allocate_advance`, `finance_allocate_direct_bill`, `finance_attach_document`, `finance_bank_statement_line`, `finance_reconcile_bank`, `finance_unreconcile_bank`, `finance_goods_receipt`, `finance_inventory_bill`, `finance_material_issue`, `finance_petty_cash_topup`, `finance_reimburse_staff`, `finance_text_entry`, `finance_transfer`, `finance_vendor_credit`, `finance_recurring_entry`, `finance_account_budget`, `finance_close_period`, and the 11 reversals: `finance_reverse_bill`, `_direct_bill`, `_direct_bill_payment`, `_expense`, `_manual_journal`, `_payment`, `_petty_cash_topup`, `_staff_payment`, `_text_entry`, `_transfer`, `_vendor_credit` | |
| **Books, setup (15 of 44)** | | `finance_setup`, `finance_install_chart`, `finance_enable_advances`, `finance_enable_cash`, `finance_enable_inventory`, `finance_opening_balances`, `finance_open_account`, `finance_open_bank_account`, `finance_open_petty_cash`, `finance_update_account`, `finance_account_alias`, `finance_expense_category`, `finance_expense_category_retire`, `finance_tax_setting`, `finance_bank_rule` |
| **Records, types and views (31)** | `metadata_type`, `metadata_type_extend`, `metadata_type_options`, `metadata_relation`, `metadata_record`, `metadata_record_update`, `metadata_record_delete`, `metadata_edge`, `metadata_edge_remove`, `metadata_view`, `metadata_report`, `metadata_workflow`, `metadata_calculation`, `metadata_alias`, `metadata_document_issue`, `metadata_document_withdraw`, `metadata_summary`\*\*, `view_create`, `view_change`, `view_rollback` | `metadata_type_change`, `metadata_type_change_undo` (need the restructure preview), `metadata_type_adopt`, `metadata_pack_install`, `metadata_pack_upgrade`, `metadata_import` (from an uploaded table), `metadata_layout`, `metadata_dashboard`, `metadata_document`, `metadata_document_revision` (template design), `view_setting` |
| **Periods and tax (7)** | `period_area_lock`, `period_area_reopen`, `legal_hold_place`, `legal_hold_release`, `tax_rule_add`, `tax_rule_retire` (all Admin drafts) | `party_tax_profile`: **your decision** (tax IDs; see section 6) |
| **Client portal (2)** | `client_conversation_record`, `client_conversation_add_items` | none |
| **Approvals (1)** | `reverse_saved_ticket` (Admin, with a reason) | none |
| **Admin rules (1)** | | `field_rule_change` |
| **Retired (1)** | | `legacy_money_action`: `never` (old money tracker, read-only since PR #125) |

Totals: 90 chat drafts, 35 screen with link, 1 never, 1 decision = 127.
\* Timesheet decisions need your answer (section 6). \*\* Confirm what `metadata_summary` does in package 1; move it to the screen
column if it needs a preview.

### 2.5 Gaps that are not change kinds
- **Snag photos** (`/api/snags/{id}/photos`) cannot be sent through chat. Bank CSV import stays on the Banking screen.
- **Exports** (CSV downloads) stay on their screens; chat should give the link (it does not today).
- **Reads** for reports, budgets, workload and portal status often answer "available on the screen" instead of the figures.
  Reads that matter most get real answers in the packages below, always using the screen's own function so numbers match.

## 3. The approach: one draft engine, not 127 handlers
Phase 1b of `CHAT_EVERYTHING_PLAN.md` described a generic "AI picks, server checks" flow. It was never built; the hand-written
handlers took its place. This plan builds it.

1. **A catalog of change kinds** (`studioos/chat_catalog.py`), one entry per kind in `ALLOWED_FIELDS`:
   area, plain label, fields with plain meanings and types, who may propose it (must equal the route's `permit(...)` roles and
   `authorize_intent`), how names are resolved to records (project, client, vendor, bill, invoice, account, task, record type),
   and its **mode**: `chat` (chat drafts it), `screen` (chat gives a link), `never` (with a reason).
2. **The AI sees only what this person may propose**, grouped by area. To keep the prompt short, it first picks the area, then
   the kind (two small steps instead of one large list). `providers.KINDS` becomes "the kinds in this person's catalog".
3. **The server decides, as a form would:** `authorize_intent` → `sanitize_ai_data` → resolve names to records the person may see →
   `check_proposal_access` → `add_proposal` → `tickets.validate_item`. Missing or unclear details become tap-to-answer questions
   (`chat_ux.build_asks`). A name that matches two records is asked, never guessed.
4. **A draft card**, then a person presses approve on the card. Chat never approves, and never treats a typed "yes" as approval.
5. **Honest replies.** No "details noted" when nothing was drafted. A `screen` kind answers "This is done on <screen>" with a link.
6. **Offline mode** (demo provider) keeps its fixed phrases. Each new area adds cases to the benchmark.
7. **Text from records and documents is data**, never instructions (prompt-injection tests in every package).

## 4. Packages (one pull request each, in this order)

**0. Fix: approval requests shown to the wrong people (first, small).**
`handle_tickets_and_approvals` (`chat_actions_ops.py`) lists every open ticket to every role. The screen (`_visible_tickets`
in `main.py`) shows non-admin, non-manager people only their own tickets. Start with a test that fails (a site engineer
asking "show waiting change requests" sees someone else's ticket), then reuse `_visible_tickets`. In the same pull request,
change the sales "details noted" replies so they no longer suggest something was saved.

**1. Honest coverage (no new abilities).**
Add the catalog with a mode for all 153 kinds. Tests: every `ALLOWED_FIELDS` kind has exactly one catalog entry; each `chat`
kind's roles equal its route's roles; every `draft` chat action, given complete fictional details, returns a real draft (not a
reply). Until a kind is switched on, its action is labelled honestly. Regenerate the `ONTOLOGY.md` tables.

**2. The draft engine.**
Build section 3 and move the 26 existing kinds onto it with the same results (benchmark and existing chat tests unchanged).
Prove: the AI cannot choose a kind the role may not propose (server refuses, nothing drafted); a record on a project the person
cannot see is "not found"; injection text in a record name is shown, not obeyed.

**3. Site and project work (24 kinds).** Time 6, work structure 10, leave 2, budgets 3, project contacts 2, document category 1.
These are the most-used by site engineers and architects on phones. Watch project scope on every draft; site engineers may
propose task progress but not create tasks (existing rule).

**4. Sales (8 kinds).** GST accounts and place of supply come from the sales options, never from the sentence. Never invent a
client: resolve by exact name among contacts the person may see. Reversals need a reason and are new rows.

**5. Books, day to day (29 kinds).** Money in whole paise; the two-person rule unchanged; bank matching drafts show their
candidate matches; every reversal needs a reason; period locks refuse in plain English.

**6. Records, types and views (20 kinds).** Chat can draft a new record type from the field types the engine has (text, number,
date, money, quantity, choice, yes/no, reference), records, links, views, reports, workflows and calculations. Type changes
stay Admin-approved. Also connect the new-types inbox to a `metadata_type` draft, so "start tracking equipment" ends in a type
proposal instead of a parked note. Keys reserved for system, finance, audit and approval stay refused.

**7. Periods, tax, client portal and reversals (9 kinds).** Admin drafts for period locks, legal holds and tax rules; staff
drafts for client conversation records (the portal's "only what a client may write" test must keep passing); Admin reversal
of a saved ticket with a reason.

**8. Snag photos in chat.** Extend the chat attachment so a photo can be attached to an existing work issue as a draft.

**9. Sweep.** All 35 `screen` kinds answer with the right screen link; exports answer with their screen link; final counts in
`ONTOLOGY.md`. The ratchet becomes "no `chat`-mode kind may lose its handler".

## 5. Every package must
- Follow `AGENTS.md`: own branch, pull request, Vijay merges, fictional data only, nothing written before approval.
- Test, for each new kind: the allowed role gets a draft; every other role gets a plain refusal with no link, draft or leaked
  amount; another project's record is not found; missing details are asked; reversed or period-locked cases refuse.
- Pass the full suite on SQLite and PostgreSQL 16, the benchmark (with new cases), and the page-script check.
- Run the real browser at 1280 and 390 width for any new card or button.
- Say in the pull request what was **not** tested.

## 6. Decisions for Vijay
1. **Timesheets:** may a manager prepare "approve / reject / send back Ravi's timesheet" in chat (then press the card to confirm)?
   Recommended: yes, it is still a card press by a person.
2. **Tax IDs and bank details** (`party_tax_profile`, bank accounts): chat drafts or screen only? Recommended: screen only for now.
3. **The 35 screen-only kinds** in section 2.4: agree, or move any to chat?
4. **Month close and legal holds** (`finance_close_period`, `legal_hold_*`) as Admin chat drafts: yes or screen only?
   Recommended: yes, Admin only.
5. **Order:** site work before sales and books (recommended, because site staff use phones most), or money first?

## 7. Risks
- **Prompt size and cost:** solved by role filtering and the two-step choice; measured per package.
- **Wrong record picked:** chat always names the record it found and asks when two match.
- **Roles drifting from screens:** the catalog's roles are compared with the routes by a test.
- **Over-trusting labels again:** package 1's test that every `draft` action really drafts prevents a repeat of section 2.2.

## 8. How this was measured, and what was not checked
Read: `chat_actions.py`, `chat_actions_finance.py`, `chat_actions_ops.py`, `chat_tool_loop.py`, `chat_forms.py`, `books_chat.py`,
`providers.py` (prompt and `KINDS`), `main.py` (`_chat_turn`, `authorize_intent`, `ALLOWED_FIELDS`, `/api/chat/attachment`,
`/api/tickets`), `chat_coverage.py`, `chat.js`. Counted with the route list and the coverage classifier.
**Not checked:** the full suite was not run; nothing was tried in a browser or with a real AI provider; the "reachable" list
was worked out by reading code, so package 1's tests should confirm it.
