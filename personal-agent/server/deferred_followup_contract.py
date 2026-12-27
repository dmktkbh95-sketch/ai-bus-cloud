"""Advisory eligibility check; never authorize or resume a task here.

The caller must authenticate the current approval, state, and clock and
acquire the existing lease before dispatch. No state or I/O is changed.
"""


def eligible_followup(approved, state, due_at, now):
    """Only an approved, pending item with exact integer times can be due."""
    return (approved is True and type(state) is str and state == "pending"
            and type(due_at) is int and type(now) is int and due_at <= now)
