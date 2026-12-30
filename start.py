"""Isolated, ephemeral Render mock service; no paid AI, no external jobs."""
import json,os,secrets,subprocess,tempfile,time,threading,urllib.request,urllib.error,signal
from pathlib import Path
from gateway import build
ROOT=Path(__file__).resolve().parent
def main():
 ready=threading.Event(); stopped=threading.Event()
 signal.signal(signal.SIGTERM,lambda *a:stopped.set())
 signal.signal(signal.SIGINT,lambda *a:stopped.set())
 edge=os.environ["HARU_EDGE_TOKEN"]; lab,inbound,backend=(secrets.token_urlsafe(32) for _ in range(3))
 gateway=build(int(os.environ.get("PORT","10000")),edge,lab,ready,runner_token=os.environ.get("HARU_RUNNER_TOKEN"),internal_token=backend,bind_host=os.environ.get("HARU_BIND_HOST","0.0.0.0"))
 threading.Thread(target=gateway.serve_forever,daemon=True).start()
 with tempfile.TemporaryDirectory(prefix="haru-render-") as td:
  temp=Path(td)
  env={k:os.environ[k] for k in ("PATH","LANG","LC_ALL","TZ") if k in os.environ}
  env.update({"HOME":td,"TMPDIR":td,"N8N_USER_FOLDER":td,"N8N_ENCRYPTION_KEY":secrets.token_hex(32),"N8N_HOST":"127.0.0.1","N8N_LISTEN_ADDRESS":"127.0.0.1","N8N_PORT":"5678","N8N_PROTOCOL":"http","N8N_SECURE_COOKIE":"false","N8N_DIAGNOSTICS_ENABLED":"false","N8N_VERSION_NOTIFICATIONS_ENABLED":"false","N8N_TEMPLATES_ENABLED":"false","N8N_BLOCK_ENV_ACCESS_IN_NODE":"true","N8N_LOG_LEVEL":"warn","N8N_LOG_OUTPUT":"console","N8N_RUNNERS_MODE":"external","N8N_RUNNERS_AUTH_TOKEN":secrets.token_urlsafe(32),"N8N_DISABLE_UI":"true","N8N_COMMUNITY_PACKAGES_ENABLED":"false","NODES_INCLUDE":json.dumps(["n8n-nodes-base.webhook","n8n-nodes-base.httpRequest","n8n-nodes-base.manualTrigger","n8n-nodes-base.errorTrigger"]),"N8N_PERSONALIZATION_ENABLED":"false","N8N_HIRING_BANNER_ENABLED":"false","EXECUTIONS_DATA_SAVE_ON_ERROR":"none","EXECUTIONS_DATA_SAVE_ON_SUCCESS":"none","EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS":"false","N8N_CONCURRENCY_PRODUCTION_LIMIT":"2","NODE_OPTIONS":"--max-old-space-size=300","NO_PROXY":"localhost,127.0.0.1","HARU_LAB_DB":str(temp/"jobs.db"),"HARU_LAB_TOKEN":lab,"HARU_INTERNAL_TOKEN":backend,"HARU_N8N_TOKEN":inbound,"HARU_N8N_URL":"http://127.0.0.1:5678/webhook/haru-lab-submit"})
  cred=temp/"credentials.json"
  creds=[{"id":"haru-lab-ingress-cred","name":"HARU Lab Ingress","type":"httpHeaderAuth","data":{"name":"X-HARU-N8N","value":inbound}},{"id":"haru-lab-backend-cred","name":"HARU Lab Backend","type":"httpHeaderAuth","data":{"name":"X-HARU-INTERNAL","value":backend}}]
  fd=os.open(cred,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,"w") as f:json.dump(creds,f)
  binary=os.environ.get("HARU_N8N_BINARY",str(ROOT/"node_modules/.bin/n8n"))
  procs=[]
  try:
   for args in (["import:credentials","--input="+str(cred)],["import:workflow","--input="+str(ROOT/"n8n-workflow.json")],["publish:workflow","--id=HaruLabRealtime01"]):
    p=subprocess.run([binary,*args],env=env,cwd=temp,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=300)
    print("n8n setup:",args[0],p.returncode,flush=True)
    if p.returncode:raise RuntimeError("n8n setup failed")
    if args[0]=="import:credentials":cred.unlink()
   for cmd in ([binary,"start"],["python3","-B",str(ROOT/"server.py")]):
    procs.append(subprocess.Popen(cmd,env=env,cwd=temp,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL))
   deadline=time.monotonic()+180
   while not stopped.is_set() and time.monotonic()<deadline:
    if any(p.poll() is not None for p in procs):raise RuntimeError("n8n or worker exited")
    req=urllib.request.Request(env["HARU_N8N_URL"],data=b'{}',headers={"Content-Type":"application/json"})
    try:urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=2)
    except urllib.error.HTTPError as err:
     if err.code in (401,403):ready.set();break
    except OSError:pass
    time.sleep(.5)
   if not ready.is_set():raise RuntimeError("n8n readiness failed")
   print("HARU render N8N ready",flush=True)
   print("Processes RSS kB:", [next((line.split()[1] for line in Path(f"/proc/{p.pid}/status").read_text().splitlines() if line.startswith("VmRSS:")),"unknown") for p in procs],flush=True)
   while not stopped.wait(.5):
    if any(p.poll() is not None for p in procs):raise RuntimeError("n8n or worker exited")
  finally:
   ready.clear();gateway.shutdown();gateway.server_close()
   for p in procs:p.terminate()
   for p in procs:
    try:p.wait(5)
    except subprocess.TimeoutExpired:p.kill();p.wait()
if __name__=="__main__": main()
