"""HARU read-only runtime readiness gate. Python stdlib; no external API calls."""
import argparse
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def inspect(port, token, model):
    if not 1 <= port <= 65535 or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}", model):
        raise ValueError("invalid port or model")
    result = {"schema": "haru-runtime-readiness-v1", "at": datetime.now(timezone.utc).isoformat(),
              "scope": "read_only_server_reported_health", "checks": {}, "ready": False,
              "actual_inference_verified": False}
    checks = result["checks"]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    url = f"http://127.0.0.1:{port}/api/health"

    def request(auth):
        headers = {"Accept": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + auth
        try:
            with opener.open(urllib.request.Request(url, headers=headers), timeout=10) as response:
                raw = response.read(262145)
                if len(raw) > 262144:
                    return response.status, None
                try:
                    return response.status, json.loads(raw)
                except (ValueError, UnicodeError):
                    return response.status, None
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            return code, None
        except (OSError, ValueError):
            return None, None

    status, body = request(token)
    checks["health_authenticated"] = status == 200 and isinstance(body, dict) and body.get("ok") is True and body.get("app") == "haru"
    if not checks["health_authenticated"]:
        result["http_status"] = status
        return result
    def obj(value):
        return value if isinstance(value, dict) else {}
    policy = obj(body.get("policy"))
    checks["external_disabled"] = policy.get("externalAllowed") is False
    checks["database"] = obj(body.get("db")).get("ok") is True
    checks["auth_required"] = bool(token) and policy.get("tokenRequired") is True and request("")[0] == 401
    providers = obj(body.get("providers"))
    ollama = obj(providers.get("ollama"))
    checks["ollama_reachable"] = ollama.get("reachable") is True
    models = ollama.get("models")
    checks["requested_model_installed"] = isinstance(models, list) and model in models
    result["ready"] = all(checks.values())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    try:
        report = inspect(args.port, os.environ.get("HARU_TOKEN", ""), args.model)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
