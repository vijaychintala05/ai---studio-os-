# 07 · Handover and project closure

**Outcome.** Prepare a job for the client while it is still active. In current StudioOS, “Handover and closure” already counts as closed. Do not move the job there just to begin the inspection.

![Final inspection. Review open snags. Prepare pack. Get client sign-off. Ready and authorised? Yes — confirm closure. Keep history and aftercare. No — keep project active. Resolve outstanding items.](diagrams/07-handover.svg)

## Staff and client flow

1. Plan → Schedule → Prepare handover. Open the existing final walk task and checklist. Assign an owner and target date. Show a room-by-room inspection list plus unassigned snags.
2. Review unresolved defects, incomplete tasks, outstanding decisions, missing drawings, manuals, keys and warranty evidence. Keep finance exceptions in a separate staff-only panel for permitted roles. Do not imply that physical acceptance settles an invoice.
3. For each exception record the resolution or proposed deferral, owner and due date. A deferred item stays open and searchable. Staff must not silently mark work complete when assembling the pack.
4. Build a client-safe manifest of selected as-built documents, manuals and accepted exceptions. Show recipients and version. Release through the client portal and collect the required acknowledgement or signed evidence.
5. Recheck readiness immediately before the authorised stage change. Explain removal from active lists. Keep closed-project search, financial access, remaining actions and warranty follow-up available.

## Engineering sequence

- Reuse `studioos/task_controls.py`, the approved template path, issue records, client portal releases and `is_closed_stage` in `studioos/project_budget.py`. Preserve the distinction between template phase “Handover” and the closing lifecycle stage.
- First build a read-only readiness view. Query existing records live and return links, missing information, source version and last check. Check authorisation for each component. An unavailable check is not a pass.
- If a durable acceptance pack is needed, add immutable manifests, document version links, approved exceptions and decision references. Changes create a new manifest and require a fresh decision. Resolve the exact version signed.
- Keep close authority in the existing workflow. If readiness changed after review, return a comparison before proceeding. A reopen requires an authorised, audited transition. Never delete the original acceptance.
- Roll out by room if desired, but treat partial area acceptance as evidence only. Never close the entire job from one room.

## Proof and rollout

Verify missing documents, reopened snags, deferred exceptions, portal rejection, revised pack, duplicate confirmation, partial handover and outstanding balances. Confirm the closed job leaves active counts once, remains searchable and preserves all records.

**Owner decision.** Which exceptions warn and which block closure? Start advisory. Maintain current stage semantics. If disabled, continue with the original final-walk task, client releases and authorised stage editor.
