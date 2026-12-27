"""H300-101: read-only CI evidence for the exact draft PR head.

Only the trusted host may supply an authenticated, fully paginated GitHub
Actions snapshot. Model-produced receipts are not trusted. No I/O or
publication permission is granted here.
"""
import re
from collections.abc import Mapping

SHA = re.compile(r"[a-f0-9]{40}\Z")
REPOSITORY_ID = 1483228909
REQUIRED_WORKFLOWS = (440649209, 445199399)


def _positive(value):
    return type(value) is int and value > 0


def assess_ci(expected_head, observed_head, runs, *, snapshot_complete=False,
              source_verified=False):
    """Require the latest attempt of every pinned workflow for this exact head.

    A passing result is CI evidence only, not independent review or deployment
    approval. Uncertain, missing, skipped, cancelled and superseded runs block.
    """
    if not isinstance(expected_head, str) or not SHA.fullmatch(expected_head):
        raise ValueError("invalid_expected_head")
    result = {"head_sha": expected_head, "publication_authorized": False,
              "independent_review_confirmed": False}
    if observed_head != expected_head:
        return {**result, "state": "head_changed"}
    if snapshot_complete is not True or source_verified is not True:
        return {**result, "state": "unverified_snapshot"}
    latest = {}
    run_workflows = {}
    for row in runs:
        if not isinstance(row, Mapping):
            return {**result, "state": "invalid_snapshot"}
        if row.get("head_sha") != expected_head:
            continue
        workflow = row.get("workflow_id")
        if workflow not in REQUIRED_WORKFLOWS:
            continue
        if (type(workflow) is not int
                or type(row.get("repository_id")) is not int
                or row.get("repository_id") != REPOSITORY_ID
                or row.get("event") != "pull_request"
                or not all(_positive(row.get(k)) for k in ("id", "run_number", "run_attempt"))):
            return {**result, "state": "invalid_snapshot"}
        # A run ID is tied to one workflow, including its rerun attempts.
        if run_workflows.setdefault(row["id"], workflow) != workflow:
            return {**result, "state": "invalid_snapshot"}
        rank = (row["run_number"], row["run_attempt"])
        receipt = (row["id"], row.get("status"), row.get("conclusion"))
        prior = latest.get(workflow)
        if prior is None or rank > prior[0]:
            latest[workflow] = (rank, receipt)
        elif rank == prior[0] and receipt != prior[1]:
            return {**result, "state": "conflicting_evidence"}
    checks = {}
    for workflow in REQUIRED_WORKFLOWS:
        if workflow not in latest:
            checks[str(workflow)] = "missing"
        else:
            _, (_, status, conclusion) = latest[workflow]
            checks[str(workflow)] = ("passed" if status == "completed" and conclusion == "success"
                                     else "blocked" if status == "completed" else "pending")
    return {**result, "state": "passed" if all(v == "passed" for v in checks.values())
            else "blocked", "checks": checks}
