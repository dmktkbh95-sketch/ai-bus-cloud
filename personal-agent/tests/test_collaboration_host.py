import os,sys,sqlite3,unittest,json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import collaboration_pilot as p
import collaboration_host as h
class Provider:
    def __init__(self): self.calls=[]
    def chat(self,context,provider):
        self.calls.append((provider,context))
        return {"provider":provider,"external":True,"reply":"Synthetic review candidate."}
class Host(unittest.TestCase):
    def test_disabled(self):
        provider=Provider()
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(PermissionError):
                h.ProviderBridge(provider)("gemini",[{"role":"user","content":p.TASK}])
        self.assertEqual(provider.calls,[])
    def test_context_and_order(self):
        provider=Provider()
        con=sqlite3.connect(":memory:")
        p.init(con)
        with patch.dict(os.environ,{"HARU_DEV_FREE_ONLY_CONFIRMED":"1","HARU_ALLOW_EXTERNAL":"1"},clear=True):
            bridge=h.ProviderBridge(provider)
            r=p.run_cycle(con,"test",bridge,enabled=True)
            self.assertEqual(r["state"],"submitted")
            self.assertFalse(r["verified"])
            self.assertEqual([x[0] for x in provider.calls],["gemini","groq"])
            self.assertTrue(all(x[1]["memories"]==[] for x in provider.calls))
            self.assertEqual(p.run_cycle(con,"test",bridge,enabled=True)["calls"],0)
    def test_journal(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp).resolve()
            journal=d/"collaboration-pilot.db"
            self.assertEqual(h.private_journal(str(journal)),str(journal))
            with self.assertRaises(ValueError): h.private_journal(str(d/"app.db"))
            target=d/"other"
            target.touch()
            journal.symlink_to(target)
            with self.assertRaises(PermissionError): h.private_journal(str(journal))
            journal.unlink()
            d.chmod(0o755)
            with self.assertRaises(PermissionError): h.private_journal(str(journal))
if __name__=="__main__": unittest.main()
