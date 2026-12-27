"""Normalize an explicitly supplied model catalog offline; discovery is not authorization."""
from __future__ import annotations

import argparse
import json
import re
import sys

MAX_BYTES = 2_000_000
MAX_ROWS = 5000
PROVIDERS = ("claude", "gemini", "groq", "nvidia", "openrouter")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}\Z")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def normalize(provider, payload):
    if provider not in PROVIDERS or not isinstance(payload, dict):
        raise ValueError("invalid_catalog")
    rows = payload.get("models" if provider == "gemini" else "data")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("invalid_catalog_rows")
    ids = set()
    skipped = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid_model_row")
        if provider == "gemini":
            name, methods = row.get("name"), row.get("supportedGenerationMethods")
            if not isinstance(name, str) or not name.startswith("models/"):
                raise ValueError("invalid_model_id")
            name = name.removeprefix("models/")
            if not isinstance(methods, list) or not all(isinstance(x, str) for x in methods):
                raise ValueError("invalid_methods")
            if "generateContent" not in methods:
                skipped += 1
                continue
        else:
            name = row.get("id")
        if not isinstance(name, str) or not MODEL_ID.fullmatch(name):
            raise ValueError("invalid_model_id")
        ids.add(name)
    token = payload.get("nextPageToken")
    has_more = payload.get("has_more", False)
    if token is not None and not isinstance(token, str) or type(has_more) is not bool:
        raise ValueError("invalid_pagination")
    return {
        "provider": provider,
        "status": "catalog_observed_only",
        "models": sorted(ids),
        "row_count": len(rows),
        "skipped_non_generation": skipped,
        "pagination_pending": bool(token or has_more),
        "free_verified": False,
        "auth_verified": False,
        "generation_verified": False,
        "execution_authorized": False,
        "inference_calls": 0,
    }


def read_catalog(provider, raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("invalid_catalog_size")
    try:
        payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                             parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid_json")))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid_catalog_json") from exc
    return normalize(provider, payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, choices=PROVIDERS)
    args = parser.parse_args()
    try:
        result = read_catalog(args.provider, sys.stdin.buffer.read(MAX_BYTES + 1))
    except ValueError:
        print("invalid_catalog", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
