import sys,sqlite3,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import collaboration_pilot as p
class Pilot(unittest.TestCase):
    def test_review_roundtrip(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"pilot.db"
            calls=[]
            def adapter(provider,messages):
                calls.append(provider)
                if provider=="gemini": return "Test duplicate IDs."
                self.assertIn("Test duplicate IDs.",messages[1]["content"])
                return "Also test concurrent duplicates."
            with sqlite3.connect(path) as c:
                p.init(c)
                self.assertEqual(p.run_cycle(c,"a",adapter)["calls"],0)
                r=p.run_cycle(c,"a",adapter,enabled=True)
                self.assertEqual(r["state"],"submitted")
                self.assertFalse(r["verified"])
                self.assertEqual(calls,["gemini","groq"])
            with sqlite3.connect(path) as c:
                self.assertEqual(p.run_cycle(c,"a",adapter,enabled=True)["calls"],0)
    def test_unknown_failure_no_replay(self):
        c=sqlite3.connect(":memory:")
        p.init(c)
        def fail(*args): raise TimeoutError()
        r=p.run_cycle(c,"b",fail,enabled=True)
        self.assertEqual(r["state"],"review_required")
        self.assertEqual(r["calls"],1)
        self.assertEqual(p.run_cycle(c,"b",fail,enabled=True)["calls"],0)
    def test_restart_incomplete_no_replay(self):
        c=sqlite3.connect(":memory:")
        p.init(c)
        with c: c.execute("INSERT INTO collaboration_pilot VALUES('c','started',NULL,NULL,NULL,NULL)")
        self.assertEqual(p.run_cycle(c,"c",lambda *_:self.fail("unexpected call"),enabled=True)["calls"],0)
if __name__=="__main__": unittest.main()
