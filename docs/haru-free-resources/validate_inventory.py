"""Read-only discovery catalog validation; never authorizes execution."""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def norm(name):
    return "".join(c for c in name.lower() if c.isascii() and c.isalnum())

def validate(catalog, prior):
    rows = catalog["entries"]
    if len(rows) != 1000 or len(prior["entries"]) != 200:
        raise ValueError("unexpected inventory count")
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("duplicate IDs")
    names = [norm(r["name"]) for r in rows + prior["entries"]]
    if not all(names) or len(set(names)) != len(names):
        raise ValueError("duplicate normalized names")
    urls = [r["url"].rstrip("/").lower() for r in rows]
    if len(set(urls)) != len(urls) or not all(u.startswith(("https://", "http://")) for u in urls):
        raise ValueError("duplicate or invalid URL")
    p = catalog["policy"]
    if p["default_disabled"] is not True or p["unknown_cost"] != "deny" or p["unverified_license"] != "deny":
        raise ValueError("unsafe defaults")
    for k in ("automatic_paid_calls", "automatic_recharge", "automatic_email", "automatic_deployment", "automatic_main_merge"):
        if p[k] is not False:
            raise ValueError("unsafe policy")
    if p["require_hard_free_cap"] is not True or p["require_account_specific_verification"] is not True:
        raise ValueError("missing admission gate")
    if (p["daily_budget_krw"], p["monthly_budget_krw"]) != (2000, 30000) or p["company_data"] != "deny":
        raise ValueError("scope/budget drift")
    if any(r["enabled"] is not False or r["state"] != "candidate_unverified" for r in rows):
        raise ValueError("discovery cannot activate candidates")
    counts = dict(Counter(r["kind"] for r in rows))
    if counts != catalog["counts"]:
        raise ValueError("count mismatch")
    return {"discovered": len(rows), "prior": len(prior["entries"]), "counts": counts, "activation_authorized": 0}

if __name__ == "__main__":
    catalog = json.loads((ROOT / "discovery.json").read_text(encoding="utf-8"))
    prior = json.loads((ROOT.parent / "haru-oss-200" / "candidates.json").read_text(encoding="utf-8"))
    print(json.dumps(validate(catalog, prior), indent=2))
