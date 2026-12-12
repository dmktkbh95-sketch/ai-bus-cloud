import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_login import GoogleLogin, GoogleLoginError

class GoogleLoginTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.now = 1800000000
        self.claims = dict(aud='haru.apps.googleusercontent.com', iss='https://accounts.google.com',
                           email='owner@example.com', email_verified=True, sub='12345',
                           exp=self.now+300, iat=self.now)
        self.login = GoogleLogin(client_id=self.claims['aud'], subject='12345',
                                 owner_email='owner@example.com',
                                 db=Path(self.d.name)/'auth.sqlite3',
                                 verify=lambda *_: dict(self.claims), now=lambda: self.now)
    def issue(self):
        self.claims['nonce'] = self.login.challenge()
        return self.login.exchange('dummy-google-token', self.claims['nonce'])
    def test_one_time_and_scoped(self):
        session = self.issue()
        self.assertTrue(self.login.allows(session, 'GET', '/api/health'))
        self.assertTrue(self.login.allows(session, 'POST', '/api/chat'))
        self.assertFalse(self.login.allows(session, 'POST', '/api/jobs/3/approve'))
        with self.assertRaises(GoogleLoginError):
            self.login.exchange('dummy-google-token', self.claims['nonce'])
    def test_other_subject_denied_even_with_matching_email(self):
        self.claims['sub']='99999'
        with self.assertRaises(GoogleLoginError): self.issue()
    def test_unverified_email_denied(self):
        self.claims['email_verified']=False
        with self.assertRaises(GoogleLoginError): self.issue()
    def test_wrong_audience_denied(self):
        self.claims['aud']='other.apps.googleusercontent.com'
        with self.assertRaises(GoogleLoginError): self.issue()
    def test_expired_challenge(self):
        n=self.login.challenge()
        self.now+=601
        self.claims.update(nonce=n, iat=self.now, exp=self.now+300)
        with self.assertRaises(GoogleLoginError): self.login.exchange('id-token',n)
    def test_revocation(self):
        session=self.issue()
        self.login.revoke(session)
        self.assertFalse(self.login.allows(session, 'GET', '/api/health'))

if __name__=='__main__': unittest.main()

class HTTPGoogleLoginTest(unittest.TestCase):
    def test_disabled_by_default_and_enabled_session_cannot_approve(self):
        from http.server import ThreadingHTTPServer
        from http.client import HTTPConnection
        from unittest.mock import patch
        import threading, json, os
        import app
        with tempfile.TemporaryDirectory() as d, patch.object(app, "DB_PATH", Path(d)/"db"):
            server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            def req(method,path,data=None,credential=None):
                headers = {"Content-Type":"application/json"}
                if credential: headers["X-Haru-Token"] = credential
                h = HTTPConnection("127.0.0.1",server.server_port, timeout=3)
                try:
                    h.request(method,path,None if data is None else json.dumps(data),headers)
                    r=h.getresponse()
                    return r.status, json.loads(r.read())
                finally:
                    h.close()
            try:
                with patch.dict(os.environ, {"HARU_TOKEN":"test-administrator", "HARU_GOOGLE_CLIENT_ID":""}):
                    self.assertEqual(req("POST","/api/auth/google/challenge",{})[0],503)
                    self.assertEqual(req("GET","/api/health")[0],401)
                    service = GoogleLogin(client_id="haru.apps.googleusercontent.com", subject="123", owner_email="owner@example.com",
                                        db=app.DB_PATH, verify=lambda token,aud: claims)
                    with patch.object(app,"google_login_service",return_value=service):
                        status, c = req("POST","/api/auth/google/challenge",{})
                        self.assertEqual(status,200)
                        now = int(service.now())
                        claims = dict(aud=c["clientId"],iss="https://accounts.google.com",email="owner@example.com",
                                      email_verified=True,sub="123",iat=now,exp=now+30,nonce=c["nonce"])
                        status, result = req("POST","/api/auth/google/exchange",{"idToken":"fake","nonce":c["nonce"]})
                        self.assertEqual(status,200)
                        self.assertNotEqual(result["session"],"test-administrator")
                        self.assertEqual(req("GET","/v1/models",credential=result["session"])[0],200)
                        self.assertEqual(req("POST","/api/jobs/3/approve",{},result["session"])[0],401)
                        self.assertEqual(req("POST","/api/auth/google/logout",{},result["session"])[0],200)
                        self.assertEqual(req("GET","/v1/models",credential=result["session"])[0],401)
                        self.assertEqual(req("GET","/v1/models",credential="test-administrator")[0],200)
            finally:
                server.shutdown()
                server.server_close()
                th.join()
