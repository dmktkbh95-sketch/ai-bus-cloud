# UX-01-1 canonical facts contract
A fact is scoped to a user and key, with immutable revision, value, source reference, observed time and verification state. Unverified candidates never replace a verified current fact. An explicit user correction creates a new revision, supersedes the previous current revision and invalidates dependent drafts/actions. No silent overwrites.
Writes use expected revision and an idempotency key; conflicting revisions fail closed. Reads return current verified value or explicit unknown. Before external action, recheck every referenced revision; stale actions require regeneration and fresh approval. Never automatically send email.
Acceptance fixtures (synthetic):
- verified A then unverified B: current remains A.
- explicit correction C at expected revision: current C; A retained in history.
- duplicate correction request: one revision only.
- concurrent stale expected revision: rejected.
- draft referencing A after correction C: blocked.
- missing provenance or cross-user reference: rejected.
- restart preserves revision history and invalidation.
Implementation and independent review are separate stages UX-01-2 through UX-01-4. No personal data, paid calls or deployment.
