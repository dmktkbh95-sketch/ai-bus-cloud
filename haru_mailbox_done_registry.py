"""Duplicate-DONE registry for HARU mailbox gate (isolated, pure stdlib).

Pending ChatGPT cycle5 question, implemented fail-closed by Muse:
a repeated DONE for the same job is accepted idempotently only when
execution_id AND bound digest both match the first record; any other
repeat (different execution = stale replay, different digest =
substituted result) is a conflict and rejected. First record wins;
records are never overwritten. Persistence uses same-directory
tmp -> fsync -> atomic rename -> dir fsync (cycle4 verdict), so a
crash never exposes a partial registry. No network, no sending.
"""
import fcntl
import json
import os
import tempfile

from haru_mailbox_bound_digest import valid_execution_id, valid_job_id
from haru_mailbox_gate import valid_digest

ACCEPT_NEW = "accept_new"
ACCEPT_IDEMPOTENT = "accept_idempotent"
REJECT_CONFLICT = "reject_conflict"
REJECT_MALFORMED = "reject_malformed"


def classify_done(existing, job_id, execution_id, digest):
    """Decide a DONE submission against the existing record (or None)."""
    if not valid_job_id(job_id) or not valid_execution_id(execution_id):
        return REJECT_MALFORMED
    if not valid_digest(digest):
        return REJECT_MALFORMED
    if existing is None:
        return ACCEPT_NEW
    if not isinstance(existing, dict):
        return REJECT_CONFLICT
    if (existing.get("execution_id") == execution_id
            and existing.get("digest") == digest):
        return ACCEPT_IDEMPOTENT
    return REJECT_CONFLICT


class DoneRegistry:
    """JSON file of job_id -> {execution_id, digest}, first-record-wins."""

    def __init__(self, path):
        self.path = path
        self._records = self._load()

    def _load(self):
        try:
            with open(self.path, "rb") as fh:
                data = json.loads(fh.read().decode("utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, UnicodeDecodeError):
            return None  # corrupt: every submission fails closed
        if not isinstance(data, dict):
            return None
        for job_id, rec in data.items():
            if (not valid_job_id(job_id) or not isinstance(rec, dict)
                    or not valid_execution_id(rec.get("execution_id"))
                    or not valid_digest(rec.get("digest"))):
                return None
        return data

    def _save(self):
        directory = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".done-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(json.dumps(self._records, sort_keys=True).encode())
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            dfd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def submit_done(self, job_id, execution_id, digest):
        # Lock the containing directory, not the replaced JSON inode.
        # All cooperating writers reload under the same stable POSIX lock.
        directory = os.path.dirname(os.path.abspath(self.path))
        try:
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                self._records = self._load()
                if self._records is None:
                    return REJECT_CONFLICT
                verdict = classify_done(
                    self._records.get(job_id) if valid_job_id(job_id) else None,
                    job_id, execution_id, digest)
                if verdict == ACCEPT_NEW:
                    self._records[job_id] = {
                        "execution_id": execution_id, "digest": digest}
                    self._save()
                return verdict
            finally:
                os.close(fd)
        except OSError:
            return REJECT_CONFLICT
