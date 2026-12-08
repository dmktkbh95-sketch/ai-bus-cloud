"""Print allowlisted, typed aggregates only; suppress unexpected output."""
import json
import sys

def validate(raw):
    obj = json.loads(raw)
    keys = {"probe_status", "pending", "running", "last_started_at",
            "last_completed_at", "time_status"}
    num = ("pending", "running", "last_started_at", "last_completed_at")
    if (
        not isinstance(obj, dict) or set(obj) != keys
        or obj["probe_status"] not in ("mailbox_counts", "unavailable")
        or obj["time_status"] not in ("not_checked", "not_recorded_in_mailbox_schema",
                                     "mailbox_submission_only", "no_verified_completion_time")
        or any(obj[k] is not None and (type(obj[k]) is not int or obj[k] < 0) for k in num)
        or obj["last_completed_at"] is not None
        or (obj["probe_status"] == "unavailable" and any(obj[k] is not None for k in num))
        or (obj["probe_status"] == "mailbox_counts" and any(obj[k] is None for k in num[:2]))
    ):
        raise ValueError
    return obj

if __name__ == "__main__":
    try:
        print(json.dumps(validate(sys.stdin.read(2049)), sort_keys=True))
    except (TypeError, ValueError):
        sys.exit("Invalid queue probe output")
