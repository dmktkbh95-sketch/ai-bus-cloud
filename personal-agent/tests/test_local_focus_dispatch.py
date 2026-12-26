import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from local_device_enrollment import DeviceEnrollment
from mac_remote_oss import prepare_focus
from remote_action_grant import RemoteActionGrants
from local_focus_dispatch import LocalFocusDispatch

OWNER="token_0000000000000001"
OTHER="token_0000000000000002"
BUNDLE="com.apple.calculator"
ALLOWED=frozenset({BUNDLE})

class FocusDispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.devices=DeviceEnrollment(Path(self.temp.name).resolve()/"d.sqlite")
        self.device=self.devices.stage("x86_64","a"*64)["device_id"]
        self.clock=1000
        self.grants=RemoteActionGrants(self.devices,clock=lambda:self.clock)
        self.dispatch=LocalFocusDispatch(self.grants)
        self.plan=prepare_focus(OWNER,self.device,"req1",BUNDLE,ALLOWED)
    def tearDown(self):self.temp.cleanup()
    def bind(self):self.assertTrue(self.devices.bind(OWNER,self.device,lambda *_:True))
    def issue(self,plan=None,allowed=ALLOWED,ttl=60):
        return self.grants.issue_focus(plan or self.plan,OWNER,self.device,allowed,verify_confirmation=lambda *_:True,ttl=ttl)
    def enqueue(self,plan=None):return self.dispatch.enqueue(plan or self.plan,OWNER,self.device)
    def claim(self,owner=OWNER,permission=True,stop=False):
        return self.dispatch.claim(owner,self.device,accessibility=permission,stopped=stop)
    def test_no_bound_device_or_grant_means_no_queue(self):
        self.assertIsNone(self.enqueue())
        self.bind()
        self.assertIsNone(self.enqueue())
        self.assertIsNone(self.claim())
    def test_atomic_grant_consumed_and_single_claim(self):
        self.bind();self.assertTrue(self.issue())
        token=self.enqueue()
        self.assertIsNotNone(token)
        self.assertIsNone(self.enqueue())
        self.assertFalse(self.grants.consume(OWNER,self.device,"req1",self.plan["digest"]))
        out=self.claim()
        self.assertEqual(out,{"dispatch_id":token,"bundle_id":BUNDLE})
        self.assertIsNone(self.claim())
        self.assertTrue(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
        self.assertTrue(self.dispatch.finish(OWNER,self.device,token,"provider_reported_success"))
        self.assertFalse(self.dispatch.finish(OWNER,self.device,token,"provider_reported_success"))
    def test_wrong_owner_permission_and_stop_do_not_claim(self):
        self.bind();self.assertTrue(self.issue());token=self.enqueue()
        self.assertIsNone(self.claim(owner=OTHER))
        self.assertIsNone(self.claim(permission=False))
        self.assertIsNone(self.claim(stop=True))
        self.assertIsNotNone(self.claim())
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=False,stopped=False))
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=True))
    def test_revocation_and_short_expiry_fail_closed(self):
        self.bind();self.assertTrue(self.issue());token=self.enqueue()
        self.clock+=10
        self.assertIsNone(self.claim())
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
        plan=prepare_focus(OWNER,self.device,"req2",BUNDLE,ALLOWED)
        self.assertTrue(self.issue(plan));token=self.enqueue(plan)
        self.assertIsNotNone(self.claim())
        self.clock+=10
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
        self.clock-=5
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
        plan=prepare_focus(OWNER,self.device,"req_revoke",BUNDLE,ALLOWED)
        self.assertTrue(self.issue(plan));token=self.enqueue(plan)
        self.assertIsNotNone(self.claim())
        self.assertTrue(self.devices.revoke(OWNER,self.device))
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
        self.assertIsNone(self.claim())
    def test_target_is_strict_fixed_named_action_even_if_other_grant_exists(self):
        self.bind()
        plan=prepare_focus(OWNER,self.device,"req3","com.apple.Terminal",frozenset({"com.apple.Terminal"}))
        self.assertTrue(self.issue(plan,frozenset({"com.apple.Terminal"})))
        self.assertIsNone(self.enqueue(plan))
        # A rejected queue proposal must not consume the other action's grant.
        self.assertTrue(self.grants.consume(OWNER,self.device,"req3",plan["digest"]))
    def test_concurrent_claim_only_one_wins(self):
        self.bind();self.assertTrue(self.issue());self.enqueue()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.claim(),range(2)))
        self.assertEqual(sum(x is not None for x in results),1)
    def test_grant_shorter_than_dispatch_budget(self):
        self.bind();self.assertTrue(self.issue(ttl=2));self.enqueue()
        self.clock+=2
        self.assertIsNone(self.claim())
    def test_result_must_be_exact_claim_and_not_effect_proof(self):
        self.bind();self.assertTrue(self.issue());token=self.enqueue()
        self.assertFalse(self.dispatch.finish(OWNER,self.device,token,"provider_reported_success"))
        self.claim()
        self.assertFalse(self.dispatch.finish(OTHER,self.device,token,"provider_reported_success"))
        self.assertFalse(self.dispatch.finish(OWNER,self.device,token,"effect_verified"))
        self.assertFalse(self.dispatch.finish(OWNER,self.device,token,"outcome_unknown"))
        self.assertTrue(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
        self.assertTrue(self.dispatch.finish(OWNER,self.device,token,"outcome_unknown"))
        self.assertFalse(self.dispatch.confirm_claim(OWNER,self.device,token,accessibility=True,stopped=False))
