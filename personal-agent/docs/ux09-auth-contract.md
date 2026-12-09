# UX-09-1 auth

User initiates auth; OTP transient and never persisted or logged; session scoped and expiry enforced; no bypass of provider verification.

Acceptance fixtures (synthetic): expired session denied; OTP absent from logs; wrong scope rejected; user cancellation clears pending state.

Implementation, tests and independent review are separate stages. No personal/company data, paid calls, automatic email or deployment.
