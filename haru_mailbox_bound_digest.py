"""Bound result digest for HARU mailbox DONE gate (isolated, pure stdlib).

ChatGPT cycle1/2 verdict (2026-12-27, adopted by Muse): hashing the
result body alone lets a previous execution's reply be replayed for a
re-run of the same job (token/status still match). The digest must bind
job_id + execution_id + status + canonical result, and the expected
digest must come from the trusted ledger side, never from the reply.
execution_id is a uuid4 (cycle3: no persistent monotonic counter, which
collides after restart; uuid4 is an identifier, not authentication).
No I/O, no network, no telegram sending.
"""
import hashlib
import hmac
import json
import re
import uuid

from haru_mailbox_gate import READ_KINDS, canonical_result_bytes, valid_digest, valid_token

_JOB_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def valid_job_id(job_id):
    return isinstance(job_id, str) and bool(_JOB_ID.match(job_id))


def valid_execution_id(execution_id):
    if not isinstance(execution_id, str):
        return False
    try:
        parsed = uuid.UUID(execution_id)
    except (ValueError, AttributeError, TypeError):
        return False
    # Canonical lowercase hyphenated uuid4 only; reject aliases
    # (uppercase, braces, no-hyphen) and non-v4 versions.
    return parsed.version == 4 and str(parsed) == execution_id


def haru_mailbox_bound_digest(job_id, execution_id, status, result):
    """SHA-256 over job/execution/status + canonical result, or None.

    Length-prefixed fields so no field-boundary ambiguity; status is
    bound so an ok-digest can never validate a different status.
    """
    if not valid_job_id(job_id) or not valid_execution_id(execution_id):
        return None
    if status != "ok":
        return None
    data = canonical_result_bytes(result)
    if data is None or not data or data in (b"null", b'""', b"[]", b"{}"):
        return None
    h = hashlib.sha256()
    for field in (job_id.encode(), execution_id.encode(), status.encode()):
        h.update(len(field).to_bytes(4, "big"))
        h.update(field)
    h.update(len(data).to_bytes(8, "big"))
    h.update(data)
    return h.hexdigest()


def is_done_bound(token, kind, job_id, execution_id, reply,
                  expected_bound_digest=None):
    """DONE gate v2: echo + job/execution echo + bound digest match.

    Fail-closed on any missing/malformed field. A reply from a previous
    execution (stale execution_id or a digest bound to it) is rejected
    even when token/kind/status/result all match.
    """
    if not valid_token(token) or kind not in READ_KINDS:
        return False
    if not valid_job_id(job_id) or not valid_execution_id(execution_id):
        return False
    if not valid_digest(expected_bound_digest):
        return False
    if not isinstance(reply, dict):
        return False
    if reply.get("token") != token or reply.get("kind") != kind:
        return False
    if reply.get("job_id") != job_id:
        return False
    if reply.get("execution_id") != execution_id:
        return False
    if reply.get("status") != "ok" or reply.get("error_code") is not None:
        return False
    result = reply.get("result")
    if not (bool(result)
            and (not isinstance(result, str) or bool(result.strip()))):
        return False
    actual = haru_mailbox_bound_digest(job_id, execution_id, "ok", result)
    if actual is None:
        return False
    if not hmac.compare_digest(actual, expected_bound_digest):
        return False
    claimed = reply.get("result_digest")
    if claimed is not None:
        if not valid_digest(claimed):
            return False
        if not hmac.compare_digest(claimed, expected_bound_digest):
            return False
    return True
