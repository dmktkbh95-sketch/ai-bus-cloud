import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from durable_task_queue import DurableQueue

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
            q = DurableQueue(str(Path(d)/"queue.db"))
            q.admit([{"id":"a","state":"candidate"}], {"a"}, set())
            tid, token = q.claim("w1", 100, ttl=5)
            self.assertFalse(q.finish(tid,"w1",token,105))
            tid, next_token = q.claim("w2",105)
            self.assertGreater(next_token,token)
            self.assertFalse(q.finish(tid,"w1",token,106))
            self.assertTrue(q.finish(tid,"w2",next_token,106))
    def test_capacity(self):
        with tempfile.TemporaryDirectory() as d:
            q = DurableQueue(str(Path(d)/"queue.db"))
            q.admit([{"id":x,"state":"candidate"} for x in "abc"], set("abc"), set())
            self.assertIsNotNone(q.claim("w1",100))
            self.assertIsNotNone(q.claim("w2",100))
            self.assertIsNone(q.claim("w3",100))
