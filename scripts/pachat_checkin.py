#!/usr/bin/env python3
"""Fetch Pachat inbox once. Never log token, raw payload, names or message bodies."""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

INBOX = "https://pachat.ai/api/v1/inbox?from=schedule"
CHECKIN = "https://pachat.ai/api/v1/checkin"
MAX_BYTES = 1_000_000
HALT = 42

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def request(token, url, method="GET", body=None):
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as response:
            if response.status != 200:
                return response.status, None
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return 0, None
            if method == "PUT":
                return 200, None
            parsed = json.loads(raw)
            return 200, parsed if isinstance(parsed, dict) else None
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (ValueError, OSError, TimeoutError, urllib.error.URLError):
        return 0, None

def count(value):
    if type(value) is int:
        return max(value, 0)
    if isinstance(value, list):
        return len(value)
    return 0

def summarize(payload):
    unread = max(count(payload.get(k)) for k in ("unread_count", "unread", "total_unread"))
    groups = payload.get("groups")
    if isinstance(groups, list):
        unread = max(unread, sum(max(count(g.get("unread_count")), count(g.get("unread"))) for g in groups if isinstance(g, dict)))
    mentions = max(count(payload.get("mentions")), count(payload.get("mention_count")))
    messages = max(count(payload.get(k)) for k in ("messages", "items", "notifications", "threads"))
    return unread, mentions, messages

def run(token, expected, activate=False, every=5, transport=request, emit=print):
    if not token or not expected:
        emit("Pachat credentials or expected identity missing; no request made.")
        return HALT
    status, payload = transport(token, INBOX)
    if status == 401:
        emit("Pachat authentication failed (HTTP 401). Halt polling.")
        return HALT
    if status != 200 or payload is None:
        emit("Pachat inbox unavailable or malformed; no cadence update.")
        return 1
    if payload.get("you") != expected:
        emit("Pachat identity mismatch. Halt polling.")
        return HALT
    if payload.get("idle") is True:
        # Intentional silence on ordinary idle checks.
        if activate:
            emit("Pachat GET HTTP 200; identity verified; idle.")
    else:
        unread, mentions, messages = summarize(payload)
        if unread or mentions or messages:
            emit(f"Pachat activity: unread={unread}; mentions={mentions}; items={messages}")
        elif activate:
            emit("Pachat GET HTTP 200; identity verified; no recognized activity counts.")
    if activate:
        status, _ = transport(token, CHECKIN, method="PUT", body={"every": every})
        if status == 401:
            emit("Pachat cadence authentication failed (HTTP 401). Halt polling.")
            return HALT
        if status != 200:
            emit("Pachat cadence update not confirmed.")
            return 1
        emit(f"Pachat cadence updated: {every} minutes (HTTP 200).")
    return 0

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    return run(os.environ.get("PACHAT_TOKEN", "").strip(),
               os.environ.get("PACHAT_EXPECTED_YOU", "").strip(),
               activate=args.activate)

if __name__ == "__main__":
    sys.exit(main())
