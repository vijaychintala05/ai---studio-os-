# StudioOS consolidation audit and refactoring plan

Status: **phases 0-7 done and merged to `main` as PR #365 (2026-12-15). Follow-up audit of dates and amounts: section 9.** Counts in sections 2-3 are from the original audit.
Rules that shape the plan (AGENTS.md): one task per branch, every PR green on SQLite and PostgreSQL, no weakened tests, no inline scripts or styles, approval tickets stay the only write path, and PRs touching `db.py`, `access.py`, `chain.py`, `data_workspace.py`, `AGENTS.md`, `CLAUDE.md` or `.github/` wait for Vijay's yes.

## 1. What is already good (keep and extend)
The repo already has single sources for: finished task statuses, role lists (`roles.py`), form columns (`form_field_defs.py`), providers, rupee text (`money_format.py`), enforced by `tests/test_single_source.py`. The plan below extends that pattern. It does not replace it.

## 2. Findings

### A. Backend: repeated validation and business rules
| # | Finding | Evidence |
|---|---|---|
| A1 | **~15 separate "parse a YYYY-MM-DD date" helpers** with different strictness and wording. | `task_panel._parse_iso_date`, `bank_periods._iso`, `fixed_assets._day`, `report_engine._day`, `finance_assurance._date`, `party_reports._day`, `work_rules_core._date`, `time_rules_core.parse_date`, `work_mgmt_routes._iso`, `sales_invoices.iso_day`, plus thin `_iso`/`_day` wrappers in `sales_quotes`, `sales_receipts`, `credit_debit_notes`, `books_extras`. |
| A2 | The lenient ones (`work_rules_core._date`, `time_rules_core.parse_date`, `party_reports._day`, `work_mgmt_routes._iso`) call bare `date.fromisoformat` with no round-trip check. On Python 3.11+ that accepts forms like `20260430`, so the same field is accepted on one screen and rejected on another. `work_mgmt_routes._iso` also raises `HTTPException` while the rest raise `ValueError`. | compare the strict `bank_periods._iso` (round-trips) with the above |
| A3 | **At least 6 amount parsers**, with different rounding rules. `bank_formats._paise` rejects more than 2 decimals; `gst_recon._paise` silently rounds; `bank_feed._parse_rupees_to_paise` handles Cr/Dr and brackets; `finance_helpers.parse_amount` handles lakh/crore words. | `bank_feed.py:83`, `bank_formats.py:24`, `gst_recon.py:21`, `finance_helpers.py:26`, `bookkeeping_find.parse_amount_query`, `budget_core.check_amount` |
| A4 | Rupee-text wrappers around `money_format.inr` that each add their own tweak. | `mywork_core.format_inr_paise`, `bill_photo._rupees`, `books_extras._rupees`, `rhythm_summaries._rupees` (adds "Rs ") |
| A5 | **Email and phone rules differ everywhere.** Phone: form saves accept `\+?[\d ()-]+`, ticket intelligence needs 10 digits starting 6-9, chat shows "does not look like a 10-digit mobile number". | `form_fields.details`, `ticket_intelligence.PHONE`, `client_portal_routes.py:94`, `email_notices._EMAIL`, `website_enquiry.EMAIL` |
| A6 | **Project/task create rules exist in three places**: `main.create_project`/`create_task` (name at least 2 characters, duplicate name, title required), `tickets.py` ~732-822 (same checks again), and the form defs. | `main.py:446-475`, `tickets.py:732-742`, `form_fields.py` |
| A7 | **"Which keys a create form may carry" is stated three times**: `form_field_defs`, `tickets.ALLOWED_FIELDS` (`tickets.py:74-89`), `task_panel.EXTRA_TASK_TICKET_FIELDS`, plus the labels again in `data_workspace.py` (`Column(...,'Due date (YYYY-MM-DD)')`) and `chat_ux.py`. | |
| A8 | Priority and severity vocabularies are separate: `TASK_PRIORITIES` (title case), `PRIORITY_RANK` (lower case, `mywork_core`), `SNAG_SEVERITY_RANK` (`project_page`), `_VALID_SEVERITY` (`note_routes`). | |

