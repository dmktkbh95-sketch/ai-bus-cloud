import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"personal-agent"/"server"))
from canonical_backlog_intake import canonical_tasks
from durable_task_queue import DurableQueue
from development_approval_policy import task_digest
import ai_team_dispatch as team
from canonical_team_bridge import plan,stage,candidate_status,PURPOSE

CAT=ROOT/"personal-agent"/"backlog"

class CanonicalTeamBridgeTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.qpath=self.root/"queue.db"
        self.q=DurableQueue(self.qpath)
        self.orders=self.root/"orders.db"
        self.con=team.connect(self.orders)
        self.addCleanup(self.con.close)
        self.catalog=self.root/"catalog.json"
        self.approvals=self.root/"approval.json"
        originals=canonical_tasks(CAT)
        tasks=[originals["H300-001"],originals["H300-002"]]
        raw=json.dumps({"items":tasks}).encode()
        self.catalog.write_bytes(raw)
        scopes=[{"id":t["id"],"approved":True,"paths":[f"personal-agent/server/f{i}.py"],
                 "tests":["test_fixture.py"]} for i,t in enumerate(tasks)]
        self.approvals.write_text(json.dumps({"catalog_sha256":hashlib.sha256(raw).hexdigest(),
                                             "approved":scopes}))
        self.bound=[{**t,"paths":s["paths"],"tests":s["tests"]} for t,s in zip(tasks,scopes)]
        self.manifest={"purpose":PURPOSE,"entries":[{"task_id":"H300-002",
            "task_sha256":task_digest(tasks[1]),"dispatch_sha256":task_digest(self.bound[1]),
            "provider":"fixture","model":"free","template_index":0,"approved":True}]}
        self.q.admit([self.bound[0]],{"H300-001"},now=100)
        tid,token=self.q.claim("author",100)
        self.q.finish(tid,"author",token,101,{"task_id":tid,"lease_token":token,
            "commit_sha":"a"*40,"publication":"local_only","model":{"model":"author"}})
        self.q.review_local(tid,True,"fixture",commit_sha="a"*40,reviewer="reviewer")
        with sqlite3.connect(self.qpath) as db:
            db.execute("UPDATE development_completions SET reviewed_at=100")

    def args(self):
        return (CAT,self.qpath,self.catalog,self.approvals,self.manifest)

    def test_stages_only_synthetic_text_and_is_idempotent(self):
        result=stage(self.con,*self.args(),now=200)
        self.assertEqual(result,{"linked":1,"new_synthetic_orders":1,
                                 "provider_calls":0,"canonical_completed":0})
        task=self.con.execute("SELECT task FROM ai_work_orders").fetchone()[0]
        self.assertEqual(task,team.TASKS[0])
        self.assertEqual(stage(self.con,*self.args(),now=200)["linked"],0)
        self.assertEqual(self.q.completed_ids(),{"H300-001"})

    def test_invalid_digest_or_template_is_refused(self):
        row=self.manifest["entries"][0]
        good=row["task_sha256"]
        row["task_sha256"]="bad"
        with self.assertRaises(ValueError):
            stage(self.con,*self.args(),now=200)
        row["task_sha256"]=good
        row["template_index"]=1
        with self.assertRaises(ValueError):
            stage(self.con,*self.args(),now=200)
        self.assertEqual(team.status(self.con),{})

    def test_unapproved_or_missing_predecessor_refused(self):
        self.manifest["entries"][0]["approved"]=False
        with self.assertRaises(ValueError):
            plan(*self.args(),now=200)
        self.manifest["entries"][0]["approved"]=True
        with sqlite3.connect(self.qpath) as db:
            db.execute("DELETE FROM development_completions")
        with self.assertRaises(ValueError):
            plan(*self.args(),now=200)

    def test_returned_candidate_is_digest_only_and_not_completion(self):
        stage(self.con,*self.args(),now=200)
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='returned',reply='fixture candidate'")
        rows=candidate_status(self.orders)
        self.assertEqual(rows[0]["candidate_sha256"],hashlib.sha256(b"fixture candidate").hexdigest())
        self.assertFalse(rows[0]["canonical_completion_verified"])
        self.assertNotIn("fixture candidate",json.dumps(rows))

    def test_existing_uncertain_order_never_reset(self):
        team.ingest(self.con,[{"provider":"fixture","model":"free","task":team.TASKS[0]}])
        with self.con:
            self.con.execute("UPDATE ai_work_orders SET state='in_flight'")
        self.assertEqual(stage(self.con,*self.args(),now=200)["new_synthetic_orders"],0)
        self.assertEqual(team.status(self.con),{"in_flight":1})
        self.assertIsNone(candidate_status(self.orders)[0]["candidate_sha256"])

    def test_candidate_mapping_cannot_be_rebound(self):
        stage(self.con,*self.args(),now=200)
        self.manifest["entries"][0]["model"]="other"
        with self.assertRaises(ValueError):
            stage(self.con,*self.args(),now=200)
        self.assertEqual(team.status(self.con),{"pending":1})

if __name__=="__main__":
    unittest.main()
