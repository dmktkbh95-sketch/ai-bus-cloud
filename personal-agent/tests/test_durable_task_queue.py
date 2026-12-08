import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from durable_task_queue import DurableQueue
from durable_worker_adapter import run_once
import sqlite3

class DurableQueueTests(unittest.TestCase):
    def test_admission_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d)/"queue.db")
            q = DurableQueue(path)
            tasks = [{"id":"a","state":"candidate"},{"id":"b","state":"candidate","depends_on":["a"]},{"id":"c","state":"candidate"}]
            self.assertEqual(q.admit(tasks, {"a","b"}, set()), ["a"])
            self.assertEqual(DurableQueue(path).admit(tasks, {"a","b"}, set()), [])
            self.assertEqual(q.admit(tasks, {"a","b"}, {"a"}), ["b"])
    def test_expiry_and_fencing(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d)/"queue.db")
            q = DurableQueue(path)
            q.admit([{"id":"a","state":"candidate"}], {"a"}, set())
            tid, token = q.claim("w1", 100, ttl=5)
            self.assertFalse(q.finish(tid,"w1",token,105))
            self.assertIsNone(q.claim("w2",105))
            self.assertFalse(q.finish(tid,"w1",token,106))
            with sqlite3.connect(path) as c:
                self.assertEqual(c.execute("SELECT state FROM tasks WHERE id='a'").fetchone()[0],"review_required")
    def test_capacity(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d)/"queue.db"))
            q.admit([{"id":x,"state":"candidate","paths":[x+".py"]} for x in "abc"], set("abc"), set())
            self.assertIsNotNone(q.claim("w1",100))
            self.assertIsNotNone(q.claim("w2",100))
            self.assertIsNone(q.claim("w3",100))
    def test_conflict_retry_review_and_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d)/"queue.db"))
            tasks = [{"id": x, "state":"candidate", "paths": paths} for x,paths in
                     (("a",["a.py"]),("b",["a.py"]),("c",["c.py"]))]
            self.assertEqual(q.admit(tasks,{"a","b","c"},set()),["a","b","c"])
            tid,token = q.claim("w1",100)
            self.assertEqual((tid,token),("a",1))
            self.assertEqual(q.claim("w2",100),("c",1))
            self.assertFalse(q.finish("a","w1",token+1,101,receipt={"pr":"x"}))
            self.assertTrue(q.fail("a","w1",token,101,"preflight",retryable=True))
            self.assertEqual(q.claim("w1",102),("a",2))
            self.assertTrue(q.finish("a","w1",2,103,receipt={"pr":"x"}))
            self.assertTrue(q.review("a",True,"independent-review:case-1"))
            self.assertEqual(q.claim("w1",104),("b",1))
    def test_adapter_rejects_invalid_receipt_without_replay(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d)/"queue.db"))
            q.admit([{"id":"a","state":"candidate"}],{"a"},set())
            result=run_once(q,"w",lambda:100,lambda tid,token:{},lambda *args:False)
            self.assertEqual(result["state"],"invalid_receipt")
            self.assertIsNone(q.claim("w2",101))
