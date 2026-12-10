# Audit: the AI's business map (ontology) and shared categories (taxonomy)

> 9 Dec 2026, branch `claude/pensive-allen-pa3wre`, on top of `main` at v0.32.0. Fictional data only; nothing was run on
> the live or test server. Follows `TAXONOMY_ONTOLOGY_PLAN.md` (Steps 0–6), which is now largely built.

## In one paragraph

The foundation is right: governed lists, "retire, never delete", `"Other"` in every list, a written business map, and an
AI that only proposes. But the AI workflow did not actually receive or honour most of it. The AI was shown about half of
the business map (the rest was cut off mid-JSON), and when it gave the right answer anyway ("this is a work issue")
StudioOS threw the answer away and started designing a brand-new kind of record. The same real-world thing (a snag,
a milestone, leave, hours, a delivery, money received) is stored in two or three places, so reports and AI answers can
disagree. This branch fixes the defects that need no owner decision and lists the decisions that do.

---

## 1. How a chat message travels (where the map should be used)

```
message
  │  1. keyword routing: does it name a built record type or alias?  (record_types.match_active_type)
  │        yes → graph_card.draft: the type's own reader, its lists, its checks → draft ticket
  │  2. otherwise the AI (or the offline reader) classifies it          (providers.extract / demo_extractor)
  │        prompt = SYSTEM_PROMPT + reference data from ontology_context.build_ai_context
  │  3. the answer is checked (intent in KINDS, fields whitelisted, role, project access)
  │  4. a draft ticket item is created; a person approves; tickets.validate_item checks again on commit
  ▼
business record (only through an approved ticket)
```

The ontology matters at steps 1, 2 and 4. Steps 3 and 4 were sound. Steps 1 and 2 had the defects below.

---

## 2. Findings

Severity: **High** = the AI gives wrong or lost results today; **Medium** = drift that will cause wrong results;
**Low** = documentation or tidiness.

