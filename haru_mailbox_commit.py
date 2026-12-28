"""Commit-point adapter: wire record_result into the mailbox reply save.

Isolated preparation for the Dot-local mailbox commit point
(~/.haru-telegram/wake-signal/muse/replies/<token>.json on the real
host). This module has NO default path: the caller must supply
replies_dir and a ledger, so importing/calling it can never touch the
real host queue or ledger by accident. Tests use temp dirs only.

Commit order (fixed, fail-closed):
  1. Atomically save replies/<token>.json (tmp in same dir + fsync +
     os.link create-if-absent + dir fsync). First write wins: an
     existing identical reply is an idempotent no-op, an existing
     different/corrupt/symlink reply is a conflict and is never
     overwritten or deleted.
  2. ledger.record_result(token, kind, result) records the expected
     digest on the trusted side. If recording raises, returns None,
     or conflicts, DONE is impossible (outcome.done is False) even
     though the reply file exists; the file is left in place for
     quarantine/retry, never silently removed. Retrying the identical
     result re-attempts recording (crash-between-1-and-2 recovery);
     retrying a different result is rejected at step 1.
  3. Re-read the reply from disk and ledger.check_done(...) against
     the recorded digest. Only then may the caller emit DONE.

Error replies (status != "ok" or error_code set) are saved atomically
with the same first-write-wins rule but record no digest and can
never be DONE. Invalid token/kind/result writes nothing at all.
Execution kinds are rejected; they need separate approval.
"""
import json
import os
import stat
import uuid
from dataclasses import dataclass
from typing import Optional

from haru_mailbox_expected_digest_ledger import DigestConflict
from haru_mailbox_gate import READ_KINDS, result_digest, valid_token


@dataclass(frozen=True)
class CommitOutcome:
    done: bool                 # True only after save -> record -> check
    phase: str                 # "DONE" or "BLOCKED" (relay_line phases)
    reason: str                # machine-readable detail, see commit_reply
    digest: Optional[str]      # recorded/expected digest when known
    reply_path: Optional[str]  # replies/<token>.json when applicable
    idempotent: bool = False   # reply file already existed identically


def _blocked(reason, digest=None, reply_path=None, idempotent=False):
    return CommitOutcome(False, "BLOCKED", reason, digest, reply_path,
                         idempotent)


def _open_reply_dir(directory, create=False):
    if create:
        os.makedirs(directory, exist_ok=True)
    return os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


def _same_directory(directory, fd):
    try:
        current = os.stat(directory, follow_symlinks=False)
        opened = os.fstat(fd)
        return stat.S_ISDIR(current.st_mode) and (
            current.st_dev, current.st_ino) == (opened.st_dev, opened.st_ino)
    except OSError:
        return False


def _read_existing(fd, name):
    """Read a regular file relative to the pinned reply directory."""
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            return None, "existing_reply_symlink"
        if not stat.S_ISREG(info.st_mode):
            return None, "existing_reply_corrupt"
        raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(raw, "r", encoding="utf-8") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return None, "existing_reply_corrupt"
            data = json.load(f)
    except (OSError, ValueError):
        return None, "existing_reply_corrupt"
    if not isinstance(data, dict):
        return None, "existing_reply_corrupt"
    return data, None


def _same_reply(existing, reply):
    """Identical commit? Legacy files without result_digest still match
    on token/kind/status/error_code/result; a claimed digest that
    disagrees with the result is a conflict, not a match."""
    for field in ("token", "kind", "status", "error_code"):
        if existing.get(field) != reply.get(field):
            return False
    if result_digest(existing.get("result")) != result_digest(reply["result"]):
        return False
    claimed = existing.get("result_digest")
    if claimed is not None and claimed != reply.get("result_digest"):
        return False
    return True


