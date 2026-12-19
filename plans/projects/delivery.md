# Release 2 — engineering and acceptance gates

**Baseline.** Proposed record names and operations describe intent. Confirm existing fields and readers before writing migrations. These pages are not a second source of business rules.

![Propose change. Check job and actor. Review ticket. Current version. Approved and still valid? Yes — apply once. Keep audit evidence. No — stop the write. Show conflict or review status.](diagrams/delivery.svg)

## One implementation pattern

1. **Prove the gap.** Run the existing job on two fictional projects. Write a failing behaviour test for a defect or the new outcome. Record the affected screens and current API contract. Define one small read-only slice first.
2. **Review data design.** Prefer links to existing IDs. For new persistence, get owner approval and use additive migrations, registered write guards, indexes and uniqueness constraints. Test a fresh install and an upgraded populated database on SQLite and PostgreSQL. Leave unknown history unclassified. Never infer past consent.
3. **Implement reads and commands.** Resolve project access before returning data and again before committing. Reject mixed-project IDs even on imports, bulk actions and attachments. Use existing role lists and form metadata. Keep filters consistent across lists, counts, exports, search and Assistant answers.
4. **Review and commit.** Where a plan says create, edit or close a business record, the server validates a proposal and applies the approved ticket item. Keep append-only audit evidence. Use the existing separate portal decision path for client responses. Never treat a message as approval.
5. **Protect retries.** Bind a unique operation key to actor, job, operation and payload before sending. Replay returns the original result. A different payload with the same key conflicts. Compare expected versions and reject stale edits. Commit related changes atomically or track each incomplete external step for safe retry.
6. **Wire the UI.** Show saved, pending review, approved and failed states distinctly. Keep user input on errors. Use shared currency, date and status formatting. Keep actions reachable without hover, motion or drag. Respect strict CSP. Add empty, offline, partial failure and access-loss states.
7. **Ship independently.** Exercise existing and new paths. Update API snapshots, chat coverage, ontology references and UI coverage when affected. Pilot per module. Disable the new entry point on failure, retain history and provide read access to any started work. Never roll back by deleting records.

## Evidence required for acceptance

- **Roles** — compare all six internal roles and a separate client session. A membership change must invalidate caches and deny unauthorised direct URLs, files, exports and pending writes.
- **Browser** — run desktop and phone flows, keyboard-only, reduced motion, slow requests, Back, refresh and interrupted submission. Record screenshots and the resulting IDs.
- **Finance** — use integer paise, server tax rules, existing reviewer separation and reversal paths. Reconcile before and after on partial delivery, credits and cancellation.
- **Release** — capture test results, owner decisions and rollback steps in each PR. Run the full repository checks before merging. Stop rollout for wrong-project data, duplicate posting, draft loss or any permissions regression.
