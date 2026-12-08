# Credential broker
Prefer OAuth and provider-supported session reuse. Use OS keystore or managed secrets service; never store plaintext passwords in SQLite, chat, Git, prompts, memory or telemetry.
Bind opaque credential references to user, exact origin, account identity and permitted purpose. Model receives status only. Trusted executor injects secrets directly into verified origin; reject redirects to other origins. User explicitly selects account and authorizes use; never guess alternate credentials or repeatedly attempt failed login.
MFA and CAPTCHA require user interaction; one-time inputs expire and are never persisted. Support revoke, logout, session expiry and audit without secret values. Separate browser sessions per account.
Test cross-origin denial, account mismatch, redaction, expiry, revocation, retry limits and concurrent session isolation. No actual credentials or screenshot account details in repository. No automatic email or unauthorized external submissions.
Implementation pending integration with existing approval and async action contracts.
