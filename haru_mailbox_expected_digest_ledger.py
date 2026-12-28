"""Expected bound-digest record path for HARU mailbox (isolated).

Trusted side of the execution-bound DONE gate: when a result is
committed, record (token, kind, job_id, execution_id, digest v2)
once, BEFORE the reply is published; the DONE check later looks the
bound entry up by token+kind instead of trusting any digest carried
in the reply. Storage is a PinnedJsonStore (dir_fd pinning,
O_NOFOLLOW, flock + reload under lock), so stale instances cannot
overwrite each other and a substituted/symlinked store path fails
closed. The store path is supplied by the caller; tests use a temp
dir. This module never touches the real approval/completion ledger
or host queue.

Schema / legacy policy (fail-closed):
- Bound entry: {token, kind, job_id, execution_id, digest,
  digest_version: 2}. First record wins; a different job/execution/
  digest for the same token+kind is a DigestConflict (stale replay
  or substituted result), identical re-record is idempotent.
- Legacy unbound entry {token, kind, digest} (pre-v2) loads but is
  quarantined: it can never reach DONE and blocks bound recording
  for that token+kind. A new token must be issued.
- record_result/record_digest (legacy unbound recording) are
  deprecated and refuse to write; they return None.
- A corrupt store is never silently reset: load raises
  LedgerCorrupt and the caller must quarantine.
"""
import os

from haru_mailbox_bound_digest import (
    DIGEST_VERSION, is_done_bound, valid_execution_id, valid_job_id)
from haru_mailbox_gate import valid_digest, valid_kind, valid_token
from haru_mailbox_pinned import PinnedJsonStore, StoreConflict


class LedgerCorrupt(Exception):
    pass


class DigestConflict(Exception):
    pass


def _valid_entry(key, entry):
    if not isinstance(entry, dict):
        return False
    token, kind, digest = (entry.get("token"), entry.get("kind"),
                           entry.get("digest"))
    if (not valid_token(token) or not valid_kind(kind)
            or not valid_digest(digest) or key != f"{token}:{kind}"):
        return False
    if set(entry) == {"token", "kind", "digest"}:
        return True  # legacy unbound: loads, quarantined from DONE
    return (set(entry) == {"token", "kind", "job_id", "execution_id",
                           "digest", "digest_version"}
            and valid_job_id(entry.get("job_id"))
            and valid_execution_id(entry.get("execution_id"))
            and entry.get("digest_version") == DIGEST_VERSION)


class ExpectedDigestLedger:
    def __init__(self, path):
        self.path = os.fspath(path)
        directory = os.path.dirname(os.path.abspath(self.path))
        self._store = PinnedJsonStore(directory,
                                      os.path.basename(self.path))
        try:
            entries = self._store.read()
        except StoreConflict as exc:
            raise LedgerCorrupt(str(exc)) from exc
        for key, entry in entries.items():
            if not _valid_entry(key, entry):
                raise LedgerCorrupt(f"entry {key!r} invalid")

    def close(self):
        self._store.close()

    def _entries(self):
        try:
            entries = self._store.read()
        except StoreConflict as exc:
            raise LedgerCorrupt(str(exc)) from exc
        for key, entry in entries.items():
            if not _valid_entry(key, entry):
                raise LedgerCorrupt(f"entry {key!r} invalid")
        return entries

    def record_bound(self, token, kind, job_id, execution_id, digest):
        """Record expected bound digest once. Returns digest.

        Raises DigestConflict on a differing repeat (including a
        legacy unbound entry for the same token+kind) and
        LedgerCorrupt on a corrupt/replaced store.
        """
        if not (valid_token(token) and valid_kind(kind)
                and valid_job_id(job_id)
                and valid_execution_id(execution_id)
                and valid_digest(digest)):
            raise DigestConflict("invalid_bound_record")
        key = f"{token}:{kind}"
        entry = {"token": token, "kind": kind, "job_id": job_id,
                 "execution_id": execution_id, "digest": digest,
                 "digest_version": DIGEST_VERSION}

        def op(data):
            for k, e in data.items():
                if not _valid_entry(k, e):
                    raise LedgerCorrupt(f"entry {k!r} invalid")
            existing = data.get(key)
            if existing is not None:
                if existing != entry:
                    raise DigestConflict(key)
                return digest
            data[key] = entry
            return digest

        try:
            return self._store.transact(op)
        except StoreConflict as exc:
            raise LedgerCorrupt(str(exc)) from exc

    def expected_bound(self, token, kind):
        """Bound entry for token+kind, or None (unknown, legacy
        unbound, or corrupt: all fail closed)."""
        if not valid_token(token) or not valid_kind(kind):
            return None
        try:
            entry = self._entries().get(f"{token}:{kind}")
        except LedgerCorrupt:
            return None
        if entry is None or "job_id" not in entry:
            return None
        return {"job_id": entry["job_id"],
                "execution_id": entry["execution_id"],
                "digest": entry["digest"]}

    def expected_digest(self, token, kind):
        entry = self.expected_bound(token, kind)
        return entry["digest"] if entry else None

    def check_done(self, token, kind, reply):
        """DONE check wired through the recorded bound entry. Legacy
        unbound entries and replies never reach DONE."""
        entry = self.expected_bound(token, kind)
        if entry is None:
            return False
        return is_done_bound(token, kind, entry["job_id"],
                             entry["execution_id"], reply,
                             entry["digest"])

    # Deprecated legacy unbound recording: refuse to write. Existing
    # legacy entries stay quarantined; issue a new token instead.
    def record_result(self, token, kind, result):
        return None

    def record_digest(self, token, kind, digest):
        return None
