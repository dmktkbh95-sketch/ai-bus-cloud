"""Offline continuous-development and approval fencing regressions."""
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "personal-agent" / "server"))
from haru_mac_development import run_continuously
from autonomous_code_loop import run_forever
from durable_task_queue import DurableQueue


class Stop:
    def __init__(self, limit):
        self.limit = limit
        self.waits = []

    def is_set(self):
        return len(self.waits) >= self.limit

    def wait(self, delay):
        self.waits.append(delay)


class ContinuousDevelopmentTests(unittest.TestCase):
    def test_idle_and_parallel_progress(self):
        stop = Stop(3)
        outcomes = iter([{"state": "idle"},
                         {"state": "parallel_tick", "authors": [{"state": "awaiting_review"}]},
                         {"state": "parallel_tick", "authors": [{"state": "idle"}]}])
        emitted = []
        run_continuously(lambda: next(outcomes), stop, emitted.append)
        self.assertEqual(stop.waits, [30, 1, 30])
        self.assertEqual(len(emitted), 3)

    def test_error_backoff_resets_and_hides_raw_text(self):
        stop = Stop(4)
        outcomes = iter([RuntimeError("secret raw text"), RuntimeError("again"),
                         {"state": "idle"}, RuntimeError("third")])
        def tick():
            result = next(outcomes)
            if isinstance(result, Exception):
                raise result
            return result
        emitted = []
        run_continuously(tick, stop, emitted.append)
        self.assertEqual(stop.waits, [30, 60, 30, 30])
        self.assertEqual(emitted[0]["error_type"], "RuntimeError")
        self.assertNotIn("secret", json.dumps(emitted))

    def test_review_approval_without_integration_is_not_progress(self):
        stop = Stop(2)
        outcomes = iter([{"state": "idle", "review": {"approved": True}},
                         {"state": "idle", "review": {"approved": True, "integration_sha": "a"*40}}])
        run_continuously(lambda: next(outcomes), stop, lambda result: None)
        self.assertEqual(stop.waits, [30, 1])

    def test_reports_monotonic_tick_duration_without_affecting_backoff(self):
        stop = Stop(1)
        emitted = []
        with patch("haru_mac_development.time.monotonic", side_effect=[100.0, 101.25]):
            run_continuously(lambda: {"state": "idle"}, stop, emitted.append)
        self.assertEqual(emitted[0]["tick_duration_ms"], 1250)
        self.assertEqual(stop.waits, [30])

    def test_invalid_intervals_are_rejected(self):
        with self.assertRaises(ValueError):
            run_continuously(lambda: {}, Stop(1), lambda result: None, active_seconds=0)

    def test_stop_before_first_tick(self):
        run_continuously(lambda: self.fail("tick after stop"), Stop(0), lambda result: None)

    def test_author_loop_does_not_claim_revoked_tasks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            q = DurableQueue(root / "tasks.db")
            revoked = {"id": "REVOKED", "state": "candidate",
                       "paths": ["personal-agent/server/revoked.py"]}
            q.admit([revoked], {"REVOKED"}, set())
            raw = json.dumps({"items": [{"id": "SAFE", "state": "candidate"}]}).encode()
            catalog, approvals = root / "catalog.json", root / "approvals.json"
            catalog.write_bytes(raw)
            approvals.write_text(json.dumps({"catalog_sha256": hashlib.sha256(raw).hexdigest(),
                                             "approved": [{"id": "SAFE", "approved": True,
                                                 "paths": ["personal-agent/server/safe.py"],
                                                 "tests": ["test_safe.py"]}]}))
            claims = []
            class Runner:
                def run_once(self, worker, **options):
                    self_options = options
                    if self_options.get("require_review") is not True:
                        raise AssertionError("review gate missing")
                    claim = q.claim(worker, 100, **options)
                    if claim:
                        claims.append(claim[0])
                    return {"state": "idle"}
            run_forever(q, catalog, approvals, Runner, stop=Stop(1))
            self.assertEqual(claims, ["SAFE"])


if __name__ == "__main__":
    unittest.main()
