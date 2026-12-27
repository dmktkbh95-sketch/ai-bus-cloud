"""Build deterministic, bounded independent-review packets for a single PR.

Read-only inventory, not approval. No code, prompts, secrets or raw diff in output.
Each packet is bound to the exact PR head/base and complete inventory digest.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import PurePosixPath

from preflight import GitHub

SHA = re.compile(r"[0-9a-f]{40}")
STATUSES = frozenset(("added", "modified", "removed", "renamed", "copied", "changed", "unchanged"))
LANES = ("infra", "integration", "queue", "provider", "worker", "app", "tests", "docs", "other")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


def valid_path(path):
    return (isinstance(path, str) and 0 < len(path) <= 4096 and not path.startswith("/")
            and not any(ord(c) < 32 or ord(c) == 127 for c in path)
            and "\\" not in path and all(p not in ("", ".", "..") for p in path.split("/"))
            and str(PurePosixPath(path)) == path)


def lane(path):
    name = PurePosixPath(path).name
    if path.startswith((".github/", "personal-agent/deploy/")) or name in ("iam-policy.json", "ssm-document.json", "github-app.json"):
        return "infra"
    if path.startswith("haru-tools/"):
        return "integration"
    if name.startswith("test_") or "/tests/" in path:
        return "tests"
    if path.startswith(("docs/", "personal-agent/docs/")) or name.endswith(".md"):
        return "docs"
    if path.startswith("personal-agent/app/"):
        return "app"
    if any(w in name for w in ("queue", "approval", "backlog", "receipt", "lease")):
        return "queue"
    if any(w in name for w in ("provider", "quota", "budget", "model", "dispatch")):
        return "provider"
    if any(w in name for w in ("worker", "development", "review", "sandbox", "autonomous", "runner")):
        return "worker"
    return "other"


def packets(pr, rows, *, max_files=12, max_lines=1800):
    for key in ("head", "base"):
        if not SHA.fullmatch(pr[key]["sha"]):
            raise ValueError("invalid_pr_sha")
    number = pr["number"]
    if type(number) is not int or number <= 0:
        raise ValueError("invalid_pr_number")
    if (type(max_files) is not int or not 1 <= max_files <= 40
            or type(max_lines) is not int or not 1 <= max_lines <= 20000):
        raise ValueError("invalid_packet_bound")
    expected = pr.get("changed_files")
    if (not isinstance(rows, list) or type(expected) is not int or expected < 1
            or expected > 2000 or len(rows) != expected):
        raise ValueError("incomplete_inventory")
    normalized, seen = [], set()
    for row in rows:
        path, status = row["filename"], row["status"]
        previous = row.get("previous_filename")
        if not valid_path(path) or path in seen or status not in STATUSES:
            raise ValueError("invalid_or_duplicate_file")
        if (status in ("renamed", "copied") and not valid_path(previous)
                or previous is not None and not valid_path(previous)
                or previous == path):
            raise ValueError("invalid_previous_path")
        add, delete = row["additions"], row["deletions"]
        if any(type(v) is not int or v < 0 for v in (add, delete)):
            raise ValueError("invalid_line_counts")
        seen.add(path)
        # Cross-lane rename/copy belongs to the earlier (higher-priority) lane.
        group = min((lane(p) for p in (path, previous) if p), key=LANES.index)
        normalized.append({"path": path, "previous_path": previous, "status": status,
                           "additions": add, "deletions": delete, "lane": group})
    normalized.sort(key=lambda item: (LANES.index(item["lane"]), item["path"]))
    identity = {"number": number, "head": pr["head"]["sha"], "base": pr["base"]["sha"],
                "base_ref": pr["base"]["ref"], "inventory_sha256": digest(normalized)}
    groups = []
    def emit(group, files):
        if files:
            total = sum(f["additions"] + f["deletions"] for f in files)
            groups.append({"id": digest([identity, group, files]), "lane": group,
                           "files": files, "line_count": total,
                           "oversize": total > max_lines,
                           "status": "review_required"})
    for group in LANES:
        current, lines = [], 0
        for f in (r for r in normalized if r["lane"] == group):
            size = f["additions"] + f["deletions"]
            if current and (len(current) >= max_files or lines + size > max_lines):
                emit(group, current)
                current, lines = [], 0
            current.append(f)
            lines += size
            if size > max_lines:
                emit(group, current)
                current, lines = [], 0
        emit(group, current)
    if sum(len(p["files"]) for p in groups) != expected:
        raise ValueError("packet_coverage_mismatch")
    return {**identity, "file_count": expected, "packet_count": len(groups),
            "packets": groups, "approval_granted": False, "merge_authorized": False}


def capture(api, number, expected_head, expected_base, *, expected_base_ref="haru/staging", **limits):
    if type(number) is not int or number < 1:
        raise ValueError("invalid_pr_number")
    # Explicitly scoped stacked candidates may be packetized concurrently.
    # This does NOT change preflight's staging-only merge gate.
    if (not isinstance(expected_base_ref, str) or len(expected_base_ref) > 240
            or not re.fullmatch(r"haru/[A-Za-z0-9][A-Za-z0-9._/-]*", expected_base_ref)
            or any(p in ("", ".", "..") or p.endswith(".lock") or p.startswith(".")
                   for p in expected_base_ref.split("/"))
            or ".." in expected_base_ref or expected_base_ref.endswith(".")):
        raise ValueError("invalid_review_base_ref")
    route = "/repos/" + api.repo + "/pulls/" + str(number)
    original = api.get(route)
    def matches(pr):
        return (pr["number"] == number and pr.get("state") == "open"
                and pr["head"]["sha"] == expected_head and pr["base"]["sha"] == expected_base
                and pr["base"]["ref"] == expected_base_ref)
    if not matches(original):
        raise ValueError("target_snapshot_mismatch")
    result = packets(original, api.pages(route + "/files"), **limits)
    current = api.get(route)
    if (not matches(current) or current.get("changed_files") != original.get("changed_files")):
        raise ValueError("target_changed_during_inventory")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="dmktkbh95-sketch/ai-bus-cloud")
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--expected-base", required=True)
    parser.add_argument("--expected-base-ref", default="haru/staging",
                        help="Exact stacked HARU base for read-only review inventory")
    parser.add_argument("--max-files", type=int, default=12)
    parser.add_argument("--max-lines", type=int, default=1800)
    args = parser.parse_args(argv)
    try:
        result = capture(GitHub(os.environ.get("GH_TOKEN"), args.repo), args.pr,
                         args.expected_head, args.expected_base,
                         expected_base_ref=args.expected_base_ref,
                         max_files=args.max_files, max_lines=args.max_lines)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(json.dumps({"status":"unknown","error_type":type(error).__name__}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
