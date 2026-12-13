"""Pure offline UX-06 priority contract. Ranking never executes an action."""
from collections.abc import Mapping


def priority_key(verified, seconds_until_due):
    """Known deadlines rank first; None remains unknown on the input."""
    if seconds_until_due is None:
        return (not verified, float("inf"))
    if type(seconds_until_due) is not int:
        raise ValueError("invalid_deadline_offset")
    return (not verified, seconds_until_due)


def rank_eligible(rows):
    """Return verified, explicitly unblocked actions in stable deadline order."""
    eligible = (
        row for row in rows
        if isinstance(row, Mapping) and row.get("verified") is True and row.get("blocked") is False
        and (row.get("seconds_until_due") is None or type(row["seconds_until_due"]) is int)
    )
    return sorted(eligible, key=lambda row: priority_key(True, row.get("seconds_until_due")))
