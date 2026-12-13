# Original backlog readiness report
Ten coordinated changes: exact 372/78 denominator and package recheck; digest-bound scope mapping; protected scope detection; consistent read-only queue snapshot; queue payload drift detection; matching task/attempt/review evidence; dependency-chain evidence closure; active path and unknown-effect blocking; per-package and reason counts; bounded candidate IDs and local CLI with no raw prompts/receipts. This is a conservative operator diagnostic, not a claim scheduler or independent acceptance. Current scope is required for reviewed chain counts, so revoked scope may reduce reported evidence. No approval changes or host deployment. Seven synthetic regression tests.

## Reconciling failed work

`reason_counts` assigns one primary reason to each original task. The separate
`failed_queue_rows` object describes only original tasks whose current queue
state is `failed`, including rows held behind missing scope or predecessor
evidence. Both `by_primary_reason` and `by_code` partition the same `total`.
Each breakdown sums to that total. Adding these counts to the 372 primary
reasons would double-count work.

For example, ten tasks with primary reason `failed` and one failed task
waiting for predecessor evidence give eleven failed rows. A previous failure
on a currently ready task is excluded. Unknown or missing codes appear as
`other` to keep free-form details out of the report. A failure count never
authorizes retry or changes approval, completion or dispatch state.
