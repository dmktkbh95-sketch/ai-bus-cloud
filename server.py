"""Loopback-only lab UI. All credentials supplied at runtime; no logging of request contents."""
import base64,hmac,json,os,re,threading,time,urllib.request,urllib.error
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from lab import JobStore,Worker,MockAdapter,Conflict,LiveUnavailable,validate_config
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
def make_server(store,user_token,internal_token,port=8765,n8n_url=None,n8n_token=None):
 validate_config(n8n_url)
 if any(not isinstance(x,str) or len(x)<16 for x in (user_token,internal_token)) or (n8n_url and (not n8n_token or len(n8n_token)<16)):raise ValueError("runtime secrets must be at least 16 characters")
 expected="Basic "+base64.b64encode(("haru:"+user_token).encode()).decode()
 header=lambda s:s.encode("utf-8")
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def send_blob(self,status,data,content_type="application/json; charset=utf-8"):
   if isinstance(data,dict):data=json.dumps(data,ensure_ascii=False).encode()
   self.send_response(status);self.send_header("Content-Type",content_type);self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","no-referrer");self.send_header("X-Frame-Options","DENY")
   if status==401:self.send_header("WWW-Authenticate",'Basic realm="HARU Lab"')
   self.end_headers();self.wfile.write(data)
  def auth(self,internal=False):
   received=self.headers.get("X-HARU-INTERNAL" if internal else "Authorization","")
   return hmac.compare_digest(header(received),header(internal_token if internal else expected))
  def do_GET(self):
   if not self.auth():return self.send_blob(401,{"error":"unauthorized"})
   if self.path=="/":return self.send_blob(200,Path(__file__).with_name("index.html").read_bytes(),"text/html; charset=utf-8")
   if self.path=="/api/health":return self.send_blob(200,{"mode":"MOCK","route":"N8N" if n8n_url else "LOCAL","gemini_available":store.live_available(),"multi_available":store.live_available("multi")})
   m=re.fullmatch(r"/api/jobs/([a-f0-9]{32})",self.path)
   if m:
    job=store.get(m.group(1));return self.send_blob(200 if job else 404,job or {"error":"not_found"})
   return self.send_blob(404,{"error":"not_found"})
  def do_POST(self):
   internal=self.path=="/internal/enqueue" or self.path in ("/internal/live/claim","/internal/live/finish","/internal/live/fail")
   if not self.auth(internal):return self.send_blob(401,{"error":"unauthorized"})
   origin=self.headers.get("Origin")
   if origin and origin!=f"http://127.0.0.1:{self.server.server_port}":return self.send_blob(403,{"error":"origin_denied"})
   if self.headers.get_content_type()!="application/json":return self.send_blob(415,{"error":"json_required"})
   try:
    length=int(self.headers.get("Content-Length","-1"))
    if not 0<=length<=20000:raise ValueError
    data=json.loads(self.rfile.read(length))
    if not isinstance(data,dict):raise ValueError
    if self.path=="/internal/live/claim":
     if set(data)-{"providers"}:return self.send_blob(400,{"error":"invalid_request"})
     return self.send_blob(200,{"job":store.claim_live(data.get("providers"))})
    if self.path in ("/internal/live/finish","/internal/live/fail"):
     j,e=data.get("job_id"),data.get("execution_id")
     if not all(isinstance(x,str) and re.fullmatch("[a-f0-9]{32}",x) for x in (j,e)):raise ValueError
     ok=(store.finish_multi(j,e,data["results"]) if "results" in data else store.finish_live(j,e,data.get("text"))) if self.path.endswith("/finish") else store.fail_live(j,e)
     return self.send_blob(200 if ok else 409,{"ok":ok})
    if self.path in ("/api/chat","/internal/enqueue"):
     prompt=data.get("prompt"); request_id=data.get("request_id"); kind=data.get("kind")
     if kind is None:kind="complex" if isinstance(prompt,str) and any(k in prompt.lower() for k in ("compare","review","검증","비교","조사","요약")) else "simple"
     if self.path=="/api/chat" and n8n_url:
      req=urllib.request.Request(n8n_url,data=json.dumps({"prompt":prompt,"request_id":request_id,"kind":kind}).encode(),headers={"Content-Type":"application/json","X-HARU-N8N":n8n_token})
      try:
       with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=4) as resp: ack=json.load(resp)
      except urllib.error.HTTPError as err:
       if kind in ("gemini","multi") and err.code>=400:raise LiveUnavailable("gemini_runner_offline_or_busy")
       raise
      if isinstance(ack,list) and len(ack)==1:ack=ack[0]
      if not isinstance(ack,dict) or not re.fullmatch("[a-f0-9]{32}",str(ack.get("job_id",""))):raise ValueError
      return self.send_blob(202,ack)
     return self.send_blob(202,store.submit(request_id,prompt,kind))
    m=re.fullmatch(r"/api/jobs/([a-f0-9]{32})/cancel",self.path)
    if m:
     job=store.cancel(m.group(1));return self.send_blob(200 if job else 404,job or {"error":"not_found"})
    return self.send_blob(404,{"error":"not_found"})
   except LiveUnavailable:return self.send_blob(503,{"error":"gemini_runner_offline_or_busy"})
   except Conflict:return self.send_blob(409,{"error":"id_conflict"})
   except (ValueError,TypeError,json.JSONDecodeError):return self.send_blob(400,{"error":"invalid_request"})
   except Exception:return self.send_blob(502,{"error":"route_unavailable"})
 return ThreadingHTTPServer(("127.0.0.1",port),Handler)
def main():
 store=JobStore(os.environ.get("HARU_LAB_DB","haru-lab.sqlite3"));store.recover()
 stop=threading.Event()
 def run():
  worker=Worker(store,MockAdapter())
  while not stop.is_set():
   if not worker.step():stop.wait(.02)
 t=threading.Thread(target=run,daemon=True);t.start()
 server=make_server(store,os.environ["HARU_LAB_TOKEN"],os.environ["HARU_INTERNAL_TOKEN"],int(os.environ.get("HARU_LAB_PORT","8765")),os.environ.get("HARU_N8N_URL"),os.environ.get("HARU_N8N_TOKEN"))
 try:
  print(f"HARU MOCK lab listening on loopback:{server.server_port}",flush=True);server.serve_forever()
 finally:stop.set();server.server_close();t.join(timeout=3)
if __name__=="__main__":main()
