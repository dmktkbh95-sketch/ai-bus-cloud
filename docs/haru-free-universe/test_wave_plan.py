import unittest
from wave_plan import plan


def row(ident, kind="mcp", **changes):
    return {"id": ident, "kind": kind, "state": "candidate_unverified", "enabled": False, **changes}


class WavePlanTests(unittest.TestCase):
    def test_round_robin_and_bound(self):
        rows = [row("c"), row("b", "infra"), row("a"), row("d", "public_api")]
        result = plan(rows, limit=3, batch_size=2)
        self.assertEqual([[x["id"] for x in b] for b in result["batches"]], [["b", "a"], ["d"]])
        self.assertEqual(result["remaining"], 1)
        self.assertIs(result["execution_authorized"], False)

    def test_exclusion_and_empty(self):
        self.assertEqual(plan([row("a")], reviewed_ids=["a"])["batches"], [])
        self.assertEqual(plan([])["remaining"], 0)

    def test_duplicate_and_unknown_reviewed(self):
        for rows, reviewed in (([row("a"), row("a")], []), ([row("a")], ["z"])):
            with self.assertRaises(ValueError):
                plan(rows, reviewed_ids=reviewed)

    def test_fail_closed(self):
        for bad in (row("a", enabled=True), row("a", state="installed"), row("a", "unknown")):
            with self.assertRaises(ValueError):
                plan([bad])

    def test_limits(self):
        for kwargs in ({"limit": 0}, {"limit": 101}, {"batch_size": 11}, {"limit": True}):
            with self.assertRaises(ValueError):
                plan([], **kwargs)

    def test_deterministic(self):
        rows = [row("c"), row("b", "infra"), row("a")]
        self.assertEqual(plan(rows), plan(list(reversed(rows))))

    def test_large_catalog(self):
        rows = [row(str(i), "mcp" if i % 2 else "infra") for i in range(4000)]
        result = plan(rows)
        self.assertEqual(sum(map(len, result["batches"])), 35)
        self.assertEqual(result["remaining"], 3965)
        self.assertEqual(len(result["batches"]), 7)


if __name__ == "__main__":
    unittest.main()
