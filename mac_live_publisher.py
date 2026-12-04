"""Private Mac telemetry publisher. No model calls, no raw output, no key reads.
Requires an existing GitHub CLI login with write access to the personal repo.
Only updates one file on live-feed. Never deploys, edits main, or executes jobs.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT=Path.home()/".aibus-direct"
REPO="dmktkbh95-sketch/ai-bus-cloud"
BRANCH="live-feed"
PATH=f"repos/{REPO}/contents/dashboard/live-events.json"
ID=re.compile(r"[A-Z0-9][A-Z0-9_-]{0,63}\Z")
TITLES={"health":"노트북 작동 확인","ga4_demo":"GA4 리포트 계산 검산","provider_check":"외부 AI 연결 확인","local_review_demo":"로컬 AI 답변 검수","local_case_review":"로컬 AI 계산 정확도 검수","contribution_review":"광고 수익성 계산 검산","utm_review":"캠페인 태그 오류 검사","release_triage":"개발 우선순위 선정","candidate_rank":"업무 후보 우선순위 검토","portfolio_check":"포트폴리오 공개 전 점검","unit_economics":"상품 예상 수익 계산","ux_check":"화면 사용성 점검","deliverable":"업무 보고서 초안 작성","draft_review":"보고서 초안 검수","openai_metadata":"OpenAI 연결 확인","openai_review":"OpenAI 답변 검수","incident_resolution":"AI 연결 장애 원인 확인","queue_audit":"업무가 없는 팀 조사"}
DRAFTS={"unit_economics_brief":"상품 수익성 보고서 작성","scenario_opportunity_brief":"신규 수익 기회 분석","incident_brief":"AI 연결 장애 보고서 작성"}
TEAMS={"CAREER","CAREER ASSETS","BUSINESS","REVENUE","EDIT STANDARD","PERSONAL DEVELOPMENT","UX/UI","AI PLAYBOOK","AI AUTOMATION","IDEAS","SYSTEM","ISSUE AUDIT","RELEASE"}
def stamp(v):
    try:
        x=dt.datetime.fromisoformat(v.replace("Z","+00:00"))
        if x.tzinfo is None:return None
        return x.astimezone(dt.timezone.utc).isoformat()
    except (ValueError,TypeError,AttributeError):return None
def safe_read(path,limit=262144):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size>limit:return None
        value=json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value,dict) else None
    except (OSError,ValueError):return None
def make_event(row,started=False):
    if not isinstance(row,dict):return None
    j=row.get("job_id");kind=row.get("kind");team=row.get("team_id")
    if not isinstance(j,str) or not ID.fullmatch(j) or kind not in TITLES:return None
    if team not in TEAMS:team="SYSTEM"
    at=stamp(row.get("started_at_utc") if started else row.get("finished_at_utc"))
    if not at:return None
    title=TITLES[kind]
    if kind=="deliverable" and isinstance(row.get("output"),dict):title=DRAFTS.get(row["output"].get("title"),title)
    if started:state="started";summary="실제 작업 시작 신호"
    elif row.get("status")=="completed":state="completed";summary="노트북 결과 생성 확인 · 결과 품질 및 Drive 전송 별도"
    elif row.get("status")=="blocked":state="blocked";summary="노트북 작업 차단 · 실제 원인 검수 필요"
    else:return None
    return {"id":j+"-start" if started else j,"run_id":j,"time":at,"agent":team,"kind":state,"title":title,"summary":summary,"source":""}
def collect(root=ROOT,now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    events=[];finished=set()
    results=root/"results"
    if results.is_dir() and not results.is_symlink():
        for p in sorted(results.glob("RESULT_*.json"))[-500:]:
            r=safe_read(p)
            if not r or p.name!="RESULT_"+str(r.get("job_id"))+".json":continue
            e=make_event(r)
            if e:events.append(e);finished.add(e["run_id"])
    starts=root/"live-starts"
    if starts.is_dir() and not starts.is_symlink():
        for p in sorted(starts.glob("*.json"))[-500:]:
            r=safe_read(p,4096);e=make_event(r,True)
            if not e or p.name!=e["run_id"]+".json" or e["run_id"] in finished:continue
            age=(now-dt.datetime.fromisoformat(e["time"])).total_seconds()
            if 0<=age<=120:events.append(e)
    return sorted(events,key=lambda e:(e["time"],e["id"]))[-100:]
def merge(doc,events):
    if doc.get("version")!=1 or not isinstance(doc.get("events"),list) or len(doc["events"])>100:raise ValueError("invalid remote schema")
    m={x["id"]:x for x in doc["events"]}
    for e in events:
        # Preserve previously curated output, source and time for an already returned job.
        if e["id"] not in m:m[e["id"]]=e
    return {"version":1,"events":sorted(m.values(),key=lambda e:(stamp(e["time"]) or "",e["id"]))[-100:]}
def gh(exe,args,payload=None):
    p=subprocess.run([exe,"api",*args],input=payload,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=20,check=False)
    if p.returncode:raise RuntimeError("github_request_failed")
    return json.loads(p.stdout)
def publish(exe,events):
    r=gh(exe,[PATH+"?ref="+BRANCH])
    if r.get("type")!="file" or not isinstance(r.get("sha"),str):raise ValueError("unexpected_remote_file")
    old=json.loads(base64.b64decode(r["content"]))
    new=merge(old,events)
    if new==old:return False
    raw=json.dumps(new,ensure_ascii=False,indent=2)+"\n"
    body={"message":"Update verified Mac work events","branch":BRANCH,"sha":r["sha"],"content":base64.b64encode(raw.encode()).decode()}
    z=gh(exe,["-X","PUT",PATH,"--input","-"],json.dumps(body))
    if not z.get("content",{}).get("sha"):raise RuntimeError("write_unconfirmed")
    check=gh(exe,[PATH+"?ref="+BRANCH]);actual=json.loads(base64.b64decode(check["content"]))
    if actual!=new:raise RuntimeError("readback_mismatch")
    return True
def main():
    p=argparse.ArgumentParser();p.add_argument("--watch",action="store_true");p.add_argument("--gh",default=shutil.which("gh"));args=p.parse_args()
    if not args.gh or not ROOT.is_dir():p.error("existing Mac bridge and authenticated gh CLI required")
    last=None;last_send=0;retry_at=0
    while True:
        try:
            events=collect();digest=hashlib.sha256(json.dumps(events,sort_keys=True).encode()).hexdigest()
            if events and digest!=last and time.monotonic()>=retry_at and (not last_send or time.monotonic()-last_send>=30):
                changed=publish(args.gh,events);last=digest;last_send=time.monotonic()
                print("published" if changed else "already_current",flush=True)
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
            print("publisher_blocked; check existing GitHub login, branch and permission",flush=True)
            if not args.watch:return 1
            retry_at=time.monotonic()+300
        if not args.watch:return 0
        time.sleep(15)
if __name__=="__main__":raise SystemExit(main())
