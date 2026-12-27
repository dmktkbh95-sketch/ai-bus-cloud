# H300-002: compatible queue refill and recovery contract (draft)

Predecessor evidence candidate: H300-001 in this branch. This document is a manual contract draft, not an approval, production change, or canonical completion record. Implement H300-003 only after the contract and target scope are approved.

## Contract

Retain the existing approval manifest, durable queue, and independent review requirements. Do not create a second producer or approval store. Every admission uses a current digest-matched approval binding the exact original task, paths, and tests. Keep inventory reporting separate from write-mode intake. An offline readiness run must issue no provider requests and must not update SQLite or the approval manifest.

- Missing scope: do not enqueue or retry. Report the count as missing approval scope, not as completed or failed.
- Unmet dependency or missing review evidence: leave the item held. A legacy status, commit's existence, or an open draft is not a substitute for evidence tied to the predecessor's current task and attempt.
- Existing terminal failure: never silently reset it. A retry proposal must identify the existing task/attempt, a classified recoverable failure, a changed reviewed input or deliberate operator confirmation, the same authorized paths/tests, and a bounded retry limit. If prior effects are unknown, keep it in reconciliation until independently checked.
- Claimed or pending review: an active reservation blocks overlap, not unrelated approved tasks. Do not count pending review as author-ready or completion.
- No eligible work: return a successful idle state with disjoint reasons, not a model failure. Meter throughput from distinct independently verified completions, not ticks or model responses.

## Acceptance checks for H300-003/004

1. Missing/mismatched digest, unknown task, broad/unapproved path or test: no admission.
2. Dependency completed without matched review evidence or active/missing lease evidence: remains held.
3. Failed task without explicit candidate recovery authorization or with unknown effects: no retry or new task identity.
4. Two concurrent refill attempts yield at most one eligible queue item and no overlapping claim.
5. Unrelated approved work remains claimable while one candidate is awaiting review.
6. Inference unavailable does not erase the readiness result or change approval/queue rows in report mode.
7. Reconcile state totals against a known 372-row snapshot; report version/time and count pending, failed, held, and verified independently.

Rollback for any future implementation: revert only the candidate code and leave the existing queue schema, historical receipts, approvals, and service settings unchanged.
