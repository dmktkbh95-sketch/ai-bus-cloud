"""Durable approved-task admission and fenced leases. No external side effects.

Expired leases have unknown effects and require review before another attempt.
"""
import hashlib
import json
import math
import re
import sqlite3
import time
import unicodedata
from contextlib import closing

MAX_PRIORITY = 10
PRIORITY_AGING_SECONDS = 60

DEDUP_KEY = re.compile(r"[a-z][a-z0-9_-]{0,31}:[A-Za-z0-9][A-Za-z0-9._-]{0,95}")

_RESERVED_SEGMENTS = {".git", ".github", "control_plane",
                      "con", "prn", "aux", "nul",
                      *(f"com{i}" for i in range(1, 10)),
                      *(f"lpt{i}" for i in range(1, 10))}

def _segment_key(part):
    # Windows strips trailing dots/spaces; Mac folds case and Unicode form.
    return unicodedata.normalize("NFC", part).casefold().rstrip(". ")

def _path_key(path):
    # Mac volumes may be case-insensitive and Unicode-normalizing.
    # Treat aliases conservatively on all hosts; do not change actual Git paths.
    return "/".join(_segment_key(part) for part in path.split("/"))


def _valid_path(path):
    # The existing archive intake uses an exact content-digest reservation key,
    # not a filesystem path. Preserve this one established namespace.
    if isinstance(path, str) and re.fullmatch(r"zip:[0-9a-f]{64}", path):
        return True
    return (isinstance(path, str) and bool(path) and not path.startswith("/")
            and "\\" not in path and ":" not in path
            and not any(ord(ch) < 32 or ord(ch) == 127 or not ch.isprintable()
                        for ch in path)
            and all(part not in ("", ".", "..") and part == part.rstrip(". ")
                    for part in path.split("/"))
            and not any(_segment_key(part) in _RESERVED_SEGMENTS
                        or _segment_key(part).split(".")[0] in _RESERVED_SEGMENTS
                        for part in path.split("/")))


def _paths_conflict(left, right):
    """Compare normalized path keys, including parent/child reservations."""
    return any(a == b or a.startswith(b + "/") or b.startswith(a + "/")
               for a in left for b in right)


def _stored_path_keys(raw_paths, raw_payload, *, allow_legacy=False):
    """Bind the stored reservation to its task before normalizing aliases.

    None means invalid. An empty set is valid for a serial, unscoped task.
    """
    try:
        paths = json.loads(raw_paths)
        task = json.loads(raw_payload)
    except (TypeError, ValueError, RecursionError):
        return None
    # Pre-payload rows use the exact schema default. Only the legacy lane
    # can use those stored paths without a corresponding manifest.
    if allow_legacy and raw_payload == "{}":
        task = {"paths": paths}
    return _task_path_keys(paths, task)


def _task_path_keys(paths, task):
    expected = task.get("paths", []) if isinstance(task, dict) else None
    if not isinstance(paths, list) or not isinstance(expected, list):
        return None
    if any(not _valid_path(p) for p in paths) or any(not _valid_path(p) for p in expected):
        return None
    if set(paths) != set(expected):
        return None
    return {_path_key(p) for p in paths}


def _reservation_keys(rows, *, allow_legacy=False):
    """A missing or invalid reservation blocks concurrent work."""
    keys = set()
    for raw_paths, raw_payload in rows:
        scope = _stored_path_keys(raw_paths, raw_payload, allow_legacy=allow_legacy)
        if not scope:
            return None
        keys.update(scope)
    return keys


