# HARU isolated queue probe v2 (candidate)

This probe is limited to the personal HARU collaboration mailbox. The 2026-12-06 host report identified the isolated worker account and mailbox path; the current deployed schema has not been independently checked. No other database, task body, provider log, credentials, or production service is accessed. The SSM document has no custom parameters.

- `pending` counts queued mailbox rows. `running` counts unexpired leases, not proof that a model is generating.
- Missing DB, unrecognized schema/rows or read failure returns nulls, not zero. A leased row whose lease deadline is missing or malformed also returns null counts; valid expired leases are excluded.
- The reviewed mailbox schema does not track job timestamps. The probe does not fabricate them from lease expiry or file mtime. If valid integer start stamps are available they are surfaced; a mailbox submission never proves verified completion, so completion time remains null without a verified source.
- Local suite: `python3 -B docs/haru-queue-probe/test_queue_probe.py -v`. It tests immutable input contents, no task output, schema failure, lease boundaries and exact SSM embedding.

## Enable only through the existing AWS administrator

Register the checked-in JSON as version 2 of the existing private `HaruAppReadProbe` without changing the default version, role, trust policy, worker configuration or permissions. If the next allocated version is not 2, stop and review the workflow pin separately. Do not update version 1. The manual workflow is restricted to the same repository, main and instance. It verifies the actual AWS account and canonical JSON before running the fixed version once and accepts no task content in output. Do not dispatch it until version 2 exists and matches. Role that ran v1 can inspect/run the document only; it cannot register a version.

No automatic triggers, model calls, redeploys, restarts, or queue writes.
