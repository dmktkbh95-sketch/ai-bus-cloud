"""Read-only exact-SHA ancestry audit for consolidation candidates.

History inclusion is not semantic equivalence, review approval, merge authority,
or permission to close a source PR. No raw patches or credentials are emitted.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import sys
import urllib.error

from preflight import GitHub

SHA = re.compile(r"[0-9a-f]{40}")
MAX_SOURCES = 100


def _sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ValueError("invalid_commit_sha")
    return value


def _snapshot(api, number):
    item = api.get("/repos/" + api.repo + "/pulls/" + str(number))
    if item["number"] != number or item.get("state") != "open":
        raise ValueError("not_open_source_or_target")
    head, base = item["head"], item["base"]
    if (head["repo"]["full_name"] != api.repo
            or base["repo"]["full_name"] != api.repo):
        raise ValueError("foreign_repository")
    return (_sha(head["sha"]), _sha(base["sha"]), base["ref"])


def audit(api, target, expected_head, expected_base, sources, *, workers=4):
    if (type(target) is not int or target < 1
            or not isinstance(sources, (list, tuple))
            or not 1 <= len(sources) <= MAX_SOURCES
            or any(type(n) is not int or n < 1 or n == target for n in sources)
            or len(set(sources)) != len(sources)
            or type(workers) is not int or not 1 <= workers <= 4):
        raise ValueError("invalid_audit_scope")
    exact = (_sha(expected_head), _sha(expected_base), "haru/staging")
    if _snapshot(api, target) != exact:
        raise ValueError("target_snapshot_mismatch")

    def one(number):
        original = _snapshot(api, number)
        source_head = original[0]
        result = api.get("/repos/" + api.repo + "/compare/" +
                         source_head + "..." + expected_head + "?per_page=1")
        common = _sha(result["merge_base_commit"]["sha"])
        base = _sha(result["base_commit"]["sha"])
        ahead, behind = result["ahead_by"], result["behind_by"]
        if (base != source_head or any(type(v) is not int or v < 0 for v in (ahead, behind))
                or result["status"] != (
                    "diverged" if ahead and behind else "ahead" if ahead
                    else "behind" if behind else "identical")
                or (behind == 0) != (common == source_head)):
            raise ValueError("inconsistent_compare_evidence")
        # A source branch may have changed since the initial snapshot.
        if _snapshot(api, number) != original:
            raise ValueError("source_changed_during_audit")
        return {"pr": number, "head": source_head,
                "candidate_ahead_by": ahead, "candidate_behind_by": behind,
                "history_included": behind == 0,
                "classification": "history_included" if behind == 0 else "needs_integration_analysis"}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(one, sorted(sources)))
    if _snapshot(api, target) != exact:
        raise ValueError("target_changed_during_audit")
    return {"target_pr": target, "target_head": expected_head,
            "target_base": expected_base, "source_count": len(rows),
            "history_included_count": sum(r["history_included"] for r in rows),
            "needs_analysis_count": sum(not r["history_included"] for r in rows),
            "sources": rows, "semantic_equivalence_verified": False,
            "close_authorized": False, "merge_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="dmktkbh95-sketch/ai-bus-cloud")
    parser.add_argument("--target", type=int, required=True)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--expected-base", required=True)
    parser.add_argument("--source", type=int, action="append", required=True)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=4)
    args = parser.parse_args(argv)
    try:
        report = audit(GitHub(os.environ.get("GH_TOKEN"), args.repo),
                       args.target, args.expected_head, args.expected_base,
                       args.source, workers=args.workers)
        print(json.dumps(report, sort_keys=True))
        return 0
    except (ValueError, KeyError, TypeError, OSError, urllib.error.URLError) as exc:
        print(json.dumps({"status":"unknown","error_type":type(exc).__name__}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
