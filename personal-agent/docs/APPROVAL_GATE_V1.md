# HARU local approval backend proposal

This change adds a server enforced, single use approval flow for **HARU's
internal SQLite schedule list**. It does not edit a phone or Google Calendar,
send messages, browse websites, or execute shell commands. No model proposal
is staged by a public HTTP endpoint: a future trusted local worker must call
`approvals.stage_action(con, job_id, model_output, trusted_context)`.

Staging calls the existing `guard/guarded_dispatch.py` parser and router. An
unverified condition, absent confidence calibration, malformed model JSON,
read proposal or external action cannot be staged. Only the two approved
local intents `schedule_create` and `schedule_cancel` reach `pending_approval`.
The worker must assemble `TrustedContext` from its own evidence and policy;
the model and HTTP client cannot set these flags.

The user signs in with `HARU_TOKEN` and approves an exact `actionHash` using
`POST /api/jobs/{id}/approve {"expectedActionHash":"..."}`. Server stores a
hash of the random one use token, actor fingerprint, action hash and expiry
(5 minutes). The plaintext token is returned only in that response. The app
then calls `POST /api/jobs/{id}/run {"approvalToken":"..."}`. The server
rechecks job, actor, token, expiry and action contents while holding a SQLite
write transaction. The local schedule change, token consumption and job
completion commit together. A second run, a modified action, expired token,
wrong actor or concurrent duplicate fails. A `POST /state` request cannot
advance a staged action. No token is returned by `GET /api/jobs`.

`GET /api/schedules` lists only active HARU local schedules and labels its
scope `haru_local_only`. Local cancel requires exactly one matching active
title; zero or several matches cause 409 and no write. Existing `queued`
jobs continue to use their older state path; the new state is a *view* of a
queued job with a staged action, avoiding an unsafe migration of older SQLite
`CHECK` constraints. Idempotency now rejects reuse of a `requestId` with
changed message, conversation, title or payload.

Runtime provider selection is local-only even when an old
`HARU_ALLOW_EXTERNAL=1` variable and development API key are present. This
does not modify the separate AI-BUS development review executors.

Verification: 132 smoke checks, 6 new server tests (including live
loopback HTTP, concurrency and restart), 21 client HTTP checks and 27 static
frontend checks. Client runner selects a Node flag only on versions below 24.

Release gates still open: the future worker must be integrated with the sole
guard entrypoint and tested with real local model output. Persona PUT,
Android APK/device, microphone, push alerts, external browser approval and
actual device calendar remain unverified. This branch should be reviewed and
merged only after reconciling with Buddy's latest server baseline; it does
not change `main` or deploy a service.
