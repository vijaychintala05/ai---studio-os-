# Plan: everything in StudioOS usable through chat

> **Superseded.** For the remaining work, follow `CHAT_FIRST_HANDOFF.md` (and `CHAT_GAPS_PLAN.md`). This file is kept as history.

> **Status:** plan for owner confirmation. Written after PR #133 (bookkeeping upgrade and the first chat actions). Phase 1 is
> the only phase started. Follows `AGENTS.md`: the AI proposes and a person approves, money is integer paise, access is
> per role and per project, history is append-only, security headers stay.

## Goal and rules
The owner wants every thing the application can do to be usable from chat, under these rules:

1. **Only what the person is allowed to do.** Chat uses the same roles, project access, period locks and two-person rule as
   the screens. An action a role cannot use is not offered or mentioned to that role.
2. **Sensitive screens get a link, never a change.** Document look, approval rules, team and roles, AI provider and keys,
   connectors and tokens, data safety and backups, login and two-factor open their screen from chat and are never changed
   from it. Secrets typed into chat (passwords, API keys, codes) are refused with a link.
3. **Everything is in the ontology and taxonomy** so the AI uses the governed names and never guesses.

## What exists today
- 379 routes in about 50 groups (`tests/fixtures/api_surface.json`).
- Chat can open PDFs, answer payment history, overdue, month-end, find by amount, recurring and bank-line questions,
  draft client receipts and recurring entries, give "copy as new" and settings links (`studioos/chat_actions.py`),
  plus the older actions: projects, tasks, costs, supplier bills, purchase orders, bill payments and corrections.
- Each action has its roles written by hand. Chat can therefore fall behind the screens without anyone noticing.

## The main idea: one list that covers every route
Every route gets exactly one label:

| Label | Meaning |
| --- | --- |
| `ready` | Chat can do it today; names the chat action. |
| `link` | Sensitive: chat only opens the screen (the screen must exist in the menu). |
| `later` | Planned; names the phase (2 to 7) that will make it chat-ready. |
| `never` | Not for chat, with a one-line reason (login, health, service worker, file upload, and similar). |

- **A test fails if any route has no label.** A new feature must be labelled when it is added.
- **A ratchet** stops the number of `later` routes from growing; it can only go down as phases land.
- **Roles are read from the route's own `permit(...)` dependency.** Each chat action's role list must equal them, so the two
  cannot drift apart.
- **Ontology section is generated** from the list, with a drift test.

## How chat will understand and act (phase 1b onward)
- **The AI chooses an action, the server decides.** The AI sees only the actions this person may use, picks one and fills in
  details. The server then checks role, project access, period locks and the two-person rule exactly as the form does.
  Offline mode keeps the fixed phrases.
- **Same forms, same checks.** A draft reuses the route's own request model, so chat cannot build something the form would
  reject. Missing details are asked as tap-to-answer questions.
- **Reads reuse the screens' functions** so numbers match. Long answers are paged.
- **Approving and rejecting** happen only by pressing the confirm button on the draft card, never by a typed "yes".
- **Privacy masking** for anything sent to an outside AI stays as it is.

## Phases (each its own pull request; tests, real-browser check at desktop and phone width, PostgreSQL 16 in CI)
1. **Foundation.**
   - 1a (done first): the route coverage list and its tests, roles derived from routes, the generated ontology table, a
     "what can you do" answer, and refusal of secrets typed into chat.
   - 1b: AI action choosing and the generic draft-and-ask flow.
2. **Sales:** invoices, quotes, credit notes, retainers, applying retainers, reversing receipts and invoices.
3. **Purchases and banking:** vendors and clients, accounts, journals, moving money, bank rules, matching drafts, reversals,
   stock and goods receipts.
4. **Reports and tax:** P&L, GST, TDS, ageing, budget vs actual, trial balance, ledger. Tax-rule changes as admin drafts.
5. **Projects and work:** projects, tasks, time and timers, site reports, snags, documents, budgets, the work queue.
6. **People, approvals and records:** approval card actions, record types, views and dashboards, the client portal.
7. **Sweep:** everything left, ending with a count of what is chat-ready, link-only, or not for chat.

## Tests that guard it
- Coverage: every route is labelled; `ready` names a real action; `link` names a real screen; `never` has a reason.
- Parity: for every action and every role, chat and the screen agree on allowed or refused.
- Benchmark: the offline benchmark grows action cases each phase.
- Browser: both widths, keyboard, spoken status.

## Risks
- **Scale:** the largest change so far; hence seven pull requests.
- **Wrong record picked:** chat always shows the record it found and asks before drafting.
- **Cost and speed:** the AI sees only the actions the role may use.
- **Prompt injection:** text from records stays data and is never followed as an instruction.

## Decisions the owner still needs to give
1. Approve and reject from the chat card with a confirm press? (Recommended: yes.)
2. Anything else that should stay link-only, for example bank details or tax IDs?
3. Should WhatsApp intake and the external AI connector use the same list and role rules later? (Recommended: yes, after
   phase 1 is proven in chat.)

## Not decided here
No time estimates. Nothing is released or deployed by an agent.
