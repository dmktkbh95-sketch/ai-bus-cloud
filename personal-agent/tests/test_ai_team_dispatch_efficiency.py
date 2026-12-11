"""Synthetic offline dispatch efficiency and reconciliation tests."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import ai_team_dispatch as d


class DispatchEfficiencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.con = d.connect(Path(self.temp.name) / "orders.db")
        self.addCleanup(self.con.close)
        self.registry = {"p": ["m"], "q": ["n"]}
        self.calls = []

    def add(self, provider, model, tasks):
        return d.ingest(self.con, [{"provider": provider, "model": model, "task": t}
                                   for t in tasks])

    def tick(self, verify=lambda p, m: True, reserve=lambda p, m: True):
        return d.tick(self.con, registered=self.registry, verified_free=verify,
                      reserve=reserve, call=lambda p,m,s,t: self.calls.append((p,m,t)) or "fixture",
                      max_calls=4)

    def test_indices_and_idempotent_migration(self):
        with d.connect(Path(self.temp.name)/"orders.db") as another:
            names = {r[0] for r in another.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertTrue({"work_route_state_idx", "work_task_idx", "work_pending_idx"} <= names)

    def test_busy_and_exhausted_routes_skip_entitlement_probe(self):
        self.add("p", "m", [d.TASKS[0]])
        self.add("q", "n", d.TASKS)
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='returned' WHERE provider='q'")
        self.assertEqual(d.refill_registered(self.con, self.registry,
            lambda *args: self.fail("busy or exhausted route probed")), 0)

    def test_refill_uses_updated_counts_in_one_batch(self):
        registry = {"p": ["a","b","c","d"]}
        self.assertEqual(d.refill_registered(self.con, registry, lambda *args: True), 4)
        self.assertEqual(self.con.execute("SELECT COUNT(DISTINCT task) FROM ai_work_orders").fetchone()[0], 4)
        self.assertEqual(d.refill_registered(self.con, registry, lambda *args: True), 0)

    def test_refill_rechecks_after_entitlement_callback(self):
        def verify(p,m):
            if p == "p":
                self.add(p,m,[d.TASKS[0]])
            return True
        self.assertEqual(d.refill_registered(self.con,self.registry,verify),1)
        self.assertEqual(d.status(self.con), {"pending":2})

    def test_fair_iterator_matches_previous_round_robin(self):
        rows = [(str(i),"p","m","task") for i in range(7)]
        rows += [("x","q","n","task"),("y","z","o","task")]
        observed = list(d._fair_rows(rows, {"p":5,"q":0,"z":0}))
        self.assertEqual([r[0] for r in observed], ["x","y","0","1","2","3","4","5","6"])

    def test_negative_verification_is_not_repeated_in_same_tick(self):
        self.add("p","m",d.TASKS[:4])
        self.add("q","n",[d.TASKS[0]])
        checked = []
        def verify(p,m):
            checked.append((p,m))
            return p == "q"
        result = self.tick(verify)
        self.assertEqual(checked.count(("p","m")),1)
        self.assertEqual(result["dispatch_diagnostics"]["verification_blocked"],4)
        self.assertEqual(result["returned"],1)

    def test_quota_denial_does_not_repeat_reservation_for_same_route(self):
        self.add("p","m",d.TASKS[:4])
        self.add("q","n",[d.TASKS[0]])
        reserved=[]
        def reserve(p,m):
            reserved.append((p,m))
            return p == "q"
        result = self.tick(reserve=reserve)
        self.assertEqual(reserved.count(("p","m")),1)
        self.assertEqual(result["dispatch_diagnostics"]["quota_denied"],1)
        self.assertEqual(result["returned"],1)
        self.assertEqual(self.tick()["returned"],4)

    def test_unresolved_route_does_not_block_independent_route(self):
        self.add("p","m",d.TASKS[:2])
        self.add("q","n",[d.TASKS[0]])
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='in_flight' WHERE provider='p' AND task=?",
                             (d.TASKS[0],))
        result=self.tick()
        self.assertEqual(result["returned"],1)
        self.assertEqual([p for p,m,t in self.calls],["q"])
        self.assertEqual(result["dispatch_diagnostics"]["busy_route"],1)

    def test_uncertain_reservation_is_not_repeated_same_tick(self):
        self.add("p","m",d.TASKS[:3])
        reserved=[]
        def reserve(p,m):
            reserved.append((p,m))
            raise RuntimeError("fixture")
        result=self.tick(reserve=reserve)
        self.assertEqual(len(reserved),1)
        self.assertEqual(result["dispatch_diagnostics"]["reservation_uncertain"],1)
        self.assertEqual(result["attempted"],0)
        self.assertFalse(self.calls)

if __name__ == "__main__":
    unittest.main()
