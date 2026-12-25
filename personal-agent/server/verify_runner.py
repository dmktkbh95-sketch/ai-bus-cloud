"""Opt-in, offline verification only; not wired to any service or legacy queue.

Use a separate SQLite database and a trusted local Git object store. The
coordinator/worker supplies authenticated actor identity, not request data.
Only reviewed blobs at the pinned commit leave Git. No worktree, hooks,
provider imports, remote fetch, retry, or unsandboxed test fallback.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

PINNED_SHA = "f21cf0c06433e4bc894a7b2ddb773d6261716515"
TEST_ID = "chat_draft_recovery"
ENTRY = "tests/test_chat_draft_recovery.mjs"
FILES = {
    ENTRY: "5ca53610059b194f71bd0cebbf705dd9fe18c781b7b8a68c92150cb3cf0f30f0",
    "app/js/main.js": "9c8b950eb4e27dbcc59a776c25b437db3d319785f459e2d475b0bfbd28445b92",
    "app/js/api.js": "6e90b4d6bf95935c65a13b4c3b8fa7bef974793127239b2600a4b5a637dbe672",
    "app/js/store.js": "f4ea6a5a663ec6e089634e46be585293ad6fde3ff136fe19ca8fe34f7f365fb4",
    "app/js/agent.js": "cfba78da21ad03733abaf25cc50d7fc4070085918892a609c27b1553f5b6951b",
}
MARKERS = {
    "http_500_keeps_draft": "HTTP 500 retains chat input",
    "pending_zero_extra_sends": "New draft survives pending request and duplicate sends zero extra",
    "manual_resubmit_http_200_clears": "A failed request can be manually retried and clears only on HTTP 200",
}
ACTORS = frozenset(("gpt", "gemini", "deepseek", "buddy", "groq"))
LEASE_SECONDS = 300
REVIEW_LIMIT = 3


class Blocked(RuntimeError):
    pass


@dataclass(frozen=True)
class Lease:
    job_id: int
    recipient: str
    token: str


def _clock(now):
    value = int(time.time()) if now is None else now
    if type(value) is not int or not 0 <= value <= 10**12:
        raise ValueError("invalid_time")
    return value


def init(con: sqlite3.Connection) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS verify_jobs (
      id INTEGER PRIMARY KEY, cycle TEXT NOT NULL, test_id TEXT NOT NULL,
      commit_sha TEXT NOT NULL, recipient TEXT NOT NULL,
      state TEXT NOT NULL CHECK(state IN ('queued','leased','review_required')),
      lease_token TEXT, lease_until INTEGER, reason TEXT, checks TEXT,
      changed_files INTEGER, paid_calls INTEGER, UNIQUE(cycle,test_id,commit_sha)
    )""")
    con.commit()


def offer(con, cycle, test_id, commit_sha, recipient, *, actor):
    if actor != "gpt":
        raise PermissionError("coordinator_required")
    if not isinstance(cycle, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cycle):
        raise ValueError("invalid_cycle")
    if test_id != TEST_ID or commit_sha != PINNED_SHA or recipient not in ACTORS:
        raise ValueError("unapproved_verification")
    with con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT id,recipient FROM verify_jobs WHERE cycle=? AND test_id=? AND commit_sha=?",
            (cycle, test_id, commit_sha),
        ).fetchone()
        if row:
            if row[1] != recipient:
                raise ValueError("conflicting_offer")
            return False, row[0]
        cur = con.execute(
            """INSERT INTO verify_jobs(cycle,test_id,commit_sha,recipient,state)
               VALUES(?,?,?,?,'queued')""", (cycle, test_id, commit_sha, recipient),
        )
        return True, cur.lastrowid


def _expire(con, now):
    con.execute("""UPDATE verify_jobs SET state='review_required',
      reason='E_LEASE_EXPIRED', lease_token=NULL, lease_until=NULL
      WHERE state='leased' AND lease_until<=?""", (now,))


def claim(con, *, actor, now=None):
    if actor not in ACTORS:
        raise PermissionError("unknown_worker")
    now = _clock(now)
    with con:
        con.execute("BEGIN IMMEDIATE")
        _expire(con, now)
        leased, review = con.execute(
            """SELECT count(CASE WHEN state='leased' THEN 1 END),
                      count(CASE WHEN state='review_required' THEN 1 END) FROM verify_jobs"""
        ).fetchone()
        if leased or review >= REVIEW_LIMIT:
            return None
        row = con.execute("""SELECT id FROM verify_jobs
           WHERE state='queued' AND recipient=? AND test_id=? AND commit_sha=?
           ORDER BY id LIMIT 1""", (actor, TEST_ID, PINNED_SHA)).fetchone()
        if row is None:
            return None
        token = secrets.token_hex(32)
        con.execute("""UPDATE verify_jobs SET state='leased', lease_token=?, lease_until=?
                     WHERE id=?""", (token, now + LEASE_SECONDS, row[0]))
        return Lease(row[0], actor, token)


