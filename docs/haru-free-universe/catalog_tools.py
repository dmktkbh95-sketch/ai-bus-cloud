"""Fixed, read-only local catalog tools. Never executes discovered resources."""
from collections import Counter
from validate_inventory import ROOT, load, validate
from wave_plan import plan


def snapshot():
    summary = validate()
    manifest = load(ROOT / "manifest.json")
    rows = [row for f in manifest["files"] for row in load(ROOT / f["name"])]
    return summary, rows


def catalog_summary():
    summary, rows = snapshot()
    return {"catalog_total": summary["total"], "universe_new": len(rows),
            "mcp_candidates": sum(r["kind"] == "mcp" for r in rows),
            "candidate_kinds": dict(Counter(r["kind"] for r in rows)),
            "execution_authorized": False}


def catalog_review_batch(limit=35, batch_size=5):
    _, rows = snapshot()
    return plan(rows, limit=limit, batch_size=batch_size)


def shortlist():
    _, rows = snapshot()
    data = load(ROOT / "mcp_shortlist.json")
    lookup = {r["id"]: r for r in rows if r["kind"] == "mcp"}
    ids = set()
    if data["execution_authorized"] is not False:
        raise ValueError("shortlist cannot authorize")
    for item in data["entries"]:
        ident = item["id"]
        if ident in ids or ident not in lookup or item["name"] != lookup[ident]["name"]:
            raise ValueError("shortlist identity drift")
        ids.add(ident)
    return {"candidate_ids": sorted(ids), "count": len(ids), "execution_authorized": False}
