"""Count the isolated HARU mailbox; never read task text or provider logs."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import stat
import time

DB = Path("/opt/haru-collab/state/collaboration-pilot.db")
EPOCH_FLOOR = 946684800


class Unsupported(Exception):
    pass


def probe(path, now):
    result = dict(probe_status="unavailable", pending=None, running=None,
                  last_started_at=None, last_completed_at=None,
                  time_status="not_checked")
    try:
        # The installed version invokes this with the fixed path above.
        # Reject symlinks at every component and non-regular files.
        for part in (path, *path.parents):
            if part.is_symlink():
                raise Unsupported
        if not stat.S_ISREG(path.stat().st_mode):
            raise Unsupported
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
            try:
                db.execute("PRAGMA query_only=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                deadline = time.monotonic() + 1.5
                db.set_progress_handler(lambda: time.monotonic() >= deadline, 1000)
                db.execute("BEGIN")
                kind = db.execute(
                    "SELECT type FROM sqlite_schema WHERE name='dev_mailbox'"
                ).fetchone()
                if kind != ("table",):
                    raise Unsupported
                cols = {row[1] for row in db.execute("PRAGMA table_info(dev_mailbox)")}
                if not {"cycle", "task", "state", "lease_until", "result_digest"} <= cols:
                    raise Unsupported
                p, r, invalid = db.execute("""
                    SELECT COUNT(CASE WHEN state='queued' THEN 1 END),
                           COUNT(CASE WHEN state='leased' AND typeof(lease_until)='integer'
                                      AND lease_until>? THEN 1 END),
                           COUNT(CASE WHEN state IS NULL OR state NOT IN
                                 ('queued','leased','submitted','review_required')
                                      OR (state='leased' AND typeof(lease_until)!='integer')
                                 THEN 1 END)
                    FROM dev_mailbox""", (now,)).fetchone()
                if invalid:
                    raise Unsupported
                if not {"started_at", "finished_at"} <= cols:
                    result["time_status"] = "not_recorded_in_mailbox_schema"
                else:
                    start, finish = db.execute("""
                        SELECT MAX(CASE WHEN typeof(started_at)='integer'
                                      AND started_at BETWEEN ? AND ? THEN started_at END),
                               MAX(CASE WHEN typeof(finished_at)='integer'
                                      AND finished_at BETWEEN ? AND ?
                                      AND state='submitted' THEN finished_at END)
                        FROM dev_mailbox""", (EPOCH_FLOOR, now, EPOCH_FLOOR, now)).fetchone()
                    result.update(last_started_at=start,
                                  time_status="mailbox_submission_only" if finish is not None
                                  else "no_verified_completion_time")
                result.update(probe_status="mailbox_counts", pending=p, running=r)
            finally:
                if db.in_transaction:
                    db.rollback()
    except (OSError, sqlite3.Error, Unsupported, ValueError):
        result.update(probe_status="unavailable", pending=None, running=None,
                      last_started_at=None, last_completed_at=None,
                      time_status="not_checked")
    return result


if __name__ == "__main__":
    print(json.dumps(probe(DB, int(time.time())), sort_keys=True))
