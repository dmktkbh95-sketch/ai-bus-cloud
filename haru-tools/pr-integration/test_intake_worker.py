import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from durable_task_queue import DurableQueue
from intake_worker import cycle


def package(path, *, mapped="src/a.py"):
    source = b"def calculate():\n    return 1\n"
    test = b"from src.a import calculate\ndef test_result():\n    assert calculate() == 1\n"
    feature = {"feature_id": "GEM-81", "source_path": "src/a.py",
               "file_size": len(source), "sha256": hashlib.sha256(source).hexdigest(),
               "test_paths": ["tests/test_a.py"]}
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("MANIFEST.json", json.dumps({"features": [feature]}))
        archive.writestr("BACKLOG_MAPPING.json", json.dumps(
            {"mappings": [{"gem_id": "GEM-81", "source_path": mapped}]}))
        archive.writestr("src/a.py", source)
        archive.writestr("tests/test_a.py", test)


class WorkerTests(unittest.TestCase):
    def test_receipt_survives_restart_and_duplicate_bytes_are_not_reprocessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            package(path / "candidate.zip")
            (path / "copy.zip").write_bytes((path / "candidate.zip").read_bytes())
            db = path / "intake.db"
            self.assertEqual(cycle(DurableQueue(db), path, "first")["status"], "awaiting_review")
            queue = DurableQueue(db)
            tid, receipt = queue.pending_review()
            self.assertEqual(tid, "zip:" + receipt["archive_sha256"])
            self.assertEqual(receipt["task_id"], tid)
            self.assertEqual(receipt["lease_token"], 1)
            self.assertEqual(receipt["report"]["features"][0]["linked_tests"], ["tests/test_a.py"])
            self.assertEqual(cycle(queue, path, "restarted")["status"], "idle")

    def test_mismapped_source_is_reported_in_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            package(path / "candidate.zip", mapped="src/missing.py")
            queue = DurableQueue(path / "intake.db")
            cycle(queue, path, "first")
            _, receipt = queue.pending_review()
            self.assertEqual(receipt["report"]["features"][0]["blocker"], "source_mapping_not_verified")

    def test_invalid_zip_is_not_retried_and_symlink_is_not_admitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "broken.zip").write_bytes(b"invalid")
            (path / "link.zip").symlink_to(path / "broken.zip")
            queue = DurableQueue(path / "intake.db")
            self.assertEqual(cycle(queue, path, "first")["status"], "invalid_archive")
            self.assertEqual(cycle(queue, path, "second"), {"admitted": 0, "status": "idle"})

    def test_malformed_manifest_does_not_interrupt_next_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            with zipfile.ZipFile(path / "a-invalid.zip", "w") as archive:
                archive.writestr("MANIFEST.json", "[]")
                archive.writestr("BACKLOG_MAPPING.json", "{}")
            package(path / "b-valid.zip")
            queue = DurableQueue(path / "intake.db")
            self.assertEqual(cycle(queue, path, "worker")["status"], "invalid_archive")
            self.assertEqual(cycle(queue, path, "worker")["status"], "awaiting_review")

    def test_withdrawn_archives_do_not_fill_current_spool_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            queue = DurableQueue(path / "intake.db")
            stale = [{"id": f"zip:withdrawn-{i}", "status": "candidate"} for i in range(32)]
            queue.admit(stale, {row["id"] for row in stale}, ())
            package(path / "current.zip")
            self.assertEqual(cycle(queue, path, "worker")["status"], "awaiting_review")

    def test_excessive_directory_entries_stop_before_admitting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for index in range(129):
                (path / f"unrelated-{index}").touch()
            package(path / "valid.zip")
            self.assertEqual(cycle(DurableQueue(path / "intake.db"), path, "worker")["status"], "spool_limit")

    def test_deep_json_does_not_stop_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            with zipfile.ZipFile(path / "a-invalid.zip", "w") as archive:
                archive.writestr("MANIFEST.json", '{"features":' + '[' * 2000 + ']' * 2000 + '}')
                archive.writestr("BACKLOG_MAPPING.json", "{}")
            package(path / "b-valid.zip")
            queue = DurableQueue(path / "intake.db")
            self.assertEqual(cycle(queue, path, "worker")["status"], "invalid_archive")
            self.assertEqual(cycle(queue, path, "worker")["status"], "awaiting_review")
