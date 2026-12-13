"""Offline contract checks for read-only pull request preflight."""

import importlib.util
import pathlib
import threading
import unittest


spec = importlib.util.spec_from_file_location("preflight", pathlib.Path(__file__).with_name("preflight.py"))
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)


def run_context(number, head_sha, base="main"):
    return {"event": "pull_request", "pull_requests": [
        {"number": number, "head": {"sha": head_sha}, "base": {"sha": "base-sha", "ref": base}}]}


def pr(number, head, base="main", sha="sha", draft=False):
    repo = {"full_name": "dmktkbh95-sketch/ai-bus-cloud"}
    return {"number": number, "head": {"ref": head, "sha": sha, "repo": repo},
            "base": {"ref": base, "sha": "base-sha", "repo": repo}, "draft": draft,
            "mergeable": True, "state": "open", "user": {"login": "author"}}


class PreflightTest(unittest.TestCase):
    def test_batch_inventory_matches_serial_order_and_conflicts(self):
        class API:
            def changed_files(self, number):
                return ["shared.py"] if number != 3 else ["other.py"]
        prs = [pr(2, "two"), pr(1, "one"), pr(3, "three")]
        serial = preflight.changed_files_batch(API(), prs, workers=1)
        concurrent = preflight.changed_files_batch(API(), prs, workers=4)
        self.assertEqual(serial, concurrent)
        self.assertEqual(list(concurrent), [2, 1, 3])
        self.assertEqual(preflight.overlaps(concurrent, []),
                         [{"prs": [1, 2], "files": ["shared.py"]}])

    def test_batch_inventory_really_runs_four_independent_reads(self):
        barrier = threading.Barrier(4, timeout=10)
        class API:
            def changed_files(self, number):
                barrier.wait()
                return [str(number) + ".py"]
        self.assertEqual(len(preflight.changed_files_batch(
            API(), [pr(i, str(i)) for i in range(1, 9)], workers=4)), 8)

    def test_batch_inventory_fails_closed_on_missing_listing(self):
        class API:
            def changed_files(self, number):
                if number == 2:
                    raise ValueError("incomplete pagination")
                return []
        with self.assertRaisesRegex(ValueError, "incomplete pagination"):
            preflight.changed_files_batch(API(), [pr(1, "one"), pr(2, "two")])
        with self.assertRaises(ValueError):
            preflight.changed_files_batch(API(), [pr(1, "one")], workers=5)
        with self.assertRaises(ValueError):
            preflight.changed_files_batch(API(), [pr(1, "one"), pr(1, "other")])

    def test_inverted_path_index_matches_pairwise_reference(self):
        import random
        rng = random.Random(412)
        for _ in range(40):
            files = {n: [str(rng.randrange(8)) + ".py" for _ in range(5)]
                     for n in range(1, 14)}
            edges = [(a, b) for a in files for b in files if a < b and rng.random() < .08]
            reach = set(edges)
            while True:
                expanded = reach | {(a, c) for a, b in reach for d, c in reach if b == d}
                if expanded == reach:
                    break
                reach = expanded
            expected = []
            for left in files:
                for right in files:
                    if left >= right or (left, right) in reach or (right, left) in reach:
                        continue
                    shared = sorted(set(files[left]) & set(files[right]))
                    if shared:
                        expected.append({"prs": [left, right], "files": shared})
            self.assertEqual(preflight.overlaps(files, edges), expected)
        with self.assertRaisesRegex(ValueError, "cyclic"):
            preflight.overlaps({1: [], 2: []}, [(1, 2), (2, 1)])

    def test_rename_source_and_destination_both_reserved(self):
        api = preflight.GitHub("fixture-token", "owner/repo")
        api.pages = lambda route: [{"filename": "new.py", "status": "renamed",
                                    "previous_filename": "old.py"},
                                   {"filename": "modified.py", "status": "modified"}]
        self.assertEqual(api.changed_files(1), ["modified.py", "new.py", "old.py"])
        self.assertEqual(preflight.overlaps({1: api.changed_files(1), 2: ["old.py"]}, []),
                         [{"prs": [1, 2], "files": ["old.py"]}])
        api.pages = lambda route: [{"filename": "new.py", "status": "renamed"}]
        with self.assertRaisesRegex(ValueError, "missing_rename_source"):
            api.changed_files(1)

    def test_metadata_reads_overlap_and_preserve_results(self):
        barrier = threading.Barrier(4, timeout=10)
        class API:
            def pages(self, route, key=None):
                barrier.wait()
                return ["runs"] if key else ["prs"]
            def get(self, route):
                barrier.wait()
                return {"number": 5}
            def review_state(self, number):
                barrier.wait()
                return ["threads"], ["reviews"]
        self.assertEqual(preflight.preflight_inputs(API(), "/repos/fixture", 5, "a"*40),
                         (["prs"], {"number": 5}, ["runs"], ["threads"], ["reviews"]))

    def test_metadata_failure_does_not_omit_review(self):
        class API:
            def pages(self, route, key=None):
                return []
            def get(self, route):
                return {}
            def review_state(self, number):
                raise ValueError("review unavailable")
        with self.assertRaisesRegex(ValueError, "review unavailable"):
            preflight.preflight_inputs(API(), "/repos/fixture", 5, "a"*40)
        with self.assertRaises(ValueError):
            preflight.preflight_inputs(API(), "/repos/fixture", 5, "a"*40, workers=5)

    def test_branch_ancestry_and_independent_roots(self):
        found = preflight.graph([pr(35, "staging"), pr(36, "recover", "staging"),
                                 pr(37, "verify", "staging"), pr(41, "budget")])
        self.assertEqual(found["edges"], [(35, 36), (35, 37)])
        self.assertEqual(found["roots"], [(35, "main"), (41, "main")])

    def test_overlap_of_sibling_prs_is_reported(self):
        found = preflight.overlaps({35: ["app.py"], 36: ["app.py", "README"],
                                    37: ["app.py", "README"]}, [(35, 36), (35, 37)])
        self.assertEqual(found, [{"prs": [36, 37], "files": ["README", "app.py"]}])

    def test_exact_head_and_independent_review_required(self):
        item = pr(35, "staging", sha="abc")
        runs = [{**run_context(35, "abc"), "name": "HARU integration regression", "head_sha": "abc",
                 "status": "completed", "conclusion": "success", "workflow_id": 11,
                 "run_number": 1, "run_attempt": 1}]
        reviews = [{"state": "APPROVED", "author": {"login": "reviewer"},
                    "commit": {"oid": "abc"}}]
        self.assertEqual(preflight.blockers(item, "abc", runs, [], reviews,
                                             ["HARU integration regression"], trusted_reviewers=["reviewer"]), [])
        self.assertIn("head_changed", preflight.blockers(item, "older", runs, [], reviews,
                                                          ["HARU integration regression"]))
        self.assertIn("independent_review_missing_at_head",
                      preflight.blockers(item, "abc", runs, [], reviews[:0], []))

    def test_draft_review_and_failed_ci_block(self):
        item = pr(35, "staging", sha="abc", draft=True)
        item["mergeable"] = None
        problems = preflight.blockers(item, "abc", [{"name": "ci", "head_sha": "abc",
                                                     "status": "completed", "conclusion": "failure"}],
                                      [{"isResolved": False, "isOutdated": False}], [], ["ci"])
        self.assertEqual(problems, ["draft", "independent_review_missing_at_head",
                                    "mergeability_not_verified", "unresolved_review_thread",
                                    "workflow_not_green:ci"])

    def test_old_reviews_and_ci_do_not_approve_new_head(self):
        item = pr(35, "staging", sha="new")
        problems = preflight.blockers(item, "new", [{"name": "ci", "head_sha": "old",
                                                     "status": "completed", "conclusion": "success"}],
                                      [], [{"state": "APPROVED", "author": {"login": "reviewer"},
                                            "commit": {"oid": "old"}}], ["ci"])
        self.assertEqual(problems, ["independent_review_missing_at_head", "workflow_not_green:ci"])

    def test_informal_review_is_not_approval(self):
        item = pr(55, "staging", sha="new")
        reviews = [{"state": "COMMENTED", "author": {"login": "reviewer"},
                    "commit": {"oid": "new"}}]
        self.assertIn("independent_review_missing_at_head",
                      preflight.blockers(item, "new", [], [], reviews, []))

    def test_missing_or_self_reviewer_does_not_count(self):
        item = pr(55, "staging", sha="new")
        for author in ({}, None, {"login": ""}, {"login": "author"}):
            with self.subTest(author=author):
                reviews = [{"state": "APPROVED", "author": author,
                            "commit": {"oid": "new"}}]
                self.assertIn("independent_review_missing_at_head",
                              preflight.blockers(item, "new", [], [], reviews, []))

    def test_active_change_request_blocks_even_with_an_approval(self):
        item = pr(55, "staging", sha="new")
        reviews = [{"state": "APPROVED", "author": {"login": "reviewer"},
                    "commit": {"oid": "new"}},
                   {"state": "CHANGES_REQUESTED", "author": {"login": "other"},
                    "commit": {"oid": "old"}}]
        self.assertIn("independent_changes_requested",
                      preflight.blockers(item, "new", [], [], reviews, []))
        reviews[1]["state"] = "DISMISSED"
        self.assertEqual(preflight.blockers(item, "new", [], [], reviews, [], trusted_reviewers=["reviewer"]),
                         ["required_workflows_missing"])

    def test_newer_approval_supersedes_the_same_reviewers_change_request(self):
        item = pr(55, "staging", sha="new")
        reviews = [{"state": "APPROVED", "author": {"login": "reviewer"},
                    "commit": {"oid": "new"}, "submittedAt": "2026-12-09T00:30:10Z"},
                   {"state": "CHANGES_REQUESTED", "author": {"login": "reviewer"},
                    "commit": {"oid": "old"}, "submittedAt": "2026-12-09T00:30:00Z"}]
        self.assertEqual(preflight.blockers(item, "new", [], [], reviews, [], trusted_reviewers=["reviewer"]),
                         ["required_workflows_missing"])
        reviews[1]["submittedAt"] = reviews[0]["submittedAt"]
        self.assertIn("independent_changes_requested",
                      preflight.blockers(item, "new", [], [], reviews, []))

    def test_empty_ci_requirements_never_approve(self):
        item = pr(55, "staging", sha="new")
        self.assertIn("required_workflows_missing", preflight.blockers(item, "new", [], [], [], []))

    def test_latest_run_or_attempt_is_authoritative(self):
        item = pr(55, "staging", sha="new")
        old = {**run_context(55, "new"), "name": "ci", "head_sha": "new", "workflow_id": 11,
               "run_number": 7, "run_attempt": 1, "status": "completed", "conclusion": "success"}
        for newer in (dict(old, run_number=8, conclusion="failure"),
                      dict(old, run_attempt=2, status="queued", conclusion=None)):
            for runs in ([old, newer], [newer, old]):
                self.assertIn("workflow_not_green:ci",
                              preflight.blockers(item, "new", runs, [], [], ["ci"]))
            green = dict(newer, status="completed", conclusion="success")
            self.assertNotIn("workflow_not_green:ci",
                             preflight.blockers(item, "new", [green, old], [], [], ["ci"]))

    def test_duplicate_workflow_name_or_incomplete_order_is_blocked(self):
        item = pr(55, "staging", sha="new")
        old = {**run_context(55, "new"), "name": "ci", "head_sha": "new", "workflow_id": 11,
               "run_number": 7, "run_attempt": 1, "status": "completed", "conclusion": "success"}
        for duplicate in (dict(old, workflow_id=12), dict(old, run_attempt=None), dict(old)):
            self.assertIn("workflow_not_green:ci",
                          preflight.blockers(item, "new", [old, duplicate], [], [], ["ci"]))

    def test_success_on_push_or_another_pr_cannot_mask_failed_pr_ci(self):
        item = pr(55, "candidate", "haru/staging", sha="new")
        failed = {**run_context(55, "new", "haru/staging"), "name": "ci", "head_sha": "new",
                  "workflow_id": 11, "run_number": 7, "run_attempt": 1,
                  "status": "completed", "conclusion": "failure"}
        push = dict(failed, event="push", run_number=8, conclusion="success")
        other_pr = dict(failed, **run_context(56, "new"), run_number=9, conclusion="success")
        old_base = dict(failed, **run_context(55, "new", "main"), run_number=10, conclusion="success")
        self.assertIn("workflow_not_green:ci",
                      preflight.blockers(item, "new", [failed, push, other_pr, old_base], [], [], ["ci"]))
        item["base"]["sha"] = "new-base"
        self.assertIn("workflow_not_green:ci",
                      preflight.blockers(item, "new", [dict(failed, conclusion="success")],
                                         [], [], ["ci"]))

    def test_untrusted_approval_cannot_pass(self):
        item = pr(55, "candidate", "haru/staging", sha="new")
        reviews = [{"state": "APPROVED", "author": {"login": "outsider"},
                    "commit": {"oid": "new"}}]
        self.assertIn("independent_review_missing_at_head",
                      preflight.blockers(item, "new", [], [], reviews, [], trusted_reviewers=["reviewer"]))

    def test_blank_reviewer_policy_cannot_approve_deleted_author(self):
        item = pr(55, "candidate", "haru/staging", sha="new")
        reviews = [{"state": "APPROVED", "author": None, "commit": {"oid": "new"}}]
        self.assertIn("independent_review_missing_at_head",
                      preflight.blockers(item, "new", [], [], reviews, [], trusted_reviewers=["  "]))

    def test_fresh_snapshot_rechecks_state_and_target(self):
        item = pr(55, "candidate", "haru/staging", sha="new")
        changed = dict(item, draft=True, state="closed", mergeable=False)
        self.assertEqual(preflight.final_snapshot_blockers(item, changed, "new", "base-sha", "haru/staging"),
                         ["merge_state_changed_during_preflight"])
        retargeted = dict(item, base=dict(item["base"], ref="main"))
        self.assertEqual(preflight.final_snapshot_blockers(item, retargeted, "new", "base-sha", "haru/staging"),
                         ["base_changed_during_preflight"])

    def test_outdated_but_unresolved_thread_still_blocks(self):
        item = pr(35, "staging", sha="new")
        result = preflight.blockers(item, "new", [],
                                    [{"isResolved": False, "isOutdated": True}], [], [])
        self.assertIn("unresolved_review_thread", result)


