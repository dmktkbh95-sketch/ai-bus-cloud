"""UX-16: read-only target selection from a trusted, scoped directory.

The host authenticates the directory snapshot and source evidence. Model
output is not a trusted directory, and resolution never authorizes an action.
"""
import unicodedata
from collections.abc import Mapping


def _norm(value):
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def resolve_target(query, rows, *, scope, target_type, verify_source):
    """Exact normalized label or ID only; ambiguous or unverifiable data blocks."""
    q = _norm(query)
    if not q or not isinstance(scope, str) or not scope.strip() or not isinstance(target_type, str) or not target_type.strip():
        return {"state": "invalid_query", "target_id": None}
    matched = {}
    unverified = False
    for row in rows:
        if not isinstance(row, Mapping):
            return {"state": "unknown", "target_id": None}
        if row.get("scope") != scope or row.get("target_type") != target_type:
            continue
        ident, label = row.get("target_id"), row.get("display_label")
        if q not in (_norm(ident), _norm(label)):
            continue
        if not isinstance(ident, str) or not ident.strip() or not _norm(label):
            unverified = True
            continue
        try:
            trusted = verify_source(row) is True
        except Exception:
            trusted = False
        if not trusted:
            unverified = True
            continue
        if ident in matched and matched[ident] != _norm(label):
            return {"state": "ambiguous", "target_id": None}
        matched[ident] = _norm(label)
    if len(matched) > 1:
        return {"state": "ambiguous", "target_id": None}
    if unverified:
        return {"state": "unknown", "target_id": None}
    if not matched:
        return {"state": "not_found", "target_id": None}
    return {"state": "resolved", "target_id": next(iter(matched))}
