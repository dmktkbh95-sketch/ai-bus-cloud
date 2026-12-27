# HARU independent development worker

This unit is opt-in. The currently deployed HARU services need no changes for local testing.

## Dependency inventory

| Previously required | HARU replacement |
| --- | --- |
| Operator SSH helper, local host fingerprints and operator session | Installation through an authorized AWS account, then fixed GitHub OIDC and SSM status checks. Routine worker ticks need no SSH session. |
| Worker scheduler, provider rotation configuration and API environment | Durable rotation across explicitly configured HARU Ollama models on the same EC2 instance. A distinct local review model is required. This release does not replace the deployed provider roster. |
| Existing budget database and billing reconciliation | Shared ledger readback when its schema and path are verified. This worker has no paid execution path. Usage outside this worker still belongs to the canonical ledger and is reported as unknown if the ledger is unavailable. |
| Backlog publication and manual workflow guidance | The existing PR #46–48 candidate catalog and digest-bound approval manifest. The queue rejects revoked tasks, expires stale leases and refuses replay while external effects are unknown. |
| GitHub user credential, SSH agent or another agent's GitHub session | Repository-scoped HARU GitHub App installation tokens refreshed by the service. Install only in the personal repository using the permission manifest. |
| Review handoff and progress summaries | Separate local model reviews the exact Draft HEAD after authenticated GitHub readback. The durable receipt releases dependent work. A loopback dashboard reports queue states, error categories, costs and reviewed results by model. |

The automated review is a HARU review recorded against the GitHub artifact in the queue, not a GitHub approval or deployment authorization. It requires a different configured model from the author and rejects an artifact that moves during review. Ambiguous effects remain blocked for reconciliation instead of repeating the call or opening a second PR.

## AWS and GitHub bootstrap

1. Have an operator with AWS configuration rights register the private fixed `HaruIndependentProbe` command document v1 and create a separate same-named OIDC role. Use the exact existing main-branch trust in `docs/haru-app-inspect/trust-policy.json` and the limited policy in `docs/haru-independent-probe/iam-policy.json`. The probe only reports the unit, the service user's bwrap status and the dashboard HTTP code. The existing fixed read role lacks IAM and document registration actions. `GetCommandInvocation` requires a wildcard resource. The workflow accepts no shell parameters.
2. Register the HARU GitHub App using `docs/haru-independent-probe/github-app.json` and select only `dmktkbh95-sketch/ai-bus-cloud` when installing it. Load its private key into the service credential store at `/etc/haru-dev/github-app.pem`, owned by root. Do not put keys or tokens in the approval file, repository, logs or chat.
3. Before activation, stage the reviewed checkout under `/var/lib/haru-dev/source`, owned by a dedicated `haru-dev` user. Set the remote to the personal repository HTTPS URL and fetch the approved base ref. Stage two distinct installed Ollama models reachable on `127.0.0.1:11434`, `bwrap`, `git`, `gh`, OpenSSL and Python. Optional author rotation supports repeated `--author-model` arguments. The unit's default operator configuration has one author and one reviewer.
4. Own the catalog, approval manifest and `worker.env` under `/etc/haru-dev` as root and allow the dedicated service user to read the required configuration. The environment file supplies `HARU_AUTHOR_MODEL`, `HARU_REVIEW_MODEL`, `HARU_GITHUB_APP_ID`, and `HARU_GITHUB_INSTALLATION_ID`, all non-secret values. Expose the shared ledger only after verifying its schema and granting dedicated read access using the supported `--budget-db` path. The unit and the application launch no paid calls.
5. With installation approval, start the dedicated unit and use the pinned probe. Observe the actual bwrap execution, one approved task, the GitHub Draft, model evidence, tests, independent receipt and follow-up assignment. An absent service account or binary is reported separately from a rejected namespace. Confirm the observed last tick, costs and worker errors on the dashboard at `127.0.0.1:8790` from the authenticated host. No public listener is required.

Request operational approval after isolated validation. Start the 24-hour observation window only after that approval. Record UTC start and end, availability, stuck leases, reviewed results and reserved or actual costs. A restart does not erase queue state or model dispatch reservations.

## macOS verification

Use a dedicated development checkout with the reviewed candidate, an existing private GitHub App installation, and the same catalog and scoped approval format as the Linux worker. Use a Python.org framework installation and the existing local Ollama models. The macOS runner starts only if its sandbox blocks loopback sockets, checkout writes and reads outside its allowed directories. Tests run with a cleared environment and the approved test file pattern. Linux still runs tests under bubblewrap.

The LaunchAgent template under `deploy/macos` uses the installed Ollama app. Install `ollama-login.sh` outside the source checkout, substitute its absolute path for `OLLAMA_LOGIN_SCRIPT`, and load the plist into the user's GUI launchd domain. It checks the fixed local Ollama endpoint at login and every minute. It does not change any model downloads or expose a network listener.

The development service checks for both configured models before it claims work. With an empty digest-bound approval manifest it stays idle. A missing manifest leaves it blocked. Previously revoked rows remain available for inspection but do not consume the capacity reserved for approved tasks. A pending review retains its file scope while unrelated approved work can start. Keep one owner of the SQLite queue on local storage. The Mac and EC2 service databases remain separate until an authenticated shared queue is provisioned.

The dashboard's completed count includes only tasks with recorded independent approval. The hourly count uses approved reviews recorded during the preceding 60 minutes. Earlier completed rows are preserved in the total and lack a timestamp for the hourly rate.
