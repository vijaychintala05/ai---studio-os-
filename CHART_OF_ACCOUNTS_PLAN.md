# Plan: a Zoho-grade Chart of Accounts, Banking, Reports and Expenses for StudioOS

> **Status:** plan only. No code, schema or data has been changed. Written 13 Dec 2026 against `main` at `27b5cc9`
> (VERSION 0.32.0, schema `LATEST_VERSION = 90`). Everything marked "from the code" was found by reading, not by
> running. Fictional data only, as always.
>
> **Two parts:**
> - **Part A** (sections 1–12): the chart of accounts itself.
> - **Part B** (sections 13–21): everything that would still fall short of Zoho Books after Part A: banking, reports, expense recording, India tax and the accountant's tools. Taken from `ZOHO_SHORTFALL_REPORT.md`.
>
> Part B builds on Part A (account purposes, the postable-accounts reader, `next_profile`, the `accounts` lock area), so it comes after it in the build order (section 21).
>
> **Who approves:** this work touches `studioos/db.py`, adds a migration and new ticket types, so under AGENTS.md it
> waits for Vijay's yes before merging. The standing rule for routine fixes does not apply.

---

## 1. What we are building, in one paragraph

Zoho Books' chart of accounts is good because of the rules around the list rather than the list itself:

- System accounts are locked.
- An account that was used can never be deleted, only made inactive.
- Mistakes are fixed by moving entries to another account, not by editing them.
- Account codes follow rules.
- Every purpose (receivables, payables, discounts and so on) has a chosen default account.
- Opening balances always balance, through an adjustment account.
- Periods can be locked by area.
- Every account opens to its own ledger, with its files and history.

StudioOS keeps its own stronger rules: every change is an approval ticket, history is append-only, money is in
integer paise, the two-person rule applies, and each person sees only the projects they may see. This plan adds
the Zoho behaviours on top of those rules, across the server, the screens, the chat, the ontology and the
taxonomy, so nothing is left half-wired.

---

## 2. What already exists (so nobody builds it twice)

| Already built | Where | Notes |
|---|---|---|
| Accounts with groups, nature, type, parent, description, other names, append-only versions | `GLAccount`, `GLAccountProfile` (`db.py:775`, `db.py:1990`), `chart_of_accounts.py` | Newest profile row = current state (`_chart_snapshot`). |
| Zoho account types | `ZOHO_ACCOUNT_TYPES` in `chart_of_accounts.py` | Missing: Other Asset, Payment Clearing, Other Liability, Deferred Tax. Extra: `input_tax`, `output_tax` (Indian GST, keep). |
| Standard chart install (versioned, hash-checked, adds only what is missing) | `finance_standards/india_interiors.json`, `install()` | 71 entries. |
| Ticket types `finance_open_account`, `finance_open_bank_account`, `finance_update_account`, `finance_account_alias`, `finance_install_chart`, `finance_opening_balances` | `chart_of_accounts.validate/apply`, routed from `tickets.py:657` and `:859` | `validate` is run again inside `apply` under a company row lock. |
| Chart screen: tree, totals, search, nature filter, "show unused", ledger per account, new-account form | `static/chart.js`, `static/accountedit.js` | The edit panel only offers description and archive. |
| Per-account ledger with opening, period and closing balances | `finance_assurance.general_ledger`, `GET /api/finance-ledger/general-ledger/{entity}/{account}` | Fails when an account has more than `MAX_GL_ROWS` lines (no paging). |
| Reports | `financial_statements.py` (P&L, Balance Sheet, Cash Flow, Trial Balance, project profitability) | They read the account's *current* type and parent from `chart_rows`. |
| Final month close | `ClosedAccountingPeriod`, ticket `finance_close_period` | Blocked if the ledger is unbalanced or fails the integrity checks. No reopen. |
| **Area locks with reasons and reopen** | `period_core.py`, `period_rules.py`, `period_area_locks` | Areas are `sales`, `purchases`, `bank`. Checked by `_check_dated_posting` and `sales_invoices`. *(This corrects my earlier audit: area locks already exist.)* |
| Manual journals, recurring entries, reversals | `FinanceManualJournal`, `FinanceRecurringEntry`, `FinanceReversal`, `ticket_reversal.py` | Posted journals are immutable (`db.py:2072`, plus PostgreSQL triggers in `ledger_guard.py`). |
| Expense categories pointing to accounts | `expense_categories.py`, `FinanceExpenseCategory` | Append-only, can be retired. |
| Chat: chart read, text entries through recipes | `chat_actions_finance.py`, `chart_card.py`, `finance_text.py` | `books_ledger_query` is READY in `chat_coverage.py:144`. |
| AI read-only data copy | `data_workspace.py:185` TableSpec `accounts` | Only `id, entity_id, code, name, kind`. |
| Opening balances (once, 2 to 20 lines, must balance, no Accounts Payable) | `chart_of_accounts.opening_plan` | No adjustment account. |

---

## 3. Bugs to fix first (step 0)

All three were found from the code and still need a failing test. AGENTS.md says a bug fix starts with a failing
test.

**B1. Archiving does not stop posting.**
- `finance_update_account` with `is_active: false` only adds a profile row with `is_active=False`.
- `GLAccount.active` stays `True`.
- The chart screen (`chart_rows`) treats the account as archived. Almost every posting path checks `GLAccount.active and GLAccount.posting_allowed` instead: `accounting_kernel.py:224, 442, 1012, 1054, 1084`, `sales_invoices.py:78`, `sales_receipts.py:137, 203`, `expense_lines.py:49, 74`, `paid_through.py:64, 106`, `credit_debit_notes.py:45`, `books_extras.py:183, 411`, `recurring_budgets.py:72`, `petty_cash.py:28`, `data_workspace.py:236`.
- Result: an archived account still shows in pickers and still takes postings.
- **Fix:** one function `account_is_postable(db, account_id)` (and `postable_accounts_query(entity_id)`) in `chart_of_accounts.py` that reads the current profile. Replace every direct `.active`/`.posting_allowed` check with it. Add a test that fails if any module outside that file checks `posting_allowed` directly.

**B2. Approving an "other name" wipes the account's type and description.**
- The alias branch of `apply` (`chart_of_accounts.py:820`) builds the new profile row without `account_type`, `description` or `is_active`.
- The account loses its explicit type (falls back to the guess in `_infer_account_type`) and its description.
- The two "place existing account" rows in `install()` (`:966`, `:987`) have the same problem.
- **Fix:** one helper `next_profile(prev, **changes)` that copies **every** column from the previous row and applies only the changes. All seven `GLAccountProfile(...)` constructors use it. Add a test that builds a profile with every column set, runs each ticket type, and checks that unrelated columns survive.

**B3. Changing an account's type rewrites past reports.**
- `finance_update_account` accepts a new `account_type` even after postings, as long as the nature matches.
- The reports read the *current* type, so an Expense account changed to Cost of Goods Sold moves last year's figures in the P&L.
- `GLAccount.kind`, which the posting rules use, does not change. So the screen and the posting rules then disagree.
- **Fix:** refuse a type change once the account has any posted line. Offer "Move entries" (section 5.G) instead, which is the Zoho rule.

---

## 4. Decisions for Vijay before building

Each has a recommended answer. The plan below assumes the recommendation.

| # | Question | Recommended |
|---|---|---|
| D1 | Word used on screen: "Archived" (today) or "Inactive" (Zoho)? | **Inactive**, everywhere: screen, chat and messages. One word. |
| D2 | Account codes are used inside the code as fixed keys (`CASH_CODE`, standard install matching by code, recipes, advance and inventory codes; 34 places). Can people change a code? | Keep `GLAccount.code` as a **permanent system code** that never changes. Add a **display code** on the profile, which people see, search and may change. |
| D3 | Sub-account depth: today up to 5 levels. Zoho is shallower. | Keep 5. Refuse children under Bank, Credit Card, Payment Clearing and locked system accounts. |
| D4 | When entries are moved to another account, what date does the correcting journal carry? | The **original entry's date** if that month is open in every lock. Otherwise **today's date**, with the original date in the narration. The preview shows which rule each line gets. |
| D5 | Which accounts are locked as "system"? | Every account the code relies on by purpose (section 5.A list), plus every account the installed standard marks `system: true`. |
| D6 | Who may change the chart? | Today it is `FINANCE_WRITE`. Recommended: drafts by `BOOKS_ROLES` (admin, accounts), approval as for money. Changing it means editing only `roles.py` and `ROLE_MATRIX.md`. |
| D7 | Foreign currency accounts (Zoho has them). | **Out of scope** for now. StudioOS is INR-only (`AccountingEntity.base_currency`). |
| D8 | Import size limits. | 500 rows, 1 MB, CSV only, at most one import ticket open at a time per company. |
| D9 | Opening balance for Accounts Payable or Receivable. | Keep refusing a lump sum. Offer **opening bills/invoices** per supplier and client instead, so the sub-ledgers stay true. |
| D10 | Delete an account? | **Never delete.** StudioOS history is append-only. "Delete" becomes inactive. An account created by mistake and never used can be made inactive and hidden. |

