import dataclasses, threading, unittest
from urllib.parse import parse_qs,urlsplit
from unittest.mock import Mock
from provider_oauth import LinkContext,LinkFlow,challenge,checked_origin
UID="user_fixture1"
SESSION="session_fixture012345678901234567"
WS="75208da2-2d05-4b75-ac1b-116c9db3acc1"
CODE="fixture-callback-code"
KEY="sk-or-v1-"+"a"*64
class Cases(unittest.TestCase):
    def setUp(self):
        self.now=0
        self.exchange=Mock(return_value={"key":KEY,"user_id":UID})
        self.vault=Mock(return_value=True)
        self.flow=LinkFlow(origin="https://example.org",approved_host="example.org",vault=self.vault,exchange=self.exchange,clock=lambda:self.now,enabled=True)
        self.owner=LinkContext(SESSION,"haru-personal",UID,WS,True)
    def begin(self):
        link=self.flow.begin(self.owner)["redirect"]
        return parse_qs(urlsplit(link).query)
    def complete(self,state,context=None):
        return self.flow.complete(context or self.owner,state=state,code=CODE)
    def test_off_consents_never_exchange(self):
        self.assertEqual(self.flow.begin(dataclasses.replace(self.owner,owner_authorized=False))["status"],"owner_consent_required")
        self.exchange.assert_not_called()
    def test_fixed_origin_and_workspace(self):
        info=self.begin()
        self.assertEqual(info["callback_url"],["https://example.org/auth/openrouter/callback"])
        self.assertEqual(info["required_workspace_id"],[WS])
        self.assertNotIn("limit",info)
        self.assertNotIn("code_verifier",info)
        for x in ["http://example.org","https://example.org.bad","https://example.org?next=x","https://x@example.org","https://example.org:443","https://example.org/unrelated"]:
            with self.assertRaises(ValueError):checked_origin(x,"example.org")
    def test_pkce_bound_and_vault_only(self):
        p=self.begin();state=p["state"][0]
        self.assertEqual(self.complete(state),{"status":"key_saved_probe_blocked"})
        request=self.exchange.call_args.args[0]
        self.assertEqual(challenge(request["code_verifier"]),p["code_challenge"][0])
        self.assertEqual(self.vault.call_args.kwargs["key"],KEY)
        self.assertEqual(self.vault.call_args.kwargs["activation"],"quarantined_pending_zero_cost_proof")
        self.assertEqual(self.complete(state)["status"],"callback_rejected")
        self.exchange.assert_called_once()
    def test_cross_session_and_account_context_rejected(self):
        p=self.begin();state=p["state"][0]
        for bad in [dataclasses.replace(self.owner,session_id="z"*32),dataclasses.replace(self.owner,verified_user_id="user_other"),dataclasses.replace(self.owner,workspace_id="fe571f5a-b75b-495d-a9d5-4e108d5f9280")]:
            self.assertEqual(self.complete(state,bad)["status"],"callback_rejected")
        self.exchange.assert_not_called()
        self.assertEqual(self.complete(state)["status"],"key_saved_probe_blocked")
    def test_expiry(self):
        state=self.begin()["state"][0]
        self.now=300
        self.assertEqual(self.complete(state)["status"],"callback_rejected")
        self.exchange.assert_not_called()
    def test_wrong_returned_identity_not_saved(self):
        self.exchange.return_value={"key":KEY,"user_id":"user_other"}
        self.assertEqual(self.complete(self.begin()["state"][0])["status"],"provider_account_unverified_revoke_if_issued")
        self.vault.assert_not_called()
    def test_timeout_not_replayed_and_error_not_echoed(self):
        self.exchange.side_effect=TimeoutError(KEY)
        state=self.begin()["state"][0]
        self.assertEqual(self.complete(state)["status"],"exchange_unknown_no_retry")
        self.assertEqual(self.complete(state)["status"],"callback_rejected")
        self.exchange.assert_called_once()
    def test_vault_failure_no_key_leak(self):
        self.vault.side_effect=RuntimeError(KEY)
        self.assertEqual(self.complete(self.begin()["state"][0]),{"status":"vault_unconfirmed_revoke_if_issued"})
    def test_concurrent_callback_one_exchange(self):
        state=self.begin()["state"][0]
        barrier=threading.Barrier(3);out=[]
        def f():
            barrier.wait()
            out.append(self.complete(state)["status"])
        th=[threading.Thread(target=f) for _ in range(2)]
        for t in th:t.start()
        barrier.wait()
        for t in th:t.join()
        self.assertEqual(sorted(out),["callback_rejected","key_saved_probe_blocked"])
        self.exchange.assert_called_once()
    def test_duplicate_begin_once(self):
        self.begin()
        self.assertEqual(self.flow.begin(self.owner)["status"],"link_in_progress")
if __name__=="__main__":unittest.main()
