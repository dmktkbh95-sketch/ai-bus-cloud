import sys,sqlite3,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import dev_followup as d
import dev_mailbox as m

class Mailbox(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.path=Path(self.tmp.name)/"dev.db"
        self.c=sqlite3.connect(self.path)
        d.init(self.c); m.init(self.c); d.seed(self.c,"c1")
    def tearDown(self):
        self.c.close(); self.tmp.cleanup()
    def offer(self):
        return m.offer(self.c,"c1","review_candidate","deepseek","a"*64,actor="gpt")
    def test_persistent_offer(self):
        self.assertTrue(self.offer()); self.assertFalse(self.offer())
        self.c.close(); self.c=sqlite3.connect(self.path)
        self.assertFalse(self.offer())
        with self.assertRaises(ValueError):
            m.offer(self.c,"c1","review_candidate","gemini","a"*64,actor="gpt")
        with self.assertRaises(PermissionError):
            m.offer(self.c,"c1","review_candidate","gemini","a"*64,actor="buddy")
    def test_lease_fencing(self):
        self.offer()
        self.assertIsNone(m.claim(self.c,actor="gemini",now=10))
        x=m.claim(self.c,actor="deepseek",now=10,lease_seconds=10)
        self.assertIsNone(m.claim(self.c,actor="deepseek",now=11))
        token=x["lease_token"]
        self.assertFalse(m.heartbeat(self.c,"c1",x["task"],token,actor="buddy",now=11))
        self.assertFalse(m.submit(self.c,"c1",x["task"],"0"*64,"b"*64,actor="deepseek",now=11))
        self.assertTrue(m.heartbeat(self.c,"c1",x["task"],token,actor="deepseek",now=12,lease_seconds=10))
        self.assertTrue(m.submit(self.c,"c1",x["task"],token,"b"*64,actor="deepseek",now=21))
        self.assertFalse(m.submit(self.c,"c1",x["task"],token,"b"*64,actor="deepseek",now=21))
        self.assertEqual(m.status(self.c,"c1",actor="gpt",now=21)[0][2],"submitted")
        self.assertEqual(d.pending(self.c,"c1"),("review_candidate",))
        self.assertEqual(d.complete(self.c,"c1","review_candidate","c"*64,verified=True),("regression_gate",))
    def test_expiry_no_replay(self):
        self.offer()
        x=m.claim(self.c,actor="deepseek",now=10,lease_seconds=10)
        self.c.close(); self.c=sqlite3.connect(self.path)
        self.assertFalse(m.submit(self.c,"c1",x["task"],x["lease_token"],"b"*64,actor="deepseek",now=20))
        self.assertIsNone(m.claim(self.c,actor="deepseek",now=20))
        self.assertEqual(m.status(self.c,"c1",actor="gpt",now=20)[0][2],"review_required")
    def test_expired_slots_still_block_capacity(self):
        for cycle in ("c1","c2","c3"):
            d.seed(self.c,cycle)
            m.offer(self.c,cycle,"review_candidate","deepseek","a"*64,actor="gpt")
        first=m.claim(self.c,actor="deepseek",now=10,lease_seconds=5)
        second=m.claim(self.c,actor="deepseek",now=10,lease_seconds=5)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.c.close(); self.c=sqlite3.connect(self.path)
        self.assertIsNone(m.claim(self.c,actor="deepseek",now=16))
        self.assertEqual(m.status(self.c,"c1",actor="gpt",now=16)[0][2],"review_required")
        self.assertFalse(m.submit(self.c,"c1","review_candidate",first["lease_token"],"b"*64,actor="deepseek",now=16))
    def test_late_result_after_ledger_terminal(self):
        self.offer()
        x=m.claim(self.c,actor="deepseek",now=10)
        d.complete(self.c,"c1","review_candidate","c"*64,verified=False)
        self.assertFalse(m.heartbeat(self.c,"c1","review_candidate",x["lease_token"],actor="deepseek",now=11))
        self.assertFalse(m.submit(self.c,"c1","review_candidate",x["lease_token"],"b"*64,actor="deepseek",now=12))
        self.assertEqual(m.status(self.c,"c1",actor="gpt",now=12)[0][2],"review_required")
        self.assertEqual(d.pending(self.c,"c1"),())
    def test_concurrent_claim(self):
        self.offer()
        def take(_):
            with sqlite3.connect(self.path,timeout=5) as con:
                return m.claim(con,actor="deepseek",now=10)
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(x is not None for x in pool.map(take,range(4))),1)


    def test_review_binds_submission_and_is_idempotent(self):
        self.offer()
        with self.assertRaises(ValueError):
            m.review_submission(self.c,"c1","review_candidate","b"*64,"c"*64,actor="gpt",verified=True)
        x=m.claim(self.c,actor="deepseek",now=10)
        self.assertTrue(m.submit(self.c,"c1",x["task"],x["lease_token"],"b"*64,actor="deepseek",now=11))
        for digest,receipt in (("a"*64,"c"*64),("b"*64,"b"*64)):
            with self.assertRaises(ValueError):
                m.review_submission(self.c,"c1",x["task"],digest,receipt,actor="gpt",verified=True)
        with self.assertRaises(PermissionError):
            m.review_submission(self.c,"c1",x["task"],"b"*64,"c"*64,actor="deepseek",verified=True)
        self.assertEqual(m.review_submission(self.c,"c1",x["task"],"b"*64,"c"*64,actor="gpt",verified=True),("regression_gate",))
        self.assertEqual(m.review_submission(self.c,"c1",x["task"],"b"*64,"c"*64,actor="gpt",verified=True),())
        self.assertEqual(d.pending(self.c,"c1"),("regression_gate",))

if __name__=="__main__": unittest.main()
