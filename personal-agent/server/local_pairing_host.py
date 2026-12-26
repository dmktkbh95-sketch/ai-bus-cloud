"""Interactive, local-only device pairing using HARU's configured owner.

No network route, token disclosure, credential lookup or OS permission changes.
The user must run the CLI with the same already-configured HARU account
environment and type an exact challenge on the local console. A wrong account
will not match in the actual HARU host; successful binding is not an action grant.
"""
from pathlib import Path
import hashlib
import hmac
import json
import os
import platform
import sqlite3
import sys
from local_device_enrollment import DeviceEnrollment, OWNER

def local_console_available():
    return (platform.system()=="Darwin" and sys.stdin.isatty() and sys.stdout.isatty()
            and not any(os.environ.get(k) for k in ("SSH_CONNECTION","SSH_TTY","SSH_CLIENT")))

def pair_configured_local_owner(path, configured_owner, *, local_console, confirm):
    def report(state):return {"state":state,"action_authorized":False}
    if type(configured_owner) is not str or not OWNER.fullmatch(configured_owner):
        return report("configured_owner_required")
    if local_console is not True or not callable(confirm):
        return report("local_console_required")
    try:
        path=Path(path)
        if not path.is_file() or path.is_symlink():return report("enrollment_unavailable")
        store=DeviceEnrollment(path)
        row=store.get()
    except (OSError,ValueError,RuntimeError,sqlite3.Error):
        return report("enrollment_unavailable")
    if not row or row["state"]!="pending_owner_binding":
        return report("binding_not_available")
    digest=hashlib.sha256(json.dumps([row["device_id"],row["consent_digest"],configured_owner],
                                     separators=(",",":")).encode()).hexdigest()
    challenge="PAIR "+digest[:12]
    prompt=("Pair this enrolled "+row["architecture"]+" Mac (device ending "
            +row["device_id"][-6:]+") to the configured local HARU owner? "
            +"This does not grant remote actions. Type "+challenge+" to confirm: ")
    try:answer=confirm(prompt)
    except (EOFError,KeyboardInterrupt,OSError):return report("confirmation_cancelled")
    if type(answer) is not str or not answer.isascii() or not hmac.compare_digest(answer,challenge):
        return report("confirmation_cancelled")
    def verify(owner,device,binding):
        return (owner==configured_owner and device==row["device_id"]
                and hmac.compare_digest(binding,digest))
    try:bound=store.bind(configured_owner,row["device_id"],verify)
    except (OSError,ValueError,RuntimeError,sqlite3.Error):return report("binding_failed")
    return report("bound" if bound else "binding_not_available")