---

## 5. Server work (backend)

General rules for every item below:
- Each change is a ticket item type with a `validate` and an `apply` in `chart_of_accounts.py`. `apply` calls `validate` again under the company row lock.
- Every refusal is a plain-English `ValueError`.
- Every read is scoped by `entity_id` and by role.

### 5.A System (locked) accounts and account purposes
- New single list `ACCOUNT_PURPOSES` in a new module `studioos/chart_rules.py` (the one source; it is imported everywhere else). Each entry has:
  - a key, such as `accounts_receivable`, `accounts_payable`, `cash_in_hand`, `opening_balance_adjustments`, `retained_earnings`, `input_cgst`, `output_igst`, `tds_payable`, `tds_receivable`, `customer_advances`, `supplier_advances`, `inventory`, `grni`, `exchange_rounding` (later), `discount`, `bad_debt`, `shipping`;
  - a label, the natures and types allowed, and whether it is locked.
- New profile column `system_key` (String(60), default `''`), filled from the standard (add `"system": "<purpose>"` to the standard JSON entries) and from the purpose defaults (5.L).
- Rules for locked accounts:
  - No type change, no reparent out of its group, no inactive, no "move entries out of" (5.G), and never a target of merge.
  - Rename and display code are allowed. Description and other names are allowed.
- `chart_rows` returns `system_key` and `locked: bool`.

### 5.B Inactive rules (replaces archive)
`finance_update_account` with `is_active: false` is refused when:
- the account is locked (5.A);
- its posted balance is not zero (sum of posted lines, reversals included);
- it has active sub-accounts;
- it is a default for any purpose (5.L);
- an active expense category points to it (offer "retire category" as a second item in the same ticket);
- an active recurring template, budget (`FinanceAccountBudget`), bank rule or posting recipe slot points to it;
- there are open documents still to be posted against it (unpaid bills or invoices whose control account it is).

The "where used" reader (5.N) answers all of these from one place. B1 makes inactive actually stop posting.

### 5.C Type change
- Allowed only when the account has **no posted line** and is not locked.
- The new type must keep the same nature. If the account is a group, it must match its children.
- Changing type also sets the matching `GLAccount.kind` for new postings. This needs a *new* `GLAccount`-level decision: `kind` is a column on `gl_accounts`. Recommended: add profile column `gl_kind` (nullable), and make every reader of "kind" go through `chart_rows`. Do **not** update `gl_accounts` in place (see trap T3).

### 5.D Rename, display code, other names
- `finance_update_account` gains `name`, `display_code`, `aliases_add`, `aliases_remove`.
- Name is unique per company, ignoring case and extra spaces, and must not clash with any other account's other names. The same check runs against **pending** tickets (trap T20).
- Display code checks: format, unique among current display codes **and** system codes of the company, and the code rules of 5.E.
- Profile columns `name` (nullable) and `display_code` (nullable). `chart_rows` shows `profile.name or account.name` and `profile.display_code or account.code`.

### 5.E Account code rules (Zoho preferences)
- New append-only table `finance_chart_settings` (entity_id, version, `code_required` bool, `code_series` JSON: type → {prefix, next_number, width}, ticket_id, created_at). The newest row wins.
- Ticket type `finance_chart_settings`.
- When `code_required` is on, a new account, and an edit of an account with no display code, must give a code. Otherwise the next number in the series is suggested.
- "Apply the series to existing accounts" is a separate ticket whose items are one `finance_update_account` per account, with a preview. Choices: only accounts without a code, or all accounts.

### 5.F Sub-account rules
- The parent must be active and of the same nature. Groups need a matching child type.
- No children under Bank, Credit Card, Payment Clearing or locked accounts.
- The existing depth limit of 5 is kept. The cycle check is kept. Both run at approval too.
- A posting account that already has posted lines **cannot become a parent** (Zoho behaviour; otherwise totals mix own and child postings). Recommended: refuse, and say to open a new parent and move this account under it.

### 5.G Move entries (reclassification), Zoho's "Bulk Update"
New ticket type `finance_move_entries`. Fields:
- `entity_id`, `from_account_id`, `to_account_id`;
- `line_ids` (the exact posted lines chosen in the preview, at most 500);
- `date_rule` (`original` or `today`, D4), `reason` (10 to 400 characters), `idempotency_key`.

Validate:
- Both accounts are in the company. The target is postable and of a compatible nature or type.
- The source is not a control account: Accounts Receivable, Accounts Payable, bank, cash, inventory, GRNI, tax, advances, or any locked account. Zoho excludes these too, because their sub-ledgers (bills, invoices, bank lines) would no longer agree.
- Each line is posted, belongs to the source account, has not already been moved, and is not in a reversed journal.
- Each line's date passes `_check_dated_posting` for area `accounts` (5.M), plus the final close.
- Project access: every line's `project_id` must be visible to the person drafting.

Apply:
- Post **one correcting journal per original journal**: credit the old account, debit the new one (or the opposite, by side), same amount, same `project_id`, `party_id` and `supplier_id`.
- New link table `finance_entry_moves` (move_id, original_line_id, correcting_journal_id, ticket_id) so a line is never moved twice and reports can show "moved from".
- Undo is a normal reversal of the correcting journals.
- These are money items: add the type to `MONEY_ITEM_TYPES`, so the two-person rule applies.

### 5.H Merge
- One ticket, two items: `finance_move_entries` for **all** movable lines of A, then `finance_update_account` making A inactive. The second is validated after the first (ticket items apply in order).
- Refuse when A has lines that cannot be moved (control accounts). Say which.

### 5.I Bulk actions
- One ticket with many `finance_update_account` items: make inactive, make active, change parent, change type, set display code.
- At most 200 per ticket. Locked accounts are refused in the preview, not silently skipped.

### 5.J Import and export
- **Export:** `GET /api/finance-ledger/chart/{entity}/export.csv?view=all|current`. Columns: system code, display code, name, type, nature, parent display code, description, other names, active, locked, balance. Written through `csv_safe.py` (formula-injection safe). Rupee text from `money_format.py`. No balances unless the role is in `AMOUNT_ROLES`.
- **Import:** `POST /api/finance-ledger/chart/{entity}/import/preview` (CSV, D8 limits). Column mapping (a saved mapping per company in `finance_chart_settings`), then a row-by-row status:
  - **new:** becomes a `finance_open_account` item;
  - **same name:** skip, or update through `finance_update_account`, matched by system code if given, else by name;
  - **error:** with a reason.
- `POST .../import/draft` opens **one ticket**. Import never creates balances or journals. `native_imports.py` says "no accounting import", so this lives in `chart_of_accounts.py`, not there.

### 5.K Opening balances, version 2
- Add an `opening_balance_adjustments` system account to the standard (equity). `opening_plan` accepts unbalanced input and adds one balancing line to that account. The approval card shows that line in its own colour.
- Raise the limit from 20 to 500 lines. Add a CSV import that fills the same grid.
- Accounts Payable and Receivable: link to "opening supplier bills" and "opening client invoices" (existing bill and invoice forms with an "opening" flag dated before the opening date) instead of a lump sum (D9).
- A correction after posting is a reversal of the opening journal plus a new opening ticket, never an edit. Today the rule "only before any journal" blocks this. Change it to: "only one *unreversed* opening journal".

### 5.L Default account for each purpose (Zoho "Select a default account to track")
- New append-only table `finance_default_accounts` (entity_id, purpose, account_id, ticket_id, created_at). The newest row per purpose wins. Ticket type `finance_default_account`.
- One reader `default_account(db, entity_id, purpose)` in `chart_rules.py`. Replace scattered lookups one by one: `AccountingPolicy.expense_account_id`/`payable_account_id`, the sales receivable choice, advance and inventory policies.
- Keep the old tables as the first version: the migration writes their current values as version-1 rows. Old columns stay, because AGENTS.md forbids dropping columns.
- A change applies to **future** entries only. Say so on the screen and in the card.

### 5.M Period locks: add an "accounts" area
- `period_core.AREAS` gets `'accounts'`, covering manual journals, text entries, opening balances, entry moves, recurring journals and tax adjustments. Same reason and reopen flow as the other areas.
- Every posting path for those types calls `_check_dated_posting(db, entity, 'accounts', day, label)`.
- Show all four areas plus the final close on the period screen.

### 5.N Account details reader (one reader for screen and chat)
`GET /api/finance-ledger/account/{entity}/{account}` returns:
- the profile (current), with `locked`, `system_key` and the purposes it is default for;
- balance: opening, debits, credits and closing for a date range;
- sub-accounts with balances;
- **where used**: every table with a foreign key to `gl_accounts`. There are 42 such columns in `db.py`. Each is listed in one registry `WHERE_USED` in `chart_rules.py`, either counted or excluded with a reason. A test reads `Base.metadata` and fails if a foreign key to `gl_accounts.id` is missing from the registry (trap T9).
- history: every profile version with its ticket, who and when;
- attachments.

The ledger itself stays `general_ledger`. Add paging (`offset`, `limit`, at most 500 per page) and keep the exact opening balance per page, instead of failing at `MAX_GL_ROWS`.