### B. Front end: duplicated helpers
| # | Finding | Evidence |
|---|---|---|
| B1 | **9 per-module rupee helpers** wrapping the same `inr(p/100)`: `bkRs, bmRs, coaMoney, dpRs, gkRs, homeRs, nwRs, ppRs, bfRs`, and `salesMoney` which re-implements `toLocaleString('en-IN')`. They differ on null (`nwRs` shows an em dash, others show ₹0) and sign. `Intl en-IN` is called directly in 11 files. | `static/*.js` |
| B2 | 6 per-module day helpers (`bkDay, bfDay, rpDay, salesDay, wmDay`) each re-checking `typeof dayText === 'function'`; date arithmetic is duplicated as `bkAddDays`, `salesAddDays`, `tpFmtDayIso`, `tpParseDayMs`. | |
| B3 | `esc` has two more aliases (`bmEsc`, `catEsc`). | `books_more.js:18`, `chart_tools.js:8` |
| B4 | **Role arrays are retyped in JS**: about 82 `['admin','manager',...]` literals plus about 52 `role === '...'` checks (`workflow_builder.js` 17, `projectpage.js` 12, `custom_views_dashboards.js` 9, `overlays.js` 8). The Python rule "never write a role tuple in another module" is enforced only for `.py`. `app.js` already shows the right model: `closedTaskStatuses()` reads `state.facts`. | |
| B5 | Status and priority options are hard-coded in JS: `['Low','Medium','High','Critical']` three times in `taskpanel.js`; `TP_PRIO_RANK`; fallback `['done','closed','cancelled']` in `app.js`, `timework.js`, `viewbar.js`; open/in_progress/... in `taskpanel`, `mywork`, `custom_views_dashboards`. | |
| B6 | `app.js` holds long, minified-style lines (57 lines over 400 characters, e.g. `formMarkup` line 638, `modal` line 863-872). They are hard to review or test. | |

### C. UI: duplicated create, edit and view interfaces
| # | Finding | Evidence |
|---|---|---|
| C1 | **Three project-create UIs**: `app.js` `formMarkup('project')` via the shared entry dialog, `projectpanel.js` (full panel), `quickadd.js` (inline). Their option lists have drifted: quick add offers 4 project types, the panel and server offer 7. | `quickadd.js:95`, `projectpanel.js:74`, `form_fields.PROJECT_TYPES` |
| C2 | **Task create/edit/view is spread over five renderers**: `taskpanel.js` (the real one, used for create and edit), the `app.js` fallback `formMarkup('task')`, `quickadd.js`, `newwork.js` inline forms, and the chat's `cxFieldInput`. A sixth, `itemEditorMarkup`/`itemFieldPlan`, edits proposed ticket items. Labels differ ("Task title" in the server forms, "Task name" in `taskpanel.js:272`, "Owner" vs "Assignee (Primary owner)"). | |
| C3 | `forms.js` (`regControl`, `createFields`) is the closest thing to a shared control renderer and is already fed by `/api/form-fields`, but only the "extra" fields and the chat review use it. Everything else builds controls by hand. | |
| C4 | **At least 8 separate field-builder helpers**: `regControl`, `gkInput/gkSelect`, `salesInput/salesSelect`, `accountField`, `asInput`, `gInput`, `fbValueControl`, `cxFieldInput`, plus inline templates. | |
| C5 | **Two parallel layout classes**: `.g-field` (259 uses) and `.field` (155), only one defined in `styles.css` (`.g-field` at line 453). | |
| C6 | **Required marking is inconsistent**: automatic `markRequiredLabels` (`forms.js:90`), hand-written `<span class="req-star">*</span>` (`taskpanel`, `projectpanel`), and literal text `Due date *` / `Project name *` (`books.js:359`, `quickadd.js:99`). | |
| C7 | `cxFieldInput` is a ~20-branch `if/else` keyed on **field names** (`payment_mode`, `kind`, `gst_included`, `markup_bps`, `progress`), so enum options live in JS instead of the server's definitions. | `chat.js:656-690` |

## 3. Target design (single sources)

**One field definition per entity, on the server; every surface renders from it.**

