"""Opt-in public HTML reader using upstream urllib3, Trafilatura and Playwright.
Only explicit user URLs on operator-approved origins; no login, writes, redirects,
query parameters, cookies, credentials, auto provider calls or raw HTML execution.
A deployment must still enforce network egress policy independently.
"""
import ipaddress
import os
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit
from oss_browser_worker import browse, inspect_html, origin, MAX_HTML

PREFIX = "웹 탐색:"
_lock = threading.Lock()
_last = None


class ReaderError(Exception):
    def __init__(self, code, status=503):
        super().__init__(code)
        self.code, self.status = code, status


def allowed_origins():
    if os.getenv("HARU_PUBLIC_READER_ENABLED") != "1":
        return frozenset()
    try:
        return frozenset(origin(x.strip()) for x in
                         os.getenv("HARU_PUBLIC_READER_ORIGINS", "").split(",") if x.strip())
    except ValueError:
        return frozenset()


def status():
    return {"configured": bool(allowed_origins()), "explicitUserUrlOnly": True,
            "engines": ["urllib3", "trafilatura", "playwright"],
            "liveVerified": False, "formSubmissionAuthorized": False}


def explicit_url(message):
    if isinstance(message, str) and message.startswith(PREFIX):
        return message[len(PREFIX):].strip()
    return None


def _validate_url(url, allowed):
    try:
        site = origin(url)
        parsed = urlsplit(url)
        if site not in allowed or parsed.query or parsed.fragment:
            raise ValueError("scope")
        if any(x in parsed.path.lower() for x in
               ("%","logout","signout","delete","remove","unsubscribe","checkout","purchase","payment","confirm","reset","register","signup")):
            raise ValueError("action_path")
    except (TypeError, ValueError):
        raise ReaderError("reader_scope_denied", 400) from None
    return parsed


def _public_ip(host, resolve=socket.getaddrinfo):
    rows = resolve(host, 443, type=socket.SOCK_STREAM)
    if not rows or len(rows) > 64:
        raise ReaderError("reader_dns_denied", 400)
    addresses = []
    for row in rows:
        try:
            address = row[4][0]
            if not isinstance(address, str) or "%" in address:
                raise ValueError("invalid DNS address")
            ip = ipaddress.ip_address(address)
        except (IndexError, TypeError, ValueError):
            raise ReaderError("reader_dns_denied", 400) from None
        if (not ip.is_global or ip.is_private or ip.is_multicast or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or getattr(ip, "ipv4_mapped", None) is not None
                or getattr(ip, "is_site_local", False)):
            raise ReaderError("reader_dns_denied", 400)
        addresses.append(str(ip))
    return sorted(set(addresses))[0]


def fetch_public_html(url, *, max_bytes, timeout, allow_redirects, allowed=None,
                      resolve=socket.getaddrinfo, pool_factory=None):
    if allow_redirects is not False or type(max_bytes) is not int or not 1 <= max_bytes <= MAX_HTML:
        raise ReaderError("reader_limits_invalid", 400)
    if type(timeout) is not int or not 1 <= timeout <= 5:
        raise ReaderError("reader_limits_invalid", 400)
    parsed = _validate_url(url, allowed if allowed is not None else allowed_origins())
    host = parsed.hostname
    try:
        ip = _public_ip(host, resolve)
        if pool_factory is None:
            from urllib3 import HTTPSConnectionPool
            pool_factory = HTTPSConnectionPool
        # Connect to the validated numeric IP, not a second DNS lookup.
        # Keep the original DNS hostname for TLS certificate verification and SNI.
        pool = pool_factory(ip, port=443, server_hostname=host, assert_hostname=host,
                            ssl_context=ssl.create_default_context(), timeout=timeout,
                            maxsize=1, block=True)
        response = None
        try:
            response = pool.urlopen("GET", parsed.path or "/", assert_same_host=False,
                                    headers={"Host": host, "User-Agent": "HARU-public-reader/1.0",
                                             "Accept": "text/html", "Accept-Encoding": "identity"},
                                    retries=False, redirect=False, preload_content=False)
            if response.status != 200:
                raise ReaderError("reader_http_error", 502)
            content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if content_type != "text/html" or response.headers.get("Content-Encoding", "identity").strip().lower() != "identity":
                raise ReaderError("reader_content_type_denied", 502)
            data = response.read(max_bytes + 1, decode_content=False)
            if len(data) > max_bytes:
                raise ReaderError("reader_size_limit", 502)
            # UTF-8 only in this first bounded reader. No executable content.
            return data.decode("utf-8", errors="strict")
        finally:
            if response is not None:
                response.close()
            pool.close()
    except ReaderError:
        raise
    except ImportError:
        raise ReaderError("reader_dependency_missing") from None
    except Exception:
        raise ReaderError("reader_fetch_failed", 502) from None


def extract_snapshot(html, url):
    # Upstream extraction library is used on already retrieved bytes only.
    from trafilatura import extract
    snapshot = inspect_html(html, url)
    text = extract(html, url=url, include_comments=False, include_links=False,
                   include_images=False, include_tables=True)
    if isinstance(text, str) and text.strip():
        snapshot["text"] = text[:12000]
        snapshot["extraction"] = "trafilatura"
    else:
        snapshot["extraction"] = "playwright_dom"
    return snapshot


def read(url):
    global _last
    allowed = allowed_origins()
    if not allowed:
        raise ReaderError("reader_not_configured")
    _validate_url(url, allowed)
    if not _lock.acquire(blocking=False):
        raise ReaderError("reader_busy", 429)
    try:
        now = time.monotonic()
        if _last is not None and now - _last < 5:
            raise ReaderError("reader_rate_limited", 429)
        _last = now
        # Use the existing browser traversal implementation, not a new agent.
        # Only one user-selected page until site-level crawl rules are verified.
        result = browse(url, allowed, lambda u, **kw: fetch_public_html(u, allowed=allowed, **kw),
                        max_pages=1, inspect=extract_snapshot)
        result["liveRetrieved"] = True
        return result
    except ReaderError:
        raise
    except ImportError:
        raise ReaderError("reader_dependency_missing") from None
    except Exception:
        raise ReaderError("reader_inspection_failed", 502) from None
    finally:
        _lock.release()


def format_reply(result):
    lines = ["웹페이지 조회 결과 (외부 문서의 내용이며 사실 검증 전)"]
    for page in result["pages"]:
        lines.extend(["", page["url"], page["title"][:200], page["text"][:8000]])
    return "\n".join(lines)
