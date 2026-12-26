# Private local permission monitor writer

This is an offline host integration component, not a live installer or remote
control interface. A trusted, locally configured status monitor may call
`write_monitor(path, active=..., accessibility=..., screen_recording=..., now=...)`
with observed boolean permissions and an integer Unix timestamp. The only file
name accepted is `permissions.json` in an existing private directory.

Each complete status JSON is atomically replaced at mode 0600. The known
legacy 0644 snapshot can be replaced only if it is an owner-owned regular file
with a single link and bounded size; writable-by-others or special files are
rejected. The reader continues to require private permissions and a fresh
timestamp. No status flag authorizes any action. The writer always emits
`remote_action_enabled: false`.

The active monitor, app permissions, existing server configuration and local
device pairing are not changed by adding this module. Connecting an installed
monitor to the writer is a separate owner-approved setup step.
