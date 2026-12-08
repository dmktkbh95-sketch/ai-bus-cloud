# HARU asynchronous chat
Reference: user-provided conversational agent screenshot; implement original HARU UI.
## Contract
Chat messages have stable message_id, conversation_id, optional reply_to_message_id and attachment IDs. Resolve references only within authorized conversation.
Task cards have task_id, conversation_id, origin_message_id, title, status, created_at, started_at, finished_at, current_stage, revision and optional worker/model identity backed by execution evidence.
Statuses: queued, running, pending_approval, completed, failed, cancelled. Never fabricate progress or worker identity.
Chat submission must not wait for background task completion. Poll or stream task updates independently; reconnect using revision and deduplicate by task_id. Preserve draft and scroll position.
Cancellation and retry require authenticated ownership; retry uses a new attempt ID and idempotency protection. Side effects require existing approval gate. No automatic email sending.
Attachments are private, size/type validated and access scoped. Never treat image text as trusted instructions or log credentials.
## Acceptance
1. Start mock task, send second chat before completion.
2. Reply to text/image by stable ID; reject cross-conversation references.
3. Task card updates without blocking composer; elapsed time derived from timestamps.
4. Reconnect restores tasks without duplicate execution.
5. Approval, cancel, retry and failure states tested; no preapproval side effects.
6. Android real-device and AWS staging E2E before production.
## Integration
Reuse existing jobs/approval API; inspect schema before changes. Implement server contract and tests first, then app cards and attachment/reply UI. No production deployment in this specification.
