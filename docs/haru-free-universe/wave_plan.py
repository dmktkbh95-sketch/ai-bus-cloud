"""Read-only, deterministic discovery review batches. Never dispatches or installs."""
import argparse
import json
from collections import defaultdict, deque
from pathlib import Path

ORDER = ("infra", "library", "ml_library", "mcp", "hosted", "public_api", "selfhosted")


def plan(rows, *, reviewed_ids=(), limit=35, batch_size=5):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid review limit")
    if type(batch_size) is not int or not 1 <= batch_size <= 10:
        raise ValueError("invalid batch size")
    queues = defaultdict(deque)
    seen = set()
    excluded = set(reviewed_ids)
    for row in rows:
        ident = row["id"]
        kind = row["kind"]
        if not isinstance(ident, str) or not ident or ident in seen:
            raise ValueError("invalid or duplicate ID")
        seen.add(ident)
        if kind not in ORDER or row["enabled"] is not False or row["state"] != "candidate_unverified":
            raise ValueError("unexpected discovery state")
        if ident not in excluded:
            queues[kind].append(ident)
    if not excluded <= seen:
        raise ValueError("unknown reviewed ID")
    for kind in ORDER:
        queues[kind] = deque(sorted(queues[kind]))
    selected = []
    while len(selected) < limit and any(queues.values()):
        for kind in ORDER:
            if queues[kind] and len(selected) < limit:
                selected.append({"id": queues[kind].popleft(), "kind": kind,
                                 "action": "verify_public_upstream_license_cost_and_compatibility"})
    return {"discovered": len(seen), "excluded_reviewed": len(excluded),
            "remaining": len(seen) - len(excluded) - len(selected),
            "batches": [selected[i:i+batch_size] for i in range(0, len(selected), batch_size)],
            "execution_authorized": False}


def main():
    from validate_inventory import validate, load, ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=35)
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--reviewed-ids", type=Path)
    args = parser.parse_args()
    validate()
    manifest = load(ROOT / "manifest.json")
    rows = [r for f in manifest["files"] for r in load(ROOT / f["name"])]
    reviewed = load(args.reviewed_ids) if args.reviewed_ids else []
    if type(reviewed) is not list or any(type(x) is not str for x in reviewed):
        raise ValueError("reviewed IDs must be a JSON list of strings")
    print(json.dumps(plan(rows, reviewed_ids=reviewed, limit=args.limit, batch_size=args.batch_size), indent=2))


if __name__ == "__main__":
    main()
