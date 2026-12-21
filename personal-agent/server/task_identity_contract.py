"""Canonical identity for equivalent task text received through different channels."""
import hashlib
import unicodedata


def task_identity(text: str) -> str:
    if not isinstance(text, str):
        raise ValueError("task text must be a non-empty string")
    normalized = unicodedata.normalize("NFC", " ".join(text.casefold().split()))
    if not normalized:
        raise ValueError("task text must be a non-empty string")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def unique_task_indices(rows, *, owner, namespaces):
    """Return first positions in a verified owner's ordered task snapshot.

    The caller authenticates channel origins and supplies a trusted channel
    to namespace mapping. Never use a namespace claimed by a row. Abort on
    conflicts so no partial selection escapes. No writes or task execution.
    """
    def identifier(value):
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError("invalid task identifier")
        return value

    identifier(owner)
    if not isinstance(namespaces, dict) or not isinstance(rows, (list, tuple)):
        raise ValueError("invalid task snapshot")
    seen = {}
    positions = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or identifier(row.get("owner")) != owner:
            raise ValueError("owner mismatch")
        channel = identifier(row.get("channel"))
        namespace = identifier(namespaces.get(channel))
        key = (owner, namespace, identifier(row.get("external_id")))
        digest = task_identity(row.get("text"))
        if key in seen:
            if seen[key] != digest:
                raise ValueError("conflicting task text")
            continue
        seen[key] = digest
        positions.append(index)
    return positions
