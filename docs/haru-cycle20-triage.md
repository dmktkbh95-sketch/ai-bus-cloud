# HARU cycle20 held-PR triage (2026-12-27)

Basis: staging `8b65ef8` (after observed merges #275, #276). File lists read live
from each PR; existence checked against this worktree. No held PR was merged,
closed, or executed. Company/portfolio content was not read.

## #10 AI-BUS read-only pilot
- 14 PR files, 0 exist in staging, 14 new (standalone `aibus_haru_pilot/` lane).
- Verdict: ISOLATE. It is a separate pilot with its own daemon/model assumptions;
  porting would add a parallel lane, not fill a staging gap. Revisit only if the
  one-job pilot is explicitly wanted on staging.

## #12 document stream completion
- 3 PR files, 2 already exist in staging, 1 new test file only.
- Verdict: SELECTIVE-TEST candidate. The implementation surface is already in
  staging in evolved form; only the unified-candidate test may still add
  coverage. Do not merge the stacked branch itself.

## #13 Open WebUI document pipe
- 4 PR files, 3 already exist in staging, 1 new test file only. Stacked on #12.
- Verdict: SELECTIVE-TEST candidate after #12's test decision. No branch merge;
  Open WebUI runtime integration needs an explicit product decision.

## #15 Open WebUI schedule action
- 6 PR files, 2 exist in staging, 4 new (schedule integration + approvals module
  + test). Stacked on #5.
- Verdict: ISOLATE. It depends on the #5 stage_action/local-schedule bundle that
  was already judged dead-code on staging (no caller, different state model).
  Revisit only with a real schedule caller.

## #16 OSS integration inventory
- 30 PR files, all 30 already exist in staging, 0 new.
- Verdict: ABSORBED-CANDIDATE. Content surface is present; remaining value is
  only diff-level (staging versions evolved). Any EC2/deployment part stays
  held for an explicit decision; do not merge the branch.

## #18 evidence learning pilot
- 3 PR files, 0 exist in staging (workflow + pilot module + test). Stacked on #16.
- Verdict: HOLD. The workflow file would add CI surface and the pilot needs an
  explicit evidence-learning decision. No selective port without that decision.

## #6 offline P0 regression gate
- 3 PR files, all 3 already exist in staging, 0 new.
- Verdict: ABSORBED-CANDIDATE for file surface, but integration remains banned
  until the #5 verdict scope is settled. #5 token-hash slice passed and #275
  shadow slice merged; that is not a full #5 PASS, so #6 stays held.

## RC gate (staging, not main)
- Go requires: exact-head CI success, targeted tests for every changed module,
  full smoke pass, no approval/execution authority added, independent review
  recorded, and a named rollback point (previous staging SHA).
- No-go: any fail-open placeholder/ACK path, unbounded TTL, stale preview
  binding, invisible-text bypass, or unreviewed workflow/credential surface.
- main promotion stays banned until 병휘 explicitly decides it.

## Telegram mailbox hardening checklist (proposal only, cron unchanged)
- Fixed relay line: `[AI | token-prefix-6 | START/DONE/BLOCKED] one line`;
  no bot-to-bot replies, no raw text/full token/personal data in Telegram.
- Offline backoff 1m -> 5m -> 15m with a separate liveness check; auto-resume
  on reconnect (already 병휘's decision), backlog deduplicated by reply file.
- Atomic reply write (temp + rename), strict token regex + kind enum, rejected
  items recorded without execution, observability fields
  (received_at, ack_at, status, error_code, latency_ms).
- Scope expansion (atomic write, rejected records, JSONL log) needs 병휘
  approval before applying to the live mailbox cron.
