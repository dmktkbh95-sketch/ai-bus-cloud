"""Execution-bound, TOCTOU-safe mailbox commit point (isolated).

Wires the mailbox DONE gate into one commit path. No default paths:
the caller supplies replies_dir, ledger and registry, so importing
or calling this can never touch the real host queue by accident.
Tests use temp dirs only. Activation/publication stay HOLD; this
module alone does not enable any runtime path.

Execution-bound: an ok commit REQUIRES token+kind+job_id+
execution_id. The digest v2 binds all of them plus status+canonical
result. The trusted ledger records the expected bound digest
first-record-wins BEFORE publishing, DONE is emitted only after
re-reading the published file and matching ledger + done registry.
Partial binding writes nothing. Legacy unbound replies/ledger
entries are conflicts, never DONE: issue a new token.

TOCTOU: replies_dir is pinned component-by-component
(O_NOFOLLOW|O_DIRECTORY chained by dir_fd; parent and final
symlinks rejected). All writes go through the pinned fd, so a
directory substituted at the path can never receive the write.
Path identity (dev/ino) is rechecked before recording, before
publishing and before DONE; replacement at any point is BLOCKED,
never DONE. Callers with a symlinked path prefix (macOS /tmp,
/var) must pass the resolved real path.

Error replies require job+execution identity, are saved with the
same first-write-wins rule, record no digest and can never be
DONE. Invalid inputs (incl. newline suffixes, unhashable kind,
unpaired surrogates) write nothing and never raise.
"""
import hmac
import json
import os
import stat
import uuid
from dataclasses import dataclass
from typing import Optional

from haru_mailbox_bound_digest import (
    DIGEST_VERSION, bound_digest_v2, valid_execution_id, valid_job_id)
from haru_mailbox_done_registry import ACCEPT_IDEMPOTENT, ACCEPT_NEW
from haru_mailbox_expected_digest_ledger import DigestConflict, LedgerCorrupt
from haru_mailbox_gate import (canonical_result_bytes, valid_digest,
                               valid_kind, valid_token)
from haru_mailbox_pinned import PinnedDir

MAX_REPLY_BYTES = 1_000_000


@dataclass(frozen=True)
class CommitOutcome:
    done: bool                 # True only after record->publish->check
    phase: str                 # "DONE" or "BLOCKED"
    reason: str                # machine-readable detail
    digest: Optional[str] = None
    reply_path: Optional[str] = None
    idempotent: bool = False


def _blocked(reason, digest=None, reply_path=None, idempotent=False):
    return CommitOutcome(False, "BLOCKED", reason, digest, reply_path,
                         idempotent)


def _read_existing(pinned, name):
    """Read a regular file relative to the pinned reply directory."""
    try:
        info = os.stat(name, dir_fd=pinned.fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            return None, "existing_reply_symlink"
        if not stat.S_ISREG(info.st_mode):
            return None, "existing_reply_corrupt"
        raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                      dir_fd=pinned.fd)
        with os.fdopen(raw, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return None, "existing_reply_corrupt"
            raw_data = fh.read(MAX_REPLY_BYTES + 1)
            if len(raw_data) > MAX_REPLY_BYTES:
                return None, "existing_reply_corrupt"
            data = json.loads(raw_data.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None, "existing_reply_corrupt"
    if not isinstance(data, dict):
        return None, "existing_reply_corrupt"
    return data, None


def _publish(pinned, name, payload):
    """O_EXCL tmp in pinned dir -> fsync -> os.link publish (never
    overwrites) -> dir fsync. Returns 'created'|'exists'."""
    tmp = ".reply-" + uuid.uuid4().hex + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | os.O_NOFOLLOW, 0o600, dir_fd=pinned.fd)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, name, src_dir_fd=pinned.fd,
                    dst_dir_fd=pinned.fd, follow_symlinks=False)
        except FileExistsError:
            return "exists"
        os.fsync(pinned.fd)
        return "created"
    finally:
        try:
            os.unlink(tmp, dir_fd=pinned.fd)
        except OSError:
            pass


def _reply_matches(reply, token, kind, job_id, execution_id, digest):
    claimed = reply.get("result_digest")
    return (
        reply.get("token") == token and reply.get("kind") == kind
        and reply.get("job_id") == job_id
        and reply.get("execution_id") == execution_id
        and reply.get("status") == "ok"
        and reply.get("error_code") is None
        and reply.get("digest_version") == DIGEST_VERSION
        and valid_digest(claimed)
        and hmac.compare_digest(claimed, digest)
        and bound_digest_v2(token, kind, job_id, execution_id, "ok",
                            reply.get("result")) == digest)


