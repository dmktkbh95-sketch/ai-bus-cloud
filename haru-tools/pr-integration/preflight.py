"""Read-only HARU pull request dependency and merge preflight.

Reports blockers; it never edits branches, reviews, or pull requests. GitHub
authentication is read from GH_TOKEN and is never printed. A green result is
only a mechanical preflight; an independent reviewer must inspect security and
deployment conditions independently.
"""

import argparse
from collections import defaultdict
from itertools import combinations
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
REQUIRED_WORKFLOWS = ("AI-BUS offline CI", "HARU integration regression")


def graph(prs):
    """Return immediate parent PR edges and roots for one repository."""
    heads = {p["head"]["ref"]: p["number"] for p in prs
             if p["head"]["repo"]["full_name"] == p["base"]["repo"]["full_name"]}
    edges = sorted((heads[p["base"]["ref"]], p["number"]) for p in prs
                   if p["base"]["ref"] in heads and heads[p["base"]["ref"]] != p["number"])
    roots = sorted((p["number"], p["base"]["ref"]) for p in prs
                   if p["base"]["ref"] not in heads)
    return {"edges": edges, "roots": roots}


def overlaps(files_by_pr, edges):
    """Index shared paths once; exclude only proven ancestor/descendant pairs."""
    children = defaultdict(set)
    for parent, child in edges:
        children[parent].add(child)
    descendants = {}
    for root in files_by_pr:
        seen, pending = set(), list(children[root])
        while pending:
            node = pending.pop()
            if node == root:
                raise ValueError("cyclic_pr_dependency")
            if node not in seen:
                seen.add(node)
                pending.extend(children[node] - seen)
        descendants[root] = seen

    by_path = defaultdict(set)
    for number, paths in files_by_pr.items():
        for path in paths:
            by_path[path].add(number)
    shared = defaultdict(list)
    for path, numbers in by_path.items():
        for left, right in combinations(sorted(numbers), 2):
            if right not in descendants[left] and left not in descendants[right]:
                shared[left, right].append(path)
    return [{"prs": list(pair), "files": sorted(paths)}
            for pair, paths in sorted(shared.items())]


def latest_workflow_success(runs):
    """Only a uniquely identifiable latest run/attempt may satisfy CI."""
    if not runs:
        return False
    order_keys = ("workflow_id", "run_number", "run_attempt")
    if any(type(run.get(key)) is not int or run[key] < 1
           for run in runs for key in order_keys):
        return False
    if len({run["workflow_id"] for run in runs}) != 1:
        return False
    order = [(run["run_number"], run["run_attempt"]) for run in runs]
    latest = max(order)
    if order.count(latest) != 1:
        return False
    run = runs[order.index(latest)]
    return run.get("status") == "completed" and run.get("conclusion") == "success"


def candidate_workflow(run, pr, head_sha):
    """Require a PR workflow attached to the exact reviewed head and base."""
    return (run.get("head_sha") == head_sha and run.get("event") == "pull_request"
            and any(item.get("number") == pr["number"]
                    and (item.get("head") or {}).get("sha") == head_sha
                    and (item.get("base") or {}).get("sha") == pr["base"]["sha"]
                    and (item.get("base") or {}).get("ref") == pr["base"]["ref"]
                    for item in run.get("pull_requests") or ()))


def final_snapshot_blockers(original, current, head_sha, base_sha, target):
    problems = []
    if current["head"]["sha"] != head_sha:
        problems.append("head_changed_during_preflight")
    if current["base"]["sha"] != base_sha or current["base"]["ref"] != target:
        problems.append("base_changed_during_preflight")
    if any(current.get(field) != original.get(field)
           for field in ("state", "draft", "mergeable", "mergeable_state")):
        problems.append("merge_state_changed_during_preflight")
    return problems


