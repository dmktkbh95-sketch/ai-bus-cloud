"""UX-08: a bounded, offline public JSON projection with exact verification.

The host must provide an independently reviewed public policy (field names
and allowed values), never model-supplied policy. This is not a generic PII
detector, image/PDF redactor, or publication authorization. No IO occurs.
"""
import json
import re
import unicodedata

_FIELD = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")


def _safe_scalar(value):
    return (type(value) is bool
            or (type(value) is int and -(2**53 - 1) <= value <= 2**53 - 1)
            or (type(value) is str and len(value) <= 128
                and all(unicodedata.category(ch) not in ("Cc", "Cf", "Cs") for ch in value)))


def project(record, policy):
    """Return deterministic JSON bytes of approved fields only, or no artifact.

    Exact scalar types and values are required; arbitrary free text, nested
    values and extra fields are never copied. Errors contain no input values.
    """
    if type(policy) is not dict or not 1 <= len(policy) <= 64:
        raise ValueError("invalid_policy")
    for key, allowed in policy.items():
        if (type(key) is not str or not _FIELD.fullmatch(key)
                or type(allowed) is not tuple or not 1 <= len(allowed) <= 64
                or not all(_safe_scalar(value) for value in allowed)):
            raise ValueError("invalid_policy")
    if type(record) is not dict:
        raise ValueError("invalid_record")
    projected = {}
    for key, allowed in policy.items():
        if key not in record:
            raise ValueError("missing_public_field")
        value = record[key]
        if not _safe_scalar(value):
            raise ValueError("unapproved_value")
        for public_value in allowed:
            if type(value) is type(public_value) and value == public_value:
                projected[key] = public_value
                break
        else:
            raise ValueError("unapproved_value")
    return json.dumps(projected, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def verify(candidate, record, policy):
    """Check exact canonical bytes; extra data, whitespace or stale values fail."""
    if type(candidate) is not bytes:
        return False
    try:
        return candidate == project(record, policy)
    except ValueError:
        return False
