"""Counts for workflow stages and unambiguous evidence-backed test attempts."""

from collections.abc import Mapping


def summarize(events):
    # A receipt can establish one stage, and a completed test needs a single
    # consistent outcome. Conflicting evidence is not counted as success or
    # failure: it is not a verified attempt. Identical repeats are harmless.
    observed = {}
    for event in events:
        if not isinstance(event, Mapping):
            continue
        stage = event.get("stage")
        evidence_id = event.get("evidence_id")
        if not isinstance(stage, str) or not isinstance(evidence_id, str):
            continue
        stage, evidence_id = stage.strip(), evidence_id.strip()
        if not stage or not evidence_id:
            continue
        status = event.get("status")
        outcome = status if stage == "test" and isinstance(status, str) and status in ("passed", "failed") else None
        observed.setdefault(evidence_id, set()).add((stage, outcome))

    stages = {}
    test_attempts = 0
    test_passes = 0
    for receipts in observed.values():
        stage_names = {stage for stage, _ in receipts}
        if len(stage_names) != 1:
            continue
        stage = next(iter(stage_names))
        stages[stage] = stages.get(stage, 0) + 1
        if stage == "test" and len(receipts) == 1:
            _, outcome = next(iter(receipts))
            if outcome is not None:
                test_attempts += 1
                if outcome == "passed":
                    test_passes += 1
    return {"stages": stages, "test_attempts": test_attempts, "test_passes": test_passes}


def summarize_with_rate(events):
    """Return counts and the fraction of unambiguous test attempts that passed."""
    summary = summarize(events)
    passed = summary["test_passes"]
    attempts = summary["test_attempts"]
    summary["test_success_rate"] = None if attempts == 0 else passed / attempts
    return summary
