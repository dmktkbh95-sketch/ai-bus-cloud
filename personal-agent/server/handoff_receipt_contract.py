"""Bind a handoff acknowledgment to a specific task and revision."""


def _validate_identity(task_id, version):
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("handoff_task_id_required")
    if type(version) is not int or version < 1:
        raise ValueError("handoff_version_invalid")


def handoff_receipt(task_id, version, accepted):
    _validate_identity(task_id, version)
    if type(accepted) is not bool:
        raise ValueError("handoff_acknowledgment_invalid")
    return {"task_id": task_id, "version": version, "accepted": accepted}


def handoff_status(task_id, version, receipts):
    """UX-13-2. Read authenticated receipts from one caller-scoped snapshot.

    An acknowledgment proves receipt only. It grants no execution permission
    and does not establish completion. A newer revision invalidates this view.
    """
    _validate_identity(task_id, version)
    decisions = set()
    for row in receipts:
        if not isinstance(row, dict):
            return "unknown"
        try:
            receipt = handoff_receipt(row.get("task_id"), row.get("version"),
                                      row.get("accepted"))
        except ValueError:
            return "unknown"
        if receipt["task_id"] != task_id or receipt["version"] < version:
            continue
        if receipt["version"] > version:
            return "unknown"
        decisions.add(receipt["accepted"])
    if not decisions:
        return "pending"
    if len(decisions) != 1:
        return "unknown"
    return "acknowledged" if True in decisions else "declined"
