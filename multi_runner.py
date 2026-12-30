"""Personal task planner + independent ChatGPT review through approved subscription clients.
No direct model API, no provider credential extraction, no third-party account pooling.
"""
import argparse,concurrent.futures,json,os,re,signal,subprocess,time
from pathlib import Path
from runner import valid_endpoint,call,ENV_NAMES,run_agent,HOST
def parse_openai_output(raw):
    if len(raw)>50000:raise ValueError("oversized output")
    texts=[];finished=False
    for line in raw.splitlines():
        if not line.strip():continue
        event=json.loads(line);kind=event.get("type")
        if kind=="text":
            content=event.get("part",{}).get("text")
            if not isinstance(content,str):raise ValueError("invalid text")
            texts.append(content)
        elif kind=="step_finish":
            p=event.get("part",{})
            if p.get("reason")!="stop" or p.get("cost")!=0:raise ValueError("unexpected finish")
            finished=True
        elif kind!="step_start":raise ValueError("unexpected event")
    out="\n".join(texts).strip()
    if not finished or not out:raise ValueError("no completed response")
    return out
def bounded_text(text):
    raw=text.encode()
    if len(raw)<=7000:return text
    return raw[:6900].decode("utf-8","ignore")+"\n[표시 길이 제한]"
def openai_review(task,lab):
    lab=Path(lab).resolve()
    if not isinstance(task,str) or not task.strip() or len(task)>4000:raise ValueError("invalid task")
    home=lab/"opencode-home";work=lab/"opencode-work"
    config=json.loads((work/"opencode.jsonc").read_text())
    deny={"action":"*","resource":"*","effect":"deny"}
    if config.get("permissions")!=[deny] or config.get("agents",{}).get("haru-review",{}).get("permissions")!=[deny] or config["agents"]["haru-review"].get("steps")!=1:raise ValueError("review isolation mismatch")
    bin=lab/"opencode-install/node_modules/@opencode/cli-linux-x64/bin/opencode"
    env={k:v for k,v in os.environ.items() if k in ENV_NAMES}
    env.update(HOME=str(home),XDG_CONFIG_HOME=str(home/".config"),XDG_CACHE_HOME=str(home/".cache"),XDG_DATA_HOME=str(home/".local/share"),XDG_STATE_HOME=str(home/".local/state"))
    prompt=("Independently review the task for feasibility, risks, missing assumptions and practical next steps. "
            "Use Korean, maximum 700 words. Do not use tools or claim external work. Task context (JSON): "+json.dumps({"task":task},ensure_ascii=False))
    proc=subprocess.Popen([str(bin),"--standalone","run","--agent","haru-review","--model","openai/gpt-6-luna","--archived","--format","json",prompt],env=env,cwd=work,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,start_new_session=True)
    try:out,_=proc.communicate(timeout=85)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid,signal.SIGTERM)
        try:proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.communicate()
        raise ValueError("ChatGPT timeout")
    if proc.returncode:raise ValueError("ChatGPT runner failure")
    return parse_openai_output(out)
def review_both(task,lab):
    prompt=task+"\n[정리 분량: 핵심 기획 및 검증 기준을 700단어 이내로 작성]"
    def run(provider,fn):
        try:return {"provider":provider,"status":"DONE","text":bounded_text(fn(task,lab) if provider=="chatgpt" else fn(prompt,lab))}
        except Exception:return {"provider":provider,"status":"FAILED"}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        fs=[pool.submit(run,"gemini",run_agent),pool.submit(run,"chatgpt",openai_review)]
        return [f.result() for f in fs]
def authenticated(lab):
    lab=Path(lab).resolve()
    seed={k:v for k,v in os.environ.items() if k in ENV_NAMES}
    google=lab/"agy-home"; opencode=lab/"opencode-home"
    ge={**seed,"HOME":str(google),"XDG_CONFIG_HOME":str(google/".config"),"XDG_CACHE_HOME":str(google/".cache"),"XDG_DATA_HOME":str(google/".local/share")}
    oe={**seed,"HOME":str(opencode),"XDG_CONFIG_HOME":str(opencode/".config"),"XDG_CACHE_HOME":str(opencode/".cache"),"XDG_DATA_HOME":str(opencode/".local/share"),"XDG_STATE_HOME":str(opencode/".local/state")}
    a=subprocess.run([str(lab/"agy-install/bin/agy"),"login","--status"],env=ge,capture_output=True,text=True,timeout=20)
    b=subprocess.run([str(lab/"opencode-install/node_modules/@opencode/cli-linux-x64/bin/opencode"),"--standalone","auth","list"],env=oe,cwd=lab/"opencode-work",capture_output=True,text=True,timeout=25)
    return a.returncode==b.returncode==0 and "Signed in as" in a.stdout+a.stderr and "OpenAI" in b.stdout and "stored" in b.stdout
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--endpoint",default="https://"+HOST)
    parser.add_argument("--local-test",action="store_true")
    parser.add_argument("--duration",type=int,default=180)
    parser.add_argument("--max-jobs",type=int,default=1)
    parser.add_argument("--lab",type=Path,required=True)
    parser.add_argument("--token-file",type=Path,required=True)
    a=parser.parse_args()
    if not valid_endpoint(a.endpoint,a.local_test) or not 1<=a.duration<=900 or not 1<=a.max_jobs<=5:raise SystemExit("invalid runner settings")
    if a.token_file.stat().st_mode&0o077:raise SystemExit("runner token must be private")
    token=a.token_file.read_text().strip()
    if len(token)<32:raise SystemExit("invalid runner token")
    if not authenticated(a.lab):raise SystemExit("subscription authentication unavailable")
    deadline=time.monotonic()+a.duration;count=0
    while time.monotonic()<deadline and count<a.max_jobs:
        try:job=call(a.endpoint,"/runner/claim",token,{"providers":["gemini","chatgpt"]})["job"]
        except (OSError,ValueError,KeyError):time.sleep(3);continue
        if job is None:time.sleep(2);continue
        if not isinstance(job,dict) or not all(isinstance(job.get(k),str) and re.fullmatch("[a-f0-9]{32}",job[k]) for k in ("job_id","execution_id")) or job.get("kind") not in ("gemini","multi"):raise SystemExit("invalid job envelope")
        meta={k:job[k] for k in ("job_id","execution_id")};count+=1
        try:
            if job["kind"]=="multi":
                results=review_both(job["prompt"],a.lab)
                result=call(a.endpoint,"/runner/finish",token,{**meta,"results":results})
                print("Multi task delivery",[(r["provider"],r["status"]) for r in results],bool(result.get("ok")),flush=True)
            else:
                text=run_agent(job["prompt"],a.lab)
                call(a.endpoint,"/runner/finish",token,{**meta,"text":bounded_text(text)})
                print("Gemini task submitted successfully",flush=True)
        except Exception:
            try:call(a.endpoint,"/runner/fail",token,meta)
            except Exception:pass
            print("Agent job failed; no paid fallback",flush=True)
if __name__=="__main__":main()
