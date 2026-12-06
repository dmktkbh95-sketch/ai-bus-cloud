# HARU host read probe: approval package

Status: **review only**. No AWS role, SSM document, API, or production service was changed by this package.

The existing `HaruGithubReadOnly` GitHub OIDC job has independently verified STS identity, the exact running Sydney EC2 instance, and SSM Online. It cannot run host commands. Before making any change, inspect whether a restricted host-read document and role already exist. Reuse them only if their actual trust, document version, and effective permissions match this scope.

If a new path is necessary and the owner approves it, create a **separate** `HaruGithubAppInspect` OIDC role, using the exact personal-repository `main` branch trust policy in `trust-policy.json`. Compare it with the working `HaruGithubReadOnly` role before applying. Attach only `iam-policy.json`. Create a private SSM **Command** document named `HaruAppReadProbe` from `ssm-document.json` and pin version `1` in the workflow. Review the document content and version before use. Set the repository variable `HARU_AWS_INSPECT_ROLE_ARN` to this exact role ARN. Do not extend the existing role, enable `StartSession`, permit `AWS-RunShellScript`, expose any port, or put credentials in the repository or output.

The workflow compares the canonical JSON of the pinned version with the committed source before issuing any command. A mismatch fails closed.

This probe returns only two service active states and loopback HTTP status codes. A 200 from unauthenticated health is **not** evidence of authenticated chat, memory, work, or approval. A successful probe cannot supply the private HTTPS app origin or establish pairing. Those require a separate backend review and device test. Do not run on a host until the owner approves the new role/document and confirms this is the intended instance.

Security limitation: AWS documents `ssm:GetCommandInvocation` without resource-level scope. Its required `Resource: "*"` permits reading the result of any command whose ID is known in the account, even though this role has no command-list permission. If that read scope is unacceptable, do not grant the role; choose a different reviewed evidence channel.

Rollback: delete `HARU_AWS_INSPECT_ROLE_ARN`, then remove only the new `HaruGithubAppInspect` role and `HaruAppReadProbe` document after checking for other consumers. The running server, database, worker, and existing read-only role are untouched.

References: AWS Run Command IAM resource restrictions; Systems Manager service authorization reference; SSM Command document schema 2.2.
