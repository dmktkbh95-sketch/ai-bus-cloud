import json
from pathlib import Path
import unittest
from datetime import date

from free_preflight import build_snapshot, compare_terms

ROOT = Path(__file__).parent


def inputs():
    return tuple(json.loads(path.read_text()) for path in (
        ROOT / "discovery.json", ROOT.parent / "haru-oss-200" / "candidates.json",
        ROOT / "priority_offers.json",
    ))


class FreePreflightTests(unittest.TestCase):
    def test_catalog_and_public_plan_do_not_authorize_execution(self):
        s = build_snapshot(*inputs(), as_of=date(2026, 12, 13))
        self.assertEqual(s["catalog_count"], 1200)
        self.assertEqual(s["public_terms_current"], 15)
        self.assertEqual(s["eligible_for_external_execution"], 0)
        self.assertIsNone(s["observed"]["installed"])
        self.assertIsNone(s["observed"]["cost_krw"])

    def test_stale_and_future_checks_are_not_current(self):
        catalog, prior, offers = inputs()
        offers[0]["checked_on"] = "2026-12-20"
        offers[1]["checked_on"] = "2026-11-01"
        s = build_snapshot(catalog, prior, offers, as_of=date(2026, 12, 13))
        self.assertEqual(s["public_terms_current"], 13)
        self.assertEqual(s["public_terms_stale"], 2)

    def test_duplicate_offer_cannot_inflate_verified_count(self):
        catalog, prior, offers = inputs()
        with self.assertRaisesRegex(ValueError, "duplicate offer"):
            build_snapshot(catalog, prior, [*offers, offers[0]], as_of=date(2026, 12, 13))

    def test_policy_diff_ignores_refresh_but_flags_terms_changes(self):
        _, _, offers = inputs()
        old = offers[0]
        self.assertEqual(compare_terms([old], [old | {"checked_on": "2026-12-14"}]), [])
        self.assertEqual(compare_terms([old], [old | {"terms": "changed cap"}]), [old["key"]])

    def test_forged_fields_and_unknown_candidate_fail_closed(self):
        catalog, prior, offers = inputs()
        for changes in ({"execution_authorized": True}, {"catalog_id": "FREE-9999"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                build_snapshot(catalog, prior, [offers[0] | changes], as_of=date(2026, 12, 13))

    def test_aliases_do_not_remove_discovery_evidence(self):
        s = build_snapshot(*inputs(), as_of=date(2026, 12, 13))
        self.assertEqual(s["catalog_count"], 1200)
        self.assertEqual(s["reviewed_aliases"], {
            "FREE-0106": "FREE-0011",
            "FREE-0320": "FREE-0007",
            "FREE-0477": "FREE-0008",
        })
        self.assertNotIn("OSS-083", s["reviewed_aliases"])

    def test_offer_alias_cannot_double_count_the_product(self):
        catalog, prior, offers = inputs()
        firecrawl = next(row for row in offers if row["catalog_id"] == "FREE-0007")
        alternate = firecrawl | {"key": "firecrawl_alias", "catalog_id": "FREE-0320"}
        with self.assertRaisesRegex(ValueError, "duplicate offer"):
            build_snapshot(catalog, prior, [*offers, alternate], as_of=date(2026, 12, 13))
