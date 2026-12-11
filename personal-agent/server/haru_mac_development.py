"""Execute one approved, local-only Mac development tick."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from autonomous_code_loop import run_approved_code_task
from durable_task_queue import DurableQueue
from haru_dev_service import LocalScheduler


def tick(repo, state, catalog, approvals, base):
    if not approvals.is_file():
        return {"state": "waiting_for_approval_manifest", "local_validation": True}
    state.mkdir(parents=True, exist_ok=True)
    queue = DurableQueue(state / "tasks.db")
    scheduler = LocalScheduler(state / "model-calls.db", ["qwen2.5-coder:7b"], "gemma3:270m")
    result = run_approved_code_task(
        queue, catalog, approvals, "haru-mac", scheduler=scheduler, ledger=None,
        repo_root=repo, work_root=state / "work", evidence_root=state / "evidence",
        base=base, allow_unrelated_review=True, local_validation=True,
    )
    with closing(sqlite3.connect(queue.path)) as db:
        counts = dict(db.execute("SELECT state, COUNT(*) FROM tasks GROUP BY state"))
    return {**result, "counts": counts, "local_validation": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "state", "catalog", "approvals"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    result = tick(args.repo, args.state, args.catalog, args.approvals, args.base)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
