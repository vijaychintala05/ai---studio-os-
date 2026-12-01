# Hand-off brief: make everything in StudioOS usable through chat

> **Superseded.** For the remaining work, follow `CHAT_FIRST_HANDOFF.md` (and `CHAT_GAPS_PLAN.md`). This file is kept as history.

> For the agent who builds this (Codex, Claude or anyone). Written by the planning agent, who will not build it.
> The goal, rules and phases are in `CHAT_EVERYTHING_PLAN.md`. This file turns them into work packages you can pick up one at a time.
> Read `AGENTS.md` first. It overrides anything here.

## 0. Where things stand (check before you start)
| Item | State |
| --- | --- |
| PR #133 (`claude/vigilant-newton-64bnvc`) | Bookkeeping upgrade and the first chat actions. Five of six checks green; PostgreSQL 16 was still running. **Not merged.** Vijay merges. |
| Phase 1a | Done and committed locally on `claude/chat-everything-phase1` (commit `423ffc4`), **not pushed**. It builds on #133. |
| Phases 1b to 7 | Not started. |

**Do this first:** ask Vijay whether #133 has merged. If it has, branch from the new `main`. If Phase 1a is still unpushed, ask Vijay to push
`claude/chat-everything-phase1` (or cherry-pick commit `423ffc4`), because everything below depends on it. Never work on another agent's branch.

## 1. Rules that apply to every package (from `AGENTS.md` and the owner)
1. Branch `codex/<task>` (or `claude/<task>`). One task per branch. Open a pull request; never touch `main`. Vijay approves every merge. Never tag, release or deploy.
2. **No real data, ever.** Fictional names and amounts only. Never read `.env*`, keys, backups or databases.
3. **Only what the person's role may do.** Chat calls the same permission, project-access, period-lock and two-person checks as the screen.
   An action a role cannot use is not offered or mentioned to that role.
4. **Money changes are drafts for approval** (an approval ticket). The AI never writes SQL and never writes a business row directly.
5. **Sensitive screens get a link, never a change** (Document look, approval rules, team and roles, AI keys, connectors, data safety, sign-in and two-factor).
   Passwords, keys and codes typed into chat are refused and not saved (already built: `secret_reply`).
6. Money is whole paise. Plain English in anything a user sees. No inline scripts or styles; keep the security headers.
7. Database changes only additive, with a migration and an upgraded-equals-fresh test. (None are expected in this work.)
8. Every pull request: what changed, why, what was tested, what was **not** tested, honestly. Never skip, weaken or delete a test to get green.
9. Run the real browser at desktop (1280) and phone (390) width for any screen change. Chromium is pre-installed at `/opt/pw-browsers/chromium`.

## 2. How the pieces fit (what exists)
- `studioos/chat_coverage.py`: every route ("METHOD /path") has one label: `ready` (names an action), `link` (a screen), `later` (a phase 2 to 7) or `never` (a reason).
  `tests/test_chat_coverage.py` fails for an unlabelled route, a stale rule, a label pointing at nothing, a chat action whose roles differ from its route's `permit(...)`
  roles, an out-of-date `ONTOLOGY.md` table, and a "later" count that is not the number in `tests/fixtures/chat_coverage_budget.json`.
- `studioos/chat_actions.py`: the list of chat actions (`ACTIONS`: key, label, kind `read`/`draft`/`screen`, roles, about, example), the matchers (regular expressions),
  `chat_action_reply()`, `is_action_message()`, `secret_reply()`, and `legacy_for()` (older intents, roles asked of the real `authorize_intent`).
- `studioos/main.py` `_chat_turn`: secret check first (message never stored), then contact answers, then `books_chat.supplier_document_draft`, then `chat_actions`, then the AI parser.
  A draft returns `(kind, data, questions, said)` and goes through `authorize_intent`, `check_proposal_access` and `add_proposal`. A reply with buttons returns `{'text','links'}`.
- `studioos/views_routes.py` `/api/views/classify`: the chat screen asks this first. A message that is a chat action **must** classify as `entry` (use `is_action_message`), or the screen treats it as a report question.
- Chat buttons: `studioos/static/chat.js` `cxLinks()` (kinds `pdf`, `external` WhatsApp or email, `screen`, `copy`). Links are saved with the message (`CHAT-LINKS` marker in `main.py`) so a reopened conversation shows them.
- `ontology_context.build_ai_context` hands the AI only the actions and screens the person's role may use.
- `ONTOLOGY.md` sections 3a (actions) and 3b (coverage table) must match the code (tests enforce it).