1. **`studioos/field_registry.py`** (new, pure data, no imports, like `form_field_defs.py`). One `FieldDef` per field: `key`, `label`, `kind` (text, textarea, date, select, money, person, project, email, tel...), `max_len`, `options` (or a named option list), `required_by_default`, `visible_to` and `editable_by` (taken from `roles.py` names, never retyped), `help` text, and `modes` (create, edit, view, review). `form_field_defs.PROJECT_FIELDS`, `TASK_FIELDS`, `PERSON_FIELDS` and `form_fields._CORE_FIELDS` are folded into it. `tickets.ALLOWED_FIELDS`, `data_workspace` column labels and `chat_ux` labels are derived from it.
2. **`studioos/validators.py`** (new, pure): `iso_date`, `not_future`, `date_order`, `paise_from_text` (one rounding rule), `email`, `phone`, `bounded_text`, `choice`. One error-message set. Old helper names stay as one-line shims (so call sites and message-asserting tests keep working) and are deleted in a later cleanup PR.
3. **`/api/form-fields`** (existing endpoint) is extended to serve the registry, including option lists and the validation rule names. **`/api/studio-facts`** gains the role lists and priority/severity lists the UI needs.
4. **`static/format.js`** (new, loaded first): the one `esc`, `rupees(paise, {empty})`, `day`, `addDays`, `todayIso`. Module aliases are deleted.
5. **`static/fields.js`** (extends `forms.js`): `fieldControl(def, value, ctx)` and `fieldRow(def, value, ctx)` (label, control, required mark, hint, error), the only place that emits `<input>/<select>/<textarea>` for registry fields.
6. **`static/entity_form.js`**: `EntityForm({entity, mode, record, context})`, where `mode` is `create | edit | view | review`. It picks fields from the registry for that mode and role, renders editable controls or read-only text, and hands submit to the existing ticket flow. Existing surfaces become thin hosts: quick add, project panel, task panel, the entry dialog, the chat card's missing-field editor and the ticket item editor all call it. Dialog chrome, tabs, timers and checklists in `taskpanel.js` stay where they are; only field rendering moves.
7. **CSS**: one `.field` class; `.g-field` becomes an alias for one release, then goes. Required star comes only from `required` in the definition.

Out of scope on purpose: books/sales/money-entry forms with line-item tables stay as they are until phase 6, and no database schema change is planned. If one turns out to be needed it follows the additive-migration rules and waits for Vijay.

## 4. Phases (each is its own branch and PR)

| Phase | Branch | Content | Risk | Tests added first |
|---|---|---|---|---|
| 0 | `claude/consolidation-baseline` | Characterization tests only: table of inputs → accepted/rejected/message for each date helper, amount parser, phone and email rule; snapshot of `/api/form-fields` and of the create-task/project field set per role. | none | the tests themselves |
| 1 | `claude/validators-core` | Add `validators.py`; point A1/A2 helpers at it via shims. Needs an **owner decision** where strictness changes (see 5). | low-medium | phase-0 table, plus new "20260430 is rejected everywhere" |
| 2 | `claude/amount-parsing` | One `paise_from_text` with explicit options (allow words, allow Cr/Dr, strict decimals). Statement/GSTR parsers keep their own **file-format** handling but call it for the number. | medium (money) | bank and GST fixtures with fictional rows; integer-paise assertions |
| 3 | `claude/js-format-core` | `format.js`; delete the 9 rupee and 6 day aliases; ship role/priority lists in `/api/studio-facts`; replace JS role literals file by file. | low (UI-only), many files | extend `tests/page-script-tools`; node check on every script |
| 4 | `claude/field-registry` | `field_registry.py`; derive `ticket ALLOWED_FIELDS`, `form_specs`, chat labels; `data_workspace` change **waits for Vijay**. | medium | `test_single_source` additions: no second field list, no label retyped |
| 5 | `claude/entity-form-create` | `fields.js` and `entity_form.js` for **create** (project then task then person); retire `app.js formMarkup` and the quick-add field markup. | medium | browser checks in `sim/check_*_form.py` style, fictional data |
| 6 | `claude/entity-form-edit-view` | Edit and view modes; chat missing-field editor and ticket item editor use it; remove `cxFieldInput` branches. | medium-high | `test_chat_cards_missing_form.py`, `test_form_tickets.py` stay green |
| 7 | `claude/ui-class-cleanup` | `.g-field` to `.field`; automatic required marks; delete shims. | low | visual check at desktop and phone widths |

Each PR states what was and was not tested, as AGENTS.md requires. Phases 1, 2, 4 and 5 touch money, approval or access-adjacent code, so they merge only after green checks on both databases. None of them touches the guarded files except possibly phase 4 (`data_workspace.py`).

