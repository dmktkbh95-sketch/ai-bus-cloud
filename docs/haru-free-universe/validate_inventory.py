"""Offline catalog validator. No network, package installation or activation."""
import json
from pathlib import Path
from collections import Counter
ROOT = Path(__file__).resolve().parent
def norm(name):
    return "".join(c for c in name.lower() if c.isascii() and c.isalnum())
def load(p):
    return json.loads(p.read_text(encoding="utf-8"))
def validate():
    manifest = load(ROOT / "manifest.json")
    prior = load(ROOT.parent / "haru-oss-200" / "candidates.json")["entries"] + load(ROOT.parent / "haru-free-resources" / "discovery.json")["entries"]
    rows = []
    for f in manifest["files"]:
        if Path(f["name"]).name != f["name"]:
            raise ValueError("invalid shard name")
        shard = load(ROOT / f["name"])
        if len(shard) != f["count"]:
            raise ValueError("shard count mismatch")
        rows.extend(shard)
    if len(prior) != manifest["previous"] or len(rows) != manifest["new_count"] or len(prior) + len(rows) != manifest["total"]:
        raise ValueError("inventory count mismatch")
    names = [norm(x["name"]) for x in prior + rows]
    if not all(names) or len(set(names)) != len(names):
        raise ValueError("duplicate normalized name")
    if len({x["id"] for x in rows}) != len(rows):
        raise ValueError("duplicate new ID")
    if any(x["enabled"] is not False or x["state"] != "candidate_unverified" for x in rows):
        raise ValueError("activation not permitted by discovery")
    if dict(Counter(x["kind"] for x in rows)) != manifest["counts"]:
        raise ValueError("category mismatch")
    policy = manifest["policy"]
    if policy["default_disabled"] is not True or policy["unknown_cost"] != "deny" or policy["unverified_license"] != "deny" or policy["company_data"] != "deny":
        raise ValueError("unsafe policy")
    for k in ("no_automatic_paid_calls", "no_automatic_recharge", "no_automatic_email", "no_automatic_deployment", "no_automatic_main_merge"):
        if policy[k] is not True:
            raise ValueError("unsafe policy")
    if (policy["daily_budget_krw"], policy["monthly_budget_krw"]) != (2000, 30000):
        raise ValueError("budget drift")
    return {"total": len(names), "new": len(rows), "activation_authorized": 0}
if __name__ == "__main__":
    print(json.dumps(validate()))
