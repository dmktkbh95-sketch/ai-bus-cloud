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

    def test_rate_limit_hold_persists_and_other_route_continues(self):
        self.add("p","m",d.TASKS[:3])
        self.add("q","n",[d.TASKS[0]])
        calls, checks = [], []
        def call(p,m,s,t):
            calls.append((p,m,t))
            if p == "p":
                raise d.FreeRouteFailure(429)
            return "fixture"
        def run(now, verify=lambda p,m: True):
            return d.tick(self.con,registered=self.registry,verified_free=verify,
                          reserve=lambda p,m:True,call=call,max_calls=4,now=now)
        result=run(100)
        self.assertEqual(result["attempted"],2)
        self.assertEqual(result["returned"],1)
        self.assertEqual(result["active_route_holds"],{"rate_limited":1})
        with d.connect(Path(self.temp.name)/"orders.db") as other:
            self.assertEqual(other.execute("SELECT until FROM ai_route_holds").fetchone(),(400,))
        self.assertEqual(run(399,lambda p,m: checks.append((p,m)) or True)["attempted"],0)
        self.assertFalse(checks)
        self.assertEqual(run(400)["attempted"],1)
        self.assertEqual(len(set(calls)),len(calls))

    def test_credits_and_timeout_hold_before_refill(self):
        for failure, reason, duration in [(d.FreeRouteFailure(402),"credits_required",86400),
                                           (TimeoutError(),"timeout",120)]:
            with self.subTest(reason=reason):
                self.con.execute("DELETE FROM ai_work_orders")
                self.con.execute("DELETE FROM ai_route_holds")
                self.con.commit()
                self.add("p","m",[d.TASKS[0]])
                def call(*args): raise failure
                result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:True,
                              reserve=lambda *a:True,call=call,now=100)
                self.assertEqual(result["active_route_holds"],{reason:1})
                self.assertEqual(d.refill_registered(self.con,{"p":["m"]},
                    lambda *a:self.fail("held route verified"),now=100+duration-1),0)
                self.assertEqual(d.refill_registered(self.con,{"p":["m"]},
                    lambda *a:True,now=100+duration),1)

    def test_empty_candidate_holds_route_without_replay(self):
        self.add("p","m",d.TASKS[:2])
        result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:True,
                      reserve=lambda *a:True,call=lambda *a:" ",max_calls=4,now=100)
        self.assertEqual(result["attempted"],1)
        self.assertEqual(result["returned"],0)
        self.assertEqual(result["active_route_holds"],{"invalid_candidate":1})

    def test_hold_rechecked_after_verification(self):
        self.add("p","m",[d.TASKS[0]])
        def verify(p,m):
            with self.con:
                self.con.execute("INSERT INTO ai_route_holds VALUES(?,?,?,?)",
                                 (p,m,500,"rate_limited"))
            return True
        result=d.tick(self.con,registered=self.registry,verified_free=verify,
                      reserve=lambda *a:self.fail("held route reserved"),
                      call=lambda *a:self.fail("held route called"),now=100)
        self.assertEqual(result["attempted"],0)

    def test_reservation_exception_holds_across_ticks(self):
        self.add("p","m",d.TASKS[:2])
        def reserve(*args): raise OSError()
        result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:True,
                      reserve=reserve,call=lambda *a:self.fail("unreserved call"),now=100)
        self.assertEqual(result["active_route_holds"],{"reservation_uncertain":1})
        result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:True,
                      reserve=lambda *a:self.fail("held route reserved"),
                      call=lambda *a:self.fail("held route called"),now=101)
        self.assertEqual(result["attempted"],0)

    def test_expired_hold_never_bypasses_free_verification(self):
        self.add("p","m",[d.TASKS[0]])
        with self.con:
            self.con.execute("INSERT INTO ai_route_holds VALUES('p','m',100,'credits_required')")
        result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:False,
                      reserve=lambda *a:self.fail("unverified route reserved"),
                      call=lambda *a:self.fail("unverified route called"),now=101)
        self.assertEqual(result["attempted"],0)


    def test_integration_focus_parks_general_orders_and_refills(self):
        self.add("p","m",[d.TASKS[6]])
        self.assertEqual(d.refill_registered(self.con,self.registry,lambda *a:True,
                                             focus="integration"),2)
        result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:True,
                      reserve=lambda *a:True,call=lambda p,m,s,t:self.calls.append(t) or "candidate",
                      max_calls=4,focus="integration")
        self.assertEqual(result["returned"],2)
        self.assertEqual(result["focus"],"integration")
        self.assertTrue(all(t in d.INTEGRATION_TASKS for t in self.calls))
        self.assertEqual(self.con.execute("SELECT state FROM ai_work_orders WHERE task=?",
                                         (d.TASKS[6],)).fetchone(),("pending",))
        self.assertEqual(self.tick()["returned"],1)

    def test_integration_focus_respects_unrelated_inflight_fence(self):
        self.add("p","m",[d.TASKS[6],d.INTEGRATION_TASKS[0]])
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='in_flight' WHERE task=?",
                             (d.TASKS[6],))
        self.assertEqual(d.refill_registered(self.con,{"p":["m"]},
                    lambda *a:self.fail("inflight refilled"),focus="integration"),0)
        result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:True,
                      reserve=lambda *a:self.fail("busy route reserved"),
                      call=lambda *a:self.fail("busy route called"),focus="integration")
        self.assertEqual(result["attempted"],0)

    def test_integration_focus_never_bypasses_verification_or_quota(self):
        self.add("p","m",[d.INTEGRATION_TASKS[0]])
        for verified,expected in [(False,"waiting_free_verification"),(True,"waiting_quota")]:
            result=d.tick(self.con,registered=self.registry,verified_free=lambda *a:verified,
                          reserve=lambda *a:False,call=lambda *a:self.fail("unsafe call"),
                          focus="integration")
            self.assertEqual(result["states"],{expected:1})

    def test_integration_focus_exhaustion_does_not_expand_scope(self):
        self.add("p","m",d.INTEGRATION_TASKS)
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='returned'")
        self.assertEqual(d.refill_registered(self.con,{"p":["m"]},
                    lambda *a:self.fail("exhausted route verified"),focus="integration"),0)
        self.assertEqual(d.tick(self.con,registered=self.registry,verified_free=lambda *a:True,
                   reserve=lambda *a:self.fail("scope expanded"),
                   call=lambda *a:self.fail("scope expanded"),focus="integration")["attempted"],0)

    def test_focus_adapter_and_invalid_focus(self):
        class Worker:
            def free_pools(_): return {"p":["m"]}
            def reserve_free_quota(_,p): return True
        class Calls:
            def ask_free_once(_,p,system,task,model=None):
                self.assertIn(task,d.INTEGRATION_TASKS)
                return "fixture"
        result=d.collab_tick(self.con,Worker(),Calls(),lambda *a:True,refill=True,
                             focus="integration")
        self.assertEqual(result["returned"],1)
        with self.assertRaisesRegex(ValueError,"invalid_dispatch_focus"):
            d.collab_tick(self.con,Worker(),Calls(),lambda *a:True,focus="all")



    def test_capacity_snapshot_classifies_routes_once(self):
        registry={"p":["a","b","c","d","e","a"]}
        self.add("p","a",[d.TASKS[6],d.INTEGRATION_TASKS[0]])
        self.add("p","b",[d.INTEGRATION_TASKS[0]])
        self.add("p","c",d.INTEGRATION_TASKS)
        self.add("p","d",[d.INTEGRATION_TASKS[0]])
        self.add("ignored","outside",[d.INTEGRATION_TASKS[0]])
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='in_flight' WHERE model='a' AND task=?",(d.TASKS[6],))
            self.con.execute("UPDATE ai_work_orders SET state='returned' WHERE model='c'")
            self.con.execute("INSERT INTO ai_route_holds VALUES('p','b',200,'rate_limited')")
        before=self.con.total_changes
        report=d.capacity_snapshot(self.con,registry,focus="integration",now=100)
        self.assertEqual(report["registered_routes"],5)
        self.assertEqual(report["route_counts"],{"in_flight":1,"held":1,"waiting":1,"refill_candidate":1,"catalog_exhausted":1})
        self.assertEqual(report["waiting_orders"],3)
        self.assertEqual(report["parked_orders"],0)
        self.assertFalse(report["entitlement_verified"])
        self.assertFalse(report["quota_verified"])
        self.assertFalse(report["worker_liveness_verified"])
        self.assertEqual(self.con.total_changes,before)

    def test_capacity_snapshot_hold_without_orders_expires(self):
        with self.con:
            self.con.execute("INSERT INTO ai_route_holds VALUES('p','m',200,'rate_limited')")
        registry={"p":["m"]}
        self.assertEqual(d.capacity_snapshot(self.con,registry,now=199)["route_counts"]["held"],1)
        self.assertEqual(d.capacity_snapshot(self.con,registry,now=200)["route_counts"]["refill_candidate"],1)

    def test_capacity_snapshot_parked_orders_do_not_claim_utilization(self):
        self.add("p","m",[d.TASKS[6]])
        report=d.capacity_snapshot(self.con,{"p":["m"]},focus="integration",now=100)
        self.assertEqual(report["parked_orders"],1)
        self.assertEqual(report["waiting_orders"],0)
        self.assertEqual(report["route_counts"]["refill_candidate"],1)
        with self.assertRaises(ValueError):
            d.capacity_snapshot(self.con,{"p":["m"]},focus="unknown",now=100)


    def test_refill_idle_scan_uses_one_inventory_query(self):
        registry={"p":["m"+str(i) for i in range(32)]}
        for model in registry["p"]:
            self.add("p",model,[d.TASKS[0]])
        queries=[]
        self.con.set_trace_callback(queries.append)
        try:
            self.assertEqual(d.refill_registered(self.con,registry,
                lambda *a:self.fail("busy route probed"),now=100),0)
        finally:
            self.con.set_trace_callback(None)
        self.assertEqual(len([q for q in queries if q.lstrip().upper().startswith("SELECT")]),1)

    def test_refill_snapshot_rechecks_hold_before_admission(self):
        def verify(p,m):
            with self.con:
                self.con.execute("INSERT INTO ai_route_holds VALUES(?,?,?,?)",
                                 (p,m,200,"rate_limited"))
            return True
        self.assertEqual(d.refill_registered(self.con,{"p":["m"]},verify,now=100),0)
        self.assertEqual(d.status(self.con),{})

    def test_adapter_invalid_limit_does_not_refill_or_probe(self):
        class Worker:
            def free_pools(_): self.fail("invalid limit must be rejected first")
        for limit in (0,5,True):
            with self.assertRaisesRegex(ValueError,"invalid_call_limit"):
                d.collab_tick(self.con,Worker(),None,lambda *a:self.fail("unexpected probe"),
                             refill=True,max_calls=limit)
        self.assertEqual(d.status(self.con),{})

    def test_adapter_without_durable_reservation_does_not_refill(self):
        class Worker:
            def free_pools(_): return self.registry
        result=d.collab_tick(self.con,Worker(),None,lambda *a:self.fail("unexpected probe"),
                             refill=True)
        self.assertEqual(result["refilled"],0)
        self.assertEqual(result["attempted"],0)
        self.assertEqual(d.status(self.con),{})

if __name__ == "__main__":
    unittest.main()
