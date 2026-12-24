"""Counts for workflow stages and evidence-backed test attempts."""


from collections.abc import Mapping


def summarize(events):
    stages = {}
    seen = set()
    test_attempts = 0
    test_passes = 0
    for event in events:
        if not isinstance(event, Mapping):
            continue
        stage = event.get("stage")
        evidence_id = event.get("evidence_id")
        if not isinstance(stage, str) or not isinstance(evidence_id, str):
            continue
        stage, evidence_id = stage.strip(), evidence_id.strip()
        if not stage or not evidence_id or evidence_id in seen:
            continue
        seen.add(evidence_id)
        stages[stage] = stages.get(stage, 0) + 1
        if stage == "test" and event.get("status") in ("passed", "failed"):
            test_attempts += 1
            if event["status"] == "passed":
                test_passes += 1
    return {"stages": stages, "test_attempts": test_attempts, "test_passes": test_passes}


def summarize_with_rate(events):
    """Return counts and the fraction of verified test attempts that passed."""
    summary = summarize(events)
    passed = summary["test_passes"]
    attempts = summary["test_attempts"]
    summary["test_success_rate"] = None if attempts == 0 else passed / attempts
    return summary
