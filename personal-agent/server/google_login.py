"""Optional owner-only Google sign-in. Google assertions are never HARU admin keys."""
import hashlib
import re
import secrets
import sqlite3
import time
from contextlib import closing

CHALLENGE_TTL = 300
SESSION_TTL = 7 * 86400
OPAQUE = re.compile(r"[A-Za-z0-9_-]{43}")
SCOPES = {
    "GET": frozenset({"/api/health", "/api/conversations", "/v1/models"}),
    "POST": frozenset({"/api/chat", "/v1/chat/completions"}),
}
MESSAGES = re.compile(r"/api/conversations/[A-Za-z0-9_-]{1,64}/messages")


class GoogleLoginError(ValueError):
    pass


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def valid(value):
    return isinstance(value, str) and OPAQUE.fullmatch(value) is not None


def verify_google(token, audience):
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    transport = Request()

    def request(url, method="GET", **kwargs):
        kwargs["timeout"] = 5
        return transport(url, method=method, **kwargs)

    return id_token.verify_oauth2_token(token, request, audience)


class GoogleLogin:
    def __init__(self, *, client_id, subject, owner_email, db, verify=verify_google, now=time.time):
        self.client_id, self.subject, self.email = client_id, subject, owner_email.casefold()
        self.db, self.verify, self.now = db, verify, now

    def _connect(self):
        c = sqlite3.connect(self.db, timeout=3)
        try:
            c.execute("CREATE TABLE IF NOT EXISTS google_challenges (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0)")
            c.execute("CREATE TABLE IF NOT EXISTS google_sessions (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL, binding TEXT NOT NULL)")
            return c
        except Exception:
            c.close()
            raise

    def _binding(self):
        return hashlib.sha256((self.client_id + "\0" + self.subject + "\0" + self.email).encode()).hexdigest()

    def challenge(self):
        nonce = secrets.token_urlsafe(32)
        now = int(self.now())
        with closing(self._connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM google_challenges WHERE expires <= ?", (now,))
            if c.execute("SELECT count(*) FROM google_challenges").fetchone()[0] >= 120:
                raise GoogleLoginError("login_busy")
            c.execute("INSERT INTO google_challenges(digest,expires) VALUES (?,?)", (digest(nonce), now + CHALLENGE_TTL))
        return nonce

    def exchange(self, assertion, nonce):
        if not valid(nonce) or not isinstance(assertion, str) or not 0 < len(assertion) <= 8192:
            raise GoogleLoginError("login_invalid")
        now = int(self.now())
        with closing(self._connect()) as c, c:
            if c.execute("UPDATE google_challenges SET used=1 WHERE digest=? AND expires>? AND used=0", (digest(nonce), now)).rowcount != 1:
                raise GoogleLoginError("login_invalid")
        try:
            claims = self.verify(assertion, self.client_id)
            email = claims.get("email")
            ok = (claims.get("iss") in ("accounts.google.com", "https://accounts.google.com")
                  and claims.get("aud") == self.client_id and claims.get("sub") == self.subject
                  and claims.get("email_verified") is True and isinstance(email, str)
                  and email.casefold() == self.email and claims.get("nonce") == nonce
                  and type(claims.get("exp")) is int and claims["exp"] > now
                  and type(claims.get("iat")) is int and now - CHALLENGE_TTL <= claims["iat"] <= now + 30)
        except Exception as err:
            raise GoogleLoginError("login_invalid") from err
        if not ok:
            raise GoogleLoginError("login_invalid")
        session = secrets.token_urlsafe(32)
        with closing(self._connect()) as c, c:
            c.execute("DELETE FROM google_sessions WHERE expires<=?", (now,))
            c.execute("INSERT INTO google_sessions VALUES (?,?,?)", (digest(session), now + SESSION_TTL, self._binding()))
        return session

    def allows(self, token, method, path):
        allowed = path in SCOPES.get(method, ()) or (method == "GET" and MESSAGES.fullmatch(path))
        if not valid(token) or not allowed:
            return False
        with closing(self._connect()) as c:
            return c.execute("SELECT 1 FROM google_sessions WHERE digest=? AND expires>? AND binding=?",
                             (digest(token), int(self.now()), self._binding())).fetchone() is not None

    def revoke(self, token):
        if valid(token):
            with closing(self._connect()) as c, c:
                c.execute("DELETE FROM google_sessions WHERE digest=?", (digest(token),))