### 5.O Files on an account
- Reuse the existing attachment store (`finance_attachments` or `record_attachments`; pick the one whose access rules already cover company-level money records).
- `record_kind = 'gl_account'`. Adding a file is a ticket item like other finance attachments.

### 5.P Watchlist
- Per person, not a business record: store in the person's preferences (where Home layout and pins live today). Up to 10 accounts.
- A Home card shows the current balance, for `AMOUNT_ROLES` only.

### 5.Q Reports
- **There are two trial balances:** `accounting_kernel.trial_balance` (used by the period close and the chat) and `financial_statements.trial_balance_report` (the screen). Make the screen's version the one source and have the kernel call it, so the chat and the screen agree (AGENTS.md "same reader" rule).
- Inactive accounts with a balance always show in reports. Inactive accounts with no balance are hidden.
- Collapse and expand by parent in P&L, Balance Sheet and Trial Balance. The roll-up already exists in `chart_report`.
- New report "Moved entries" (from `finance_entry_moves`).

### 5.R Account types
- Add the missing types to `ZOHO_ACCOUNT_TYPES`: `other_asset`, `payment_clearing`, `other_liability`, `deferred_tax_asset`, `deferred_tax_liability`. Keep `input_tax` and `output_tax`.
- Rename the constant to `ACCOUNT_TYPES` (keep the old name as an alias for one release). It is the taxonomy (section 8).

---

## 6. Data changes (one migration, v91)

All additive, per AGENTS.md: new tables, or new nullable or defaulted columns, never a dropped or renamed column.

| Change | Kind |
|---|---|
| `gl_account_profiles`: `name` (nullable), `display_code` (nullable), `system_key` (default `''`), `gl_kind` (nullable) | New columns |
| `finance_chart_settings` | New table, append-only |
| `finance_default_accounts` | New table, append-only. Seeded from `accounting_policies` and the other policy tables |
| `finance_entry_moves` | New table, append-only. Unique on `original_line_id` |
| Standard `india_interiors.json` v2: `system` keys, Opening Balance Adjustments account, new types | Data file (installed by ticket, like v1) |

Required with the migration:
- Bump `LATEST_VERSION` to 91 in `migrations.py`. A test that an upgraded database equals a fresh one (follow `test_v0912_upgrade_snapshot.py`) on SQLite **and** PostgreSQL 16.
- Add the new tables to the immutability guard (`db.py:2072` list), to `_TRACKED` (`db.py:~2100`), to the PostgreSQL update and delete triggers in `ledger_guard.py`, and to the owner's portable export (`ledger_export.py` and the backup).
- Regenerate the ontology table index: `python -m studioos.ontology_tables --write`.

---

## 7. Screens and flows (frontend)

Strict Content Security Policy: no inline scripts or styles. New scripts are added to `index.html` in the right order
and checked by `tests/check_page_scripts_defined.mjs`. Every new endpoint must have a caller in `static/`, or a line
with a reason in `tests/fixtures/api_no_screen.json`. Plain English everywhere. Phone first: the existing
`check_v0914_chart_mobile.py` must still pass.

### 7.1 Chart of accounts page (`chart.js`, reworked)
- **Header:** company picker, search (name, display code, other names, type), Type filter, State filter (Active, Inactive, All), "Show accounts with no entries".
- **Header buttons:** **New account**, **Import**, **Export**. **More** holds Code settings, Default accounts, Opening balances, Moved entries.
- **Tree table** columns: tick box, Code, Name (with lock icon and "Inactive" tag), Type, Balance (Dr/Cr). A row menu (⋯) offers Open, Edit, New sub-account, Move entries, Make inactive or Make active.
  - Locked rows show the lock and no tick box.
  - Groups show rolled-up totals.
- **Bulk bar** (appears when rows are ticked): Make inactive, Make active, Change parent, Change type, Set codes, Export selected. It shows how many are selected and how many cannot be changed, and why.
- **Empty state:** "No chart yet: install the standard chart" (existing card).

### 7.2 Account page (new view `account`, opened from the tree, search, the chat or a report)
- **Header:** name, code, type, parent breadcrumb, lock, state.
- **Buttons:** Edit, New sub-account, Move entries, Merge into…, Make inactive or active, Attach file, Add to my Home.
- **Tiles:** opening, money in (Dr), money out (Cr) and closing for the chosen dates.
- **Tabs:**
  - **Entries:** paged ledger. Each row opens its source document. Moved lines show "moved to X" or "moved from Y".
  - **Sub-accounts**
  - **Where used:** defaults, categories, recipes, budgets, recurring, bank rules, open documents.
  - **History:** each version with "what changed", who, when and the ticket link.
  - **Files**
- A disabled button always says why, for example "Type cannot change: this account has 14 entries. Use Move entries."

### 7.3 Forms (side panel on desktop, full screen on phone)
- **New or Edit account:**
  - Fields: name, code (suggested from the series), type (refused with a reason when locked or used), parent, description, other names (chips: add or remove), "Show on my Home".
  - The parent list contains only valid parents: same nature, not itself or its descendants, not a Bank, Credit Card, Payment Clearing or locked account, and depth under 6.
  - The button says **Send for approval**.
- **Move entries (3 steps):**
  1. From account and filters: dates, project, contact, amount range, document kind.
  2. Preview, with tick boxes and totals. Lines that cannot move are greyed out with the reason (locked month, control account, already moved, project you cannot see).
  3. To account, date rule, reason.
  - After approval, the card links to the correcting journals and offers **Undo**, which is a reversal ticket.
- **Merge:** choose the account to merge into, see counts and amounts, give a reason. One ticket.
- **Import (4 steps):** upload, match columns (remembered), preview with a status per row and counts, send for approval.
- **Export:** all, or this view.
- **Code settings:** "code required" toggle, a series table per type with a live preview, and "apply to existing" (only empty, or all) with a list preview.
- **Default accounts:** one row per purpose with its current account and Change. Note: "Changes apply to new entries only."
- **Opening balances v2:**
  - Date, then a grid grouped by nature with Dr and Cr columns.
  - A running difference line, with the note "the difference goes to Opening Balance Adjustments".
  - Import CSV.
  - Links to "Opening supplier bills" and "Opening client invoices".

### 7.4 Elsewhere on screen
- **Home:** watchlist card.
- **Period screen:** the fourth area, "Accounts and journals".
- **Every account picker** in Books (bills, expenses, journals, sales, transfers, budgets, recurring, bank rules, expense categories):
  - reads one picker endpoint that returns only postable accounts of the right types (B1);
  - shows display code and name;
  - offers "+ New account" inline, which opens the same form and drafts the account into the **same** ticket.
- **Approval queue and chat cards:** a card for each new item type (7.5).

### 7.5 Approval cards (`chart_card.py`: `summary`, `describe`; `chat_ux.py` labels)
- **Account edit:** before and after for each field. Where-used warnings.
- **Move entries:** from, to, number of lines, total, date rule, months affected, and a sample of 5 lines.
- **Settings and defaults:** old value and new value, with "future entries only".
- **Opening balances:** the grid, with the adjustment line highlighted.

### 7.6 Flows

```
New account:  Chart ▸ New account ▸ form ▸ Send for approval ▸ ticket (draft) ▸ approver opens card ▸ Approve
              ▸ apply: validate again ▸ GLAccount + profile rows ▸ chart refreshes ▸ account usable in pickers

Fix a wrong account on many entries:
              Account page ▸ Move entries ▸ filter ▸ preview (blocked lines explained) ▸ choose target + date rule
              ▸ ticket ▸ second person approves ▸ correcting journals posted ▸ both ledgers show "moved" links
              ▸ (optional) Undo = reversal ticket

Retire an account:
              Account page ▸ Make inactive ▸ server checks where-used ▸ if blocked: list of what to change first,
              each with a button (move entries / change default / retire category) ▸ when clear: ticket ▸ approve
              ▸ account disappears from pickers, stays in reports while it has a balance (it cannot, by rule)

Chat: "move all the travel entries in October from Office Expenses to Travel"
              ▸ chat reads the same preview endpoint ▸ card with the same preview ▸ same ticket type ▸ same approval
```

---

## 8. Wiring into the other tabs: chat, ontology, taxonomy and the rest

### 8.1 Tickets and single source (do this before adding anything)
- **Item type names and their allowed fields are written twice today:**
  - `tickets.py:57` (`FINANCE_TYPES`), `tickets.py:60` (`CHART_TYPES`) and `tickets.py:156–163` (`ALLOWED_FIELDS`);
  - `chart_of_accounts.py` (`NEW_ITEM_TYPES`, `ALLOWED_FIELDS`);
  - plus `chat_ux.py:42` labels.
- Make `chart_of_accounts.py` the one owner of chart types and fields. Have `tickets.py` import them. Add a test in `test_single_source.py`.
- New types: `finance_move_entries`, `finance_chart_settings`, `finance_default_account`. The extended `finance_update_account` fields go in that same list.
- Money types: add `finance_move_entries`, `finance_chart_settings` and `finance_default_account` to `MONEY_ITEM_TYPES` (`security.py:19`, enforced in `main.py:4054` and `:4288`) for the two-person rule. The chart types and `finance_opening_balances` are already there.

