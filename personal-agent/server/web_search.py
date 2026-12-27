"""Explicit-user web search via an operator-configured local SearXNG.
No model-generated search, automatic fallback, paid API or page fetching.
The operator must verify downstream engines do not incur API charges.
"""
import http.client
import json
import os
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

PREFIX = "웹 검색:"
MAX_QUERY = 300
MAX_BYTES = 512 * 1024
MAX_RESULTS = 5
_lock = threading.Lock()
_last = None


class SearchError(Exception):
    def __init__(self, code, status, message):
        super().__init__(message)
        self.code, self.status = code, status


def settings():
    enabled = (os.getenv("HARU_WEB_SEARCH_ENABLED") == "1"
               and os.getenv("HARU_WEB_SEARCH_FREE_ENGINES_VERIFIED") == "1")
    try:
        port = int(os.getenv("HARU_SEARXNG_PORT", "8888"))
    except ValueError:
        port = 0
    return enabled and 1 <= port <= 65535, port


def status():
    enabled, _ = settings()
    return {"configured": enabled, "provider": "searxng",
            "explicitUserQueryOnly": True, "liveVerified": False}


def explicit_query(message):
    if isinstance(message, str) and message.startswith(PREFIX):
        return message[len(PREFIX):].strip()
    return None


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    return " ".join("".join(c if c.isprintable() else " " for c in value[:limit * 2]).split())[:limit]


def normalize_results(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise SearchError("search_invalid_response", 502, "검색 결과 형식이 올바르지 않아요.")
    results, seen = [], set()
    for item in payload["results"]:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or len(url) > 2000 or not url.isascii() or any(c.isspace() or not c.isprintable() for c in url):
            continue
        try:
            parsed = urlsplit(url)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname
                    or parsed.username is not None or parsed.password is not None
                    or "\\" in url):
                continue
        except ValueError:
            continue
        title = _text(item.get("title"), 200)
        if not title or url in seen:
            continue
        seen.add(url)
        results.append({"title": title, "url": url, "snippet": _text(item.get("content"), 500),
                        "sourceVerified": False})
        if len(results) >= MAX_RESULTS:
            break
    return results


def search(query):
    global _last
    if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY or any(not c.isprintable() for c in query):
        raise SearchError("search_invalid_query", 400, "검색어는 한 줄, 300자 이내로 입력해 주세요.")
    enabled, port = settings()
    if not enabled:
        raise SearchError("search_not_configured", 503, "웹 검색 서버가 아직 활성화되지 않았어요.")
    if not _lock.acquire(blocking=False):
        raise SearchError("search_busy", 429, "다른 검색이 진행 중이에요.")
    conn = None
    try:
        now = time.monotonic()
        if _last is not None and now - _last < 2:
            raise SearchError("search_rate_limited", 429, "잠시 후 다시 검색해 주세요.")
        _last = now
        # Fixed numeric loopback host; no proxy, redirects, cookies or credentials.
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        body = urlencode({"q": query.strip(), "format": "json", "language": "ko-KR", "safesearch": 1})
        conn.request("POST", "/search", body=body,
                     headers={"Content-Type": "application/x-www-form-urlencoded",
                              "Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200 or "application/json" not in (response.getheader("Content-Type") or "").lower():
            raise SearchError("search_upstream_error", 502, "검색 서버에서 정상 응답을 받지 못했어요.")
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise SearchError("search_response_too_large", 502, "검색 응답 크기 한도를 넘었어요.")
        results = normalize_results(json.loads(raw))
        return {"status": "retrieved", "provider": "searxng",
                "retrievedAt": datetime.now(timezone.utc).isoformat(), "results": results,
                "fullPagesVerified": False}
    except SearchError:
        raise
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise SearchError("search_unavailable", 502, "검색 서버에 연결하거나 결과를 읽지 못했어요.") from None
    finally:
        if conn is not None:
            conn.close()
        _lock.release()


def format_reply(outcome):
    rows = outcome["results"]
    if not rows:
        return "검색 결과가 없어요. 다른 검색어로 시도해 주세요."
    lines = ["웹 검색 결과 (검색 요약이며 원문 사실 검증 전):"]
    for i, row in enumerate(rows, 1):
        lines.extend(["", f"[{i}] {row['title']}", row["url"], row["snippet"]])
    return "\n".join(lines)
