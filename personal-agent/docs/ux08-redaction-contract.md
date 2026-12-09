# UX-08-1 redaction

Export only explicitly allowed fields; redact structured nested fields and reject unknown schema; scan output before release; no secret logs.

Acceptance fixtures (synthetic): nested secret absent; unknown field rejected; scan failure blocks; original remains unchanged.

Implementation, tests and independent review are separate stages. No personal/company data, paid calls, automatic email or deployment.