def commit_reply(replies_dir, ledger, registry, token, kind, result,
                 job_id=None, execution_id=None, status="ok",
                 error_code=None, expected_bound_digest=None,
                 _after_pin_hook=None, _after_publish_hook=None):
    """Commit one execution-bound mailbox reply.

    ledger: ExpectedDigestLedger (record_bound/expected_bound).
    registry: DoneRegistry (classify/submit_done).
    Hooks exist only so tests can simulate replacement races.
    Reasons: committed, idempotent_committed, error_reply_saved,
    invalid_input, digest_mismatch, bound_conflict,
    registry_conflict, record_failed, unsafe_path,
    directory_replaced, save_failed, conflict_existing_reply,
    existing_reply_corrupt, existing_reply_symlink,
    done_check_failed.
    """
    is_ok = status == "ok" and error_code is None
    # Validate everything before any write. Partial binding invalid.
    if not (valid_token(token) and valid_kind(kind)
            and valid_job_id(job_id)
            and valid_execution_id(execution_id)):
        return _blocked("invalid_input")
    digest = bound_digest_v2(token, kind, job_id, execution_id,
                             status, result) if is_ok else None
    if is_ok and digest is None:
        return _blocked("invalid_input")
    if expected_bound_digest is not None and (
            not is_ok or not valid_digest(expected_bound_digest)
            or not hmac.compare_digest(expected_bound_digest, digest)):
        return _blocked("digest_mismatch", digest=digest)
    if is_ok and registry.classify(job_id, execution_id, digest) \
            not in (ACCEPT_NEW, ACCEPT_IDEMPOTENT):
        return _blocked("registry_conflict", digest=digest)

    reply = {"token": token, "kind": kind, "job_id": job_id,
             "execution_id": execution_id, "status": status,
             "error_code": error_code, "result": result}
    if is_ok:
        reply["digest_version"] = DIGEST_VERSION
        reply["result_digest"] = digest
    try:
        payload = json.dumps(reply, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False
                             ).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError):
        return _blocked("invalid_input")
    if len(payload) > MAX_REPLY_BYTES:
        return _blocked("invalid_input")

    try:
        path = os.path.join(os.fspath(replies_dir), f"{token}.json")
    except (TypeError, ValueError, OSError):
        return _blocked("unsafe_path", digest=digest)
    name = f"{token}.json"
    # Pin every component; parent/final symlink fails here.
    try:
        pinned = PinnedDir(replies_dir, create_final=True)
    except (OSError, TypeError, ValueError):
        return _blocked("unsafe_path", digest=digest, reply_path=path)
    try:
        if _after_pin_hook is not None:
            _after_pin_hook()
        if not pinned.identity_intact():
            return _blocked("directory_replaced", digest=digest,
                            reply_path=path)
        # Record expected bound digest BEFORE publishing (first wins).
        if is_ok:
            try:
                ledger.record_bound(token, kind, job_id, execution_id,
                                    digest)
            except DigestConflict:
                return _blocked("bound_conflict", digest=digest,
                                reply_path=path)
            except (LedgerCorrupt, OSError):
                return _blocked("record_failed", digest=digest,
                                reply_path=path)
            if not pinned.identity_intact():
                return _blocked("directory_replaced", digest=digest,
                                reply_path=path)
        # Publish through the pinned fd only.
        try:
            saved = _publish(pinned, name, payload)
        except OSError:
            return _blocked("save_failed", digest=digest,
                            reply_path=path)
        idempotent = saved == "exists"
        if _after_publish_hook is not None:
            _after_publish_hook()
        if not pinned.identity_intact():
            return _blocked("directory_replaced", digest=digest,
                            reply_path=path, idempotent=idempotent)
        existing, err = _read_existing(pinned, name)
        if err is not None:
            return _blocked(err, digest=digest, reply_path=path,
                            idempotent=idempotent)
        if not is_ok:
            existing_result = canonical_result_bytes(
                existing.get("result"))
            same = all(existing.get(k) == reply.get(k) for k in
                       ("token", "kind", "job_id", "execution_id",
                        "status", "error_code")) and \
                existing_result is not None and \
                existing_result == canonical_result_bytes(result)
            if not same:
                return _blocked("conflict_existing_reply",
                                reply_path=path, idempotent=idempotent)
            return _blocked("error_reply_saved", reply_path=path,
                            idempotent=idempotent)
        if not _reply_matches(existing, token, kind, job_id,
                              execution_id, digest):
            return _blocked("conflict_existing_reply", digest=digest,
                            reply_path=path, idempotent=idempotent)
        # Ledger + registry must both agree before DONE.
        if ledger.expected_bound(token, kind) != {
                "job_id": job_id, "execution_id": execution_id,
                "digest": digest}:
            return _blocked("done_check_failed", digest=digest,
                            reply_path=path, idempotent=idempotent)
        if registry.submit_done(job_id, execution_id, digest) \
                not in (ACCEPT_NEW, ACCEPT_IDEMPOTENT):
            return _blocked("registry_conflict", digest=digest,
                            reply_path=path, idempotent=idempotent)
        if not pinned.identity_intact():
            return _blocked("directory_replaced", digest=digest,
                            reply_path=path, idempotent=idempotent)
        return CommitOutcome(
            True, "DONE",
            "idempotent_committed" if idempotent else "committed",
            digest, path, idempotent)
    finally:
        pinned.close()


def verify_committed(replies_dir, ledger, registry, token, kind,
                     job_id, execution_id):
    """DONE check: pinned re-read + ledger bound entry + registry
    record must all agree. A commit that lost the registry race
    (registry_conflict) can never verify. Legacy unbound
    replies/entries, symlink paths and replaced directories all
    fail closed."""
    if not (valid_token(token) and valid_kind(kind)
            and valid_job_id(job_id)
            and valid_execution_id(execution_id)):
        return False
    expected = ledger.expected_bound(token, kind)
    if not expected or expected.get("job_id") != job_id \
            or expected.get("execution_id") != execution_id:
        return False
    if registry.classify(job_id, execution_id, expected["digest"]) \
            != ACCEPT_IDEMPOTENT:
        return False
    try:
        pinned = PinnedDir(replies_dir)
    except (OSError, TypeError, ValueError):
        return False
    try:
        reply, err = _read_existing(pinned, f"{token}.json")
        if err is not None or not pinned.identity_intact():
            return False
        return (_reply_matches(reply, token, kind, job_id,
                               execution_id, expected["digest"])
                and pinned.identity_intact())
    finally:
        pinned.close()
