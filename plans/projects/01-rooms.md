# 01 · Room-wise execution

**Outcome.** Open Juniper Villa → Site → Rooms → Kitchen and see what is incomplete, who owns it and which evidence belongs there. A room is a location inside one project. It does not create another project or ledger.

![Select project. Choose floor or zone. Name the room. Check sibling names. Unique in this area? Yes — submit for approval. Link by ID once approved. No — resolve duplicate. Reuse room or rename.](diagrams/01-rooms.svg)

## Staff flow

1. From Project details, the authorised coordinator adds areas individually or reviews a pasted list. Enter floor or zone, room name and optional code. Preview duplicates before submitting. A shop or single-room job can skip floors.
2. In a task, snag, site report or drawing, select the room from the current job. Phone capture remembers the room only inside that job. Offer “Whole project” and “Not assigned” as different choices.
3. Open the room to see open tasks, late work, snags, drawings and site notes. Tap a count to open those exact records. A report covering three rooms appears in each room but once in the project total.
4. Rename a room without changing links. Archive after reviewing unresolved work. Preserve old evidence and a visible archived filter.

## Engineering sequence

- Start with the project page, existing task, site report, drawing and work issue readers. Inventory any installed location fields. Do not parse room names out of titles.
- Propose project areas with stable IDs, optional parent floor, name, normalised sibling key, code, display order and archived state. Enforce unique sibling names including the root. Reject cycles and cross-project parents. Limit the first version to floor and room.
- Prefer typed link tables with foreign keys for supported records. One primary room for countable tasks and issues, optional additional references for drawings and reports. An explicit whole-project assignment differs from an absent link.
- Build list, detail and filtered counts first. Add approved create, rename, classify, reassign and archive commands next. Validate target membership and record visibility on both read and commit. Include room IDs in export filters.
- On desktop use a floor filter and room cards. On phone use a searchable sheet with the floor beside each result. Existing records remain unassigned until reviewed.

## Proof and rollout

- Add Kitchen on two floors and two projects. Reject a duplicate on the same floor, a foreign room link and an attempt to move a floor below its child.
- Rename an area while someone edits a snag. Retain the ID. Reject assignment to an archived room and offer a new selection without losing text.
- Compare counts after filtering, closing, reopening and reassigning. An inaccessible task must not change a visible count.

**Decision.** Start with optional room assignment. Keep multi-building trees and plan geometry out of this increment. Pilot with the task and snag register, then extend to evidence and quantities. If disabled, the original project lists still show every authorised record.
