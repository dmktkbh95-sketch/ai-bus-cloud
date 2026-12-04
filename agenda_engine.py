"""Evidence-based agenda triage; no network/model calls or task execution."""
import json
from pathlib import Path
from team_batch import release_priority
ROOT=Path(__file__).resolve().parent
def read(path):
    return json.loads((ROOT/path).read_text(encoding="utf-8"))
def scan(discussion,backlog,queue,observations):
    ids={x["id"] for x in discussion["teams"]}
    counts={i:0 for i in ids}
    for t in discussion["threads"]:
        counts[t["team_id"]]+=len(t["messages"])
    items={x["id"]:x for x in backlog["items"]}
    issues={}
    def add(id, title, release, evidence, owner="RELEASE"):
        if owner not in ids or release not in items: raise ValueError("unassigned agenda")
        if items[release]["state"]=="done": return
        issues[id]={"id":id,"title":title,"owner":owner,"release_id":release,"evidence":evidence,"acceptance":items[release]["acceptance"],"status":"open"}
    facts=backlog["evidence"]
    sources=facts["sources"]
    if not facts["heartbeat_verified"]:
        add("AG-HEARTBEAT","맥 작동 신호 미확인","REL-03",sources)
    if not facts["provider_metadata_verified_on_mac"]:
        add("AG-METADATA","맥 모델 API 메타데이터 검증 실패 또는 미확인","REL-02",[x["source"] for x in observations["observations"] if x["id"]=="MAC-RETURN-003" and x["verified"]])
    idle=sorted(i for i,n in counts.items() if n==0 and i not in {"ISSUE AUDIT","RELEASE"})
    if not facts["independent_team_executor_verified"]:
        add("AG-EXECUTION","팀별 독립 업무 실행 미검증","REL-01",["dashboard/discussions.json","RELEASE_BACKLOG.json"])
    if idle:
        add("AG-ROOMS","실제 팀 대화 기록 공백","REL-05",["dashboard/discussions.json"])
    priority=release_priority(backlog)
    ranked={x["id"]:i for i,x in enumerate(priority["ranking"])}
    ordered=sorted(issues.values(),key=lambda x:(ranked.get(x["release_id"],999),x["id"]))
    selected=next((x["id"] for x in ordered if x["release_id"] in ranked),None)
    return {"version":1,"idle_existing_teams":idle,"message_counts":counts,"agendas":ordered,"selected_agenda":selected,"release_priority":priority,"max_parallel":queue["policy"]["max_concurrent_projects"],"mode":"diagnosis_and_routing_only","model_calls":0}
if __name__=="__main__":
    result=scan(read("dashboard/discussions.json"),read("RELEASE_BACKLOG.json"),read("EXECUTIVE_QUEUE.json"),read("RELEASE_OBSERVATIONS.json"))
    print(json.dumps(result,ensure_ascii=False,indent=2))
