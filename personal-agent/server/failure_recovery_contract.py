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
