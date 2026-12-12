import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from budgeted_model_patch import BudgetedModelPatch, ModelOutputRejected
from durable_task_queue import DurableQueue
from durable_worker_adapter import SafeRetry, run_once
from haru_dev_service import LocalScheduler


class LocalTimeoutRecoveryTests(unittest.TestCase):
    def test_loopback_timeout_does_not_block_unrelated_work(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            queue = DurableQueue(base / "queue.db")
            tasks = [{"id": ident, "paths": [ident + ".py"], "state": "candidate"}
                     for ident in ("first", "second")]
            queue.admit(tasks, {"first", "second"}, set())

            def timeout(*_):
                raise TimeoutError()

            scheduler = LocalScheduler(base / "models.db", ["local-author"], "local-reviewer",
                                       transport=timeout)
            patch = BudgetedModelPatch(scheduler, None)

            def execute(ident, token):
                task = queue.task(ident)
                try:
                    patch(task, {task["paths"][0]: None}, attempt=token)
                except ModelOutputRejected as exc:
                    raise SafeRetry(str(exc)) from exc

            outcome = run_once(queue, "worker-one", lambda: 100, execute, lambda *_: True,
                               require_review=True, allow_unrelated_review=True)
            self.assertEqual(outcome, {"state": "safe_retry", "task_id": "first"})
            reopened = DurableQueue(queue.path)
            self.assertEqual(reopened.claim("worker-two", 101, require_review=True,
                                            allow_unrelated_review=True), ("second", 1))

    def test_real_loopback_adapter_releases_wrapped_connection_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scheduler = LocalScheduler(root / "models.db", ["author"], "reviewer")
            task = {"id": "contract", "paths": ["contract.py"]}
            author = BudgetedModelPatch(scheduler, None)
            from budgeted_model_patch import ModelOutputRejected
            with patch("http.client.HTTPConnection.connect", side_effect=ConnectionRefusedError):
                with self.assertRaisesRegex(ModelOutputRejected, "local_model_transport_unavailable"):
                    author(task, {"contract.py": None})
            self.assertEqual(scheduler.scores()[0]["returned"], 0)
