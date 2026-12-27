"""UX-16 contact resolution: reduce authenticated evidence without I/O."""

import re
import unicodedata


_ATOM = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
_LOCAL = re.compile(_ATOM + r"(?:\." + _ATOM + r")*")
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_TLD = re.compile(r"(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9][A-Za-z0-9-]{0,57}[A-Za-z0-9])", re.IGNORECASE | re.ASCII)
_FIELDS = frozenset(("owner", "entity", "address", "source_id", "evidence_id", "verified"))


def _identifier(value):
    return (type(value) is str and 0 < len(value) <= 256
            and unicodedata.normalize("NFC", value) == value
            and not any(ch.isspace() or unicodedata.category(ch).startswith("C")
                        for ch in value))


def _plain_address(value):
    """Conservative ASCII email subset with public-style TLD syntax, not deliverability."""
    if (type(value) is not str or not value.isascii()
            or len(value) > 254 or value.count("@") != 1):
        return False
    local, domain = value.split("@")
    labels = domain.split(".")
    return (0 < len(local) <= 64 and _LOCAL.fullmatch(local) is not None
            and len(labels) >= 2 and _TLD.fullmatch(labels[-1]) is not None
            and all(_LABEL.fullmatch(label) is not None for label in labels))


def resolve_contact(rows, *, owner, entity):
    """Return an exact contact only when verified, owner-bound evidence agrees.

    A trusted adapter must authenticate the caller's owner, immutable entity
    key, source/evidence IDs, addresses, and set verified=True itself. Never
    pass user-authored records as trusted evidence. This is a reducer, not an
    authenticator, lookup, deliverability check, or grant of sending authority.
    Opaque IDs and addresses are compared exactly, never normalized or guessed.
    Only exact built-in JSON-like containers, keys and identity strings are
    accepted, so custom comparison/lookup behavior cannot override scope.
    Unverified or valid out-of-scope records supply no evidence. Malformed
    verified identities and malformed in-scope verified evidence fail closed.
    """
    if not _identifier(owner) or not _identifier(entity):
        raise ValueError("invalid contact identity")
    if type(rows) is not list and type(rows) is not tuple:
        raise ValueError("invalid contact evidence snapshot")
    seen = {}
    conflict = False
    for row in rows:
        if type(row) is not dict or any(type(key) is not str for key in row):
            return {"state": "invalid_evidence"}
        if row.get("verified") is not True:
            continue
        if not _identifier(row.get("owner")) or not _identifier(row.get("entity")):
            return {"state": "invalid_evidence"}
        if (row["owner"], row["entity"]) != (owner, entity):
            continue
        if (set(row) != _FIELDS or not _identifier(row["source_id"])
                or not _identifier(row["evidence_id"]) or not _plain_address(row["address"])):
            return {"state": "invalid_evidence"}
        evidence_id = row["evidence_id"]
        evidence = (row["source_id"], row["address"])
        if evidence_id in seen and seen[evidence_id] != evidence:
            conflict = True
        seen[evidence_id] = evidence

    addresses = {address for _, address in seen.values()}
    if conflict or len(addresses) > 1:
        return {"state": "ambiguous"}
    if not addresses:
        return {"state": "unresolved"}
    return {
        "state": "resolved",
        "address": next(iter(addresses)),
        "evidence": [{"source_id": source, "evidence_id": evidence_id}
                     for source, evidence_id in sorted(
                         (source, evidence_id) for evidence_id, (source, _) in seen.items())],
    }
