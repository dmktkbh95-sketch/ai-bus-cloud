"""Offline multi-provider refill and fairness tests."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import ai_team_dispatch as d

class TeamRefillTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.con=d.connect(Path(tmp.name)/"orders.db"); self.addCleanup(self.con.close)
        self.registry={"gemini":["g"],"groq":["q"],"openrouter":["o"],"claude":["c"]}
        self.calls=[]
    def verified(self,p,m):
        return p!="claude"
    def dispatch(self,max_calls=4):
        return d.tick(self.con,registered=self.registry,verified_free=self.verified,
                      reserve=lambda p,m:True,call=lambda p,m,s,t:self.calls.append((p,m,t)) or "candidate",
                      max_calls=max_calls)
    def test_all_verified_routes_get_distinct_tasks(self):
        self.assertEqual(d.refill_registered(self.con,self.registry,self.verified),3)
        self.assertEqual(d.refill_registered(self.con,self.registry,self.verified),0)
        self.assertEqual(self.dispatch()["returned"],3)
        self.assertEqual({p for p,m,t in self.calls},{"gemini","groq","openrouter"})
        self.assertEqual(len({t for p,m,t in self.calls}),3)
        self.assertEqual(d.refill_registered(self.con,self.registry,self.verified),3)
        self.dispatch()
        self.assertEqual(len(set(self.calls)),6)
    def test_under_served_provider_not_starved(self):
        d.ingest(self.con,[{"provider":"gemini","model":"g","task":t} for t in d.TASKS])
        self.dispatch(4)
        d.refill_registered(self.con,self.registry,self.verified)
        self.calls.clear(); self.dispatch(2)
        self.assertEqual({p for p,m,t in self.calls},{"groq","openrouter"})
    def test_inflight_not_refilled(self):
        d.refill_registered(self.con,self.registry,self.verified)
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='in_flight'")
        self.assertEqual(d.refill_registered(self.con,self.registry,self.verified),0)
        self.assertEqual(self.dispatch()["attempted"],0)
    def test_verifier_failure_does_not_block_others(self):
        def verify(p,m):
            if p=="gemini": raise RuntimeError("fixture")
            return p=="groq"
        self.assertEqual(d.refill_registered(self.con,self.registry,verify),1)
        self.assertEqual(d.status(self.con),{"pending":1})
    def test_unverified_routes_never_dispatched(self):
        d.refill_registered(self.con,self.registry,lambda p,m:True)
        self.dispatch()
        self.assertNotIn("claude",[p for p,m,t in self.calls])
        self.assertEqual(d.status(self.con)["waiting_free_verification"],1)
if __name__=="__main__":
    unittest.main()
