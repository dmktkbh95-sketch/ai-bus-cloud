"""Synthetic-only loopback inference benchmark. No production dispatch.

Use only inside an owner-verified no-egress environment. The local service can
itself forward requests; loopback alone does not prove the service is offline.
"""
import argparse
import http.client
import json
import time

ENDPOINTS = {"ollama": (11434, "/api/chat"),
             "sglang": (30000, "/v1/chat/completions"),
             "litellm": (4000, "/v1/chat/completions")}
MAX_RESPONSE = 1024 * 1024
MESSAGES = [{"role": "user", "content": "Return exactly the integer 7."}]

def benchmark(backend, model, *, isolated=False, connection=http.client.HTTPConnection):
    if isolated is not True:
        raise ValueError("verified_no_egress_required")
    if backend not in ENDPOINTS or not isinstance(model, str) or not model.strip() or len(model) > 160:
        raise ValueError("invalid_backend_or_model")
    port, path = ENDPOINTS[backend]
    payload = {"model": model, "messages": MESSAGES, "stream": False}
    if backend == "ollama":
        payload.update(options={"num_predict": 16, "temperature": 0}, keep_alive=120)
    else:
        payload.update(max_tokens=16, temperature=0)
    started = time.monotonic()
    conn = connection("127.0.0.1", port, timeout=60)
    try:
        conn.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError("local_backend_http_failure")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError("response_limit")
        data = json.loads(raw)
    finally:
        conn.close()
    if backend == "ollama":
        if data.get("done") is not True or data.get("model") != model:
            raise ValueError("incomplete_or_wrong_model")
        answer = data.get("message", {}).get("content")
        if data.get("done_reason") == "length":
            raise ValueError("truncated")
        usage = {"input_tokens": data.get("prompt_eval_count"), "output_tokens": data.get("eval_count"),
                 "load_ns": data.get("load_duration"), "generation_ns": data.get("eval_duration")}
    else:
        choices = data.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or choices[0].get("finish_reason") != "stop":
            raise ValueError("incomplete_completion")
        answer = choices[0].get("message", {}).get("content")
        usage = {"input_tokens": data.get("usage", {}).get("prompt_tokens"),
                 "output_tokens": data.get("usage", {}).get("completion_tokens")}
    if not isinstance(answer, str) or answer.strip() != "7":
        raise ValueError("synthetic_fixture_failed")
    return {"backend": backend, "elapsed_seconds": round(time.monotonic()-started, 6),
            "metrics": {k: v for k, v in usage.items() if type(v) is int and v >= 0},
            "fixture_passed": True, "production_enabled": False}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("backend", choices=tuple(ENDPOINTS))
    p.add_argument("--model", required=True)
    p.add_argument("--verified-no-egress", action="store_true")
    args = p.parse_args()
    print(json.dumps(benchmark(args.backend, args.model, isolated=args.verified_no_egress), sort_keys=True))

if __name__ == "__main__":
    main()
