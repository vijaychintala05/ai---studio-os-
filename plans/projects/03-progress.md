# 03 · Automatic progress calculation

**Outcome.** Explain exactly what “60% complete” measures. Show work, installed quantities, spending and schedule risk independently. Do not automatically close a project or change its stage.

![Collect tasks. Check access. Filter scope. Remove exclusions. Any eligible tasks? Yes — show completion. Done ÷ eligible, with counts. No — show empty state. No eligible tasks.](diagrams/03-progress.svg)

## Staff flow

1. Overview shows completed tasks, unresolved blockers and next milestone. Select “How calculated” to see included tasks, exclusions, missing classifications and the last refresh.
2. Switch breakdown between room and trade. Open the incomplete rows. For BOQ items show installed versus planned quantities with their unit. Show extra quantity separately.
3. If contract progress is needed, propose a named baseline of work packages and weights for owner approval. Keep the task metric until the baseline is approved. Make later baseline revisions visible with the reason and previous result.

## Engineering sequence

- First reuse the existing completion definitions in `studioos/work_rules_core.py`, task progress, milestone progress and BOQ quantities. “Closed” is not always “completed”. Keep approved review requirements and exclude cancelled or deleted work from both sides.
- Calculate a read-only task ratio on the server from distinct eligible project tasks visible to the caller. Personal tasks never count. Show “No eligible tasks” for an empty denominator. Use “Visible tasks” when access is partial. No migration is expected for this slice.
- Example: six done, four unfinished and two cancelled gives 6 of 10, or 60%. A kitchen item with 12 of 20 square metres installed is also 60% but describes a different measure. Never average square metres, sets and litres.
- Optional later model: approved baseline version, unique package IDs, measurement method, positive denominator and weights totalling 10,000 basis points. Each source item contributes once. A 40% package at 50% and a 60% package at 25% yield 35%. Cap each contribution at its weight and flag overruns.
- Return components, exclusions and timestamp from one reader. Recompute on approved status changes, reopening, cancellation, revised quantities and scope change. Missing measurements must be visible. No stale or incomplete ratio should appear final.

## Proof and rollout

- Test empty, all-cancelled, reopened, blocked, in-review and recurring tasks, duplicate links, zero plan, over-installation and partial permissions. Compare dashboard, detail and exports.
- Test invalid weights, duplicate package sources, rounding at the end and a changed denominator. Never show 100% before all required work is complete.
- Reconcile with `studioos/operating_totals.py` only for the separate spending card. Money and cash cannot move the work ratio.

**Decision.** Ship counts and unit-specific progress first. Defer a single physical completion score until measurement ownership and approved weights are agreed. The fallback is raw counts.
