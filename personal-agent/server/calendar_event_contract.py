"""Pure confirmed event-ID extraction; does not access or modify a calendar."""


def new_event_ids(events, existing):
    """Return first-seen confirmed IDs not already present, without mutation."""
    if type(events) is not list and type(events) is not tuple:
        return []
    if not any(type(existing) is cls for cls in (list, tuple, set, frozenset)):
        return []
    seen = {value.strip() for value in existing
            if type(value) is str and value.strip()}
    result = []
    for event in events:
        if type(event) is not dict or any(type(key) is not str for key in event):
            continue
        if event.get("confirmed") is not True:
            continue
        value = event.get("id")
        if type(value) is not str:
            continue
        value = value.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result
