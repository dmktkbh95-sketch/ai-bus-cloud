"""HTTPS edge terminates on Render. This listener grants only authenticated API routes."""
import hmac,base64,json,re,urllib.request,urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
def build(port,edge_token,lab_token,ready):
 if len(edge_token)<32: raise ValueError("missing edge credential")
 expected=("Bearer "+edge_token).encode()
 basic="Basic "+base64.b64encode(("haru:"+lab_token).encode()).decode()
 opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def reply(self,status,data):
   if isinstance(data,dict):data=json.dumps(data).encode()
   self.send_response(status);self.send_header("Content-Type","application/json; charset=utf-8");self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
  def proxy(self,method):
   if self.path=="/healthz" and method=="GET":return self.reply(200 if ready.is_set() else 503,{"status":"ok" if ready.is_set() else "starting"})
   if not hmac.compare_digest(self.headers.get("Authorization","").encode(),expected):return self.reply(401,{"error":"unauthorized"})
   if not ready.is_set():return self.reply(503,{"error":"starting"})
   valid=(method=="GET" and (self.path=="/api/health" or re.fullmatch("/api/jobs/[a-f0-9]{32}",self.path))) or (method=="POST" and (self.path=="/api/chat" or re.fullmatch("/api/jobs/[a-f0-9]{32}/cancel",self.path)))
   if not valid:return self.reply(404,{"error":"not_found"})
   body=None
   if method=="POST":
    if self.headers.get_content_type()!="application/json":return self.reply(415,{"error":"json_required"})
    try:
     length=int(self.headers.get("Content-Length","-1"))
     if not 0<=length<=20000:raise ValueError
     body=self.rfile.read(length)
    except (ValueError,TypeError):return self.reply(400,{"error":"invalid_request"})
   req=urllib.request.Request("http://127.0.0.1:8765"+self.path,data=body,method=method,headers={"Authorization":basic,"Content-Type":"application/json"})
   try:
    with opener.open(req,timeout=6) as resp:self.reply(resp.status,resp.read(100000))
   except urllib.error.HTTPError as exc:self.reply(exc.code,exc.read(100000))
   except OSError:self.reply(502,{"error":"route_unavailable"})
  def do_GET(self):self.proxy("GET")
  def do_POST(self):self.proxy("POST")
 return ThreadingHTTPServer(("0.0.0.0",port),Handler)
