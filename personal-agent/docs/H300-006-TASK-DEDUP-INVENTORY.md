# H300-006: task deduplication inventory

Read-only on staging `0d1889613a74bc1829f462b30553ff065033f943`. No scope, runtime, or database changes.

- Canonical intake rejects repeated task IDs or package mapping errors (`server/canonical_backlog_intake.py:24–71`). Policy catches local ID collisions and same-ID catalog digest drift (`server/development_approval_policy.py:55–73`).
- The durable queue serializes admission and uniquely indexes non-null dedup keys (`server/durable_task_queue.py:185–225`). It no-ops identical same-ID input and detects dedup key conflicts (`:256–281`).
- The 372 original rows carry no dedup key. Approval binds paths/tests, not cross-ID identity (`server/autonomous_code_loop.py:50–80`). The five H300-016–020 / H300-221–225 title/text pairs span different groups and phases. Keep both records; require an explicit equivalence decision rather than silently dropping them.
- Runtime resolution rejects duplicate catalog IDs but does not reject repeated approval rows at the same point (`:57–75`). The separate candidate read-only diagnostics rejects repeat approved IDs; keep validation consistent before doing any writes.
- A key conflict raises in the admission transaction and rolls back unrelated batch writes. This currently protects atomicity; distinguishing an isolated conflict before batch writes is a future contract decision, not permission to partially admit unsafe input.

Next H300-007: define product/task identity separately from phase and retry identity; if it is unclear, do not collapse. Verify same-input no-op, repeated approval rows, catalog digest drift, distinct phases, and conflicting identities. This inventory does not admit tasks or attest completed review.
