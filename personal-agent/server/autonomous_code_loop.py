"""Refill approved development tasks and run two isolated code workers.

Supply model_patch from the existing collab scheduler with its budget ledger.
The approval manifest is an explicit operator-controlled input, never model output.
"""
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from autonomous_code_runner import CodeRunner, safe_path


def admit_approved(queue, catalog_path, approval_path):
    raw = Path(catalog_path).read_bytes()
    catalog = json.loads(raw)
    approval = json.loads(Path(approval_path).read_text())
    digest = hashlib.sha256(raw).hexdigest()
    if approval.get("catalog_sha256") != digest or not isinstance(approval.get("approved"), list):
        raise ValueError("approval_catalog_mismatch")
    catalog_items = catalog.get("items", [])
    by_id = {item["id"]: item for item in catalog_items}
    if len(by_id) != len(catalog_items):
        raise ValueError("duplicate_catalog_ids")
    tasks = []
    for entry in approval["approved"]:
        ident = entry.get("id")
        if entry.get("approved") is not True or ident not in by_id:
            raise ValueError("unapproved_or_unknown_task")
        paths, tests = entry.get("paths"), entry.get("tests")
        if (not isinstance(paths, list) or not paths or any(not safe_path(p) for p in paths)
                or not isinstance(tests, list) or not tests
                or any(not isinstance(t, str) or not t.startswith("test_")
                       or not t.endswith(".py") for t in tests)):
            raise ValueError("invalid_approval_scope")
        task = dict(by_id[ident])
        task.update(paths=paths, tests=tests)
        tasks.append(task)
    return queue.admit(tasks, {x["id"] for x in tasks}, queue.completed_ids())


def run_forever(queue, catalog_path, approval_path, runner_factory, stop=None, idle_seconds=5):
    """A caller-owned service runs this; model_patch must be budget gated."""
    stop = stop or threading.Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        while not stop.is_set():
            admit_approved(queue, catalog_path, approval_path)
            futures = [pool.submit(runner_factory().run_once, f"code-worker-{i}")
                       for i in (1, 2)]
            results = [f.result() for f in futures]
            if all(r["state"] == "idle" for r in results):
                stop.wait(idle_seconds)
