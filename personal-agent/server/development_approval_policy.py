"""Derive bound execution manifests from the project owner's internal scope registry."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

from autonomous_code_runner import SAFE_TASK, TEST_PATTERN, safe_path
from canonical_backlog_intake import canonical_tasks


POLICY_NAME = "project-owner-internal-development-v1"
CATALOGS = ("catalog.json", "backlog.json")
PROTECTED_FILENAMES = {
    "app.py", "autonomous_code_loop.py", "autonomous_code_runner.py", "budget_ledger.py",
    "budgeted_model_patch.py", "development_approval_policy.py", "durable_task_queue.py",
    "durable_worker_adapter.py", "haru_dev_service.py", "haru_dev_github.py",
    "haru_mac_development.py", "macos_dev_sandbox.py", "providers.py", "tools.py",
}


def task_digest(task):
    definition = {key: value for key, value in task.items() if key not in ("state", "status")}
    raw = json.dumps(definition, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def atomic_json(path, value):
    raw = (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()
    if path.is_file() and path.read_bytes() == raw:
        return raw
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
    os.replace(output.name, path)
    return raw


def refresh(state, policy_path, *, canonical_dir=None):
    policy = json.loads(policy_path.read_bytes())
    if (policy.get("policy") != POLICY_NAME or policy.get("catalogs") != list(CATALOGS)
            or not isinstance(policy.get("scopes"), dict)):
        raise ValueError("invalid_development_policy")

    items = {}
    for filename in CATALOGS:
        for task in json.loads((state / filename).read_bytes())["items"]:
            ident = task["id"]
            if not SAFE_TASK.fullmatch(ident) or ident in items:
                raise ValueError("invalid_or_duplicate_catalog_id")
            items[ident] = task

    canonical, conflicts = {}, set()
    if canonical_dir is not None:
        canonical = canonical_tasks(canonical_dir)
        for ident, task in canonical.items():
            if not SAFE_TASK.fullmatch(ident):
                raise ValueError("invalid_canonical_task_id")
            if ident in items and task_digest(items[ident]) != task_digest(task):
                # Do not overwrite a changed host definition or inherit its scope.
                conflicts.add(ident)
            else:
                items.setdefault(ident, task)

    dispatch, manifest, needs_rescoping = [], [], []
    for ident, scope in policy["scopes"].items():
        task = items.get(ident)
        if ident in conflicts or task is None or task_digest(task) != scope["task_sha256"]:
            needs_rescoping.append(ident)
            continue
        paths, tests, brief = scope["paths"], scope["tests"], scope["brief"]
        if (not paths or any(not safe_path(path) or Path(path).name in PROTECTED_FILENAMES
                             for path in paths)
                or not tests or any(not TEST_PATTERN.fullmatch(test) for test in tests)
                or not isinstance(brief, str) or not brief or len(brief) > 4000):
            raise ValueError("unsafe_development_scope")
        dispatch.append({**task, "text": task["text"] + "\nImplementation constraints: " + brief})
        manifest.append({"id": ident, "approved": True, "paths": paths, "tests": tests})
    catalog_path, approvals_path = state / "dispatch-catalog.json", state / "approvals.json"
    raw = atomic_json(catalog_path, {"items": dispatch})
    atomic_json(approvals_path, {"catalog_sha256": hashlib.sha256(raw).hexdigest(),
                                 "approved": manifest, "policy": POLICY_NAME})
    coverage = {
        "catalog_tasks": len(items), "executable_scopes": len(dispatch),
        "changed_or_missing_scopes": needs_rescoping,
    }
    if canonical_dir is not None:
        approved = {task["id"] for task in dispatch} & canonical.keys()
        coverage["canonical_backlog"] = {
            "original_tasks": len(canonical), "packages": 78,
            "exact_scope_approved": len(approved),
            "not_executable": len(canonical) - len(approved),
            "missing_scope_ids": sorted(set(canonical) - policy["scopes"].keys()),
            "conflicting_definition_ids": sorted(conflicts),
            "rescope_ids": sorted(set(needs_rescoping) & canonical.keys()),
        }
    return catalog_path, approvals_path, coverage
