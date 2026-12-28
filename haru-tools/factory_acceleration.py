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
import sys
import time
import offline_ci

SHA = re.compile(r"[0-9a-f]{40}")
MAX_WORKERS = 20
GIB = 1024 ** 3

def linux_limits(cpus, available, proc=Path("/proc/self")):
    """Read cgroup-v2 limits at the process and visible ancestors."""
    try:
        entries = [row.split(":", 2)[2] for row in (proc / "cgroup").read_text().splitlines() if row.startswith("0::")]
        if len(entries) != 1:
            raise ValueError("unknown cgroup")
        relative = Path(entries[0])
        if not relative.is_absolute() or ".." in relative.parts:
            raise ValueError("invalid cgroup")
        mounts = []
        for row in (proc / "mountinfo").read_text().splitlines():
            left, sep, right = row.partition(" - ")
            if sep and right.split()[0] == "cgroup2":
                fields = left.split()
                if fields[3] == "/" and chr(92) not in fields[4]:
                    mounts.append(Path(fields[4]))
        if len(mounts) != 1 or available is None:
            raise ValueError("unresolved cgroup mount or memory")
        mount = mounts[0].resolve(strict=True)
        group = (mount / relative.relative_to("/")).resolve(strict=True)
        if not group.is_relative_to(mount):
            raise ValueError("invalid cgroup path")
        for node in (group, *group.parents):
            if not node.is_relative_to(mount):
                break
            cpu_file, mem_file = node / "cpu.max", node / "memory.max"
            if node == mount and not cpu_file.exists() and not mem_file.exists():
                break
            quota, period = cpu_file.read_text().split()
            period = int(period)
            if period <= 0:
                raise ValueError("invalid cpu period")
            if quota != "max":
                quota = int(quota)
                if quota <= 0:
                    raise ValueError("invalid cpu quota")
                cpus = min(cpus, max(1, quota // period))
            current = int((node / "memory.current").read_text())
            if current < 0:
                raise ValueError("invalid memory use")
            for name in ("memory.max", "memory.high"):
                limit = (node / name).read_text().strip()
                if limit != "max":
                    maximum = int(limit)
                    if maximum < 0:
                        raise ValueError("invalid memory limit")
                    available = min(available, max(0, maximum - current))
            if node == mount:
                break
        return cpus, available, True
    except (OSError, ValueError, IndexError, RuntimeError):
        return min(cpus, 1), available, False


def darwin_available():
    """Conservative advisory free-memory estimate from built-in macOS tools.

    Query mode only; never allocate memory or invoke pressure simulation.
    An unparseable, timed-out or unhealthy observation fails closed.
    """
    try:
        mem = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True,
                             text=True, check=True, timeout=3).stdout.strip()
        report = subprocess.run(["/usr/bin/memory_pressure", "-Q"], capture_output=True,
                                text=True, check=True, timeout=3).stdout
        matches = re.findall(r"^System-wide memory free percentage:\s*(\d{1,3})%\s*$",
                             report, flags=re.MULTILINE)
        if not re.fullmatch(r"[0-9]{1,20}", mem) or len(matches) != 1:
            return None
        total, percent = int(mem), int(matches[0])
        if total < GIB or percent > 100:
            return None
        return total * percent // 100
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def capacity(requested, cpus=None, available=None):
    if type(requested) is not int or not 1 <= requested <= MAX_WORKERS:
        raise ValueError("workers must be 1..20")
    observed = cpus is None or available is None
    if cpus is None:
        cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    if available is None:
        if sys.platform == "darwin":
            available = darwin_available()
        else:
            try:
                fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
                available = int(fields["MemAvailable"].split()[0]) * 1024
            except (OSError, KeyError, ValueError):
                available = None
    if type(cpus) is not int or cpus < 1:
        raise ValueError("invalid cpu measurement")
    if available is not None and (type(available) is not int or available < 0):
        return 0
    if observed and sys.platform == "linux" and Path("/proc/self").exists():
        cpus, available, _ = linux_limits(cpus, available)
    if available is None:
        return min(requested, 1)
    memory_slots = max(0, (available - GIB) // (3 * GIB // 2))
    # Laptop lane is intentionally limited to four local test workers.
    host_limit = 4 if sys.platform == "darwin" else MAX_WORKERS
    return min(requested, max(1, cpus - 1), memory_slots, host_limit)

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
