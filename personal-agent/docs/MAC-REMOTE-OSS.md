# Personal Intel Mac remote-control foundation (OSS first)

Use Hammerspoon 1.1.1 (MIT licensed) as a separate local automation engine. Its
official archive digest is pinned in the adapter; the application bundle is
verified for notarization, signature, developer team, version and x86_64. No
binary is included in this repository. The release requires macOS 13 or newer.

- https://github.com/Hammerspoon/hammerspoon/releases/tag/1.1.1
- https://github.com/Hammerspoon/hammerspoon/blob/master/LICENSE
- https://www.hammerspoon.org/docs/hs.application.html
- https://www.hammerspoon.org/docs/hs.ipc.html

Current slice: a local application-launch/focus adapter with fixed Hammerspoon
API calls, strict local bundle allowlist, owner/device-bound plan digest and
host-provided one-time approval consumption. Backend/static verification and
accessibility state are checked without prompting. Timeouts produce an unknown
outcome, never a retry. A true backend response is a provider report, not
independent confirmation of what appears on screen.

No remote listener, automatic login, permission changes, external requests or
persistent service is installed by this code. The LIVE BUS remains metadata-only.
The existing approval engine must be wired to the trusted host before use.
Do not enable Hammerspoon IPC without explicit local opt-in; it exposes a
general local CLI, so no network or shared-document pathway may forward raw Lua.
Never disable macOS SIP, Gatekeeper, TCC, secure input or other protections.

Next slices: scoped screen observation with owner-granted screen recording;
input/window automation with visible sessions, exact app/target confirmation
and local stop; file operations confined to approved roots with preview and
undo; terminal restricted to named operations and existing approval/sandbox
mechanisms; device pairing and revocation; activity/audit UI. Arbitrary remote
shell, clipboard capture, password capture and unattended broad public access
are not defaults. RustDesk (AGPL-3.0) is a separate human remote-screen candidate
for explicit pairing and security review, not embedded or enabled by HARU.
