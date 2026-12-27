import sqlite3
import unittest
from credential_approval_gate import consume, init_prototype

class GateTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        init_prototype(self.db)
        self.db.execute("INSERT INTO credential_approvals VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("a","u","acct","ref","https://example.test","login",100,0,"j",1,"approved"))
        self.db.commit()
        self.kw=dict(principal="u",account="acct",job="j",revision=1,destination="https://example.test/login",purpose="login",now=99)
    def tearDown(self): self.db.close()
    def call(self,aid="a",**kw): return consume(self.db,aid,**dict(self.kw,**kw))
    def test_replay(self):
        self.assertEqual(self.call(),"ref")
        self.assertIsNone(self.call())
    def test_forged(self): self.assertIsNone(self.call("fake"))
    def test_owner(self): self.assertIsNone(self.call(principal="other"))
    def test_account(self): self.assertIsNone(self.call(account="other"))
    def test_job(self): self.assertIsNone(self.call(job="other"))
    def test_revision(self): self.assertIsNone(self.call(revision=2))
    def test_origin(self): self.assertIsNone(self.call(destination="https://evil.test"))
    def test_expiry(self): self.assertIsNone(self.call(now=100))
    def test_purpose(self): self.assertIsNone(self.call(purpose="submit"))
