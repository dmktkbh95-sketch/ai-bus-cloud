def retry_reason(idempotent, transient, attempts, limit):
    """Return the first reason that determines whether a failed action can retry."""
    if idempotent is not True:
        return "unsafe"
    if transient is not True:
        return "permanent"
    if type(attempts) is not int or type(limit) is not int or not 0 <= attempts < limit:
        return "exhausted"
    return "retry"


def should_retry(idempotent, transient, attempts, limit):
    """Return whether a safe retry remains available."""
    return retry_reason(idempotent, transient, attempts, limit) == "retry"


def http_recovery_reason(status, *, idempotent, attempts, limit, timed_out=False):
    """Classify a failed request without dispatching or consuming quota."""
    if timed_out is True:
        return "quarantine"
    if type(status) is not int or not 400 <= status <= 599:
        return "unknown"
    if status in (402, 408, 429, 504):
        return "quarantine"
    if timed_out is not False:
        return "unknown"
    return retry_reason(idempotent, status in (502, 503), attempts, limit)
