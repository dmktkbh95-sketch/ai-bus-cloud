import unittest
from dataclasses import replace
from credential_policy import Grant, authorize

class CredentialPolicyTests(unittest.TestCase):
    def setUp(self):
        self.g=Grant("u","a","opaque-ref","https://example.com","login",100)
        self.kw=dict(user_id="u",account_id="a",destination="https://example.com/login",purpose="login",now=99,approved=True)
    def check(self,**changes):
        return authorize(self.g,**dict(self.kw,**changes))
    def test_valid(self): self.assertTrue(self.check())
    def test_approval(self): self.assertFalse(self.check(approved=False))
    def test_account(self): self.assertFalse(self.check(account_id="other"))
    def test_user(self): self.assertFalse(self.check(user_id="other"))
    def test_origin(self):
        for url in ("https://example.com.evil.test","http://example.com","https://example.com:444","https://example.com@evil.test"):
            self.assertFalse(self.check(destination=url))
    def test_expiry(self): self.assertFalse(self.check(now=100))
    def test_purpose(self): self.assertFalse(self.check(purpose="submit"))
    def test_revocation(self): self.assertFalse(authorize(replace(self.g,revoked=True),**self.kw))
