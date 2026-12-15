# AI Chat V2: plan, decisions and status

> Status: planning plus PR1. Follows `AGENTS.md`: the AI proposes and a person approves, money is whole paise, access is per role and
> per project, chat history is append-only, database changes are additive. This file builds on `CHAT_EVERYTHING_PLAN.md` (route
> coverage), `CHAT_FIRST_PLAN.md` (governed reads and drafts) and `CHAT_PARITY.md` (what chat can do, by tab, from PR #369).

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
7. A paid or capped key for a stronger model, so cost and quality comparisons are real (the first live run used a free tier of
   about 100 requests a day).

## 8. Status
- PR2 (schema v102, five new tables) is committed on the same branch. It needs the owner's yes before merge (it changes `db.py`).
  Database CHECK lists were left out on purpose (a list that grows cannot be changed on an upgraded database); status and kind
  values are checked in code. Tested on SQLite and on a disposable PostgreSQL 16 (upgrade from v101 equals fresh).
- PR1 is committed on `claude/adoring-lamport-8aqki0`; the targeted tests and the 44-case benchmark pass. Not yet run: the full
  suite to completion, PostgreSQL 16, the browser tests.
- No pull request is open for this work.
