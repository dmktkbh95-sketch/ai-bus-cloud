# Lease-bound local handoff observation

`create_offer` creates an opaque unique PING identifier for one exact task,
revision, currently leased attempt, sender and intended recipient. Hold the
frozen offer locally; do not accept offers, revisions, clocks or lease tokens
from a provider or shared workboard. The wire PING contains metadata only.
Never export the offer object, nonce, local worker identifier or token.

`observe_handoff` verifies the revision and current lease, reads only the exact
PING and bounded ACK snapshot, rejects conflicting evidence, and rechecks the
lease before reporting receipt. Missing, stale, malformed and unavailable
evidence are distinct states. The queue is not mutated and receipts are not
execution authority, queue completion or provider-identity verification.
The queue and bus are separate stores: this is a point-in-time read, never
permission to act. Actual execution still requires its original atomic
approval/lease pathways. No provider network calls or HTTP routes are added.

Tests use synthetic local queue and bus databases. Real Muse/Gemini identities
and unattended scheduling are not proven by this code.
