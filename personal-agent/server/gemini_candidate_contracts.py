"""Read-only checks for Gemini candidate planning contracts.

Simulation only. Never invokes providers, authorizes spending, or changes task state.
"""
import math


def validate_contracts(catalog, batches):
    canonical = {p["package_id"]: [x["id"] for x in p["items"]] for p in catalog["packages"]}
    seen_packages, seen_items = set(), set()
    for row in batches:
        pid = row.get("package_id")
        ids = row.get("item_ids")
        if pid in seen_packages or pid not in canonical or ids != canonical[pid]:
            raise ValueError("invalid_or_duplicate_package")
        if any(i in seen_items for i in ids):
            raise ValueError("duplicate_source_item")
        if (row.get("status") != "planning_contract_only"
                or row.get("implementation_verified") is not False
                or row.get("independent_review_confirmed") is not False):
            raise ValueError("invalid_candidate_claim")
        if "provider" in row and (row.get("live_network_authorized") is not False
                                  or row.get("paid_api_authorized") is not False):
            raise ValueError("unexpected_provider_authority")
        seen_packages.add(pid)
        seen_items.update(ids)
    return {"packages": len(seen_packages), "items": len(seen_items),
            "implementation_verified": False}


def simulate_provider_contract(row, *, estimated_cost_krw, remaining_quota, latency_ms,
                               offline_mode=True):
    """Validate synthetic inputs only; estimated zero cost is not proof of entitlement."""
    result = {"runtime_authorized": False, "live_network_authorized": False}
    if (offline_mode is not True or row.get("live_network_authorized") is not False
            or row.get("paid_api_authorized") is not False):
        return {**result, "state": "blocked"}
    if (type(estimated_cost_krw) not in (int, float)
            or not math.isfinite(estimated_cost_krw) or estimated_cost_krw != 0
            or type(remaining_quota) is not int or remaining_quota <= 0
            or type(latency_ms) is not int or latency_ms < 0
            or type(row.get("max_timeout_ms")) is not int
            or not 0 < row["max_timeout_ms"] <= 30000
            or latency_ms > row["max_timeout_ms"]
            or type(row.get("max_retries")) is not int or not 0 <= row["max_retries"] <= 2):
        return {**result, "state": "blocked"}
    return {**result, "state": "offline_fixture_eligible"}
