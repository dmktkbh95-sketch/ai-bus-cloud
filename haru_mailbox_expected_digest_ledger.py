"""Expected result_digest record path for HARU mailbox (isolated).

Connects the trusted side to haru_mailbox_gate.is_done: when a result is
committed, record (token, kind, expected_result_digest) once; the DONE
check later looks the digest up by token+kind instead of trusting any
digest carried in the reply. This module never touches the real
approval/completion ledger or host queue; the store path is supplied
by the caller and tests use a temp dir.

Rules (fail-closed):
- Record only valid token, read kind, valid digest.
- First record wins: re-recording the same token+kind with a
  different digest is rejected (no overwrite); identical re-record
  is an idempotent no-op.
- Lookup of unknown/corrupt entries returns None, so is_done fails.
- Persistence is atomic tmp+rename JSON; a corrupt store file is
  never silently reset (load raises, caller must quarantine).
"""
import fcntl
import json
import os
import tempfile

from haru_mailbox_gate import READ_KINDS, is_done, result_digest, valid_digest, valid_token


class LedgerCorrupt(Exception):
    pass


class DigestConflict(Exception):
    pass


class ExpectedDigestLedger:
    def __init__(self, path):
        self.path = path
        self._entries = self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise LedgerCorrupt(str(exc)) from exc
        if not isinstance(data, dict):
            raise LedgerCorrupt("store is not an object")
        for key, entry in data.items():
            if not isinstance(entry, dict):
                raise LedgerCorrupt(f"entry {key!r} is not an object")
            token, kind, digest = entry.get("token"), entry.get("kind"), entry.get("digest")
            if (not valid_token(token) or kind not in READ_KINDS
                    or not valid_digest(digest) or key != f"{token}:{kind}"):
                raise LedgerCorrupt(f"entry {key!r} invalid")
        return data

    def _save(self):
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._entries, f, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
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

    def record_result(self, token, kind, result):
        """Commit path: derive digest from result, record once. Returns digest or None."""
        if not valid_token(token) or kind not in READ_KINDS:
            return None
        digest = result_digest(result)
        if digest is None or not result:
            return None
        return self.record_digest(token, kind, digest)

    def record_digest(self, token, kind, digest):
        if not valid_token(token) or kind not in READ_KINDS or not valid_digest(digest):
            return None
        key = f"{token}:{kind}"
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self._entries = self._load()
            existing = self._entries.get(key)
            if existing is not None:
                if existing["digest"] != digest:
                    raise DigestConflict(key)
                return digest
            self._entries[key] = {"token": token, "kind": kind, "digest": digest}
            self._save()
            return digest
        finally:
            os.close(fd)

    def expected_digest(self, token, kind):
        # Atomic replacement gives readers the latest complete snapshot.
        try:
            entries = self._load()
        except LedgerCorrupt:
            return None
        entry = entries.get(f"{token}:{kind}")
        return entry["digest"] if entry else None

    def check_done(self, token, kind, reply):
        """DONE check wired through the recorded expected digest."""
        return is_done(token, kind, reply, self.expected_digest(token, kind))
