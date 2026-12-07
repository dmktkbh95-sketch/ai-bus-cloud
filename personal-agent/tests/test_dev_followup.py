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


class Successor(unittest.TestCase):
    def finish(self,c,cycle):
        for i,task in enumerate(d.NEXT):
            d.complete(c,cycle,task,str(i+1)*64,verified=True)
    def test_successor_restart_and_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"dev.db"
            with sqlite3.connect(p) as c:
                d.init(c); d.seed(c,"first")
                self.finish(c,"first")
                self.assertTrue(d.admit_next_cycle(c,"first","second","a"*64,reviewed=True))
            c.close()
            with sqlite3.connect(p) as c:
                self.assertEqual(d.pending(c,"second"),("review_candidate",))
                self.assertFalse(d.admit_next_cycle(c,"first","second","a"*64,reviewed=True))
                with self.assertRaises(ValueError):
                    d.admit_next_cycle(c,"first","third","b"*64,reviewed=True)
                self.finish(c,"second")
                with self.assertRaises(ValueError):
                    d.admit_next_cycle(c,"second","third","a"*64,reviewed=True)
                self.assertTrue(d.admit_next_cycle(c,"second","third","b"*64,reviewed=True))
            c.close()
    def test_incomplete_blocked_or_unreviewed(self):
        with sqlite3.connect(":memory:") as c:
            d.init(c); d.seed(c,"first")
            with self.assertRaises(ValueError):
                d.admit_next_cycle(c,"first","second","a"*64,reviewed=True)
            d.complete(c,"first","review_candidate","a"*64,verified=False)
            with self.assertRaises(ValueError):
                d.admit_next_cycle(c,"first","second","a"*64,reviewed=True)
            d.seed(c,"ready"); self.finish(c,"ready")
            for target,digest,reviewed in [("ready","a"*64,True),("next","x",True),("next","a"*64,False),("first","a"*64,True)]:
                with self.assertRaises(ValueError):
                    d.admit_next_cycle(c,"ready",target,digest,reviewed=reviewed)
            self.assertEqual(d.pending(c,"next"),())

if __name__=="__main__": unittest.main()
