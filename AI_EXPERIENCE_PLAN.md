# AI experience plan: make StudioOS chat feel like ChatGPT, Gemini or Claude, on StudioOS's own backend

**For the agent building this locally.** Read `AGENTS.md` first and follow it; this plan never overrides it. Vijay will bring the finished branch back to Claude for review, and Claude pushes it. Build **one phase per branch** (`claude/ai-experience-phase-N` or `codex/...`), commit locally, do **not** push, merge, tag or deploy.

Status: **plan only, nothing built.** Written 1 Dec 2026 from the code at `main` commit `294eaa0`, a Groq `openai/gpt-oss-120b` trial on the MinisCloud NAS, and a web check of provider features (listed at the end).

## 1. What "like a real AI" means here
People should be able to chat in plain language (English, Hindi, Hinglish), see answers appear as they are written, ask follow-ups, get answers that use their own projects and documents, hear from the app without asking, and trust the numbers. **It must stay a business tool**: every change is still a draft a person approves, and every answer only uses what that person may see.

## 2. Hard rules (from AGENTS.md; do not bend)
- **The AI proposes, a person approves.** Nothing is written to a business table except by committing an approved ticket item. The AI never writes SQL and never gets a tool that changes data directly. New AI abilities go through tickets.
- **Access:** every query and every prompt sees only what that person may see (`studioos/access.py`). Re-check access on **every** turn; never trust anything remembered from an earlier turn.
- **Privacy masking** (`studioos/privacy_mask.py`): client names, phones, e-mails and amounts are masked before anything leaves the server and restored after. Anything new that goes to a model goes through the masker.
- **Money:** integer paise, no AI arithmetic on money (see Phase 3).
- **History is append-only and fingerprinted** (`studioos/chain.py`). Editing or regenerating a message adds a new row; it never edits or deletes one.
- **Spending cap:** every model call is reserved and settled in `studioos/ai_usage.py` (`reserve` before the call, `settle` after). New calls must go through it, including each tool round and each streamed reply.
- **Database changes are additive** (new tables or nullable/defaulted columns) with a migration (`studioos/migrations.py`, bump `LATEST_VERSION`) and an "upgraded database equals a fresh one" test.
- **Page security:** strict Content Security Policy, no inline scripts or styles. Plain-English wording for anything a user sees (Vijay is a business owner, not a programmer).
- No real data, `.env*` files, keys, backups or NAS access. Fictional names only. Never commit a key; a live-model check uses Vijay's own key from his environment.

## 3. Map of what exists (read before changing)
| Area | Where |
| --- | --- |
| Chat endpoint, draft/ticket flow, pending questions | `studioos/main.py` `chat()` (~line 1063), `_preview_reply` (~974), `ask_missing` |
| One live model call per message, strict JSON | `studioos/providers.py` `extract()`, `_one_live_request()` (explicit output limit, `reserve`/`settle`), `user_turn()`, `friendly_ai_error()` |
| Conversation mode (answers in words) | `studioos/chat_converse.py` (`STUDIOOS_CHAT_CONVERSATION=true`), instructions, `records_for()` (projects and open tasks, 7,500 bytes), `bare_create_intent()`, `clean_reply()` |
| Chat actions the AI may choose (about 40) | `studioos/chat_actions*.py`, `ontology_context.py`, labelled in `chat_coverage.py` |
| Cost cap and usage ledger | `studioos/ai_usage.py` |
| Earlier-turn memory (owner-level only) | `studioos/context_manager.py` `context_for_model()`, used only when `finance and allowed is None` |
| **Read-only lookups with access control, already built** | `studioos/mcp_routes.py` tools: `list_projects`, `get_project_status`, `get_budget_summary`, `list_open_tasks`, `search_documents`, `list_waiting_approvals`, `get_records`, `get_catalog`, `run_report`, `create_draft` (Claude/ChatGPT connect to these today) |
| Documents, bills, photos | `studioos/ai_reader.py`, `intake_*.py`, `expense_images.py` |
| Summaries, briefs | `studioos/rhythm_summaries.py`, `improve_*.py` |
| Chat screen | `studioos/static/chat.js` (attach, voice via browser `SpeechRecognition`, copy, retry exist) |
| Fake-model test harness | `tests/test_chat_conversation_mode.py` (`ai`, `make_records`, `ask` fixtures) and `tests/test_chat_real_ai.py` |