## 3. The recipe for making a route chat-ready (use it in every package)
1. Pick the route(s) in `studioos/chat_coverage.py` currently labelled `later`. Decide `read`, `draft` or `screen`.
2. Add an entry to `ACTIONS` with `roles` **equal to the route's `permit(...)` roles** (the test compares them), an `about` sentence and an example phrase in `EXAMPLES`.
3. Write the matcher and the handler in `chat_actions.py` (or a new module it imports). Reads must reuse the screen's own function so numbers match. Drafts must reuse
   the route's request model and `add_proposal`, never insert rows.
4. Flip the label rule from `later` to `ready` and put the action key as its detail. Lower `later` in `tests/fixtures/chat_coverage_budget.json`. Regenerate the `ONTOLOGY.md`
   3a table and the 3b block (the failing test prints the exact text to paste).
5. Add the phrase to `is_action_message` so the chat screen sends it to chat.
6. Tests (fictional data): allowed role works; every other role is refused with the "does not include" message and **no link, no draft, no leaked amounts**; a record on a project the person
   cannot see is not found or shown; missing details are asked, not guessed; nothing is written until approval; reversed or period-locked cases refuse in plain English.
7. If a route is a file transfer, sign-in, or a screen-only design tool, label it `never` with a reason instead, or `link` if it is sensitive.

## 4. Work packages (do them in this order; one pull request each)
Route counts are method-and-path pairs still labelled `later`.

### 1b. Foundation: AI chooses the action, generic draft-and-ask (blocks the rest)
- **Goal:** the AI picks one action from the list the person may use and fills in details; the server validates and drafts exactly as a form would.
- **Build:**
  - An action description the AI can read (key, plain label, fields with types), built from `ACTIONS` plus, for drafts, the route's pydantic request model, filtered by role
    (extend `ontology_context.build_ai_context`; the AI must never see an action the role cannot use).
  - A generic flow: AI proposes `{action, fields}` -> server validates against the request model -> missing required fields become tap-to-answer questions (reuse `chat_ux.build_asks`)
    -> a draft card -> approve or reject only by pressing the card's button (never a typed "yes").
  - Privacy masking for outside AI stays (`studioos/privacy_mask.py`). Offline mode keeps the fixed phrases.
  - A benchmark section: add action cases to `tests/benchmark_v2_37cases.json` and make sure the offline demo parser still passes everything.
- **Done when:** one existing draft action (client receipt) runs through the generic flow with the same results; a stub AI provider test proves the AI cannot choose a forbidden action
  (the server refuses and nothing is drafted); prompt-injection text inside a record name is shown as data and never obeyed.

### 2. Sales (12 routes)
Quotes, invoices, credit notes, retainers (advances), applying a retainer, vendor credits, reversing a receipt or invoice, unbilled expenses, the options list, the summary.
Drafts reuse `SalesInvoiceIn`/`InvoiceIn`, `SalesReceiptIn`, `SalesCreditNoteIn`, quote models. Reads: summary, quotes list, unbilled expenses.
Watch: GST accounts and place of supply come from the sales options, not from the sentence; ask when unclear. Never invent a client: resolve by exact name among contacts the person may see.

### 3. Purchases and banking (55 routes)
`/api/books` writes (accounts, account updates, vendors, clients, manual journals, transfers, bank rules, bank unreconcile, attachments, tax settings, allocate bills, account budgets, recurring create),
`/api/finance-ledger` (purchase path, proposals, reconciliation draft, reads), `/api/costs`, `/api/payments`, `/api/petty-cash`, `/api/reimbursements`, `/api/site-expenses`.
Watch: bank CSV import is a file transfer (leave on the screen); matching a statement line is a **draft** (ticket), shown with its candidate matches; every reversal needs a reason and stays an append-only new row.

### 4. Reports and tax (25 routes)
P&L, balance sheet, cash flow, trial balance, general ledger, GSTR-1, GSTR-3B, TDS register, AR ageing, project profitability, budget vs actual, period locks and holds (reads), tax rules (read, and the proposal as an admin-only draft).
Reads must call the report functions the screens call. Long tables: show the top rows and give a link to the full screen (and keep CSV downloads on the screen). Roles differ per report (`BOOKS_ROLES`, amount roles); copy none by hand, the test compares them.

### 5. Projects and work (41 routes)
Projects (list, page, members, form options), tasks, time (timer start, stop, discard, entries, calendar, workload, rates), work structure and workflows (transitions, dry-run), the work queue, budgets, site reports, documents (index and list), rhythm and waiting items.
Watch: project scope is the main risk: every read and draft must go through `visible_project_ids` / `can_access_project`. Site engineers may propose task progress but not create tasks.

