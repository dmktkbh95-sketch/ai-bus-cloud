"""Host connection tests: actual scheduler wiring, synthetic loopback inventory."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from haru_dev_service import LocalScheduler, WorkerPrerequisite, require_local_models
from haru_mac_development import MacScheduler
from budgeted_model_patch import ModelRoute, ModelOutputRejected

class ModelAvailabilityTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"model.db"

    def inventory(self, scheduler, models):
        class Opener:
            def open(self,url,timeout):
                if url!="http://127.0.0.1:11434/api/tags": raise AssertionError(url)
                return io.BytesIO(json.dumps({"models":[{"model":m} for m in models]}).encode())
        with patch("haru_dev_service.providers.local_opener",return_value=Opener()):
            return require_local_models(scheduler)

    def test_one_missing_author_does_not_block_existing_host(self):
        scheduler=LocalScheduler(self.path,["a","b"],"r")
        report=self.inventory(scheduler,["b","r","unapproved"])
        self.assertEqual(report["available_authors"],["b"])
        self.assertEqual(report["missing_authors"],["a"])
        self.assertEqual(scheduler.author_models,("a","b"))
        self.assertEqual(scheduler.select({"id":"task"}).model,"b")
        self.assertFalse(scheduler.reserve_free("a",ModelRoute("ollama","a",0)))
        self.assertFalse(scheduler.reserve_free("x",ModelRoute("ollama","unapproved",0)))
        self.assertTrue(scheduler.reserve_free("b",ModelRoute("ollama","b",0)))

    def test_reviewer_required_before_author_dispatch(self):
        scheduler=LocalScheduler(self.path,["a","b"],"r")
        with self.assertRaisesRegex(WorkerPrerequisite,"ollama_reviewer_missing"):
            self.inventory(scheduler,["a","b"])
        self.assertEqual(scheduler.available_author_models,())
        with self.assertRaises(WorkerPrerequisite):
            scheduler.select({"id":"task"})

    def test_no_author_blocks_and_recovery_refreshes(self):
        scheduler=LocalScheduler(self.path,["a","b"],"r")
        with self.assertRaisesRegex(WorkerPrerequisite,"ollama_author_missing"):
            self.inventory(scheduler,["r"])
        self.inventory(scheduler,["a","b","r"])
        self.assertEqual(scheduler.available_author_models,("a","b"))

    def test_mac_retry_uses_other_installed_author_only(self):
        scheduler=MacScheduler(self.path,["a","b"],"r")
        self.inventory(scheduler,["a","r"])
        task={"id":"task","text":"approved fixture"}
        self.assertEqual(scheduler.select(task).model,"a")
        self.assertTrue(scheduler.reserve_free("haru-code:task",ModelRoute("ollama","a",0)))
        with self.assertRaisesRegex(ModelOutputRejected,"mac_alternate_author_unavailable"):
            scheduler.select(task)
        self.inventory(scheduler,["b","r"])
        self.assertEqual(scheduler.select(task).model,"b")

    def test_short_tasks_keep_configured_primary(self):
        scheduler = MacScheduler(self.path, ["coder", "tiny"], "reviewer")
        self.inventory(scheduler, ["coder", "tiny", "reviewer"])
        task = {"id": "short", "text": "Task.\nImplementation constraints: One small function."}
        self.assertEqual(scheduler.select(task).model, "coder")
        self.assertTrue(scheduler.reserve_free("haru-code:short", ModelRoute("ollama", "coder", 0)))
        self.assertEqual(scheduler.select(task).model, "tiny")

    def test_failed_inventory_clears_stale_author_availability(self):
        scheduler=LocalScheduler(self.path,["a"],"r")
        self.inventory(scheduler,["a","r"])
        with patch("haru_dev_service.providers.local_opener",side_effect=OSError):
            with self.assertRaises(WorkerPrerequisite):
                require_local_models(scheduler)
        self.assertEqual(scheduler.available_author_models,())

if __name__=="__main__":
    unittest.main()
