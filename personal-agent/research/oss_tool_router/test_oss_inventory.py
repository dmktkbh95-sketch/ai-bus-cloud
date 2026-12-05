"""Contracts for discovery and existing approval-preserving router."""
import json
import unittest
from collections import Counter
from engine import Grant, Router
from oss_inventory import catalog, inventory, PRIORITY
from oss_smoke import expanded_capabilities, HANDLERS, smoke

class InventoryTests(unittest.TestCase):
    def test_count_and_groups(self):
        items = catalog()
        self.assertEqual(len(items), 100)
        self.assertEqual(set(Counter(x["group"] for x in items).values()), {10})
        self.assertTrue(PRIORITY <= {x["name"] for x in items})
        self.assertFalse(any(x["production_enabled"] for x in items))

    def test_detection_does_not_authorize(self):
        rows = list(inventory(lambda _: object(), lambda _: "/fake"))
        self.assertTrue(all(x["live_integration"] == "not_verified" for x in rows))
        self.assertFalse(any(x["production_enabled"] for x in rows))

    def test_library_fixtures(self):
        # Explicitly install required libraries before running this suite.
        report = smoke()
        self.assertEqual(len(report), 8)
        self.assertTrue(all(x["passed"] for x in report.values()), report)

    def test_grant_and_resource_boundary(self):
        router = Router(expanded_capabilities())
        for name, _, _ in HANDLERS:
            tool = "smoke_" + name
            raw = json.dumps({"tool": tool, "arguments": {"resource_id": "oss_smoke"}})
            denied = router.route(raw, Grant("a", "c", frozenset({"oss_smoke"}), frozenset()))
            self.assertFalse(denied["executed"])
            denied = router.route(raw, Grant("a", "c", frozenset({"other"}), frozenset({tool})))
            self.assertFalse(denied["executed"])

if __name__ == "__main__":
    unittest.main()