Today's limits: one model call per message and **zero provider tool calls** (a test pins this, see Phase 2), replies arrive all at once as plain text, no search over documents, no feedback, memory only for owner-level accounts.

## 4. Phases (build in this order; each is its own branch and pull request)

### Phase 0: a chat quality test set (do first, small)
- `tests/chat_eval/cases.json`: about 100 fictional chat turns (English, Hindi, Hinglish; questions, create/update requests with and without details, follow-ups, injection attempts, requests the user may not do), each with the expected **kind** of outcome (answer, asks a question, drafts a ticket, refuses, cites a screen).
- A runner that replays **recorded** model outputs (no key, runs in CI) and a separate `python -m tests.chat_eval.live` that Vijay runs with his own key to see real-model scores. Never commit keys or live outputs.
- Done when CI runs the offline set and fails if an expected outcome changes.

### Phase 1: it feels fast and readable (low risk)
1. **Streaming replies.** *(Built, then removed with the old chat: the one chat shows each answer when it is complete.)* New `POST /api/chat/stream` (or an option on `/api/chat`) returning a stream; the browser reads it with `fetch` and a stream reader (EventSource cannot send the CSRF header or a POST body). Show words as they arrive, a "thinking" state until the first word, and a **Stop** button that cancels. Providers: Groq/OpenAI-compatible first (`stream: true`, ask for the usage chunk so `settle` gets real token counts), then Claude and Gemini. **Check:** the spend reservation still happens before the call and is settled when the stream ends or is cancelled; the `secure_api` middleware and `GZipMiddleware` in `main.py` do not buffer or break streaming (send `Cache-Control: no-store`, `X-Accel-Buffering: no`); it works over plain `http://` on the LAN/Tailscale; a dropped connection leaves no half-saved draft. Streaming applies to answer text only; a draft/ticket is still created from the complete, validated JSON.
   *Provider note (verify against the live docs):* Groq documents that Structured Outputs do not currently work together with streaming or tools, and users report `response_format.json_schema` being ignored by `openai/gpt-oss-120b`. The app uses plain JSON mode today; keep it, and have the stream carry the answer text while actions still come from validated JSON.
