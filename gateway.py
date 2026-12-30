"""HTTPS edge terminates on Render. This listener grants only authenticated API routes."""
import hmac,base64,json,re,urllib.request,urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
def build(port,edge_token,lab_token,ready,runner_token=None,internal_token=None,lab_port=8765,bind_host="0.0.0.0"):
 if len(edge_token)<32: raise ValueError("missing edge credential")
 expected=("Bearer "+edge_token).encode()
 if runner_token is not None and (len(runner_token)<32 or runner_token==edge_token or not internal_token): raise ValueError("invalid runner credential")
 runner_expected=("Bearer "+runner_token).encode() if runner_token else None
 basic="Basic "+base64.b64encode(("haru:"+lab_token).encode()).decode()
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def reply(self,status,data):
   if isinstance(data,dict):data=json.dumps(data).encode()
   self.send_response(status);self.send_header("Content-Type","application/json; charset=utf-8");self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
  def proxy(self,method):
   if self.path=="/healthz" and method=="GET":return self.reply(200 if ready.is_set() else 503,{"status":"ok" if ready.is_set() else "starting"})
   runner_path=self.path in ("/runner/claim","/runner/finish","/runner/fail") and method=="POST"
   received=self.headers.get("Authorization","").encode()
   if runner_path:
    if not runner_expected or not hmac.compare_digest(received,runner_expected):return self.reply(401,{"error":"unauthorized"})
   elif not hmac.compare_digest(received,expected):return self.reply(401,{"error":"unauthorized"})
   if not ready.is_set():return self.reply(503,{"error":"starting"})
   valid=(method=="GET" and (self.path=="/api/health" or re.fullmatch("/api/jobs/[a-f0-9]{32}",self.path))) or (method=="POST" and (self.path=="/api/chat" or re.fullmatch("/api/jobs/[a-f0-9]{32}/cancel",self.path)))
   if not valid and not runner_path:return self.reply(404,{"error":"not_found"})
   body=None
   if method=="POST":
    if self.headers.get_content_type()!="application/json":return self.reply(415,{"error":"json_required"})
    try:
     length=int(self.headers.get("Content-Length","-1"))
     if not 0<=length<=20000:raise ValueError
     body=self.rfile.read(length)
    except (ValueError,TypeError):return self.reply(400,{"error":"invalid_request"})
   path=self.path if not runner_path else "/internal/live/"+self.path.rsplit("/",1)[1]
   auth={"X-HARU-INTERNAL":internal_token} if runner_path else {"Authorization":basic}
   req=urllib.request.Request(f"http://127.0.0.1:{lab_port}"+path,data=body,method=method,headers={**auth,"Content-Type":"application/json"})
   try:
    with opener.open(req,timeout=6) as resp:self.reply(resp.status,resp.read(100000))
   except urllib.error.HTTPError as exc:self.reply(exc.code,exc.read(100000))
   except OSError:self.reply(502,{"error":"route_unavailable"})
  def do_GET(self):self.proxy("GET")
  def do_POST(self):self.proxy("POST")
 return ThreadingHTTPServer((bind_host,port),Handler)
