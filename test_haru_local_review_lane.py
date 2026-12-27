"""Offline tests of persistent review coordination; no real model calls."""
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from local_review_lane import LocalReviewLane
from haru_mac_development import run_continuously


class ReviewLaneTests(unittest.TestCase):
    def test_authors_continue_while_review_stays_in_flight_and_no_duplicate(self):
        release = threading.Event()
        started = threading.Event()
        lane = LocalReviewLane()
        def work():
            started.set()
            if not release.wait(10):
                raise RuntimeError("fixture_deadline")
            return [{"task_id": "T1", "approved": True, "integration_sha": "a"*40}], {
                "review_attempts": 1, "review_integrated": 1}
        try:
            self.assertTrue(lane.submit(work))
            self.assertTrue(started.wait(5))
            for i in range(3):
                result = lane.attach({"state": "parallel_tick", "author_attempts": i+1})
                self.assertTrue(result["review_in_flight"])
                self.assertFalse(lane.submit(work))
            release.set()
            rows, metrics = lane.close()
            self.assertEqual(rows[0]["task_id"], "T1")
            self.assertEqual(metrics["review_integrated"], 1)
            self.assertFalse(lane.busy)
            self.assertIsNone(lane.collect())
        finally:
            release.set()
            lane.close()

    def test_completed_future_must_be_collected_before_resubmission(self):
        lane = LocalReviewLane()
        try:
            lane.submit(lambda: ([], {"review_attempts": 0}))
            lane._future.result(timeout=5)
            self.assertTrue(lane.busy)
            self.assertFalse(lane.running)
            self.assertFalse(lane.submit(lambda: self.fail("duplicate")))
            self.assertEqual(lane.attach({})["review_attempts"], 0)
            self.assertTrue(lane.submit(lambda: ([], {})))
        finally:
            lane.close()

    def test_failed_future_is_consumed_once(self):
        lane = LocalReviewLane()
        def fail():
            raise ValueError("fixture")
        try:
            lane.submit(fail)
            with self.assertRaises(ValueError):
                lane._future.result(timeout=5)
            with self.assertRaises(ValueError):
                lane.collect()
            self.assertFalse(lane.busy)
            self.assertIsNone(lane.collect())
        finally:
            lane.close()
        with self.assertRaises(RuntimeError):
            lane.submit(lambda: None)

    def test_review_poll_interval_is_bounded_and_resource_blocks_stay_slow(self):
        class Stop:
            def __init__(self):
                self.waits = []
            def is_set(self):
                return len(self.waits) >= 3
            def wait(self, delay):
                self.waits.append(delay)
        stop = Stop()
        rows = iter([{"state": "review_wait", "review_in_flight": True},
                     {"state": "resource_blocked", "review_in_flight": True},
                     {"state": "parallel_tick", "review_in_flight": True,
                      "authors": [{"state": "awaiting_review"}]}])
        run_continuously(lambda: next(rows), stop, lambda row: None)
        self.assertEqual(stop.waits, [5, 30, 1])

if __name__ == "__main__":
    unittest.main()
