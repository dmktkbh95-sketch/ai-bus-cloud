import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
import app
from local_device_enrollment import DeviceEnrollment
from local_remote_capability_status import read_status

TOKEN='fixture-local-only'
OWNER='token_'+hashlib.sha256(TOKEN.encode()).hexdigest()[:16]
PATH='/api/local-device/status'


class RemoteStatusTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name).resolve()
        self.db=self.path/'device.sqlite'
        self.status=self.path/'status.json'
        self.store=DeviceEnrollment(self.db)
        self.device=self.store.stage('x86_64','a'*64)['device_id']
        self.assertTrue(self.store.bind(OWNER,self.device,lambda *_:True))
        self.now=int(time.time())
        self.write_status()
        env=patch.dict(os.environ,{'HARU_TOKEN':TOKEN,
            'HARU_LOCAL_DEVICE_DB':str(self.db),'HARU_LOCAL_DEVICE_STATUS':str(self.status)},clear=True)
        env.start();self.addCleanup(env.stop)
        self.http=ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        thread=Thread(target=self.http.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def write_status(self, **overrides):
        data={'v':1,'active':True,'accessibility':True,'screen_recording':False,
              'remote_action_enabled':False,'time':self.now,**overrides}
        self.status.write_text(json.dumps(data))
        self.status.chmod(0o600)

    def read(self,owner=OWNER,now=None):
        return read_status(self.db,self.status,owner,self.now if now is None else now)

    def request(self,path=PATH,headers=None,token=TOKEN,verb='GET'):
        h={} if token is None else {'X-Haru-Token':token}
        h.update(headers or {})
        with closing(HTTPConnection('127.0.0.1',self.http.server_port,timeout=4)) as c:
            c.request(verb,path,headers=h)
            r=c.getresponse()
            raw=r.read()
            data=json.loads(raw) if (r.getheader("Content-Type") or "").startswith("application/json") else None
            return r.status,dict(r.getheaders()),data

    def test_actual_local_http_status_no_secrets_or_effect_authority(self):
        before=self.db.read_bytes()
        code,heads,data=self.request()
        self.assertEqual(code,200);self.assertEqual(heads['Cache-Control'],'no-store')
        self.assertEqual(data['pairing'],'bound')
        self.assertEqual(data['monitor'],'fresh')
        self.assertEqual(data['focus'],'permission_ready')
        self.assertIs(data['accessibility'],True)
        self.assertIs(data['screenRecording'],False)
        self.assertFalse(data['executionAuthorized']);self.assertFalse(data['remoteActionsEnabled'])
        for forbidden in (OWNER,self.device,TOKEN,str(self.path),'a'*64):
            self.assertNotIn(forbidden,json.dumps(data))
        self.assertEqual(before,self.db.read_bytes())

    def test_unauthenticated_and_tokenless_are_not_status_authority(self):
        self.assertEqual(self.request(token=None)[0],401)
        self.assertEqual(self.request(token='wrong')[0],401)
        with patch.dict(os.environ,{'HARU_TOKEN':''}):
            self.assertEqual(self.request(token=None)[0],401)

    def test_remote_host_cross_origin_and_query_rejected(self):
        for headers in ({'Host':'fixture.example'}, {'Origin':'https://fixture.example'}):
            self.assertEqual(self.request(headers=headers)[0],403)
        self.assertEqual(self.request(path=PATH+'?file=other')[0],400)
        self.assertEqual(self.request(verb='POST')[0],404)

    def test_unconfigured_status_does_not_create_db(self):
        with patch.dict(os.environ,{'HARU_LOCAL_DEVICE_DB':'','HARU_LOCAL_DEVICE_STATUS':''}):
            code,_,data=self.request()
            self.assertEqual(code,200);self.assertEqual(data['pairing'],'not_configured')
            self.assertEqual(data['monitor'],'unavailable')

    def test_pairing_mismatch_and_revocation_do_not_leak_monitor(self):
        self.assertEqual(self.read('token_0000000000000000')['pairing'],'unavailable')
        self.assertIsNone(self.read('token_0000000000000000')['accessibility'])
        self.assertTrue(self.store.revoke(OWNER,self.device))
        s=self.read();self.assertEqual(s['pairing'],'unavailable');self.assertIsNone(s['accessibility'])

    def test_stale_future_and_invalid_clock_are_unknown(self):
        for now in (self.now+16,self.now-1):
            with self.subTest(now=now):
                s=self.read(now=now);self.assertEqual(s['monitor'],'stale');self.assertIsNone(s['accessibility'])
        self.assertEqual(self.read(now=float('nan'))['monitor'],'unavailable')

    def test_stopped_permissions_and_action_flag_never_enable_execution(self):
        self.write_status(active=False,screen_recording=True,remote_action_enabled=True)
        s=self.read();self.assertEqual(s['monitor'],'stopped')
        self.assertEqual(s['focus'],'unavailable');self.assertFalse(s['remoteActionsEnabled'])
        self.write_status(active=True,accessibility=False)
        self.assertEqual(self.read()['focus'],'permission_required')

    def test_malformed_extra_fields_oversize_and_duplicate_keys_fail_closed(self):
        initial=self.status.read_text()
        for raw in (initial[:-1]+',"v":1}',initial[:-1]+',"untrusted":"text"}',
                    'x'*4097,initial.replace('"active": true','"active": 1')):
            with self.subTest(raw=raw[:10]):
                self.status.write_text(raw)
                s=self.read();self.assertEqual(s['monitor'],'unavailable');self.assertIsNone(s['accessibility'])

    def test_missing_symlink_or_insecure_permissions_not_read(self):
        self.status.chmod(0o644)
        self.assertEqual(self.read()['monitor'],'unavailable')
        self.status.unlink();self.status.symlink_to(self.db)
        self.assertEqual(self.read()['monitor'],'unavailable')
        missing=self.path/'missing.db'
        self.assertEqual(read_status(missing,self.status,OWNER,self.now)['pairing'],'unavailable')
        self.assertFalse(missing.exists())

    def test_actual_http_same_origin_and_wrong_configured_owner(self):
        origin='http://127.0.0.1:'+str(self.http.server_port)
        self.assertEqual(self.request(headers={'Origin':origin})[0],200)
        with patch.dict(os.environ,{'HARU_TOKEN':'another-token'}):
            code,_,s=self.request(token='another-token')
            self.assertEqual(code,200);self.assertEqual(s['pairing'],'unavailable')
            self.assertIsNone(s['accessibility'])
