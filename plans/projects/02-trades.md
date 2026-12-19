# 02 · Trade-wise execution

**Outcome.** A supervisor can ask “What electrical work is blocked across the villa?” and a designer can see which trade must finish before cabinetry starts. A trade describes the work, not a supplier or employee.

![Choose a trade. Filter by room. Open a task. Check task links. Predecessor still blocking? Yes — show the blocker. Open task and see owner. No — continue work. No automatic completion.](diagrams/02-trades.svg)

## Staff flow

1. Choose a studio trade from the project setup list. Suggested starting entries include carpentry, electrical, plumbing, flooring, painting and ceiling work. Reuse a compatible controlled taxonomy where available.
2. Add the trade to a task or snag. Keep the assignee, supplier, room, due date and trade separate. Allow a default from a template, with a visible override.
3. In Site → Trades, choose Electrical, then Kitchen. Open one of the counts for pending work, overdue tasks or unresolved defects. Display the exact blocking task and its owner.
4. Use Plan → Schedule to connect electrical rough-in to cabinet fitting. Completing the predecessor clears the relevant blocker according to the current dependency engine. It never completes the successor.
5. Show a room-by-trade matrix on desktop and expandable trade rows on mobile. Selecting an empty cell opens the filtered empty state with permitted add actions.

## Engineering sequence

- Inspect the existing taxonomy, task fields and BOQ descriptions before introducing a vocabulary. Human-review legacy mappings. Do not classify an electrician’s entire workload by their job title.
- If necessary add a studio trade dictionary with stable key, display name and active flag, a project subset, and typed links to tasks, snags and quantity items. Enforce one primary trade for aggregations. Supporting trades can be references only.
- Extend the shared project readers with room and trade filters. Group counts by distinct record ID. Include “Unassigned” and report mixed units separately. Use the existing dependency and health rules in `studioos/rhythm_core.py`.
- Add an approved bulk assignment with preview, selected-record count and stale-version rejection. A mapping change must not change billing, pay rates, supplier ownership or project access.
- Preserve existing records when a label is retired. Keep historical names available in audit details. Use explicit reassignment for future work.

## Proof and rollout

- Count a task with supporting trades once. Confirm room and trade intersections, unassigned totals, multiple assignees, personal tasks and restricted records.
- Block cabinet fitting with electrical work. Complete and reopen the predecessor. Check the reason and count in Overview, Schedule and the trade view.
- Reject cross-job assignment, inactive choices and a bulk update containing an inaccessible record. Check no partial changes.

**Decision.** Use one primary trade and optional room. Trial filters before adding a matrix. A missing trade must never prevent an urgent site report. On rollback retain classifications and use the original registers.
