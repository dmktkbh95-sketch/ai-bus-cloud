"""Real canonical catalog + durable queue, with isolated operator-scope fixtures."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "personal-agent" / "server"))
from canonical_backlog_intake import canonical_tasks
from development_approval_policy import CATALOGS, POLICY_NAME, atomic_json, refresh, task_digest
from autonomous_code_loop import _approved_tasks
from durable_task_queue import DurableQueue
from haru_mac_development import tick

BACKLOG = ROOT / "personal-agent" / "backlog"


class CanonicalIntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.tasks = canonical_tasks(BACKLOG)
        self.policy = self.state / "development-policy.json"
        self.catalog = self.state / "catalog.json"
        self.approvals = self.state / "approvals.json"
        atomic_json(self.catalog, {"items": []})
        atomic_json(self.state / "backlog.json", {"items": []})

    def write_policy(self, ids):
        atomic_json(self.policy, {"policy": POLICY_NAME, "catalogs": list(CATALOGS),
                    "scopes": {ident: {"task_sha256": task_digest(self.tasks[ident]),
                    "paths": ["personal-agent/server/fixture.py"],
                    "tests": ["test_fixture.py"], "brief": "Pure synthetic fixture."}
                    for ident in ids}})

    def test_actual_original_mapping(self):
        self.assertEqual(len(self.tasks), 372)
        self.assertEqual(sum(not t["depends_on"] for t in self.tasks.values()), 78)

    def test_admission_before_inference_and_restart_dedup(self):
        self.write_policy(["UX-01-1", "UX-01-2", "H300-001"])
        with patch("haru_mac_development.prepare_scheduler",
                   side_effect=AssertionError("no inference for admission")):
            result = tick(self.state, self.state, self.catalog, self.approvals,
                          "haru/fixture", canonical_dir=BACKLOG, admit_only=True)
            again = tick(self.state, self.state, self.catalog, self.approvals,
                         "haru/fixture", canonical_dir=BACKLOG, admit_only=True)
        self.assertEqual(result["canonical_backlog"]["original_tasks"], 372)
        self.assertEqual(result["canonical_backlog"]["exact_scope_approved"], 3)
        self.assertEqual(result["admitted_now"], 2)
        self.assertEqual(again["admitted_now"], 0)
        self.assertEqual(result["counts"], {"ready": 2})
        self.assertEqual(again["counts"], {"ready": 2})
        q = DurableQueue(self.state / "tasks.db")
        self.assertIsNone(q.task("UX-01-2"))
        self.assertIsNone(q.task("H300-006"))
        self.assertEqual(q.completed_ids(), set())

    def test_changed_host_definition_never_inherits_approval(self):
        self.write_policy(["UX-01-1", "H300-001"])
        atomic_json(self.catalog, {"items": [dict(self.tasks["UX-01-1"], text="different")]})
        cat, app, report = refresh(self.state, self.policy, canonical_dir=BACKLOG)
        self.assertEqual(report["canonical_backlog"]["conflicting_definition_ids"], ["UX-01-1"])
        self.assertEqual([t["id"] for t in _approved_tasks(cat, app)], ["H300-001"])

    def test_no_policy_does_not_create_approval_or_queue(self):
        result = tick(self.state, self.state, self.catalog, self.approvals,
                      "haru/fixture", canonical_dir=BACKLOG, admit_only=True)
        self.assertEqual(result["state"], "waiting_for_development_policy")
        self.assertFalse(self.approvals.exists())
        self.assertFalse((self.state / "tasks.db").exists())

    def test_missing_scope_is_not_an_approval(self):
        self.write_policy([])
        cat, app, report = refresh(self.state, self.policy, canonical_dir=BACKLOG)
        self.assertEqual(report["canonical_backlog"]["exact_scope_approved"], 0)
        self.assertEqual(len(report["canonical_backlog"]["missing_scope_ids"]), 372)
        self.assertEqual(_approved_tasks(cat, app), [])


if __name__ == "__main__":
    unittest.main()
