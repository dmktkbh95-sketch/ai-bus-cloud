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
from canonical_readiness_report import readiness, _hourly_evidence

CAT=ROOT/"personal-agent"/"backlog"

class ReadinessTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.db=self.root/"queue.db"
        self.q=DurableQueue(self.db)
        self.catalog=self.root/"catalog.json"
        self.approval=self.root/"approvals.json"
        self.tasks=canonical_tasks(CAT)

    def scopes(self, ids, *, path=None):
        tasks=[self.tasks[i] for i in ids]
        raw=json.dumps({"items":tasks}).encode()
        self.catalog.write_bytes(raw)
        entries=[]
        for t in tasks:
            entries.append({"id":t["id"],"approved":True,
                "paths":[path or "personal-agent/server/fixture_"+t["id"].replace("-","_")+".py"],
                "tests":["test_fixture.py"]})
        self.approval.write_text(json.dumps({"catalog_sha256":hashlib.sha256(raw).hexdigest(),
                                             "approved":entries}))
        return [{**t,"paths":e["paths"],"tests":e["tests"]} for t,e in zip(tasks,entries)]

    def report(self):
        return readiness(CAT,self.db,self.catalog,self.approval,now=200)

    def complete(self,task, predecessors=()):
        self.q.admit([task],{task["id"]},set(predecessors),now=100)
        tid,token=self.q.claim("worker",100)
        self.assertEqual(tid,task["id"])
        self.assertTrue(self.q.finish(tid,"worker",token,101,{
            "task_id":tid,"lease_token":token,"commit_sha":"a"*40,
            "publication":"local_only","model":{"model":"writer"}}))
        self.assertTrue(self.q.review_local(tid,True,"fixture",commit_sha="a"*40,reviewer="reviewer"))
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE development_completions SET reviewed_at=100 WHERE task_id=?",(tid,))

    def test_denominator_and_frontier(self):
        self.scopes(["UX-01-1","UX-01-2"])
        r=self.report()
        self.assertEqual(r["original_tasks"],372)
        self.assertEqual(r["packages"],78)
        self.assertEqual(sum(r["reason_counts"].values()),372)
        self.assertEqual(r["next_candidate_ids"],["UX-01-1"])
        self.assertEqual(r["task_reasons"]["UX-01-2"],"dependency_evidence_missing")
        self.assertFalse(r["dispatch_authorized"])

    def test_scope_and_review_chain(self):
        tasks=self.scopes(["UX-01-1","UX-01-2"])
        self.complete(tasks[0])
        r=self.report()
        self.assertEqual(r["recorded_review_chain_count"],1)
        self.assertEqual(r["next_candidate_ids"],["UX-01-2"])
        self.assertEqual(r["recorded_review_last_hour"],1)

    def test_review_without_predecessor_not_counted(self):
        tasks=self.scopes(["UX-01-1","UX-01-2"])
        self.complete(tasks[1],["UX-01-1"])
        self.assertEqual(self.report()["recorded_review_chain_count"],0)
        self.assertEqual(self.report()["task_reasons"]["UX-01-2"],
                         "reviewed_but_predecessor_evidence_missing")

    def test_protected_path_and_missing_scope(self):
        self.scopes(["UX-01-1"],path="personal-agent/server/durable_task_queue.py")
        r=self.report()
        self.assertEqual(r["task_reasons"]["UX-01-1"],"protected_scope")
        self.assertEqual(r["scope_counts"]["missing_scope"],371)

    def test_queue_drift_and_read_only(self):
        task=self.scopes(["UX-01-1"])[0]
        self.q.admit([{**task,"text":"drift"}],{task["id"]},now=100)
        before=self.db.read_bytes()
        self.assertEqual(self.report()["task_reasons"]["UX-01-1"],"queue_scope_drift")
        self.assertEqual(before,self.db.read_bytes())

    def test_review_reserves_parent_paths_and_only_blocks_overlaps(self):
        task = self.scopes(["UX-01-1"])[0]
        parent = {"id": "parent", "state": "candidate", "paths": ["PERSONAL-AGENT/server"]}
        self.q.admit([parent], {"parent"}, now=99)
        self.q.claim("w", 100)
        self.q.finish("parent", "w", 1, 101, {"task_id": "parent", "lease_token": 1})
        self.q.admit([task], {task["id"]}, now=102)
        before = self.db.read_bytes()
        result = self.report()
        self.assertEqual(result["task_reasons"][task["id"]], "path_reserved")
        self.assertEqual(result["next_candidate_ids"], [])
        self.assertEqual(self.db.read_bytes(), before)
        self.assertIsNone(self.q.claim("other", 200, require_review=True,
                                       allow_unrelated_review=True, approved_tasks=[task]))

    def test_unrelated_review_only_blocks_when_reservation_is_unreadable(self):
        self.scopes(["UX-01-1"])
        other = {"id": "other", "state": "candidate", "paths": ["other.py"]}
        self.q.admit([other], {"other"}, now=99)
        self.q.claim("w", 100)
        self.q.finish("other", "w", 1, 101, {"task_id": "other", "lease_token": 1})
        self.assertEqual(self.report()["next_candidate_ids"], ["UX-01-1"])
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE tasks SET paths='{' WHERE id='other'")
        before = self.db.read_bytes()
        self.assertEqual(self.report()["task_reasons"]["UX-01-1"], "path_reserved")
        self.assertEqual(before, self.db.read_bytes())

    def test_changed_stored_scope_is_not_ready(self):
        task = self.scopes(["UX-01-1"])[0]
        self.q.admit([task], {task["id"]}, now=99)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE tasks SET paths='[]'")
        self.assertEqual(self.report()["task_reasons"][task["id"]], "queue_scope_drift")
        self.assertIsNone(self.q.claim("w", 200, approved_tasks=[task]))

    def test_retry_does_not_release_its_file_early(self):
        tasks = self.scopes(["UX-01-1", "UX-02-1"], path="personal-agent/server/same.py")
        self.q.admit(tasks, {t["id"] for t in tasks}, now=100)
        self.assertEqual(self.q.claim("w", 100), ("UX-01-1", 1))
        self.q.fail("UX-01-1", "w", 1, 101, "fixture", retryable=True, retry_delay=120)
        report = self.report()
        self.assertEqual(report["task_reasons"]["UX-01-1"], "retry_not_due")
        self.assertEqual(report["task_reasons"]["UX-02-1"], "path_reserved")
        self.assertIsNone(self.q.claim("w", 200, approved_tasks=tasks))
        due = readiness(CAT, self.db, self.catalog, self.approval, now=221)
        self.assertEqual(set(due["next_candidate_ids"]), {"UX-01-1", "UX-02-1"})
        # The second task has aged while the first was waiting for retry.
        self.assertEqual(self.q.claim("w", 221, approved_tasks=tasks), ("UX-02-1", 1))

    def test_bad_review_history_keeps_predecessor_blocked(self):
        tasks = self.scopes(["UX-01-1", "UX-01-2"])
        self.complete(tasks[0])
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE tasks SET receipt=?", ("[" * 10000 + "0" + "]" * 10000,))
        report = self.report()
        self.assertEqual(report["task_reasons"]["UX-01-1"], "completion_evidence_missing")
        self.assertEqual(report["task_reasons"]["UX-01-2"], "dependency_evidence_missing")
        self.assertEqual(report["recorded_review_chain_count"], 0)
        self.assertEqual(sum(report["reason_counts"].values()), 372)

    def test_unknown_effect_blocks_frontier(self):
        self.scopes(["UX-01-1"])
        self.q.admit([{"id":"legacy","state":"candidate","paths":["x.py"]}],{"legacy"},now=1)
        self.q.claim("legacy",1,ttl=10)
        self.assertEqual(self.report()["task_reasons"]["UX-01-1"],"reconciliation_required")

    def test_report_contains_no_prompt_or_receipt_text(self):
        self.scopes(["UX-01-1"])
        self.assertNotIn(self.tasks["UX-01-1"]["text"],json.dumps(self.report()))

    def test_hourly_bins_exclusive_boundary_and_cumulative(self):
        now=100000
        report=_hourly_evidence([now-86401,now-86400,now-86399,
                                 now-3600,now-3599,now],now)
        self.assertEqual(len(report["hours"]),24)
        self.assertEqual(report["before_window"],2)
        self.assertEqual(report["last_24h"],4)
        self.assertEqual(report["hours"][0]["recorded"],1)
        self.assertEqual(report["hours"][-2]["recorded"],1)
        self.assertEqual(report["hours"][-1]["recorded"],2)
        self.assertEqual(report["hours"][-1]["cumulative"],6)

    def test_hourly_evidence_rejects_future_or_noninteger(self):
        for stamp in (True,-1,100001,1.5):
            with self.subTest(stamp=stamp):
                with self.assertRaises(ValueError):
                    _hourly_evidence([stamp],100000)

    def test_dependency_completion_time_uses_latest_predecessor(self):
        tasks=self.scopes(["UX-01-1","UX-01-2"])
        self.complete(tasks[0])
        self.complete(tasks[1],["UX-01-1"])
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE development_completions SET reviewed_at=10000 WHERE task_id='UX-01-1'")
            db.execute("UPDATE development_completions SET reviewed_at=100 WHERE task_id='UX-01-2'")
        before=self.db.read_bytes()
        r=readiness(CAT,self.db,self.catalog,self.approval,now=10100)
        self.assertEqual(r["recorded_review_chain_count"],2)
        self.assertEqual(r["recorded_review_last_hour"],2)
        self.assertEqual(r["recorded_task_throughput"]["hours"][-1]["recorded"],2)
        self.assertEqual(r["recorded_task_throughput"]["hours"][-1]["cumulative"],2)
        self.assertEqual(before,self.db.read_bytes())

    def test_empty_review_series_and_no_false_package_completion(self):
        self.scopes(["UX-01-1"])
        r=self.report()
        self.assertEqual(r["recorded_package_chain_count"],0)
        self.assertEqual(r["recorded_task_throughput"]["last_24h"],0)
        self.assertEqual(r["recorded_package_throughput"]["hours"][-1]["cumulative"],0)
        self.assertFalse(r["independent_reverification_performed"])
        self.assertFalse(r["dispatch_authorized"])


if __name__=="__main__":
    unittest.main()