### 8.2 Roles (`roles.py`, `ROLE_MATRIX.md`)
- One new list `CHART_EDIT_ROLES` (D6). Every route and chat intent imports it.
- Update `ROLE_MATRIX.md` in the same change, because `test_v025_role_matrix_matches_code.py` checks it.
- Reading balances stays `AMOUNT_ROLES`. Reading the account list without balances stays `MONEY_READ_ROLES`.

### 8.3 AI chat
- **Read intents** (all through the readers above, never their own SQL):
  - account details ("what is in Rent account this year");
  - where used ("can I retire Old Vehicle");
  - chart search ("which account do I use for site tea");
  - moved entries.
- **Draft intents** (same ticket items as the screens):
  - new account and sub-account (exists; extend);
  - rename, code or other name;
  - make inactive (with the blocked-reasons list);
  - move entries (preview card first);
  - merge;
  - default account change;
  - code settings.
- Put each in the one intent list (`test_the_ai_intents_are_one_list...` in `test_single_source.py`). Give it its role from `roles.py`. Add a line to `ONTOLOGY.md`'s chat table (generated block, see 8.4).
- **`chat_coverage.py`:** every new endpoint gets a READY line (with its intent) or a NEVER line (with the reason). `test_chat_coverage.py` fails otherwise.
- **`CHAT_READ_CATALOG.md`:** add the new readers.
- **`data_workspace.py` `accounts` TableSpec:** add `nature`, `account_type`, `parent_id`, `display_code`, `active` (current, from the profile, not `GLAccount.active`) and `locked`. It stays company-level, for `MONEY_READ_ROLES` only. Balances are not in the AI copy unless the person is in `AMOUNT_ROLES`.
- **Text entries (`finance_text.py`, recipes):** suggestions must skip inactive accounts (B1) and use the purposes from 5.L instead of codes where possible.
- **Benchmark:** the 37 cases must still pass, so leave `benchmark_v2_37cases.json` alone. New cases go in new tests.
- `chat_app_help.py` and `nav.js` words: add "inactive account", "move entries", "merge accounts", "account code", "default account", "opening balance".

### 8.4 Ontology (`ONTOLOGY.md`, `ontology_context.py`, `ontology_tables.py`)
- **Money section:**
  - explain account purposes, system (locked) accounts, the display code versus system code, moved entries (correcting journals, never edits), the default accounts, and the four lock areas;
  - state the rules that never bend: no delete, no type change after use, no moving of control-account lines, future-only defaults.
- **Generated blocks:** run `python -m studioos.ontology_tables --write` for the table index, and regenerate the chat coverage block. Never type them by hand (`test_ontology_map.py`).
- **`ontology_context.build_ai_context`:** give the AI the account type list, the purposes list and the "locked" meaning, so it never invents a type or proposes moving a control account. `test_ai_ontology_grounding.py` gets a case for each.

### 8.5 Taxonomy (shared category lists)
- The **account types** list (`ACCOUNT_TYPES`), **account purposes** (`ACCOUNT_PURPOSES`) and **lock areas** (`period_core.AREAS`) are governed lists. Define each once. Add each to `test_single_source.py` and `test_taxonomy_ontology.py`.
- **Expense categories** point to accounts:
  - making an account inactive while an active category points to it is refused, with the offer to retire the category in the same ticket;
  - moving entries does not change the category on old expenses (history), but the preview says so.
- Document categories and `client_deliverable.kind` are not affected.

### 8.6 Other Books screens and modules to touch
- **Pickers:** `paid_through.py`, `expense_lines.py`, `books.js`, `sales.js`, `money_form.js`, `forms.js`, budgets (`books_routes` account budgets), `recurring_budgets.py`, `bankfeed.js` rules, `taxrules.js`. All must read one postable-accounts reader (B1).
- **Month end** (`month_end.py`, `monthend.js`): add checks for "accounts with entries but no type", "inactive accounts with balance" (should be none) and "moves waiting for approval".
- **Business notices** (`business_notices.py`): a notice when a default account is inactive or missing.
- **Search** (`search_routes.py`): accounts searchable by name, display code and other names, for money roles only.
- **MCP connector** (`mcp_routes.py`, `viewspec_mcp.py`): expose the account reader read-only, under the same role rules.
- **Project page and profitability:** moved lines keep `project_id`, so project totals do not change unless the move changes an income or expense type. Add a test.
- **Owner's export and backups** (`ledger_export.py`, `safekeeping.py`): include the new tables.
- **Simulation** (`sim/`): the daily-jobs simulation creates accounts. Update it so it does not rely on `GLAccount.active`.

---

## 9. Where a good agent still makes mistakes (read before coding)

These are traps found in this codebase. Each one has a test or a rule in the plan.

| # | Trap | Why it bites here | Guard |
|---|---|---|---|
| T1 | Adding a field to a ticket type in one list only | Item types and allowed fields live in `tickets.py` **and** `chart_of_accounts.py` (and labels in `chat_ux.py`). An item passes one check and fails the other, or worse, an unchecked field is stored. | 8.1 one owner + single-source test. |
| T2 | Treating `GLAccount.active` as "is this account usable" | The chart uses the profile; posting uses `GLAccount.active`. They disagree today (B1). | One `account_is_postable` helper + test that nothing else checks `posting_allowed`. |
| T3 | Updating `gl_accounts` or `gl_account_profiles` in place | Profiles are immutable (ORM guard + PostgreSQL triggers). `gl_accounts` updates are tracked and change history silently. | Every change is a new profile row via `next_profile()`. Never `UPDATE`. |
| T4 | Building a new profile row by hand | Seven constructors today. Three already drop columns (B2). A new column added later is forgotten in at least one. | `next_profile(prev, **changes)` only. Test with every column set. |
| T5 | Changing a code people see and breaking code that looks accounts up by code | 34 places use codes as keys (`CASH_CODE`, standard install, recipes, advance and inventory setup). | D2: permanent system code + display code. |
| T6 | Letting a type or parent change rewrite old reports | Reports read the current profile. | B3: no type change after use; moves instead. Reparenting only moves roll-ups (say so on the card). |
| T7 | Two trial balances | `accounting_kernel.trial_balance` and `financial_statements.trial_balance_report` can disagree. The chat uses one, the screen the other. | 5.Q: one reader. |
| T8 | Checking only one kind of lock | There are two: final close (`ClosedAccountingPeriod`) and area locks (`period_area_locks`). A new posting path that checks one lets entries into a locked month. | Always call `_check_dated_posting` (checks both). New area `accounts`. |
| T9 | "Where used" missing a table | 42 foreign keys point at `gl_accounts`. A new one added next year is forgotten, and an inactive account breaks a flow at posting time. | Registry + metadata test (5.N). |
| T10 | Checking a rule only when drafting | Balances, locks and names change between draft and approval. | Rules live in `validate`, which `apply` runs again under the company row lock. Never only in the route. |
| T11 | Two pending tickets that are fine alone but wrong together | Two renames to the same name; A moved under B and B under A; two moves of the same lines. | Name and code checks include pending items; moves are unique on `original_line_id`; cycle check runs at apply. |
| T12 | Forgetting the two-person rule on new money types | The rule is applied by a list of item types (`security.py:19`), one very long line where a missing comma would silently join two names. | Add the new types to `MONEY_ITEM_TYPES`; a test that every chart and money item type is in it; test the creator cannot approve (except Admin). |
| T13 | Leaking projects through the chart | The chart is company-level, but ledger lines carry `project_id`. An account ledger, a move preview or a chat answer can show lines of projects the person may not see. | Filter lines with `visible_project_ids`; amounts only for `AMOUNT_ROLES`; test with a manager limited to one project. |
| T14 | CSV export with formulas | A name like `=HYPERLINK(...)` runs in Excel. | `csv_safe.py` for every cell. |
| T15 | Import that writes | `native_imports.py` forbids accounting import, for good reason. | Import only drafts one ticket; never journals or balances; limits D8. |
| T16 | Floats for money | JS divides by 100 for display (`coaMoney`). Easy to send a rupee float back. | Send and store integer paise only; server refuses non-int amounts. |
| T17 | Inline script or style in new screens | Strict CSP blocks it silently in the browser, while tests pass. | No inline; run the page-script check and the smoke test. |
| T18 | A new endpoint with no screen or no chat entry | Two tests fail: frontend API coverage and chat coverage. | List each endpoint in both, with a reason when it has no screen or chat. |
| T19 | Typing the generated ontology blocks by hand | `test_ontology_map.py` compares them with the generator. | Run `ontology_tables --write` and the coverage generator. |
| T20 | Name uniqueness that ignores case, spaces and other names | `_same_name` and the alias check differ slightly today. | One `name_key()` used by open, rename, alias and import. |
| T21 | Migration only tested on SQLite | JSON vs JSONB, defaults, triggers. | Upgrade-equals-fresh test on PostgreSQL 16 in CI. Bump `LATEST_VERSION`. |
| T22 | Several companies | `chat_turn` returns `None` when there is more than one company. New chat intents must ask which company instead of guessing. | Every reader takes `entity_id`; chat asks if more than one. |
| T23 | Writing a role tuple in a module | Single-source test fails. | `roles.py` only. |
| T24 | Reversing a move by deleting the move row | Posted history is append-only. | Undo is a reversal ticket of the correcting journals; the move row stays, and a "reversed" flag comes from `FinanceReversal`. |
| T25 | Changing the 37-case benchmark to make it pass | Forbidden by AGENTS.md. | New behaviour gets new tests. |
| T26 | Moving lines of control accounts | AR, AP, bank and tax sub-ledgers stop agreeing with documents. Zoho forbids it too. | Refused in `validate`, greyed in preview. |
| T27 | Default account changes touching old entries | People expect history to stay. | Future-only, said on card and screen; no back-fill. |
| T28 | Messages in programmer words | Vijay is a business owner. | Plain English; every refusal says what to do next. |