def _finish(con, lease, *, now, reason, checks):
    with con:
        con.execute("BEGIN IMMEDIATE")
        _expire(con, now)
        measured = 0 if checks is not None else None
        cur = con.execute("""UPDATE verify_jobs SET state='review_required', reason=?,
          checks=?, changed_files=?, paid_calls=?, lease_token=NULL, lease_until=NULL
          WHERE id=? AND recipient=? AND state='leased' AND lease_token=? AND lease_until>?""",
          (reason, json.dumps(checks) if checks is not None else None, measured, measured,
           lease.job_id, lease.recipient, lease.token, now))
        return cur.rowcount == 1


def _spawn(args, *, timeout, env=None):
    return subprocess.run(args, shell=False, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=timeout, env={} if env is None else env)


def _stage(repo, dest):
    git = ["/usr/bin/git", "--no-replace-objects", "-C", str(repo.resolve()), "cat-file"]
    env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0"}
    if _spawn([*git, "-e", PINNED_SHA + "^{commit}"], env=env, timeout=8).returncode:
        raise Blocked("E_COMMIT_MISSING")
    for name, digest in FILES.items():
        blob = _spawn([*git, "blob", PINNED_SHA + ":personal-agent/" + name], env=env, timeout=8)
        if blob.returncode or hashlib.sha256(blob.stdout).hexdigest() != digest:
            raise Blocked("E_SNAPSHOT_MISMATCH")
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob.stdout)


def _sandbox(snapshot, node):
    # No inherited environment, host home, repo metadata, proc or host
    # sockets. bwrap failure must never fall back to direct Node.
    return ["/usr/bin/bwrap", "--unshare-all", "--unshare-net", "--die-with-parent",
            "--new-session", "--clearenv",
            "--ro-bind", "/usr/lib", "/usr/lib",
            "--ro-bind-try", "/lib", "/lib", "--ro-bind-try", "/lib64", "/lib64",
            "--ro-bind", str(node.resolve()), "/node",
            "--ro-bind", str(snapshot), "/snapshot", "--chdir", "/snapshot",
            "--remount-ro", "/", "--", "/node"]


def _parse(raw):
    try:
        results = json.loads(raw)["results"]
        labels = [row[0] for row in results
                  if isinstance(row, list) and len(row) >= 2
                  and isinstance(row[0], str) and type(row[1]) is bool]
        if len(labels) != len(results) or len(set(labels)) != len(labels):
            raise ValueError()
        entries = {r[0]: r[1] for r in results}
        return {key: entries[label] for key, label in MARKERS.items()}
    except (ValueError, TypeError, KeyError):
        raise Blocked("E_TEST_OUTPUT") from None


def _test(snapshot):
    args = _sandbox(snapshot, Path("/usr/bin/node"))
    try:
        probe = _spawn([*args, "--version"], timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        raise Blocked("E_SANDBOX_UNAVAILABLE") from None
    if probe.returncode or not re.fullmatch(rb"v(?:1[89]|[2-9][0-9])\.\d+\.\d+\n?", probe.stdout):
        raise Blocked("E_SANDBOX_UNAVAILABLE")
    test = _spawn([*args, "/snapshot/" + ENTRY], timeout=30)
    checks = _parse(test.stdout)
    if test.returncode not in (0, 1) or (test.returncode == 0 and not all(checks.values())):
        raise Blocked("E_TEST_OUTPUT")
    return checks, test.returncode == 0


def run_once(con, *, actor, repo: Path):
    """Process at most one lease; a crash expires to review, never replay."""
    lease = claim(con, actor=actor)
    if lease is None:
        return False
    checks = None
    try:
        with tempfile.TemporaryDirectory(prefix="haru-verify-") as tmp:
            snapshot = Path(tmp)
            _stage(repo, snapshot)
            checks, passed = _test(snapshot)
        reason = "OK" if passed else "E_TEST_FAILED"
    except Blocked as exc:
        reason = str(exc)
    except subprocess.TimeoutExpired:
        reason = "E_TIMEOUT"
    except OSError:
        reason = "E_LOCAL_IO"
    _finish(con, lease, now=_clock(None), reason=reason, checks=checks)
    return True
