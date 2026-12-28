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

    def test_diagnose_read_only_and_no_model_calls(self):
        entries=self.entries()
        before=self.db.total_changes
        result=c.diagnose(self.db,entries,c.policy_digest(entries))
        self.assertEqual(result["readyUnadmitted"],1)
        self.assertEqual(result["ledgerCompleted"],0)
        self.assertFalse(result["productionVerified"])
        self.assertEqual(result["findings"][0]["code"],"waiting_dependency")
        self.assertEqual(self.db.total_changes,before)
        self.assertEqual(self.calls,[])
    def test_diagnose_policy_and_foreign_queue(self):
        entries=self.entries()
        result=c.diagnose(self.db,entries,"0"*64)
        self.assertEqual(result["findings"][0]["code"],"policy_digest_mismatch")
        t=self.task(4)
        d.enqueue(self.db,t,approved_digest=d.digest(d.canonical(t.payload())))
        result=c.diagnose(self.db,entries,c.policy_digest(entries))
        self.assertEqual(result["state"],"blocked")
        self.assertEqual(result["findings"][0]["code"],"foreign_active_task")
        self.assertNotIn("task4",json.dumps(result))
    def test_diagnose_unresolved_effect(self):
        entries=self.entries()
        t=self.task(1)
        d.enqueue(self.db,t,approved_digest=d.digest(d.canonical(t.payload())))
        with self.db:
            self.db.execute("UPDATE autonomous_candidate_jobs SET state='tested'")
        result=c.diagnose(self.db,entries,c.policy_digest(entries))
        self.assertEqual(result["findings"][0]["code"],"unresolved_effect")
        self.assertEqual(self.calls,[])
    def test_diagnose_blocked_dependencies(self):
        entries=self.entries()
        t=self.task(1)
        d.enqueue(self.db,t,approved_digest=d.digest(d.canonical(t.payload())))
        with self.db:
            self.db.execute("UPDATE autonomous_candidate_jobs SET state='blocked'")
        result=c.diagnose(self.db,entries,c.policy_digest(entries))
        self.assertEqual(result["readyUnadmitted"],0)
        self.assertIn("blocked_dependency",[f["code"] for f in result["findings"]])
    def test_diagnose_completion_evidence_and_corruption(self):
        entries=self.entries()
        self.assertEqual(self.go()["state"],"completed")
        result=c.diagnose(self.db,entries,c.policy_digest(entries))
        self.assertEqual(result["ledgerCompleted"],1)
        self.assertEqual(result["readyUnadmitted"],1)
        with self.db:
            self.db.execute("UPDATE autonomous_candidate_jobs SET draft_receipt=test_receipt")
        result=c.diagnose(self.db,entries,c.policy_digest(entries))
        self.assertEqual(result["ledgerCompleted"],0)
        self.assertEqual(result["readyUnadmitted"],0)
        self.assertEqual(result["findings"][0]["code"],"completion_receipt_inconsistent")
    def test_corrupt_predecessor_blocks_after_restart(self):
        self.db.close()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"test.db"
            self.db=sqlite3.connect(p);d.init(self.db)
            self.assertEqual(self.go()["task_id"],"task1")
            with self.db:
                self.db.execute("UPDATE autonomous_candidate_jobs SET draft_receipt=NULL WHERE task_id='task1'")
            self.db.close()
            self.db=sqlite3.connect(p);d.init(self.db)
            before=list(self.calls)
            r=self.go()
            self.assertEqual(r["state"],"reconciliation_required")
            self.assertEqual(self.calls,before)
            self.assertEqual(self.db.execute("SELECT count(*) FROM autonomous_candidate_jobs").fetchone()[0],1)
            self.db.close()
        self.db=sqlite3.connect(":memory:")

    def test_forged_completed_child_without_predecessor_blocks(self):
        self.assertEqual(self.go()["task_id"],"task1")
        self.assertEqual(self.go()["task_id"],"task2")
        with self.db:
            self.db.execute("DELETE FROM autonomous_candidate_jobs WHERE task_id='task1'")
        before=list(self.calls)
        self.assertEqual(self.go()["state"],"reconciliation_required")
        self.assertEqual(self.calls,before)

    def test_predecessor_changed_between_admit_and_claim(self):
        from unittest.mock import patch
        self.assertEqual(self.go()["task_id"],"task1")
        original=d.enqueue
        def corrupt_after_admit(*args,**kwargs):
            value=original(*args,**kwargs)
            with self.db:
                self.db.execute("UPDATE autonomous_candidate_jobs SET draft_receipt=test_receipt WHERE task_id='task1'")
            return value
        before=list(self.calls)
        with patch.object(d,"enqueue",side_effect=corrupt_after_admit):
            self.assertEqual(self.go()["state"],"reconciliation_required")
        self.assertEqual(self.calls,before)
        self.assertEqual(self.db.execute("SELECT state FROM autonomous_candidate_jobs WHERE task_id='task2'").fetchone(),("queued",))
if __name__=="__main__":unittest.main()
