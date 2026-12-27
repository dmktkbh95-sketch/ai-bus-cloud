"""Atomic no-overwrite reply writer for HARU mailbox (isolated, stdlib).

ChatGPT cycle4 verdict adopted: replies/<token>.json must never be
written directly (crash exposes a partial file) and never overwritten
or reprocessed. Write canonical JSON to a same-directory O_EXCL tmp,
fsync, then publish with os.link (fails if target exists, unlike
rename which would silently overwrite), unlink tmp, fsync directory.
Token is validated before any path is built; a symlinked replies
directory or target is rejected. No network, no telegram sending.
"""
import json
import os
import tempfile

from haru_mailbox_bound_digest import valid_execution_id, valid_job_id
from haru_mailbox_gate import READ_KINDS, valid_digest, valid_token

MAX_REPLY_BYTES = 1_000_000
WRITTEN = "written"
ALREADY_EXISTS = "already_exists"
REJECT_MALFORMED = "reject_malformed"
REJECT_UNSAFE_PATH = "reject_unsafe_path"


def _canonical_reply_bytes(token, kind, status, result,
                           job_id=None, execution_id=None,
                           result_digest=None):
    if not valid_token(token) or kind not in READ_KINDS:
        return None
    if status != "ok" or result is None:
        return None
    payload = {"token": token, "kind": kind, "status": status,
               "error_code": None, "result": result}
    # Bound DONE fields are all-or-none: a partial binding would let a
    # reply look bound while the gate cannot verify it (fail closed).
    bound = (job_id, execution_id, result_digest)
    if any(v is not None for v in bound):
        if not (valid_job_id(job_id) and valid_execution_id(execution_id)
                and valid_digest(result_digest)):
            return None
        payload["job_id"] = job_id
        payload["execution_id"] = execution_id
        payload["result_digest"] = result_digest
    try:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return None
    data = text.encode("utf-8")
    if not data or len(data) > MAX_REPLY_BYTES:
        return None
    return data


def write_reply(replies_dir, token, kind, status, result,
                job_id=None, execution_id=None, result_digest=None):
    """Publish replies/<token>.json once. Returns a status string."""
    data = _canonical_reply_bytes(token, kind, status, result,
                                  job_id, execution_id, result_digest)
    if data is None:
        return REJECT_MALFORMED
    if not isinstance(replies_dir, (str, os.PathLike)):
        return REJECT_UNSAFE_PATH
    replies_dir = os.fspath(replies_dir)
    # Reject a symlinked/non-directory replies dir before touching it.
    try:
        st = os.lstat(replies_dir)
    except OSError:
        return REJECT_UNSAFE_PATH
    import stat
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return REJECT_UNSAFE_PATH
    target = os.path.join(replies_dir, token + ".json")
    # Token charset makes traversal impossible; verify anyway.
    if os.path.dirname(os.path.abspath(target)) != os.path.abspath(replies_dir):
        return REJECT_UNSAFE_PATH
    if os.path.lexists(target):
        return ALREADY_EXISTS
    fd, tmp = tempfile.mkstemp(dir=replies_dir, prefix=".reply-", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
        os.close(fd)
        fd = None
        try:
            os.link(tmp, target)  # atomic publish, never overwrites
        except FileExistsError:
            return ALREADY_EXISTS
        dir_fd = os.open(replies_dir, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        return WRITTEN
    except OSError:
        return REJECT_UNSAFE_PATH
    finally:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
