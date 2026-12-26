"""Combine explicit offline catalog snapshots into a non-executable route inventory."""
import argparse
import json
import sys
from offline_model_catalog import normalize, PROVIDERS, MODEL_ID, _unique_pairs, MAX_BYTES

MAX_ROUTES = 10000


def inventory(document):
    if not isinstance(document, dict) or set(document) - {"catalogs", "declared_aliases"}:
        raise ValueError("invalid_inventory")
    catalogs = document.get("catalogs")
    aliases = document.get("declared_aliases", [])
    if not isinstance(catalogs, list) or len(catalogs) > len(PROVIDERS):
        raise ValueError("invalid_catalogs")
    if not isinstance(aliases, list) or len(aliases) > MAX_ROUTES:
        raise ValueError("invalid_aliases")
    observed = {}
    pagination = []
    for entry in catalogs:
        if not isinstance(entry, dict) or set(entry) != {"provider", "payload"}:
            raise ValueError("invalid_catalog_entry")
        provider = entry["provider"]
        if provider not in PROVIDERS or provider in observed:
            raise ValueError("duplicate_or_invalid_provider")
        report = normalize(provider, entry["payload"])
        observed[provider] = report["models"]
        if report["pagination_pending"]:
            pagination.append(provider)
    routes = {(provider, model) for provider, models in observed.items() for model in models}
    if len(routes) > MAX_ROUTES:
        raise ValueError("too_many_routes")
    mapped = {}
    for alias in aliases:
        if not isinstance(alias, dict) or set(alias) != {"provider", "model", "canonical"}:
            raise ValueError("invalid_alias")
        provider, model, identity = alias["provider"], alias["model"], alias["canonical"]
        if not all(isinstance(v, str) for v in (provider, model, identity)):
            raise ValueError("invalid_alias")
        key = (provider, model)
        if key not in routes or key in mapped or not MODEL_ID.fullmatch(identity):
            raise ValueError("unobserved_or_duplicate_alias")
        mapped[key] = identity
    groups = {}
    for key, identity in mapped.items():
        groups.setdefault(identity, []).append({"provider": key[0], "model": key[1]})
    return {
        "status": "offline_inventory_only",
        "provider_count": len(observed),
        "provider_route_counts": {p: len(models) for p, models in sorted(observed.items())},
        "observed_route_count": len(routes),
        "declared_alias_groups": [
            {"canonical": k, "routes": sorted(v, key=lambda row:(row["provider"],row["model"]))}
            for k, v in sorted(groups.items())],
        "unmapped_routes": [{"provider": p, "model": m} for p, m in sorted(routes-set(mapped))],
        "pagination_pending": sorted(pagination),
        "cross_provider_identity_verified": False,
        "confirmed_unique_models": None,
        "free_verified": False,
        "execution_authorized": False,
        "inference_calls": 0,
    }


def _invalid_constant(_):
    raise ValueError("nonstandard_json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    raw = sys.stdin.buffer.read(MAX_BYTES + 1)
    try:
        if not raw or len(raw)>MAX_BYTES:
            raise ValueError("invalid_size")
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)
        result = inventory(doc)
    except (UnicodeError, ValueError, TypeError, RecursionError):
        print("invalid_inventory", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
