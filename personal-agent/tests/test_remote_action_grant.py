import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import CompletedProcess
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from local_device_enrollment import DeviceEnrollment
from mac_remote_oss import prepare_focus,execute_focus
from remote_action_grant import RemoteActionGrants

OWNER="token_0000000000000001"
OTHER="token_0000000000000002"
BUNDLE="com.example.Demo"
ALLOWED=frozenset({BUNDLE})

class RemoteGrantTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.devices=DeviceEnrollment(Path(self.temp.name).resolve()/"device.sqlite")
        self.device=self.devices.stage("x86_64","a"*64)["device_id"]
        self.clock=1000
        self.grants=RemoteActionGrants(self.devices, clock=lambda:self.clock)
        self.plan=prepare_focus(OWNER,self.device,"req1",BUNDLE,ALLOWED)
    def tearDown(self):self.temp.cleanup()
    def bind(self):self.assertTrue(self.devices.bind(OWNER,self.device,lambda *_:True))
    def issue(self,plan=None,confirm=None,ttl=60):
        return self.grants.issue_focus(self.plan if plan is None else plan,OWNER,self.device,ALLOWED,
                                      verify_confirmation=confirm or (lambda *_:True),ttl=ttl)
    def consume(self,digest=None,owner=OWNER,device=None):
        return self.grants.consume(owner,device or self.device,"req1",digest or self.plan["digest"])
    def test_unpaired_or_unconfirmed_never_issues(self):
        def unexpected(*_):self.fail("should not request approval for unregistered owner")
        self.assertFalse(self.issue(confirm=unexpected))
        self.assertFalse(self.consume())
        self.bind()
        self.assertFalse(self.issue(confirm=lambda *_:False))
        self.assertFalse(self.consume())
    def test_exact_digest_and_one_use(self):
        self.bind(); self.assertTrue(self.issue())
        self.assertFalse(self.consume(digest="b"*64))
        self.assertFalse(self.consume(owner=OTHER))
        self.assertTrue(self.consume())
        self.assertFalse(self.consume())
        self.assertFalse(self.issue())
    def test_revoke_or_expire_never_consumes(self):
        self.bind();self.assertTrue(self.issue(ttl=5))
        self.clock+=5
        self.assertFalse(self.consume())
        plan=prepare_focus(OWNER,self.device,"req2",BUNDLE,ALLOWED)
        self.assertTrue(self.issue(plan))
        self.assertTrue(self.devices.revoke(OWNER,self.device))
        self.assertFalse(self.grants.consume(OWNER,self.device,"req2",plan["digest"]))
    def test_clock_regression_and_budget_rules(self):
        self.bind()
        for ttl in (True,0,121):
            self.assertFalse(self.issue(ttl=ttl))
        self.assertTrue(self.issue())
        self.clock=999
        self.assertFalse(self.consume())
        self.grants.clock=lambda:10**1000
        self.assertFalse(self.consume())
        def faulty_clock():raise RuntimeError('private clock failure')
        self.grants.clock=faulty_clock
        self.assertFalse(self.consume())
    def test_modified_plan_and_reused_request_id_rejected(self):
        self.bind()
        changed={**self.plan,"bundle_id":"com.example.Other"}
        self.assertFalse(self.issue(changed))
        self.assertTrue(self.issue())
        self.assertFalse(self.issue(self.plan))
    def test_concurrent_consumers_only_one_wins(self):
        self.bind();self.assertTrue(self.issue())
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(lambda _:self.consume(),range(2)))
        self.assertEqual(sum(result),1)
    def test_existing_focus_adapter_consumes_exact_grant(self):
        self.bind();self.assertTrue(self.issue())
        calls=[]
        def runner(argv,**_):
            calls.append(argv)
            return CompletedProcess(argv,0,"true\n","")
        kwargs=dict(local_owner=OWNER,local_device=self.device,allowed_bundles=ALLOWED,
                    verified_cli=lambda:Path("/fixture/Hammerspoon.app/Contents/Frameworks/hs/hs"),
                    consume=self.grants.consume,stop_requested=lambda:False,runner=runner)
        self.assertEqual(execute_focus(self.plan,**kwargs)["state"],"provider_reported_success")
        self.assertEqual(execute_focus(self.plan,**kwargs)["state"],"approval_required")
        self.assertEqual(len(calls),2)