def blockers(pr, head_sha, workflows, threads, reviews, required_workflows, *, trusted_reviewers=()):
    """Fail closed on unknown mergeability, missing exact SHA CI and reviews."""
    problems = []
    if pr["head"]["sha"] != head_sha:
        problems.append("head_changed")
    if pr.get("draft"):
        problems.append("draft")
    if pr.get("mergeable") is not True:
        problems.append("mergeability_not_verified")
    if pr.get("state") != "open":
        problems.append("not_open")
    if not required_workflows:
        problems.append("required_workflows_missing")
    for name in required_workflows:
        matching = [w for w in workflows if w.get("name") == name
                    and candidate_workflow(w, pr, head_sha)]
        if not latest_workflow_success(matching):
            problems.append("workflow_not_green:" + name)
    if any(not t.get("isResolved") for t in threads):
        problems.append("unresolved_review_thread")
    def identity(actor):
        login = (actor or {}).get("login")
        return login.strip().casefold() if isinstance(login, str) else ""

    author = identity(pr.get("user"))
    trusted = {login.strip().casefold() for login in trusted_reviewers if login.strip()}
    exact_approvals = {}
    for review in reviews:
        reviewer = identity(review.get("author"))
        if (author and reviewer and reviewer in trusted and reviewer != author and review.get("state") == "APPROVED"
                and (review.get("commit") or {}).get("oid") == head_sha):
            submitted = review.get("submittedAt")
            if isinstance(submitted, str) and submitted:
                exact_approvals[reviewer] = max(exact_approvals.get(reviewer, ""), submitted)
            else:
                exact_approvals.setdefault(reviewer, "")
    if not exact_approvals:
        problems.append("independent_review_missing_at_head")
    for review in reviews:
        if review.get("state") != "CHANGES_REQUESTED":
            continue
        reviewer = identity(review.get("author"))
        after = exact_approvals.get(reviewer)
        before = review.get("submittedAt")
        # Do not infer that a different reviewer or an equal/unknown time cleared a request.
        if not after or not isinstance(before, str) or not before or after <= before:
            problems.append("independent_changes_requested")
            break
    return sorted(set(problems))


