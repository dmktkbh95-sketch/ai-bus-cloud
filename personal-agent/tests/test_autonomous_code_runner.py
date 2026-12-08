import sys
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from autonomous_code_runner import CodeRunner, safe_path, test_command
from durable_task_queue import DurableQueue
from autonomous_code_loop import admit_approved


class RunnerTests(unittest.TestCase):
    def test_only_explicit_digest_bound_approvals_enter_queue(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            raw=json.dumps({"items":[{"id":"UX-01-1","state":"candidate"},
                                     {"id":"UX-01-2","state":"candidate","depends_on":["UX-01-1"]}]}).encode()
            (root/"catalog.json").write_bytes(raw)
            approve={"catalog_sha256":hashlib.sha256(raw).hexdigest(),"approved":[
                {"id":"UX-01-1","approved":True,"paths":["personal-agent/server/sample.py"],
                 "tests":["test_autonomous_code_runner.py"]},
                {"id":"UX-01-2","approved":True,"paths":["personal-agent/server/next.py"],
                 "tests":["test_autonomous_code_runner.py"]}]}
            (root/"approved.json").write_text(json.dumps(approve))
            q=DurableQueue(str(root/"queue.db"))
            self.assertEqual(admit_approved(q,root/"catalog.json",root/"approved.json"),["UX-01-1"])
            approve["catalog_sha256"]="0"*64
            (root/"approved.json").write_text(json.dumps(approve))
            with self.assertRaisesRegex(ValueError,"approval_catalog_mismatch"):
                admit_approved(q,root/"catalog.json",root/"approved.json")
    def test_only_reserved_source_and_fixed_tests(self):
        self.assertTrue(safe_path("personal-agent/server/sample.py"))
        for path in ("../.env", "/etc/passwd", "personal-agent/server/data/key.py",
                     "personal-agent/server/../.env", ".github/workflows/ci.yml"):
            self.assertFalse(safe_path(path))
        with patch("autonomous_code_runner.shutil.which", return_value="/usr/bin/bwrap"):
            argv = test_command(Path("/tmp/a"), "test_durable_task_queue.py")
        self.assertIn("--unshare-all", argv)
        self.assertIn("--clearenv", argv)
        self.assertEqual(argv[-3:], ["personal-agent/tests", "-p", "test_durable_task_queue.py"])
        with self.assertRaises(ValueError):
            test_command(Path("/tmp/a"), "../../secret.py")

    def test_missing_test_does_not_call_model(self):
        with tempfile.TemporaryDirectory() as d:
            queue = DurableQueue(str(Path(d)/"tasks.db"))
            queue.admit([{"id":"UX-01-1","state":"candidate",
                          "paths":["personal-agent/server/sample.py"]}],{"UX-01-1"},set())
            calls=[]
            runner=CodeRunner(queue,d,str(Path(d)/"work"),str(Path(d)/"evidence"),
                              lambda *args:calls.append(args),clock=lambda:100)
            result=runner.run_once("dev1")
            self.assertEqual(result["state"],"review_required")
            self.assertEqual(calls,[])
            self.assertIsNone(queue.claim("dev2",101))
