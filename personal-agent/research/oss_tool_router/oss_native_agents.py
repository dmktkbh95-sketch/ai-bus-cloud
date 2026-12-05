"""Native host-only clients for five local agent/memory services.

No generic HTTP method/path interface is exposed to HARU models.
Agent turns are separate, explicitly authorized synthetic tests on an isolated
disposable service profile. A flag is operator attestation, not a sandbox.
"""
import argparse
import http.client
import json
import os
import re
import urllib.parse

SERVICES = frozenset({"OpenClaw","Hermes Agent","OpenHands","Letta","Mem0"})
PREFIX = {"OpenClaw":"OPENCLAW","Hermes Agent":"HERMES","OpenHands":"OPENHANDS",
          "Letta":"LETTA","Mem0":"MEM0"}
MAX_BYTES = 2*1024*1024
FIXTURE_USER = "haru_synthetic_fixture"
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}\Z")

class NativeError(Exception):
    pass

def _transport(service, port, path, body=None):
    if type(port) is not int or not 1 <= port <= 65535:
        raise NativeError("invalid_port")
    prefix = PREFIX[service]
    token = os.environ.get("HARU_"+prefix+"_TOKEN","")
    headers={"Accept":"application/json","Connection":"close"}
    if token:
        if any(ord(c)<33 or ord(c)>126 for c in token) or len(token)>4096:
            raise NativeError("invalid_credential")
        if service=="Mem0":
            headers["X-API-Key"]=token
        elif service=="OpenHands":
            headers["X-Session-API-Key"]=token
        else:
            headers["Authorization"]="Bearer "+token
    raw=None
    if body is not None:
        raw=json.dumps(body,allow_nan=False).encode()
        headers["Content-Type"]="application/json"
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=30)
    try:
        conn.request("GET" if raw is None else "POST",path,body=raw,headers=headers)
        response=conn.getresponse()
        if response.status!=200:
            raise NativeError("http_"+str(response.status))
        data=response.read(MAX_BYTES+1)
        if len(data)>MAX_BYTES:
            raise NativeError("response_limit")
        return json.loads(data)
    except (OSError,http.client.HTTPException,ValueError,RecursionError):
        raise NativeError("transport_or_json_error") from None
    finally:
        conn.close()

def _rows(value, key=None):
    if key is not None:
        if type(value) is not dict: raise NativeError("invalid_response")
        value=value.get(key)
    if type(value) is not list or any(type(x) is not dict for x in value):
        raise NativeError("invalid_rows")
    return value

def inspect(service,port,*,isolated=False,call=_transport):
    if service not in SERVICES or isolated is not True:
        raise NativeError("isolated_host_required")
    if service in {"OpenClaw","Hermes Agent"}:
        rows=_rows(call(service,port,"/v1/models"),"data")
        ids=[r.get("id") for r in rows]
        if any(type(x) is not str or not x for x in ids):
            raise NativeError("invalid_model_id")
        return {"status":"native_response_validated","model_count":len(ids)}
    if service=="OpenHands":
        # Native agent-server, not cloud app API. Check its documented routes,
        # without retrieving conversations or their contents.
        schema=call(service,port,"/openapi.json")
        paths=schema.get("paths") if type(schema) is dict else None
        if type(paths) is not dict or not all(
            type(paths.get(p)) is dict and verb in paths[p] for p,verb in
            (("/conversations/search","get"),("/conversations","post"))):
            raise NativeError("native_schema_mismatch")
        return {"status":"native_schema_validated","route_count":2}
    if service=="Letta":
        rows=_rows(call(service,port,"/v1/agents/?limit=10"))
        if any(type(x.get("id")) is not str for x in rows):
            raise NativeError("invalid_agent_id")
        return {"status":"native_response_validated","returned_count":len(rows)}
    value=call(service,port,"/memories?user_id="+FIXTURE_USER)
    rows=_rows(value,"results") if type(value) is dict else _rows(value)
    return {"status":"native_response_validated","fixture_count":len(rows)}

def memory_search(port,*,isolated=False,call=_transport):
    if isolated is not True: raise NativeError("isolated_host_required")
    value=call("Mem0",port,"/search",{"query":"HARU fixture","user_id":FIXTURE_USER})
    rows=_rows(value,"results") if type(value) is dict else _rows(value)
    # Never return memory content or another user's identifiers.
    if any(r.get("user_id") not in (None,FIXTURE_USER) for r in rows):
        raise NativeError("scope_mismatch")
    return {"status":"native_response_validated","fixture_count":len(rows)}

def agent_fixture(service,port,model,*,isolated=False,allow_turn=False,call=_transport):
    if isolated is not True or allow_turn is not True or service not in {"OpenClaw","Hermes Agent"}:
        raise NativeError("explicit_disposable_agent_turn_required")
    if type(model) is not str or not MODEL.fullmatch(model):
        raise NativeError("invalid_model")
    rows=_rows(call(service,port,"/v1/models"),"data")
    if model not in [r.get("id") for r in rows]:
        raise NativeError("model_not_advertised")
    # Synthetic prompt only. Upstream internal tools must be disabled by host.
    value=call(service,port,"/v1/chat/completions",{"model":model,
        "messages":[{"role":"user","content":"Reply with the single word HARU. Do not use tools."}],
        "stream":False,"max_tokens":32})
    rows=_rows(value,"choices")
    if len(rows)!=1 or rows[0].get("finish_reason")!="stop":
        raise NativeError("incomplete_response")
    msg=rows[0].get("message")
    if type(msg) is not dict or msg.get("tool_calls") or type(msg.get("content")) is not str:
        raise NativeError("invalid_response")
    return {"status":"native_response_validated","expected_word":msg["content"].strip()=="HARU"}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("service",choices=sorted(SERVICES))
    p.add_argument("--port",required=True,type=int)
    p.add_argument("--confirm-disposable-isolated-host",action="store_true")
    p.add_argument("--fixture-model")
    p.add_argument("--allow-synthetic-agent-turn",action="store_true")
    p.add_argument("--fixture-memory-search",action="store_true")
    a=p.parse_args()
    try:
        if a.fixture_model and a.fixture_memory_search:
            raise NativeError("ambiguous_mode")
        if a.fixture_model:
            result=agent_fixture(a.service,a.port,a.fixture_model,
                isolated=a.confirm_disposable_isolated_host,allow_turn=a.allow_synthetic_agent_turn)
        elif a.fixture_memory_search:
            if a.service!="Mem0": raise NativeError("unsupported_mode")
            result=memory_search(a.port,isolated=a.confirm_disposable_isolated_host)
        else:
            result=inspect(a.service,a.port,isolated=a.confirm_disposable_isolated_host)
        print(json.dumps({"service":a.service,**result}))
        return 0
    except NativeError as e:
        print(json.dumps({"service":a.service,"status":"blocked_or_failed","code":str(e)}))
        return 1

if __name__=="__main__":
    raise SystemExit(main())
