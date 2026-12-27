"""Pure advisory parallel assignment ceiling; grants no lease.

The caller must obtain authenticated counters and enforce real resource,
policy, and atomic lease gates before assigning any work.
"""


def parallel_team_capacity(max_workers, active_leases, ready_tasks):
    """Bound assignments by ready demand and remaining nonnegative slots."""
    counters = (max_workers, active_leases, ready_tasks)
    if any(type(value) is not int or value < 0 for value in counters):
        return 0
    return min(ready_tasks, max(0, max_workers - active_leases))
