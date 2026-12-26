"""Bounded, read-only Gmail history collection for an already authorized adapter.

The caller must authenticate and bind the adapter to a personal mailbox owner.
This module neither establishes OAuth nor independently proves that binding.
The callback gets only a fixed Gmail history.list query, must provide an HTTP
status and parsed JSON, and must enforce its own network deadline. No state is
advanced by this function; the consumer can separately commit the verified chain.
"""
from copy import deepcopy
from gmail_history_cursor import MAX_PAGES, _history, _owner, _report, _token, current_cursor, plan_history

HISTORY_FIELDS = (
    "historyId,nextPageToken,history(id,messages(id,threadId),"
    "messagesAdded(message(id,threadId)),messagesDeleted(message(id,threadId)),"
    "labelsAdded(message(id,threadId),labelIds),"
    "labelsRemoved(message(id,threadId),labelIds))"
)

def collect_history(con, owner, bound_owner, fetch_page, *, max_pages=MAX_PAGES):
    """Collect only validated metadata pages; never retry or move the cursor.

    A successful result is a planning candidate, not verified consumption. Use
    the separate cursor commit contract after the consumer has durable evidence.
    """
    _owner(owner)
    _owner(bound_owner)
    if owner != bound_owner:
        raise ValueError("adapter_owner_mismatch")
    if type(max_pages) is not int or not 1 <= max_pages <= MAX_PAGES:
        raise ValueError("invalid_page_budget")
    if not callable(fetch_page):
        raise ValueError("read_adapter_required")
    start = current_cursor(con, owner)
    if start is None:
        return _report("initial_sync_required", None)
    pages = []
    next_token = None
    for _ in range(max_pages):
        if current_cursor(con, owner) != start:
            return _report("stale_cursor", start)
        query = {"userId": "me", "startHistoryId": start, "maxResults": 100,
                 "fields": HISTORY_FIELDS}
        if next_token is not None:
            query["pageToken"] = next_token
        try:
            result = fetch_page(**query)
        except Exception:
            # Never propagate provider exception contents (may contain credentials).
            return _report("transport_failed", start)
        if current_cursor(con, owner) != start:
            return _report("stale_cursor", start)
        if type(result) is not tuple or len(result) != 2:
            return _report("invalid_response", start)
        status, body = result
        # Error responses may contain sensitive diagnostic data. Never handle or keep them.
        pages.append({"requestPageToken": next_token, "httpStatus": status,
                      "response": body if type(status) is int and status == 200 else None})
        try:
            report = plan_history(start, pages)
        except ValueError:
            return _report("invalid_response", start)
        if report["state"] == "complete_candidate":
            # Only a fully validated metadata-only chain is exposed for durable consumption.
            return {**report, "candidate_pages": deepcopy(pages)}
        if report["state"] != "needs_page":
            return report
        next_token = report["next_page_token"]
    return report


def google_history_reader(service):
    """Adapt an already authorized Google API client; no discovery/auth here.

    The client owner and HTTP deadline must be established by the trusted
    caller. The adapter exposes just the fixed history.list method, does not
    call any other service methods, and disables client's automatic retries.
    """
    def fetch(**query):
        required = {"userId", "startHistoryId", "maxResults", "fields"}
        if (set(query) - (required | {"pageToken"}) or not required <= set(query)
                or query["userId"] != "me" or type(query["maxResults"]) is not int
                or query["maxResults"] != 100 or query["fields"] != HISTORY_FIELDS):
            raise ValueError("fixed_read_query_required")
        _history(query["startHistoryId"])
        _token(query.get("pageToken"))
        try:
            result = service.users().history().list(**query).execute(num_retries=0)
        except Exception as exc:
            status = getattr(getattr(exc, "resp", None), "status", None)
            if type(status) is int and 400 <= status <= 599:
                return status, None
            raise RuntimeError("history_transport_failed") from None
        return 200, result
    return fetch
