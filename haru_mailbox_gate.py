"""HARU telegram mailbox DONE/TTL gate (isolated, pure stdlib).

Implements the provisional spec narrowed in the Gemini discussion:
- DONE only when reply echoes token+kind, status == "ok",
  error_code is None, result is non-empty, and the canonical
  result SHA-256 matches the expected result_digest supplied by
  the trusted caller (ledger/request side), never a digest taken
  from the reply itself.
- TTL: probe 5 min, other read/research kinds 15 min, measured from
  seen_at (first detection), never from resume time.
- seen_at missing/corrupt -> fail-closed expired (never overwrite
  with current time, never reprocess; a new token is required).
- Execution kinds are rejected here; they need separate approval.
No I/O, no network, no telegram sending.
"""
import hashlib
import hmac
import json
import math
import re

_TOKEN = re.compile(r"^[0-9a-f]{24}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
READ_KINDS = {"probe", "review", "public_oss_research"}
TTL_SECONDS = {"probe": 300}
DEFAULT_TTL = 900
ERROR_CODES = {"expired", "invalid_kind", "save_unknown",
               "runtime_error", "token_mismatch"}


def valid_token(token):
    # fullmatch: "$" alone would accept a trailing newline.
    return isinstance(token, str) and bool(_TOKEN.fullmatch(token))


def valid_digest(digest):
    return isinstance(digest, str) and bool(_DIGEST.fullmatch(digest))


def valid_kind(kind):
    # isinstance first: unhashable kinds (list/dict) must fail closed,
    # not raise TypeError on set membership.
    return isinstance(kind, str) and kind in READ_KINDS


def canonical_result_bytes(result):
    """Canonical bytes for a result, or None if not canonically encodable.

    JSON with sorted keys, tight separators, no NaN/Infinity, UTF-8.
    Dict key order therefore cannot change the digest; any content
    substitution does. Non-JSON-serializable / circular / non-finite
    results return None (fail-closed at the gate).
    """
    try:
        text = json.dumps(result, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return None
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        return None  # unpaired surrogate: fail closed, never raise


def result_digest(result):
    """SHA-256 hex of the canonical result, or None if unencodable."""
    data = canonical_result_bytes(result)
    if data is None:
        return None
    return hashlib.sha256(data).hexdigest()


def ttl_for(kind):
    return TTL_SECONDS.get(kind, DEFAULT_TTL)


def classify_request(token, kind, seen_at, now):
    """Return 'ok', 'expired', or 'invalid_kind'. Fail-closed."""
    if not valid_token(token) or not valid_kind(kind):
        return "invalid_kind"
    if (not isinstance(seen_at, (int, float)) or isinstance(seen_at, bool)
            or not math.isfinite(seen_at)):
        return "expired"  # seen_at lost/corrupt: quarantine, new token
    if (not isinstance(now, (int, float)) or isinstance(now, bool)
            or not math.isfinite(now)):
        return "expired"
    if now < seen_at:  # clock skew: do not extend life
        return "expired"
    return "expired" if now - seen_at > ttl_for(kind) else "ok"


def is_done(token, kind, reply, expected_result_digest=None):
    """Legacy unbound DONE gate (deprecated; commit path uses
    haru_mailbox_bound_digest.is_done_bound v2): echo match + status ok + result bound to expected digest.

    expected_result_digest must come from the trusted side (the digest
    recorded when the job/result was committed), not from the reply:
    a substituted result carrying its own recomputed digest still fails.
    Missing/malformed/mismatched digest -> False (fail-closed), so old
    callers that pass no digest can no longer reach DONE.
    If the reply also carries a result_digest field it must match too.
    """
    if not valid_token(token) or not valid_kind(kind):
        return False
    if not valid_digest(expected_result_digest):
        return False
    if not isinstance(reply, dict):
        return False
    if reply.get("token") != token or reply.get("kind") != kind:
        return False
    if reply.get("status") != "ok":
        return False
    if reply.get("error_code") is not None:
        return False
    result = reply.get("result")
    if not (bool(result)
            and (not isinstance(result, str) or bool(result.strip()))):
        return False
    actual = result_digest(result)
    if actual is None:
        return False
    if not hmac.compare_digest(actual, expected_result_digest):
        return False
    claimed = reply.get("result_digest")
    if claimed is not None:
        if not valid_digest(claimed):
            return False
        if not hmac.compare_digest(claimed, expected_result_digest):
            return False
    return True


def relay_line(hhmm, ai_name, token, phase, kind):
    """One-line live relay format; token prefix is display-only."""
    if phase not in {"START", "DONE", "BLOCKED"}:
        raise ValueError("invalid phase")
    if not valid_token(token):
        raise ValueError("invalid token")
    if not valid_kind(kind):
        raise ValueError("invalid kind")
    return f"[{hhmm} | {ai_name} | {token[:6]} | {phase} | {kind}]"
