"""Real canonical catalog + durable queue, with isolated operator-scope fixtures."""
import io
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "personal-agent" / "server"))
from canonical_backlog_intake import canonical_tasks
from development_approval_policy import CATALOGS, POLICY_NAME, atomic_json, refresh, task_digest
from autonomous_code_loop import _approved_tasks
from autonomous_code_runner import CodeRunner, REPO
from durable_task_queue import DurableQueue
import dev_followup
from haru_mac_development import main, resource_block, review_tick, tick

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

    def test_admit_only_distinguishes_historical_counts_and_canonical_ids(self):
        queue = DurableQueue(self.state / "tasks.db")
        queue.admit([{"id": "legacy", "state": "candidate", "paths": ["legacy.py"]}],
                    {"legacy"}, set())
        with sqlite3.connect(queue.path) as db:
            db.execute("INSERT INTO tasks(id, state) VALUES('UX-01-1', 'completed')")
        self.write_policy(["H300-001", "H300-002"])
        with patch("haru_mac_development.prepare_scheduler", side_effect=AssertionError):
            first = tick(self.state, self.state, self.catalog, self.approvals,
                         "haru/fixture", canonical_dir=BACKLOG, admit_only=True)
            second = tick(self.state, self.state, self.catalog, self.approvals,
                          "haru/fixture", canonical_dir=BACKLOG, admit_only=True)
        self.assertEqual(first["admitted_ids"], ["H300-001"])
        self.assertEqual(first["counts"], {"completed": 1, "ready": 2})
        self.assertEqual(first["ready_canonical_ids"], ["H300-001"])
        self.assertEqual(first["completed_canonical_ids"], ["UX-01-1"])
        self.assertEqual(second["admitted_ids"], [])
        self.assertEqual(second["counts"], first["counts"])

    def test_corrupt_queue_cannot_produce_admission_evidence(self):
        self.write_policy(["H300-001"])
        (self.state / "tasks.db").write_bytes(b"invalid sqlite")
        with self.assertRaises(sqlite3.DatabaseError):
            tick(self.state, self.state, self.catalog, self.approvals,
                 "haru/fixture", canonical_dir=BACKLOG, admit_only=True)

    def test_catalog_rejects_non_object_and_invalid_packages(self):
        for filename in ("HARU_USER_WORKFLOWS.json", "HARU_BACKLOG_300.json",
                         "HARU_FUNCTIONAL_PACKAGES_78.json"):
            shutil.copyfile(BACKLOG / filename, self.state / filename)
        path = self.state / "HARU_FUNCTIONAL_PACKAGES_78.json"
        original = json.loads(path.read_bytes())
        for invalid in ([], {**original, "packages": [None, *original["packages"][1:]]}):
            with self.subTest(invalid_type=type(invalid)), self.assertRaises(ValueError):
                atomic_json(path, invalid)
                canonical_tasks(self.state)

    def test_malformed_policy_scope_never_writes_manifest(self):
        self.write_policy(["H300-001"])
        value = json.loads(self.policy.read_bytes())
        value["scopes"]["H300-001"]["paths"] = "fixture.py"
        atomic_json(self.policy, value)
        with self.assertRaisesRegex(ValueError, "unsafe_development_scope"):
            refresh(self.state, self.policy, canonical_dir=BACKLOG)
        self.assertFalse(self.approvals.exists())

    def test_invalid_receipt_identity_never_reaches_model_or_integration(self):
        scheduler = Mock(review_model="reviewer", author_models=("author", "reviewer"))
        for fields in ({"model": "bad"}, {"model": {"model": " Reviewer "}},
                       {"model": {"model": "author"}, "author": "reviewer"}):
            with self.subTest(fields=fields):
                queue = Mock()
                queue.pending_review.return_value = ("H300-001", {
                    "publication": "local_only", "commit_sha": "a" * 40,
                    "branch": "haru/dev-h300-001-1", "lease_token": 1,
                    "tests": [{"exit_code": 0, "tests_run": 1}], **fields,
                })
                with patch("haru_mac_development.command") as command:
                    review_tick(queue, scheduler, self.state, "haru/fixture")
                command.assert_not_called()
                queue.review_local.assert_not_called()
        scheduler.review.assert_not_called()

    def test_approved_catalog_preserves_explicit_dedup_key(self):
        task = dict(self.tasks["H300-001"], dedup_key="intake:fixture")
        atomic_json(self.catalog, {"items": [task]})
        self.write_policy(["H300-001"])
        policy = json.loads(self.policy.read_bytes())
        policy["scopes"]["H300-001"]["task_sha256"] = task_digest(task)
        atomic_json(self.policy, policy)
        draft, approvals, _ = refresh(self.state, self.policy)
        descriptors = _approved_tasks(draft, approvals)
        self.assertEqual(descriptors[0]["dedup_key"], "intake:fixture")
        # Changing or removing the key changes the approved definition.
        atomic_json(self.catalog, {"items": [self.tasks["H300-001"]]})
        draft, approvals, report = refresh(self.state, self.policy)
        self.assertEqual(_approved_tasks(draft, approvals), [])
        self.assertEqual(report["changed_or_missing_scopes"], ["H300-001"])

    def test_operator_cancellation_uses_existing_queue_without_scheduler(self):
        queue = DurableQueue(self.state / "tasks.db")
        queue.admit([{"id": "fixture", "state": "candidate", "paths": ["a.py"]}], {"fixture"})
        argv = ["haru", "--state", str(self.state), "--cancel-task", "fixture"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", new_callable=io.StringIO) as out:
            with patch("haru_mac_development.prepare_scheduler", side_effect=AssertionError):
                main()
        self.assertEqual(json.loads(out.getvalue()), {"task_id": "fixture", "state": "cancelled"})
        self.assertIsNone(queue.claim("worker", 100))

    def test_operator_cancel_does_not_initialize_missing_database(self):
        argv = ["haru", "--state", str(self.state), "--cancel-task", "fixture"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as error:
                main()
        self.assertEqual(error.exception.code, 2)
        self.assertFalse((self.state / "tasks.db").exists())

    def test_resource_block_preserves_admission_without_starting_models(self):
        self.write_policy(["H300-001"])
        with patch("haru_mac_development.available_memory_bytes", return_value=128 * 1024 ** 2):
            with patch("haru_mac_development.prepare_scheduler") as scheduler:
                result = tick(self.state, self.state, self.catalog, self.approvals,
                              "haru/fixture", canonical_dir=BACKLOG)
        self.assertEqual(result["state"], "resource_blocked")
        self.assertEqual(result["reason"], "insufficient_memory")
        self.assertEqual(result["admitted_now"], 1)
        scheduler.assert_not_called()

    def test_resource_guard_rejects_disk_pressure_and_invalid_wal(self):
        available = 1024 ** 3
        with patch("haru_mac_development.shutil.disk_usage", return_value=Mock(free=1024 ** 3)):
            self.assertEqual(resource_block(self.state, self.state, available), "insufficient_disk")
        wal = self.state / "tasks.db-wal"
        wal.symlink_to(self.catalog)
        with patch("haru_mac_development.shutil.disk_usage", return_value=Mock(free=4 * 1024 ** 3)):
            self.assertEqual(resource_block(self.state, self.state, available), "invalid_wal_file")
            wal.unlink()
            with wal.open("wb") as stream:
                stream.truncate(64 * 1024 ** 2 + 1)
            self.assertEqual(resource_block(self.state, self.state, available), "wal_limit_exceeded")

    def _reviewed_handoff_queue(self):
        queue = DurableQueue(self.state / "tasks.db")
        queue.admit([{"id": "source", "state": "candidate", "paths": ["a.py"]}], {"source"})
        self.assertEqual(queue.claim("worker", 100), ("source", 1))
        receipt = {"task_id": "source", "lease_token": 1, "publication": "local_only",
                   "commit_sha": "a" * 40, "model": {"model": "author"}}
        self.assertTrue(queue.finish("source", "worker", 1, 101, receipt))
        return queue

    def test_followup_handoff_requires_a_real_positive_review_and_is_idempotent(self):
        queue = self._reviewed_handoff_queue()
        path = self.state / "followup.db"
        with sqlite3.connect(path) as ledger:
            dev_followup.init(ledger)
            dev_followup.seed(ledger, "cycle")
            with self.assertRaisesRegex(ValueError, "verified_queue_completion_required"):
                dev_followup.accept_reviewed_queue_task(ledger, "cycle", queue, "source")
            self.assertTrue(queue.review_local("source", True, "checked",
                                               commit_sha="a" * 40, reviewer="reviewer"))
            self.assertEqual(dev_followup.accept_reviewed_queue_task(ledger, "cycle", queue, "source"),
                             ("regression_gate",))
            dev_followup.seed(ledger, "other")
        with sqlite3.connect(path) as ledger:
            self.assertEqual(dev_followup.accept_reviewed_queue_task(ledger, "cycle", queue, "source"), ())
            with self.assertRaisesRegex(ValueError, "conflicting_review_handoff"):
                dev_followup.accept_reviewed_queue_task(ledger, "other", queue, "source")
            self.assertEqual(dev_followup.pending(ledger, "cycle"), ("regression_gate",))
            self.assertEqual(dev_followup.pending(ledger, "other"), ("review_candidate",))

    def test_mismatched_or_unseeded_handoff_leaves_proposals_intact(self):
        queue = self._reviewed_handoff_queue()
        self.assertTrue(queue.review_local("source", True, "checked",
                                           commit_sha="a" * 40, reviewer="reviewer"))
        with sqlite3.connect(self.state / "followup.db") as ledger:
            dev_followup.init(ledger)
            with self.assertRaisesRegex(ValueError, "unproposed_task"):
                dev_followup.accept_reviewed_queue_task(ledger, "missing", queue, "source")
            dev_followup.seed(ledger, "cycle")
            with sqlite3.connect(queue.path) as db:
                value, = db.execute("SELECT detail FROM events WHERE kind='independent_review'").fetchone()
                review = json.loads(value)
                review["lease_token"] = 2
                db.execute("UPDATE events SET detail=? WHERE kind='independent_review'", (json.dumps(review),))
            with self.assertRaisesRegex(ValueError, "invalid_queue_review_evidence"):
                dev_followup.accept_reviewed_queue_task(ledger, "cycle", queue, "source")
            self.assertEqual(dev_followup.pending(ledger, "cycle"), ("review_candidate",))

    def test_operator_handoff_advances_only_existing_proposal_ledger(self):
        queue = self._reviewed_handoff_queue()
        self.assertTrue(queue.review_local("source", True, "checked",
                                           commit_sha="a" * 40, reviewer="reviewer"))
        with sqlite3.connect(self.state / "followup.db") as ledger:
            dev_followup.init(ledger)
            dev_followup.seed(ledger, "cycle")
        argv = ["haru", "--state", str(self.state), "--handoff-reviewed-task",
                "source", "--followup-cycle", "cycle"]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", new_callable=io.StringIO) as out:
            with patch("haru_mac_development.prepare_scheduler", side_effect=AssertionError):
                main()
        self.assertEqual(json.loads(out.getvalue()),
                         {"state": "followup_handoff", "proposed": ["regression_gate"]})
        self.assertEqual(queue.completed_ids(), {"source"})

    def test_runner_rejects_wrong_receipt_identity_and_malformed_artifacts(self):
        base = {"task_id": "source", "lease_token": 1, "status": "awaiting_review",
                "commit_sha": "a" * 40, "pr_url": f"https://github.com/{REPO}/pull/1"}
        for index, overrides in enumerate(({"lease_token": True}, {"task_id": "other"},
                                           {"commit_sha": []}, {"pr_url": 7}, {})):
            with self.subTest(overrides=overrides):
                queue = DurableQueue(self.state / f"worker-{index}.db")
                queue.admit([{"id": "source", "state": "candidate", "paths": ["a.py"]}], {"source"})
                runner = CodeRunner(queue, self.state, self.state, self.state, None, clock=lambda: 100)
                with patch.object(runner, "execute", return_value={**base, **overrides}):
                    result = runner.run_once("worker")
                expected = "invalid_receipt" if overrides else "awaiting_review"
                self.assertEqual(result["state"], expected)
                self.assertEqual(queue.pending_review() is not None, not overrides)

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
