"""Pure finite versioned facts with explicit provenance; no persistence."""
import math


def canonical_fact(key, value, source):
    """Construct a version-one fact without normalizing its content."""
    if type(key) is not str or not key.strip():
        raise ValueError("invalid fact key")
    if type(source) is not str or not source.strip():
        raise ValueError("invalid fact source")
    if type(value) not in (str, int, float, bool):
        raise ValueError("unsupported fact value")
    if type(value) is float and not math.isfinite(value):
        raise ValueError("nonfinite fact value")
    return {"key": key, "value": value, "source": source, "version": 1}


def correct_fact(previous, value, source):
    """Return a new successor fact; never mutate the previous record."""
    if (type(previous) is not dict
            or any(type(key) is not str for key in previous)
            or set(previous) != {"key", "value", "source", "version"}):
        raise ValueError("invalid previous fact")
    version = previous["version"]
    if type(version) is not int or version < 1:
        raise ValueError("invalid fact version")
    canonical_fact(previous["key"], previous["value"], previous["source"])
    result = canonical_fact(previous["key"], value, source)
    result["version"] = version + 1
    return result
