# Offline evidence-based team recommendation

This extends the existing collaboration pilot, which returns unverified drafts and critiques, with a **separate operator-invoked comparison step**. It does not dispatch models, infer whether two models are independent, read any artifact, approve actions, change queue state, or merge/deploy. The input is assertion metadata only. A reviewer label and exact digest are binding fields, not proof that a real test ran or that its author is independent.

Run the comparison with an explicitly prepared synthetic or approved metadata packet:

```sh
python3 personal-agent/server/team_adjudication.py < packet.json
```

The CLI consumes at most 262,144 UTF-8 bytes from standard input and writes only JSON report metadata; invalid packets return exit code 2 and a generic error. It accepts no file paths or credentials and makes no network or provider requests. Do not put raw prompts, source files, customer data, keys or personal content in packet identifiers.

## Packet format

- `task_id`: bounded lowercase ASCII identifier.
- `criteria`: 1–20 required criterion IDs mapped to 64-character lowercase SHA-256 fixture digests; all candidates share the same required criteria.
- `proposals`: 2–12 distinct proposer-labelled entries (`proposal_id`, `proposer`, `candidate_digest`). Equal candidate digests are one candidate, not multiple endorsements.
- `reviews`: up to 480 evidence assertions (`review_id`, `task_id`, `candidate_digest`, `criterion_id`, `criterion_digest`, `reviewer`, `result`, `evidence_digest`). `result` is `pass`, `fail`, or `unknown`; each assertion identifies the exact candidate, test fixture, task and one run receipt. IDs and evidence digests cannot repeat. A reviewer label must not be a proposer label, but that is only a structural separation check. Verify real reviewer identities and run artifacts elsewhere.

The report is deterministic. Every criterion is surfaced as `reported_pass`, `reported_fail`, `evidence_missing_or_unknown`, or `conflicting_evidence` with supplied evidence digests and review IDs. Missing or contradictory evidence cannot be resolved by numerical majority. A conditional `recommend_for_review` appears only when one exact candidate is the sole all-reported-pass candidate and all alternatives have complete criteria with reported failures; ties, contradictory claims, and incomplete reports yield `needs_review`. Exact candidate agreement may be recorded as `agreement_for_review` only when all criteria report pass. The report always sets `independent_verification_performed`, `execution_authorized` and `approval_granted` to false. Do not feed its recommendation directly into an execution, policy, PR approval or merge path.

`python3 -m unittest -v test_haru_team_adjudication` verifies disagreement, source binding, candidate deduplication, missing/contradictory evidence, strict schema, and the actual CLI using synthetic fixtures only.
