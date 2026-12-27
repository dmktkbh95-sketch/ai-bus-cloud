"""Playwright reuse for isolated public-page inspection and signup previews.
Live browsing requires an independently provisioned public-only egress proxy.
This module does not submit forms, authenticate, or solve challenges.
"""
import hashlib
import json
import re
from urllib.parse import urlsplit, urljoin

MAX_HTML = 512 * 1024
MAX_TEXT = 12000
MAX_LINKS = 40


def origin(url):
    if not isinstance(url, str) or len(url) > 2048 or not url.isascii() or any(c.isspace() or not c.isprintable() for c in url):
        raise ValueError("invalid_url")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.port not in (None, 443)
            or "\\" in url or not re.fullmatch(r"[a-z0-9.-]+", parsed.hostname)
            or "." not in parsed.hostname or parsed.hostname.endswith(".local")
            or not re.search(r"[a-z]", parsed.hostname.rsplit(".", 1)[-1])):
        raise ValueError("https_public_domain_required")
    return "https://" + parsed.hostname


def inspect_html(html, url, *, playwright_factory=None):
    """Use upstream Playwright DOM parsing, with every network request blocked.
    Input is an already retrieved HTML snapshot, not an instruction.
    """
    origin(url)
    if not isinstance(html, str) or len(html.encode("utf-8")) > MAX_HTML:
        raise ValueError("html_size_limit")
    if playwright_factory is None:
        from playwright.sync_api import sync_playwright
        playwright_factory = sync_playwright
    with playwright_factory() as p:
        with p.chromium.launch(headless=True, chromium_sandbox=True) as browser:
            ctx = browser.new_context(java_script_enabled=False, service_workers="block",
                                      accept_downloads=False)
            try:
                ctx.route("**/*", lambda route: route.abort())
                page = ctx.new_page()
                page.set_default_timeout(5000)
                page.set_content(html, wait_until="domcontentloaded", timeout=5000)
                raw = page.locator("body").inner_text(timeout=5000)[:MAX_TEXT]
                links = []
                for element in page.locator("a[href]").all()[:MAX_LINKS]:
                    target = urljoin(url, element.get_attribute("href") or "")
                    try:
                        origin(target)
                    except ValueError:
                        continue
                    links.append({"url": target, "text": element.inner_text(timeout=5000)[:200]})
                forms = []
                for f in page.locator("form").all()[:5]:
                    action = urljoin(url, f.get_attribute("action") or url)
                    fields = []
                    for field in f.locator("input,select,textarea").all()[:30]:
                        kind = (field.get_attribute("type") or "text").lower()
                        name = (field.get_attribute("name") or "")[:100]
                        if kind in ("hidden", "submit", "button", "reset", "file", "image"):
                            continue
                        fields.append({"name": name, "type": kind,
                                       "required": field.get_attribute("required") is not None})
                    forms.append({"action": action, "method": (f.get_attribute("method") or "get").lower(),
                                  "fields": fields})
                return {"url": url, "title": page.title()[:200], "text": raw, "links": links,
                        "forms": forms, "sourceVerified": False, "externalActionPerformed": False}
            finally:
                ctx.close()


def browse(start_url, allowed_origins, fetch_public_html, *, max_pages=3, inspect=inspect_html):
    """Bounded same-origin traversal using a trusted host public-only fetch port.
    The host must enforce DNS/IP/redirect/body limits and robots/site policies.
    No model may supply this port. Never follows form actions or query links.
    """
    start = origin(start_url)
    allowed = frozenset(allowed_origins)
    if start not in allowed or type(max_pages) is not int or not 1 <= max_pages <= 5:
        raise ValueError("browser_scope_invalid")
    pending, seen, pages = [start_url], set(), []
    while pending and len(pages) < max_pages:
        url = pending.pop(0)
        if url in seen or origin(url) != start:
            continue
        seen.add(url)
        html = fetch_public_html(url, max_bytes=MAX_HTML, timeout=5, allow_redirects=False)
        page = inspect(html, url)
        if page.get("url") != url or page.get("externalActionPerformed") is not False:
            raise ValueError("invalid_snapshot")
        pages.append(page)
        for link in page.get("links", [])[:MAX_LINKS]:
            target = link.get("url")
            try:
                parts = urlsplit(target)
                # GET links can also cause side effects. Restrict automatic
                # follow-ups to public information paths, never account actions.
                path = parts.path.lower().rstrip("/")
                info = path in ("/", "/about", "/help", "/faq", "/docs", "/privacy", "/terms")
                if origin(target) == start and info and not parts.query and not parts.fragment and target not in seen:
                    pending.append(target)
            except (TypeError, ValueError):
                continue
    return {"pages": pages, "externalActionPerformed": False, "formSubmissionAuthorized": False}


def signup_preview(snapshot, form_index):
    """A reviewable plan, never a submission. No field values or credentials."""
    if type(form_index) is not int or form_index < 0:
        raise ValueError("invalid_form_index")
    form = snapshot["forms"][form_index]
    if origin(form["action"]) != origin(snapshot["url"]) or form["method"] != "post":
        raise ValueError("unsupported_signup_form")
    plan = {"site": origin(snapshot["url"]), "page": snapshot["url"],
            "action": form["action"], "fields": form["fields"], "method": "post"}
    digest = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"plan": plan, "planDigest": digest, "status": "awaiting_user_approval",
            "submitted": False, "executionAuthorized": False}
