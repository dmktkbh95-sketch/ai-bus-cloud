# Sprint 2 integration review
Source: user-supplied Gemini draft, not a verified repository diff.
Do not deploy the draft before these gates pass.
- Explicitly verify credential_policy.authorize return contract; deny false or unknown.
- Bind approval to authoritative current job revision, authenticated principal, exact action and origin; atomically consume.
- OTP: validate origin and session immediately before fill and submission; enforce TTL and atomic receive/claim; purge expired secrets.
- Queue: use separate connections and transactions; fence every mutation by worker, token, revision, unexpired lease and cancellation state; check rowcount; persist event atomically.
- Never reclaim uncertain external effects for automatic replay. Reconcile first. Enforce max attempts on expired lease recovery.
- SSE: authenticated replay and live polling with bounded batches and terminal close.
- Budget: use shared daily/monthly ledger and provider caps; no new paid resource without approval.
- Fix test 24: issue approval for actual enqueued job ID, not default j1. Add adversarial concurrent connection tests.
- Test real policy module, not just fake; verify native Android stack before UI integration.
- No automatic email sending. No company data.
- Existing approval ledger remains authoritative; no parallel production ledger or migration until schema inspection.
Status: review only; tests, merge and deployment not executed.