def _positive_number(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _dependencies(task):
    tid = task["id"]
    dependencies = task.get("depends_on", [])
    if (not isinstance(dependencies, list)
            or any(not isinstance(dep, str) or not dep for dep in dependencies)):
        raise ValueError("invalid_depends_on:" + tid)
    if tid in dependencies:
        raise ValueError("self_dependency:" + tid)
    return set(dependencies)


_REVIEWED_COMPLETION_ROWS = """
    SELECT tasks.id, tasks.token, tasks.receipt,
           (SELECT events.detail FROM events
            WHERE events.kind = 'independent_review' AND events.task_id = tasks.id
            ORDER BY events.seq DESC LIMIT 1)
    FROM tasks
    JOIN development_completions ON development_completions.task_id = tasks.id
    WHERE tasks.state = 'completed'
"""


def _reviewed_completed_ids(connection):
    # A completed row is retained for history, but cannot release dependencies
    # unless it carries the same evidence required for a reviewed digest.
    completed = set()
    for tid, token, raw_receipt, raw_review in connection.execute(_REVIEWED_COMPLETION_ROWS):
        try:
            _stored_completion_digest(tid, token, raw_receipt, raw_review)
        except ValueError:
            continue
        completed.add(tid)
    return completed


def receipt_matches_lease(receipt, task_id, token):
    return (isinstance(receipt, dict) and receipt.get("task_id") == task_id
            and type(receipt.get("lease_token")) is int
            and type(token) is int and token > 0 and receipt["lease_token"] == token)


def _completion_evidence_digest(tid, token, receipt, review):
    if not isinstance(receipt, dict) or not isinstance(review, dict):
        raise ValueError("invalid_queue_review_evidence")
    commit = receipt.get("commit_sha")
    reviewer = review.get("reviewer")
    evidence = review.get("evidence")
    if (not receipt_matches_lease(receipt, tid, token)
            or type(review.get("lease_token")) is not int or review["lease_token"] != token
            or not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit)
            or review.get("commit_sha") != commit or review.get("pr_url") != receipt.get("pr_url")
            or review.get("approved") is not True
            or not isinstance(reviewer, str) or not reviewer.strip()
            or not isinstance(evidence, str) or not evidence.strip()):
        raise ValueError("invalid_queue_review_evidence")
    bound = json.dumps([tid, token, receipt, review], sort_keys=True,
                       ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(bound.encode()).hexdigest()

def _stored_completion_digest(tid, token, raw_receipt, raw_review):
    if not raw_receipt or not raw_review:
        raise ValueError("verified_queue_completion_required")
    try:
        receipt, review = json.loads(raw_receipt), json.loads(raw_review)
        return _completion_evidence_digest(tid, token, receipt, review)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid_queue_review_evidence") from exc


def _valid_stored_receipt(receipt, task_id, token):
    # Older direct callers supplied artifact metadata without lease identity.
    return (isinstance(receipt, dict)
            and (receipt.keys().isdisjoint(("task_id", "lease_token"))
                 or receipt_matches_lease(receipt, task_id, token)
                 or ("task_id" not in receipt and re.fullmatch(r"zip:[0-9a-f]{64}", task_id)
                     and receipt.get("archive_sha256") == task_id.removeprefix("zip:")
                     and type(receipt.get("lease_token")) is int
                     and type(token) is int and token > 0 and receipt["lease_token"] == token)))


def _approved_ready_count(connection, approved, completed):
    count = 0
    for tid, raw, paths in connection.execute("SELECT id,payload,paths FROM tasks WHERE state='ready'"):
        if tid not in approved or tid in completed:
            continue
        try:
            task = json.loads(raw)
            if (isinstance(task, dict) and task.get("id") == tid
                    and _task_path_keys(json.loads(paths), task) is not None):
                count += _dependencies(task).issubset(completed)
        except (TypeError, ValueError, RecursionError):
            # A malformed historical payload cannot qualify for a new approved lease.
            continue
    return count


def _stalled_refill_paths(connection, tasks, approved, completed, now, limit,
                          *, allow_unrelated_review=False):
    """Allow one extra ready row only at a full, stalled approval queue."""
    ready = list(connection.execute("SELECT id,payload,retry_after FROM tasks WHERE state='ready'"))
    if len(ready) != limit:
        return None
    expected = {task["id"]: json.dumps(task, sort_keys=True, ensure_ascii=False)
                for task in tasks
                if task["id"] in approved and task["id"] not in completed
                and _dependencies(task).issubset(completed)}
    due = {tid for tid, payload, retry_after in ready
           if retry_after <= now and expected.get(tid) == payload}
    if due and not allow_unrelated_review:
        return None

    latest = previous = 0
    for tid, at in connection.execute("""
        SELECT task_id, reviewed_at FROM development_completions
        WHERE reviewed_at>? AND reviewed_at<=?
    """, (now - 7200, now)):
        if tid in completed:
            if at > now - 3600:
                latest += 1
            else:
                previous += 1
    if latest > previous:
        return None

    # Never use one ordinary ready task to block another. Only a real
    # reservation can make a due task ineligible for the unrelated lane.
    paths, reserved, contenders = set(), set(), []
    for tid, state, raw, payload, unknown, expires, attempts, retry_after in connection.execute("""
        SELECT id,state,paths,payload,(receipt IS NULL AND publication_ref IS NULL),
               expires,attempts,retry_after
        FROM tasks WHERE state IN ('ready','leased','awaiting_review','review_required')
    """):
        if state == "review_required" and unknown:
            return None
        if state == "leased" and (expires is None or expires <= now):
            return None
        row_paths = _stored_path_keys(raw, payload)
        if not row_paths:
            return None
        paths.update(row_paths)
        if state != "ready" or (attempts > 0 and retry_after > now
                                and expected.get(tid) == payload):
            reserved.update(row_paths)
        elif tid in due:
            contenders.append(row_paths)
    if any(not _paths_conflict(scope, reserved) for scope in contenders):
        return None
    return paths


class DurableQueue:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("""CREATE TABLE IF NOT EXISTS tasks(
                id TEXT PRIMARY KEY, state TEXT NOT NULL, token INTEGER NOT NULL DEFAULT 0,
                worker TEXT, expires INTEGER, payload TEXT NOT NULL DEFAULT '{}',
                paths TEXT NOT NULL DEFAULT '[]', attempts INTEGER NOT NULL DEFAULT 0,
                receipt TEXT, failure TEXT)""")
            columns = {row[1] for row in c.execute("PRAGMA table_info(tasks)")}
            for name, definition in (("payload", "TEXT NOT NULL DEFAULT '{}'"),
                                     ("paths", "TEXT NOT NULL DEFAULT '[]'"),
                                     ("attempts", "INTEGER NOT NULL DEFAULT 0"),
                                     ("retry_after", "INTEGER NOT NULL DEFAULT 0"),
                                     ("review_after", "INTEGER NOT NULL DEFAULT 0"),
                                     ("publication_ref", "TEXT"),
                                     ("receipt", "TEXT"), ("failure", "TEXT"),
                                     ("dedup_key", "TEXT"),
                                     ("base_priority", "INTEGER NOT NULL DEFAULT 0"),
                                     ("ready_since", "REAL")):
                if name not in columns:
                    c.execute(f"ALTER TABLE tasks ADD COLUMN {name} {definition}")
            c.execute("""CREATE UNIQUE INDEX IF NOT EXISTS tasks_dedup_key_unique
                ON tasks(dedup_key) WHERE dedup_key IS NOT NULL""")
            c.execute("""CREATE TABLE IF NOT EXISTS events(
                seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
                kind TEXT NOT NULL, detail TEXT NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS development_completions(
                task_id TEXT PRIMARY KEY, reviewed_at INTEGER NOT NULL)""")
            # Index existing queue tables in place; ordering by rowid and
            # transaction boundaries are unchanged.
            c.execute("CREATE INDEX IF NOT EXISTS tasks_state_idx ON tasks(state)")
            c.execute("CREATE INDEX IF NOT EXISTS events_kind_task_seq_idx ON events(kind,task_id,seq)")
            c.execute("CREATE INDEX IF NOT EXISTS completions_reviewed_at_idx ON development_completions(reviewed_at)")
    def admit(self, tasks, approved_ids, completed_ids=None, limit=50, *,
              count_only_approved=False, now=None, stall_relief=False,
              allow_unrelated_review=False):
        """Use verified DB completions by default; optionally count only eligible approved ready rows."""
        if now is not None and (type(now) not in (int, float) or not math.isfinite(now)):
            raise ValueError("invalid_admission_time")
        approved = set(approved_ids)
        if count_only_approved:
            tasks = tuple(tasks)
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            ready_since = time.time() if now is None else now
            completed = (_reviewed_completed_ids(c) if completed_ids is None else set(completed_ids))
            if count_only_approved:
                ready = _approved_ready_count(c, approved, completed)
            else:
                ready = c.execute("SELECT count(*) FROM tasks WHERE state='ready'").fetchone()[0]
            relief_paths = None
            if stall_relief and count_only_approved and completed_ids is None and ready >= limit and limit > 0:
                relief_paths = _stalled_refill_paths(
                    c, tasks, approved, completed, ready_since, limit,
                    allow_unrelated_review=allow_unrelated_review is True)
            added = []
            for task in tasks:
                tid = task["id"]
                if ready >= limit and (relief_paths is None or added):
                    break
                if tid not in approved or tid in completed:
                    continue
                if task.get("status", task.get("state")) not in ("Pending", "Ready", "candidate"):
                    continue
                if not _dependencies(task).issubset(completed):
                    continue
                priority = task.get("priority", 0)
                if type(priority) is not int or not 0 <= priority <= MAX_PRIORITY:
                    raise ValueError("invalid_task_priority:" + tid)
                paths = task.get("paths", [])
                if not isinstance(paths, list) or any(
                    not _valid_path(p) for p in paths
                ):
                    raise ValueError("invalid_reserved_paths")
                if relief_paths is not None and (
                        not paths or _paths_conflict(map(_path_key, paths), relief_paths)):
                    continue
                dedup_key = task.get("dedup_key")
                if dedup_key is not None and (
                    not isinstance(dedup_key, str) or not DEDUP_KEY.fullmatch(dedup_key)
                ):
                    raise ValueError("invalid_task_dedup_key")
                raw = json.dumps(task, sort_keys=True, ensure_ascii=False)
                old = c.execute("SELECT payload FROM tasks WHERE id=?", (tid,)).fetchone()
                if old:
                    if old[0] != raw and relief_paths is None:
                        raise ValueError("task_definition_changed:" + tid)
                    continue
                if dedup_key is not None:
                    owner = c.execute(
                        "SELECT id, payload FROM tasks WHERE dedup_key=?", (dedup_key,)
                    ).fetchone()
                    if owner:
                        previous = json.loads(owner[1])
                        previous["id"] = tid
                        previous_raw = json.dumps(previous, sort_keys=True, ensure_ascii=False)
                        code = ("task_duplicate_key:" if previous_raw == raw
                                else "task_dedup_key_conflict:")
                        raise ValueError(code + owner[0])
                if c.execute(
                    """INSERT INTO tasks(id,state,payload,paths,dedup_key,base_priority,ready_since)
                       VALUES(?,'ready',?,?,?,?,?)""",
                    (tid, raw, json.dumps(sorted(set(paths))), dedup_key, priority, ready_since),
                ).rowcount:
                    added.append(tid)
                    ready += 1
                    c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'admitted','{}')", (tid,))
                    if relief_paths is not None:
                        c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'stall_refill','{}')", (tid,))
            return added
    def cancel(self, tid, now):
        """Fence unstarted or leased work; preserve uncertain publication for review."""
        if type(now) not in (int, float) or not math.isfinite(now):
            raise ValueError("invalid_cancel_time")
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                "SELECT state, expires, publication_ref, failure FROM tasks WHERE id=?", (tid,)
            ).fetchone()
            if row is None:
                return "not_found"
            state, expires, publication_ref, failure = row
            if state == "failed" and failure == "cancelled_by_operator":
                return "cancelled"
            if state == "review_required" and failure == "cancel_effect_unknown":
                return "review_required"
            if state not in ("ready", "leased"):
                return "not_cancellable"

            uncertain = (publication_ref is not None
                         or (state == "leased" and (expires is None or expires <= now)))
            next_state = "review_required" if uncertain else "failed"
            reason = "cancel_effect_unknown" if uncertain else "cancelled_by_operator"
            c.execute("""UPDATE tasks SET state=?, failure=?, worker=NULL,
                         expires=NULL, retry_after=0 WHERE id=?""", (next_state, reason, tid))
            c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'cancelled',?)",
                      (tid, json.dumps({"state": next_state, "reason": reason})))
            return "review_required" if uncertain else "cancelled"

    def claim(self, worker, now, ttl=300, max_workers=2, *,
              require_review=False, approved_tasks=None, allow_unrelated_review=False,
              independent_author_slots=1, idle_details=None):
        """Claim a task; optionally report a fixed idle code from the same transaction."""
        def idle(reason):
            if idle_details is not None:
                idle_details["idle_reason"] = reason
            return None
        if (not isinstance(worker, str) or not worker.strip()
                or not _positive_number(ttl) or type(max_workers) is not int or max_workers <= 0
                or type(now) not in (int, float) or not math.isfinite(now)
                or type(independent_author_slots) is not int
                or independent_author_slots not in (1, 2, 3, 4)):
            raise ValueError("invalid lease parameters")
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            approved = None
            unfinished_dependency = False
            if approved_tasks is not None:
                completed = _reviewed_completed_ids(c)
                approved = {}
                for task in approved_tasks:
                    if _dependencies(task).issubset(completed):
                        approved[task["id"]] = json.dumps(task, sort_keys=True, ensure_ascii=False)
                    elif idle_details is not None:
                        unfinished_dependency = True
            expired = c.execute("SELECT id FROM tasks WHERE state='leased' AND expires<=?", (now,)).fetchall()
            for (tid,) in expired:
                c.execute("UPDATE tasks SET state='review_required',failure='lease_expired_unknown_effect' WHERE id=?", (tid,))
                c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'lease_expired','{}')", (tid,))
            if require_review and not allow_unrelated_review:
                blocker = c.execute("""SELECT state FROM tasks
                    WHERE state IN ('leased', 'awaiting_review', 'review_required') LIMIT 1""").fetchone()
                if blocker:
                    return idle({"leased": "serial_lease_active",
                                 "awaiting_review": "awaiting_independent_review",
                                 "review_required": "review_required"}[blocker[0]])
            if require_review and allow_unrelated_review and c.execute("""SELECT 1 FROM tasks
                WHERE state='review_required' AND receipt IS NULL AND publication_ref IS NULL LIMIT 1""").fetchone():
                return idle("reconciliation_required")
            # One active lease per worker identity, even across independent DB connections.
            if c.execute("SELECT 1 FROM tasks WHERE state='leased' AND worker=?", (worker,)).fetchone():
                return idle("worker_has_lease")
            active = c.execute("SELECT paths,payload FROM tasks WHERE state='leased'").fetchall()
            author_capacity = (independent_author_slots if require_review and allow_unrelated_review
                               else max_workers)
            if len(active) >= author_capacity:
                return idle("author_capacity")
            reserved = active
            if require_review and allow_unrelated_review:
                reserved += c.execute("""SELECT paths,payload FROM tasks
                    WHERE state IN ('awaiting_review', 'review_required')""").fetchall()
            occupied = _reservation_keys(reserved, allow_legacy=approved is None)
            row = None
            # An earlier retry owns its path scope until the bounded delay expires.
            delayed = [(paths, payload) for tid, payload, paths in c.execute("""
                       SELECT id,payload,paths FROM tasks
                       WHERE state='ready' AND attempts>0 AND retry_after>?""", (now,))
                       if approved is None or approved.get(tid) == payload]
            delayed_paths = _reservation_keys(delayed, allow_legacy=approved is None)
            # Older databases have no trustworthy enqueue time for existing rows.
            c.execute("""UPDATE tasks SET ready_since=? WHERE state='ready'
                         AND ready_since IS NULL AND retry_after<=?""", (now, now))
            scope_mismatch = reserved_path = retry_path = False
            for candidate in c.execute("""SELECT id,token,paths,payload FROM tasks
                WHERE state='ready' AND retry_after<=?
                ORDER BY MIN(?, base_priority +
                    CAST(MAX(0, ? - ready_since) / ? AS INTEGER)) DESC, rowid""",
                (now, MAX_PRIORITY, now, PRIORITY_AGING_SECONDS)):
                if approved is not None and approved.get(candidate[0]) != candidate[3]:
                    scope_mismatch = True
                    continue
                paths = _stored_path_keys(candidate[2], candidate[3], allow_legacy=approved is None)
                if paths is None:
                    scope_mismatch = True
                    continue
                if reserved and (not paths or not occupied or _paths_conflict(paths, occupied)):
                    reserved_path = True
                    continue
                if delayed and (not paths or not delayed_paths or _paths_conflict(paths, delayed_paths)):
                    retry_path = True
                    continue
                row = candidate[:2]
                break
            if not row:
                # Prefer an actual eligible contender's blocker to unrelated rows.
                if reserved_path:
                    return idle("path_reserved")
                if retry_path:
                    return idle("retry_path_reserved")
                if delayed:
                    return idle("retry_not_due")
                if unfinished_dependency:
                    return idle("dependency_review_missing")
                if scope_mismatch:
                    return idle("scope_missing_or_changed")
                if approved == {}:
                    return idle("no_approved_work")
                return idle("no_ready_work")
            tid, token = row
            c.execute("""UPDATE tasks SET state='leased',token=?,worker=?,expires=?,attempts=attempts+1,
                         publication_ref=NULL WHERE id=?""",
                      (token+1,worker,now+ttl,tid))
            c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'claimed',?)",
                      (tid, json.dumps({"worker":worker,"token":token+1})))
            return tid, token+1
    def task(self, tid):
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            row = c.execute("SELECT payload FROM tasks WHERE id=?", (tid,)).fetchone()
            return json.loads(row[0]) if row else None

    def record_event(self, tid, kind, detail):
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,?,?)",
                      (tid,kind,json.dumps(detail,sort_keys=True)))

    def completed_ids(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            return {row[0] for row in c.execute("SELECT id FROM tasks WHERE state='completed'")}

    def reviewed_receipt(self, tid):
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            row = c.execute("SELECT receipt FROM tasks WHERE id=? AND state='completed'", (tid,)).fetchone()
            return json.loads(row[0]) if row and row[0] is not None else None

    def reviewed_completion_digest(self, tid):
        """Bind the original task, attempt, artifact and positive review in one read."""
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            row = c.execute(_REVIEWED_COMPLETION_ROWS + " AND tasks.id = ?", (tid,)).fetchone()
        if not row:
            raise ValueError("verified_queue_completion_required")
        return _stored_completion_digest(*row)

    def lease_is_current(self, tid, worker, token, now):
        if type(token) is not int or not 1 <= token <= (1 << 63) - 1:
            return False
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            return c.execute("""SELECT 1 FROM tasks WHERE id=? AND state='leased'
                AND worker=? AND token=? AND expires>?""", (tid, worker, token, now)).fetchone() is not None

    def heartbeat(self, tid, worker, token, now, ttl=300):
        if type(token) is not int or not 1 <= token <= (1 << 63) - 1:
            return False
        if not _positive_number(ttl) or type(now) not in (int, float) or not math.isfinite(now):
            raise ValueError("invalid lease parameters")
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            return c.execute("""UPDATE tasks SET expires=? WHERE id=? AND state='leased'
                AND worker=? AND token=? AND expires>?""",
                (now+ttl,tid,worker,token,now)).rowcount == 1

    def mark_publication_scope(self, tid, worker, token, now, branch):
        """Reserve the fenced Draft branch once before a possibly ambiguous GitHub write."""
        if type(token) is not int or not 1 <= token <= (1 << 63) - 1:
            return False
        if branch != f"haru/dev-{tid.lower()}-{token}":
            raise ValueError("publication_scope_mismatch")
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            return c.execute("""UPDATE tasks SET publication_ref=? WHERE id=? AND state='leased'
                AND worker=? AND token=? AND expires>? AND paths!='[]'
                AND publication_ref IS NULL""",
                (branch, tid, worker, token, now)).rowcount == 1

    def finish(self, tid, worker, token, now, receipt=None):
        if type(token) is not int or not 1 <= token <= (1 << 63) - 1:
            return False
        if receipt is not None and not _valid_stored_receipt(receipt, tid, token):
            return False
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            ok = c.execute("""UPDATE tasks SET state='awaiting_review',worker=NULL,
                expires=NULL,receipt=? WHERE id=? AND state='leased' AND worker=?
                AND token=? AND expires>?""", (json.dumps(receipt,sort_keys=True) if receipt is not None else None,
                 tid,worker,token,now)).rowcount == 1
            if ok:
                c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'awaiting_review',?)",
                          (tid, json.dumps(receipt or {}, sort_keys=True)))
            return ok

    def fail(self, tid, worker, token, now, reason, retryable=False, max_attempts=2, retry_delay=0, *, return_state=False, retry_delay_cap=None):
        if type(token) is not int or not 1 <= token <= (1 << 63) - 1:
            return False
        if retry_delay_cap is not None and (
            type(retry_delay) is not int or type(retry_delay_cap) is not int
            or not 0 < retry_delay <= retry_delay_cap
        ):
            raise ValueError("invalid_retry_backoff")
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT attempts, publication_ref FROM tasks WHERE id=? AND state='leased' AND worker=? AND token=? AND expires>?",
                            (tid,worker,token,now)).fetchone()
            if not row:
                return False
            # Once publication scope was recorded, a failure is not proof of no remote effect.
            # Keep the branch and path reservation for host reconciliation.
            if row[1] is not None:
                state = 'review_required'
            elif retryable:
                state = 'ready' if row[0] < max_attempts else 'failed'
            else:
                state = 'review_required'
            retry_after = 0
            if state == "ready":
                delay = retry_delay
                if retry_delay_cap is not None:
                    exponent = min(max(row[0] - 1, 0), retry_delay_cap.bit_length())
                    delay = min(retry_delay_cap, delay << exponent)
                retry_after = now + delay
            c.execute("""UPDATE tasks SET state=?,worker=NULL,expires=NULL,failure=?,retry_after=?,ready_since=?
                      WHERE id=?""", (state,str(reason)[:300],retry_after,
                                     retry_after if state == "ready" else None,tid))
            c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'failed',?)",
                      (tid,json.dumps({'reason':str(reason)[:300],'retryable':state=='ready'})))
            return state if return_state else True

    def pending_review(self, now=None):
        with closing(sqlite3.connect(self.path, timeout=10)) as c:
            row = c.execute("""SELECT id, receipt FROM tasks WHERE state='awaiting_review'
                AND (? IS NULL OR review_after<=?) ORDER BY rowid LIMIT 1""", (now, now)).fetchone()
            if row is None:
                return None
            try:
                receipt = json.loads(row[1]) if row[1] is not None else None
            except (TypeError, ValueError, RecursionError):
                # Retain the task identity so the reviewer can quarantine the
                # malformed receipt rather than stall every later review.
                receipt = None
            return row[0], receipt

    def defer_review(self, tid, now, reason, delay=120):
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            if c.execute("""UPDATE tasks SET review_after=? WHERE id=? AND state='awaiting_review'""",
                         (now+delay, tid)).rowcount:
                c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'review_deferred',?)",
                          (tid, json.dumps({"reason": reason, "retry_after": now+delay})))

    def block_review(self, tid, reason):
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            if c.execute("""UPDATE tasks SET state='review_required',failure=?
                         WHERE id=? AND state='awaiting_review'""", (reason, tid)).rowcount:
                c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'review_blocked',?)",
                          (tid, json.dumps({"reason": reason})))

    def review(self, tid, approved, evidence, *, commit_sha, pr_url, reviewer):
        """Record independent review evidence authenticated by the host verifier."""
        if type(approved) is not bool or any(
            not isinstance(value, str) or not value.strip()
            for value in (evidence, commit_sha, pr_url, reviewer)
        ):
            raise ValueError('review_evidence_required')
        return self._record_review(tid, approved, evidence, commit_sha, pr_url, reviewer)

    def review_local(self, tid, approved, evidence, *, commit_sha, reviewer):
        """Finalize independent review of a local-only result without accepting it as a PR."""
        if type(approved) is not bool or any(
            not isinstance(value, str) or not value.strip()
            for value in (evidence, commit_sha, reviewer)
        ):
            raise ValueError('review_evidence_required')
        return self._record_review(tid, approved, evidence, commit_sha, None, reviewer, local=True)

    def _record_review(self, tid, approved, evidence, commit_sha, pr_url, reviewer, *, local=False):
        with closing(sqlite3.connect(self.path, timeout=10)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT token, receipt FROM tasks WHERE id=? AND state='awaiting_review'", (tid,)).fetchone()
            if not row or not row[1]:
                return False
            token, raw_receipt = row
            try:
                receipt = json.loads(raw_receipt)
            except (TypeError, ValueError, RecursionError):
                return False
            if (not _valid_stored_receipt(receipt, tid, token) or receipt.get('commit_sha') != commit_sha
                    or receipt.get('pr_url') != pr_url):
                return False
            if not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
                return False
            model = receipt.get("model")
            if model is not None and not isinstance(model, dict):
                return False
            model_author = (model or {}).get("model")
            for author in (receipt.get("author"), model_author):
                if author is not None:
                    if not isinstance(author, str) or not author.strip():
                        return False
                    if author.strip().casefold() == reviewer.strip().casefold():
                        return False
            if local:
                if receipt.get("publication") != "local_only" or not model_author:
                    return False
            elif receipt.get("publication") == "local_only":
                return False
            c.execute("UPDATE tasks SET state=? WHERE id=?", ('completed' if approved else 'review_required', tid))
            if approved:
                c.execute("""INSERT INTO development_completions(task_id,reviewed_at)
                    VALUES(?,CAST(strftime('%s','now') AS INTEGER))""", (tid,))
            c.execute("INSERT INTO events(task_id,kind,detail) VALUES(?,'independent_review',?)",
                      (tid, json.dumps({'approved': approved, 'evidence': evidence, 'reviewer': reviewer,
                                        'commit_sha': commit_sha, 'pr_url': pr_url, 'lease_token': token})))
            return True
