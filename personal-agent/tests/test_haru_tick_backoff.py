import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from haru_tick_backoff import TickBackoff

class TickBackoffTest(unittest.TestCase):
    def test_bounded_and_reset(self):
        p = TickBackoff()
        self.assertEqual([p.delay("blocked") for _ in range(4)], [5,10,20,40])
        for _ in range(20):
            self.assertLessEqual(p.delay("blocked"), 300)
        self.assertEqual(p.delay("awaiting_review"), 5)
        self.assertEqual(p.delay("blocked"), 5)
        self.assertEqual(p.delay("idle"), 30)