class GitHub:
    def __init__(self, token, repo):
        if not token or not repo or "/" not in repo:
            raise ValueError("GH_TOKEN and owner/repository are required")
        self.token, self.repo = token, repo

    def get(self, route):
        if not route.startswith("/") or route.startswith("//"):
            raise ValueError("GitHub API path required")
        req = urllib.request.Request(API + route, headers={
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    def post_graphql(self, query, variables):
        req = urllib.request.Request(API + "/graphql", data=json.dumps({
            "query": query, "variables": variables}).encode(), headers={
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
        })
        with urllib.request.urlopen(req, timeout=15) as response:
            result = json.load(response)
        if result.get("errors"):
            raise ValueError("GraphQL review read failed")
        return result["data"]["repository"]["pullRequest"]

    def pages(self, route, key=None):
        items = []
        for page in range(1, 21):
            joiner = "&" if "?" in route else "?"
            response = self.get(route + joiner + "per_page=100&page=" + str(page))
            batch = response[key] if key else response
            items.extend(batch)
            if len(batch) < 100:
                return items
        raise ValueError("Pagination exceeded 2000 items; incomplete result refused")

    def review_state(self, number):
        owner, repo = self.repo.split("/", 1)
        query = """query($owner:String!,$repo:String!,$number:Int!,$after:String){
          repository(owner:$owner,name:$repo){pullRequest(number:$number){
            reviewThreads(first:100,after:$after){nodes{isResolved isOutdated}
              pageInfo{hasNextPage endCursor}}
            reviews(first:100){nodes{state submittedAt author{login} commit{oid}}
              pageInfo{hasNextPage}}
          }}}
        """
        threads, reviews, cursor = [], [], None
        for _ in range(20):
            item = self.post_graphql(query, {"owner": owner, "repo": repo,
                                             "number": number, "after": cursor})
            t = item["reviewThreads"]
            threads.extend(t["nodes"])
            reviews = item["reviews"]["nodes"]
            if item["reviews"]["pageInfo"]["hasNextPage"]:
                raise ValueError("More than 100 reviews; incomplete result refused")
            if not t["pageInfo"]["hasNextPage"]:
                return threads, reviews
            cursor = t["pageInfo"]["endCursor"]
        raise ValueError("More than 2000 review threads; incomplete result refused")

    def changed_files(self, number):
        rows = self.pages("/repos/" + self.repo + "/pulls/" + str(number) + "/files")
        paths = set()
        for item in rows:
            paths.add(item["filename"])
            previous = item.get("previous_filename")
            if item.get("status") == "renamed" and not previous:
                raise ValueError("missing_rename_source")
            if previous is not None:
                paths.add(previous)
        if any(not isinstance(path, str) or not path for path in paths):
            raise ValueError("invalid_changed_path")
        return sorted(paths)


def changed_files_batch(api, prs, *, workers=4):
    """Fetch read-only file inventories concurrently with a strict small bound.

    Every PR must return a complete listing; a failed request aborts the
    batch instead of silently omitting a possible conflict. No write calls.
    """
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError("invalid_inventory_workers")
    numbers = [p["number"] for p in prs]
    if (any(type(n) is not int or n <= 0 for n in numbers)
            or len(set(numbers)) != len(numbers)):
        raise ValueError("invalid_inventory_pr_numbers")
    def one(number):
        paths = api.changed_files(number)
        if not isinstance(paths, list) or any(
                not isinstance(path, str) or not path for path in paths):
            raise ValueError("invalid_inventory_result")
        return number, paths
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(one, numbers))


def preflight_inputs(api, base, number, expected_head, *, workers=4):
    """Read independent inventories concurrently; await every result or fail."""
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError("invalid_metadata_workers")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        prs = pool.submit(api.pages, base + "/pulls?state=open")
        pr = pool.submit(api.get, base + "/pulls/" + str(number))
        runs = pool.submit(api.pages, base + "/actions/runs?head_sha=" + expected_head,
                           "workflow_runs")
        review = pool.submit(api.review_state, number)
        return prs.result(), pr.result(), runs.result(), *review.result()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="dmktkbh95-sketch/ai-bus-cloud")
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--expected-head", required=True, help="Exact reviewed SHA")
    parser.add_argument("--expected-base", required=True, help="Exact SHA of the reviewed base")
    parser.add_argument("--trusted-reviewer", action="append", required=True,
                        help="GitHub login from operator-approved reviewer policy")
    parser.add_argument("--required-workflow", action="append", default=[])
    parser.add_argument("--inventory-workers", type=int, choices=(1, 2, 3, 4), default=4,
                        help="Bounded concurrent read-only PR file inventory requests")
    args = parser.parse_args(argv)
    if any(not login.strip() for login in args.trusted_reviewer):
        parser.error("trusted reviewer logins must not be blank")
    try:
        api = GitHub(os.environ.get("GH_TOKEN"), args.repo)
        base = "/repos/" + urllib.parse.quote(args.repo, safe="/")
        metadata_started = time.monotonic()
        prs, pr, runs, threads, reviews = preflight_inputs(
            api, base, args.pr, args.expected_head, workers=args.inventory_workers)
        metadata_ms = round((time.monotonic() - metadata_started) * 1000)
        problems = blockers(pr, args.expected_head, runs, threads, reviews,
                            (*REQUIRED_WORKFLOWS, *args.required_workflow),
                            trusted_reviewers=args.trusted_reviewer)
        if pr["base"]["ref"] != "haru/staging":
            problems.append("target_is_not_staging")
        if pr["base"]["sha"] != args.expected_base:
            problems.append("base_changed")
        graph_result = graph(prs)
        inventory_started = time.monotonic()
        files = changed_files_batch(api, prs, workers=args.inventory_workers)
        inventory_ms = round((time.monotonic() - inventory_started) * 1000)
        conflicts = overlaps(files, graph_result["edges"])
        final_pr = api.get(base + "/pulls/" + str(args.pr))
        problems.extend(final_snapshot_blockers(
            pr, final_pr, args.expected_head, args.expected_base, "haru/staging"))
        result = {"repo": args.repo, "pr": args.pr, "head": pr["head"]["sha"],
                  "open_count": len(prs), "draft_count": sum(bool(p["draft"]) for p in prs),
                  "dependency_graph": graph_result,
                  "inventory_workers": args.inventory_workers,
                  "inventory_elapsed_ms": inventory_ms,
                  "metadata_elapsed_ms": metadata_ms,
                  "file_overlaps": [{"prs": c["prs"], "file_count": len(c["files"]),
                                     "first_files": c["files"][:12]} for c in conflicts],
                  "blockers": problems,
                  "mechanical_preflight": "blocked" if problems else "passed"}
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 2 if problems else 0
    except (ValueError, KeyError, TypeError, urllib.error.URLError) as error:
        print(json.dumps({"mechanical_preflight": "unknown", "error_type":
                          type(error).__name__}, sort_keys=True))
        return 3


if __name__ == "__main__":
    sys.exit(main())
