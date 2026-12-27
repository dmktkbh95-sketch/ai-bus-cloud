import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import ai_team_dispatch as d


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "orders.db"
        self.con = d.connect(self.path)
        self.orders = [{"provider":"p","model":"m","task":d.TASKS[0]}]
        self.calls = []
        self.reservations = []
        self.free = True
        self.quota = True
        self.registered = {"p":["m"]}

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def reserve(self,p,m):
        self.reservations.append((p,m))
        return self.quota

    def call(self,p,m,system,task):
        self.calls.append((p,m,task))
        return "synthetic code candidate"

    def tick(self, call=None):
        return d.tick(self.con, registered=self.registered,
            verified_free=lambda p,m:self.free, reserve=self.reserve,
            call=call or self.call)

    def test_dedup_and_persistence(self):
        self.assertEqual(d.ingest(self.con,self.orders)["admitted"],1)
        self.assertEqual(d.ingest(self.con,self.orders)["admitted"],0)
        self.assertEqual(self.tick()["returned"],1)
        self.con.close()
        self.con=d.connect(self.path)
        self.assertEqual(self.tick()["attempted"],0)
        self.assertEqual(len(self.calls),1)

    def test_wait_quota_then_resume(self):
        d.ingest(self.con,self.orders)
        self.quota=False
        self.assertEqual(self.tick()["states"],{"waiting_quota":1})
        self.assertFalse(self.calls)
        self.quota=True
        self.assertEqual(self.tick()["returned"],1)

    def test_unverified_and_unregistered(self):
        d.ingest(self.con,self.orders)
        self.free=False
        self.assertEqual(self.tick()["states"],{"waiting_free_verification":1})
        self.free=True
        self.registered={}
        self.tick()
        self.assertFalse(self.reservations)
        self.assertFalse(self.calls)
        self.registered={"p":["m"]}
        self.assertEqual(self.tick()["returned"],1)

    def test_untrusted_work_orders(self):
        out=d.ingest(self.con,[{"provider":"p","model":"m","task":"private prompt"},
                              {"provider":"p","task":d.TASKS[0]}])
        self.assertEqual(out,{"admitted":0,"unbound":1,"rejected":1})
        self.assertEqual(self.tick()["attempted"],0)

    def test_uncertain_request_is_not_replayed(self):
        d.ingest(self.con,self.orders)
        def fail(*args):
            self.calls.append(args)
            raise TimeoutError()
        self.assertEqual(self.tick(fail)["states"],{"failed_uncertain":1})
        self.assertEqual(self.tick()["attempted"],0)
        self.assertEqual(len(self.calls),1)

    def test_interrupted_claim_is_not_replayed(self):
        d.ingest(self.con,self.orders)
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='in_flight'")
        self.assertEqual(self.tick()["attempted"],0)
        self.assertFalse(self.calls)

    def test_adapter_cannot_dispatch_using_legacy_non_durable_reservation(self):
        d.ingest(self.con,self.orders)
        class Worker:
            def free_pools(_): return {"p":["m"]}
            def free_quota_allow(_,p):
                self.fail("legacy reservation cannot establish durability")
        class Calls:
            def ask_free_once(*args,**kwargs):
                self.fail("inference must not run")
        result=d.collab_tick(self.con,Worker(),Calls(),lambda p,m:True)
        self.assertEqual(result["attempted"],0)
        self.assertEqual(result["states"],{"waiting_quota":1})

    def test_adapter_uses_existing_exact_route(self):
        d.ingest(self.con,self.orders)
        class Worker:
            def free_pools(_): return {"p":["m"]}
            def reserve_free_quota(_,p):
                self.reservations.append(p)
                return True
        class Calls:
            def ask_free_once(_,p,system,task,model=None):
                self.calls.append((p,model,task))
                return "candidate"
        result=d.collab_tick(self.con,Worker(),Calls(),lambda p,m:True)
        self.assertEqual(result["returned"],1)
        self.assertEqual(self.reservations,["p"])
        self.assertEqual(self.calls,[("p","m",d.TASKS[0])])


if __name__ == "__main__":
    unittest.main()
