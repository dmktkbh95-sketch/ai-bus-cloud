# Local remote-device status

`GET /api/local-device/status` is read-only and explicitly authenticated even
on a tokenless development server (which is denied). Requests must originate
from a loopback peer with a loopback Host, no foreign Origin and no parameters.
It is unavailable without host-admin-provided private absolute paths in
`HARU_LOCAL_DEVICE_DB` and `HARU_LOCAL_DEVICE_STATUS`. Do not use client input
to select these paths; no database or monitor file is created. The current
authenticated owner must match a bound enrollment. Missing, revoked and other
owner records are indistinguishable. Only fixed pairing/monitor/permission
labels are returned; device IDs, hashes, paths, tokens and raw content are
never returned. Stale, stopped, malformed, oversized or insecure files are
unavailable; false or unknown permission is not ready. `permission_ready`
only indicates fresh local monitor-reported Accessibility; it is not verified
execution capability or permission to act. `remoteActionsEnabled` and
`executionAuthorized` are always false even if a monitor claims otherwise.
This is a view-only endpoint, not a control endpoint or remote network tunnel.
No live configuration or permission is modified by this change.

Expected response shape: ok, pairing, monitor, accessibility (true/false/null),
screenRecording (true/false/null), focus, remoteActionsEnabled=false,
executionAuthorized=false. No identifiers or timestamps are returned.

The monitor writer must atomically publish a regular, owner-only 0600 file
inside an owner-only directory. Existing monitor files with group/other mode
bits are deliberately rejected, even if the surrounding directory is private.
Configure the writer securely before opting in; do not weaken this reader.
