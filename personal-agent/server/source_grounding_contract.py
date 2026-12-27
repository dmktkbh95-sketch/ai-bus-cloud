"""Extract user-message requirements for offline review, not authorization.

The caller must establish transcript identity and provenance. No execution,
approval, or completion is inferred from the returned candidate strings.
"""


def grounded_requirements(messages):
    """Return distinct stripped, nonblank user text in original order."""
    if type(messages) not in (list, tuple):
        return []
    result, seen = [], set()
    for row in messages:
        if type(row) is not dict or any(type(key) is not str for key in row):
            continue
        role, text = row.get("role"), row.get("text")
        if type(role) is not str or role != "user" or type(text) is not str:
            continue
        text = text.strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result