class RiskTierPreflightTest(unittest.TestCase):
    DOC = "personal-agent/docs/UI-STRINGS-KO.md"
    CSS = "personal-agent/app/styles.css"

    def item(self, path=None):
        path = path or self.DOC
        item = pr(55, "candidate", "haru/staging", sha="b"*40)
        item["base"]["sha"] = "a"*40
        item["changed_files"] = 1
        old = ("blob", "100644", "c"*40)
        new = ("blob", "100644", "d"*40)
        row = {"filename": path, "status": "modified", "sha": new[2],
               "patch": "@@ -1 +1 @@\n-old\n+new", "additions": 1, "deletions": 1, "changes": 2}
        return item, [row], {path: old}, {path: new}

    def ci(self, item):
        return [{**run_context(item["number"], item["head"]["sha"], "haru/staging"),
                 "pull_requests": [{"number": item["number"], "head": {"sha": item["head"]["sha"]},
                                    "base": {"sha": item["base"]["sha"], "ref": "haru/staging"}}],
                 "name": "ci", "head_sha": item["head"]["sha"], "workflow_id": 11,
                 "run_number": 1, "run_attempt": 1, "status": "completed", "conclusion": "success"}]

    def test_low_risk_docs_pass_with_exact_ci_without_review(self):
        item, rows, before, after = self.item()
        risk = preflight.classify_change_rows(item, rows, before, after)
        self.assertEqual(risk["risk"], "low")
        self.assertEqual(preflight.blockers(item, item["head"]["sha"], self.ci(item),
                                            [], [], ["ci"], risk=risk), [])

    def test_missing_ci_and_unresolved_review_still_block_low(self):
        item, rows, before, after = self.item()
        risk = preflight.classify_change_rows(item, rows, before, after)
        self.assertEqual(preflight.blockers(item, item["head"]["sha"], [],
                                            [{"isResolved": False}], [], ["ci"], risk=risk),
                         ["unresolved_review_thread", "workflow_not_green:ci"])
        requested = [{"state": "CHANGES_REQUESTED", "author": {"login": "reviewer"},
                      "commit": {"oid": item["head"]["sha"]}}]
        self.assertIn("independent_changes_requested",
                      preflight.blockers(item, item["head"]["sha"], self.ci(item),
                                         [], requested, ["ci"], risk=risk))

    def test_risk_evidence_bound_to_exact_base_and_head(self):
        item, rows, before, after = self.item()
        risk = preflight.classify_change_rows(item, rows, before, after)
        item["base"]["sha"] = "e"*40
        self.assertIn("independent_review_missing_at_head",
                      preflight.blockers(item, item["head"]["sha"], self.ci(item),
                                         [], [], ["ci"], risk=risk))
        item["base"]["sha"] = "a"*40
        item["head"]["sha"] = "f"*40
        self.assertIn("independent_review_missing_at_head",
                      preflight.blockers(item, item["head"]["sha"], self.ci(item),
                                         [], [], ["ci"], risk=risk))

    def test_control_paths_and_unknown_paths_default_high(self):
        for path in ("personal-agent/server/budget_ledger.py",
                     "personal-agent/server/haru_dev_service.py",
                     "haru-tools/pr-integration/preflight.py", ".github/workflows/ci.yml",
                     "personal-agent/app/js/main.js", "personal-agent/package.json",
                     "personal-agent/tests/test_new.py", "unknown.md"):
            with self.subTest(path=path):
                item, rows, before, after = self.item(path)
                self.assertTrue(preflight.classify_change_rows(item, rows, before, after)
                                ["independent_review_required"])

    def test_mixed_or_incomplete_inventory_and_mode_changes_high(self):
        for change in ("missing", "extra", "symlink", "executable", "rename", "sha"):
            item, rows, before, after = self.item()
            if change == "missing":
                item["changed_files"] = 2
            elif change == "extra":
                after["secret.py"] = ("blob", "100644", "e"*40)
            elif change in ("symlink", "executable"):
                after[self.DOC] = ("blob", "120000" if change == "symlink" else "100755", "d"*40)
            elif change == "rename":
                rows[0]["previous_filename"] = "other.md"
            else:
                rows[0]["sha"] = "e"*40
            self.assertEqual(preflight.classify_change_rows(item, rows, before, after)["risk"], "high")

    def test_only_bounded_cosmetic_css_declarations_exempt(self):
        item, rows, before, after = self.item(self.CSS)
        rows[0]["patch"] = "@@ -1 +1 @@\n-  border-radius: 4px;\n+  border-radius: 8px;"
        self.assertEqual(preflight.classify_change_rows(item, rows, before, after)["risk"], "low")
        for patch in ("@@ -1 +1 @@\n-  border-radius: 4px;\n+  display: none;",
                      "@@ -1 +1 @@\n-  border-radius: 4px;\n+  background: url(https://example.com);",
                      "@@ -1 +1 @@\n-  border-radius: 4px;\n+++",
                      "@@ -1 +1 @@\n-  border-radius: 4px;\n+  border-radius: 8px;\n+  opacity: 0;"):
            rows[0]["patch"] = patch
            self.assertEqual(preflight.classify_change_rows(item, rows, before, after)["risk"], "high")
        rows[0]["patch"] = "@@ -1 +1 @@\n-  border-radius: 4px;\n+  border-radius: 8px;"
        rows[0]["additions"] = 2
        self.assertEqual(preflight.classify_change_rows(item, rows, before, after)["risk"], "high")

    def test_incomplete_patch_never_waives_review(self):
        for path in (self.DOC, self.CSS):
            for fault in ("short", "totals", "hunk", "missing", "bool", "garbage", "overlap"):
                with self.subTest(path=path, fault=fault):
                    item, rows, before, after = self.item(path)
                    row = rows[0]
                    row["patch"] = "@@ -1 +1 @@\n-font-weight: 400;\n+font-weight: 500;"
                    if fault == "short":
                        row.update(additions=2, changes=3)
                    elif fault == "totals":
                        row["changes"] = 3
                    elif fault == "hunk":
                        row["patch"] = row["patch"].replace("+1 @@", "+1,2 @@")
                    elif fault == "missing":
                        del row["deletions"]
                    elif fault == "bool":
                        row["additions"] = True
                    elif fault == "garbage":
                        row["patch"] += "\ninvalid"
                    else:
                        row["patch"] += "\n" + row["patch"]
                        row.update(additions=2, deletions=2, changes=4)
                    risk = preflight.classify_change_rows(item, rows, before, after)
                    self.assertIn("independent_review_missing_at_head",
                                  preflight.blockers(item, item["head"]["sha"], self.ci(item),
                                                     [], [], ["ci"], risk=risk))

    def test_complete_multi_hunk_and_new_doc(self):
        item, rows, before, after = self.item()
        rows[0].update(patch="@@ -1,2 +1,2 @@ context\n old\n-old\n+new\n@@ -8 +8 @@\n-last\n+updated",
                       additions=2, deletions=2, changes=4)
        self.assertEqual(preflight.classify_change_rows(item, rows, before, after)["risk"], "low")
        rows[0].update(status="added", patch="@@ -0,0 +1 @@\n+intro\n\\ No newline at end of file",
                       additions=1, deletions=0, changes=1)
        self.assertEqual(preflight.classify_change_rows(item, rows, {}, after)["risk"], "low")

    def test_staging_exemption_requires_both_current_checks(self):
        item, rows, before, after = self.item()
        risk = preflight.classify_change_rows(item, rows, before, after)
        required = preflight.REQUIRED_WORKFLOWS
        runs = [dict(self.ci(item)[0], name=name, workflow_id=i)
                for i, name in enumerate(required, 1)]

        def check(evidence):
            return preflight.blockers(item, item["head"]["sha"], evidence,
                                      [], [], required, risk=risk)

        self.assertEqual(check(runs), [])
        for index, name in enumerate(required):
            expected = "workflow_not_green:" + name
            with self.subTest(name=name):
                others = runs[:index] + runs[index + 1:]
                self.assertIn(expected, check(others))
                stale = self.ci(item)[0]
                stale["pull_requests"][0]["base"]["sha"] = "e"*40
                self.assertIn(expected, check(others + [dict(runs[index], pull_requests=stale["pull_requests"])]))
                self.assertIn(expected, check(runs + [dict(runs[index], run_attempt=2,
                                                           conclusion="failure")]))

    def test_nonstaging_never_gets_exemption(self):
        item, rows, before, after = self.item()
        item["base"]["ref"] = "main"
        self.assertEqual(preflight.classify_change_rows(item, rows, before, after)["risk"], "high")


if __name__ == "__main__":
    unittest.main()