---

## 10. Build order (one branch, one pull request, numbered commits)

Do it in one go on one `claude/` branch, as numbered commits that each pass the full suite, so the pull request
can be reviewed step by step. Every step adds its tests first.

0. **Fixes B1, B2, B3** with failing tests first.
1. **Single source:** chart item types and fields owned by `chart_of_accounts.py`; `chart_rules.py` with `ACCOUNT_TYPES`, `ACCOUNT_PURPOSES`, `WHERE_USED`, `name_key`, `next_profile`, `account_is_postable`; `CHART_EDIT_ROLES`. Tests in `test_single_source.py`.
2. **Migration v91** (section 6) + upgrade-equals-fresh test (SQLite and PostgreSQL) + guards, triggers, export.
3. **Standard v2** (system keys, Opening Balance Adjustments, new types) + install test.
4. **Server rules:** 5.A, 5.B, 5.C, 5.D, 5.F (locked, inactive, type, rename and code, sub-account).
5. **Account details reader** + ledger paging (5.N), files (5.O), watchlist (5.P).
6. **Move entries and merge** (5.G, 5.H) + two-person + lock + access tests.
7. **Bulk, import, export** (5.I, 5.J).
8. **Code settings and default accounts** (5.E, 5.L), with the old policies as version 1.
9. **Opening balances v2** (5.K) and the `accounts` lock area (5.M).
10. **Reports:** one trial balance, collapse and expand, moved-entries report (5.Q).
11. **Screens** (section 7), one commit per screen. Page-script check, mobile check, smoke test.
12. **Chat, ontology, taxonomy, other tabs** (section 8). Regenerate generated blocks.
13. **Docs:** `ONTOLOGY.md`, `ROLE_MATRIX.md`, `CHAT_READ_CATALOG.md`, `RUNBOOK.md` (how to retire an account, how to fix wrong postings), a `V0xx_REPORT.md`.

Done means:
- every CI check is green: secrets scan, full suite on SQLite and PostgreSQL 16, the 37-case benchmark, the page-script check;
- the pull request lists what was tested and what was **not** (for example, nothing run against a NAS or live data).

---

## 11. Tests to add (fictional data)

- **B1:** an inactive account is refused by every posting path and missing from every picker.
- **B2:** alias, install placement and update keep every unrelated profile column.
- **B3:** type change refused after a posted line; allowed before.
- **Locked accounts:** refused for inactive, type, merge and move; rename allowed.
- **Inactive:** refused with a balance, children, a default, a category, a recurring template, a budget or a bank rule. Each message names the blocker.
- **Rename and code:** clash with name, other names, system codes and pending items; the code-required setting.
- **Sub-accounts:** refused under Bank, Credit Card, Payment Clearing or locked accounts; refused for a used posting account; depth and cycle checks, including two pending tickets.
- **Move entries:**
  - balanced correcting journals with the same project and party;
  - date rule in open and locked months; never twice;
  - undo by reversal;
  - two-person rule;
  - manager limited to one project cannot see or move other projects' lines;
  - control accounts refused.
- **Merge:** all moved, then inactive; refused when unmovable lines exist.
- **Import:** limits, mapping, duplicates (skip and update), never posts, one ticket.
- **Export:** formula-safe; no balances for roles outside `AMOUNT_ROLES`.
- **Opening v2:** adjustment line; 500 lines; correction by reversal; Accounts Payable lump sum refused with the plain-English hint.
- **Defaults:** future-only; old policy values present as version 1 after upgrade.
- **Period:** the `accounts` area blocks journals, text entries, moves and opening balances.
- **Reports:** one trial balance for chat and screen; inactive accounts with a balance shown.
- **Where used:** the metadata test covers all foreign keys to `gl_accounts`.
- **Chat:** each new intent drafts the same item as the screen; coverage lines exist; the AI context lists types and purposes; the multi-company question is asked.
- **Single source:** item types, fields, types, purposes, areas and roles are each defined once.
- **Upgrade v90 → v91** equals a fresh v91 on SQLite and PostgreSQL.

---

## 12. Not in this plan (Part A or Part B)

- Foreign-currency accounts, revaluation and exchange gain or loss (D7). Foreign-currency bank accounts too.
- The SKR or DATEV German code sets (not relevant to an Indian firm).
- Zoho Expense sync and the "show in Zoho Expense" flag.
- Custom fields on accounts: possible later through the universal engine, but not needed for correctness.
- Record locking of single invoices or credit notes (separate from area locks).
- **Live bank feeds** (Yodlee, Token, Perfios): need a paid provider contract and sending bank logins to a third party.
- **Online GST filing, the Invoice Management System, e-Invoicing (IRN) and e-Way bills:** need GSTN or GSP access. e-Invoicing becomes compulsory above ₹5 crore turnover; revisit then.
- **Cash-basis reports:** recommended later (D20).
- **Netting** of a contact who is both client and supplier, **journal credits**, **multi-level approvals**, workflow webhooks and custom functions.

---

# Part B: closing the rest of the gap with Zoho Books

Part B follows the same rules as Part A:
- every change is an approval ticket;
- posted history is never edited;
- money is integer paise;
- the two-person rule applies;
- each person sees only their projects;
- one source for each fact;
- plain English;
- no inline scripts.

Each section lists the server work, the data, the screens, the wiring and the tests. The traps are collected in section 20.

## 13. Corrections to `ZOHO_SHORTFALL_REPORT.md` found while planning

- **A bank import is already one ticket.** `POST /api/books/bank-feed/{bank}/import-csv` creates one multi-item ticket, one item per line. Lines waiting in another pending import are skipped as duplicates. Matches can also be proposed in one batch ticket (`POST /api/finance-ledger/banks/{bank}/reconciliation-draft`). The real gaps are the one-to-one match rule and approving many items quickly, not "one ticket per line".
- **A reverse-charge calculator exists** (`tax_engine.compute_rcm`), but only in the tax preview. Nothing posts it.

### 13.1 Decisions for Vijay (Part B)

| # | Question | Recommended |
|---|---|---|
| D11 | PDF bank statements need a PDF text reader, a new dependency (for example `pypdf`) handling files from outside. | Phase 2. First do CSV, TSV, XLSX (read with the standard library: an XLSX file is a ZIP of XML), OFX, QIF and CAMT.053 (XML). |
| D12 | "Approve all suggested" for bank lines that match an approved rule. | Yes, but one **person** approves the whole batch in one click, and every item is still checked. Nothing is ever approved by the system on its own. |
| D13 | Reporting tags: how many, who manages them. | Up to 5 tags × 200 options. Admin and accounts propose; approval as for money settings. Tags are governed taxonomy lists. |
| D14 | Depreciation method. | Both straight-line and written-down value (WDV, the usual Indian method), monthly, pro rata by days. Companies Act basis. The Income-tax block-of-assets schedule is a report only, later. |
| D15 | GSTR-2B source. | The JSON file the accountant downloads from the GST portal. No GST network access from StudioOS. |
| D16 | Matching tolerance for GSTR-2B (rounding by suppliers). | Up to ₹1 per tax head counts as matched; anything more is "partly matched". |
| D17 | Scheduled report emails carry money figures. | The email carries a **link** that needs sign-in, never the figures or a PDF. Recipients come only from `AMOUNT_ROLES`. |
| D18 | Mileage rates. | Per vehicle kind, with an effective-from date. The rate on the expense date is used, never today's. |
| D19 | Who may see a bank account's lines when per-bank access is set. | The people named on that bank, plus Admin. Totals in company-wide reports stay visible to `AMOUNT_ROLES`. |
| D20 | Cash-basis reports. | Later. They need a reliable "paid on" date for every accrual document. Revisit after banking v2. |

---

## 14. Banking

### 14.1 Matching several entries at once, with adjustments (biggest gap)
- **Today:** `finance_bank_reconciliations` has a database unique rule on `statement_line_id` **and** on `journal_id`. One bank line matches one journal, and the reverse.
- **New tables** (additive; the old table stays and keeps working for one-to-one history):
  - `finance_bank_matches`: id, bank_id, ticket_id, `adjustment_journal_id` (nullable), note, created_at;
  - `finance_bank_match_parts`: match_id, `statement_line_id` (nullable), `journal_id` (nullable), `amount_paise`.
  - Undo: `finance_bank_unmatches` (match_id, reason, ticket_id). Append-only.
