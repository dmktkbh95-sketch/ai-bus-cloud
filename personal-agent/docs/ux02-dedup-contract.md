# UX-02-1 dedup

Identity is owner + verified external namespace + external ID; aliases require explicit verified mapping. Never merge on display name alone.

Acceptance fixtures (synthetic): same ID across channels deduplicates; same name different IDs stays separate; replay is idempotent; cross-owner mapping rejected.

Implementation, tests and independent review are separate stages. No personal/company data, paid calls, automatic email or deployment.
