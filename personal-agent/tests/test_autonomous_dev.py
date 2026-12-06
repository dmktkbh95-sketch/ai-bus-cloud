import sys
import sqlite3
import unittest
import json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import autonomous_dev as d

class TestAutonomousDev(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        d.init(self.c)
        self.calls=[]
    def tearDown(self):
        self.c.close()
    def task(self,i):
        return d.ReviewedTask("task"+str(i),"Implement pure helper "+str(i),
          "personal-agent/research/autonomous_candidates/helper_"+str(i)+".py",
          "def f(x): return x", "Return x + 1", "a"*40,"groq","gemini")
    def add(self,i):
        t=self.task(i)
        return d.enqueue(self.c,t,approved_digest=d.digest(d.canonical(t.payload())))
    def model(self,provider,messages):
        self.calls.append(provider)
        if provider=="groq":
            return "def f(x): return x + 1"
        body=json.loads(messages[1]["content"])
        return json.dumps(dict(candidate_digest=body["candidate_digest"],verdict="accept",notes="test candidate"))
    def verify(self,task,candidate,h):
        self.calls.append("sandbox")
        return dict(ok=True,candidate_digest=h,receipt_digest="b"*64,isolated=True,network_disabled=True,fixed_tests=True)
    def publish(self,task,candidate,h,receipt):
        self.calls.append("draft")
        return dict(ok=True,candidate_digest=h,receipt_digest="c"*64,draft_only=True,operational=False)
    def run_tick(self,**kw):
        return d.tick(self.c,self.model,kw.get("verify",self.verify),kw.get("publish",self.publish),enabled=kw.get("enabled",True))
    def test_two_successive_distinct_tasks(self):
        self.add(1);self.add(2)
        self.assertEqual(self.run_tick()["task_id"],"task1")
        self.assertEqual(self.run_tick()["task_id"],"task2")
        self.assertEqual(self.run_tick()["state"],"idle")
        self.assertEqual(self.calls,["groq","gemini","sandbox","draft"]*2)
        self.assertEqual(self.c.execute("SELECT state FROM autonomous_candidate_jobs").fetchall(),[("completed",),("completed",)])
    def test_disabled_and_approval(self):
        with self.assertRaises(PermissionError):
            d.enqueue(self.c,self.task(1),approved_digest="x")
        self.add(1)
        self.assertEqual(self.run_tick(enabled=False)["state"],"disabled")
        self.assertEqual(self.calls,[])
        self.assertFalse(self.add(1))
    def test_unverified_sandbox_blocks_publisher_and_retry(self):
        self.add(1);self.add(2)
        self.assertEqual(self.run_tick(verify=lambda *a:{"ok":True})["state"],"review_required")
        self.assertEqual(self.calls,["groq","gemini"])
        self.assertEqual(self.run_tick()["state"],"reconciliation_required")
        self.assertEqual(self.calls,["groq","gemini"])
    def test_wrong_receipt(self):
        self.add(1)
        def bad(task,candidate,h):
            x=self.verify(task,candidate,h);x["candidate_digest"]="d"*64;return x
        self.assertEqual(self.run_tick(verify=bad)["state"],"review_required")
        self.assertNotIn("draft",self.calls)
    def test_uncertain_publish_not_replayed(self):
        self.add(1)
        def fail(*args):
            self.calls.append("publish_attempt")
            raise OSError("lost response")
        self.assertEqual(self.run_tick(publish=fail)["state"],"review_required")
        self.assertEqual(self.run_tick()["state"],"reconciliation_required")
        self.assertEqual(self.calls.count("publish_attempt"),1)
    def test_invalid_path_and_same_reviewer(self):
        from dataclasses import replace
        for t in (replace(self.task(1),path="server/worker.py"),replace(self.task(1),reviewer="groq")):
            with self.assertRaises(ValueError):t.payload()
    def test_invalid_model_code(self):
        self.add(1)
        self.assertEqual(d.tick(self.c,lambda *a:"def broken(",self.verify,self.publish,enabled=True)["state"],"review_required")
        self.assertEqual(self.calls,[])
if __name__=="__main__":unittest.main()
