import importlib.util
import pathlib
import unittest
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location("check", pathlib.Path(__file__).parents[1]/"scripts/pachat_checkin.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

class TestCheckin(unittest.TestCase):
    def execute(self, replies, activate=False, token="dummy", expected="test-agent"):
        out = []
        transport = Mock(side_effect=replies)
        code = check.run(token, expected, activate=activate, transport=transport, emit=out.append)
        return code, transport, out
    def test_idle_silent(self):
        code, t, out = self.execute([(200, {"you":"test-agent","idle":True})])
        self.assertEqual((code, t.call_count, out), (0,1,[]))
    def test_401_no_put(self):
        code,t,out=self.execute([(401,None)],True)
        self.assertEqual((code,t.call_count),(42,1))
        self.assertNotIn("dummy", " ".join(out))
    def test_mismatch_no_put(self):
        code,t,out=self.execute([(200,{"you":"other","idle":True})],True)
        self.assertEqual((code,t.call_count),(42,1))
        self.assertNotIn("other", " ".join(out))
    def test_activation_only_after_verified_get(self):
        code,t,out=self.execute([(200,{"you":"test-agent","idle":True}),(200,None)],True)
        self.assertEqual((code,t.call_count),(0,2))
        t.assert_called_with("dummy",check.CHECKIN,method="PUT",body={"every":5})
    def test_no_secret(self):
        code,t,out=self.execute([],token="")
        self.assertEqual((code,t.call_count),(42,0))
    def test_non_200_no_put(self):
        code,t,out=self.execute([(302,None)],True)
        self.assertEqual((code,t.call_count),(1,1))
    def test_counts_only(self):
        code,t,out=self.execute([(200,{"you":"test-agent","idle":False,"messages":[{"secret":"PRIVATE"}],"mentions":[{}]})])
        self.assertEqual((code,t.call_count),(0,1))
        self.assertIn("mentions=1",out[0])
        self.assertNotIn("PRIVATE",out[0])
    def test_redirect_rejected(self):
        self.assertIsNone(check.NoRedirect().redirect_request(None,None,None,None,None,None))
    def test_malformed_no_put(self):
        code,t,out=self.execute([(200,None)],True)
        self.assertEqual((code,t.call_count),(1,1))
    def test_activation_401_halts(self):
        code,t,out=self.execute([(200,{"you":"test-agent","idle":True}),(401,None)],True)
        self.assertEqual((code,t.call_count),(42,2))
if __name__ == "__main__":
    unittest.main()
