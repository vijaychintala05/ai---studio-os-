# 04 · Material selections

**Outcome.** Track the exact finish approved by the client and prevent procurement from quietly substituting a different specification. Begin with the existing portal file kind “Material selection”.

![Prepare finish. Attach specification. Release to client. Request a decision. This version accepted? Yes — check price and scope. Then prepare an order draft. No — keep order on hold. Await response or revise.](diagrams/04-selections.svg)

## Staff and client flow

1. Design & files → Selections → New. Choose room, trade, item and target decision date. Add candidate finishes with photo or sample document, manufacturer, model, shade, finish, dimensions, unit and notes.
2. Keep supplier, internal rate, lead time and margin private. Preview exactly what the intended client will see. Release one proposed option for approval using the portal’s existing document and version process.
3. The client approves or requests changes. Show the comment and version under What was agreed. A revised finish creates a fresh version. The old response stays on the previous version.
4. Once accepted, show “Prepare purchase” only to an eligible user. Compare the current version, quantity, BOQ line, unit, supplier and price. Route any scope or price difference to change review before commitment.
5. On delivery, check the label against the accepted specification. Record an exception if the model differs. A site photo or team message is supporting evidence, never consent.

## Engineering sequence

- Reuse `studioos/business_packs/client_portal.json`, portal staff releases, decisions, project documents and BOQ-to-PO links. Start with a filtered view of released selection documents. Do not introduce a second portal or approval table.
- For structured comparisons propose selection groups, immutable option revisions and references to exact release, decision, room and order line. Keep private sourcing fields in an authorised internal response. Do not merely hide them in CSS.
- Distinguish internal draft, released, changes requested, accepted and superseded. Derive ordering and receipt states from linked records. An acceptance is valid only for the current released version and intended client authority.
- Protect acceptance and purchase preparation against races. A changed order after acceptance requires explicit reconciliation. Never rewrite an approved order. Store money in integer paise and use existing unit and tax validation.

## Proof and rollout

- Approve oak v1, publish walnut v2, then attempt to purchase v2 with the v1 decision. Block it. Verify duplicate decisions and retrying the purchase action create no duplicate records.
- Test expired client access, wrong-project files, hidden internal fields, changes requested without a comment, supplier substitution, partial receipt and unit mismatch.

**Decision.** Prefer one proposed option per release until multi-option voting and who can bind the client are defined. Retain portal evidence and issued orders even if the selection board is disabled.
