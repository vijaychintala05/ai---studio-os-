# Chat-first StudioOS: "my own AI for my firm" (plan)

Status: PLAN ONLY. Written by Claude for Vijay; to be built by another agent (Codex) on a `codex/chat-first-*` branch, then reviewed. Follow AGENTS.md throughout.

## 1. The goal in one paragraph

Vijay can do everything from the chat. He asks any question about firm data **he is allowed to see** and gets a true answer. When the answer is a thing (a task, a project, an invoice, a list), the chat **shows it as an interactive card inside the conversation**, not just text. When he wants to change something, the chat prepares a **draft** and he approves it in the chat. Nothing is shown that his role/project access would not show him on the normal screens, and the AI never changes data on its own.

## 2. Decision on A2UI: use its idea, not its library

A2UI is a declarative format: the AI sends a JSON tree of components from an allowlisted catalog and the client draws it. StudioOS already has that idea in the ViewSpec system (`viewspec_core.py` primitives/ops/actions, `validate_spec`, `viewspec_catalog.py`, `graph_query.catalog`). So:

- **Do not add the A2UI renderer package or a CDN script** (strict CSP, no inline scripts; extra dependency risk).
- **Make chat cards a small A2UI-compatible JSON subset** (component tree + data model, catalog allowlist), drawn by our own vanilla-JS renderer in `static/chat.js` (extending `cxCard`).
- Keeping the shape compatible means we can later let a phone app or another A2UI client render the same cards.
- Hard rule (A2UI itself leaves this to the developer): every card JSON is validated server-side against our catalog before it leaves the server. Unknown component, extra property, too deep/large, or a URL not on our own routes => rejected, falls back to plain text.

## 3. Core safety design (the part that must not be compromised)

1. **The model never produces data, only a request.** The model picks a read tool and arguments (existing lookups / ViewSpec query). The **backend runs it with the signed-in user's access** (`access.py`, role + project scope) and **fills the card's data model itself**. The model cannot put rows, amounts or names into a card. (Same principle as `chat_figures`: numbers come from the backend.)
2. **No SQL from AI.** Queries go through the graph catalog / ViewSpec `run`, which already limits fields, ops, rows (`MAX` limits).
3. **Row and field level**: results are filtered by the same readable-checks the normal screens use (`validate_spec(..., readable=...)`). Fields the role cannot see (money for site staff, other projects' items, other people's pay) are dropped before the card is built. Add tests per role.
4. **Privacy masking** (`privacy_mask.py`) still applies to what goes to the model; card data is filled after, locally, so the model never sees more than today.
5. **Card actions are not model-made.** A button on a card (Mark done, Reassign, Change due date, Approve) carries a **one-time server-issued token** bound to user, card, action and expiry. Clicking it calls an existing route that **creates a draft / approval ticket**, never writes directly. Two-person rules stay (the same person cannot approve their own ticket). Money in integer paise.
6. **Prompt-injection**: text from documents, emails, task titles is data, shown escaped in cards, never treated as instructions or as card JSON. Add adversarial tests (task titled "ignore previous instructions", title containing HTML/JSON/markdown).
7. **Audit**: each card render and each action click is an append-only chat/audit event (`chain.py`). Cost: all model calls still go through `ai_usage.reserve/settle`.
8. **Strict CSP**: renderer builds DOM with `textContent`, no `innerHTML` of data, no inline handlers.

## 4. Build phases (each one its own PR, small, all CI jobs green)

### Phase 1 — Governed "ask anything" read path
- One `chat_query` read tool: model gives `{type, filters, fields, sort, limit}` against the catalog (`system.task`, `system.project`, `system.client`, `system.supplier`, `system.document`, `system.user`, plus whatever `graph_query.catalog` exposes). Backend runs it as the user.
- Keep one-lookup-at-a-time loop and the failure recovery already in `chat_tool_loop` / `LookupFallback`.
- "I cannot see that" is a first-class answer: if the user has no access, say so plainly and do not hint at contents.
- Answers that count/sum use backend figures, not model arithmetic.
- Tests: for every role in the role matrix, same question yields only permitted rows; cross-project leak test; masked-field test.