- **Ticket type `finance_bank_match`.** Fields: bank_id, statement_line_ids (1–50), journal_ids (0–50), adjustments (0–5 lines of {account_id, side, amount_paise, project_id}), note.
- **Checks:**
  - every line belongs to the bank and is not matched in either the old or the new table (unless that match was undone);
  - every journal has a line on this bank's ledger account and is not already matched;
  - signed totals: statement = journals' bank-side amounts + adjustments, to the paisa;
  - adjustment accounts are postable (Part A B1);
  - dates pass the `bank` lock and are not inside a reconciled period (14.4).
- **Apply:** posts the adjustment journal (bank charges, gateway fees, TDS short-paid by a client and so on), then writes the match rows.
- **One reader `bank_match_state(db, bank_id)`** that merges the old one-to-one table and the new one. Every reader of "is this line matched" uses it:
  - `bank_feed.bank_reconciliation_statement`, `bank_feed_for_bank`;
  - `month_end.py`, `business_notices.py`;
  - the chat `bank_lines` read;
  - `universal_routes.bank_reconciliations`.
- The old one-to-one batch endpoint becomes a thin wrapper that drafts `finance_bank_match` items.
- Add the new types to `MONEY_ITEM_TYPES`.

### 14.2 Act from the bank line ("categorise")
From an unmatched line, one click drafts the right document already filled in, plus the match, **in the same ticket**:
- expense, supplier payment, client receipt;
- transfer between banks, owner's drawing or contribution;
- interest earned, bank charges, refund, loan received or repaid.

The second item points at the journal the first item creates. Use the same "created earlier in this ticket" pattern as `db.info['finance_created']` in `chart_of_accounts.apply`.

### 14.3 Import: more formats, duplicates, undo, exclude
- **Parsers** in `bank_feed.py`, one function per format, all producing the same rows:
  - CSV and TSV (exist);
  - XLSX (standard-library ZIP + XML; no formulas evaluated; first sheet or chosen sheet);
  - OFX and QIF (text);
  - CAMT.053 (XML, with external entities refused and a size cap);
  - PDF later (D11).
- **Amount layouts:** two columns (debit and credit), one column plus a type column, one column with negatives.
- **Saved mapping per bank:** a new append-only table `finance_bank_import_settings`.
- **Duplicates:**
  - keep the existing check on (bank, reference), including lines waiting in pending tickets;
  - add a **fingerprint** for lines without a usable reference: date + amount + cleaned narration + running balance, when present;
  - the preview shows "already imported" and "possible duplicate" rows; the person decides.
- **Exclude a line** (wrong, duplicate or not ours): ticket `finance_bank_line_exclude`, with a new table holding line_id, reason and ticket_id. Excluded lines leave the feed and the reconciliation report. "Undo last import" = exclude every still-unmatched line of that import in one ticket. Nothing is deleted.
- Every import still needs its proof document (`evidence_document_id`, as today).

### 14.4 Bank rules version 2
- New nullable columns on `finance_bank_rules`:
  - `criteria` (JSON list of {field: payee, narration or reference; op: is, contains, starts with or is empty} plus {amount op: =, >, >=, <, <=; value in paise});
  - `match_all` (all or any);
  - `record_as` (expense, supplier payment, client receipt, transfer, drawing, interest, charges);
  - `reporting_tags` (17.1).
- Old rules read as `[{narration contains match_text}]`.
- Rules still only **suggest**. A new rule version = a new rule + a stop of the old one (append-only, as today).
- **"Approve all suggested"** (D12): one ticket with a categorise + match pair (14.2) for every line a rule recognised, capped at 100 pairs. The approver sees a summary grouped by rule, and every item is checked one by one.
- **Advanced search of rules:** by bank, account, direction, record-as, active.

### 14.5 Reconcile a period (Zoho's "Reconcile Account")
- New tables:
  - `finance_bank_period_recs`: bank_id, date_from, date_to, statement_closing_paise, cleared_paise, attachment document, ticket_id;
  - `finance_bank_period_rec_undos`.
- **Ticket `finance_bank_period_reconcile`:**
  - refused unless book cleared balance = the bank's closing balance (difference zero);
  - every line in the period is matched or excluded;
  - the period starts the day after the last reconciled period.
- **"Save and finish later"** is just a draft ticket.
- **Undo:** only the latest period, with a reason (Zoho rule).
- **Once a period is reconciled:**
  - no match, unmatch, exclude or posting dated inside it may touch that bank's account until it is undone;
  - the check lives in one function `check_bank_period_open(db, bank_ledger_account_id, day)`, called from `_check_dated_posting` whenever a journal line hits a bank account;
  - the bank's opening balance is locked from the first reconciliation.

### 14.6 Bank page and dashboard
- **Per bank:**
  - counts of new lines, lines recognised by a rule, lines with a best match, unmatched lines, possible duplicates and excluded lines;
  - last import date, last reconciled period;
  - book balance against the bank's balance.
- **Bulk actions:** exclude, unmatch, categorise as suggested, restore.

### 14.7 Deposits (cash and cheques banked together)
- Add the system purpose `undeposited_funds` (Part A 5.A) and the account to the standard.
- A client receipt may be "received into" Undeposited Funds.
- **Ticket `finance_deposit`** moves several such receipts to a bank in one journal, so one bank line matches one deposit.

### 14.8 Who may see each bank
- New append-only table `finance_bank_access` (bank_id, user_ids JSON, ticket_id). The newest row wins; no row = every finance role.
- **One function `visible_bank_ids(db, user)`** in `access.py`, used by the bank feed, bank ledger, rules, matching, the chat `bank_lines` read and the AI data copy (`data_workspace.py`).
- Company-wide report totals are unchanged (D19).

### 14.9 Credit card statements
- Add `kind` ('bank' or 'card') to `registered_banks` (nullable, defaulted to 'bank').
- Card accounts get the same import, match and reconcile flow. "Pay the card" is a transfer from a bank.

---

## 15. Reports

### 15.1 One report engine (do this before adding reports)
- Turn `financial_statements.py` into one runner `run_report(db, kind, params, user)`. Every report shares:
  - **dates:** presets for this month, quarter or financial year (April–March, from a company setting), last of each, month-to-date, quarter-to-date, year-to-date, custom;
  - **compare:** up to 6 columns, by period, project or tag value;
  - **filters:** accounts, projects (always cut to `visible_project_ids`), tags, contact;
  - **columns:** show or hide, and order;
  - **drill-down:** every amount carries the filter that produced it, so a click opens the account ledger or document list with the **same** filters;
  - **output:** one dict that the screen, CSV, PDF and chat all read (AGENTS.md "same reader").
- Keep `_posted_lines` and `_effective_date` as the only way to fetch report lines (entry date, else posted date).
- Show names and codes from `chart_rows` (display name and display code, Part A 5.D), not from `GLAccount.name`.
- Add indexes in the Part B migration for report speed: `gl_lines(account_id)`, `gl_lines(project_id)`, `gl_journals(entity_id, entry_date)`.

### 15.2 New reports
- **Expenses:**
  - by category, by employee, by project, by client;
  - billable expense details (unbilled, invoiced, non-billable);
  - expense details (every expense with its lines, GST and receipt link).
- **Accountant:**
  - Detailed General Ledger (every account, opening and closing, every line, paged);
  - Day Book (all journals for a day or range);
  - Journal Report;
  - Account Type Summary;
  - Moved entries (Part A 5.G);
  - Movement of Equity.
- **Receivables and payables:**
  - customer and supplier balance summary;
  - invoice, bill and quote details;
  - payments received and made;
  - time to get paid;
  - refund history, credit note details;
  - TDS receivable summary (16.3).
- **Banking:** reconciliation status per bank and period; unmatched lines by age.
- **Business:**
  - Business Performance Ratios (current, acid test, gross and net profit, debt, debt-to-equity, receivable turnover, operating cost), each with its formula shown;
  - horizontal (T-format) P&L and Balance Sheet as a **layout** of the same data.
- **Cash flow forecast:**
  - money in and out by week or month, from approved recurring templates, open invoices and bills by due date, and the person's own assumptions;
  - assumptions are saved as the person's preference, not business records;
  - the actual part comes from the bank ledger.
- **Activity log and audit trail:** a screen over the existing audit chain (`chain.py`, `add_audit`), filtered by record, person and date, with a "personal details changed" filter. Read-only.

### 15.3 Saved, shared and scheduled reports
- **New table `finance_saved_reports`:** owner, name, kind, params JSON, shared_with_roles.
  - Saving for oneself is a preference.
  - Sharing with a role is a change to what others see, so it follows the views rule (`BROAD_SCOPE_ROLES`, as `viewspec` does).
- **New table `finance_report_schedules`:** saved_report_id, cadence (daily, weekly or monthly), recipients (user ids, `AMOUNT_ROLES` only), active.
  - The daily jobs (`rhythm`) send an email with a **sign-in link** (D17), never figures, and write an in-app notice.
  - A weekly summary email is one built-in schedule.

