"""Pure advisory usage check for the canonical local workload.

Inputs must be authenticated, current usage counters supplied by the caller.
A True return is not permission to spend, reserve, call a provider or dispatch.
"""

def usage_allowed(day, month, cost):
    """Return whether exact nonnegative integer counters fit both fixed bounds."""
    if any(type(value) is not int or value < 0 for value in (day, month, cost)):
        return False
    return day + cost <= 2000 and month + cost <= 30000