### 6. People, approvals and records (136 routes). Split into three pull requests
- **6a, approvals and tickets (about 14):** list my waiting items, show a ticket, approve or reject **only by the card's confirm button**, reverse a committed ticket (admin), approval policy stays link-only.
  Respect the two-person rule: the creator of a money entry cannot approve it, except the Admin. Ask Vijay the open question in section 6 before building.
- **6b, record types, views and dashboards (about 60):** `/api/universal`, `/api/graph`, `/api/views`, `/api/viewspecs`, `/api/record-types`, `/api/restructure`, `/api/schema-suggestions`, `/api/form-fields`.
  Reads and proposals of record types and saved views (admin or approver drafts). Schema changes stay admin-only tickets.
- **6c, intake, portal and the rest (about 60):** `/api/portal` (staff side of the client portal: contacts, deliverables, conversations), `/api/new-types`, `/api/intake`, `/api/improve`, `/api/ai` (non-settings).
  File uploads and email polling stay on screens (`never`). Client-visible actions are drafts and must keep the portal's "only the things a client may write" test passing.

### 7. Sweep
Label anything left, make the `later` count zero, then replace the 3b table text with a final statement of what is chat-ready, link-only and not for chat. Re-run every earlier benchmark and the full suite on SQLite and PostgreSQL 16.
Remove the ratchet file only if `later` is zero, and keep the "every route is labelled" test forever.

## 5. Decisions still waiting for Vijay (ask before the package that needs them)
1. **Approve and reject from the chat card with a confirm press?** (Planner recommends yes.) Needed before 6a.
2. **Anything else to keep link-only**, for example bank details or tax IDs? Needed before package 3.
3. **WhatsApp intake and the external AI connector (`/mcp`) using the same list and role rules later?** (Planner recommends yes after 1b is proven.) Not needed until after package 7.

## 6. Gotchas found while building (save yourself the time)
- **Never run two `pytest` sessions at once.** They share one SQLite test database and fail in confusing ways.
- **Import order:** importing `studioos.chat_actions` or `studioos.sales_routes` first raises a circular-import error (existing quirk). Import `studioos.db` or `studioos.main` first, or just run pytest.
- **Playwright vs the page's strict CSP:** string waits like `wait_for_function("...")` are blocked by `script-src 'self'`. Poll with `page.evaluate` instead. Launch with `executable_path='/opt/pw-browsers/chromium'` and `--no-sandbox`; do not `pip install` a different Playwright version for the browser.
- **Seeding a browser test:** `studioos.db` reads `DATABASE_URL` at import. Set it **before** importing the app, or you will write into `data/studioos.db`.
- **Test lists that need touching when you add a route:** `python -m tests.api_surface --write` (read the diff), `tests/fixtures/access_read_routes.txt` (it uses CRLF line endings, so edit in binary mode and keep the order), the id names in `tests/test_access_sweep.py` `ABSENT_PARAMETERS` for new `{something_id}` paths, and `tests/test_nav_menu.py` if a menu entry is added (it pins the tab lists on purpose).
- **Frontend route check:** `tests/test_frontend_routes_exist.py` fails on a literal `/api/x/${id}` in JS that matches no route. Build such addresses from a root plus the id (`root + '/' + id`) or point them at a real route.
- **Page-script check:** `node tests/check_page_scripts_defined.mjs` (needs `npm ci` in `tests/page-script-tools`). New functions used across files must be defined at the top level of a loaded script.
- **The chat screen's classifier:** a new phrase must be added to `is_action_message` or the screen answers it as a report question. A message holding a secret is refused **before** it is stored, because chat history is permanent and chained.
- **PDF tests:** switch ReportLab compression off (`rl_config.pageCompression = 0`, `useA85 = 0`) to read text in the bytes, and unescape `\(` and `\)`.
- **Reference matching:** numbers need at least one digit and a leading "no" must not be eaten (`NUMBER` in `chat_actions.py`).
- **Ontology drift tests** print the exact text to paste; do not hand-edit the generated blocks.

## 7. Definition of done for each pull request
- [ ] Every route in the package is labelled `ready`, `link` or `never` (with reason); the ratchet number is lowered; no unlabelled route.
- [ ] Role parity test passes for every new action, and every role not allowed gets a plain refusal with no link or leaked data.
- [ ] Drafts only for money; nothing written before approval; reversals are new rows.
- [ ] `ONTOLOGY.md` 3a and 3b regenerated; taxonomy lists updated if new governed names were added.
- [ ] Offline benchmark still passes all cases; new action cases added.
- [ ] Real-browser run at 1280 and 390 width for any new button or card, keyboard use checked, no page errors.
- [ ] Full suite green on SQLite and PostgreSQL 16 in CI; page-script and write-route checks green.
- [ ] Pull request text lists what was **not** tested. Fictional data only.
