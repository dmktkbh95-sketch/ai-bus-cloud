import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import urllib.error

ROOT=Path(__file__).resolve().parents[1]

class Deployment(unittest.TestCase):
    def test_private_startup_restart_and_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                port=sock.getsockname()[1]
            token=secrets.token_urlsafe(32)
            env=dict(os.environ,HARU_HOST="127.0.0.1",HARU_PORT=str(port),
                HARU_DB=tmp+"/app.db",HARU_ATTACHMENTS_DIR=tmp+"/attachments",
                HARU_WORKER="1",HARU_LEGACY_RESCUE="0",HARU_ALLOW_EXTERNAL="0",
                HARU_ENABLE_RESEARCH="0",HARU_REQUIRE_CONFIGURED_MODEL="1",
                HARU_TOKEN=token,HARU_HMAC_KEY=secrets.token_hex(32),
                OLLAMA_HOST="http://127.0.0.1:1")
            url=f"http://127.0.0.1:{port}/api/health"
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for _ in range(2):
                proc=subprocess.Popen([sys.executable,"-B","server/app.py"],cwd=ROOT,env=env,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                try:
                    for i in range(100):
                        if proc.poll() is not None: self.fail("server exited")
                        try:
                            req=urllib.request.Request(url,headers={"Authorization":"Bearer "+token})
                            with opener.open(req,timeout=2) as r:
                                self.assertEqual(r.status,200)
                                self.assertIsInstance(json.load(r),dict)
                            break
                        except (OSError,urllib.error.URLError):
                            time.sleep(.1)
                    else: self.fail("health unavailable")
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        opener.open(url,timeout=2)
                    self.assertIn(err.exception.code,(401,403))
                    self.assertTrue(Path(tmp,"app.db").is_file())
                finally:
                    proc.terminate()
                    try: proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)

if __name__=="__main__": unittest.main()
