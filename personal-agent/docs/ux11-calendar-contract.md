# UX-11-1 calendar

Require confirmed event identity, timezone and start/end; dedup by verified provider ID or explicit user-confirmed identity; no write without approval.

Acceptance fixtures (synthetic): duplicate provider ID suppressed; ambiguous timezone blocks; invalid duration rejected; changed event requires fresh approval.

Implementation, tests and independent review are separate stages. No personal/company data, paid calls, automatic email or deployment.
