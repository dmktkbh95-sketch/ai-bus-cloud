"""Bounded, local-only factory scaling and speculative integration preflight.

No remote calls, ref updates, approvals, or production changes. Run on a trusted
isolated clone with already-fetched approved candidate SHAs.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import time
import offline_ci

SHA = re.compile(r"[0-9a-f]{40}")
MAX_WORKERS = 20
GIB = 1024 ** 3

def capacity(requested, cpus=None, available=None):
    if type(requested) is not int or not 1 <= requested <= MAX_WORKERS:
        raise ValueError("workers must be 1..20")
    if cpus is None:
        cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
        try:
            quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
            if quota != "max":
                cpus = min(cpus, max(1, int(quota) // int(period)))
        except (OSError, ValueError, ZeroDivisionError):
            pass
    if available is None:
        try:
            fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
            available = int(fields["MemAvailable"].split()[0]) * 1024
            limit = Path("/sys/fs/cgroup/memory.max")
            if limit.exists() and limit.read_text().strip() != "max":
                available = min(available, int(limit.read_text()) - int(Path("/sys/fs/cgroup/memory.current").read_text()))
        except (OSError, KeyError, ValueError):
            available = None
    if type(cpus) is not int or cpus < 1:
        raise ValueError("invalid cpu measurement")
    if available is not None and (type(available) is not int or available < 0):
        return 0
    # Unknown memory => do not expand beyond existing baseline.
    if available is None:
        return min(requested, max(1, cpus - 1), 2)
    # Reserve 1 GiB for host and 1.5 GiB per independent test process.
    memory_slots = max(0, (available - GIB) // (3 * GIB // 2))
    return min(requested, max(1, cpus - 1), memory_slots)

def git(repo, *args):
    env = {"PATH": os.environ.get("PATH", ""), "LANG": "C", "LC_ALL": "C",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "HARU preflight",
           "GIT_AUTHOR_EMAIL": "haru-preflight@localhost",
           "GIT_COMMITTER_NAME": "HARU preflight",
           "GIT_COMMITTER_EMAIL": "haru-preflight@localhost"}
    return subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull,
                           "-c", "rerere.enabled=false", *args],
                          cwd=repo, env=env, capture_output=True, text=True,
                          timeout=45, check=False)

def check_sha(repo, sha):
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError("exact SHA required")
    p = git(repo, "cat-file", "-t", sha)
    if p.returncode != 0 or p.stdout.strip() != "commit":
        raise ValueError("commit unavailable")
    return sha

def batch(repo, base, heads):
    """Build prefix trees like Zuul dependent pipelines, never update refs.

    Each speculative prefix is a candidate for complete CI, not merge approval.
    Stop at first conflict; downstream candidates are blocked, not skipped.
    """
    if not 1 <= len(heads) <= 20 or len(heads) != len(set(heads)):
        raise ValueError("one to twenty distinct candidates required")
    base = check_sha(repo, base)
    for h in heads:
        check_sha(repo, h)
    current, rows, blocked = base, [], False
    for h in heads:
        row = {"head": h, "base": current, "approval_granted": False}
        if blocked:
            row["state"] = "blocked_by_predecessor"
        else:
            ancestry = git(repo, "merge-base", "--is-ancestor", h, current)
            if ancestry.returncode == 0:
                row["state"] = "ancestry_included"
            elif ancestry.returncode != 1:
                row["state"], blocked = "git_error", True
            else:
                p = git(repo, "merge-tree", "--write-tree", current, h)
                tree = p.stdout.splitlines()[0] if p.stdout else ""
                if p.returncode == 1:
                    row["state"], blocked = "conflict", True
                elif p.returncode != 0 or not SHA.fullmatch(tree):
                    row["state"], blocked = "git_error", True
                else:
                    c = git(repo, "commit-tree", tree, "-p", current, "-p", h,
                            "-m", "HARU speculative preflight; not approved")
                    new = c.stdout.strip()
                    if c.returncode or not SHA.fullmatch(new):
                        row["state"], blocked = "git_error", True
                    else:
                        current = new
                        row.update(state="candidate_requires_full_ci", tree=tree, candidate=new)
        rows.append(row)
    return {"base": base, "items": rows, "candidate": current,
            "merge_authorized": False, "deployment_performed": False}

def test_lane(requested):
    slots = capacity(requested)
    modules = tuple(offline_ci.FULL)
    workers = min(slots, len(modules))
    if workers < 1:
        raise RuntimeError("insufficient host capacity or empty regression suite")
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = tuple(pool.map(offline_ci.run_one, modules))
    module_execution_passed = all(
        r.code == 0 and r.ran > r.skipped + r.expected_failures for r in results)
    coverage_complete = all(
        r.ran > 0 and r.skipped == 0 and r.expected_failures == 0 for r in results)
    return {"workers": workers, "capacity_slots": slots, "requested": requested,
            "seconds": round(time.monotonic() - start, 3),
            "modules": [{"name": r.name, "exit_code": r.code, "ran": r.ran,
                         "skipped": r.skipped, "expected_failures": r.expected_failures,
                         "seconds": round(r.seconds, 3)} for r in results],
            "module_execution_passed": module_execution_passed,
            "coverage_complete": coverage_complete,
            "passed": module_execution_passed and coverage_complete,
            "merge_authorized": False}

def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("capacity", "test"):
        q = sub.add_parser(name)
        q.add_argument("--workers", type=int, default=8)
    q = sub.add_parser("batch")
    q.add_argument("--repo", type=Path, required=True)
    q.add_argument("--base", required=True)
    q.add_argument("heads", nargs="+")
    args = p.parse_args()
    if args.cmd == "capacity":
        result = {"workers": capacity(args.workers), "requested": args.workers}
    elif args.cmd == "test":
        result = test_lane(args.workers)
    else:
        result = batch(args.repo, args.base, args.heads)
    print(json.dumps(result, sort_keys=True))
    if args.cmd == "test":
        return int(not result["passed"])
    if args.cmd == "batch":
        return int(any(row["state"] not in ("ancestry_included", "candidate_requires_full_ci") for row in result["items"]))
    return int(result["workers"] < 1)

if __name__ == "__main__":
    raise SystemExit(main())