def _atomic_save_no_clobber(directory_fd, name, reply):
    """Publish relative to the pinned directory, never following a symlink."""
    tmp = ".reply-" + uuid.uuid4().hex + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                 0o600, dir_fd=directory_fd)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(reply, f, ensure_ascii=False, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, name, src_dir_fd=directory_fd,
                    dst_dir_fd=directory_fd, follow_symlinks=False)
        except FileExistsError:
            return "exists"
        os.fsync(directory_fd)
        return "created"
    finally:
        try:
            os.unlink(tmp, dir_fd=directory_fd)
        except OSError:
            pass


def commit_reply(replies_dir, ledger, token, kind, result,
                 status="ok", error_code=None):
    """Commit one mailbox reply in save -> record -> DONE-check order.

    ledger must provide record_result(token, kind, result) -> digest
    and check_done(token, kind, reply) -> bool (ExpectedDigestLedger).
    Reasons: committed, idempotent_committed, error_reply_saved,
    invalid_input, conflict_existing_reply, existing_reply_corrupt,
    existing_reply_symlink, record_failed, digest_conflict,
    done_check_failed.
    """
    # Validate before any write: bad token (incl. path traversal),
    # non-read kind, or an ok-reply without a digestible result.
    if not valid_token(token) or kind not in READ_KINDS:
        return _blocked("invalid_input")
    is_ok = status == "ok" and error_code is None
    digest = result_digest(result) if is_ok else None
    if is_ok and (digest is None or not result
                  or (isinstance(result, str) and not result.strip())):
        return _blocked("invalid_input")

    reply = {"token": token, "kind": kind, "status": status,
             "error_code": error_code, "result": result}
    if is_ok:
        reply["result_digest"] = digest
    path = os.path.join(replies_dir, f"{token}.json")

    # Pin the directory for save and existing-file comparison.
    try:
        directory_fd = _open_reply_dir(replies_dir, create=True)
        try:
            name = f"{token}.json"
            saved = _atomic_save_no_clobber(directory_fd, name, reply)
            idempotent = saved == "exists"
            if idempotent:
                existing, err = _read_existing(directory_fd, name)
                if err is not None:
                    return _blocked(err, reply_path=path)
                if not _same_reply(existing, reply):
                    return _blocked("conflict_existing_reply", reply_path=path)
            if not _same_directory(replies_dir, directory_fd):
                return _blocked("save_failed", reply_path=path)
        finally:
            os.close(directory_fd)
    except OSError:
        return _blocked("save_failed", reply_path=path)

    if not is_ok:
        return _blocked("error_reply_saved", reply_path=path,
                        idempotent=idempotent)

    # Step 2: record expected digest. Failure here => DONE impossible,
    # reply file stays for identical-retry recovery / quarantine.
    try:
        recorded = ledger.record_result(token, kind, result)
    except DigestConflict:
        return _blocked("digest_conflict", digest=digest, reply_path=path,
                        idempotent=idempotent)
    except Exception:
        return _blocked("record_failed", digest=digest, reply_path=path,
                        idempotent=idempotent)
    if recorded != digest:
        return _blocked("record_failed", digest=digest, reply_path=path,
                        idempotent=idempotent)

    # Step 3: DONE check against what is actually on disk.
    if not verify_committed(replies_dir, ledger, token, kind):
        return _blocked("done_check_failed", digest=digest, reply_path=path,
                        idempotent=idempotent)
    return CommitOutcome(
        True, "DONE",
        "idempotent_committed" if idempotent else "committed",
        digest, path, idempotent)


def verify_committed(replies_dir, ledger, token, kind):
    """DONE check re-reading replies/<token>.json from disk.

    Missing/corrupt/symlink/tampered file, or no recorded digest,
    all fail closed. Never trusts a digest carried in the file.
    """
    if not valid_token(token) or kind not in READ_KINDS:
        return False
    try:
        fd = _open_reply_dir(replies_dir)
        try:
            reply, err = _read_existing(fd, f"{token}.json")
            if err is not None:
                return False
            return bool(ledger.check_done(token, kind, reply)) and _same_directory(replies_dir, fd)
        finally:
            os.close(fd)
    except OSError:
        return False
