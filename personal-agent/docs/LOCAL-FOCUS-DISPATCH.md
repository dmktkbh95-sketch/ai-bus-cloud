# Restricted local focus handoff without generic IPC

This local-only, owner-private SQLite handoff reuses the existing device
binding, validated Hammerspoon plan and one-time grant. The first supported
named operation is only Calculator focus. The grant is consumed in the same
SQLite transaction as enqueueing an exact dispatch; a separate atomic claim
and irreversible confirm are required before any physical effect. The expiry
is at most ten seconds and never exceeds the original grant expiry. No retries
can replay a previously claimed or executing dispatch.

Future visibly local Hammerspoon host wiring must check fresh Accessibility
permission, current authenticated owner/device, emergency stop, and call
confirm immediately before invoking the fixed named action. The host must
report provider-reported success or unknown, not infer an external effect.
No operation, Hammerspoon configuration, remote route, setting change, shell,
raw Lua or provider call is enabled by this module. No screen or keystroke
collection is added. Tests use synthetic data and no real application action.
