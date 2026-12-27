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
    """Select the first occurrence of each authenticated external task identity.

    The caller must authenticate each row's owner/channel and supply its trusted
    channel-to-source namespace mapping. Text fingerprints are advisory only;
    different external IDs cannot be merged even if their text is identical.
    Identifiers must be NFC and contain no whitespace or control characters;
    opaque identifiers are rejected rather than silently canonicalized. Only
    the fixed text-only payload schema is accepted (row namespace is ignored).
    A conflicting exact payload for the same identity rejects the whole snapshot.
    No actions, lookups, durable claims, or queue mutations are performed.
    """
    def identifier(value):
        if (not isinstance(value, str) or not value or value != value.strip()
                or len(value) > 256 or unicodedata.normalize("NFC", value) != value
                or any(ch.isspace() or unicodedata.category(ch).startswith("C")
                       for ch in value)):
            raise ValueError("invalid task identifier")
        return value

    identifier(owner)
    if not isinstance(namespaces, dict) or not isinstance(rows, (list, tuple)):
        raise ValueError("invalid task snapshot")
    for channel, namespace in namespaces.items():
        identifier(channel)
        identifier(namespace)
    seen = {}
    selected = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or identifier(row.get("owner")) != owner:
            raise ValueError("owner mismatch")
        if set(row) - {"owner", "channel", "external_id", "text", "namespace"}:
            raise ValueError("unsupported task payload field")
        channel = identifier(row.get("channel"))
        namespace = identifier(namespaces.get(channel))
        key = (owner, namespace, identifier(row.get("external_id")))
        text = row.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("invalid task payload")
        if key in seen:
            if seen[key] != text:
                raise ValueError("conflicting task payload")
            continue
        seen[key] = text
        selected.append(index)
    return selected
