"""Duplicate-DONE registry for HARU mailbox gate (isolated, stdlib).

A repeated DONE for the same job is accepted idempotently only when
execution_id AND bound digest both match the first record; any other
repeat (different execution = stale replay, different digest =
substituted result) is a conflict and rejected. First record wins;
records are never overwritten. Storage is a PinnedJsonStore
(dir_fd pinning, O_NOFOLLOW, flock + reload under lock), so stale
instances and concurrent writers cannot both win, and a
substituted/symlinked store path fails closed. A corrupt store
fails closed on every submission. No network, no sending.
"""
import os

from haru_mailbox_bound_digest import valid_execution_id, valid_job_id
from haru_mailbox_gate import valid_digest
from haru_mailbox_pinned import PinnedJsonStore, StoreConflict

ACCEPT_NEW = "accept_new"
ACCEPT_IDEMPOTENT = "accept_idempotent"
REJECT_CONFLICT = "reject_conflict"
REJECT_MALFORMED = "reject_malformed"


def classify_done(existing, job_id, execution_id, digest):
    """Decide a DONE submission against the existing record (or None).
    Malformed inputs (newline suffixes, unhashable/non-str types)
    return REJECT_MALFORMED, never raise."""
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


def _valid_records(data):
    if not isinstance(data, dict):
        return False
    for job_id, rec in data.items():
        if (not valid_job_id(job_id) or not isinstance(rec, dict)
                or set(rec) != {"execution_id", "digest"}
                or not valid_execution_id(rec.get("execution_id"))
                or not valid_digest(rec.get("digest"))):
            return False
    return True


class DoneRegistry:
    """JSON file of job_id -> {execution_id, digest}, first-record-wins."""

    def __init__(self, path):
        self.path = os.fspath(path)
        directory = os.path.dirname(os.path.abspath(self.path))
        self._store = PinnedJsonStore(directory,
                                      os.path.basename(self.path))

    def close(self):
        self._store.close()

    def classify(self, job_id, execution_id, digest):
        """Verdict without recording (pre-publish conflict check)."""
        if classify_done(None, job_id, execution_id, digest) \
                == REJECT_MALFORMED:
            return REJECT_MALFORMED
        try:
            data = self._store.read()
        except StoreConflict:
            return REJECT_CONFLICT
        if not _valid_records(data):
            return REJECT_CONFLICT
        return classify_done(data.get(job_id), job_id, execution_id,
                             digest)

    def submit_done(self, job_id, execution_id, digest):
        if classify_done(None, job_id, execution_id, digest) \
                == REJECT_MALFORMED:
            return REJECT_MALFORMED

        def op(data):
            if not _valid_records(data):
                return REJECT_CONFLICT
            verdict = classify_done(data.get(job_id), job_id,
                                    execution_id, digest)
            if verdict == ACCEPT_NEW:
                data[job_id] = {"execution_id": execution_id,
                                "digest": digest}
            return verdict

        try:
            return self._store.transact(op)
        except (StoreConflict, OSError):
            return REJECT_CONFLICT
