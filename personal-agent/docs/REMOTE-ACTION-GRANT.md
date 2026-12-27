# Exact local remote-action approval (focus only)

The owner-private device enrollment database now also stores one-use focus
grants. Device registration and pairing are not grants. A trusted local host
must supply current authenticated owner/device and an explicit confirmation
of the exact validated Hammerspoon focus plan. No model, Drive text, or LIVE
BUS ACK can provide this confirmation. No credential or raw command is stored.

The approved plan includes the owner, device, bundle allowlist target and
unique request ID in its canonical digest. A grant expires after at most 120
seconds, is consumed atomically in the same database as the current bound
device, and cannot be reissued for the same request ID. Revocation or a wrong
owner, digest, stale time or already-consumed grant fails closed. The focus
adapter uses its existing explicit stop and target checks. Future host wiring
must recheck current authorization and stop conditions immediately before
invoking an operation; a consumed receipt is not proof of an external effect.

No public API, daemon, actual approval, credential setup, macOS permission
change or real application launch is added. The synthetic integration test
uses the existing focus adapter with a fake subprocess and demonstrates that
only one exact approved plan can reach it.
