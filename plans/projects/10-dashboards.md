# 10 · Saved project dashboard layouts

**Outcome.** Use the same authorised project widgets in different orders without duplicating reports or introducing new access rights. Stable role defaults ship in Release 1. Custom layouts are optional.

![Choose layout. Select widgets. Preview by role. Review and publish. Layout valid for this user? Yes — load allowed widgets. Use the current project only. No — use safe defaults. Exclude restricted data.](diagrams/10-dashboards.svg)

## Existing foundation

Review `studioos/static/custom_views_dashboards.js`, `studioos/views_routes.py` and `studioos/views_wiring.py`. StudioOS already has a role dashboard builder and personal saved views. Those capabilities are different. A personal saved view does not automatically grant dashboard editing or publishing rights.

## User flow

1. Open Overview. A site engineer sees visits and defects. Accounts sees project financials. The owner sees delivery and cost exceptions. A widget explains its measure, selected project and period before opening the matching list.
2. An authorised editor opens Settings → Projects → Dashboard layouts. Choose an existing role layout, duplicate it into a draft and select compatible widgets from a catalogue. Do not expose this editor from Money.
3. Change order, size and visibility using Move up, Move down and optional drag. Preview desktop and phone with fictional or otherwise authorised data. Show required warnings even in compact layouts.
4. Save through the existing review mechanism. Publish only to the selected audience after approval. Show a clear reset to the last approved default. A subsequent role change must discard incompatible content immediately.

## Engineering sequence

- Define stable widget IDs, permitted sizes, allowed filters, server reader, empty state, accessibility text and drill-down destination. Start with late tasks, open snags, latest report, next milestone and approved cost summary.
- Test whether the existing versioned dashboard definition can represent project scope. Store a layout version, audience, ordered widget IDs and safe presentation options. Resolve the current job at runtime. Never store results, raw queries, unrestricted HTML or copied balances in layout definitions.
- On every read, intersect requested widgets with current project capabilities. Exclude inaccessible widgets before requesting their counts. Keep caches separated by user, role, project, filter and definition version. Recheck linked records on click.
- Begin with owner-managed role defaults. Cross-device personal overrides need an authorised per-user preference mechanism. Reuse one if compatible, otherwise propose additive storage separately. A narrower screen stacks the same widgets in priority order.

## Proof and rollout

Test reorder without drag, two concurrent editors, a removed widget, reset, refresh on a second device, switching projects mid-load, role downgrade and a failed widget reader. Compare each metric with the filtered source and check unknown amounts never become zero. A broken layout must fall back to the safe default.

**Owner decision.** Start with owner-managed defaults. Defer personal editing until access and storage are approved. Keep required risk warnings visible and existing dashboards usable even if project layout editing is disabled.
