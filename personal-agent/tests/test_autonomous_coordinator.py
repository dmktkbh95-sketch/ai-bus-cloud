import sys
import sqlite3
import unittest
import json
import tempfile
from pathlib import Path
from dataclasses import replace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import autonomous_dev as d
import autonomous_coordinator as c

class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        d.init(self.db)
        self.calls=[]
    def tearDown(self):
        self.db.close()
    def task(self,i):
        return d.ReviewedTask("task"+str(i),"Helper "+str(i),
          "personal-agent/research/autonomous_candidates/helper_"+str(i)+".py",
          "def f(x): return x","Return x + 1","a"*40,"groq","gemini")
    def entries(self):
        return (c.Entry(self.task(2),("task1",),0),c.Entry(self.task(1),(),10),
                c.Entry(self.task(3),("task2",),0))
    def model(self,provider,messages):
        self.calls.append(provider)
        if provider=="groq":return "def f(x): return x + 1"
        x=json.loads(messages[1]["content"])
        return json.dumps({"candidate_digest":x["candidate_digest"],"verdict":"accept"})
    def verify(self,t,code,h):
        self.calls.append("test")
        return dict(ok=True,candidate_digest=h,receipt_digest="b"*64,isolated=True,network_disabled=True,fixed_tests=True)
    def publish(self,t,code,h,r):
        self.calls.append("draft")
        return dict(ok=True,candidate_digest=h,receipt_digest="c"*64,draft_only=True,operational=False)
    def go(self,entries=None,digest=None,enabled=True):
        if entries is None:entries=self.entries()
        if digest is None:digest=c.policy_digest(entries)
        return c.advance(self.db,entries,digest,self.model,self.verify,self.publish,enabled=enabled)
    def test_three_tasks_no_manual_enqueue(self):
        for i in range(1,4):
            r=self.go()
            self.assertEqual((r["state"],r["task_id"]),("completed","task"+str(i)))
        self.assertEqual(self.go()["state"],"idle")
        self.assertEqual(self.calls,["groq","gemini","test","draft"]*3)
        self.assertEqual(c.snapshot(self.db,self.entries())["states"],{"completed":3})
    def test_pinned_policy_no_calls(self):
        old=c.policy_digest(self.entries())
        self.assertEqual(self.go(digest="0"*64)["state"],"policy_blocked")
        revised=(replace(self.entries()[0],priority=4),*self.entries()[1:])
        self.assertEqual(self.go(revised,old)["state"],"policy_blocked")
        self.assertEqual(self.go(enabled=False)["state"],"disabled")
        self.assertEqual(self.calls,[])
    def test_cycle_and_unknown_dependency(self):
        for es in ((c.Entry(self.task(1),("task2",)),c.Entry(self.task(2),("task1",))),
                   (c.Entry(self.task(1),("missing",)),)):
            with self.assertRaises(ValueError):c.policy_digest(es)
    def test_unapproved_queue_and_atomic_binding(self):
        t=self.task(4)
        d.enqueue(self.db,t,approved_digest=d.digest(d.canonical(t.payload())))
        self.assertEqual(self.go()["state"],"policy_blocked")
        self.assertEqual(d.tick(self.db,self.model,self.verify,self.publish,enabled=True,expected_task_digest="f"*64)["state"],"policy_blocked")
        self.assertEqual(self.calls,[])
    def test_interrupted_task_never_replayed(self):
        t=self.task(1)
        d.enqueue(self.db,t,approved_digest=d.digest(d.canonical(t.payload())))
        with self.db:
            self.db.execute("UPDATE autonomous_candidate_jobs SET state='tested'")
        self.assertEqual(self.go()["state"],"reconciliation_required")
        self.assertEqual(self.calls,[])
    def test_restart_uses_durable_predecessor(self):
        self.db.close()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"test.db"
            self.db=sqlite3.connect(p);d.init(self.db)
            self.assertEqual(self.go()["task_id"],"task1")
            self.db.close()
            self.db=sqlite3.connect(p);d.init(self.db)
            self.assertEqual(self.go()["task_id"],"task2")
            self.assertEqual(self.go()["task_id"],"task3")
            self.db.close()
        self.db=sqlite3.connect(":memory:")
    def test_dependency_rejection_blocks_child(self):
        t=self.task(1)
        d.enqueue(self.db,t,approved_digest=d.digest(d.canonical(t.payload())))
        with self.db:
            self.db.execute("UPDATE autonomous_candidate_jobs SET state='blocked'")
        self.assertEqual(self.go()["state"],"waiting_dependencies")
        self.assertEqual(self.calls,[])
if __name__=="__main__":unittest.main()