| # | Severity | Finding | Evidence | Status |
| --- | --- | --- | --- | --- |
| F1 | **High** | When the AI answered `generic_record` with `record_type: "work_issue"` (a type it is shown), StudioOS replied *"I don't have a place to store this yet"* and proposed a new type named `bathroom_tiles_are_cracked_at_fictional_villa_ravi_to_fi`. Pack and runtime types could never be created from an AI answer; the chat path (`record_types.check_generic`) refuses them and the new-type detector parked the message. | Probe with the AI answer faked; now `tests/test_ai_ontology_grounding.py` | **Fixed** |
| F2 | **High** | The reference data in the AI prompt was cut at 4,000 characters of JSON text. With the four shipped packs installed it is 8,296 characters, so the AI never saw `work_issue` (and its issue types), `sop_*`, `timesheet_entry`, `weekly_review`, or any drawing, RFI, milestone, BOQ or leave list, and it received broken JSON. Types are sorted by key, so `work_issue` was always the first lost. | Measured with all packs installed | **Fixed** |
| F3 | **High** | The same site defect becomes a governed `work_issue` or an unchecked `quality_issue` note depending on wording: "Snag at …" → `work_issue`; "Site visit … needs rework" → `quality_issue` with `severity: "medium"` (not a valid value: the list is `Low/Medium/High/Critical`). Issue reports and overdue alerts never see the second kind. | Probe through `/api/chat` (offline reader) | **Fixed for defects** (D1, `note_routes.py`); money-like notes get a Books warning when Books is set up (not auto-converted: that needs an accounting choice) |
| F4 | Medium | Shadow vocabulary: 22 built-in "reference note" kinds (`new_types.SUPPORTED_FLEXIBLE_REFERENCE_TYPES`) such as `payment`, `client_invoice`, `delivery`, `decision`, `labour_entry` duplicate governed records (Books, goods receipts, client decisions, time entries). They had no entry in `ONTOLOGY.md`. | Code reading | Documented (ONTOLOGY.md §6b, §6c); **Decision D1** |
| F5 | Medium | Real duplicates in the model: milestones (`project_milestones` vs `milestone` pack type, different status words), leave (three places, two different `LEAVE_KINDS` lists with the same name), hours (`time_entries` vs `timesheet_entry`). | Code reading; the new single-source test found the second `LEAVE_KINDS` | Leave joined (D2: `leave_requests` is the record); milestones and hours: the built tables are the record, a repeating pack draft is warned (D3) |
| F6 | Medium | The intent list was typed twice (the prompt and `KINDS`); the prompt had lost `query_approvals`, so a live AI was never told it could ask about waiting approvals. | Comparison of the two lists | **Fixed** |
| F7 | Medium | The Schema v72 lists lived in a web-routes module, and the AI context imported them from there; `rfi_statuses` and `leave_statuses` never reached the AI. | Code reading | **Fixed** |
| F8 | Medium | The client deliverable kinds are written in three places (pack JSON, `client_portal_staff.KINDS`, `document_categories.DELIVERABLE_KIND_MAP`) with nothing keeping them equal. | Code reading | Guarded by a test (one-copy refactor later) |
| F9 | Medium | The "is this a new kind of record?" check (`new_types.fit_review`) inspected 170 tables and 1,512 fields but found no near fit between "tiles are cracked" and `work_issue`, which has the aliases issue, blocker and snag. | `match_review` in the F1 probe | Open (roadmap R2) |
| F10 | Medium | "Always include Other" is not kept everywhere: `DRAWING_DISCIPLINES` has no `Other`; milestone `phase` is free text; the starter chart (`india_interiors.json`) has "Other Income" but no "Other" expense category. | Code reading | **Fixed** (D4): `Other` in drawing disciplines, governed milestone phases, "Other Expenses" in the starter chart |
| F11 | Low | `ONTOLOGY.md` drift test pinned 24 of 170 tables; 96 tables were not mentioned anywhere. | Script over `Base.metadata` | **Fixed** (generated index) |
| F12 | Low | `ONTOLOGY.md`: ten chat-action rows had an extra column (the table rendered wrongly); the Schema v72 section sat after the invariants with table names not in backticks. | Reading the file | **Fixed** |
| F13 | Low | Naming: a contact is `parties.kind = vendor` but `system.supplier` in the universal engine; `kind` means five different things; status words mix `Paid`, `in_progress`, `Draft`. | Code reading | Documented; **Decision D5** |
| F14 | Low | The offline reader's titles keep the stripped project name's leftovers: "Snag at : bathroom tiles cracked, severity". | F3 probe | Open (roadmap R5) |

---

## 3. What this branch changes (and the tests that prove it)

1. **AI answers that name a record type are drafted as that type** (F1). `graph_card.named_type` resolves the key, title
   or an approved alias; `main.py` then uses `graph_card.draft`, the same path as "Snag at …", so the type's own reader,
   lists, access checks and correction learning apply. Viewers still cannot add records.
   Tests: `tests/test_ai_ontology_grounding.py` (three tests; all failed before the fix).
2. **The AI is shown the whole map, within a budget, as valid JSON** (F2). `providers.reference_data`: governed lists
   whole (`LIST_CAP` 3,000), then every type's key, title and aliases, then field details while `REFERENCE_CAP` (6,000)
   allows. Anything left out is counted (`*_more`), never cut. With all four packs, every type keeps its fields.
   Tests: two in `tests/test_ai_ontology_grounding.py`.
   **Changed test, on purpose:** `tests/test_chat_action_dispatch.py::test_ai_prompt_keeps_every_chat_action_visible_even_with_many_record_types`
   bounded the reference block by `REFERENCE_CAP + 400`. The lists now have their own budget so that many record types can
   no longer push them out, so the bound is `LIST_CAP + REFERENCE_CAP + 400`. Its purpose (record types stay capped) is kept.
