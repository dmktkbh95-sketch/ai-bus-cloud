"""Host-invoked, loopback-only service adapters; not a model tool or auto-start.
The host must run reviewed local services with network egress disabled.
No credentials, discovery of arbitrary URLs, redirects, writes to vector stores,
or fallback to cloud providers. A loopback address alone does not prove locality.
"""
import argparse
import http.client
import json
import re

MAX_BYTES = 1024 * 1024
COMPAT = frozenset({"llama.cpp", "vLLM", "MLX-LM"})
SERVICES = COMPAT | {"Ollama", "Qdrant", "Open WebUI"}
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}\Z")
FIXTURE = "Reply with the single word HARU."

class ServiceError(Exception):
    pass

def request(port, path, body=None, timeout=30):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ServiceError("invalid_port")
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ServiceError("invalid_timeout")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        raw = None if body is None else json.dumps(body, allow_nan=False).encode()
        conn.request("GET" if raw is None else "POST", path, body=raw,
                     headers={"Accept":"application/json","Content-Type":"application/json",
                              "Connection":"close"})
        response = conn.getresponse()
        if response.status != 200:
            raise ServiceError("http_error")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ServiceError("response_too_large")
        value = json.loads(data)
        if type(value) is not dict:
            raise ServiceError("invalid_response")
        return value
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise ServiceError("transport_or_json_error") from None
    finally:
        conn.close()

def probe(service, port, call=request):
    if service == "Ollama":
        value = call(port, "/api/tags")
        rows = value.get("models")
        if type(rows) is not list:
            raise ServiceError("invalid_model_list")
        return {"model_count": len(rows)}
    if service in COMPAT:
        rows = call(port, "/v1/models").get("data")
        if type(rows) is not list:
            raise ServiceError("invalid_model_list")
        return {"model_count": len(rows)}
    if service == "Qdrant":
        value = call(port, "/collections").get("result")
        if type(value) is not dict or type(value.get("collections")) is not list:
            raise ServiceError("invalid_collection_list")
        return {"collection_count": len(value["collections"])}
    if service == "Open WebUI":
        value = call(port, "/health")
        if value.get("status") is not True:
            raise ServiceError("unhealthy")
        return {"healthy": True}
    raise ServiceError("unsupported_service")

def infer_fixture(service, port, model, call=request):
    # Explicit fixed synthetic prompt only. Host verifies model provenance/egress.
    if service not in COMPAT | {"Ollama"}:
        raise ServiceError("not_inference_service")
    if type(model) is not str or not MODEL.fullmatch(model) or "cloud" in model.lower():
        raise ServiceError("invalid_local_model")
    messages = [{"role":"user","content":FIXTURE}]
    if service == "Ollama":
        rows = call(port, "/api/tags").get("models")
        if type(rows) is not list or not any(type(x) is dict and x.get("name")==model
                and not x.get("remote_host") and not x.get("remote_model") for x in rows):
            raise ServiceError("model_not_locally_listed")
        result = call(port, "/api/chat", {"model":model,"messages":messages,
                       "stream":False,"options":{"num_predict":32}})
        msg = result.get("message")
        if result.get("done") is not True or type(msg) is not dict:
            raise ServiceError("incomplete_response")
        text = msg.get("content")
    else:
        rows = call(port, "/v1/models").get("data")
        if type(rows) is not list or not any(type(x) is dict and x.get("id")==model for x in rows):
            raise ServiceError("model_not_listed")
        result = call(port, "/v1/chat/completions", {"model":model,"messages":messages,
                      "stream":False,"max_tokens":32})
        choices = result.get("choices")
        if type(choices) is not list or len(choices)!=1 or type(choices[0]) is not dict:
            raise ServiceError("invalid_choices")
        choice = choices[0]
        msg = choice.get("message")
        if choice.get("finish_reason") != "stop" or type(msg) is not dict:
            raise ServiceError("incomplete_response")
        text = msg.get("content")
    if type(text) is not str or not text.strip():
        raise ServiceError("empty_response")
    return {"nonempty":True,"expected_word":text.strip()=="HARU"}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("service", choices=sorted(SERVICES))
    p.add_argument("--port", required=True, type=int)
    p.add_argument("--fixture-model")
    p.add_argument("--confirm-local-egress-blocked", action="store_true")
    args = p.parse_args()
    try:
        if not args.confirm_local_egress_blocked:
            raise ServiceError("host_confirmation_required")
        result = (infer_fixture(args.service,args.port,args.fixture_model)
                  if args.fixture_model else probe(args.service,args.port))
        print(json.dumps({"service":args.service,"status":"response_validated",
                          "result":result,"production_enabled":False}))
        return 0
    except ServiceError as exc:
        print(json.dumps({"service":args.service,"status":"blocked_or_failed","code":str(exc)}))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
