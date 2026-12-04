"""Bounded offline batch execution: three independent, read-only jobs.
No inference, remote commands, publishing, credentials or automatic deployment.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from contribution_guard import compare
from opportunity_selector import rank
ROOT = Path(__file__).resolve().parent
MAX_PARALLEL = 3
def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))
def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def release_priority(b):
    items=b["items"]
    ids={x["id"] for x in items}
    if len(ids)!=len(items): raise ValueError("duplicate release id")
    done={x["id"] for x in items if x["state"]=="done"}
    ready=[]; blocked=[]
    for x in items:
        if x["state"]=="done": continue
        if not set(x["depends"])<=ids: raise ValueError("unknown dependency")
        if x["state"]!="ready" or x.get("cost_krw")!=0 or not set(x["depends"])<=done:
            blocked.append({"id":x["id"],"reason":"dependency_or_cost_or_state"});continue
        score=3*x["impact"]+3*x["urgency"]-x["effort"]
        ready.append(dict(x,score=score))
    return {"ranking":sorted(ready,key=lambda x:(-x["score"],x["id"])),"blocked":blocked,"evidence":b["evidence"],"scores":"planning assumptions, not measured performance"}
def content_check(_):
    results=[{"margin":m,**compare(3000000,1000000,2000000,500000,m)} for m in ("0.4","0.5","0.6")]
    assert [x["decision"] for x in results]==["NEW_HIGHER","TIE","OLD_HIGHER"]
    return {"data_type":"synthetic","roas_before":300,"roas_after":400,"revenue_change_pct":-100/3,"spend_change_pct":-50,"margin_scenarios":results,"approved_claim":"ROAS 개선만으로 이익 개선이나 광고 증액의 인과효과를 확정할 수 없다.","publication":"internal draft only"}
def opportunity_audit(inputs):
    existing=inputs["existing"]
    # Already-implemented or overlapping candidates should not be opened twice.
    aliases={"I-001":"RECOVERY-001","I-002":"REV-003","I-003":"UX-003","I-004":"CAR-01"}
    excluded={k:v for k,v in aliases.items() if v in existing}
    ranked=rank(inputs["items"],existing_ids=excluded)
    return {"ranking":ranked,"duplicate_or_existing":excluded,"note":"No new opportunity is claimed or executed. Existing tasks are reused."}
def jobs():
    return [
        ("BATCH-REL-01","AI AUTOMATION",release_priority,read("RELEASE_BACKLOG.json")),
        ("BATCH-CONTENT-01","EDIT STANDARD",content_check,{"case":"synthetic_roas_v1"}),
        ("BATCH-IDEA-01","IDEAS",opportunity_audit,{"items":read("OPPORTUNITIES.json")["items"],"existing":[x["id"] for x in read("dashboard/snapshot.json")["tasks"]]}),
    ]
def write_atomic(path,obj):
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as f:
        temp=Path(f.name);json.dump(obj,f,ensure_ascii=False,indent=2);f.write("\n")
    try: os.replace(temp,path)
    finally: temp.unlink(missing_ok=True)
def execute(job,out):
    id,team,fn,inputs=job
    key=digest({"job":id,"inputs":inputs,"runner_version":1})
    path=out/(id+"-"+key[:16]+".json")
    start=time.monotonic()
    if path.exists():
        try:
            old=json.loads(path.read_text(encoding="utf-8"))
            if old["key"]==key and old["status"]=="verified" and digest(old["output"])==old["output_sha256"]:
                return {"id":id,"team":team,"status":"reused","artifact":path.name}
        except (ValueError,KeyError,TypeError): pass
    try:
        result=fn(inputs)
        if not isinstance(result,dict) or not result: raise ValueError("empty output")
        report={"id":id,"team":team,"key":key,"status":"verified","output":result,"output_sha256":digest(result),"model_calls":0,"validation":"deterministic local assertions and readback"}
        write_atomic(path,report)
        actual=json.loads(path.read_text(encoding="utf-8"))
        if actual!=report or digest(actual["output"])!=report["output_sha256"]: raise ValueError("readback failed")
        return {"id":id,"team":team,"status":"verified","artifact":path.name,"elapsed_ms":round((time.monotonic()-start)*1000)}
    except Exception as e:
        return {"id":id,"team":team,"status":"failed","error_type":type(e).__name__}
def run(out,parallel=3):
    if type(parallel) is not int or not 1<=parallel<=MAX_PARALLEL: raise ValueError("invalid concurrency")
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    start=time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as pool:
        results=list(pool.map(lambda j:execute(j,out),jobs()))
    summary={"version":1,"mode":"offline_fixed_handlers","new_verified":sum(r["status"]=="verified" for r in results),"reused":sum(r["status"]=="reused" for r in results),"failed":sum(r["status"]=="failed" for r in results),"max_parallel":parallel,"model_calls":0,"elapsed_ms":round((time.monotonic()-start)*1000),"results":results}
    write_atomic(out/"summary.json",summary)
    return summary
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",required=True);p.add_argument("--parallel",type=int,default=3);a=p.parse_args()
    result=run(a.out,a.parallel)
    print("AIBUS_BATCH "+json.dumps(result,ensure_ascii=True))
    raise SystemExit(1 if result["failed"] else 0)
