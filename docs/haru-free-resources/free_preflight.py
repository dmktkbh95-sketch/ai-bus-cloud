"""Offline public-offer evidence. Never grants account, quota or dispatch authority."""
from argparse import ArgumentParser
from collections import Counter
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from validate_inventory import validate

ROOT = Path(__file__).resolve().parent
MAX_AGE_DAYS = 14
OFFER_FIELDS = {"key", "catalog_id", "kind", "source_url", "terms", "checked_on"}
KINDS = {
    "recurring_quota", "recurring_credit_metered", "one_time_credit",
    "always_free_subset", "subscription_or_metered", "account_check",
}
# Reviewed product aliases only, not provider-wide or cross-plan merges.
ALIASES = {
    "FREE-0106": "FREE-0011",
    "FREE-0320": "FREE-0007",
    "FREE-0477": "FREE-0008",
}
OBSERVED_KEYS = (
    "account_free_qualified", "license_verified", "installed", "adapter_linked",
    "tests_passed", "independent_reviewed", "integrated", "running", "failed",
    "verified_completions_per_hour", "cost_krw", "speedup_ratio",
)


def index_offers(rows):
    result = {}
    catalog_ids = set()
    for row in rows:
        if type(row) is not dict or row.keys() != OFFER_FIELDS:
            raise ValueError("unexpected field in public offer")
        key = row["key"]
        if type(key) is not str or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key):
            raise ValueError("invalid offer key")
        cat = row["catalog_id"]
        if cat is not None and (type(cat) is not str or not re.fullmatch(r"FREE-[0-9]{4}", cat)):
            raise ValueError("invalid catalog reference")
        canonical = ALIASES.get(cat, cat)
        if key in result or (canonical is not None and canonical in catalog_ids):
            raise ValueError("duplicate offer")
        if cat is not None:
            catalog_ids.add(canonical)
        source = urlsplit(row["source_url"])
        if source.scheme != "https" or not source.hostname or source.username or source.password:
            raise ValueError("expected public HTTPS source")
        if row["kind"] not in KINDS or type(row["terms"]) is not str or not row["terms"].strip():
            raise ValueError("invalid public terms")
        date.fromisoformat(row["checked_on"])
        result[key] = row
    return result


def compare_terms(old, new):
    """Identify a reviewed public policy difference without querying providers."""
    before, after = index_offers(old), index_offers(new)
    def policy(row):
        if row is None:
            return None
        return {key: value for key, value in row.items() if key != "checked_on"}
    return sorted(key for key in before.keys() | after.keys()
                  if policy(before.get(key)) != policy(after.get(key)))


def build_snapshot(catalog, prior, offers, *, as_of):
    validated = validate(catalog, prior)
    ids = {row["id"] for row in catalog["entries"]}
    if not set(ALIASES).union(ALIASES.values()).issubset(ids):
        raise ValueError("catalog alias reference drift")
    indexed = index_offers(offers)
    if any(row["catalog_id"] not in ids and row["catalog_id"] is not None
           for row in indexed.values()):
        raise ValueError("unknown catalog reference")
    current = [row for row in indexed.values()
               if 0 <= (as_of - date.fromisoformat(row["checked_on"])).days <= MAX_AGE_DAYS]
    return {
        "schema_version": 1,
        "as_of": as_of.isoformat(),
        "catalog_count": validated["discovered"] + validated["prior"],
        "reviewed_aliases": dict(ALIASES),
        "public_terms_current": len(current),
        "public_terms_stale": len(indexed) - len(current),
        "public_terms_on_catalog": sum(row["catalog_id"] is not None for row in current),
        "public_terms_supplemental": sum(row["catalog_id"] is None for row in current),
        "offer_kinds": dict(sorted(Counter(row["kind"] for row in current).items())),
        "eligible_for_external_execution": 0,
        "observed": dict.fromkeys(OBSERVED_KEYS),
    }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--compare-prior", type=Path)
    args = parser.parse_args()
    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))
    offers = load(ROOT / "priority_offers.json")
    result = build_snapshot(
        load(ROOT / "discovery.json"), load(ROOT.parent / "haru-oss-200" / "candidates.json"),
        offers, as_of=args.as_of or datetime.now(timezone.utc).date(),
    )
    if args.compare_prior:
        result["public_policy_changes"] = compare_terms(load(args.compare_prior), offers)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
