"""Offline inventory checker. No installs, shell, network or queue mutation."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PRIORITIES = ("P0", "P1", "P2", "P3")

def plan(doc):
    items = doc["entries"]
    if len(items) != 200:
        raise ValueError("expected exactly 200 candidates")
    if len({x["id"] for x in items}) != 200 or len({x["name"].strip().casefold() for x in items}) != 200:
        raise ValueError("duplicate identity")
    policy = doc["policy"]
    if policy["default_disabled"] is not True or policy["unknown_cost"] != "deny" or policy["unverified_license"] != "deny":
        raise ValueError("unsafe defaults")
    for k in ("automatic_paid_calls", "automatic_recharge", "automatic_email", "automatic_deployment", "automatic_main_merge"):
        if policy[k] is not False:
            raise ValueError("unsafe policy")
    if policy["daily_budget_krw"] != 2000 or policy["monthly_budget_krw"] != 30000:
        raise ValueError("budget mismatch")
    for x in items:
        if x["enabled"] is not False or x["status"] != "candidate_unverified":
            raise ValueError("catalog cannot authorize activation")
        if x["priority"] not in PRIORITIES:
            raise ValueError("unknown priority")
    return [{"id": x["id"], "name": x["name"], "category": x["category"], "priority": x["priority"], "next": "verify_upstream_license_and_existing_adapter"} for x in sorted(items, key=lambda x: (PRIORITIES.index(x["priority"]), x["id"]))]

if __name__ == "__main__":
    print(json.dumps(plan(json.loads((ROOT / "candidates.json").read_text(encoding="utf-8"))), indent=2))
