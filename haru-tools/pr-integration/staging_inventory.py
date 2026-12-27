"""Read-only, exact-staging inventory of explicitly scoped open HARU PRs.

One compare per distinct source head. Ancestry is not semantic equivalence
or authority to merge/close. No code, secrets or mutable refs are emitted.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
import urllib.error

from ancestry_audit import _sha
from preflight import GitHub

MAX_SOURCES = 200


def _staging(api):
    row = api.get("/repos/" + api.repo + "/git/ref/heads/haru/staging")
    if row["ref"] != "refs/heads/haru/staging" or row["object"]["type"] != "commit":
        raise ValueError("invalid_staging_ref")
    return _sha(row["object"]["sha"])


def _scoped_snapshot(api, numbers):
    wanted = set(numbers)
    rows = {}
    for item in api.pages("/repos/" + api.repo + "/pulls?state=open&sort=created&direction=asc"):
        number = item["number"]
        if number not in wanted:
            continue
        if number in rows or item.get("state") != "open":
            raise ValueError("duplicate_or_nonopen_pr")
        head, base = item["head"], item["base"]
        if (head["repo"]["full_name"] != api.repo
                or base["repo"]["full_name"] != api.repo):
            raise ValueError("foreign_repository")
        rows[number] = (_sha(head["sha"]), _sha(base["sha"]), base["ref"])
    if set(rows) != wanted:
        raise ValueError("incomplete_scoped_inventory")
    return rows


def inventory(api, expected_staging, sources, *, workers=4):
    staging = _sha(expected_staging)
    if (not isinstance(sources, (list, tuple))
            or not 1 <= len(sources) <= MAX_SOURCES
            or any(type(n) is not int or n < 1 for n in sources)
            or len(set(sources)) != len(sources)
            or type(workers) is not int or not 1 <= workers <= 4):
        raise ValueError("invalid_inventory_scope")
    if _staging(api) != staging:
        raise ValueError("staging_snapshot_mismatch")
    first = _scoped_snapshot(api, sources)
    unique_heads = sorted({row[0] for row in first.values()})

    def compare(head):
        result = api.get("/repos/" + api.repo + "/compare/" +
                         staging + "..." + head + "?per_page=1")
        common = _sha(result["merge_base_commit"]["sha"])
        base = _sha(result["base_commit"]["sha"])
        ahead, behind = result["ahead_by"], result["behind_by"]
        if (base != staging
                or any(type(v) is not int or v < 0 for v in (ahead, behind))
                or result["status"] != ("diverged" if ahead and behind else
                    "ahead" if ahead else "behind" if behind else "identical")
                or (ahead == 0) != (common == head)
                or (behind == 0) != (common == staging)):
            raise ValueError("inconsistent_compare_evidence")
        return head, (ahead, behind)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        compared = dict(pool.map(compare, unique_heads))
    if _scoped_snapshot(api, sources) != first or _staging(api) != staging:
        raise ValueError("snapshot_changed_during_inventory")
    rows = []
    for number, (head, base, base_ref) in sorted(first.items()):
        ahead, behind = compared[head]
        rows.append({"pr": number, "head": head, "base": base, "base_ref": base_ref,
                     "ahead_of_staging": ahead, "behind_staging": behind,
                     "classification": "history_included" if ahead == 0
                     else "needs_integration_analysis"})
    included = sum(r["classification"] == "history_included" for r in rows)
    return {"staging_sha": staging, "scope": "explicit_open_prs",
            "source_count": len(rows), "unique_head_count": len(unique_heads),
            "history_included_count": included,
            "needs_analysis_count": len(rows) - included, "sources": rows,
            "semantic_equivalence_verified": False,
            "close_authorized": False, "merge_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="dmktkbh95-sketch/ai-bus-cloud")
    parser.add_argument("--expected-staging", required=True)
    parser.add_argument("--source", type=int, action="append", required=True)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=4)
    args = parser.parse_args(argv)
    try:
        report = inventory(GitHub(os.environ.get("GH_TOKEN"), args.repo),
                           args.expected_staging, args.source, workers=args.workers)
        print(json.dumps(report, sort_keys=True))
        return 0
    except (ValueError, KeyError, TypeError, AttributeError, OSError,
            urllib.error.URLError) as exc:
        print(json.dumps({"status": "unknown", "error_type": type(exc).__name__}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
