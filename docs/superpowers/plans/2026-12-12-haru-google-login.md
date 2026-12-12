# HARU Google Login Implementation Plan
> Use executing-plans and TDD; do not deploy as part of the isolated change.

Goal: Replace Android server-token entry with Google login for the approved owner.
Architecture: Native Credential Manager calls backend challenge and exchange, behind explicit config. Backend validates signed claims and provides an expiring chat-scoped session.
Spec: docs/superpowers/specs/2026-12-12-haru-google-login.md

- Red/green service tests: disabled config, owner+audience+issuer, unverified email, expired or reused nonce, session expiry and admin-route denial.
- Wire scope checks and public login endpoints, run old HTTP contracts.
- Wire Android Credential Manager + Base44 button and mock transport tests; no real account or deployment until isolated behavior passes.
- Verify signed build and real Google project client/owner in an approved test environment; no production rollout.
