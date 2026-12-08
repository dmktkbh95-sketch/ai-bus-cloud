"""Bounded retry policy for independent worker ticks; no replay of external effects."""
from dataclasses import dataclass

@dataclass
class TickBackoff:
    minimum: int = 5
    maximum: int = 300
    failures: int = 0

    def delay(self, state):
        if state == "blocked":
            self.failures = min(self.failures + 1, 16)
            return min(self.maximum, self.minimum * 2 ** (self.failures - 1))
        self.failures = 0
        return self.minimum if state in ("completed", "awaiting_review") else 30
