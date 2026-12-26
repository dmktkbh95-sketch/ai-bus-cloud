import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from local_device_enrollment import DeviceEnrollment
from local_focus_dispatch import LocalFocusDispatch, LOCAL_BUNDLES
from mac_remote_oss import prepare_focus
from remote_action_grant import RemoteActionGrants
from exact_local_focus_host import run_exact_calculator

OWNER = 'token_0000000000000001'
BUNDLE = 'com.apple.calculator'


class ExactFocusHostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = DeviceEnrollment(Path(tmp.name).resolve() / 'test.sqlite')
        self.device = self.store.stage('x86_64', 'a'*64)['device_id']
        self.assertTrue(self.store.bind(OWNER, self.device, lambda *_: True))
        self.now = 1000
        self.grants = RemoteActionGrants(self.store, clock=lambda: self.now)
        self.dispatch = LocalFocusDispatch(self.grants)
        self.effects = []

    def enqueue(self, request):
        plan = prepare_focus(OWNER, self.device, request, BUNDLE, LOCAL_BUNDLES)
        self.assertTrue(self.grants.issue_focus(plan, OWNER, self.device, LOCAL_BUNDLES,
                                                verify_confirmation=lambda *_: True))
        value = self.dispatch.enqueue(plan, OWNER, self.device)
        self.assertIsNotNone(value)
        return value

    def state(self, ident):
        with sqlite3.connect(self.store.path) as db:
            return db.execute('SELECT state FROM local_focus_dispatch_v1 WHERE dispatch_id=?', (ident,)).fetchone()[0]

    def run_host(self, ident, permission=lambda: True, stopped=lambda: False, focus=None, owner=OWNER):
        def effect():
            self.effects.append(BUNDLE)
            return True
        return run_exact_calculator(self.dispatch, owner, self.device, ident,
                                     accessibility=permission, stopped=stopped,
                                     focus_calculator=effect if focus is None else focus)

    def test_exact_dispatch_never_claims_other_queued_event(self):
        other = self.enqueue('other')
        target = self.enqueue('selected')
        result = self.run_host(target)
        self.assertEqual(result['state'], 'provider_reported_success')
        self.assertFalse(result['effect_verified'])
        self.assertEqual(self.state(other), 'queued')
        self.assertEqual(self.state(target), 'provider_reported_success')
        self.assertEqual(self.effects, [BUNDLE])

    def test_wrong_id_or_owner_never_moves_queue(self):
        one = self.enqueue('one')
        self.assertEqual(self.run_host('focus_'+'a'*32)['state'], 'not_claimed')
        self.assertEqual(self.run_host(one, owner='token_0000000000000002')['state'], 'not_claimed')
        self.assertEqual(self.state(one), 'queued')
        self.assertEqual(self.effects, [])

    def test_permission_and_stop_before_claim(self):
        one = self.enqueue('one')
        for permission, stopped in ((lambda: False, lambda: False), (lambda: True, lambda: True),
                                    (lambda: 1, lambda: False), (lambda: True, lambda: None)):
            self.assertEqual(self.run_host(one, permission, stopped)['state'], 'blocked')
        self.assertEqual(self.state(one), 'queued')
        self.assertEqual(self.effects, [])

    def test_permission_revoked_after_claim(self):
        one = self.enqueue('one')
        values = iter([True, False])
        result = self.run_host(one, permission=lambda: next(values))
        self.assertEqual(result['state'], 'blocked')
        self.assertEqual(self.state(one), 'blocked')
        self.assertEqual(self.effects, [])

    def test_stop_after_confirm_never_executes_and_never_retries(self):
        one = self.enqueue('one')
        values = iter([False, False, True])
        result = self.run_host(one, stopped=lambda: next(values))
        self.assertEqual(result['state'], 'outcome_unknown')
        self.assertEqual(self.state(one), 'outcome_unknown')
        self.assertEqual(self.run_host(one)['state'], 'not_claimed')
        self.assertEqual(self.effects, [])

    def test_concurrent_duplicate_runs_only_one_effect(self):
        one = self.enqueue('one')
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.run_host(one), range(2)))
        self.assertEqual(sum(r['state']=='provider_reported_success' for r in results), 1)
        self.assertEqual(self.effects, [BUNDLE])

    def test_exception_or_nonboolean_backend_result_is_unknown(self):
        def bad():
            self.effects.append('attempt')
            raise RuntimeError('fixture')
        for i, backend in enumerate((bad, lambda: 1, lambda: False)):
            ident = self.enqueue('case'+str(i))
            self.assertEqual(self.run_host(ident, focus=backend)['state'], 'outcome_unknown')
            self.assertEqual(self.state(ident), 'outcome_unknown')
            self.assertEqual(self.run_host(ident)['state'], 'not_claimed')
        self.assertEqual(self.effects, ['attempt'])

    def test_expired_or_revoked_device_never_runs(self):
        expired = self.enqueue('expired')
        self.now += 10
        self.assertEqual(self.run_host(expired)['state'], 'not_claimed')
        active = self.enqueue('active')
        self.assertTrue(self.store.revoke(OWNER, self.device))
        self.assertEqual(self.run_host(active)['state'], 'not_claimed')
        self.assertEqual(self.effects, [])

    def test_exact_claim_does_not_change_unrelated_expired_row(self):
        expired = self.enqueue('older')
        self.now += 10
        selected = self.enqueue('fresh')
        self.assertEqual(self.run_host(selected)['state'], 'provider_reported_success')
        self.assertEqual(self.state(expired), 'queued')
