# Local device enrollment (separate from action approval)

Use the standard SQLite storage already used by HARU. One owner-private local
database holds a random device ID, architecture, consent receipt digest and
state. It never contains a hardware serial, credential, OS permission or
remote-action grant. The enrollment record is pending after owner consent; a
trusted authenticated host must verify and consume a distinct exact pairing
approval to bind the device to an authenticated HARU owner. No remote endpoint,
open port or daemon is introduced. A binding is not permission to execute an
action. Revocation is permanent for the current record; no automatic reset.

A Hammerspoon action must still independently pass the existing owner/device,
target allowlist, per-action consent, expiry and emergency-stop checks.
Use the local trusted host to call these methods, not a model, Drive document
or LIVE BUS message. Synthetic tests cover denied pairing, ownership isolation,
revocation, idempotency and private path safeguards.
