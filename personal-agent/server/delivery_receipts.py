"""UX-03: read-only delivery receipt contract.

A transport adapter must authenticate evidence before passing it here.
Submission is not delivery; absence or ambiguity is unknown. No I/O.
"""
from collections.abc import Mapping

STATES = frozenset(("submitted", "delivered", "failed", "unknown"))
TERMINAL = frozenset(("delivered", "failed"))


def delivery_status(operation_id, attempt, receipts):
    """Reduce verified, attempt-bound evidence; never issue or retry a send."""
    if not isinstance(operation_id, str) or not operation_id.strip():
        raise ValueError("operation_id_required")
    if type(attempt) is not int or attempt < 1:
        raise ValueError("invalid_attempt")
    seen = {}
    for row in receipts:
        if not isinstance(row, Mapping):
            continue
        if (row.get("operation_id") != operation_id
                or type(row.get("attempt")) is not int
                or row["attempt"] != attempt
                or row.get("verified") is not True):
            continue
        ident, state = row.get("evidence_id"), row.get("state")
        if not isinstance(ident, str) or not ident.strip():
            continue
        if not isinstance(state, str):
            continue
        if state == "timeout":
            state = "unknown"
        if state not in STATES:
            continue
        ident = ident.strip()
        if ident in seen and seen[ident] != state:
            return {"state": "unknown", "reason": "conflicting_evidence_id"}
        seen[ident] = state
    observed = set(seen.values())
    if len(observed & TERMINAL) > 1:
        return {"state": "unknown", "reason": "conflicting_terminal_receipts"}
    if "unknown" in observed:
        return {"state": "unknown", "reason": "uncertain_receipt"}
    for state in ("delivered", "failed", "submitted"):
        if state in observed:
            return {"state": state, "reason": "verified_receipt"}
    return {"state": "unknown", "reason": "no_verified_receipt"}
