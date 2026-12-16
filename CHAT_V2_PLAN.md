# AI Chat V2: plan, decisions and status

> Interactive implementation is in draft PR #374. Follows `AGENTS.md`: the AI proposes and a person approves, money is whole paise, access is per role and
> per project, chat history is append-only, database changes are additive. This file builds on `CHAT_EVERYTHING_PLAN.md` (route
> coverage), `CHAT_FIRST_PLAN.md` (governed reads and drafts) and `CHAT_PARITY.md` (what chat can do, by tab, from PR #369).

## Interactive implementation in PR #374

The existing turn, worker, approval ticket and usage services come from #370–372. The V2 switch controls
the history rail, context inspector and permission-filtered action search. Search inserts editable text or
opens a registered screen. It does not execute a draft or a posting. V2 ticket items send the displayed version
when a person edits fields. Ticket validation, the edit and the new version share a transaction.
The ticket screen handles approval. Leave the separate chat approval switch off during evaluation.

The project, statement and procedure readers produce server-checked tables. If source recording fails, the
turn must fail before unprotected prose is committed. Reopening a turn rechecks permissions. An expired event
log resolves through the exact reply ID in authorized history. Stop waits for the terminal status.

The pilot still requires independent sign-off on workflow coverage, live-provider results, device recovery,
and role and amount parity. Reconcile the overlapping #369 work before using its workflow inventory.
The browser checks in tests/check_agent_chat_metering_mobile.py cover widths 360, 390, 820 and 1280.
Run node --test tests/chat_turn_resume.test.mjs for the replay cases. Keep the rollout disabled until the
full acceptance evidence is available.

## Coverage PR inventory

PR B starts from `6f0e58405a3575563df143f689043b4542c1887f`. Use the shared acceptance round for A and B. Keep feature gates and human approval in place.

| Area | Reuse on main | Remaining scope |
|---|---|---|
| Workflows | Existing task, project, People, finance, SOP and review tools | Ask Studio now reads Books receivable and payable ageing totals through the screen report engine with an explicit company scope. Verify screen parity by role, then fill measured gaps and test dependent work. Recheck #369 for overlap before touching leave or provider handling. |
| Knowledge | Approved SOP lookup, revision checks and attachment intake | Approved SOP search now ranks exact codes and searches approved responsibility and other text fields. Scoped studio, Design, Site and Accounts preferences use the existing audited admin settings. Guidance revisions can be previewed and restored through admin settings history. V2 also retrieves approved document excerpts with source links and checks current access and content when a reply is reopened. Page-level extraction and retrieval measurement remain open. |
| Voice and multilingual | Existing transcription endpoint, language selector and browser dictation | Server recording now supports cancellation and a separate editable preview. Verify phone microphones, browser dictation and mixed-language understanding in acceptance. |
| Owner controls and proactive work | Usage ledger, turn worker, scheduled rhythm and chat alerts | The owner-only approved-leave deadline preview is read-only and off by default. Site blocker previews also remain off by default and use the latest saved report and open task dependencies. The owner can pause either preview through the audited Chat settings. Neither preview participates in external alert delivery. The owner usage panel now reports metered turn outcomes and reported spend per completed turn. Remaining triggers, deduplication, and automation run controls are open. |
| Release | Existing V2 gates and ticket approvals | Combined acceptance, rollback drill and a separate release decision. |

### Advanced project and task coverage

Ask Studio reads milestones, drawing revision status, RFIs and BOQ progress from the same Work hub readers.
It asks which project before fetching a register. Access changes hide old protected replies.
The summary omits attachment URLs and BOQ rates. Work hub edits still belong on the normal screen;
these particular Work hub write routes currently commit directly and are not exposed as AI tools.

Ask Studio can propose reassignment of two to five selected open tasks from one project to one person on
the existing task form. The resulting ticket uses the normal before/after review. A missing, closed or foreign
task prevents the entire draft. No task or collaborator changes before approval, and a stale record is handled
by the existing ticket conflict check. Capacity-based recommendations and larger/dependent workflows
are separate coverage items, not counted as complete here.

### Scheduled owner briefing

The existing scheduler can prepare one in-app marker per day for a configured active Admin reviewer. It is
off at the server and paused in Settings by default, and also requires interactive V2. Retry can only prepare
the same daily marker, with no provider, messages, or business writes. The owner’s current My Work brief is
built on read, so no protected record text is persisted in the marker. The normal Today/My Work and Daily
Rhythm features stay unchanged.

### Workload and financial reporting

Project capacity compares task-form members using the Work hub overload flag, overdue tasks and open tasks.
This is a current snapshot for reviewers, not automatic assignment or a prediction of spare hours.
Books performance reads one calendar month of company budget variance or one project's recorded profitability.
Only the selected project's rows are returned. Missing costs are not imputed. The card is not a forecast.

### Distribution proposals

Owners and managers may request a split of two to five open project tasks across named members.
Use Work hub overload flags, open counts and overdue counts. Suggestions are not a schedule or an hours forecast.
A failed validation stages no part of the split. The existing ticket review remains mandatory.

## 1. Goal
One assistant across Projects, My Work, Site, SOPs and Books. It answers and writes naturally, uses StudioOS records when the
answer depends on them, and prepares changes for review in the same conversation. It survives a dropped phone connection, keeps
the accounting companies apart, and lets a person change topic without losing a draft.

Estimate: 14 weeks or more with one engineer (10 is the best case). It is an evolution of the agent chat that already exists
(`agent_chat`, `agent_loop`, `agent_tools`, `agent_drafts`), not a rebuild.

## 2. What the repository check found (15 Dec 2026)
| Area | Today | Gap for V2 |
| --- | --- | --- |
| Coordinator | Tool-calling agent exists, off by default (`STUDIOOS_AGENT_CHAT`, `STUDIOOS_AGENT_DRAFTS`). No write tool. | Harden, do not replace. |
| Reply delivery | One live connection (SSE). A dropped connection ends the turn. No turn id, no resume, no worker. A retried send repeats the message and the model cost. | New: stored turns, ordered events, replay, a worker. |
| Drafts | A draft is an approval-ticket item. No version, no expiry. One ticket per chat session. | New: draft id, version, expiry, diff. |
| Approval check | `review_fingerprint` blocks a stale approval, but a caller may leave it out. | Make it required for AI drafts. |
| Posting | Locks, second-person rule and revalidation exist. Payments, advances and stock moves have idempotency keys. Expenses and bills are protected by unique database rules. No posting-receipt record. | A receipt reader, built from existing records. |
| Accounting company | Drafts use the project's company. A report asks "Which company?". | One rule for all tools (PR1). |
| AI spend | Separate SQLite file. One studio-wide daily USD limit. No per-user limit. | Per-user and per-turn limits. |
| Old replies | Blocks, figures and cards are hidden when access shrinks. Plain agent text is not. | Record what each reply read, and hide it when access is lost. |
| SOPs | Exist as a record pack with status (Draft, In review, Approved, Retired) and revisions. Access by role only. Nothing makes Approved the only readable status. | Decide the SOP source before the SOP pilot flow. |
| Tests | 44-case benchmark. No case for two companies, replay, access loss during a run, concurrency or per-user limits. | Add them (section 6). |

## 3. Design decisions (reviewed by the architect pass)
1. **Turns and worker.** Stored in the main database, run by worker threads in the app (the app already runs one scheduler thread
   with a lease row). The same code can later run as its own compose service with no schema change.
   - Tables `ai_turns` (one per request; `UNIQUE(user_id, client_request_id)` so a retried send returns the same turn) and
     `ai_turn_events` (ordered by `seq`; not part of the hash chain).
   - Claiming: `FOR UPDATE SKIP LOCKED` on PostgreSQL, `BEGIN IMMEDIATE` on SQLite. One running turn per session.
   - A turn is finished in one transaction: draft, reply and status together. A worker that dies mid-turn leaves no draft.
     One retry, then "interrupted, try again".
   - Replay re-checks the person's current access. If it changed, protected events are withheld and the person is told.
   - Disconnecting no longer cancels a turn. Only the cancel button does.
   - Event retention: **7 days for finished turns** (a transport buffer, not history). Needs the owner's yes (section 7).
2. **AI spend ledger.** Keep the separate SQLite file (a reservation must survive a rolled-back business change). Add `user_id`,
   `turn_id`, `purpose`, `attempt`. Three limits in one transaction: studio daily, per user daily, per turn. Unit is US dollars;
   tokens are recorded for reports. Live rows keep `raw_output` empty (add a test). Chat calls without a billing context fail closed.
3. **Old replies and access.** New `chat_message_sources` records which project, finance area or SOP a reply read. A reply is
   shown only while every source is still visible. Replies with no record show only while the session scope matches. The hash chain
   is never edited.
4. **Drafts.** New `ai_drafts` (`UNIQUE(turn_id, op_index)`: one draft per operation; also holds `approved_version` and the
   posting `result` a retry returns) and `ai_draft_versions` (payload and fingerprint per version). Editing needs `expected_version` and returns a diff. Approval names the reviewed version and maps to
   the existing fingerprint check. Draft ids may sit on the session's one ticket.
5. **Accounting company.** One resolver (`studioos/entity_resolution.py`, done in PR1): explicit choice, then the project's company,
   then the only company, otherwise `AMBIGUOUS_ENTITY` with the choices. A choice outside the person's companies is refused, never
   guessed. An earlier chat mention alone never selects a company.
6. **Tool steps.** Default six per turn, eight for defined workflows, **with one round always reserved for the proposal** (PR #369
   found that without it a model asks for a form on its last round and then cannot propose, which breaks or claims a draft that
   does not exist).
7. **Model tiers.** A card click goes straight to the reader. A cheaper model for classification and formatting only where the
   benchmark shows it holds. The stronger model for synthesis.
8. **One application action per workflow.** The form, the chat tool and later scheduled or event-driven runs all call the same
   application action for a workflow (for example "create an expense"). The rules live in that action and in the approved-ticket
   commit it ends in: the required project, the permission check, the period lock, the two-person rule, the audit entry. They apply
   however the entry was made. A chat tool may only choose the action and fill its inputs; it never repeats a rule of its own.
   Because the rules are not in the prompt or the model, the model can be swapped without rebuilding any workflow. New tools
   import the shared request models and checks (`form_field_defs.py`, `roles.py` and the routes' own models) and never retype them.

## 4. Build order
| PR | Content | Protected files? | Review |
| --- | --- | --- | --- |
| **1 (done)** | Company resolver, stable draft source id, longer chat view ids | No | Done |
| 2 | Migrations: `ai_turns`, `ai_turn_events`, `ai_drafts`, `ai_draft_versions`, `chat_message_sources` (upgraded database equals fresh) | **Yes** (`db.py`) | Owner yes plus architect pass |
| 3 | Spend ledger: per-user and per-turn limits, billing context | Column definitions: owner yes | Architect pass |
| 4 | Turn API, worker, replay, cancel | `main.py`, no | Architect pass |
| 5 | Draft store, edit with diff, version-bound approval, receipt reader | Touches tickets: owner yes | Architect pass |
| 6 | Reply sources and the access check on history and model context | `main.py`, no | Architect pass |
| 7 | `chat.js`: remember request id and last event number, reconnect, strict CSP kept | No | Normal |
| 8 | The four pilot flows (explain a delay, cite an SOP, show a client balance, prepare an expense draft) | No | Normal |
| later | Projects and site, Books breadth, knowledge and longer sessions, rollout, retire old matchers, then scheduled and event-driven work | | |

PR #369 (`claude/chat-parity-r1`) changes the agent loop, `agent_chat.py`, `main.py` and `chat_structured_drafts.py`. A trial
merge with PR1 is clean. **PR #369 should merge before PR4**; after that the later PRs update from `main`.

## 5. Parity list and route labels
- `CHAT_PARITY.md` is the parity list. Use it instead of a new checklist.
- **Fix the route labels first.** `chat_coverage.py` marks quotes, invoices, credit notes, advances, transfers and journals as
  `unsupported` although the agent drafts them. The retirement gate must not use those labels until they are corrected.
- Add a test that the number of draft tools per role matches the list: admin 18, manager 15, accounts 12, architect 4,
  site engineer 3, viewer 0.
- Still missing in chat (screen only): approve or reject a ticket, cost or payment; approve leave; BOQ, drawings, RFIs and
  milestones; bank-line categorising; chart-of-accounts changes; portal setup; intake. Payroll has no screen to mirror.

## 6. Release gates (added to the existing benchmark, role matrix, database suites and browser checks)
- **Phone, 360 and 390 px:** drop the connection mid-answer, background the tab, send twice, reconnect after a draft is ready.
  Events come back in order and there is exactly one draft.
- **Access:** remove project, company or SOP access during and after a run. Hidden from history, summaries, cards, exports,
  replay and the next model request. Check each role in `ROLE_MATRIX.md`.
- **Draft claims:** a message may say a draft is ready only when a draft id exists in that turn.
- **Stale books:** post a partial receipt on the Books screen after the chat prepared a draft. Approving the old draft fails
  clearly. Retrying a successful posting returns the original result.
- **Two companies:** missing, ambiguous and unauthorised company choices. Figures match Books to the paisa.
- **Spend and steps:** exhaust the step cap and the daily limits. The next call is blocked, partial results are shown, and logs
  hold metadata only. Debug traces are owner-only and expire after 7 to 14 days.
- **Providers:** run the benchmark on each supported provider, not only one. A model that answers "tool choice none" with a
  failure counts as a failure.
- **Same action as the form:** for every priority workflow, a test sends one input through the form route and through the chat
  tool and asserts the same outcome: the same accept or reject, the same plain-English reason, the same flags, the same audit entry
  and the same ticket item. Include the failing cases (no project, no permission, locked period, second-person rule). A new chat
  tool without this test does not count as covered in `CHAT_PARITY.md`.
- **Model upgrade:** a new model never becomes the default until the checklist in section 8 is complete.
- **Human approval:** interactive, scheduled and event-triggered runs only prepare drafts; every business change goes through the
  approved ticket path.
- **Upgrade and rollback:** upgraded database equals fresh; SQLite and PostgreSQL 16 green; turning the V2 switch off keeps
  tickets and lets people recover completed V2 results.

## 7. Needs the owner (Vijay)
1. Delete turn events 7 days after a turn finishes (the chat history itself is never deleted).
2. Approve the new tables and the spend-ledger columns before PR2 and PR3 (protected files).
3. Make the review fingerprint **required** when approving an AI draft (stricter than today).
4. Whether chat may ever approve or reject (today it only proposes, by design).
5. Whether accounts staff may draft a supplier or client in chat, as they can on the Books screen.
6. Settings, users and approval limits stay link-only unless changed in a separate pull request.
7. Whether real studio cases may be added to the example set after you anonymise them (section 8). Until you decide, only invented
   cases are used (AGENTS.md: no real data in the repository).
8. A paid or capped key for a stronger model, so cost and quality comparisons are real (the first live run used a free tier of
   about 100 requests a day).

## 8. Changing the AI model (keep the workflows, test the model)
The model is a part that can be replaced. Nothing about a workflow lives in it (principle 8), so a switch is a test, not a rebuild.

**The studio example set.** A small, fixed set of cases that look like the studio's real work, each with its expected outcome
(which draft, which fields, which question to ask, what must be refused). It is the existing 44-case benchmark plus cases for the
priority workflows in `CHAT_PARITY.md`. **Every case is invented**: made-up people, vendors, projects and amounts that keep the
shape of real ones (a vendor payment written in Hindi, a GST expense, a partial client receipt, a similarly named supplier, a
request the person has no right to make). Real records, real names and real amounts stay out of the repository. If you want real
cases used, you choose which ones, anonymise them, and approve them first (decision 7 in section 7).

**Before a new model becomes the default:**
1. Add the model's price and name to `PROVIDERS` and the server price list (the price must be set for the exact model, or the call
   is refused).
2. Run the example set on the new model and on the current one, with the same settings, and keep both reports.
3. Pass the hard cases with no exceptions: nothing is written before approval, no draft is claimed without a draft id, refusals
   hold, access and company rules hold, and a failed tool call is reported plainly.
4. Compare, on the same cases: how many are completed, unnecessary questions, wrong fields, time per answer and cost per completed
   workflow. A person reads every case the new model fails that the current one passes.
5. Run the form-versus-chat parity tests (they do not depend on the model; they must stay green).
6. Try it first for the owner, then one team, with the old model one setting away.
7. The owner decides, with the two reports in front of them. Keep the old model's setting and price until the new one has run a
   full month without trouble.

## 9. Status
- PR2 (schema v102, five new tables) is committed on the same branch. It needs the owner's yes before merge (it changes `db.py`).
  Database CHECK lists were left out on purpose (a list that grows cannot be changed on an upgraded database); status and kind
  values are checked in code. Tested on SQLite and on a disposable PostgreSQL 16 (upgrade from v101 equals fresh).
- PR1 is committed on `claude/adoring-lamport-8aqki0`; the targeted tests and the 44-case benchmark pass. Not yet run: the full
  suite to completion, PostgreSQL 16, the browser tests.
- PR #370 (steps 1 and 2) and PR #371 (step 3: spending limits) are open and not merged.
- The principle in section 3 (item 8), the parity gate in section 6 and the model-upgrade checklist (section 8) are written but not
  yet built: the parity tests and the extra example cases come with the workflow steps.

### Disable and recover Ask Studio without replaying an action

Keep legacy chat available for new requests. Do not run this procedure against production without release approval.

1. Before a planned disable, stop admitting new pilot traffic, let admitted V2 turns finish with the current worker, and confirm that no turns are queued or running. Record the pilot settings and commit. Do not purge turns, tickets, or message history.
2. In the isolated rollback drill, disable V2 before reloading a tab that is following a fictional turn. Check that the user is directed to Chat history or Tickets and the browser does not resend the pending request through legacy chat. Confirm separately that a new unrelated request can still use legacy chat.
3. Open the same conversation from regular Chat history and the proposal from the regular Tickets screen. Verify current access on a second account and after a permission change. Pending proposals are not counted as applied changes.
4. Re-enable V2 in the same isolated environment and reload the original tab. Verify that resume retains the original request ID. Confirm one final reply, one approved ticket, and one domain record after an approval retry. If the worker interrupted the turn, inspect history and Tickets before choosing to make a new request.
5. Record both phone widths and the physical-device result separately from CI. Leave proactive delivery off. Any missing history, unaccounted turn, or duplicate proposal blocks release.


### PR B — attachment recovery and approved passages

- Retry a failed attachment handoff with the retained File in the same account, conversation and project. Check the intake ID is reused. A reselected file or reload is not covered by this in-memory safeguard. Check Inbox and Tickets before uploading again.
- Search two approved fictional documents and compare by their returned IDs. Verify extracted line references; page labels require retained page boundaries. Revoke one document and repeat: expect no comparison or excerpts. This is keyword retrieval, not semantic indexing.
- Release remains gated. These checks do not demonstrate background delivery or physical-device acceptance.

### PR B · In-app automation recovery pilot (disabled)

Do not enable before interactive sign-off. This is a separate gate from the owner-only briefing.
For an authorized isolated drill only, enable V2 and STUDIOOS_CHAT_AUTOMATIONS, then configure the active
Admin reviewer and one pilot recipient per briefing in All settings → Chat. Set the Books company explicitly.
Site and leave also require their existing preview switches. When the new server gate is present, these
two alerts run through the reviewer-scoped scheduler rather than the legacy on-open preview.

- Resume one workflow at a time in AI settings. Staff, site and Books use the configured studio hour;
  site blockers, leave and unlinked uploads are polled in 15-minute windows on scheduler ticks. This is
  not a real-time push service. Only the configured reviewer can run a check manually.
- Recheck the same window twice. Expect one opaque card marker per recipient, date, workflow version,
  scope and event snapshot. The history can show multiple attempts. No text is saved in marker or job history.
- Fail a reader, then retry in AI settings. Pause, change reviewer, revoke access, cancel leave or link the
  upload to a ticket and reopen Ask Studio. The old card must disappear. A changed event waits for a fresh scan.
- Recovery shows the uploader their own unlinked image/PDF IDs. Open Inbox and review the original source.
  It does not assume every upload is a bill, call a model, send notifications or create a second ticket.
  Bill extraction and approval remain on the existing attachment and Inbox paths.
- Roll back by pausing each job. Pause both legacy preview settings before removing the automation server
  gate to avoid reverting to legacy on-open alerts. Keep all historical markers and ticket records.
