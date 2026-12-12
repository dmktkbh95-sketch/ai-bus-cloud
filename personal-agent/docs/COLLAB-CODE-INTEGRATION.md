# Collaboration worker integration

Call `run_approved_code_task()` from the existing host scheduler with a dedicated `DurableQueue`, a digest-bound operator approval manifest, the isolated checkout and the host's existing scheduler and budget ledger. Schedule one tick per dispatch. Each tick checks the manifest before taking one lease. Keep every worker on this database on the same strict tick entry point. The older parallel loop is for isolated callers with their own queue policy.

The checkout needs its repository root and `personal-agent/server` on the Python import path. Fetch the reviewed `origin/haru/backlog-300` base into the isolated checkout before the tick, or explicitly configure another approved `haru/` base. Use a dedicated service user and private directories for the queue, worktrees, and evidence. The runner checks that both the fetch and push origins resolve to the HARU personal repository.

## Host adapters

- `scheduler.select(task)` selects an existing provider and model and returns a `ModelRoute` with the maximum cost in integer KRW. Selection does not dispatch. A zero cost route requires verified free availability.
- `scheduler.reserve_free(call_id, route)` atomically reserves verified free capacity in persistent host state and rejects duplicate call IDs. An ambiguous reservation or unavailable quota prevents dispatch.
- `scheduler.generate(call_id, route, task, source)` sends one bounded request using exactly the selected route and returns `ModelOutput` with file replacements and a provider request ID or a stable receipt digest. It has no retry or fallback. Send only the approved task and approved source files.
- Pass the host's shared budget ledger with the existing `reserve(call_id, provider, max_cost_krw, now=None)` and `uncertain(call_id)` contract. Paid calls default to disabled. The billing reconciler owns settlement and the existing daily and monthly caps. An ambiguous dispatch leaves the persistent reservation blocking further paid calls.

The runner writes the model receipt, test counts and log hashes, commit SHA and Draft PR URL to the isolated evidence directory and records the stages in the queue. Keep provider credentials, raw model requests and unfiltered host logs out of receipts.

## Independent review

The host obtains the pending artifact with `queue.pending_review()`. Fetch the Draft PR and review through authenticated GitHub access. Confirm the current HEAD, review commit, approved reviewer identity and PR author from GitHub before calling `record_independent_review()`. Pass the canonical PR URL, exact commit SHA and a stable review ID as evidence. The queue persists the review against that exact artifact and lease. A same-author review, changed artifact or outstanding unknown effect does not release the next task.

A successor with one prerequisite starts from the reviewed predecessor commit and targets its unchanged Draft branch. If a successor has several prerequisites, their reviewed commits must already be present in the approved staging base. The runner never merges prerequisite branches. A task removed from the current approval manifest cannot be leased, even if it was already queued.

The integration runs in an isolated checkout and opens Drafts on a staging branch. Verify the installed scheduler and ledger adapters, existing GitHub authentication, Linux `bwrap` and one approved task on the EC2 service account before requesting operational approval.
