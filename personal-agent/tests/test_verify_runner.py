import ast
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
try:
    import verify_runner as v
except ModuleNotFoundError:
    v = None


class VerifyRunnerTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(v, "verification-only contract is missing")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'verify.db'
        self.con = sqlite3.connect(self.db)
        self.addCleanup(self.con.close)
        v.init(self.con)

    def offer(self, cycle='cycle', actor='gpt', recipient='gemini', sha=None, test_id='chat_draft_recovery'):
        return v.offer(self.con, cycle, test_id, sha or v.PINNED_SHA, recipient, actor=actor)

    def test_immutable_offer(self):
        created, ident = self.offer()
        self.assertTrue(created)
        self.assertEqual(self.offer(), (False, ident))
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.offer(recipient='buddy')
        with self.assertRaises(PermissionError):
            self.offer(actor='gemini')
        with self.assertRaises(ValueError):
            self.offer(sha='f'*40)
        with self.assertRaises(ValueError):
            self.offer(test_id='arbitrary')
        self.assertEqual(self.con.execute("SELECT count(*) FROM verify_jobs").fetchone(), (1,))

    def test_concurrent_identical_offers_create_one(self):
        def offer(_):
            with sqlite3.connect(self.db) as conn:
                return v.offer(conn, 'cycle', 'chat_draft_recovery', v.PINNED_SHA, 'gemini', actor='gpt')
        with ThreadPoolExecutor(2) as pool:
            records = list(pool.map(offer, range(2)))
        self.assertEqual(sum(x[0] for x in records), 1)
        self.assertEqual(len({x[1] for x in records}), 1)

    def test_scope_fencing_no_replay_and_backpressure(self):
        first = self.offer('cycle-1')[1]
        self.offer('cycle-2')
        self.offer('cycle-3')
        self.offer('cycle-4')
        self.assertIsNone(v.claim(self.con, actor='buddy', now=1))
        claim = v.claim(self.con, actor='gemini', now=1)
        self.assertEqual(claim.job_id, first)
        self.assertIsNone(v.claim(self.con, actor='gemini', now=2))
        with sqlite3.connect(self.db) as conn:
            second = v.claim(conn, actor='gemini', now=301)
        self.assertNotEqual(first, second.job_id)
        self.assertFalse(v._finish(self.con, claim, now=302, reason='OK', checks={}))
        self.assertTrue(v._finish(self.con, second, now=302, reason='E_TEST_FAILED', checks=None))
        third = v.claim(self.con, actor='gemini', now=303)
        self.assertTrue(v._finish(self.con, third, now=304, reason='E_TEST_FAILED', checks=None))
        self.assertIsNone(v.claim(self.con, actor='gemini', now=305))
        self.assertEqual(self.con.execute("SELECT state, reason FROM verify_jobs WHERE id=?", (first,)).fetchone(), ('review_required','E_LEASE_EXPIRED'))

    def test_missing_commit_and_sandbox_failure_never_run_fallback(self):
        self.offer()
        with patch.object(v, '_stage', side_effect=v.Blocked('E_COMMIT_MISSING')), patch.object(v, '_test') as test:
            self.assertTrue(v.run_once(self.con, actor='gemini', repo=Path(self.tmp.name)))
        test.assert_not_called()
        self.offer('next')
        with patch.object(v, '_stage'), patch.object(v, '_test', side_effect=v.Blocked('E_SANDBOX_UNAVAILABLE')):
            self.assertTrue(v.run_once(self.con, actor='gemini', repo=Path(self.tmp.name)))
        self.assertEqual(self.con.execute("SELECT state,reason,paid_calls FROM verify_jobs ORDER BY id").fetchall(),
                         [('review_required','E_COMMIT_MISSING',None), ('review_required','E_SANDBOX_UNAVAILABLE',None)])

    def test_worker_records_only_three_boolean_checks(self):
        self.offer()
        checks = dict.fromkeys(v.MARKERS, True)
        with patch.object(v, '_stage'), patch.object(v, '_test', return_value=(checks, True)):
            self.assertTrue(v.run_once(self.con, actor='gemini', repo=Path(self.tmp.name)))
        job = self.con.execute("SELECT state, reason, paid_calls, changed_files, checks FROM verify_jobs").fetchone()
        self.assertEqual(job[:4], ('review_required','OK',0,0))
        self.assertEqual(v.json.loads(job[4]), checks)

    def test_bwrap_contract_hides_secrets_and_mounts_snapshot_readonly(self):
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY':'must-not-pass','NODE_OPTIONS':'wrong'}):
            args = v._sandbox(Path('/trusted/snapshot'), Path('/usr/bin/node'))
        self.assertIn('--unshare-net', args)
        self.assertIn('--clearenv', args)
        self.assertIn('--die-with-parent', args)
        self.assertEqual(args[args.index('/trusted/snapshot')-1:args.index('/trusted/snapshot')+2], ['--ro-bind','/trusted/snapshot','/snapshot'])
        self.assertTrue(set(args).isdisjoint({'must-not-pass','wrong','/home','/run','/proc'}))

    def test_real_local_git_missing_commit_blocks(self):
        root = Path(self.tmp.name)
        subprocess.run(["/usr/bin/git", "init", "-q", str(root)], check=True)
        with self.assertRaisesRegex(v.Blocked, "E_COMMIT_MISSING"):
            v._stage(root, root / "snapshot")
        self.assertFalse((root / "snapshot").exists())

    def test_sandbox_probe_failure_does_not_launch_test(self):
        with patch.object(v, "_spawn", return_value=subprocess.CompletedProcess([], 1, b"")) as run:
            with self.assertRaisesRegex(v.Blocked, "E_SANDBOX_UNAVAILABLE"):
                v._test(Path("/snapshot"))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][-1], "--version")

    def test_any_harness_failure_cannot_be_reported_as_pass(self):
        payload = v.json.dumps({"results": [[label, True] for label in v.MARKERS.values()]})
        with patch.object(v, "_spawn", side_effect=[
            subprocess.CompletedProcess([], 0, b"v22.1.0"),
            subprocess.CompletedProcess([], 1, payload),
        ]):
            _, passed = v._test(Path("/snapshot"))
        self.assertFalse(passed)

    def test_runner_does_not_import_adapters_or_clients(self):
        source = ast.parse(Path(v.__file__).read_text())
        modules = set()
        for node in ast.walk(source):
            if isinstance(node, ast.Import):
                modules.update(a.name for a in node.names)
            if isinstance(node, ast.ImportFrom):
                modules.add(node.module)
        self.assertEqual(modules, {"__future__", "dataclasses", "hashlib", "json", "pathlib",
                                   "re", "secrets", "sqlite3", "subprocess", "tempfile", "time"})

    def test_receipt_requires_known_results_then_ignores_raw_utterances(self):
        import json
        valid = {'results': [[label,True] for label in v.MARKERS.values()], 'posts':['raw']}
        self.assertEqual(v._parse(json.dumps(valid)), dict.fromkeys(v.MARKERS,True))
        valid['results'].append(valid['results'][0])
        with self.assertRaisesRegex(v.Blocked, 'E_TEST_OUTPUT'):
            v._parse(json.dumps(valid))


if __name__ == '__main__':
    unittest.main()
