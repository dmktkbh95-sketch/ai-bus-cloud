"""Safely summarize explicitly supplied mailbox aggregates; never contact a live queue."""
import argparse, json, sys

MAX_BYTES=2048
FIELDS={"probe_status","pending","running","last_started_at","last_completed_at","time_status"}
TIMES={"not_checked","not_recorded_in_mailbox_schema","mailbox_submission_only","no_verified_completion_time"}


def _unique(pairs):
    out={}
    for k,v in pairs:
        if k in out: raise ValueError("duplicate_key")
        out[k]=v
    return out


def _bad_constant(_):
    raise ValueError("invalid_json_constant")


def summarize(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES:
        raise ValueError("invalid_size")
    try:
        row=json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_constant=_bad_constant)
    except (ValueError,UnicodeError,RecursionError) as exc:
        raise ValueError("invalid_snapshot") from exc
    if not isinstance(row,dict) or set(row)!=FIELDS:
        raise ValueError("invalid_fields")
    status=row["probe_status"]; timing=row["time_status"]
    if status not in ("mailbox_counts","unavailable") or not isinstance(timing,str) or timing not in TIMES:
        raise ValueError("invalid_status")
    nums=[row[k] for k in ("pending","running","last_started_at","last_completed_at")]
    if any(x is not None and (type(x) is not int or not 0<=x<=2**63-1) for x in nums):
        raise ValueError("invalid_metric")
    pending,running,submitted,completed=nums
    if completed is not None or (submitted is not None and timing!="mailbox_submission_only"):
        raise ValueError("unverified_timing")
    if status=="unavailable":
        if any(x is not None for x in nums):raise ValueError("unavailable_with_counts")
        load="unknown"
    else:
        if pending is None or running is None:raise ValueError("missing_counts")
        load="mailbox_has_items" if pending or running else "mailbox_empty"
    return {"scope":"supplied_snapshot_only","status":status,"mailbox_state":load,
            "pending":pending,"running":running,"last_submission_epoch":submitted,
            "last_completion_epoch":None,"time_status":timing,
            "live_queue_verified":False,"execution_authorized":False}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try: result=summarize(sys.stdin.buffer.read(MAX_BYTES+1))
    except ValueError:
        print("invalid_queue_snapshot",file=sys.stderr); return 2
    print(json.dumps(result,sort_keys=True))
    return 0

if __name__=="__main__":raise SystemExit(main())
