"""Offline, bounded incident recovery. Never starts external calls or invents dialogue."""
import json
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parent
ALLOWED_ACTIONS={"audit_recovery","check_evidence","validate_dashboard"}
def read(name):
    return json.loads((ROOT/name).read_text(encoding="utf-8"))
def verified_completion(result):
    return (result.get("artifact_verified") is True
            and result.get("readback_verified") is True
            and result.get("validation_passed") is True
            and isinstance(result.get("artifact_url"),str)
            and result["artifact_url"].startswith("https://"))
def select(state, discussion):
    active=set(state.get("active_task_ids",[]))
    completed=set(state.get("completed_task_ids",[]))
    if len(active)>=2: return None
    counts={t["id"]:0 for t in discussion["teams"]}
    for t in discussion["threads"]:
        counts[t["team_id"]]+=len(t["messages"])
    eligible=[]
    for c in state["candidates"]:
        if c["id"] in active|completed or c["team"] not in counts: continue
        if c.get("cost_krw")!=0 or c.get("action") not in ALLOWED_ACTIONS: continue
        if c.get("dependency")!="cloud": continue
        eligible.append(c)
    return min(eligible,key=lambda c:(counts[c["team"]]>0,-c["priority"],c["id"]),default=None)
def diagnose(state,discussion,snapshot):
    ids={t["id"] for t in discussion["teams"]}
    assert len(ids)==len(discussion["teams"])
    counts={t:0 for t in ids}
    for t in discussion["threads"]:
        assert t["team_id"] in ids
        counts[t["team_id"]]+=len(t["messages"])
    incidents=[]
    for x in state["incidents"]:
        if x["status"]!="resolved":
            incidents.append({"id":x["id"],"owner":x["owner"],"status":"blocked_dependency" if x["attempts"]>=2 else "triage","retry_allowed":x["attempts"]<2,"dependency":x["dependency"],"source":x["source"]})
    pick=select(state,discussion)
    last=state["last_run"]
    return {"version":1,"last_run_id":last["id"],"last_run_complete":verified_completion(last),
            "worker_verified":last.get("worker_result") is True and last.get("heartbeat") is True,
            "idle_teams":sorted(t for t,n in counts.items() if n==0),"message_counts":counts,
            "incidents":incidents,"selected":pick,
            "next_status":"selected_not_executed" if pick else "no_eligible_work",
            "task_count":len(snapshot["tasks"]),"external_calls":0}
def main():
    result=diagnose(read("RECOVERY_STATE.json"),read("dashboard/discussions.json"),read("dashboard/snapshot.json"))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return result
if __name__=="__main__": main()