### 15.4 Report PDFs
- One renderer in `pdf_kit.py`/`pdf_designs.py` for every report. It shows the organisation details, the period, the generated date and the filters, and reads the same dict as the screen.
- Uses the existing PDF branding settings.

### 15.5 Budgets version 2
- Storage stays monthly (`finance_account_budgets`).
- Quarterly, half-yearly and yearly budgets are entered and shown by **adding up or spreading** months. Spreading uses a fixed rule: equal months, remainder paise in the last month.
- Pre-fill from last year's actuals; auto-fill by a fixed amount or a percentage per period; clone a budget. Each is one ticket with many budget items.
- Optional Balance Sheet and Cash Flow budgets. Budget vs Actual uses the report engine, so compare and drill-down work.

---

## 16. Recording expenses and India tax

### 16.1 Reverse charge (RCM)
- New nullable columns: `rcm` (bool) and `rcm_kind` on `finance_expenses`, `finance_direct_bills` and supplier bills.
- **When ticked**, the posting adds:
  - output GST payable to new purposes `rcm_output_cgst`, `rcm_output_sgst` and `rcm_output_igst` (Part A 5.A);
  - the matching input GST, if eligible.
  - The supplier is paid only the taxable amount.
- Reuse `tax_engine.compute_rcm`.
- GSTR-3B: RCM liability in 3.1(d), RCM input tax credit in 4(A)(3).

### 16.2 GST treatment from the supplier's profile
- The expense and bill forms read the supplier's tax profile (`party_tax_profiles`: registered, composition, unregistered, overseas).
- Composition or unregistered: no input tax credit, and RCM where the rules say so.

### 16.3 GSTR-2B import and reconciliation
- **Upload** the JSON from the GST portal (D15). It is stored as a proof document with its SHA-256, like bank statements.
- **New table `finance_gstr2b_lines`:** return period, supplier GSTIN, invoice number and date, taxable amount, each tax head, import id. Append-only.
- **Reconcile** against supplier bills and expenses in the same period. The keys are supplier GSTIN + invoice number (normalised: case, spaces, leading zeros), then amounts within D16.
- **Tabs:** matched, partly matched, missing in Books, missing in 2B.
- **Accept** = ticket `finance_itc_status` (append-only: bill or expense, status, period). It **replaces the manual `gstr2b_matched` flag** in `tax_engine.check_itc_eligibility`. GSTR-3B input tax credit uses the accepted status.
- Quarterly (QRMP) filers: 2B exists only for the last month of the quarter. Say so on screen.
- **TDS receivable summary:** TDS deducted by clients, from client receipts' `tds_account_id`, by section and client.

### 16.4 Split one expense across projects
- Expense lines get an optional per-line `project_id`, carried onto each GL line, so a project's figures are exact. `expense_lines.journal_lines` today takes one project for all lines.
- **Access must follow the lines.**
  - Today `main.py:2844`, `chat_alerts.py:72`, `project_cash.py:48`, `party_access.py:28` and `expense_entry.py:252` filter by `FinanceExpense.project_id`.
  - Add a link table `finance_expense_projects` (expense_id, project_id), written at posting.
  - Have every filter use "any of its projects is visible". A person who can see only some of the projects sees only those lines' amounts.

### 16.5 Mileage
- **New tables** (append-only with effective dates):
  - `finance_vehicles` (name, kind);
  - `finance_mileage_rates` (vehicle kind, paise per km, effective_from).
- **Mileage expense:** distance, or odometer start and end. Amount = km × rate on the **expense date** (D18), rounded to the paisa by one rule.
- Default account from the purpose `mileage` (Part A 5.L).

### 16.6 Employee, status, clone, bulk and import
- **Employee:** nullable `employee_user_id` on expenses (who spent it, separate from who entered it). Feeds the "Expenses by employee" report.
- **Status view:** non-billable, unbilled, invoiced, reimbursed, derived from existing links, not stored.
- **Clone** opens the normal form filled in. **Bulk** reuses the views engine.
- **Import expenses:** CSV or XLSX, at most 200 rows, one ticket of `finance_expense` items, with a preview and a saved mapping. Never posts without approval.

### 16.7 Documents inbox matching
- Receipts read by the AI (`intake_*`, `ai_reader.py`) are offered as matches for unmatched bank lines (amount and date close), and the reverse.
- A match only fills the draft (14.2). Nothing is posted until approval.

---

## 17. Accountant's tools

### 17.1 Reporting tags
- **Governed lists:** `finance_tags` and `finance_tag_options` (versioned, can be retired, never deleted), at most D13.
- **Tags on lines:** table `finance_line_tags` (gl_line_id, tag_id, option_id, ticket_id). Append-only; the newest row per (line, tag) wins.
  - Ledger lines are immutable, so tags are written **in the same transaction as the posting**. That means every posting path must accept tags (20, T35).
  - Changing tags later is ticket `finance_retag_lines` (like Move entries), which only adds rows.
- **Defaults:** tags can sit on a contact, a project or a bank rule and are copied onto new lines.
- **Reports:** filter and compare by tag (15.1). The chat can ask "by tag" too.

### 17.2 Fixed assets and depreciation
- **Tables:**
  - `finance_asset_types` (name, method SLM or WDV, rate or useful life, salvage, accounts);
  - `finance_fixed_assets` (type, name, cost, date put to use, accounts, source bill line);
  - `finance_asset_events` (activate, depreciate, write-off, sell, cancel; each with ticket_id and journal_id). Append-only; state = latest event.
- **Create from a bill line** of a posted bill (asset account check).
- **Monthly depreciation:**
  - one draft ticket per company per month for all active assets, from the recurring jobs, never auto-posted;
  - pro rata by days in the first and last month;
  - the last period takes the remaining paise;
  - book value never goes below salvage.
- **Write-off and sale:**
  - write-off posts the loss;
  - sale is linked to a sales invoice and posts the gain or loss;
  - later depreciation stops.
- **Screens:** asset register; asset page with schedule, history and forecast; import and export.

### 17.3 Reversing journals on a date
- A manual journal may carry `reverse_on` (date).
- On that date the recurring jobs draft the reversal ticket (`finance_reverse_manual_journal`), which a person approves.
- Refused if the original is already reversed.

### 17.4 Journal templates, import, clone, print
- **Templates:** saved journal shapes (accounts and sides, amounts optional), new table `finance_journal_templates`.
- **Import journals:** CSV, one ticket, at most 200 journals, each must balance.
- **Clone** opens the form. **Print:** a journal PDF from the same reader.

### 17.5 Year-end (13th month) adjustments
- Manual journals may be marked `year_end_adjustment`, dated the last day of the financial year.
- The Trial Balance and P&L can show the year with or without them, and the 13th-month Trial Balance alone.
- Locks: they fall under the `accounts` area of that last month.

---

## 18. Screens and flows (Part B)

**Banking**

1. **Bank list:** a card per bank with balance, unmatched count, last import and last reconciliation.
2. **Bank page** with these tabs:
   - **Lines:** filters, best-match tags and rule tags. The side panel on a line shows:
     - possible matches (tick several; running total; "difference ₹x");
     - "+ adjustment";
     - "Create from this line" (14.2);
     - exclude.
   - **Matched**
   - **Reconcile:** start, the bank's closing balance, tick cleared items, difference shown live, attach the statement, finish or save for later, history with undo on the latest.
   - **Rules:** list with search; rule editor with criteria rows, all or any, record-as, account, contact, project and tags.
   - **Dashboard**
   - **Access**
3. **Import wizard:**
   - upload (any supported format) and choose the proof document;
   - choose the amount layout and map columns (remembered);
   - preview with new, already imported, possible duplicate and error counts;
   - send for approval.
4. **Approve all suggested:** a summary by rule, with the total and a sample, then approve. Each item can still be opened.

**Reports**

- The report page gets:
  - a date preset bar and a Compare button;
  - Filters (projects, accounts, tags, contact) and Columns;
  - Save, Share, Schedule, PDF and CSV.
- Every number links to its drill-down.
- New reports are grouped as in Zoho: Business overview, Accountant, Receivables, Payables, Expenses, Banking, Tax, Activity.

**Expenses**

- On the expense form:
  - reverse charge tick (only for suppliers and kinds where it applies, with a short explanation);
  - per-line project;
  - employee;
  - a Mileage tab;
  - receipt panel side by side.
- Expense list: status filter, clone, bulk, import.

**Tax**

- A GSTR-2B screen: upload, period, four tabs with counts and totals, and accept or hold per bill.

**Accountant**

- **Fixed assets:** register, asset page, monthly depreciation card.
- **Journals:** templates, import, "reverse on" field, year-end flag.
- **Tags:** settings page and pickers on every line form.

**Chat cards**

- One card per new ticket type, built by `chart_card.py`/`chat_card_words.py`. Plain-English summary, before and after, totals.

---

## 19. Wiring for Part B (do every row, or a test fails)