3. **One intent list** (F6): `providers.INTENTS`; the prompt is built from it. Test in `tests/test_single_source.py`.
4. **Work-management lists live with their models** (F7) in `work_mgmt_models.py`; the routes and the AI context import
   them; `rfi_statuses` and `leave_statuses` now reach the AI. Test: defined once, and the AI context does not import routes.
5. **Deliverable kinds stay equal in all three places** (F8). Test in `tests/test_single_source.py`.
6. **The leave conflict is fenced** (F5): a test names it, so no third copy can be added silently, and the test tells
   whoever joins the two lists to remove the exception.
7. **`ONTOLOGY.md`** (F4, F11, F12): new §6 (where each list is defined, the reference notes, known overlaps), new §7 (every
   table, generated by `python -m studioos.ontology_tables --write`), fixed tables. Tests in `tests/test_ontology_map.py`.

No database change, no migration, no change to tickets, money, access or the approval rule.

---

## 4. Decisions only the owner can make

**All six were answered on 9 Dec 2026, and each suggested answer below was accepted.** The changes are built under the roadmap in section 5.

| # | Question | Suggested answer |
| --- | --- | --- |
| D1 | When the `work` pack is installed, should a site defect always become a `work_issue` (and `quality_issue` notes stop being offered)? Same question for the money-like notes (`payment`, `client_invoice` …): should chat send those to Books drafts instead? | Yes to both. Existing notes stay as they are (retire, never delete); only new ones change. |
| D2 | Leave: which is the place of record — `leave_requests` (Work hub, `leave`/`holiday`), `work_leave` (workload, `leave`/`sick`/`other`) or the `leave_request` pack type? | `leave_requests`, with one list `leave`, `sick`, `holiday`, `Other`; the workload reads it. |
| D3 | Milestones and hours: `project_milestones` or the `milestone` pack type? `time_entries` or `timesheet_entry`? | The built tables (`project_milestones`, `time_entries`); keep the pack types for firms without them, linked, not copied. |
| D4 | Add `Other` to drawing disciplines; make milestone phase a governed list (e.g. `Concept`, `Design`, `GFC`, `Execution`, `Handover`, `Other`); add an "Other expenses" category to the starter chart? | Yes. |
| D5 | One word for a contact who supplies: vendor or supplier? | "Supplier" on screens and to the AI; the stored value stays `vendor`. |
| D6 | Who reviews records filed under `Other` each month (the plan's governance)? | Manager, with the Admin approving any new category. |

---

## 5. Roadmap: getting the full value from what is already built

Ordered by value; each is one branch and one pull request.

- **R1. Join the duplicates (after D1–D3).** Route new snags to `work_issue`, leave to one table, money-like notes to Books
  drafts. Old records are kept and labelled; reports state which records they count.
- **R2. Teach the new-type check the map (F9).** Before proposing a new kind of record, compare the message with every
  active type's title and aliases (the same matcher as `graph_card.named_type`), and offer "this looks like a Work issue".
  This stops duplicate types from entering the Admin's queue.
- **R3. Measure the AI against the map.** `tests/benchmark_v2_37cases.json` runs only the offline reader. Add a small live
  evaluation (fictional messages, run by hand with a key, not in CI) that checks: the right record type is chosen, every
  enum value is from the active list or `Other`, and a restricted user's prompt holds nothing from other projects.
  `tests/ai_accuracy/` already has the harness.
- **R4. Use the learning loop that exists.** Corrections people make to AI-read values are stored (`ai_corrections`) and
  fed back as examples (`ai_learning.few_shot_examples`), but only on the per-type reader. Show the Admin a monthly
  "what the AI got wrong most" list from those rows, together with the chat gap counters (`chat_gaps`).
- **R5. "Other" review screen (D6) — built as a read-only Work hub tab; the one-click category proposal is not built (the Admin adds a category through the existing approval).** A monthly list of records filed under `Other`, grouped by the words used, with a
  one-click proposal to add a category (an approval ticket). The improvement job (`improve_core`) already proposes
  schema changes and can carry it.
- **R6. Give the reviewer agents a schedule.** `agents/data-quality.md`, `schema-reviewer.md`, `document-controller.md`
  describe checks (duplicate names, missing categories, unclassified files) that nothing runs. Run them as notify-only
  jobs that open approval tickets, never direct changes.
- **R7. Share the map with outside assistants.** The MCP endpoint (`mcp_routes.py`) lets Claude or ChatGPT read StudioOS
  for one person. Add a read-only "what exists" tool returning the same `build_ai_context` for that person, so outside
  assistants use the same words and lists.
- **R8. Close the biggest chat gaps first.** `chat_coverage` reports 206 routes as `unsupported`. Rank them by how often
  people use the matching screen and build the top ten as ticket proposals.
- **R9. One-copy deliverable kinds (F8)** and naming clean-up (D5); fix the offline title leftovers (F14).

---

## 6. What was tested and what was not

- **Run:** the new tests, the changed test, `tests/test_single_source.py`, `tests/test_ontology_map.py`,
  `tests/test_chat_actions.py`, `tests/test_chat_coverage.py`, `tests/test_taxonomy_ontology.py`, the prompt-scope and
  custom-field prompt tests, and the full suite on SQLite (result in the pull request / commit notes).
- **Not run:** PostgreSQL 16 (no disposable database here), any live AI provider (no keys used; the AI answer in the F1
  test is a fixed fake), the browser screens, the NAS. Prompt size was measured, not the AI's behaviour with the new prompt.

---

## 7. Addendum, 9 Dec 2026: the useful parts of the "knowledge layer" proposal, built natively

An outside proposal suggested adding RDF, SHACL, SPARQL and SWRL layers. They were **not** adopted: StudioOS already has a
typed graph of records, ticket-time validation, fixed access-checked lookups and a declarative purchase-order rule, and a
second copy of the data in a graph store would sit outside project access, masking and the approval rule. The parts that
filled real gaps were built inside StudioOS (defaults accepted by the owner, see `DECISIONS_FOR_OWNER.md`):

| Built | Where | Tests |
| --- | --- | --- |
| A PO line may name the BOQ item it buys for (`finance_po_lines.boq_item_id`, schema v85, additive); an order that takes the total ordered above the BOQ quantity + 8% needs the owner | `po_models.py`, `po_rules_core.py`, `po_rules.py`, `accounting_kernel.py`, `migrations.py` | `tests/test_po_boq_link.py` (includes upgraded-equals-fresh and old lines kept) |
| The vendor's last rate is found even when the item is typed differently | `po_rules_core.item_key`, `po_rules.py` | same |
| Starting a task with no assignee or no due date is flagged on the draft (warn, never block) | `ticket_intelligence.start_check_flags` | `tests/test_task_start_check.py` |
| Four read-only chat lookups: BOQ balance, last three rates for an item, a supplier's open orders by project, orders not yet fully billed | `purchase_reads.py`, action `purchase_and_boq_read` | `tests/test_purchase_reads.py` |

Not built, because the data does not exist yet: a materials list with lead times, a residential/commercial project type, rooms,
a GFC link on orders, a "senior architect" role. The multi-hop question "sites using veneers from Vendor B with lead time over
10 days" needs the first two as additive fields first.

The AI prompt's action list is now written compactly (no spaces after `,` and `:`), which saves about 560 bytes on every chat
request with no loss of information; this made room for the new action inside the existing 8,000-character budget
(`ACTION_CAP` is unchanged). A first attempt raised the cap to 9,000; the full suite showed that this pushed two chat tests
over the 30,000-byte request limit in `ai_usage.reserve` (`STUDIOOS_MAX_PROMPT_BYTES`), so it was reverted. Finding for the
owner: the action list is about a third of every request; a two-step choice (pick the action, then its fields) would free
most of it if the limit is ever tight in real use.
