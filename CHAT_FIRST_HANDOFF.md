# Hand-off: make chat the way the business records everything

> For the agent who builds this (Claude, Codex or anyone). Written by a planning agent that will not build it.
> **Read `AGENTS.md` first.** Its first section says chat is the top priority; its rules override anything here.
> The measured gaps, and the proposed place (chat or screen) for every kind of change, are in `CHAT_GAPS_PLAN.md`. This file
> turns that into work packages you can pick up one at a time.
> **Baseline:** `main` at `c9c2bb5` (version 0.29.1). Line numbers below are from that commit; search by name if they moved.
> Earlier chat plans (`CHAT_EVERYTHING_PLAN.md`, `CHAT_EVERYTHING_HANDOFF.md`) are history. Where they differ, follow this file.

## 0. The goal, and how we know it is reached

**Goal (Vijay's words):** use chat like a normal AI that is connected to the StudioOS backend, and record everything the
business does in a systematic way.

**Done means all of these are true and shown by tests or a report in CI:**
1. **Capture:** every kind of change marked `chat` in the catalog (package 1) can be drafted from a normal sentence. Target: the
   90 kinds in `CHAT_GAPS_PLAN.md` section 2.4, plus the 26 that work today (116 in all). Each kind has a test that drafts it.
2. **Honest everywhere else:** every `screen` kind, export and settings question answers with the right screen link. No reply
   says or suggests something was saved when it was not.
3. **Reads:** the common questions (money owed, bills due, project cost vs budget, open tasks, who is overloaded, what is waiting
   for approval, report totals) answer with figures that equal the screen's figures, not "open the screen".
4. **Normal conversation:** follow-ups work ("make it 5 hours", "no, the Kapoor project", "also add the GST"); one message can
   hold several things ("Ravi finished the wiring and I paid him 12,500"); a draft can be corrected by talking before approval.
5. **Systematic:** names resolve to existing records (no duplicate clients, vendors or projects); unclear names are asked;
   new kinds of information end in a record-type proposal, not a loose note.
6. **Safe:** nothing is written before a person presses approve on the card; every role and project rule matches the screens
   (tests compare them); text inside records is never obeyed as an instruction.
7. **Open conversation and feel:** chat also answers general questions and helps with writing, in talk mode that never
   creates a record (P12); it streams its answers and shows drafts as compact cards that one press can approve (P13).
8. **Visuals and small tools:** chat shows charts, tables and boards inside the conversation, and can save them as views or
   make documents for people to read, all as data that StudioOS draws itself; the AI never writes or runs code (P14).
9. **Measured:** a scorecard (package 1) prints how many kinds are `chat`, `screen` and `never`, how many draft tests pass, and
   the accuracy on the AI test sets. It goes up with each package and never goes down.

**Not in scope:** deploying, switching real AI on in the live copy, or any change to money rules. Vijay switches AI on.

## 1. Rules for every package (short form of `AGENTS.md`)
1. Your own branch `claude/<task>` or `codex/<task>`, one package per branch, a pull request each. Never commit to `main`.
   Vijay merges. Never tag, release or deploy.
2. Fictional data only. Never read `.env*` (except `*.example`), keys, backups, databases or the NAS.
3. **The AI proposes, a person approves.** Chat only ever calls `add_proposal`. Approval is only the card's button
   (`/api/tickets/{id}/approve-and-save`), never a typed "yes", never an AI action.
4. Every read and every AI prompt sees only what the person may see (`studioos/access.py`, `_visible_tickets`).
5. Money in whole paise; corrections and reversals are new rows; two-person rule unchanged.
6. No inline scripts or styles; security headers stay. Database changes only additive (none expected here).
7. Every bug fix starts with a test that fails. Never weaken, skip or delete a test to get green.
8. Plain English in anything a user sees. The pull request says what changed, why, what was tested and what was **not**.

## 2. How chat works today (read before changing it)
- **Entry:** `studioos/main.py` `_chat_turn` (line 1252). Order: attachments → secret refusal (`chat_actions.secret_reply`,
  message never stored) → contact answers (`project_parties.answer_contacts`) → supplier documents
  (`books_chat.supplier_document_draft`) → fixed phrases (`chat_actions.chat_action_reply`) → edits to a pending PO or payment
  (`chat_forms.patch_from_text`) → the AI parser (`providers.extract`, line 327) → either an answer (`chat_converse`), a chat
  action (`chat_actions.run_ai_action`), a parked new type (`new_types.intake`), or a legacy intent drafted with
  `authorize_intent` → `sanitize_ai_data` → `check_proposal_access` → `tickets.add_proposal` → `tickets.validate_item`.
- **The bottleneck:** the AI's reply is checked against `providers.KINDS` (21 intents, `providers.py` line 13 and line 182) and
  the system prompt lists the same 21. Everything else is dropped, although `ALLOWED_FIELDS` in `main.py` accepts 153 kinds and
  `tickets.validate_item` can check all of them.
- **Chat actions:** `chat_actions.ACTIONS` (51 keys). Dispatch in `run_ai_action` (line 859), then
  `chat_actions_finance.dispatch_finance_action` and `chat_actions_ops.dispatch_ops_action`. Many `draft` actions only reply
  with a hint or link (`handle_sales_draft`, most of `chat_actions_ops.py`).
- **Reads by a live AI:** `chat_tool_loop.py` + `chat_lookups.py` (`READ_TOOLS`: projects, project status, budget summary, open
  tasks, documents, records, reports, figures, search). Only enabled for Groq with `openai/gpt-oss-120b`. Streaming tool calls
  are parsed for the OpenAI format only (`provider_stream.py`). Conversation mode (`chat_converse.py`) is off unless
  `STUDIOOS_CHAT_CONVERSATION=true`.
- **Real AI gate:** `STUDIOOS_PROVIDER=demo` and `STUDIOOS_ALLOW_LIVE_AI=false` by default; daily cost cap
  `STUDIOOS_DAILY_USD_CAP`. Privacy masking for outside AI: `studioos/privacy_mask.py`.
- **Helpers to reuse:** `finance_helpers.resolve_project`; `name_match.match` / `match_any` (fuzzy and phonetic names);
  `NameAlias` (Admin-approved other names); `providers.parse_money` / `detect_money`; `chat_forms.parse_date`;
  `chat_ux.build_asks` (tap-to-answer questions); `ontology_context.build_ai_context` (what the AI may see per role).
- **Coverage:** `studioos/chat_coverage.py` labels every route `ready` / `link` / `never`; `tests/test_chat_coverage.py`
  checks labels and roles, **not** that `ready` really works.
- **Tests and sets:** `tests/benchmark_v2_37cases.json` + `python -m tests.run_benchmark_v2 --provider demo`;
  `tests/ai_accuracy/messages_v1.json` and `messages_holdout.json` (`tests/test_v0110_accuracy_set.py`);
  `tests/views_questions/` for report questions.

## 3. The target design
```
person's message
  -> safety first (secret refusal, attachments checked)            [exists]
  -> understand: AI (or offline phrases) returns one or more items:
       {kind, fields, refs}  or  {answer + read tools}               [package 2, 3]
  -> resolve: names -> records the person may see; ask if unclear    [package 2]
  -> check: authorize_intent, sanitize, check_proposal_access,
            validate_item  (exactly what the screen does)            [exists, reused]
  -> draft card(s) with questions for missing details                [exists, generalised]
  -> person corrects by talking, or presses approve on the card      [package 3]
```
**One catalog drives it all** (`studioos/chat_catalog.py`, package 1): for each of the 153 kinds, its area, plain label, fields,
who may propose it, how names resolve, and its mode (`chat`, `screen`, `never`). The AI prompt, the parser check, the dispatcher,
the coverage labels, the scorecard and the tests all read the catalog, so they cannot drift apart.

Example catalog entry (shape only; adjust to what the code needs):
```python
'time_log': {
    'area': 'time', 'label': 'Log time on a task', 'mode': 'chat',
    'fields': {
        'project':  {'type': 'project', 'about': 'Which project', 'required': True},
        'task':     {'type': 'task', 'about': 'Which task on that project', 'required': False},
        'minutes':  {'type': 'integer', 'about': 'Time spent, in minutes', 'required': True},
        'work_date':{'type': 'date', 'about': 'Day the work was done', 'default': 'today'},
        'note':     {'type': 'text', 'about': 'What was done'},
    },
    'roles': None,          # None = read from authorize_intent and the route's permit(...); a test compares
    'said': 'Time entry drafted for {project}. Nothing is saved until it is approved.',
},
```
Field names must be a subset of `ALLOWED_FIELDS[kind]` (a test checks). Field `type` names a resolver (project, task, client,
vendor, party, bill, invoice, quote, account, staff, record_type, record, date, money, integer, text, choice).

## 4. Work packages (in this order; one pull request each)

### P0. Fix: chat shows approval requests people may not see
- **Problem:** `chat_actions_ops.handle_tickets_and_approvals` selects every open ticket for every role. The screen
  (`main.py` `_visible_tickets`, line 2247) shows only their own tickets to anyone but Admin and manager.
- **Do:** test first (a site engineer and an architect each ask "show waiting change requests"; each must see only their own
  ticket, fictional data). Then reuse `_visible_tickets` (move it to a shared module if importing `main` causes a cycle).
- **Also:** `handle_sales_draft` replies "details noted" while nothing is drafted. Change the wording to say plainly it is done
  on the Sales screen, with the link (until P5 makes it a real draft). Search all chat replies for similar wording.
- **Done when:** the new tests pass and fail on the old code; no other test changed.

### P1. Catalog, honest labels and the scorecard (no new abilities)
- Create `studioos/chat_catalog.py` with an entry for **every** key in `ALLOWED_FIELDS`. Modes from `CHAT_GAPS_PLAN.md`
  section 2.4; the 26 kinds that work today are `chat`; kinds waiting for a later package are `chat` with `ready=False`
  (or a `planned` mode) so the scorecard shows them as not done. Confirm what `metadata_summary` does and place it.
- Tests (`tests/test_chat_catalog.py`):
  - every `ALLOWED_FIELDS` kind has exactly one entry, and nothing extra;
  - catalog fields are a subset of `ALLOWED_FIELDS[kind]`;
  - for `chat` kinds, the roles allowed to propose equal `authorize_intent` plus the route's `permit(...)` roles;
  - every chat action with kind `draft` either produces a real draft with complete fictional details, or is relabelled.
- Change `chat_coverage.py` so a route can only be `ready` if its action or kind is really `chat` and ready.
- Scorecard: `python -m tests.chat_scorecard` prints counts by mode and area and the draft-test results; CI prints it;
  a fixture holds the last numbers and the test fails if the number of ready `chat` kinds goes **down**.
- Regenerate the `ONTOLOGY.md` generated blocks (the drift test prints the text).
- **Done when:** the catalog test and scorecard pass; the scorecard shows 26 ready.

### P2. The draft engine (AI picks a kind, the server decides)
- **Prompt:** build the AI's list from the catalog filtered to this person's role and project access (extend
  `ontology_context.build_ai_context`). Keep it small: if the full list is too long for the model's budget, use two steps
  (pick the area, then the kind and fields). Measure prompt size in a test and keep it under a fixed limit you choose and
  write down.
- **Parser:** replace the fixed `providers.KINDS` check with "kind is in this person's catalog". Keep the existing legacy
  intents working through the same path. Keep the offline demo parser's fixed phrases (it cannot learn 153 kinds; that is fine).
- **Resolvers** (`studioos/chat_resolve.py`): one per field type, each only searching records the person may see. Use
  `resolve_project`, `name_match.match_any`, `NameAlias`, exact numbers for bills, invoices and quotes, `parse_money`,
  `parse_date`. Rule: exactly one match → use it and **name it in the card**; none or several → a question with the choices.
  Never create a client, vendor or project as a side effect of resolving.
- **Flow:** item → resolve → `authorize_intent` → `sanitize_ai_data` → `check_proposal_access` → `add_proposal` →
  `validate_item` → missing details become questions (`chat_ux.build_asks`) → card. Several items in one message become
  several items on one ticket.
- **Move the 26 existing kinds** onto the engine with identical results (all current chat tests and the benchmark unchanged).
- **Testing without a real AI:** add a scripted stub provider that returns fixed JSON per message, so every kind can be tested
  offline. Never call a real provider in tests.
- **Must prove (tests):** the AI cannot choose a kind the role may not propose (refused, nothing drafted); a record on a project
  the person cannot see is "not found"; a name matching two records is asked, not guessed; injection text in a record name or
  document is shown as data and never followed; a typed "yes" never approves.

### P3. Talking like a normal assistant
- **Corrections by talking:** generalise `chat_forms.patch_from_text` (today PO and payment only) to every `chat` kind using the
  catalog's fields: "make it 5 hours", "change the vendor to Ravi Electricals" → a revised pending item, re-checked by
  `validate_item`. Approved or rejected items can no longer change.
- **Follow-ups:** keep the last draft and the last records shown in the session's context so "that invoice", "the same
  project", "also add GST" resolve. Context is per session and per person; nothing crosses people.
- **Answers with real figures:** turn on the read tools (`chat_lookups.READ_TOOLS`) for **Groq and Gemini** (decision 6).
  Today only Groq with `openai/gpt-oss-120b` can use them. Add Gemini's function-calling format next to the OpenAI-style
  parsing in `provider_stream.py` / `chat_tool_loop.py`, and allow a tested, fixed list of Groq models. Reads must call the same functions the screens call so numbers match (add tests that compare).
- **One conversation, two jobs:** if the message is a question, answer (with read tools); if it is something that happened,
  draft; if both, do both and say so. If it is neither clear, ask one short question.
- **Done when:** a scripted multi-turn test (fictional) drafts, corrects, adds a second item and approves by card press, and an
  answer test shows the same totals as the screen.

### P4. Site and project work (24 kinds)
`time_log`, `time_edit`, `time_submit`, `time_approve`, `time_reject`, `time_send_back` (managers; decision 1),
`task_estimate`, `work_link`, `work_unlink`, `work_stage`, `work_task_structure`, `work_task_delete`, `work_task_restore`,
`work_transition`, `work_apply_template`, `work_baseline`, `leave_record`, `leave_cancel`, `budget_set`, `budget_retire`,
`budget_ack`, `add_project_party`, `remove_project_party`, `document_categorize`.
Watch: project scope on every item; site engineers may propose task progress but not create tasks (existing rule in
`authorize_intent`); timer start/stop stay as they are.

### P5. Sales (8 kinds)
`sales_quote`, `sales_accept_quote`, `sales_credit_note`, `sales_advance`, `sales_allocate_advance`, `sales_reverse_invoice`,
`sales_reverse_receipt`, `sales_reverse_credit_note`. Replace the `handle_sales_draft` stub. GST accounts and place of supply
come from the sales options, never from the sentence; ask when unclear. Clients resolve by name among contacts the person may
see; never invent one. Reversals need a reason.

### P6. Books, day to day (29 kinds)
Advances and allocations, bill allocation, attach document, bank line and matching (show candidate matches), un-matching,
goods receipt, inventory bill, material issue, petty cash top-up, staff reimbursement, text entry, transfer, vendor credit,
recurring entry, account budget, close period (Admin), and the 11 reversals. List in `CHAT_GAPS_PLAN.md` section 2.4.
Watch: two-person rule, period locks refuse in plain English, every reversal needs a reason, amounts in paise.
Tax IDs and bank details stay on their screens (decision 2): chat never drafts them; it links to the screen.

### P7. Record types, records, links and views (20 kinds), and "start tracking something new"
`metadata_type`, `metadata_type_extend`, `metadata_type_options`, `metadata_relation`, `metadata_record`,
`metadata_record_update`, `metadata_record_delete`, `metadata_edge`, `metadata_edge_remove`, `metadata_view`,
`metadata_report`, `metadata_workflow`, `metadata_calculation`, `metadata_alias`, `metadata_document_issue`,
`metadata_document_withdraw`, `metadata_summary` (if P1 placed it here), `view_create`, `view_change`, `view_rollback`.
- **New information → a type proposal:** today unfamiliar information is parked (`new_types.intake`, `propose_data_type`).
  Connect it: when the person agrees, draft a `metadata_type` from the field types the engine has (`graph_core.PRIMITIVES`),
  reusing existing types and references (project, staff, client, supplier, file) instead of copying them. Then the original
  message becomes the first `metadata_record`.
- Keys reserved for system, finance, audit, ticket and approval stay refused (`universal_engine._key`). Type changes that need
  a preview (`metadata_type_change`, merge, split) stay on the restructure screen.

### P8. Periods, tax, client portal and reversals (9 kinds)
`period_area_lock`, `period_area_reopen`, `legal_hold_place`, `legal_hold_release`, `tax_rule_add`, `tax_rule_retire`
(Admin-only drafts; decision 3), `client_conversation_record`, `client_conversation_add_items` (the portal's "only what a
client may write" test must keep passing), `reverse_saved_ticket` (Admin, with a reason). `party_tax_profile` is screen only
(decision 2).

### P9. Photos and files in chat
Extend `/api/chat/attachment` so a photo can be attached to an existing work issue as a snag-photo draft (today snag photos
are screen only). Bank CSV import stays on the Banking screen (`never`). Check the phone width (390) for the attach flow.

### P10. Screen links and the sweep
Every `screen` kind (36), every export and every settings question answers "This is done on <screen>" with the link, using
`chat_actions.SCREENS`. Final scorecard in `ONTOLOGY.md`. Keep the "every route labelled" and "ready means really works" tests
forever.

### P11. Real-AI readiness (can run alongside P4 to P10)
- Add cases to `tests/ai_accuracy/messages_v1.json` and the hold-out set for each area as it lands (fictional sentences, Indian
  English and Hinglish as people really type, including mixed messages and follow-ups).
- A report script runs **Groq and Gemini** over the sets **only when a person runs it with their own key** (never in CI,
  never by an agent with real keys); it prints accuracy per area and cost per message for both, side by side.
- Add `GEMINI_API_KEY=` and `GEMINI_MODEL=` (empty) to `env.live.example` and `env.test.example` next to the Groq lines.
- Document in `RUNBOOK.md`, in plain words, how Vijay switches real AI on for the **test copy** first, the cost cap, and what
  is sent to the provider (masked).

### P12. Open conversation (general questions and writing help), can run alongside P4 to P10
**Goal:** chat also talks like a normal assistant: general questions, explaining GST or a contract clause in plain words,
drafting a client email or a site note, thinking through a quote or a design choice. It must still feel like the same app:
company data is used only when the person asks for it, and never leaves the company without a clear reason.
- **Two modes, clearly separated.** A message is **talk** (answer, draft text, explain) or **record** (propose a change). Talk
  never creates a draft or a pending item. Record always goes through the draft path from P2. If the message is both, do both
  and say which part is which. If unsure, ask one short question.
- **Switch on, safely.** Conversation mode (`chat_converse.py`, `STUDIOOS_CHAT_CONVERSATION`) is off by default today. Keep it off
  in the example files; the owner turns it on for the test copy first. Add a setting that shows, in plain words, what is sent.
- **Company data only when asked.** General talk sends no project, client or amount data. When the person asks about their own
  business, use the read tools from P3 and the masking in `privacy_mask.py`. Test that a general question sends no company data
  (check the outgoing request in a test with a stub provider).
- **Writing help is text only.** A drafted email or note is shown to the person to copy or send themselves. Chat never sends
  email, WhatsApp or any message on the business's behalf (the only outbound channels are the existing, approved reminder
  actions). Test that no outbound send is triggered by talk.
- **Memory is per person and per session.** Nothing said in one person's chat is visible to another person. Test it.
- **Done when:** a scripted set of fictional general questions gets answers with no company data in the request; a mixed
  message does both parts; a talk-only message creates nothing in the ticket table (test counts rows before and after).

### P13. Feel and speed (ChatGPT-like experience)
- **Streamed answers:** words appear as they arrive (the existing `/api/chat/stream` route); a draft appears as its own card
  as soon as it is ready, not after the whole answer.
- **Compact multi-draft card:** several drafts from one message are shown together, and one press can approve them all, each
  shown with its plain summary. Each draft still has its own review and its own checks; a failure in one never blocks the
  others silently.
- **Phone first:** the whole conversation, the cards and the approve button are checked at 390 px wide, and at 1280 px.
  No horizontal scrolling. Keyboard and screen-reader labels on every button.
- **Clear status:** while the AI is working, a short plain line says what it is doing ("looking up the Kapoor budget"). A
  timeout or provider error says what to do next, in plain words, and that nothing was saved.
- **Measured:** the scorecard from P1 gains two numbers: median time to first word and time to first draft, measured with the
  stub provider in CI and with real providers only when a person runs the P11 report.
- **Done when:** the browser test at both widths passes with no page errors; a multi-draft message shows one card with one
  approve press; a provider timeout shows the plain message and changes nothing.

### P14. Visuals and small tools made in chat (ChatGPT or Claude style, without running AI code)
**Goal:** when someone asks for a chart, a table, a progress board, a checklist or a one-page summary, chat shows it inside
the conversation, and can save it as a view for later. The AI never writes and runs code (no HTML, scripts, styles or
links in what it produces; AGENTS.md forbids inline scripts). It produces a **declarative view**: data only, validated by
StudioOS and drawn by StudioOS's own components.
- **Show now (read only):** "chart my project spend by month" → the AI proposes a view spec (ViewSpec v1, `viewspec_core.py`,
  primitives such as table, chart, metric and progress). The server validates it with `validate_spec` against the person's
  access and the catalog, runs the same read the screen runs, and draws it in the reply with `chart.js`. Nothing is saved.
  Numbers must equal the screen's numbers (test).
- **Save as a view (draft):** "keep this as my weekly view" → a `view_create` draft, approved by a person like any change
  (existing kind; P7 covers the rest). Approved views appear on the screens and can be reopened from chat.
- **Documents for people to read or send:** "make a one-page summary for the Kapoor client" → a document from a template
  (universal document templates or `pdf_designs.py`), shown as a preview with its own copy and download link. Chat never
  sends it. Client-facing documents still go through the portal's rules.
- **Checklists and boards:** a checklist for a site visit is a `task` set or a board view draft, approved before it exists.
- **Limits, stated in plain words in the card:** only the parts StudioOS knows how to draw; anything else is explained, not
  improvised. No code, no embedded web pages, no outside links except the existing approved screen and PDF links.
- **Safety:** a spec that contains script, HTML, a URL or an expression is refused (test with hostile specs). Access is checked
  on every field and every record in a spec, not only the first (test with a second project the person cannot see).
- **Done when:** a fictional chart request returns a rendered chart with the same totals as the screen; a hostile spec is
  refused with nothing shown; a saved view appears after approval and not before; a one-page summary preview opens at 390 px.

## 5. Tests every package adds (fictional data)
- Allowed role drafts it; every other role gets a plain refusal with **no** draft, link or leaked amount.
- A record on a project the person cannot see is not found and not mentioned.
- Missing details are asked; two matching names are asked; nothing is guessed or created as a side effect.
- Nothing is written until the card's approve; period-locked and already-reversed cases refuse in plain English.
- Injection text inside records or documents is shown as data and never followed.
- New scripted-provider cases for each kind; the offline benchmark still passes every case.
- Scorecard numbers go up; the ratchet fixture is updated in the same pull request.

## 6. Vijay's decisions (answered 1 December 2026; do not ask again)
1. **Timesheets: yes.** A manager may prepare approve / reject / send back a timesheet in chat; it still needs the card press.
   `time_approve`, `time_reject` and `time_send_back` are in P4.
2. **Tax IDs and bank details: screen only.** `party_tax_profile` and any bank-account details are mode `screen`; chat gives
   the link. This makes 36 screen-only kinds and 90 chat kinds, with no open decision.
3. **Month close, legal holds and tax rules: yes**, as Admin-only chat drafts (`finance_close_period` in P6; `period_area_*`,
   `legal_hold_*` and `tax_rule_*` in P8).
4. **The screen-only list: agreed** (the 36 in `CHAT_GAPS_PLAN.md` section 2.4, including `party_tax_profile`).
5. **Order: site work first.** Keep P4 before P5 and P6.
6. **AI providers: Groq and Gemini.** Prepare these two for real use; OpenAI and Claude are not a priority (keep them working,
   do not extend them). What this means:
   - Both already understand messages (`providers.extract`: Groq through the OpenAI-style API, Gemini through
     `generateContent`). Gemini's default model is `gemini-2.0-flash`; Groq's is `openai/gpt-oss-120b`.
   - **Read lookups** (`chat_tool_loop.py`) work only for Groq with `openai/gpt-oss-120b`, and tool calls are parsed only in the
     OpenAI format (`provider_stream.py`). P3 must add Gemini's function-calling format and allow the Groq models that support
     tools (test each model you allow; keep a fixed list, never "any model").
   - `GEMINI_API_KEY` and `GEMINI_MODEL` are in `compose.yaml` but missing from `env.live.example` and `env.test.example`;
     add them (empty) next to the Groq lines in P11, with the same plain-English comment.
   - P11 accuracy reports run for Groq and Gemini, side by side, so Vijay can choose per job on cost and accuracy.

## 7. Gotchas (from earlier builders; save yourself time)
- Never run two `pytest` sessions at once; they share one SQLite test database.
- Import `studioos.db` or `studioos.main` before `studioos.chat_actions` or `studioos.sales_routes` (circular import quirk).
- `studioos.db` reads `DATABASE_URL` at import: set it before importing the app in any script, or you write to `data/studioos.db`.
- When you add a route: `python -m tests.api_surface --write` (read the diff), `tests/fixtures/access_read_routes.txt` (CRLF line
  endings; edit in binary mode, keep the order), `tests/test_access_sweep.py` `ABSENT_PARAMETERS` for new `{x_id}` paths.
- The chat screen asks `/api/views/classify` first: a new action phrase must be accepted by `chat_actions.is_action_message`, or
  the screen treats it as a report question.
- A message holding a secret is refused **before** it is stored (chat history is permanent and chained). Keep that order.
- Playwright vs the strict CSP: poll with `page.evaluate`, not string waits. Chromium at `/opt/pw-browsers/chromium`, `--no-sandbox`.
- Frontend route check: build `/api/x/${id}` addresses from a root plus the id.
- Page-script check: `node tests/check_page_scripts_defined.mjs` (needs `npm ci` in `tests/page-script-tools`).
- Ontology drift tests print the exact text to paste; do not hand-edit generated blocks.
- Full suite on PostgreSQL takes 40 to 55 minutes in CI; run the focused tests locally and let CI run the rest.

## 8. Definition of done for each pull request
- [ ] Only this package's scope; own branch; fictional data.
- [ ] Tests from section 5 added; a bug fix starts with a failing test.
- [ ] Catalog, coverage labels and `ONTOLOGY.md` updated; scorecard went up (or stayed the same for P0/P1).
- [ ] Offline benchmark passes; new scripted cases added; accuracy set cases added for new areas.
- [ ] Real browser at 1280 and 390 width for any new card or button; keyboard works; no page errors.
- [ ] Full suite green on SQLite and PostgreSQL 16 in CI; secrets scan and page-script check green.
- [ ] Pull request lists what was **not** tested.
