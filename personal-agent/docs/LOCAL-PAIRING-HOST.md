# Interactive local host device binding (no remote actions)

Building on the local enrollment store, a device can be bound from a local
macOS console using the **same existing HARU_TOKEN configuration** that the
personal HARU host uses. The command authenticates the configured owner locally
by deriving the existing `conversation_owner()` identifier; it does not
independently prove a running server or account session. The future host must
require the same authenticated owner before any action. No token is accepted
in a command argument or printed, no remote HTTP listener or provider is started.

On the owner's Mac, from the personal HARU checkout and the established local
HARU configuration environment, invoke:

```text
python3 personal-agent/server/app.py --pair-local-device /path/to/owner-private/enrollment.sqlite
```

The path must be an existing local owner-private database. The console must be
interactive, macOS, and not marked as SSH. No zero-token or external-bind
configuration is allowed. The owner must type the exact displayed confirmation;
there is no --yes switch. Declines and stale state leave the record pending.
A local OS owner with shell access remains trusted; this is not an independent
hardware-attestation mechanism. Neither registration nor pairing grants screen,
input, file, terminal, or other action permissions. No operation is executed and
no automatic restart or macOS permission change is performed.

Synthetic tests exercise the existing app CLI mode without a live server,
worker, real credentials or actual action.
