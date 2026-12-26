import sys
import unittest
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import mac_remote_oss as remote

OWNER="token_0000000000000001"
DEVICE="mac_fixture_1"
APP="com.example.Demo"
ALLOWED=frozenset({APP})
CLI=Path("/fixture/Hammerspoon.app/Contents/Frameworks/hs/hs")

class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.calls=[];self.receipts=set()
        self.plan=remote.prepare_focus(OWNER,DEVICE,"request1",APP,ALLOWED)
    def consume(self,owner,device,request,digest):
        self.assertEqual((owner,device,request,digest),(OWNER,DEVICE,"request1",self.plan["digest"]))
        if digest in self.receipts:return False
        self.receipts.add(digest);return True
    def runner(self,argv,**kwargs):
        self.calls.append((argv,kwargs))
        return CompletedProcess(argv,0,"true\n","")
    def dispatch(self,plan=None,**kw):
        args=dict(local_owner=OWNER,local_device=DEVICE,allowed_bundles=ALLOWED,
                  verified_cli=lambda:CLI,consume=self.consume,stop_requested=lambda:False,runner=self.runner)
        args.update(kw)
        return remote.execute_focus(self.plan if plan is None else plan,**args)
    def test_exact_focus_and_receipt_only_once(self):
        self.assertEqual(self.dispatch()["state"],"provider_reported_success")
        self.assertEqual(len(self.calls),2)
        self.assertEqual(self.calls[0][0],[str(CLI),"-c","return hs.accessibilityState(false)"])
        self.assertEqual(self.calls[1][0],[str(CLI),"-c",'return hs.application.launchOrFocusByBundleID("com.example.Demo")'])
        self.assertTrue(all(not kwargs["shell"] and kwargs["timeout"]==5 for _,kwargs in self.calls))
        self.assertEqual(self.dispatch()["state"],"approval_required")
        self.assertEqual(len(self.calls),2)
    def test_unapproved_never_calls_backend(self):
        self.assertEqual(self.dispatch(consume=lambda *_:False)["state"],"approval_required")
        self.assertEqual(self.calls,[])
    def test_changed_request_and_other_device_rejected(self):
        changed={**self.plan,"bundle_id":"com.example.Other"}
        self.assertEqual(self.dispatch(changed)["state"],"invalid_plan")
        self.assertEqual(self.dispatch(local_device="mac_other")["state"],"wrong_device_or_owner")
        self.assertEqual(self.calls,[])
    def test_injection_and_unapproved_bundle_refused(self):
        for app in ('com.example.X"); hs.execute("x")','com.example.Other','../../x'):
            with self.assertRaises(ValueError):
                remote.prepare_focus(OWNER,DEVICE,"request1",app,ALLOWED)
    def test_unavailable_or_denied_accessibility_does_not_focus(self):
        self.assertEqual(self.dispatch(verified_cli=lambda:None)["state"],"backend_unavailable")
        self.assertEqual(self.calls,[])
        def no_ax(argv,**kw):
            self.calls.append((argv,kw))
            return CompletedProcess(argv,0,"false\n","")
        self.assertEqual(self.dispatch(runner=no_ax)["state"],"accessibility_required")
        self.assertEqual(len(self.calls),1)
    def test_stop_after_approval_no_command(self):
        def consume(*args):
            self.receipts.add(args[-1]);return True
        self.assertEqual(self.dispatch(consume=consume,stop_requested=lambda:bool(self.receipts))["state"],"stopped")
        self.assertEqual(self.calls,[])
    def test_timeout_never_retries_and_output_is_not_exposed(self):
        def timeout(argv,**kwargs):
            if self.calls:raise TimeoutExpired(argv,5,output="PRIVATE")
            return self.runner(argv,**kwargs)
        out=self.dispatch(runner=timeout)
        self.assertEqual(out["state"],"outcome_unknown")
        self.assertNotIn("PRIVATE",str(out))
        self.assertEqual(len(self.calls),1)
    def test_unsupported_actions_are_explicitly_unavailable(self):
        report=remote.capability_inventory()
        self.assertEqual(report["active"],False)
        self.assertEqual(report["app_focus"],"adapter_requires_local_setup")
        for action in ("screen_stream","keyboard","mouse","file_write","terminal","system_settings"):
            self.assertEqual(report[action],"not_implemented")
