import sqlite3
import tempfile
import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import dev_followup as d

class Loop(unittest.TestCase):
    def test_restart_and_idempotency(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"dev.db"
            c=sqlite3.connect(p)
            d.init(c); d.seed(c,"cycle1")
            self.assertEqual(d.pending(c,"cycle1"),("review_candidate",))
            self.assertEqual(d.complete(c,"cycle1","review_candidate","a"*64,verified=True),("regression_gate",))
            c.close()
            c=sqlite3.connect(p)
            self.assertEqual(d.pending(c,"cycle1"),("regression_gate",))
            self.assertEqual(d.complete(c,"cycle1","review_candidate","a"*64,verified=True),())
            with self.assertRaises(ValueError): d.complete(c,"cycle1","review_candidate","b"*64,verified=True)
            self.assertEqual(d.complete(c,"cycle1","regression_gate","b"*64,verified=False),())
            self.assertEqual(d.pending(c,"cycle1"),())
            with self.assertRaises(ValueError): d.complete(c,"cycle1","private_host_check","c"*64,verified=True)
            c.close()
    def test_finite(self):
        c=sqlite3.connect(":memory:")
        d.init(c); d.seed(c,"cycle2")
        for task in d.NEXT:
            self.assertEqual(d.pending(c,"cycle2"),(task,))
            d.complete(c,"cycle2",task,"a"*64,verified=True)
        self.assertEqual(d.pending(c,"cycle2"),())
        d.seed(c,"cycle2")
        self.assertEqual(d.pending(c,"cycle2"),())
        c.close()

if __name__=="__main__": unittest.main()
