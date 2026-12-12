"""Bounded, advisory local model timing and routing observations.

Never reserves, dispatches, replays, authorizes, or changes a model call.
Returned JSON is not a passed code test or independent review.
"""
from contextlib import closing
from statistics import median
import sqlite3

SAMPLE_LIMIT = 32
MIN_SAMPLES = 3
MIN_RETURNED = 2


def init_timings(path):
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS local_model_timings(
            call_id TEXT PRIMARY KEY, elapsed_ms INTEGER NOT NULL,
            observed_at INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS model_calls_model_idx ON model_calls(model)")


def record_timing(path, call_id, model, *, elapsed_ms, observed_at):
    if (type(elapsed_ms) is not int or elapsed_ms < 1
            or type(observed_at) is not int or observed_at < 0):
        raise ValueError("invalid_model_timing")
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        return db.execute("""INSERT OR IGNORE INTO local_model_timings
            SELECT id, ?, ? FROM model_calls
            WHERE id=? AND model=? AND state IN ('in_flight','returned','rejected')""",
            (elapsed_ms, observed_at, call_id, model)).rowcount == 1


def model_observations(path, models):
    """Separate known author output quality, latency and unresolved reservations."""
    models = tuple(models)
    if len(models) > 12 or len(set(models)) != len(models):
        raise ValueError("invalid_observation_roster")
    result = {}
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        for model in models:
            rows = list(db.execute("""
                SELECT c.state,t.elapsed_ms FROM model_calls c
                JOIN local_model_timings t ON t.call_id=c.id
                WHERE c.model=? AND c.id LIKE 'haru-code:%'
                AND c.state IN ('returned','rejected')
                ORDER BY c.rowid DESC LIMIT ?
            """, (model, SAMPLE_LIMIT)))
            durations = [ms for state, ms in rows
                         if state == "returned" and type(ms) is int and ms > 0]
            returned = sum(state == "returned" for state, _ in rows)
            unresolved = db.execute("""
                SELECT COUNT(*) FROM model_calls
                WHERE model=? AND id LIKE 'haru-code:%'
                AND state IN ('reserved','in_flight')
            """, (model,)).fetchone()[0]
            result[model] = {
                "observed_calls": len(rows), "returned_outputs": returned,
                "rejected_outputs": len(rows)-returned,
                "return_ratio": returned / len(rows) if rows else None,
                "median_return_ms": round(median(durations)) if durations else None,
                "unresolved_calls": unresolved,
            }
    return result


def choose_author(models, report):
    """Retain primary until both routes have evidence; never route on speed alone.

    An alternate must have at least as high observed output return ratio as
    primary, at least 80% returned, and either fewer unresolved calls or at
    least 20% lower median successful-output latency. This is advisory;
    simultaneous selections can race and the durable reservation still owns
    the actual call identity.
    """
    models = tuple(models)
    if not models:
        return None
    primary = models[0]

    def qualified(row):
        return (row.get("observed_calls", 0) >= MIN_SAMPLES
                and row.get("returned_outputs", 0) >= MIN_RETURNED
                and row.get("return_ratio") is not None
                and row["return_ratio"] >= .8
                and isinstance(row.get("median_return_ms"), int)
                and row["median_return_ms"] > 0)
    baseline = report.get(primary, {})
    if not qualified(baseline):
        return primary
    eligible = [primary]
    for model in models[1:]:
        row = report.get(model, {})
        if not qualified(row) or row["return_ratio"] < baseline["return_ratio"]:
            continue
        if (row["unresolved_calls"] < baseline["unresolved_calls"]
                or (row["unresolved_calls"] == baseline["unresolved_calls"]
                    and row["median_return_ms"] <= .8 * baseline["median_return_ms"])):
            eligible.append(model)
    return min(eligible, key=lambda name: (report[name]["unresolved_calls"],
                    report[name]["median_return_ms"], models.index(name)))