## 5. Guard tests to add (so duplicates cannot come back)
- No `date.fromisoformat` or `strptime(...%Y-%m-%d)` for user input outside `validators.py`.
- No `toLocaleString('en-IN'` or per-module `*Rs` helpers outside `format.js`.
- No role array literal in `static/*.js` (extends the existing Python test to JS).
- No priority, project-type or task-status list literal in JS or in a second Python module.
- Every `<input>/<select>/<textarea>` for a registry field is produced by `fieldControl` (grep-based allowlist for the legacy tables).

## 6. Decisions (answered by Vijay)
1. **Dates:** `20260430` and other ISO variants are refused everywhere; only `YYYY-MM-DD` is accepted.
2. **Phone:** Indian mobile, 10 digits starting 6-9, with an optional `+91` prefix (spaces and dashes allowed).
3. **Quick-add project types:** all 7, from the server list.
4. **Amounts:** more than 2 decimals is refused; no silent rounding (`gst_recon` changes).
   **Exception (Vijay, kept on purpose):** amounts the AI reads from a bill photo (`bill_photo._money`) still round half a paisa up, because supplier rates often print three decimals and refusing them would make the whole bill unreadable. Do not change this to refuse.
5. **Label:** "Task title" everywhere. The person field is labelled "Assignee" everywhere (today the server form says "Owner").
6. **Legacy "Urgent" priority:** keep accepting it on input and treat it as Critical.

## 7. Not verified in this audit
- No test, benchmark or browser run was done; line counts and file lists are from `grep` and may overstate or miss some uses.
- I did not read every one of the 98 static files or the books/sales/money-entry forms in depth; phase 6 will need a second pass there.
- Whether other callers depend on the exact error messages of the lenient date helpers is unknown until the phase-0 tests are written.


## 8. Outcome and what was not done (written after phase 7)
Done: shared validators (dates, phone, email), one amount reader, shared page helpers (`format.js`: money text, role checks, date add), the field registry (`form_field_defs.py`) served at sign-in, registry-driven rows (`fields.js`) for project, task and person forms (create, edit, view, chat missing-field editor, ticket item editor), one people list for every assignee picker, and one look for `.field` and `.g-field`. Ratchet tests in `tests/test_consolidation_guards.py` stop the old copies from coming back.

Not done or not verified:
- **The full test suite and the PostgreSQL job were not run.** Each phase ran the test files that touch it (about 1,000 to 2,100 tests each time), plus the node checks and a browser look at the changed forms (desktop and phone widths).
- `tests/project_accounting.test.cjs`: 3 tests fail the same way on the untouched code; not changed.
- The books, sales and money-entry forms keep their own `.g-field` markup and hand-typed `*`; they are not project, task or person fields. The `.g-field` count per file can only go down (guard test). Moving them onto `fieldRow` is a separate task.
- Static `roles:` registrations in some page scripts and two role literals in `home.js` remain.
- `data_workspace.py` (a guarded file) labels were left untouched.
- Merge needs approval: sign-in, login and passkey responses now include a `roles` key, and many test helpers changed.

## 9. Follow-up audit: dates and amounts (after PR #365)
- **Dates (done).** Most helpers already used `validators.day_or_none`. Seven typed-input places still called `date.fromisoformat`, which on Python 3.11+ also takes `20260430` and week dates (`2026-W18-4`): the chart-of-accounts date field, the chat due-date card, chat query dates (`graph_core`), record-type date fields (`universal_engine`), the expense and journal CSV imports, and the bank-line date check (`period_rules`). They now use `day_or_none`; `tests/test_one_date_rule.py` covers them. Places that already compare the result back to the typed text, and the ones that only read dates already saved, were left as they are. The thin `_iso`/`_day` wrappers differ only in message wording and were not merged.
- **Amounts (nothing to change).** `bank_formats`, `gst_recon`, `bank_feed` and `bookkeeping_find` all read through `amount_text.paise_from_digits`, and the rupee text wrappers all call `money_format.inr`. Findings A3 and A4 are resolved. The one difference left is the bill-photo reader, kept on purpose (section 6, decision 4).
- **Not done:** the books, sales and money-entry forms still keep their own markup (section 8); static `roles:` literals in some page scripts remain.

