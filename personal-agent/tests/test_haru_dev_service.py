import json
import datetime as dt
import hashlib
import io
import os
import shlex
import string
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from budget_ledger import Ledger, LIMITS, periods
from budgeted_model_patch import BudgetedModelPatch
from durable_task_queue import DurableQueue
from haru_dev_service import DevelopmentService, LocalScheduler, main
from haru_dev_github import GitHubInstallation, REPOSITORY_ID


class IndependentServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "model-calls.db"
        self.queue = DurableQueue(self.root / "tasks.db")
        self.source = {"personal-agent/server/sample.py": "old code"}
        self.task = {"id": "task-1", "state": "candidate", "paths": list(self.source),
                     "tests": ["test_sample.py"]}
        self.requests = []

    def model(self, name, messages, *options):
        self.requests.append((name, messages))
        if name == "review-model":
            return '{"approved":true}'
        return json.dumps(dict.fromkeys(self.source, "new code"))

    def scheduler(self):
        return LocalScheduler(self.path, ["code-model"], "review-model", transport=self.model)

    def test_systemd_start_command_reaches_worker_initialization(self):
        unit = Path(__file__).resolve().parents[1] / "deploy" / "haru-dev.service"
        logical_lines = unit.read_text().replace(chr(92) + "\n", " ").splitlines()
        command = next(line.removeprefix("ExecStart=") for line in logical_lines
                       if line.startswith("ExecStart="))
        expanded = string.Template(command).substitute(
            HARU_AUTHOR_MODEL="author-model", HARU_REVIEW_MODEL="review-model",
            HARU_GITHUB_APP_ID="123", HARU_GITHUB_INSTALLATION_ID="456",
        ).replace("%d", "/run/credentials/haru-dev.service")
        argv = shlex.split(expanded)

        class ReachedInitialization(Exception):
            pass

        # Stop immediately after parsing, before credential or filesystem access.
        with (patch.object(sys, "argv", argv[2:]),
              patch("haru_dev_service.os.umask", side_effect=ReachedInitialization)):
            with self.assertRaises(ReachedInitialization):
                main()

    def test_compact_symbol_hints_are_scoped_and_cache_is_content_bound(self):
        from author_symbol_index import symbols, task_hints
        symbols.cache_clear()
        first = "def calculate():\n    return 1\n"
        second = "\n" + first
        source = {"a.py": first, "b.json": first, "c.py": None}
        task = {"title": "Modify calculate"}
        self.assertEqual(task_hints(task, source),
                         [{"path": "a.py", "symbol": "calculate", "start": 1, "end": 2}])
        task_hints(task, source)
        self.assertEqual(symbols.cache_info().hits, 1)
        self.assertEqual(task_hints(task, {"a.py": second})[0]["start"], 2)
        self.assertEqual(task_hints(task, {"a.py": "def broken("}), [])
        self.assertEqual(task_hints({"title": "other"}, source), [])
        symbols.cache_clear()

    def test_ast_fallback_preserves_approved_source_and_single_dispatch(self):
        path = next(iter(self.source))
        source = {path: "def calculate():\n    return 1\n"}
        task = {**self.task, "title": "Modify calculate"}
        seen = []
        def transport(model, messages, schema, *args):
            seen.append(json.loads(messages[-1]["content"]))
            return json.dumps({path: [{"search": "return 1", "replace": "return 2"}]})
        scheduler = LocalScheduler(self.path, ["code-model"], "review-model", transport=transport)
        scheduler.compact_edits = True
        with patch.dict(os.environ, {"HARU_AUTHOR_SOURCE_INDEX": "1"}), patch(
                "author_source_index.source_index", side_effect=ImportError("synthetic")):
            result = BudgetedModelPatch(scheduler, None)(task, source)
        self.assertEqual(seen[0]["symbol_hints"],
                         [{"path": path, "symbol": "calculate", "start": 1, "end": 2}])
        self.assertEqual(seen[0]["source"], source)
        self.assertEqual(result.files[path], source[path].replace("return 1", "return 2"))
        self.assertEqual(len(seen), 1)

    def test_compact_author_keeps_reservation_and_reconstructs_exact_source(self):
        path = next(iter(self.source))
        source = {path: "x = 1\ny = 2\n"}
        calls = []
        def transport(model, messages, schema, *args):
            calls.append(json.loads(messages[-1]["content"]))
            self.assertEqual(schema["properties"][path]["type"], "array")
            return json.dumps({path: [{"search": "x = 1", "replace": "x = 3"}]})
        scheduler = LocalScheduler(self.path, ["code-model"], "review-model", transport=transport)
        scheduler.compact_edits = True
        patcher = BudgetedModelPatch(scheduler, None)
        result = patcher(self.task, source)
        self.assertEqual(result.files[path], "x = 3\ny = 2\n")
        self.assertEqual(calls[0]["edit_format"], "search_replace")
        self.assertEqual(result.evidence["reserved_krw"], 0)
        with self.assertRaisesRegex(ValueError, "free_quota_not_reserved"):
            patcher(self.task, source)
        self.assertEqual(len(calls), 1)

    def test_optional_structure_hints_are_dropped_before_exceeding_budget(self):
        path = next(iter(self.source))
        source = {path: "x = 1\n" + "# padding\n" * 800}
        seen = []
        def transport(model, messages, schema, *args):
            seen.append(json.loads(messages[-1]["content"]))
            return json.dumps({path: [{"search": "x = 1", "replace": "x = 3"}]})
        scheduler = LocalScheduler(self.path, ["code-model"], "review-model", transport=transport)
        scheduler.compact_edits = True
        with patch.dict(os.environ, {"HARU_AUTHOR_SOURCE_INDEX": "1"}), patch(
                "author_source_index.source_index",
                return_value={path: {"symbols": [{"first": 1, "last": 2}] * 128, "function_count": 128}}):
            result = BudgetedModelPatch(scheduler, None)(self.task, source)
        self.assertNotIn("structure_hints", seen[0])
        self.assertEqual(seen[0]["source"], source)
        self.assertEqual(result.files[path], source[path].replace("x = 1", "x = 3", 1))
        self.assertEqual(len(seen), 1)

    def test_small_optional_structure_hints_are_preserved(self):
        path = next(iter(self.source))
        source = {path: "x = 1\n"}
        seen = []
        def transport(model, messages, schema, *args):
            seen.append(json.loads(messages[-1]["content"]))
            return json.dumps({path: [{"search": "x = 1", "replace": "x = 2"}]})
        scheduler = LocalScheduler(self.path, ["code-model"], "review-model", transport=transport)
        scheduler.compact_edits = True
        hints = {path: {"symbols": [], "function_count": 0}}
        with patch.dict(os.environ, {"HARU_AUTHOR_SOURCE_INDEX": "1"}), patch(
                "author_source_index.source_index", return_value=hints):
            BudgetedModelPatch(scheduler, None)(self.task, source)
        self.assertEqual(seen[0]["structure_hints"], hints)

    def test_compact_ambiguous_or_invalid_edits_fail_closed(self):
        path = next(iter(self.source))
        source = {path: "x = 1\nx = 1\n"}
        replies = iter([
            {path: [{"search": "x = 1", "replace": "x = 2"}]},
            {path: [{"search": source[path], "replace": "def invalid("}]},
        ])
        scheduler = LocalScheduler(self.path, ["code-model"], "review-model",
                                   transport=lambda *_: json.dumps(next(replies)))
        scheduler.compact_edits = True
        for attempt in (1, 2):
            with self.assertRaisesRegex(ValueError, "compact_edit_rejected"):
                BudgetedModelPatch(scheduler, None)(self.task, source, attempt=attempt)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state FROM model_calls ORDER BY rowid").fetchall(),
                             [("rejected",), ("rejected",)])

    def test_local_author_dispatch_survives_restart_without_replay(self):
        result = BudgetedModelPatch(self.scheduler(), None)(self.task, self.source)
        self.assertEqual(result.files, dict.fromkeys(self.source, "new code"))
        self.assertEqual(result.evidence["reserved_krw"], 0)
        with self.assertRaisesRegex(ValueError, "free_quota_not_reserved"):
            BudgetedModelPatch(self.scheduler(), None)(self.task, self.source)
        self.assertEqual([name for name, _ in self.requests], ["code-model"])

    def test_independent_review_releases_next_tick_and_records_local_model(self):
        self.queue.admit([self.task], {"task-1"}, set())
        _, lease = self.queue.claim("author", 10)
        url = "https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/57"
        sha = "a" * 40
        receipt = {"status": "awaiting_review", "commit_sha": sha, "pr_url": url,
                   "branch": "haru/dev-task-1-1", "model": {"model": "code-model"}}
        self.assertTrue(self.queue.finish("task-1", "author", lease, 11, receipt))
        def remote(_):
            return {"headRefOid": sha, "headRefName": receipt["branch"], "url": url,
                    "isDraft": True, "state": "OPEN", "author": {"login": "bot"}}
        service = DevelopmentService(self.queue, self.scheduler(), self.root,
                                     pr_lookup=remote, diff_lookup=lambda *_: "approved diff")
        with patch("haru_dev_service.run_approved_code_task", return_value={"state": "idle"}) as dispatch:
            service.tick(self.root / "catalog.json", self.root / "approvals.json",
                         self.root / "work", self.root / "evidence")
        self.assertEqual(self.queue.completed_ids(), {"task-1"})
        self.assertEqual([name for name, _ in self.requests], ["review-model"])
        dispatch.assert_called_once()
        self.assertEqual(service.snapshot()["models"][0]["model"], "review-model")

    def test_two_dependent_tasks_finish_independent_review_after_restarts(self):
        catalog = self.root / "catalog.json"
        approval = self.root / "approval.json"
        second_path = "personal-agent/server/next_sample.py"
        tasks = [self.task, dict(self.task, id="task-2", paths=[second_path],
                                 depends_on=["task-1"])]
        catalog.write_text(json.dumps({"items": tasks}))
        approval.write_text(json.dumps({
            "catalog_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest(),
            "approved": [{"id": task["id"], "approved": True, "paths": task["paths"],
                          "tests": task["tests"]} for task in tasks],
        }))
        published = {}
        commits = iter(["a" * 40, "b" * 40])
        work = self.root / "work"
        evidence = self.root / "evidence"
        head = ""

        def fake_command(args, cwd=None, timeout=120):
            nonlocal head
            out = err = ""
            if args[:3] == ["git", "remote", "get-url"]:
                out = "https://github.com/dmktkbh95-sketch/ai-bus-cloud.git"
            elif args[:3] == ["git", "worktree", "add"]:
                Path(args[-2]).mkdir()
            elif args[0] == "bwrap" and args[-1] != "/usr/bin/true":
                err = "HARU_TESTS_EXECUTED=1\n"
            elif args[:2] == ["git", "ls-files"]:
                out = "\n".join(str(p.relative_to(cwd)) for p in cwd.rglob("*.py"))
            elif args[:2] == ["git", "commit"]:
                head = next(commits)
            elif args[:2] == ["git", "rev-parse"]:
                out = head
            elif args[:3] == ["gh", "pr", "create"]:
                number = str(57 + len(published))
                out = f"https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/{number}"
                published[number] = {"url": out, "headRefOid": head, "state": "OPEN",
                                     "isDraft": "--draft" in args, "author": {"login": "haru-app"},
                                     "headRefName": args[args.index("--head") + 1]}
            return subprocess.CompletedProcess(args, 0, out, err)

        def fake_model(name, messages, *options):
            self.requests.append((name, messages))
            if name == "review-model":
                return '{"approved":true}'
            inputs = json.loads(messages[-1]["content"])
            return json.dumps({path: f"# generated for {inputs['task']['id']}\n"
                               for path in inputs["source"]})

        def service():
            scheduler = LocalScheduler(self.path, ["code-model"], "review-model", transport=fake_model)
            return DevelopmentService(DurableQueue(self.queue.path), scheduler, self.root,
                                      pr_lookup=published.__getitem__, diff_lookup=lambda *_: "diff")

        with (patch("autonomous_code_runner.command", side_effect=fake_command),
              patch("autonomous_code_runner.sys.platform", "linux"),
              patch("autonomous_code_runner.shutil.which", return_value="/usr/bin/bwrap")):
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(service().tick(catalog, approval, work, evidence).get("task_id"), "task-1")
                self.assertEqual(self.queue.completed_ids(), set())
                self.assertEqual(self.queue.pending_review()[0], "task-1")
                self.assertEqual(service().tick(catalog, approval, work, evidence).get("task_id"), "task-2")
                self.assertEqual(self.queue.completed_ids(), {"task-1"})
                self.assertEqual(self.queue.pending_review()[0], "task-2")
                self.assertEqual(service().tick(catalog, approval, work, evidence),
                                 {"state": "idle", "idle_reason": "no_ready_work"})
                self.assertEqual(service().tick(catalog, approval, work, evidence),
                                 {"state": "idle", "idle_reason": "no_ready_work"})
        self.assertEqual(self.queue.completed_ids(), {"task-1", "task-2"})
        self.assertIsNone(self.queue.pending_review())
        self.assertEqual([m for m, _ in self.requests],
                         ["code-model", "review-model", "code-model", "review-model"])
        self.assertEqual(service().snapshot()["reviewed_by_model"], {"code-model": 2})
        self.assertEqual(service().snapshot()["throughput"],
                         {"reviewed_total": 2, "reviewed_last_hour": 2})
        with closing(sqlite3.connect(self.queue.path)) as db, db:
            db.execute("UPDATE development_completions SET reviewed_at=0")
        self.assertEqual(service().snapshot()["throughput"],
                         {"reviewed_total": 2, "reviewed_last_hour": 0})
        self.assertEqual(len(published), 2)
        with sqlite3.connect(self.queue.path) as db:
            events = db.execute("SELECT task_id,kind FROM events WHERE kind IN "
                                "('claimed','awaiting_review','independent_review') ORDER BY seq").fetchall()
        self.assertEqual(events, [(tid, kind) for tid in ("task-1", "task-2")
                                  for kind in ("claimed", "awaiting_review", "independent_review")])
        for task_id, number in (("task-1", "57"), ("task-2", "58")):
            saved = json.loads((evidence / f"{task_id}.json").read_text())
            self.assertEqual(saved["pr_url"], published[number]["url"])
            self.assertEqual(saved["tests"][0]["tests_run"], 1)
            self.assertEqual(saved["model"]["reserved_krw"], 0)

    def test_budget_snapshot_reads_existing_reservation_without_write(self):
        path = self.root / "budget.db"
        now = dt.datetime(2026, 12, 9, tzinfo=dt.timezone.utc)
        ledger = Ledger(path)
        for period in periods(now):
            ledger.seed(period, dict.fromkeys(LIMITS, 0), "fixture")
        ledger.reserve("other-worker", "openai", 250, now)
        expected = path.read_bytes()
        self.assertEqual(Ledger.read_status(path, now)["day_charged_or_reserved_krw"], 250)
        self.assertEqual(path.read_bytes(), expected)
        with self.assertRaises(sqlite3.OperationalError):
            Ledger.read_status(self.root / "absent.db", now)
        self.assertFalse((self.root / "absent.db").exists())

    def test_installation_credentials_are_scoped_and_reused_only_until_refresh(self):
        requests = []
        clock = [1_800_000_000]
        def exchange(request, timeout):
            requests.append(json.loads(request.data))
            expiry = dt.datetime.fromtimestamp(clock[0] + 3600, dt.timezone.utc).isoformat()
            return io.BytesIO(json.dumps({"token": "fixture", "expires_at": expiry}).encode())
        class Opener:
            open = staticmethod(exchange)
        auth = GitHubInstallation("123", "456", self.root / "unused",
                                  opener=Opener, clock=lambda: clock[0])
        signature = subprocess.CompletedProcess([], 0, b"signature", b"")
        with patch("haru_dev_github.subprocess.run", return_value=signature), patch.dict(os.environ):
            auth.authenticate()
            auth.authenticate()
            self.assertEqual(os.environ["GH_TOKEN"], "fixture")
            clock[0] += 3400
            auth.authenticate()
        self.assertEqual(requests, [{
            "repository_ids": [REPOSITORY_ID],
            "permissions": {"contents": "write", "pull_requests": "write"},
        }] * 2)

    def test_review_lookup_failure_defers_review_and_dispatches_disjoint_task(self):
        first = self.task
        second = dict(first, id="task-2", paths=["personal-agent/server/second.py"])
        self.queue.admit([first, second], {"task-1", "task-2"}, set())
        _, lease = self.queue.claim("author", 10)
        sha = "a" * 40
        self.queue.finish("task-1", "author", lease, 11, {
            "commit_sha": sha, "pr_url": "https://github.com/dmktkbh95-sketch/ai-bus-cloud/pull/81",
            "branch": "haru/dev-task-1-1", "model": {"model": "code-model"},
        })
        def unavailable(_):
            raise OSError("github unavailable")
        service = DevelopmentService(self.queue, self.scheduler(), self.root, pr_lookup=unavailable)
        def dispatch(queue, *_args, allow_unrelated_review, **_kwargs):
            return queue.claim("author", 100, require_review=True,
                               allow_unrelated_review=allow_unrelated_review)
        with patch("haru_dev_service.run_approved_code_task", side_effect=dispatch):
            self.assertEqual(service.tick(None, None, None, None), ("task-2", 1))
        self.assertIsNone(self.queue.pending_review(now=100))
        self.assertEqual(self.queue.pending_review()[0], "task-1")
        self.assertEqual(self.queue.completed_ids(), set())

    def test_free_rejected_output_can_be_retried_with_a_distinct_dispatch(self):
        replies = iter(["not json", json.dumps(self.source)])
        scheduler = LocalScheduler(self.path, ["code-model"], "review-model",
                                   transport=lambda *_: next(replies))
        patcher = BudgetedModelPatch(scheduler, None)
        with self.assertRaisesRegex(ValueError, "model_response_is_not_json"):
            patcher(self.task, self.source)
        result = patcher(self.task, self.source, attempt=2)
        self.assertEqual(result.evidence["call_id"], "haru-code:task-1:lease-2")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state FROM model_calls ORDER BY rowid").fetchall(),
                             [("rejected",), ("returned",)])

    def test_token_remains_scoped_during_refresh_for_background_review(self):
        key = self.root / "unused"
        installation = GitHubInstallation("123", "456", key, clock=lambda: 200)
        installation.token = "prior-app-token"
        installation.expires_at = 300
        def refresh(_):
            self.assertEqual(os.environ["GH_TOKEN"], "prior-app-token")
            installation.token = "refreshed-app-token"
            installation.expires_at = 3600
        with (patch.dict(os.environ, {"GH_TOKEN": "prior-app-token", "GITHUB_TOKEN": "other"}),
              patch.object(installation, "_mint", side_effect=refresh)):
            installation.authenticate()
            self.assertEqual(os.environ["GH_TOKEN"], "refreshed-app-token")
            self.assertNotIn("GITHUB_TOKEN", os.environ)

    def test_review_can_retry_a_returned_bad_verdict_but_never_replays_unknown_dispatch(self):
        calls = []
        def generate(model, messages, *options):
            calls.append(model)
            return '{"outcome": "invalid"}'
        scheduler = LocalScheduler(self.path, ["code-model"], "review-model", transport=generate)
        sha = "a" * 40
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "review_verdict_invalid"):
                scheduler.review(self.task, sha, "diff")
        with self.assertRaisesRegex(ValueError, "review_outputs_rejected"):
            scheduler.review(self.task, sha, "diff")
        self.assertEqual(calls, ["review-model", "review-model"])
        sha = "b" * 40
        self.assertTrue(scheduler.reserve_free("haru-review:task-1:" + sha,
                                               scheduler.select(self.task)))
        with self.assertRaisesRegex(ValueError, "review_dispatch_unreconciled"):
            scheduler.review(self.task, sha, "diff")
        self.assertEqual(len(calls), 2)
