"""Atomic no-overwrite bound reply writer for HARU mailbox.

replies/<token>.json must never be written directly (crash exposes
a partial file) and never overwritten or reprocessed. The reply
directory is pinned component-by-component (parent/final symlinks
rejected); the canonical JSON is written to an O_EXCL tmp in the
pinned directory, fsynced, then published with os.link (fails if
target exists), tmp unlinked, directory fsynced. A directory
substituted at the path can never receive the write, and identity
recheck after publish reports REJECT_UNSAFE_PATH on replacement.

Execution-bound only: job_id, execution_id and a result_digest
equal to bound_digest_v2(token, kind, job, execution, ok, result)
are all required. Unbound/partial/v1-digest writes are malformed.
Token/kind are validated strictly (fullmatch, hashable kind)
before any path is built; malformed inputs never raise.
No network, no telegram sending.
"""
import hmac
import json
import os
import uuid

from haru_mailbox_bound_digest import (
    DIGEST_VERSION, bound_digest_v2, valid_execution_id, valid_job_id)
from haru_mailbox_gate import valid_digest, valid_kind, valid_token
from haru_mailbox_pinned import PinnedDir

MAX_REPLY_BYTES = 1_000_000
WRITTEN = "written"
ALREADY_EXISTS = "already_exists"
REJECT_MALFORMED = "reject_malformed"
REJECT_UNSAFE_PATH = "reject_unsafe_path"


def _canonical_reply_bytes(token, kind, status, result,
                           job_id=None, execution_id=None,
                           result_digest=None):
    if not valid_token(token) or not valid_kind(kind):
        return None
    if status != "ok" or result is None:
        return None
    if not (valid_job_id(job_id) and valid_execution_id(execution_id)
            and valid_digest(result_digest)):
        return None
    expected = bound_digest_v2(token, kind, job_id, execution_id,
                               status, result)
    if expected is None or not hmac.compare_digest(expected,
                                                    result_digest):
        return None
    payload = {"token": token, "kind": kind, "job_id": job_id,
               "execution_id": execution_id, "status": status,
               "error_code": None, "result": result,
               "digest_version": DIGEST_VERSION,
               "result_digest": result_digest}
    try:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
        data = text.encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        return None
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
    try:
        pinned = PinnedDir(replies_dir)  # must exist; no creation
    except (OSError, TypeError, ValueError):
        return REJECT_UNSAFE_PATH
    try:
        if not pinned.identity_intact():
            return REJECT_UNSAFE_PATH
        name = token + ".json"
        if os.path.lexists(os.path.join(pinned.path, name)):
            # Existence hint only; the link below is authoritative.
            try:
                os.stat(name, dir_fd=pinned.fd, follow_symlinks=False)
                return ALREADY_EXISTS
            except OSError:
                pass
        tmp = ".reply-" + uuid.uuid4().hex + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | os.O_NOFOLLOW, 0o600, dir_fd=pinned.fd)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.link(tmp, name, src_dir_fd=pinned.fd,
                        dst_dir_fd=pinned.fd, follow_symlinks=False)
            except FileExistsError:
                return ALREADY_EXISTS
            os.fsync(pinned.fd)
        except OSError:
            return REJECT_UNSAFE_PATH
        finally:
            try:
                os.unlink(tmp, dir_fd=pinned.fd)
            except OSError:
                pass
        if not pinned.identity_intact():
            return REJECT_UNSAFE_PATH
        return WRITTEN
    finally:
        pinned.close()
