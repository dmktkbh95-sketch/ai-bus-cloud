"""Reduce an authenticated artifact-revision snapshot, without authorizing anything.

The caller must verify the document identity, scope and approval provenance.
A returned version is advisory only; it does not grant approval or dispatch.
"""


def latest_approved_version(records):
    """Return the highest positive exact approved integer, or None."""
    if type(records) not in (list, tuple):
        return None
    latest = None
    for record in records:
        if type(record) is not dict or any(type(key) is not str for key in record):
            continue
        if record.get("approved") is not True:
            continue
        version = record.get("version")
        if type(version) is not int or version <= 0:
            continue
        if latest is None or version > latest:
            latest = version
    return latest
