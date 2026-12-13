"""Optional DuckDB adapter for fixed, local and read-only catalog analytics."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from free_preflight import ALIASES
from validate_inventory import validate


def open_analysis(backend):
    if backend == "sqlite":
        return sqlite3.connect(":memory:")
    if backend == "duckdb":
        import duckdb
        return duckdb.connect(":memory:", config={
            "enable_external_access": "false",
            "autoload_known_extensions": "false",
            "autoinstall_known_extensions": "false",
            "threads": "1",
        })
    raise ValueError("unsupported analytics backend")


def audit_catalog(discovery, prior, *, backend="sqlite"):
    """No SQL from user/data, no operational queues, and no persistent database."""
    validate(discovery, prior)
    rows = []
    all_ids = set()
    for source, doc in (("discovery", discovery), ("prior", prior)):
        for row in doc["entries"]:
            ident = row["id"]
            if type(ident) is not str or ident in all_ids:
                raise ValueError("invalid or duplicate catalog ID")
            all_ids.add(ident)
            rows.append((ident, ALIASES.get(ident, ident), source))
    if not set(ALIASES).union(ALIASES.values()).issubset(all_ids):
        raise ValueError("catalog alias reference drift")
    with closing(open_analysis(backend)) as conn:
        conn.execute("CREATE TABLE catalog (id TEXT, product TEXT, origin TEXT)")
        conn.executemany("INSERT INTO catalog VALUES (?, ?, ?)", rows)
        total, products, aliases = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT product), "
            "SUM(CASE WHEN id <> product THEN 1 ELSE 0 END) FROM catalog"
        ).fetchone()
        counts = conn.execute(
            "SELECT origin, COUNT(*) FROM catalog GROUP BY origin ORDER BY origin"
        ).fetchall()
    return {"catalog_rows": total, "identities_after_known_aliases": products,
            "alias_rows": aliases, "source_counts": dict(counts),
            "execution_authorized": False}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--backend", choices=("sqlite", "duckdb"), default="sqlite")
    config = args.parse_args()
    root = Path(__file__).resolve().parent
    with (root / "discovery.json").open(encoding="utf-8") as fh:
        discovery = json.load(fh)
    with (root.parent / "haru-oss-200" / "candidates.json").open(encoding="utf-8") as fh:
        prior = json.load(fh)
    print(json.dumps(audit_catalog(discovery, prior, backend=config.backend), indent=2))


if __name__ == "__main__":
    main()
