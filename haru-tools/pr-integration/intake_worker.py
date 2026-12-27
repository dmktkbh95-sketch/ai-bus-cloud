"""Process approved local ZIP snapshots using HARU's existing durable queue."""
import argparse
import hashlib
import io
from itertools import islice
import json
import os
import stat
import time
import uuid
import zipfile
import zlib
from pathlib import Path

from durable_task_queue import DurableQueue
from feature_inventory import audit_package

MAX_ARCHIVE = 20_000_000
MAX_SPOOL_FILES = 32
MAX_DIRECTORY_ENTRIES = 128
LEASE_SECONDS = 120


def read_snapshot(path):
    """Read one bounded regular file without following a spool symlink."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("not a regular file")
        snapshot = source.read(MAX_ARCHIVE + 1)
    if len(snapshot) > MAX_ARCHIVE:
        raise ValueError("archive too large")
    return snapshot


def cycle(queue, spool, worker, max_workers=1):
    candidates = {}
    with os.scandir(spool) as entries:
        names = [entry.name for entry in islice(entries, MAX_DIRECTORY_ENTRIES + 1)]
    paths = sorted(spool / name for name in names if name.endswith(".zip"))
    if len(names) > MAX_DIRECTORY_ENTRIES or len(paths) > MAX_SPOOL_FILES:
        return {"status": "spool_limit", "max_files": MAX_SPOOL_FILES,
                "max_entries": MAX_DIRECTORY_ENTRIES}
    for path in paths:
        try:
            digest = hashlib.sha256(read_snapshot(path)).hexdigest()
        except (ValueError, OSError):
            continue
        candidates.setdefault("zip:" + digest, path)
    tasks = [{"id": tid, "status": "candidate", "paths": [tid]}
             for tid in candidates]
    added = queue.admit(tasks, candidates, (), limit=MAX_SPOOL_FILES, count_only_approved=True)
    lease = queue.claim(worker, int(time.time()), ttl=LEASE_SECONDS,
                        max_workers=max_workers, approved_tasks=tasks)
    if lease is None:
        return {"admitted": len(added), "status": "idle"}
    tid, token = lease
    try:
        snapshot = read_snapshot(candidates[tid])
        if "zip:" + hashlib.sha256(snapshot).hexdigest() != tid:
            raise OSError("archive snapshot changed")
        if not queue.heartbeat(tid, worker, token, int(time.time()), ttl=LEASE_SECONDS):
            return {"id": tid, "status": "lease_lost"}
        report = audit_package(io.BytesIO(snapshot))
    except OSError as error:
        ok = queue.fail(tid, worker, token, int(time.time()), type(error).__name__,
                        retryable=True, max_attempts=2)
        return {"id": tid, "status": "attempt_failed" if ok else "lease_lost"}
    except (ValueError, KeyError, TypeError, SyntaxError, EOFError, RecursionError, NotImplementedError,
            zipfile.BadZipFile, zlib.error) as error:
        ok = queue.fail(tid, worker, token, int(time.time()), type(error).__name__)
        return {"id": tid, "status": "invalid_archive" if ok else "lease_lost"}
    timestamp = int(time.time())
    receipt = {"task_id": tid, "archive_sha256": tid.removeprefix("zip:"), "finished_at": timestamp,
               "worker": worker, "lease_token": token, "report": report}
    ok = queue.finish(tid, worker, token, timestamp, receipt)
    return {"id": tid, "status": "awaiting_review" if ok else "lease_lost",
            "features": len(report["features"])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spool", type=Path, required=True, help="Private approved ZIP directory")
    parser.add_argument("--db", type=Path, required=True, help="Dedicated intake SQLite database")
    parser.add_argument("--poll-seconds", type=int, default=0, help="Zero runs one cycle")
    args = parser.parse_args(argv)
    if not args.spool.is_dir() or args.poll_seconds < 0:
        parser.error("the spool must exist and polling interval cannot be negative")
    queue = DurableQueue(args.db)
    worker = uuid.uuid4().hex
    while True:
        result = cycle(queue, args.spool, worker)
        print(json.dumps(result, sort_keys=True), flush=True)
        if not args.poll_seconds:
            return
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    main()