| Where | What to add |
|---|---|
| `security.MONEY_ITEM_TYPES` | `finance_bank_match`, `finance_bank_unmatch`, `finance_bank_line_exclude`, `finance_bank_period_reconcile`, `finance_bank_period_rec_undo`, `finance_deposit`, `finance_itc_status`, `finance_retag_lines`, `finance_asset_*`, `finance_journal_template` (and the Part A types) |
| `tickets.py` routing and allowed fields | One owner module per area (`bank_feed.py`, `tax_engine.py`, `fixed_assets.py`, `report_engine.py`) exporting its types and fields; `tickets.py` imports them (same fix as Part A 8.1) |
| `roles.py`, `ROLE_MATRIX.md` | Who may import, match, reconcile, accept ITC, manage tags, assets and schedules. One list each. |
| `access.py` | `visible_bank_ids`; expense visibility by any project (16.4) |
| `period_rules`, `_check_dated_posting` | `check_bank_period_open`; depreciation, reversals and year-end under the `accounts` area |
| Chat (`chat_actions_finance.py`, intent list, `chat_coverage.py`, `CHAT_READ_CATALOG.md`) | Reads: "what is unmatched in HDFC", "reconcile status", "expenses by employee last month", "compare this quarter with last", "what did 2B miss", "asset register". Drafts: match, categorise, exclude, approve-suggested, reconcile, RCM expense, mileage, retag, depreciation month. Every new endpoint: READY or NEVER with a reason. |
| AI data copy (`data_workspace.py`) | Tables for bank lines (visible banks only), matches, tags, assets, 2B lines; `AMOUNT_ROLES` for amounts |
| Ontology (`ONTOLOGY.md`, `ontology_context.py`) | Bank matches, reconciled periods, deposits, tags, assets, ITC status; rules that never bend (reconciled period closed; tags written at posting; nothing auto-approved). Regenerate generated blocks. |
| Taxonomy (`test_taxonomy_ontology.py`, `test_single_source.py`) | Tag lists, rule fields and operators, report kinds and presets, RCM kinds, vehicle kinds, asset methods, bank kinds: each defined once |
| Month end and notices | Unreconciled banks, unmatched lines older than 30 days, 2B not imported, depreciation not posted, reversals due |
| Search and MCP | Bank lines, assets, saved reports (read-only, same roles) |
| Backups and owner export | Every new table |
| Front-end checks | Every endpoint called by a page or listed in `api_no_screen.json`; page-script check; phone check |

---

## 20. Traps (Part B)

| # | Trap | Guard |
|---|---|---|
| T29 | Readers that still look only at the old one-to-one match table | One `bank_match_state` reader; a test that the reconciliation statement, feed, month end, notices and chat agree for a many-to-one match. |
| T30 | Dropping the old unique rule to allow many matches | Not additive. Leave it; add the new tables. |
| T31 | **GST columns chosen by account name** (`tax_engine._gst_bucket` falls back to IGST when the name has no CGST, SGST or IGST). Renaming an account (Part A 5.D) can move GST between columns in GSTR-3B silently. | Use account purposes (`input_cgst`, `output_sgst` and so on) instead of names; a test that renaming a tax account leaves GSTR-1 and 3B unchanged. |
| T32 | Reports showing the old account name | Reports read names and codes from `chart_rows`, not `GLAccount.name` (`_posted_lines` selects it today). |
| T33 | Split expenses hiding or leaking projects | Access by `finance_expense_projects`; tests with a person who sees one of two projects. |
| T34 | Matching dates inside a reconciled period | `check_bank_period_open` inside `_check_dated_posting`; tests for match, unmatch, exclude and posting. |
| T35 | Tags added after posting by editing lines | Lines are immutable. Tags are written with the posting, or added later as new tag rows by ticket. Every posting path takes tags: one helper `_post_lines(..., tags=)`. |
| T36 | Untrusted statement and 2B files | Size caps; CSV formula characters ignored; XML with external entities refused; ZIP size and entry-count limits for XLSX; parse in memory; keep the proof document and its hash. |
| T37 | Duplicate lines with no reference | Fingerprint, plus pending-ticket check (as the import already does for references). |
| T38 | "Approve all" approving a line that changed meanwhile | Each item is checked again at approval; a failed item is reported, the rest go on; the two-person rule still applies. |
| T39 | Scheduled emails leaking amounts | Link only (D17); recipients re-checked against roles at send time. |
| T40 | Depreciation rounding and over-depreciation | Remainder paise in the last period; never below salvage; one test per method with fictional numbers. |
| T41 | Rates and budgets taken from today instead of the entry date | Mileage rate by expense date; budget spread rule fixed and tested. |
| T42 | A report total that disagrees with the trial balance | A test that every report's totals tie back to the one trial balance (Part A 5.Q) for the same fictional books. |
| T43 | Financial year assumed to be the calendar year | Company setting, default April–March, used by presets, budgets, year-end and ratios. |
| T44 | 2B matching by invoice number text | Normalise case, spaces, slashes and leading zeros; match within the supplier's GSTIN only. |
| T45 | Slow reports on real volumes | Indexes in the migration; paging on detailed reports; a test with 50,000 fictional lines finishing under a set time on SQLite. |
| T46 | New Python dependency added casually | Only with Vijay's yes; pinned in `requirements.txt` and `constraints.txt`. XLSX, OFX, QIF and CAMT need none. |

---

## 21. Build order for both parts (one branch per part, numbered commits)

Part A (steps 0–13, section 10) comes first and is merged first. Part B then goes on its own branch, in this order.
Each step adds its tests first and keeps the whole suite green.

14. **Single source for Part B types and fields;** `report_engine.py` skeleton; `visible_bank_ids`; the Part B migration (v92: every new table and column in sections 14–17, plus the indexes) with upgrade-equals-fresh tests on SQLite and PostgreSQL.
15. **GST by purposes instead of names** (T31). It protects GSTR-1 and 3B before anything else changes.
16. **Bank matching v2** (14.1), categorise from a line (14.2), exclude and undo import (14.3).
17. **Import formats and duplicates** (14.3), rules v2 and approve-all-suggested (14.4).
18. **Period reconciliation** (14.5), bank dashboard (14.6), deposits (14.7), bank access (14.8), card statements (14.9).
19. **Report engine** (15.1). Move existing reports onto it with no change in figures (tests compare before and after).
20. **New reports** (15.2), saved, shared and scheduled reports (15.3), report PDFs (15.4), budgets v2 (15.5).
21. **RCM, GST treatment, GSTR-2B and TDS receivable** (16.1–16.3).
22. **Split expenses and access** (16.4), mileage (16.5), employee, status, clone, bulk and import (16.6), inbox matching (16.7).
23. **Reporting tags** (17.1).
24. **Fixed assets** (17.2), reversing on a date (17.3), templates, import and print of journals (17.4), year-end adjustments (17.5).
25. **Screens** (18), chat, ontology, taxonomy and other wiring (19), docs (`ONTOLOGY.md`, `ROLE_MATRIX.md`, `CHAT_READ_CATALOG.md`, `RUNBOOK.md`, a release report).

Done means the same as Part A: every CI check green, and the pull request says plainly what was and was not tested.

### 21.1 Tests to add for Part B (fictional data)
- **Matching:**
  - one bank line ↔ three bills; three receipts ↔ one deposit line;
  - adjustment for bank charges;
  - totals must agree to the paisa;
  - undo;
  - the old one-to-one matches still count;
  - inside a reconciled period refused.
- **Import:**
  - each format gives the same rows for the same fictional statement;
  - amount layouts;
  - fingerprint duplicates;
  - XML with an external entity refused;
  - oversized files refused;
  - exclude and undo-last-import.
- **Rules v2:**
  - all and any; each operator;
  - old rules still work;
  - approve-all with one changed line: that item fails, others pass.
- **Period reconciliation:** non-zero difference refused; gaps refused; undo only the latest; opening balance locked.
- **Bank access:** a person not named sees nothing of that bank in the feed, chat or AI copy.
- **Reports:**
  - every existing report gives the same figures on the new engine;
  - compare columns add up;
  - drill-down totals equal the cell;
  - renamed account shows the new name;
  - all report totals tie to the trial balance;
  - PDF and CSV equal the screen.
- **GST:** renaming tax accounts changes nothing in GSTR-1 or 3B; RCM posts the right heads and appears in 3B 3.1(d) and 4(A)(3).
- **2B:** matched, partly matched, missing (both ways), tolerance, QRMP message; ITC follows the accepted status.
- **Expenses:**
  - split across two projects with a limited person;
  - mileage rate by date;
  - import makes one ticket and posts nothing.
- **Tags:** written with posting; retag adds rows; reports filter and compare by tag; retired option kept on old lines.
- **Assets:** SLM and WDV monthly with pro rata; rounding; sale and write-off; never below salvage; monthly draft only.
- **Journals:** reversal drafted on its date, once; year-end flag in the 13th-month trial balance.
- **Schedules:** email has a link and no figures; recipient outside `AMOUNT_ROLES` refused.
- **Single source:** every new list defined once; every new ticket type in `MONEY_ITEM_TYPES` where it moves money.
