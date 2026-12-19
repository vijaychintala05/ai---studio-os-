# 06 · Change orders and variations

**Outcome.** Separate a client’s request, the studio’s authority to proceed, the approved contract value, the spending budget and actual billing. Each one needs its own evidence.

![Draft variation. Price the difference. Internal review. Then client decision. Approvals and base valid? Yes — apply contract change. Track billing separately. No — hold the change. Resolve review or revise.](diagrams/06-changes.svg)

## One change from request to settlement

1. From a selection, drawing, snag or Costs → Changes, capture scope, reason, source version, affected room, proposed days, quantities, signed price difference and private estimated cost. Show the existing contract and the proposed total separately.
2. Validate company, project, client and baseline. Route the draft through existing internal review. Only release an internally reviewed client-safe version. Exclude internal margin and supplier details from the PDF and portal payload.
3. Record the exact client response. Revisions invalidate earlier authority for the changed version. If the commercial policy requires a signed document, portal consent alone is insufficient. Attach and verify the required evidence.
4. After the required client and internal decisions, apply an approved contract revision once. Create separate proposals for a budget revision or schedule change if needed. Do not automatically raise the spending limit.
5. Prepare an invoice against the authorised unbilled amount. Use the existing Books path for tax, approval, part billing, credits, receipts and reversals. Return to the change with links to posted transactions.

## Engineering sequence

- Propose stable project change number, immutable revisions, signed delta lines, original contract version, decision links and allocations to invoice or credit lines. Use server-generated references and uniqueness on applied revision. Reject stale contract bases for re-review.
- Show draft, internal review, awaiting client, authorised, declined and superseded independently of billing state. Compute remaining billable value from active allocations, reserving pending drafts safely. Enforce caps inside a transaction during concurrent billing.
- Example before tax: ₹20,00,000 contract + ₹80,000 authorised scope = ₹20,80,000. After ₹30,000 posted, ₹50,000 remains billable for this change. A ₹45,000 cost estimate is neither a posting nor an approved budget.
- Reuse the existing paise, tax, invoice, credit and approval rules. Model reductions explicitly. If already billed, require the applicable credit or reversal path. Keep the original invoice and audit trail intact.

## Proof and rollout

Test zero-price delay, reduced scope, undecided contract, partial invoices, tax rounding, two simultaneous billing attempts, reopened version, revoked signer, self-approval, closed period and a reversed invoice. Reconcile contract history, Books and project totals.

**Owner decision.** Define authorised signers, evidence, approval thresholds and emergency-work policy. Until agreed, trial a read-only variation register with no contract or ledger effects. Disable future transitions without erasing authorised changes.
