"""Bind a handoff acknowledgment to a specific task and revision."""


def handoff_receipt(task_id, version, accepted):
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("handoff_task_id_required")
    if type(version) is not int or version < 1:
        raise ValueError("handoff_version_invalid")
    if type(accepted) is not bool:
        raise ValueError("handoff_acknowledgment_invalid")
    return {"task_id": task_id, "version": version, "accepted": accepted}
