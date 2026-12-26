# Exact local focus host

The local host must already hold an authenticated owner, paired device, exact
approved Calculator dispatch ID and verified local platform callbacks. It
does not issue grants, choose arbitrary apps or accept remote commands.
`claim_exact` never falls back to another queued dispatch. The host checks
permission/stop before claim, at irreversible confirmation, and before the
fixed Calculator callback, and rechecks the bound device. The platform
callback must still enforce the last local check. It reports provider-reported
success or unknown only; no effect proof or automatic retry. A process crash
after irreversible confirmation is not a new approval. The older generic
queue consumer remains unchanged for compatibility; the exact host does not
use it. Synthetic tests exercise wrong target, wrong owner, replay, concurrent
claims, permission/revocation/expiry and callback failure without using a
real application, local credentials, device or live queue.