### Phase 2 — Card catalog + renderer (task card first)
- `studioos/chat_cards.py`: catalog allowlist (start small): `Card`, `Text`, `Badge`, `Row`, `Column`, `List`, `Table`, `Progress`, `Button` (token-bound), `Link` (internal routes only). Max depth / node count / string length limits. `validate_card(card, catalog)`.
- Server builds cards from query results with fixed templates per type (Task card: title, project, assignee, due date with overdue badge, status, progress, [Open] button).
- `static/chat.js`: `cxRenderCard(card)` extends `cxCard`; accessible, mobile first, works with the existing SSE stream (card arrives as a typed event after the text).
- Task list answer = compact list of task cards with filters shown ("Open tasks assigned to you, due this week").
- Tests: validator rejects unknown/oversized/URL-injection cards; renderer smoke in `tests/check_screens_smoke.py`; page-script checks pass (`check_write_routes_have_ui.mjs` must see any new route's UI).

### Phase 3 — Actions from the card (drafts only)
- Token issue/verify (`chat_card_tokens`, single-use, 10-minute expiry, bound to user+card+action, stored hashed, additive migration, LATEST_VERSION bumped).
- First actions: mark task done, change due date, reassign, add a comment. Each creates a draft/approval ticket through existing routes (reuse the 22 draft chat actions in `chat_actions*.py`).
- Inline approval card for tickets waiting on the user; respects two-person rule and role.
- Tests: replay of used token fails, other user's token fails, expired fails, action outside role fails, double click makes one draft.

### Phase 4 — Everything else through chat
- Use `chat_coverage.py` / `CHAT_EVERYTHING_PLAN.md` to list screens that still have no chat path; for each add either a read card template or a draft action. Order by how often Vijay uses them (tasks, projects, invoices/payments, site updates, approvals, clients, documents).
- Charts: backend-computed series rendered as simple card `Chart` component (no inline scripts; reuse the existing chart code).
- "Show me the screen" fallback button to the normal page when a card is not enough.

### Phase 5 — Quality and evals
- Extend `tests/chat_eval` with: per-role question sets, access-denied cases, injection cases, task/card cases, Hindi/Telugu/Hinglish prompts. Run offline fake provider in CI; live Groq run is done by Vijay with his own key, sharing only scores.
- Add admin switch `STUDIOOS_CHAT_CARDS` (default off until Vijay turns on) and a kill switch that falls back to text-only.

## 5. Out of scope (for now)
- Letting the AI write data directly, or run any action without a person's click.
- General web search / outside knowledge mixed with firm data (see decision 2 below).
- Adding the official A2UI SDK, any CDN script, or any inline script/style.
- Voice changes.

## 6. Done means
- Vijay asks "what tasks are open for me?" and sees task cards in chat, only his permitted ones, with working buttons that create drafts.
- A site engineer asking the same about money sees nothing about money.
- All CI jobs green (SQLite, PostgreSQL shards, migrations, benchmark, page scripts, browser smoke), RUNBOOK updated with the new switch, version bumped per repo rules, no secrets in tests.

## 7. Decisions needed from Vijay before building
1. **Card scope**: start with tasks only (recommended), or tasks + projects + payments in the first release?
2. **Actions in the first release**: read-only cards first (safest) or include the four task actions (recommended)?
3. **General questions** ("what is GST on interiors?"): allow the AI to answer from general knowledge with a clear label "not from your data", or firm-data only?
4. **Phone first?** The cards will be built mobile-first; confirm that phone use is the priority over desktop.
5. **Languages** for answers: English only, or also Hindi/Telugu replies on cards?
6. **Who can see cards**: all staff by their role (recommended) or admin-only during the trial?

## 8. Risks
- Biggest risk is a data leak through a too-generic query tool. Mitigation: access filter in the backend only, per-role tests, no model-supplied data in cards.
- Free-tier model (Groq) may pick wrong tools; the recovery path and the "show the screen" button cover that.
- Daily AI cap ($1) will be used faster by multi-step queries; the admin cost view already shows this.
