"""H300-021: persistent fail-closed supervisor for an existing trusted tick.

Does not select routes, reserve money, issue approvals, or dispatch directly.
Use only a host-owned free-only tick with its existing canonical quota gate.
No service wiring or reset authorization is supplied by this module.
"""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import time
import uuid


class SupervisorBlocked(RuntimeError):
    pass


class AutonomousCycleSupervisor:
    def __init__(self, path, *, max_consecutive_failures=3, idle_seconds=5):
        if type(max_consecutive_failures) is not int or not 1 <= max_consecutive_failures <= 20:
            raise ValueError("invalid_failure_limit")
        if type(idle_seconds) is not int or not 1 <= idle_seconds <= 300:
            raise ValueError("invalid_idle_delay")
        raw = str(path)
        if not raw or raw == ":memory:" or raw.startswith("file:"):
            raise ValueError("persistent_local_path_required")
        self.path = Path(path).absolute()
        if not self.path.parent.is_dir() or any(p.is_symlink() for p in
                (self.path, *self.path.parents, Path(str(self.path) + "-wal"),
                 Path(str(self.path) + "-shm"), Path(str(self.path) + "-journal"))):
            raise ValueError("unsafe_supervisor_path")
        for p in (self.path, Path(str(self.path) + "-wal"),
                  Path(str(self.path) + "-shm"), Path(str(self.path) + "-journal")):
            if p.exists() and not p.is_file():
                raise ValueError("unsafe_supervisor_path")
        if any(marker in str(self.path).lower() for marker in
               ("google drive", "googledrive", "dropbox", "onedrive", "icloud", "mobile documents")):
            raise ValueError("cloud_sync_forbidden")
        self.limit = max_consecutive_failures
        self.idle_seconds = idle_seconds
        with self._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS supervisor_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                failures INTEGER NOT NULL CHECK(failures>=0),
                inflight TEXT, opened INTEGER NOT NULL CHECK(opened IN (0,1)),
                failure_limit INTEGER NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO supervisor_state VALUES(1,0,NULL,0,?)", (self.limit,))
            if db.execute("SELECT failure_limit FROM supervisor_state WHERE singleton=1").fetchone() != (self.limit,):
                raise SupervisorBlocked("supervisor_policy_mismatch")

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def snapshot(self):
        with self._transaction() as db:
            failures, inflight, opened = db.execute(
                "SELECT failures,inflight,opened FROM supervisor_state WHERE singleton=1").fetchone()
            return {"consecutive_failures": failures, "inflight": inflight is not None,
                    "circuit_open": bool(opened or inflight),
                    "reset_requires_host_review": bool(opened or inflight)}

    def run_cycle(self, trusted_free_tick):
        """Call exactly one existing gated tick. Unknown outcomes stop the lane.

        The caller must establish local/free entitlement before using this API.
        A crash after claiming a cycle leaves an in-flight fence across restart.
        There is deliberately no automatic cooldown reset or retry.
        """
        if not callable(trusted_free_tick):
            raise ValueError("trusted_tick_required")
        cycle = uuid.uuid4().hex
        with self._transaction() as db:
            failures, inflight, opened = db.execute(
                "SELECT failures,inflight,opened FROM supervisor_state WHERE singleton=1").fetchone()
            if opened or inflight is not None:
                return {"state": "circuit_open" if opened else "inflight_fenced",
                        "recommended_sleep_sec": self.idle_seconds}
            db.execute("UPDATE supervisor_state SET inflight=? WHERE singleton=1", (cycle,))
        # Never hold SQLite locks during worker execution. Never emit exception text
        # or task/provider identifiers in the supervisor's telemetry.
        try:
            outcome = trusted_free_tick()
            state = outcome.get("state") if isinstance(outcome, dict) else None
            if not isinstance(state, str):
                state = "unknown_outcome"
        except Exception:
            state = "worker_error"
        known = {"awaiting_review", "completed", "idle", "safe_retry", "worker_error"}
        if state not in known:
            state = "unknown_outcome"
        with self._transaction() as db:
            old, token = db.execute(
                "SELECT failures,inflight FROM supervisor_state WHERE singleton=1").fetchone()
            if token != cycle:
                raise SupervisorBlocked("cycle_fence_changed")
            # Idle cannot clear a failure streak. Unknown effects require manual
            # reconciliation, even before the configured failure threshold.
            failures = 0 if state in ("awaiting_review", "completed") else (
                old if state == "idle" else old + 1)
            opened = int(state in ("unknown_outcome", "worker_error") or failures >= self.limit)
            db.execute("UPDATE supervisor_state SET failures=?,inflight=NULL,opened=? WHERE singleton=1",
                       (failures, opened))
        return {"state": state, "circuit_open": bool(opened),
                "consecutive_failures": failures,
                "recommended_sleep_sec": self.idle_seconds if opened or state != "awaiting_review" else 0}
