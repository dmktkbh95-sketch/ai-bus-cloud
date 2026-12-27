"""Short-lived GitHub installation authentication for the HARU service."""

import base64
import datetime as dt
import json
import os
import subprocess
import time
from urllib.request import Request

from providers import local_opener


REPOSITORY_ID = 1483228909


def _base64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


class GitHubInstallation:
    def __init__(self, app_id, installation_id, key, *, opener=local_opener, clock=time.time):
        if not app_id.isdecimal() or not installation_id.isdecimal():
            raise ValueError("invalid_github_app_identity")
        self.app_id, self.installation_id, self.key = app_id, installation_id, key
        self.opener, self.clock = opener, clock
        self.token, self.expires_at = None, 0

    def _mint(self, now):
        claims = {"iat": now - 30, "exp": now + 300, "iss": self.app_id}
        unsigned = _base64(b'{"alg":"RS256","typ":"JWT"}') + b"." + _base64(json.dumps(claims).encode())
        signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(self.key)],
                                   input=unsigned, check=True, capture_output=True, timeout=10).stdout
        jwt = (unsigned + b"." + _base64(signature)).decode()
        request = Request(
            f"https://api.github.com/app/installations/{self.installation_id}/access_tokens",
            data=json.dumps({"repository_ids": [REPOSITORY_ID], "permissions": {
                "contents": "write", "pull_requests": "write"}}).encode(),
            headers={"Authorization": f"Bearer {jwt}", "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json"})
        with self.opener().open(request, timeout=30) as response:
            result = json.loads(response.read(64_001))
        expires = dt.datetime.fromisoformat(result["expires_at"].replace("Z", "+00:00")).timestamp()
        token = result["token"]
        if not isinstance(token, str) or not token or expires < now + 300:
            raise ValueError("github_installation_token_invalid")
        self.token, self.expires_at = token, expires

    def authenticate(self):
        now = int(self.clock())
        if self.token is None or now >= self.expires_at - 300:
            # Keep the prior explicitly scoped token visible during refresh so a
            # concurrent review subprocess cannot fall back to interactive auth.
            self._mint(now)
        os.environ.update({
            "GH_TOKEN": self.token,
            "GH_HOST": "github.com",
            "GH_PROMPT_DISABLED": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "credential.https://github.com.helper",
            "GIT_CONFIG_VALUE_1": "!gh auth git-credential",
        })
        for name in ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"):
            os.environ.pop(name, None)
