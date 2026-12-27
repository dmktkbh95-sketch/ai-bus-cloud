"""Normalize an observed delivery label without inferring delivery or sending.

Only exact plain strings are accepted; the shared receipt vocabulary is
used without manufacturing evidence.
"""
from delivery_receipts import STATES


def normalize_delivery_status(status):
    return status if type(status) is str and status in STATES else "unknown"
