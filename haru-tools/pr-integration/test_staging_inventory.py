"""Offline regressions for exact-staging inventory."""
import copy
import unittest

from staging_inventory import inventory

A, B, C, D = (ch * 40 for ch in "abcd")


def pr(number, head):
    repo = {"full_name": "owner/repo"}
    return {"number": number, "state": "open",
            "head": {"sha": head, "repo": repo},
            "base": {"sha": A, "ref": "haru/staging", "repo": repo}}


class Fake:
    repo = "owner/repo"

    def __init__(self):
        self.staging = A
        self.rows = [pr(10, B), pr(11, B), pr(12, C), pr(99, D)]
        self.compares = {
            B: {"base_commit": {"sha": A}, "merge_base_commit": {"sha": B},
                "ahead_by": 0, "behind_by": 2, "status": "behind"},
            C: {"base_commit": {"sha": A}, "merge_base_commit": {"sha": D},
                "ahead_by": 3, "behind_by": 2, "status": "diverged"}}
        self.calls = []

    def pages(self, route):
        if "state=open" not in route:
            raise AssertionError("unexpected route")
        return copy.deepcopy(self.rows)

    def get(self, route):
        if "/git/ref/" in route:
            return {"ref": "refs/heads/haru/staging",
                    "object": {"type": "commit", "sha": self.staging}}
        head = route.split("...")[1].split("?")[0]
        self.calls.append(head)
        return copy.deepcopy(self.compares[head])


class StagingInventoryTests(unittest.TestCase):
    def test_scope_and_head_deduplication(self):
        api = Fake()
        report = inventory(api, A, [12, 11, 10])
        self.assertEqual(sorted(api.calls), [B, C])
        self.assertEqual(report["source_count"], 3)
        self.assertEqual(report["unique_head_count"], 2)
        self.assertEqual(report["history_included_count"], 2)
        self.assertEqual(report["needs_analysis_count"], 1)
        self.assertEqual([r["pr"] for r in report["sources"]], [10, 11, 12])
        for key in ("close_authorized", "merge_authorized",
                    "semantic_equivalence_verified"):
            self.assertFalse(report[key])

    def test_identical_staging(self):
        api = Fake()
        api.rows = [pr(10, A)]
        api.compares[A] = {"base_commit": {"sha": A},
                           "merge_base_commit": {"sha": A},
                           "ahead_by": 0, "behind_by": 0, "status": "identical"}
        self.assertEqual(inventory(api, A, [10])["history_included_count"], 1)

    def test_inconsistent_evidence(self):
        for change in ({"ahead_by": True}, {"status": "ahead"},
                       {"base_commit": {"sha": D}},
                       {"merge_base_commit": {"sha": A}}):
            api = Fake()
            api.compares[B].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                inventory(api, A, [10])

    def test_missing_duplicate_foreign_and_closed_source(self):
        for kind in ("missing", "duplicate", "foreign", "closed"):
            api = Fake()
            if kind == "missing":
                api.rows.pop(0)
            elif kind == "duplicate":
                api.rows.append(pr(10, B))
            elif kind == "foreign":
                api.rows[0]["head"]["repo"]["full_name"] = "other/repo"
            else:
                api.rows[0]["state"] = "closed"
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                inventory(api, A, [10])

    def test_drift_in_staging_or_source(self):
        for kind in ("staging", "source"):
            api = Fake()
            original = api.get
            def get(route):
                result = original(route)
                if "/compare/" in route:
                    if kind == "staging":
                        api.staging = D
                    else:
                        api.rows[0]["head"]["sha"] = D
                return result
            api.get = get
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "snapshot_changed"):
                inventory(api, A, [10], workers=1)

    def test_invalid_scope_and_stale_base(self):
        for sources in ([], [True], [10, 10], list(range(1, 202))):
            with self.subTest(sources=sources), self.assertRaises(ValueError):
                inventory(Fake(), A, sources)
        with self.assertRaises(ValueError):
            inventory(Fake(), A, [10], workers=5)
        with self.assertRaisesRegex(ValueError, "staging_snapshot_mismatch"):
            inventory(Fake(), B, [10])


if __name__ == "__main__":
    unittest.main()