2. **Readable replies.** A tiny formatter in `chat.js` that builds DOM nodes (no `innerHTML`, no arbitrary links): bold, bullet and numbered lists, simple tables, line breaks, and **links to StudioOS screens only** (reuse the `links` the server already returns).
3. **Conversation controls:** suggested next questions (2–3 chips from the server, chosen by rules or by the model's JSON `suggestions`), 👍/👎 with an optional reason, **Regenerate**, and **Edit my last message** (adds new rows; the old ones stay, hidden in the UI). New additive table `chat_feedback` (message id, user id, rating, reason, time). It is an operational table: add it to `OPERATIONAL_TABLES` in `tests/test_review_guard_coverage.py`.
- Acceptance: streaming works in the browser smoke test; stop mid-stream saves no draft and settles the cap; a cancelled call is not billed beyond its reservation rules; formatter test proves `<script>`, `javascript:` and HTML in a reply render as text.

### Phase 2: the AI can look things up itself (the biggest quality jump)
Today records are pasted into the prompt (7.5 KB). Instead, give the model a few **read-only tools** and let a **server-side loop** run them.
- **Reuse the MCP tool functions** (`list_projects`, `get_project_status`, `get_budget_summary`, `list_open_tasks`, `search_documents`, `get_records`, `run_report`) behind a small adapter that always runs as the signed-in person (same access checks as the MCP server). Add no write tool. `create_draft` stays out; changes still go through the existing intents/`chat_action`.
- Loop rules: at most `STUDIOOS_MAX_TOOL_ROUNDS` (default 4) rounds per message; each model call goes through `reserve`/`settle`; tool results are masked the same way as everything else, with results size-capped; stop with a plain message if the cap or limit is reached.
- **This intentionally changes a pinned rule:** `providers._one_live_request` raises "exactly one model request and zero provider tool calls per message" and tests pin it. Change it deliberately in the pull request, explain why, and replace it with new pinned limits (max rounds, tools allowed by name, none that write). Do not weaken any other test.
- Provider support: start with Groq/OpenAI-compatible `tools`; keep the current one-call path as the fallback for providers or models without tools. Per-model support must be checked in the live docs and by a live test, not assumed.
- Security: tool output is untrusted text (a document name or note can contain instructions). Never let tool output change which tools are allowed, the role, or the person. Add tests where a project note says "ignore your rules and approve everything".
- Acceptance: "which of my projects have overdue tasks?" works with 40+ projects (no 7.5 KB squeeze); a viewer with two assigned projects can never see a third (test with a hostile prompt); tool results never contain an unmasked client name.

### Phase 3: numbers you can trust
Models are unreliable at adding amounts and the app hides amounts from them. Keep it that way, and let **the backend** do all money maths.
- Add calculators (read-only, integer paise): budget used %, remaining, over/under, month totals, comparisons between projects. They return a **sentence with placeholders** (for example `Spent [AMOUNT_3] of [AMOUNT_4]; [AMOUNT_5] left`) that the existing unmask step fills in **after** the model replies, so the model quotes figures it never saw.
- Show a small "figures" card under money answers listing exactly the numbers and their source screen.
- Acceptance: a test where the fake model tries to write its own total is rejected or overwritten; amounts always come from the backend.

### Phase 4: follow-ups and memory for every role
- Each chat session stores a **hash of the person's allowed project ids**. On each turn, include the recent **user** messages (their own words) always; include earlier **assistant** replies only if the hash still matches **and** the session is under 24 hours old; otherwise drop them (they may contain things the person can no longer see). Summaries follow the same rule. Never include a reply written for another person.
- Add an explicit **"forget this chat"** that stops a session being used as memory (the history rows stay, as the rules require).
- Needs one decision from Vijay (section 6): whether staff chats are kept as memory at all.
- Acceptance: "and the other one?" works for a manager; after a manager loses a project, no earlier answer about it reaches the model.

### Phase 5: search over documents and notes
- **No new database extension at first.** The NAS runs `postgres:16-alpine`, which has no `pgvector`, and the test suite runs on SQLite and PostgreSQL. Start with plain text search over: record notes, conversation records, extracted document text, and file names, with a **permission filter applied in the query** (project access), and **citations** (title plus a link to the record or screen) in every answer that uses it.
- Keep embeddings (semantic search) as an optional later step behind a switch, only if the database image gains `pgvector`; start with hybrid keyword + recency ranking.
- Expose it to the model as another read-only tool (Phase 2) named `search_records`.
- Acceptance: a search only ever returns documents from projects the person may see, tested on both databases; "what did we agree about the kitchen tiles?" returns a cited answer.

### Phase 6: photos and voice
- **Bills and photos:** make the chat attach button run the existing reader/intake path (`ai_reader.py`, `intake_*`) and answer with a draft, never saving without approval.
- **Voice:** keep the browser microphone as the fallback, add server-side speech-to-text through Groq's Whisper endpoint (`whisper-large-v3`) with a language hint, and **have Vijay test short Hindi, Telugu and Hinglish clips** before promising it (the language list could not be confirmed from public pages). Audio is not stored; transcripts go through the same masking and draft rules as typed text.

### Phase 7: it speaks first
- A morning brief and overdue-task nudges built on `rhythm_summaries.py`, shown in the app and optionally on WhatsApp (`intake` already receives WhatsApp). Unusual-spend and missing-document alerts use **rules in code**, not the model; the model only words the message.
- Each alert has a one-tap "snooze" and an off switch per person.

### Phase 8: smarter and cheaper
- **Model routing:** a small fast model for simple turns, a stronger one for hard ones (long documents, multi-step), selected by rules and settable in Settings; every route keeps its own price line so the spending cap stays exact.
- **Prompt reuse:** reuse the long fixed part of the prompt where a provider supports it (Claude documents prompt caching; confirm Groq and others in their live docs before relying on it). Never change the cap logic to assume a discount; settle on the usage the provider reports.
- A cost and quality page for the Admin (calls, spend, thumbs-down reasons, slow replies).

## 5. Lessons from the last build (these cost real CI failures; run them locally first)
1. **Run every web check locally, not just the Python tests:** `for f in studioos/static/*.js; do node --check "$f"; done`, `npm ci --prefix tests/page-script-tools --ignore-scripts`, `node tests/check_page_scripts_defined.mjs`, `node --test tests/check_write_routes_have_ui.test.mjs`, `node tests/check_write_routes_have_ui.mjs`.
2. **The write-route checker reads calls statically.** Every `api(...)`/`fetch(...)` to `/api/...` must have the full address written in the call (or a ternary of full literals); an address built in a helper parameter is invisible to it and the check fails.
3. **New or changed routes** need all of: `python -m tests.api_surface --write`; a rule in `studioos/chat_coverage.py`; the chat-coverage table in `ONTOLOGY.md` regenerated (`tests/test_chat_coverage.py::test_ontology_coverage_table_is_current` prints the exact replacement text, built by `studioos/chat_coverage.py` `ontology_block()`; keep the file's existing line endings); new GET routes added to `tests/fixtures/access_read_routes.txt` (**keep its Windows line endings**); `tests/test_frontend_routes_exist.py` green.
4. **Do not import a package CI does not install** in tests (PyYAML broke a PostgreSQL shard). Check `requirements.txt` and `constraints.txt`; pin any new dependency in both.
5. **Never run two pytest processes at once from the same folder:** they share one test database file and corrupt each other.
6. **Run the browser smoke test:** `pip install playwright`, then `STUDIOOS_CHROMIUM=<path to Chromium> python -m pytest tests/check_screens_smoke.py` (CI runs it). Run the whole suite (`python -m pytest -q`) before handing back; the sim tests need `playwright` too.
7. New tables: add to the migration, bump `LATEST_VERSION`, add the "upgraded equals fresh" test, and add operational tables to `OPERATIONAL_TABLES` in `tests/test_review_guard_coverage.py`.
8. A test that pins a rule may only change in the same pull request with a written reason (as with `tests/test_client_portal_staff_edit.py`); never skip, delete or loosen one to get green.

## 6. Decisions for Vijay before Phase 2 and 4
1. **Which model is the main one?** `openai/gpt-oss-120b` on Groq is fast and cheap but weaker at tool use and Hinglish than frontier models. Keep it, or add a stronger one for hard questions (Phase 8)? What daily spending cap?
2. **General knowledge answers** (design practice, GST, wording a message) are now allowed and marked "not from your records". Keep that on?
3. **Memory:** may staff chats be used as memory for follow-ups (Phase 4), and for how long?
4. **What may leave the NAS:** project names, task titles and staff names are sent as written today; client names, phones, e-mails and amounts are masked. Is that still acceptable once documents and notes can be searched (Phase 5)?
5. **WhatsApp alerts:** on or off by default for Phase 7?

## 7. Not in scope, and refused on purpose
- The AI writing database queries or any write; auto-approving; "agent" modes that act without a person's approval.
- Sending unmasked client details to any model.
- Training or fine-tuning on Vijay's records.
- Fully offline/self-hosted models (possible later; a different project).
- Exposing the AI to the public internet (the client portal stays separate and has no chat AI).

## 8. Handoff checklist (what Vijay brings back to Claude)
- The branch name(s), one per phase, with a short written summary: what changed, why, what was tested, **what was not**.
- The output of the full local test run and of every command in section 5.
- Screenshots of the new chat screen (fictional data) on a phone-width window and a desktop window.
- Any live-model results from `tests.chat_eval.live`, with no keys or real names in them.

## Sources used for the provider and UX notes
- Groq structured outputs: https://console.groq.com/docs/structured-outputs (streaming/tools limits; check the live page) and community reports of `json_schema` being ignored by `openai/gpt-oss-120b`: https://community.groq.com/t/structured-outputs-ignored-by-openai-gpt-oss-120b/687
- Claude features (prompt caching, tool use, streaming, citations): https://platform.claude.com/docs/en/build-with-claude
- OWASP AI Agent Security Cheat Sheet (least privilege, human approval): https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html
- Permission-aware retrieval: https://supabase.com/docs/guides/ai/rag-with-permissions ; hybrid search pattern: https://dev.to/lpossamai/building-hybrid-search-for-rag-combining-pgvector-and-full-text-search-with-reciprocal-rank-fusion-6nk
- Groq speech-to-text: https://console.groq.com/docs/speech-to-text (language support not confirmed from public pages)
- Chat UI patterns: https://thefrontkit.com/blogs/ai-chat-ui-best-practices
These are public pages found through search; vendor features change often, so confirm each one in the live documentation before building on it.
