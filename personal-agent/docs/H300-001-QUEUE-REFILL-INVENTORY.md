# H300-001: queue refill inventory

Scope: inspect the existing queue, record gaps and sources. No runtime provider calls, approval changes, retries, queue writes, deployments, or merge. Input code: staging `0d1889613a74bc1829f462b30553ff065033f943`.

- `server/haru_mac_development.py:471–499`: canonical intake happens before probing inference if enabled; the admit-only branch stops before model calls.
- `server/autonomous_code_loop.py:50–84`: admission requires an exact approval/catalog digest match and nonempty approved files and tests. The original catalog is not a dispatch allowlist.
- `server/durable_task_queue.py:122–181,229–234`: refill and stall relief already exist for approved, dependency-ready work. Building a second producer would not address the observed issue.
- `server/canonical_readiness_report.py:51–105`: read-only reconciliation matches the original 372 records against approved scope, queue state and independent evidence.

Mac read-only snapshot, 2026-12-13 10:34 KST: 78 packages / 372 original records, 359 without matching scope, 13 matching scope. Of the 13, 10 failed, 2 lack current completion evidence, and 1 lacks predecessor evidence. No ready canonical work. The raw primary queue separately has 11 failed rows because one is classified by its dependent evidence gate in the canonical report. Raw failure codes: 5 isolated tests failed, 3 rejected model outputs, 2 invalid Python outputs, 1 verified local candidate rejected. Historical completion states are not equivalent to current review-chain evidence. These measurements are not approvals.

Validation: ran the 21 durable queue unit tests in an isolated exact-staging file snapshot. All passed. No mutation of Mac production queue.

Next contract (H300-002) should distinguish treatment for missing scope, failed source/test attempts, and missing predecessor/completion evidence. Each recovery remains independently bounded, tied to exact task and authorized paths/tests, and must not invent completion evidence. Do not open an automatic retry lane just because source counts are large.
