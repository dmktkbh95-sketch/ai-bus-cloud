"""UX-04-2. Persist references only in a caller-owned SQLite transaction.

UTC values are epoch seconds. The caller supplies authenticated, current
approval snapshots and a non-secret lease generation. This module neither
grants leases nor executes work. Recheck approval and acquire the existing
atomic lease at dispatch. Candidate results alone never authorize execution.
"""


def _key(value):
    if type(value) is not str or not value or value != value.strip():
        raise ValueError("invalid reference")
    return value


def _number(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("invalid checkpoint number")
    return value


def _fields(row):
    if type(row) is not dict or row.get("approved") is not True:
        raise ValueError("approval required")
    return (_key(row.get("owner")), _key(row.get("task_id")),
            _number(row.get("due_utc")), _number(row.get("revision")),
            _number(row.get("lease_generation")))


def checkpoint(db, row):
    values = _fields(row)
    db.execute("""CREATE TABLE IF NOT EXISTS deferred_followup (
        owner TEXT NOT NULL, task_id TEXT NOT NULL, due_utc INTEGER NOT NULL,
        revision INTEGER NOT NULL, lease_generation INTEGER NOT NULL,
        PRIMARY KEY(owner, task_id))""")
    changed = db.execute("""INSERT INTO deferred_followup
        (owner, task_id, due_utc, revision, lease_generation) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(owner, task_id) DO UPDATE SET due_utc=excluded.due_utc,
        revision=excluded.revision, lease_generation=excluded.lease_generation
        WHERE excluded.revision > deferred_followup.revision
        OR (excluded.revision = deferred_followup.revision
            AND excluded.due_utc = deferred_followup.due_utc
            AND excluded.lease_generation = deferred_followup.lease_generation)""", values)
    if changed.rowcount != 1:
        raise ValueError("stale or conflicting checkpoint")


def resume_candidates(db, owner, snapshot, *, now_utc):
    """Read due IDs in stable order. Missing or ambiguous evidence blocks reuse."""
    _key(owner)
    _number(now_utc)
    current = {}
    for row in snapshot:
        if type(row) is not dict:
            return []
        if row.get("owner") != owner:
            continue
        try:
            task = _key(row.get("task_id"))
        except ValueError:
            # The malformed owner-scoped identity cannot be reconciled safely.
            return []
        try:
            fields = _fields(row)
        except ValueError:
            fields = None
        current[task] = None if task in current else fields
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deferred_followup'").fetchone():
        return []
    rows = db.execute("""SELECT owner, task_id, due_utc, revision, lease_generation
                         FROM deferred_followup WHERE owner=? AND due_utc<=?
                         ORDER BY due_utc, task_id""", (owner, now_utc))
    return [row[1] for row in rows if current.get(row[1]) == tuple(row)]
