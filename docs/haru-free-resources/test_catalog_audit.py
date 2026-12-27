import json
from pathlib import Path
import unittest

from catalog_audit import audit_catalog

ROOT = Path(__file__).parent


class CatalogAuditTest(unittest.TestCase):
    def test_real_catalog_and_known_aliases(self):
        load = lambda p: json.loads(p.read_text(encoding="utf-8"))
        result = audit_catalog(load(ROOT / "discovery.json"),
                               load(ROOT.parent / "haru-oss-200" / "candidates.json"))
        self.assertEqual(result["catalog_rows"], 1200)
        self.assertEqual(result["identities_after_known_aliases"], 1197)
        self.assertEqual(result["alias_rows"], 3)
        self.assertFalse(result["execution_authorized"])

    def test_corrupted_catalog_is_rejected_before_aggregation(self):
        with self.assertRaises(ValueError):
            audit_catalog({"entries": []}, {"entries": []})

    def test_optional_duckdb_matches_standard_library(self):
        try:
            import duckdb  # noqa: F401 -- optional development dependency
        except ImportError:
            self.skipTest("optional DuckDB is not installed")
        d = json.loads((ROOT / "discovery.json").read_text(encoding="utf-8"))
        o = json.loads((ROOT.parent / "haru-oss-200" / "candidates.json").read_text(encoding="utf-8"))
        self.assertEqual(audit_catalog(d, o), audit_catalog(d, o, backend="duckdb"))
