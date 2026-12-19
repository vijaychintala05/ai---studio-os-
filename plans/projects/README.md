# StudioOS Projects roadmap

**Planning document · Baseline f947db0 · No features deployed.** Preserve the work people already do. First make one selected project reliable across screens. Then add room, trade, design, commercial and aftercare workflows in independently testable increments.

![Release 1 establishes project scope and navigation. Release 2 proceeds through work structure, delivery, agreements and field tools in waves A to D.](diagrams/README.svg)

## Release 1 — connect existing capabilities

Use the [navigation and preservation plan](release-1.md) as the baseline before building Release 2. Capture the existing destinations, permissions and figures first. Fix project scope, add the collapsible project menu and phone sheet, then connect registers and widgets. Extend existing readers only where needed. No schema change is planned for this release.

## Release 2 — implementation order

Each linked brief defines the first usable version, proposed storage, workflow, boundaries, tests and fallback. A wave expresses dependency order, not a release date. Start with one fictional interior project and a second job with matching names to prove isolation.

| Wave | Feature and first deliverable | Prerequisite |
| --- | --- | --- |
| A | [01 Rooms and spaces](01-rooms.md) — room register and work filters | Reliable project scope |
| A | [02 Trades](02-trades.md) — work by discipline and cross-trade blockers | Shared record linking from 01 |
| B | [03 Progress](03-progress.md) — explainable work completion | 01–02 for breakdowns |
| B | [04 Material selections](04-selections.md) — versioned choice to order | 01 and existing portal |
| B | [05 Drawing pins](05-drawings.md) — locate a snag on a revision | Existing drawings and snags |
| C | [06 Change orders](06-changes.md) — approval and billing trace | Portal, Inbox and Books |
| C | [07 Handover](07-handover.md) — readiness, evidence and sign-off | Scope, existing checklist, client releases |
| C | [08 Warranties](08-warranties.md) — coverage and service cases | 07 or a recorded historic handover |
| D | [09 Offline field work](09-offline.md) — recoverable drafts and evidence | Stable write contracts and retry tests |
| D | [10 Saved dashboards](10-dashboards.md) — reusable authorised layouts | Stable widget definitions |

## Delivery rules

Use [shared engineering and acceptance gates](delivery.md) for every feature. These proposals do not authorise a schema, role, accounting or approval-policy change. Each new business record needs approval integration before enabling writes. Start with a read-only trial wherever possible. Leave current workflows available until replacements pass.

**First demonstration.** Assign a kitchen task and snag to the same room, open its drawing, request a finish decision, and follow the approved choice to a purchase draft. Switch to the second job between steps. No record, amount or draft should follow the user across jobs.
